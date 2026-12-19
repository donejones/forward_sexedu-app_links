import pytest

from megadash.__main__ import main
from megadash.mail.base import MailTimeout, Message
from megadash.mail.chatgptuk import ChatGptUkMail
from megadash.mail.fake import FakeMail, FakeMailServer
from megadash.mega.fake import FakeMega
from megadash.register import (
    RegistrationError,
    extract_confirm_link,
    generate_password,
    interactive_register,
    register_account,
)
from megadash.store import AccountStore


@pytest.fixture
def world():
    server = FakeMailServer()
    backend = FakeMega(mailer=server.deliver)
    return AccountStore(None), backend, server


def test_happy_path(world):
    store, backend, server = world
    logs = []
    acct = register_account(store, backend, FakeMail(server), "Me", log=logs.append)
    assert acct.provider == "fake" and acct.email.endswith("@fake-mail.invalid")
    assert len(acct.password) == 24
    assert backend.quota(acct).total > 0  # verified -> login works
    assert [c[0] for c in backend.calls if c[0] in ("register", "verify")] == ["register", "verify"]
    assert any("Inbox" in m for m in logs)
    assert acct.password not in " ".join(logs)


def test_no_mail_aborts_without_saving(world):
    store, backend, server = world
    backend.mailer = None  # Mega "never sends" the e-mail
    with pytest.raises(RegistrationError, match="waiting for e-mail failed"):
        register_account(store, backend, FakeMail(server), "Me")
    assert store.accounts() == []
    assert [c[0] for c in backend.calls].count("register") == 1  # no retry


def test_mega_rejects(world):
    store, backend, server = world
    provider = FakeMail(server)
    addr, _ = provider.create_inbox()
    backend.add_account(addr, "x")  # already exists at Mega
    provider.create_inbox = lambda: (addr, "s")
    with pytest.raises(RegistrationError, match="registering at Mega failed"):
        register_account(store, backend, provider, "Me")
    assert store.accounts() == []


def test_not_implemented_provider(world):
    store, backend, _ = world
    with pytest.raises(RegistrationError, match="not supported"):
        register_account(store, backend, ChatGptUkMail(), "Me")
    assert backend.calls == []


@pytest.mark.parametrize("text,html,expected", [
    ("go to https://mega.nz/#confirmAbC-_1 now", "", "https://mega.nz/#confirmAbC-_1"),
    ("", '<a href="https://mega.nz/confirmXyZ9&amp;x">here</a>', "https://mega.nz/confirmXyZ9"),
])
def test_extract_link(text, html, expected):
    assert extract_confirm_link(Message("1", "MEGA Signup", "a", text, html)) == expected


def test_extract_link_missing():
    with pytest.raises(RegistrationError):
        extract_confirm_link(Message("1", "MEGA", "a", "no link", ""))


def test_generate_password_unique():
    assert generate_password() != generate_password()


def test_interactive_register(make_prompter, world):
    store, backend, server = world
    p = make_prompter(["", "Tester", "y"])
    providers = {"fake": ("fake", lambda: FakeMail(server))}
    acct = interactive_register(p, store, backend, providers, default="fake")
    assert acct is not None and store.accounts() == [acct]
    assert "terms of service" in p.buf.getvalue()


def test_interactive_register_cancel_and_failure(make_prompter, world):
    store, backend, server = world
    providers = {"fake": ("fake", lambda: FakeMail(server)), "chatgptuk": ("stub", ChatGptUkMail)}
    p = make_prompter(["fake", "", "n"])
    assert interactive_register(p, store, backend, providers, default="fake") is None
    p = make_prompter(["chatgptuk", "", "y"])
    assert interactive_register(p, store, backend, providers, default="fake") is None
    assert "not supported" in p.buf.getvalue()
    assert store.accounts() == []


def test_demo_register_from_dashboard(make_prompter, tmp_path):
    p = make_prompter(["n", "", "", "y", "q"])
    assert main(["--demo", "--download-dir", str(tmp_path)], prompter=p) == 0
    out = p.buf.getvalue()
    assert "Registered and saved demo" in out
    assert out.count("@fake-mail.invalid") >= 2  # in the message and in the table
