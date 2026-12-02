set shell := ["bash", "-euo", "pipefail", "-c"]

default: setup

# Install the producer's dependencies.
setup:
    uv sync --locked

# Start Postgres (with pgvector) and RabbitMQ, and wait until both are healthy.
up:
    docker compose up -d --wait

# Stop everything and delete the volumes.
down:
    docker compose down -v

# Replay the registry feed onto the company-events queue.
publish:
    uv run python -m producer.publish

# Start the RabbitMQ consumer.
consumer:
    uv run python -m consumer

# Start the recommendation API.
api:
    uv run uvicorn api:app --host 127.0.0.1 --port 8000

# Run tests against PostgreSQL.
test:
    TEST_DATABASE_URL="${TEST_DATABASE_URL:-postgresql://postgres:postgres@127.0.0.1:${POSTGRES_PORT:-5432}/companies}" \
        uv run --locked python -m unittest discover -s tests -v
