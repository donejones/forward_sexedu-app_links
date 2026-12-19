"""temp-mail.org provider - out of scope for v1.

temp-mail.org has no free public API (it needs a paid RapidAPI key).
"""
from __future__ import annotations

from .base import MailProvider, Message


class TempMailOrg(MailProvider):
    key = "tempmail"
    label = "temp-mail.org (needs RapidAPI key - not supported)"

    def create_inbox(self) -> tuple[str, str]:
        raise NotImplementedError(
            "temp-mail.org needs a paid RapidAPI key and is not supported in v1. Use mail.tm instead."
        )

    def wait_for_message(self, subject_contains: str, timeout: float = 180) -> Message:
        raise NotImplementedError("temp-mail.org is not supported in v1")
