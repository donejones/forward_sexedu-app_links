"""mail.chatgpt.org.uk provider - NOT IMPLEMENTED.

The site's API is undocumented and could not be inspected (the host was blocked
in the authoring sandbox). Endpoints must not be guessed; implement this once
someone has looked at the site's real network calls.
"""
from __future__ import annotations

from .base import MailProvider, Message


class ChatGptUkMail(MailProvider):
    key = "chatgptuk"
    label = "mail.chatgpt.org.uk (not implemented yet)"

    def create_inbox(self) -> tuple[str, str]:
        raise NotImplementedError(
            "mail.chatgpt.org.uk is not supported yet: its API has not been verified. "
            "Use mail.tm instead."
        )

    def wait_for_message(self, subject_contains: str, timeout: float = 180) -> Message:
        raise NotImplementedError("mail.chatgpt.org.uk is not supported yet")
