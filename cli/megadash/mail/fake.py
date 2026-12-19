"""In-memory mail provider for tests and ``--demo``."""
from __future__ import annotations

import itertools

from .base import MailProvider, MailTimeout, Message


class FakeMailServer:
    def __init__(self):
        self.boxes: dict[str, list[Message]] = {}
        self._ids = itertools.count(1)

    def deliver(self, to: str, subject: str, body: str) -> None:
        self.boxes.setdefault(to.lower(), []).append(
            Message(str(next(self._ids)), subject, "welcome@mega.nz", body, f"<p>{body}</p>")
        )


class FakeMail(MailProvider):
    key = "fake"
    label = "fake inbox (demo)"
    _counter = itertools.count(1)

    def __init__(self, server: FakeMailServer):
        self.server = server
        self.address = ""

    def create_inbox(self) -> tuple[str, str]:
        self.address = f"demo{next(self._counter)}@fake-mail.invalid"
        self.server.boxes.setdefault(self.address, [])
        return self.address, "fake-secret"

    def wait_for_message(self, subject_contains: str, timeout: float = 180) -> Message:
        for msg in self.server.boxes.get(self.address, []):
            if subject_contains.lower() in msg.subject.lower():
                return msg
        raise MailTimeout(f"no message containing {subject_contains!r} for {self.address}")
