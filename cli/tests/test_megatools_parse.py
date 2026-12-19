"""megatools parsers and command construction.

Fixture strings follow the format strings in the megatools 1.11.1 binary
("%-11s %-11s %d %13s %19s %s", "Total: %s", "megatools reg --verify %s @LINK@", ...).
They are synthetic, not captured from a live account.
"""
import os
import stat
import subprocess
from pathlib import Path

import pytest

from megadash.mega.base import LoginError, MegaError, NotSupportedError, OfflineError
from megadash.mega.megatools import (
    MegatoolsBackend,
    classify_error,
    config_text,
    confirm_key,
    parse_df,
    parse_export,
    parse_ls,
    parse_reg,
    to_remote,
)
from megadash.store import Account

ACCT = Account("id1", "user@example.com", "p@ss word\\x", "manual")

DF_OUT = "Total: 21474836480\nUsed:  1073741824\nFree:  20401094656\n"

LS_OUT = """\
Xc1QzYJA             2             -                     /Root
qcVQhQLT AbCdEfGhIjK 1             - 2024-03-01 10:00:00 /Root/Photos
qcVQhQLU AbCdEfGhIjK 0       4194304 2024-03-02 11:30:00 /Root/Photos/beach.jpg
rdWRiRMV AbCdEfGhIjK 0          1234 2024-03-03 12:00:00 /Root/notes with spaces.txt
sdWRiRMW AbCdEfGhIjK 1             - 2024-03-04 09:15:00 /Root/Docs
Yd2RzZKB             3             -                     /Inbox
Ze3SaALC             4             -                     /Rubbish
tdWRiRMX AbCdEfGhIjK 0            10 2024-03-04 09:16:00 /Rubbish/old.txt
"""

KEY = "A" * 40 + "b-_" + "9" * 50


def test_parse_df():
    q = parse_df(DF_OUT)
    assert q.total == 21474836480 and q.used == 1073741824 and q.free == 20401094656
    with pytest.raises(MegaError):
        parse_df("garbage")


def test_parse_ls_root_children_only():
    entries = parse_ls(LS_OUT, "/")
    assert [(e.name, e.is_dir) for e in entries] == [
        ("Docs", True), ("Photos", True), ("notes with spaces.txt", False)]
    notes = entries[2]
    assert notes.path == "/notes with spaces.txt" and notes.size == 1234
    assert notes.mtime == "2024-03-03 12:00:00"


def test_parse_ls_subdir():
    entries = parse_ls(LS_OUT, "/Photos")
    assert [(e.path, e.size) for e in entries] == [("/Photos/beach.jpg", 4194304)]


def test_parse_ls_with_header_and_junk():
    out = "===================\nHandle Owner T Size Mod. Date Filename\n" + LS_OUT
    assert len(parse_ls(out, "/")) == 3


def test_parse_export_and_reg():
    assert parse_export("https://mega.nz/#!abc!def /Root/x\n") == "https://mega.nz/#!abc!def"
    assert parse_export("https://mega.nz/file/abc#def /Root/x") == "https://mega.nz/file/abc#def"
    with pytest.raises(MegaError):
        parse_export("WARNING: Missing link for /Root/x")
    assert parse_reg("megatools reg --verify Zm9v:YmFy:c3RhdGU= @LINK@\n") == "Zm9v:YmFy:c3RhdGU="
    with pytest.raises(MegaError):
        parse_reg("Registration email was sent")


def test_confirm_key():
    assert confirm_key(f"https://mega.nz/#confirm{KEY}") == KEY
    assert confirm_key(f"https://mega.nz/confirm{KEY}") == KEY
    assert confirm_key(f"  {KEY}\n") == KEY
    with pytest.raises(MegaError):
        confirm_key("https://mega.nz/")


def test_classify_error():
    assert isinstance(classify_error("ERROR: Can't login to mega.nz: Incorrect password"), LoginError)
    assert isinstance(classify_error("ERROR: Can't login to mega.nz: Couldn't resolve host name"), OfflineError)
    e = classify_error("ERROR: Remote file not found: /Root/x")
    assert type(e) is MegaError and str(e) == "Remote file not found: /Root/x"


def test_config_text_escapes():
    txt = config_text(ACCT)
    assert txt.startswith("[Login]\n")
    assert "Password = p@ss word\\\\x" in txt


def test_to_remote():
    assert to_remote("/") == "/Root" and to_remote("a/b") == "/Root/a/b"


# ---- backend with a fake runner -------------------------------------------

class FakeRunner:
    def __init__(self, responses):
        self.responses = list(responses)  # (returncode, stdout, stderr)
        self.calls = []
        self.configs = []

    def __call__(self, argv, capture_output, text, timeout):
        assert capture_output and text
        self.calls.append(argv)
        if "--config" in argv:
            cfg = Path(argv[argv.index("--config") + 1])
            if os.name != "nt":
                assert stat.S_IMODE(cfg.stat().st_mode) == 0o600
            self.configs.append((cfg, cfg.read_text()))
        rc, out, err = self.responses.pop(0)
        if isinstance(rc, type) and issubclass(rc, BaseException):
            raise rc(argv, timeout) if rc is subprocess.TimeoutExpired else rc()
        return subprocess.CompletedProcess(argv, rc, out, err)


def test_quota_uses_private_config_file():
    r = FakeRunner([(0, DF_OUT, "")])
    q = MegatoolsBackend(runner=r).quota(ACCT)
    assert q.used == 1073741824
    argv = r.calls[0]
    assert argv[:2] == ["megatools", "df"] and "--no-ask-password" in argv
    assert ACCT.password not in " ".join(argv)
    cfg, content = r.configs[0]
    assert "Username = user@example.com" in content
    assert not cfg.exists()  # deleted after the call


def test_list_and_simple_commands(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x")
    r = FakeRunner([(0, LS_OUT, "")] + [(0, "", "")] * 4 + [(0, "https://mega.nz/#!a!b /Root/a.txt", "")])
    b = MegatoolsBackend(runner=r)
    assert len(b.list(ACCT, "/")) == 3
    b.upload(ACCT, f, "/Docs")
    b.download(ACCT, "/a.txt", tmp_path / "dl")
    b.mkdir(ACCT, "/New")
    b.remove(ACCT, "/New")
    assert b.export_link(ACCT, "/a.txt") == "https://mega.nz/#!a!b"
    subs = [c[1] for c in r.calls]
    assert subs == ["ls", "put", "get", "mkdir", "rm", "export"]
    assert r.calls[0][-2:] == ["-l", "/Root"]
    assert r.calls[1][-2:] == ["/Root/Docs", str(f)]
    assert r.calls[2][-1] == "/Root/a.txt"


def test_errors_mapped_and_password_scrubbed():
    b = MegatoolsBackend(runner=FakeRunner([(1, "", f"ERROR: Can't login to mega.nz: bad {ACCT.password}")]))
    with pytest.raises(LoginError) as ei:
        b.quota(ACCT)
    assert ACCT.password not in str(ei.value)

    b = MegatoolsBackend(runner=FakeRunner([(FileNotFoundError, "", "")]))
    with pytest.raises(MegaError, match="not found"):
        b.quota(ACCT)

    b = MegatoolsBackend(runner=FakeRunner([(subprocess.TimeoutExpired, "", "")]))
    with pytest.raises(OfflineError):
        b.quota(ACCT)


def test_register_and_verify():
    r = FakeRunner([(0, "megatools reg --verify ST:AT:E @LINK@\n", ""), (0, "Account registered successfully!", "")])
    b = MegatoolsBackend(runner=r)
    state = b.register("Me", "new@example.com", "pw123")
    assert state == "ST:AT:E"
    assert r.calls[0][:4] == ["megatools", "reg", "--scripted", "--register"]
    b.verify(state, f"https://mega.nz/confirm{KEY}")
    assert r.calls[1] == ["megatools", "reg", "--verify", "ST:AT:E", KEY]


def test_move_is_get_put_rm(tmp_path, monkeypatch):
    ls_root = LS_OUT

    def runner(argv, capture_output, text, timeout):
        sub = argv[1]
        calls.append(sub)
        if sub == "ls":
            return subprocess.CompletedProcess(argv, 0, ls_root, "")
        if sub == "get":
            local_dir = Path(argv[argv.index("--path") + 1])
            (local_dir / "notes with spaces.txt").write_text("data")
            return subprocess.CompletedProcess(argv, 0, "", "")
        if sub == "put":
            uploaded.append(Path(argv[-1]).name)
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    calls, uploaded = [], []
    b = MegatoolsBackend(runner=runner)
    assert b.move_note()
    b.move(ACCT, "/notes with spaces.txt", "/Docs/renamed.txt")
    assert calls == ["ls", "ls", "get", "put", "rm"]
    assert uploaded == ["renamed.txt"]
    with pytest.raises(NotSupportedError):
        b.move(ACCT, "/Docs", "/Photos/Docs")


def test_move_keeps_source_when_upload_fails(tmp_path):
    seq = []

    def runner(argv, capture_output, text, timeout):
        sub = argv[1]
        seq.append(sub)
        if sub == "ls":
            return subprocess.CompletedProcess(argv, 0, LS_OUT, "")
        if sub == "get":
            Path(argv[argv.index("--path") + 1], "notes with spaces.txt").write_text("d")
            return subprocess.CompletedProcess(argv, 0, "", "")
        if sub == "put":
            return subprocess.CompletedProcess(argv, 1, "", "ERROR: Upload failed for 'x': over quota")
        return subprocess.CompletedProcess(argv, 0, "", "")

    with pytest.raises(MegaError):
        MegatoolsBackend(runner=runner).move(ACCT, "/notes with spaces.txt", "/Docs/notes with spaces.txt")
    assert "rm" not in seq
