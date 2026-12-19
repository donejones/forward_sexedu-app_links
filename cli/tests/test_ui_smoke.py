import pytest

from megadash.__main__ import main
from megadash.mega.base import LoginError, MegaError, Quota, join, norm, parent
from megadash.mega.fake import FakeMega, demo_backend
from megadash.store import Account, AccountStore
from megadash.ui.dashboard import Dashboard
from megadash.ui.files import FileManager

ALICE = Account("x", "alice@demo.invalid", "demo-a", "fake")


@pytest.fixture
def demo():
    store = AccountStore(None)
    backend = demo_backend(store)
    return store, backend


# ---- path helpers / fake backend -----------------------------------------

def test_path_helpers():
    assert norm("") == "/" and norm("a//b/") == "/a/b" and norm("/a/../b") == "/b"
    assert join("/", "x") == "/x" and parent("/a/b") == "/a" and parent("/a") == "/"
    assert Quota(5, 20).free == 15 and Quota(5, 20).percent == 25.0


def test_fake_backend_ops(demo, tmp_path):
    _, fake = demo
    names = [e.name for e in fake.list(ALICE, "/")]
    assert names[:3] == ["Docs", "Empty", "Photos"] and names[-1] == "backup.zip"
    used = fake.quota(ALICE).used
    f = tmp_path / "up.txt"
    f.write_bytes(b"hello")
    fake.upload(ALICE, f, "/Docs")
    assert fake.quota(ALICE).used == used + 5
    out = fake.download(ALICE, "/Docs/up.txt", tmp_path / "dl")
    assert out.read_bytes() == b"hello"
    fake.move(ALICE, "/Docs", "/Empty/Docs2")
    assert [e.name for e in fake.list(ALICE, "/Empty/Docs2")] == ["notes.txt", "up.txt"]
    fake.remove(ALICE, "/Empty")
    assert "Empty" not in [e.name for e in fake.list(ALICE, "/")]
    with pytest.raises(LoginError):
        fake.quota(Account("y", "alice@demo.invalid", "wrong"))
    with pytest.raises(MegaError):
        fake.move(ALICE, "/Photos", "/Photos/2025/x")


# ---- dashboard -------------------------------------------------------------

def make_dash(make_prompter, demo, lines, tmp_path, register_fn=None):
    store, backend = demo
    p = make_prompter(lines)
    return Dashboard(store, backend, p, tmp_path / "dl", register_fn=register_fn), p


def test_dashboard_renders_statuses_and_totals(make_prompter, demo, tmp_path):
    dash, p = make_dash(make_prompter, demo, ["q"], tmp_path)
    dash.run()
    out = p.buf.getvalue()
    assert "alice@demo.invalid" in out and "bob@demo.invalid" in out
    assert "OK" in out and "offline" in out
    assert "40.0 GiB" in out  # footer total over the two reachable accounts
    assert "%" in out


def test_dashboard_cache_and_refresh(make_prompter, demo, tmp_path):
    clock = [0.0]
    store, backend = demo
    p = make_prompter(["", "", "r", "q"])
    dash = Dashboard(store, backend, p, tmp_path, clock=lambda: clock[0])
    dash.run()
    logins = [c for c in backend.calls if c[0] == "login"]
    # first render: 3 accounts; two cached renders; "r" -> 3 again
    assert len(logins) == 6


def test_dashboard_add_existing(make_prompter, demo, tmp_path):
    store, backend = demo
    backend.add_account("dave@demo.invalid", "pw-d")
    dash, p = make_dash(make_prompter, demo, ["a", "dave@demo.invalid", "pw-d", "q"], tmp_path)
    dash.run()
    assert store.find_email("dave@demo.invalid").provider == "manual"
    assert "pw-d" not in p.buf.getvalue()


def test_dashboard_add_bad_login_declined(make_prompter, demo, tmp_path):
    store, _ = demo
    dash, p = make_dash(make_prompter, demo, ["a", "eve@demo.invalid", "nope", "n", "q"], tmp_path)
    dash.run()
    assert store.find_email("eve@demo.invalid") is None
    assert "login failed" in p.buf.getvalue()


def test_dashboard_remove(make_prompter, demo, tmp_path):
    store, _ = demo
    dash, _ = make_dash(make_prompter, demo, ["d 3", "y", "q"], tmp_path)
    dash.run()
    assert [a.email for a in store.accounts()] == ["alice@demo.invalid", "bob@demo.invalid"]


def test_dashboard_register_hook(make_prompter, demo, tmp_path):
    called = []

    def reg(prompter):
        called.append(prompter)
        return None

    dash, p = make_dash(make_prompter, demo, ["n", "zz", "q"], tmp_path, register_fn=reg)
    dash.run()
    assert called and "unknown command" in p.buf.getvalue()


# ---- file manager -------------------------------------------------------------

def run_fm(make_prompter, demo, lines, tmp_path):
    store, backend = demo
    acct = store.accounts()[0]
    p = make_prompter(lines)
    fm = FileManager(acct, backend, p, tmp_path / "dl")
    fm.run()
    return fm, p, backend, acct


def test_files_navigate_and_ops(make_prompter, demo, tmp_path):
    local = tmp_path / "hello.txt"
    local.write_text("hi there")
    lines = [
        "3",               # Photos
        "..",
        f"u {local}",      # upload to /
        "m NewDir",
        "rn 1 Docs-renamed",
        "mv 1 /NewDir",    # Docs-renamed -> /NewDir
        "l 1",
        "?",
        "b",
    ]
    fm, p, backend, acct = run_fm(make_prompter, demo, lines, tmp_path)
    out = p.buf.getvalue()
    assert "Path: /Photos" in out and "2025/" in out
    assert "Uploaded hello.txt" in out
    assert "https://mega.nz/" in out
    assert fm.changed
    assert [e.name for e in backend.list(acct, "/NewDir")] == ["Docs-renamed"]
    assert "hello.txt" in [e.name for e in backend.list(acct, "/")]


def test_files_download_and_delete(make_prompter, demo, tmp_path):
    lines = ["g 4", "rm 4", "n", "rm 4", "y", "rm 99", "bogus", "b"]
    fm, p, backend, acct = run_fm(make_prompter, demo, lines, tmp_path)
    out = p.buf.getvalue()
    assert (tmp_path / "dl" / "backup.zip").exists()
    assert "Cancelled." in out and "Deleted /backup.zip" in out
    assert "no entry #99" in out and "unknown command" in out
    assert "backup.zip" not in [e.name for e in backend.list(acct, "/")]


def test_files_errors_are_shown_not_raised(make_prompter, demo, tmp_path):
    lines = ["u /does/not/exist", "m bad/name", "g 1", "b"]
    _, p, _, _ = run_fm(make_prompter, demo, lines, tmp_path)
    out = p.buf.getvalue()
    assert "not a file" in out and "invalid folder name" in out and "folders is not supported" in out


# ---- entry point ---------------------------------------------------------------

def test_main_demo(make_prompter, tmp_path, monkeypatch):
    monkeypatch.setenv("MEGADASH_HOME", str(tmp_path / "home"))
    p = make_prompter(["1", "3", "b", "q"])
    assert main(["--demo", "--download-dir", str(tmp_path)], prompter=p) == 0
    out = p.buf.getvalue()
    assert "Demo mode" in out and "Path: /Photos" in out
    assert not (tmp_path / "home").exists()
