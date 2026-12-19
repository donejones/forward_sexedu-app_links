"""mail.tm provider (public, documented API: https://docs.mail.tm).

Live behaviour is UNVERIFIED (api.mail.tm was blocked in the authoring sandbox).
"""
from __future__ import annotations

import secrets
import string
import time
from typing import Any, Callable, Optional

import requests

from .base import MailError, MailProvider, MailTimeout, Message

BASE_URL = "https://api.mail.tm"
POLL_SECONDS = 5  # mail.tm allows ~8 req/s per IP; we stay far below
HTTP_TIMEOUT = 20


def _members(payload: Any) -> list:
    """mail.tm returns JSON-LD (``hydra:member``) or a plain list depending on Accept."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return payload.get("hydra:member") or payload.get("member") or []
    return []


def _html_to_str(html: Any) -> str:
    if isinstance(html, list):
        return "\n".join(str(h) for h in html)
    return str(html or "")


class MailTm(MailProvider):
    key = "mailtm"
    label = "mail.tm"

    def __init__(
        self,
        session: Optional[requests.Session] = None,
        base_url: str = BASE_URL,
        poll_seconds: float = POLL_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        on_poll: Optional[Callable[[float], None]] = None,
    ):
        self.http = session or requests.Session()
        self.http.headers.setdefault("Accept", "application/ld+json")
        self.http.headers["User-Agent"] = "megadash"
        self.base = base_url.rstrip("/")
        self.poll_seconds = poll_seconds
        self.sleep = sleep
        self.clock = clock
        self.on_poll = on_poll
        self.address = ""
        self.token = ""

    # ---- http ------------------------------------------------------------
    def _req(self, method: str, path: str, **kw) -> Any:
        try:
            resp = self.http.request(method, self.base + path, timeout=HTTP_TIMEOUT, **kw)
        except requests.RequestException as exc:
            raise MailError(f"mail.tm unreachable: {exc.__class__.__name__}") from None
        if resp.status_code == 429:
            raise MailError("mail.tm rate limit hit (HTTP 429); try again later")
        if resp.status_code >= 400:
            detail = ""
            try:
                body = resp.json()
                detail = body.get("hydra:description") or body.get("detail") or body.get("message") or ""
            except ValueError:
                pass
            raise MailError(f"mail.tm {method} {path} failed: HTTP {resp.status_code} {detail}".strip())
        if resp.status_code == 204 or not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            raise MailError(f"mail.tm {path}: response is not JSON") from None

    def _auth(self) -> dict:
        if not self.token:
            raise MailError("no inbox yet: call create_inbox() first")
        return {"Authorization": f"Bearer {self.token}"}

    # ---- MailProvider ------------------------------------------------------
    def create_inbox(self) -> tuple[str, str]:
        domains = [d for d in _members(self._req("GET", "/domains"))
                   if isinstance(d, dict) and d.get("domain") and d.get("isActive", True)]
        if not domains:
            raise MailError("mail.tm returned no active domains")
        domain = domains[0]["domain"]
        alphabet = string.ascii_lowercase + string.digits
        local = "".join(secrets.choice(alphabet) for _ in range(12))
        address = f"{local}@{domain}"
        password = secrets.token_urlsafe(18)
        self._req("POST", "/accounts", json={"address": address, "password": password})
        tok = self._req("POST", "/token", json={"address": address, "password": password}) or {}
        if not tok.get("token"):
            raise MailError("mail.tm did not return a token")
        self.address, self.token = address, tok["token"]
        return address, password

    def list_messages(self) -> list[dict]:
        return [m for m in _members(self._req("GET", "/messages", headers=self._auth())) if isinstance(m, dict)]

    def get_message(self, msg_id: str) -> Message:
        m = self._req("GET", f"/messages/{msg_id}", headers=self._auth()) or {}
        sender = m.get("from") or {}
        return Message(
            id=str(m.get("id", msg_id)),
            subject=m.get("subject") or "",
            sender=sender.get("address", "") if isinstance(sender, dict) else str(sender),
            text=m.get("text") or "",
            html=_html_to_str(m.get("html")),
        )

    def wait_for_message(self, subject_contains: str, timeout: float = 180) -> Message:
        needle = subject_contains.lower()
        deadline = self.clock() + timeout
        while True:
            for m in self.list_messages():
                if needle in (m.get("subject") or "").lower():
                    return self.get_message(m["id"])
            remaining = deadline - self.clock()
            if remaining <= 0:
                raise MailTimeout(f"no e-mail with {subject_contains!r} in the subject after {int(timeout)}s")
            if self.on_poll:
                self.on_poll(remaining)
            self.sleep(min(self.poll_seconds, remaining))
