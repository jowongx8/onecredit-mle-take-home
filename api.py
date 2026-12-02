"""Serve company recommendations from stored business-description vectors."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated, TypedDict

from fastapi import FastAPI, HTTPException, Query, Request
from pgvector.psycopg import register_vector_async
from psycopg import OperationalError
from psycopg_pool import AsyncConnectionPool

from config import get_database_url
from identifiers import normalize_registration_number

_LOG = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    async with AsyncConnectionPool(
        get_database_url(),
        min_size=1,
        max_size=4,
        open=False,
        kwargs={"autocommit": True},
        configure=register_vector_async,
        timeout=1.0,
    ) as pool:
        app.state.database_pool = pool
        yield


app = FastAPI(title="Company Recommendations", lifespan=lifespan)


class Recommendation(TypedDict):
    registration_number: str
    company_name: str | None
    industry: str | None
    state: str | None


@app.get("/companies/{registration_number}/similar")
async def similar_companies(
    request: Request,
    registration_number: str,
    limit: Annotated[int, Query(ge=1, le=20)] = 4,
) -> list[Recommendation]:
    try:
        registration_number = normalize_registration_number(registration_number)
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    try:
        async with request.app.state.database_pool.connection() as database:
            cursor = await database.execute(
                "SELECT embedding FROM companies WHERE registration_number = %s",
                (registration_number,),
            )
            source = await cursor.fetchone()
            if source is None:
                raise HTTPException(status_code=404, detail="Company not found")
            if source[0] is None:
                return []

            cursor = await database.execute(
                """
                SELECT registration_number, company_name, industry, state
                FROM companies
                WHERE registration_number <> %s AND embedding IS NOT NULL
                  AND is_active = TRUE
                ORDER BY embedding <=> %s, registration_number
                LIMIT %s
                """,
                (registration_number, source[0], limit),
            )
            return [
                Recommendation(
                    registration_number=number,
                    company_name=name,
                    industry=industry,
                    state=state,
                )
                for number, name, industry, state in await cursor.fetchall()
            ]
    except OperationalError as error:
        _LOG.exception("Database operation failed")
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        ) from error
