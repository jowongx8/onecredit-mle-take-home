import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from pgvector import Vector
from psycopg.conninfo import make_conninfo
from psycopg_pool import PoolTimeout

from api import app
from database import connect_database

_SOURCE = "/companies/SYN-000100/similar"


def vector(x, y):
    return Vector([x, y] + [0.0] * 382)


class RecommendationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        )

    async def use_fixture_database(self):
        dsn = os.environ["TEST_DATABASE_URL"]
        db = await self.enterAsyncContext(connect_database(dsn))
        schema = f"api_test_{uuid4().hex}"
        await db.execute(f"CREATE SCHEMA {schema}")
        self.addAsyncCleanup(db.execute, f"DROP SCHEMA {schema} CASCADE")
        await db.execute(f"SET search_path TO {schema}, public")
        await db.execute("CREATE TABLE companies (LIKE public.companies INCLUDING ALL)")
        scoped = make_conninfo(dsn, options=f"-c search_path={schema},public")
        self.enterContext(patch("api.get_database_url", return_value=scoped))

        companies = [
            ("SYN-000100", "Source", True, None, None, vector(1, 0)),
            ("SYN-000099", "Farther Match", True, "Retail", "Selangor", vector(1, 1)),
            ("SYN-000106", "Tied Match", True, None, None, vector(2, 0)),
            ("SYN-000102", None, True, None, None, vector(1, 0)),
            ("SYN-000101", "Inactive Match", False, None, None, vector(2, 1)),
            ("SYN-000103", "Fourth", True, None, None, vector(0, 1)),
            ("SYN-000104", "Fifth", True, None, None, vector(-1, 0)),
            ("SYN-000105", "No description", True, None, None, None),
        ]
        async with db.cursor() as cursor:
            await cursor.executemany(
                """INSERT INTO companies
                   (registration_number, company_name, is_active, industry, state, embedding,
                    updated_at, nature_of_business) VALUES (%s, %s, %s, %s, %s, %s, now(), %s)""",
                [
                    (*row, "Test description" if row[-1] is not None else None)
                    for row in companies
                ],
            )

    @unittest.skipUnless(
        os.getenv("TEST_DATABASE_URL"), "requires PostgreSQL and pgvector"
    )
    async def test_ranks_similar_companies_and_returns_populated_cards(self):
        await self.use_fixture_database()
        async with app.router.lifespan_context(app):
            response = await self.client.get("/companies/%20syn-000100%20/similar")
            self.assertEqual(response.status_code, 200)
            cards = response.json()
            expected = ["SYN-000102", "SYN-000106", "SYN-000099", "SYN-000103"]
            self.assertEqual([card["registration_number"] for card in cards], expected)
            self.assertEqual(
                cards[2],
                {
                    "registration_number": "SYN-000099",
                    "company_name": "Farther Match",
                    "industry": "Retail",
                    "state": "Selangor",
                },
            )
            more = await self.client.get(_SOURCE, params={"limit": 20})
            self.assertEqual(
                [card["registration_number"] for card in more.json()],
                expected + ["SYN-000104"],
            )
            inactive_source = await self.client.get(
                "/companies/SYN-000101/similar", params={"limit": 2}
            )
            self.assertEqual(inactive_source.status_code, 200)
            self.assertEqual(
                [card["registration_number"] for card in inactive_source.json()],
                ["SYN-000099", "SYN-000100"],
            )

    @unittest.skipUnless(
        os.getenv("TEST_DATABASE_URL"), "requires PostgreSQL and pgvector"
    )
    async def test_distinguishes_missing_company_from_empty_recommendations(self):
        await self.use_fixture_database()
        async with app.router.lifespan_context(app):
            missing = await self.client.get("/companies/SYN-000999/similar")
            empty = await self.client.get("/companies/SYN-000105/similar")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual((empty.status_code, empty.json()), (200, []))

    async def test_validation_and_database_error_responses(self):
        pool = Mock()
        pool.connection.side_effect = PoolTimeout("test checkout timed out")
        with patch.object(app.state, "database_pool", pool, create=True):
            bad_id = await self.client.get("/companies/123/similar")
            bad_limit = await self.client.get(_SOURCE, params={"limit": 21})
            self.assertEqual((bad_id.status_code, bad_limit.status_code), (422, 422))

            unavailable = await self.client.get(_SOURCE)
            self.assertEqual(
                (unavailable.status_code, unavailable.json()),
                (503, {"detail": "Database unavailable"}),
            )
