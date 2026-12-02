"""Canonical registration numbers shared by ingestion and recommendation lookup."""

import re

_REGISTRATION_NUMBER = re.compile(r"SYN-[0-9]{6}")


def normalize_registration_number(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("registrationNumber must be a string")

    registration_number = value.strip().upper()
    if not _REGISTRATION_NUMBER.fullmatch(registration_number):
        raise ValueError("registrationNumber must be SYN- followed by six ASCII digits")

    return registration_number
