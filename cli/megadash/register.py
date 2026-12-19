"""Registration of ONE new Mega account with a disposable inbox.

Scope (see PLAN.md section 2): one account per user action, no loops, no retries,
no CAPTCHA solving or evasion of any kind. Any failure aborts with the provider's
error message.
"""
from __future__ import annotations

import html
import re
import secrets
from typing import Callable, Optional

from .mail.base import MailError, MailProvider, Message
from .mega.base import MegaBackend, MegaError
from .store import Account, AccountStore

SUBJECT = "MEGA"  # megatools expects the "MEGA Signup" e-mail
TIMEOUT = 180

_LINK_RE = re.compile(r"https://mega(?:\.co)?\.nz/#?confirm[A-Za-z0-9_-]+")

TOS_NOTE = (
    "Mega's terms of service do not allow creating multiple accounts to get extra free "
    "storage. megadash registers one account per request and does not retry."
)


class RegistrationError(Exception):
    pass


def generate_password(length: int = 24) -> str:
    return secrets.token_urlsafe(length)[:length]


def extract_confirm_link(msg: Message) -> str:
    for body in (msg.text, html.unescape(msg.html)):
        m = _LINK_RE.search(body or "")
        if m:
            return m.group(0)
    raise RegistrationError(f"no confirmation link found in e-mail {msg.subject!r}")


def register_account(
    store: AccountStore,
    backend: MegaBackend,
    provider: MailProvider,
    name: str,
    log: Callable[[str], None] = lambda _m: None,
    timeout: float = TIMEOUT,
) -> Account:
    """Run the whole flow once. Raises RegistrationError on any failure."""
    step = "creating inbox"
    try:
        address, _secret = provider.create_inbox()
        log(f"Inbox: {address}")
        password = generate_password()
        step = "registering at Mega"
        state = backend.register(name, address, password)
        log("Mega accepted the registration; waiting for the confirmation e-mail…")
        step = "waiting for e-mail"
        msg = provider.wait_for_message(SUBJECT, timeout=timeout)
        link = extract_confirm_link(msg)
        log("Confirmation e-mail received; verifying…")
        step = "verifying"
        backend.verify(state, link)
        step = "saving"
        return store.add(address, password, provider.key)
    except NotImplementedError as exc:
        raise RegistrationError(str(exc)) from None
    except (MailError, MegaError, ValueError) as exc:
        raise RegistrationError(f"{step} failed: {exc}") from None


ProviderFactory = Callable[[], MailProvider]


def interactive_register(
    prompter,
    store: AccountStore,
    backend: MegaBackend,
    providers: dict[str, tuple[str, ProviderFactory]],
    default: str = "mailtm",
    timeout: float = TIMEOUT,
) -> Optional[Account]:
    """Dashboard hook for the ``n`` key."""
    prompter.info(f"[yellow]{TOS_NOTE}[/yellow]")
    key = prompter.choose("Mail provider", [(k, label) for k, (label, _) in providers.items()], default)
    name = prompter.ask("Name for the Mega account", "megadash user")
    if not prompter.confirm("Register one new Mega account now?", default=True):
        return None
    provider = providers[key][1]()
    try:
        with prompter.console.status("Registering…") as status:
            acct = register_account(
                store, backend, provider, name,
                log=lambda m: (status.update(m), prompter.info(m)),
                timeout=timeout,
            )
    except RegistrationError as exc:
        prompter.error(exc)
        return None
    return acct
