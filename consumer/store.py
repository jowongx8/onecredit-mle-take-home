"""Persist company snapshots and rejected events in PostgreSQL."""

from collections.abc import Awaitable, Callable

from pgvector import Vector
from psycopg import AsyncConnection

from consumer.events import CompanyStrikeOff, CompanyUpsert

# Break equal-timestamp ties deterministically using bytewise snapshot ordering.
_FRESH_SNAPSHOT = """
    companies.snapshot_updated_at IS NULL
    OR %(updated_at)s > companies.snapshot_updated_at
    OR (%(updated_at)s = companies.snapshot_updated_at AND
        ARRAY[%(company_name)s, %(state)s, %(industry)s, %(description)s]::text[] COLLATE "C"
        < ARRAY[companies.company_name, companies.state, companies.industry, companies.nature_of_business])
"""


def collapse_repeated_description(text: str) -> str:
    """Keep the first of identical whole-description copies, ignoring case and whitespace."""
    words = text.split()
    folded = [word.casefold() for word in words]
    for size in range(1, len(words) // 2 + 1):
        copies, remainder = divmod(len(words), size)
        if remainder:
            continue
        first_folded = folded[:size]
        if any(
            folded[start : start + size] != first_folded
            for start in range(size, len(words), size)
        ):
            continue
        first_copy = words[:size]
        word_count = sum(any(char.isalnum() for char in word) for word in first_copy)
        if word_count == 0 or (word_count == 1 and copies < 3):
            return text
        return " ".join(first_copy)
    return text


async def upsert_company(
    connection: AsyncConnection,
    event: CompanyUpsert,
    embed: Callable[[str], Awaitable[Vector]],
) -> bool:
    """Apply a fresh snapshot and return whether the row changed."""
    description = (event.nature_of_business or "").strip() or None
    if description is not None:
        description = collapse_repeated_description(description)

    params = {
        "number": event.registration_number,
        "updated_at": event.updated_at,
        "company_name": event.company_name,
        "state": event.state,
        "industry": event.industry,
        "description": description,
    }
    cursor = await connection.execute(
        f"""SELECT 1 FROM companies
            WHERE registration_number = %(number)s AND NOT ({_FRESH_SNAPSHOT})""",
        params,
    )
    if await cursor.fetchone() is not None:
        return False

    embedding = await embed(description) if description is not None else None
    cursor = await connection.execute(
        f"""
        INSERT INTO companies (
            registration_number, updated_at, snapshot_updated_at, is_active, company_name, state,
            industry, nature_of_business, embedding
        )
        VALUES (%(number)s, %(updated_at)s, %(updated_at)s, TRUE, %(company_name)s, %(state)s,
                %(industry)s, %(description)s, %(embedding)s)
        ON CONFLICT (registration_number) DO UPDATE SET
            updated_at = GREATEST(companies.updated_at, EXCLUDED.updated_at),
            is_active = companies.is_active OR EXCLUDED.updated_at > companies.updated_at,
            snapshot_updated_at = EXCLUDED.snapshot_updated_at,
            company_name = EXCLUDED.company_name,
            state = EXCLUDED.state,
            industry = EXCLUDED.industry,
            nature_of_business = EXCLUDED.nature_of_business,
            embedding = EXCLUDED.embedding
        WHERE {_FRESH_SNAPSHOT}
        """,
        {**params, "embedding": embedding},
    )
    return cursor.rowcount == 1


async def strike_off_company(
    connection: AsyncConnection, event: CompanyStrikeOff
) -> bool:
    """Apply a fresh strike-off while retaining any existing company details."""
    cursor = await connection.execute(
        """
        INSERT INTO companies (registration_number, updated_at, is_active)
        VALUES (%s, %s, FALSE)
        ON CONFLICT (registration_number) DO UPDATE SET
            updated_at = EXCLUDED.updated_at,
            is_active = EXCLUDED.is_active
        WHERE EXCLUDED.updated_at > companies.updated_at
           OR (EXCLUDED.updated_at = companies.updated_at AND companies.is_active)
        """,
        (event.registration_number, event.updated_at),
    )
    return cursor.rowcount == 1


async def record_rejected_event(
    connection: AsyncConnection, message_id: str, raw_payload: bytes, reason: str
) -> None:
    """Record the original invalid message, once per AMQP message ID."""
    await connection.execute(
        """
        INSERT INTO rejected_events (message_id, raw_payload, reason)
        VALUES (%s, %s, %s)
        ON CONFLICT (message_id) DO NOTHING
        """,
        (message_id, raw_payload, reason),
    )
