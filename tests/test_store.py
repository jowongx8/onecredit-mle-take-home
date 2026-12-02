import os
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock

from pgvector import Vector
from psycopg.pq import TransactionStatus
from psycopg.rows import namedtuple_row

from consumer.__main__ import process_message
from consumer.events import CompanyStrikeOff, CompanyUpsert
from consumer.store import (
    collapse_repeated_description,
    strike_off_company,
    upsert_company,
)
from database import connect_database

_INITIAL = CompanyUpsert(
    "SYN-000123",
    datetime(2026, 8, 14, 1, tzinfo=UTC),
    "Cafe Co",
    "Coffee shops",
    "Selangor",
    "Food",
)
_NEWER_AT = _INITIAL.updated_at + timedelta(minutes=1)
_VECTOR = Vector([1.0] * 384)


class RepetitionCleaningTests(unittest.TestCase):
    def test_collapses_only_complete_description_repetitions(self):
        phrase = "Perunding pengurusan untuk PKS"  # SYN-001016
        partial = "Coffee shop Coffee shop and bakery services"
        cases = (
            (" ".join([phrase] * 60), phrase),
            ("Coffee  Shop! coffee\tSHOP!", "Coffee Shop!"),
            ("Retail Retail Retail", "Retail"),
            ("Retail Retail", "Retail Retail"),
            (partial, partial),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(collapse_repeated_description(raw), expected)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "requires PostgreSQL and pgvector")
class CompanyStoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = await self.enterAsyncContext(
            connect_database(os.environ["TEST_DATABASE_URL"])
        )
        await self.db.execute(
            "CREATE TEMP TABLE companies (LIKE public.companies INCLUDING ALL)"
        )
        await self.db.execute(
            "CREATE TEMP TABLE rejected_events (LIKE public.rejected_events INCLUDING ALL)"
        )
        self.embed = AsyncMock(return_value=_VECTOR)

    async def stored_company(self, number=_INITIAL.registration_number):
        async with self.db.cursor(row_factory=namedtuple_row) as cursor:
            await cursor.execute(
                "SELECT * FROM companies WHERE registration_number = %s",
                (number,),
            )
            return await cursor.fetchone()

    async def test_fresh_snapshots_win_and_replays_skip_inference(self):
        later = replace(
            _INITIAL,
            updated_at=_NEWER_AT,
            company_name="New Cafe",
            nature_of_business="Bakery",
            industry=None,
        )
        preferred = replace(later, industry="Retail", nature_of_business="Wholesale")
        later_vector = Vector([1.0] + [0.0] * 383)
        winning_vector = Vector([2.0] * 384)
        self.assertTrue(await upsert_company(self.db, _INITIAL, self.embed))
        self.embed.return_value = later_vector
        self.assertTrue(await upsert_company(self.db, later, self.embed))
        row = await self.stored_company()
        self.assertEqual(
            (
                row.company_name,
                row.nature_of_business,
                row.updated_at,
                row.snapshot_updated_at,
            ),
            ("New Cafe", "Bakery", _NEWER_AT, _NEWER_AT),
        )
        self.assertEqual(row.embedding, later_vector)

        self.embed.return_value = winning_vector
        self.assertTrue(await upsert_company(self.db, preferred, self.embed))
        for replay in (_INITIAL, preferred, later):
            self.assertFalse(await upsert_company(self.db, replay, self.embed))
        row = await self.stored_company()
        self.assertEqual(
            (row.industry, row.updated_at, row.snapshot_updated_at),
            ("Retail", _NEWER_AT, _NEWER_AT),
        )
        self.assertEqual(
            (row.nature_of_business, row.embedding), ("Wholesale", winning_vector)
        )
        self.assertEqual(self.embed.await_count, 3)

    async def test_replacing_description_keeps_text_and_vector_paired(self):
        phrase = "Kerja-kerja pembinaan"
        event = replace(_INITIAL, nature_of_business=f"  {phrase} {phrase}  ")
        await upsert_company(self.db, event, self.embed)
        row = await self.stored_company()
        self.assertEqual((row.nature_of_business, row.embedding), (phrase, _VECTOR))
        self.assertEqual(
            (row.is_active, row.industry, row.state),
            (True, event.industry, event.state),
        )

        await upsert_company(
            self.db,
            replace(
                event, updated_at=_NEWER_AT, company_name=None, nature_of_business=None
            ),
            self.embed,
        )
        row = await self.stored_company()
        self.assertEqual(
            (row.company_name, row.nature_of_business, row.embedding),
            (None, None, None),
        )
        self.embed.assert_awaited_once_with(phrase)

    async def test_only_a_newer_upsert_reactivates_a_struck_off_company(self):
        strike = CompanyStrikeOff(_INITIAL.registration_number, _NEWER_AT)
        await strike_off_company(self.db, strike)
        await upsert_company(self.db, _INITIAL, self.embed)
        row = await self.stored_company()
        self.assertEqual(
            (row.is_active, row.company_name, row.embedding),
            (False, _INITIAL.company_name, _VECTOR),
        )

        tied = replace(_INITIAL, updated_at=strike.updated_at)
        self.assertTrue(await upsert_company(self.db, tied, self.embed))
        self.assertFalse((await self.stored_company()).is_active)
        later = replace(tied, updated_at=strike.updated_at + timedelta(minutes=1))
        await upsert_company(self.db, later, self.embed)
        self.assertFalse(await strike_off_company(self.db, strike))
        self.assertTrue((await self.stored_company()).is_active)

        await strike_off_company(
            self.db, CompanyStrikeOff(later.registration_number, later.updated_at)
        )
        row = await self.stored_company()
        self.assertEqual(
            (row.is_active, row.nature_of_business, row.embedding),
            (False, later.nature_of_business, _VECTOR),
        )

    async def test_rejection_is_committed_before_ack_and_deduplicated(self):
        at_ack = []
        body = b" null "
        message_id = sha256(body).hexdigest()

        async def ack():
            self.assertEqual(self.db.info.transaction_status, TransactionStatus.IDLE)
            cursor = await self.db.execute(
                "SELECT message_id, raw_payload, reason FROM rejected_events"
            )
            at_ack.append(await cursor.fetchall())

        for _ in range(2):
            message = SimpleNamespace(
                body=body, message_id=message_id, ack=AsyncMock(side_effect=ack)
            )
            await process_message(message, self.db, None)
            message.ack.assert_awaited_once()
        first, replay = at_ack
        self.assertEqual(first, replay)
        [(stored_id, raw, reason)] = first
        self.assertEqual((stored_id, raw), (message_id, body))
        self.assertTrue(reason)
