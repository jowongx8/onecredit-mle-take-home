"""Consume company events from RabbitMQ and persist their results."""

import asyncio
import logging

import aio_pika
from aio_pika.abc import AbstractIncomingMessage
from psycopg import AsyncConnection

from config import configure_logging, get_database_url, get_rabbitmq_url
from consumer.embeddings import DescriptionEmbedder
from consumer.events import CompanyUpsert, EventValidationError, parse_event
from consumer.store import record_rejected_event, strike_off_company, upsert_company
from database import connect_database

_QUEUE = "company-events"
_LOG = logging.getLogger(__name__)


async def process_message(
    message: AbstractIncomingMessage,
    database: AsyncConnection,
    embedder: DescriptionEmbedder,
) -> None:
    body = message.body
    message_id = message.message_id
    try:
        event = parse_event(body)
    except EventValidationError as error:
        if not message_id:
            raise RuntimeError("Invalid delivery has no AMQP message_id") from error
        reason = str(error)
        await record_rejected_event(database, message_id, body, reason)
        _LOG.warning(
            "Recorded rejected event message_id=%s reason=%s", message_id, reason
        )
    else:
        if isinstance(event, CompanyUpsert):
            applied = await upsert_company(database, event, embedder.embed_nonblank)
            action = "upsert"
        else:
            applied = await strike_off_company(database, event)
            action = "strike-off"
        outcome = "Applied" if applied else "Skipped stale or duplicate"
        _LOG.debug(
            "%s %s registration_number=%s message_id=%s",
            outcome,
            action,
            event.registration_number,
            message_id,
        )

    await message.ack()


async def consume(database_url: str, rabbitmq_url: str) -> None:
    async with connect_database(database_url) as database:
        embedder = await asyncio.to_thread(DescriptionEmbedder)
        async with await aio_pika.connect(rabbitmq_url) as connection:
            channel = await connection.channel()
            await channel.set_qos(prefetch_count=1)
            queue = await channel.declare_queue(_QUEUE, passive=True)
            async with queue.iterator(no_ack=False) as messages:
                _LOG.info("Consuming from %s", _QUEUE)
                async for message in messages:
                    try:
                        await process_message(message, database, embedder)
                    except Exception:
                        _LOG.exception(
                            "Failed to process event message_id=%s",
                            message.message_id,
                        )
                        raise

            raise RuntimeError(f"RabbitMQ delivery stream closed for {_QUEUE}")


def main() -> None:
    configure_logging()
    try:
        asyncio.run(consume(get_database_url(), get_rabbitmq_url()))
    except KeyboardInterrupt:
        _LOG.info("Consumer stopped")


if __name__ == "__main__":
    main()
