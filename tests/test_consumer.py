import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from psycopg import OperationalError

import consumer.__main__ as worker

_UPSERT = (
    b'{"type":"company-upserted","registrationNumber":"SYN-000123",'
    b'"updatedAt":0,"data":{"natureOfBusiness":"Cafe"}}'
)
_STRIKE_OFF = (
    b'{"type":"company-struck-off","registrationNumber":"SYN-000123","updatedAt":1}'
)


def delivery(body):
    return SimpleNamespace(body=body, message_id="m", ack=AsyncMock())


class ConsumerTests(unittest.IsolatedAsyncioTestCase):
    async def test_ack_follows_applied_or_skipped_write(self):
        for body, operation, applied in (
            (_UPSERT, "upsert_company", True),
            (_UPSERT, "upsert_company", False),
            (_STRIKE_OFF, "strike_off_company", False),
        ):
            with self.subTest(operation=operation, applied=applied):
                message = delivery(body)

                async def persist(*args, message=message, applied=applied):
                    message.ack.assert_not_called()
                    return applied

                with patch.object(worker, operation, side_effect=persist) as write:
                    await worker.process_message(message, None, Mock())
                write.assert_awaited_once()
                message.ack.assert_awaited_once()

    async def test_processing_failure_leaves_delivery_unacknowledged(self):
        db = AsyncMock()
        db.execute.return_value.fetchone.return_value = None
        model = Mock(
            embed_nonblank=AsyncMock(side_effect=RuntimeError("inference failed"))
        )
        message = delivery(_UPSERT)
        with (
            patch.object(worker, "record_rejected_event") as reject,
            self.assertRaises(RuntimeError),
        ):
            await worker.process_message(message, db, model)
        model.embed_nonblank.assert_awaited_once_with("Cafe")
        reject.assert_not_awaited()
        message.ack.assert_not_called()

        db.execute.side_effect = OperationalError("database offline")
        invalid = delivery(b"{")
        with self.assertRaises(OperationalError):
            await worker.process_message(invalid, db, model)
        invalid.ack.assert_not_called()
