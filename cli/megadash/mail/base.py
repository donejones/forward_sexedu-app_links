"""Disposable-mail provider interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


class MailError(Exception):
    """The mail provider rejected a request or returned something unexpected."""


class MailTimeout(MailError):
    """No matching message arrived in time."""


@dataclass
class Message:
    id: str
    subject: str
    sender: str
    text: str
    html: str


class MailProvider(ABC):
    #: value stored in Account.provider
    key: str = ""
    #: human readable name
    label: str = ""

    @abstractmethod
    def create_inbox(self) -> tuple[str, str]:
        """Create a new inbox. Returns (address, secret)."""

    @abstractmethod
    def wait_for_message(self, subject_contains: str, timeout: float = 180) -> Message:
        """Poll the inbox created by :meth:`create_inbox` until a message whose
        subject contains ``subject_contains`` (case-insensitive) arrives."""
