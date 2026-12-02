import json
import unittest
from datetime import UTC, datetime

from consumer.events import (
    CompanyStrikeOff,
    CompanyUpsert,
    EventValidationError,
    parse_event,
)


def upsert(**fields):
    return json.dumps(
        {
            "type": "company-upserted",
            "registrationNumber": "SYN-000123",
            "updatedAt": "2026-08-14T09:00:00+08:00",
            "data": {},
            **fields,
        }
    ).encode()


class EventParsingTests(unittest.TestCase):
    def test_normalizes_upsert_and_optional_metadata(self):
        body = upsert(
            registrationNumber=" syn-000123 ",
            data={
                "companyName": " Cafe Co ",
                "natureOfBusiness": " Baking ",
                "state": " kUaLa  LUMPUR ",
                "industry": " Food ",
            },
        )
        expected = CompanyUpsert(
            "SYN-000123",
            datetime(2026, 8, 14, 1, tzinfo=UTC),
            "Cafe Co",
            "Baking",
            "Kuala Lumpur",
            "Food",
        )
        self.assertEqual(parse_event(body), expected)

    def test_parses_strike_off_without_data(self):
        body = (
            b'{"type":"company-struck-off","registrationNumber":"syn-000123",'
            b'"updatedAt":"2026-08-14T01:00:00Z"}'
        )
        expected = CompanyStrikeOff("SYN-000123", datetime(2026, 8, 14, 1, tzinfo=UTC))
        self.assertEqual(parse_event(body), expected)

    def test_normalizes_timestamps_to_utc(self):
        for source in (
            1786669200123,
            "2026-08-14T09:00:00.123",
            "2026-08-14T09:00:00.123+08:00",
        ):
            with self.subTest(source=source):
                instant = parse_event(upsert(updatedAt=source)).updated_at
                self.assertEqual(
                    instant.isoformat(), "2026-08-14T01:00:00.123000+00:00"
                )

    def test_preserves_unknown_state_and_nullable_metadata(self):
        event = parse_event(
            upsert(
                data={"state": " north  Borneo ", "industry": " ", "companyName": None}
            )
        )
        self.assertEqual(
            (event.state, event.industry, event.company_name, event.nature_of_business),
            ("north  Borneo", None, None, None),
        )
        self.assertIsNone(parse_event(upsert()).state)

    def test_rejects_invalid_deliveries(self):
        cases = (
            b"{",
            b"null",
            upsert(type="company-deleted"),
            upsert(registrationNumber=123),
            b'{"type":"company-upserted","registrationNumber":"SYN-000123","data":{}}',
            upsert(data="companyName=Foo; state=Perak"),
            upsert(data={"industry": 42}),
        )
        for body in cases:
            with self.subTest(body=body), self.assertRaises(EventValidationError):
                parse_event(body)
