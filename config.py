"""Resolve connection URLs and configure worker logging."""

import logging
import os


def get_database_url() -> str:
    port = os.environ.get("POSTGRES_PORT", "5432")
    return os.environ.get(
        "DATABASE_URL",
        f"postgresql://postgres:postgres@127.0.0.1:{port}/companies",
    )


def get_rabbitmq_url() -> str:
    port = os.environ.get("RABBITMQ_PORT", "5672")
    return os.environ.get(
        "RABBITMQ_URL",
        f"amqp://guest:guest@127.0.0.1:{port}/",
    )


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s %(message)s",
    )
