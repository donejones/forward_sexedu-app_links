"""Account store: a JSON file with mode 0600.

Passwords are stored in plaintext in v1 (see README). The store refuses to read
a file that is readable by group or others.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import config

PROVIDERS = ("mailtm", "chatgptuk", "manual", "fake")


class InsecureStoreError(Exception):
    """The account file has group/world permissions."""


@dataclass
class Account:
    id: str
    email: str
    password: str = field(repr=False)
    provider: str = "manual"
    created: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class AccountStore:
    """Holds accounts in memory and persists them to ``path``.

    ``path=None`` gives a purely in-memory store (used by ``--demo`` and tests).
    """

    def __init__(self, path: Path | None = None):
        self.path = path
        self._accounts: list[Account] = []
        if path is not None:
            self._load()

    @classmethod
    def default(cls) -> "AccountStore":
        config.ensure_data_dir()
        return cls(config.accounts_path())

    def _load(self) -> None:
        assert self.path is not None
        if not self.path.exists():
            return
        if not config.is_private(self.path):
            raise InsecureStoreError(
                f"{self.path} is readable by other users. "
                f"Fix it with: chmod 600 {self.path}"
            )
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        items = raw.get("accounts", []) if isinstance(raw, dict) else raw
        self._accounts = [Account(**item) for item in items]

    def save(self) -> None:
        if self.path is None:
            return
        payload = {"version": 1, "accounts": [asdict(a) for a in self._accounts]}
        config.write_private(self.path, json.dumps(payload, indent=2))

    def accounts(self) -> list[Account]:
        return list(self._accounts)

    def get(self, account_id: str) -> Account | None:
        return next((a for a in self._accounts if a.id == account_id), None)

    def find_email(self, email: str) -> Account | None:
        email = email.strip().lower()
        return next((a for a in self._accounts if a.email.lower() == email), None)

    def add(self, email: str, password: str, provider: str = "manual") -> Account:
        email = email.strip()
        if not email or "@" not in email:
            raise ValueError("invalid e-mail address")
        if not password:
            raise ValueError("password must not be empty")
        if provider not in PROVIDERS:
            raise ValueError(f"unknown provider {provider!r}")
        if self.find_email(email):
            raise ValueError(f"{email} is already in the store")
        acct = Account(uuid.uuid4().hex[:8], email, password, provider, _now())
        self._accounts.append(acct)
        self.save()
        return acct

    def remove(self, account_id: str) -> Account:
        acct = self.get(account_id)
        if acct is None:
            raise KeyError(account_id)
        self._accounts.remove(acct)
        self.save()
        return acct
