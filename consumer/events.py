"""Parse registry message bodies into normalized company events."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Never

from identifiers import normalize_registration_number as _normalize_registration_number

_ISO_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt ][0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:[.,][0-9]+)?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3])(?::?[0-5][0-9])?)?"
)
_SOURCE_TIMEZONE = timezone(timedelta(hours=8))
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_CANONICAL_STATES = {
    name.casefold(): name
    for name in (
        "Johor",
        "Kedah",
        "Kelantan",
        "Kuala Lumpur",
        "Labuan",
        "Melaka",
        "Negeri Sembilan",
        "Pahang",
        "Perak",
        "Perlis",
        "Pulau Pinang",
        "Putrajaya",
        "Sabah",
        "Sarawak",
        "Selangor",
        "Terengganu",
    )
}


class EventValidationError(ValueError):
    """The message body permanently violates the registry contract."""


@dataclass(frozen=True)
class CompanyUpsert:
    registration_number: str
    updated_at: datetime
    company_name: str | None
    nature_of_business: str | None
    state: str | None
    industry: str | None


@dataclass(frozen=True)
class CompanyStrikeOff:
    registration_number: str
    updated_at: datetime


type CompanyEvent = CompanyUpsert | CompanyStrikeOff


def normalize_registration_number(value: object) -> str:
    """Normalize a registration number according to the registry contract."""
    try:
        return _normalize_registration_number(value)
    except (TypeError, ValueError) as error:
        raise EventValidationError(str(error)) from error


def parse_event(body: bytes) -> CompanyEvent:
    """Return a normalized event or raise EventValidationError with the rejection reason."""
    try:
        event = json.loads(body.decode("utf-8"), parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as exc:
        raise EventValidationError("message body must be valid UTF-8 JSON") from exc

    if not isinstance(event, dict):
        raise EventValidationError("message body must be a JSON object")

    event_type = event.get("type")
    if event_type not in ("company-upserted", "company-struck-off"):
        raise EventValidationError(
            "type must be company-upserted or company-struck-off"
        )

    registration_number = normalize_registration_number(event.get("registrationNumber"))
    updated_at = _parse_updated_at(event.get("updatedAt"))
    if event_type == "company-struck-off":
        return CompanyStrikeOff(registration_number, updated_at)

    data = event.get("data")
    if not isinstance(data, dict):
        raise EventValidationError("data must be a JSON object for company-upserted")

    return CompanyUpsert(
        registration_number=registration_number,
        updated_at=updated_at,
        company_name=_parse_text(data.get("companyName"), "companyName"),
        nature_of_business=_parse_text(
            data.get("natureOfBusiness"), "natureOfBusiness"
        ),
        state=_parse_state(data.get("state")),
        industry=_parse_text(data.get("industry"), "industry"),
    )


def _reject_json_constant(value: str) -> Never:
    raise ValueError(f"{value} is not a JSON value")


def _parse_updated_at(value: object) -> datetime:
    try:
        if type(value) is int:
            return _UNIX_EPOCH + timedelta(milliseconds=value)
        if isinstance(value, str) and _ISO_DATETIME.fullmatch(value):
            timestamp = datetime.fromisoformat(value)
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=_SOURCE_TIMEZONE)
            return timestamp.astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise EventValidationError("updatedAt is invalid or out of range") from exc
    raise EventValidationError(
        "updatedAt must be an ISO date-time or integer Unix milliseconds"
    )


def _parse_state(value: object) -> str | None:
    state = _parse_text(value, "state")
    if state is None:
        return None
    return _CANONICAL_STATES.get(" ".join(state.split()).casefold(), state)


def _parse_text(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise EventValidationError(f"{field} must be a string")
    if "\x00" in value:
        raise EventValidationError(f"{field} must not contain NUL characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise EventValidationError(f"{field} must be encodable as UTF-8") from exc
    return value.strip() or None
