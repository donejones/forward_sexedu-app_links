from unittest import mock

import pytest
import requests

from megadash.mail.base import MailError, MailTimeout
from megadash.mail.chatgptuk import ChatGptUkMail
from megadash.mail.mailtm import MailTm
from megadash.mail.tempmail import TempMailOrg


def resp(status=200, payload=None):
    r = mock.Mock()
    r.status_code = status
    r.content = b"x" if payload is not None else b""
    r.json.return_value = payload
    return r


class Routes:
    """Tiny router standing in for requests.Session.request."""

    def __init__(self, table):
        self.table = table  # (method, path) -> list of responses (popped) or one response
        self.calls = []

    def __call__(self, method, url, timeout=None, **kw):
        path = url.replace("https://api.mail.tm", "")
        self.calls.append((method, path, kw))
        r = self.table[(method, path)]
        return r.pop(0) if isinstance(r, list) else r


def make(table, **kw):
    session = requests.Session()
    routes = Routes(table)
    session.request = routes
    clock = [0.0]
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        clock[0] += s

    m = MailTm(session=session, sleep=sleep, clock=lambda: clock[0], **kw)
    return m, routes, sleeps


DOMAINS = {"hydra:member": [{"domain": "off.example", "isActive": False}, {"domain": "box.example", "isActive": True}]}


def test_create_inbox_flow():
    m, routes, _ = make({
        ("GET", "/domains"): resp(200, DOMAINS),
        ("POST", "/accounts"): resp(201, {"id": "a1"}),
        ("POST", "/token"): resp(200, {"token": "TOK", "id": "a1"}),
    })
    address, secret = m.create_inbox()
    assert address.endswith("@box.example") and len(address.split("@")[0]) == 12
    assert secret and m.token == "TOK"
    post_acc = routes.calls[1][2]["json"]
    assert post_acc == {"address": address, "password": secret}
    assert m.http.headers["User-Agent"] == "megadash"


def test_plain_list_domains_supported():
    m, _, _ = make({
        ("GET", "/domains"): resp(200, [{"domain": "plain.example"}]),
        ("POST", "/accounts"): resp(201, {}),
        ("POST", "/token"): resp(200, {"token": "T"}),
    })
    assert m.create_inbox()[0].endswith("@plain.example")


def test_wait_for_message_polls_until_match():
    msgs_empty = resp(200, {"hydra:member": []})
    msgs_other = resp(200, {"hydra:member": [{"id": "m0", "subject": "Welcome"}]})
    msgs_match = resp(200, {"hydra:member": [{"id": "m0", "subject": "Welcome"},
                                             {"id": "m1", "subject": "MEGA Signup"}]})
    full = resp(200, {"id": "m1", "subject": "MEGA Signup", "from": {"address": "welcome@mega.nz"},
                      "text": "click https://mega.nz/#confirmABC", "html": ["<a>x</a>", "<b>y</b>"]})
    m, routes, sleeps = make({
        ("GET", "/messages"): [msgs_empty, msgs_other, msgs_match],
        ("GET", "/messages/m1"): full,
    })
    m.token = "TOK"
    msg = m.wait_for_message("mega", timeout=60)
    assert msg.sender == "welcome@mega.nz" and "confirmABC" in msg.text
    assert msg.html == "<a>x</a>\n<b>y</b>"
    assert sleeps == [5, 5]
    assert routes.calls[0][2]["headers"] == {"Authorization": "Bearer TOK"}


def test_wait_for_message_timeout():
    m, routes, sleeps = make({("GET", "/messages"): resp(200, {"hydra:member": []})}, poll_seconds=5)
    m.token = "T"
    with pytest.raises(MailTimeout):
        m.wait_for_message("MEGA", timeout=12)
    assert sleeps == [5, 5, 2]
    assert len(routes.calls) == 4


def test_errors():
    m, _, _ = make({("GET", "/domains"): resp(429, {})})
    with pytest.raises(MailError, match="rate limit"):
        m.create_inbox()

    m, _, _ = make({
        ("GET", "/domains"): resp(200, DOMAINS),
        ("POST", "/accounts"): resp(422, {"hydra:description": "address: This value is already used."}),
    })
    with pytest.raises(MailError, match="already used"):
        m.create_inbox()

    m, _, _ = make({("GET", "/domains"): resp(200, {"hydra:member": []})})
    with pytest.raises(MailError, match="no active domains"):
        m.create_inbox()

    session = requests.Session()
    session.request = mock.Mock(side_effect=requests.ConnectionError("boom"))
    with pytest.raises(MailError, match="unreachable"):
        MailTm(session=session).create_inbox()

    with pytest.raises(MailError, match="create_inbox"):
        MailTm(session=requests.Session()).list_messages()


def test_stub_providers_raise_clearly():
    for cls in (ChatGptUkMail, TempMailOrg):
        with pytest.raises(NotImplementedError, match="not supported"):
            cls().create_inbox()
