"""Mega backend that shells out to the ``megatools`` CLI.

Written against megatools 1.11.1 (Debian/Ubuntu package). Output formats were
taken from that binary's format strings; live behaviour is UNVERIFIED (see README).

Credentials for login are passed through a temporary ``--config`` file with mode
0600 that is deleted after each call, so they never appear in ``ps``.
``megatools reg`` has no config-file option for the password, so registration
must pass it as an argument (visible in ``ps`` for the few seconds the call runs).
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Optional, Sequence

from ..store import Account
from .base import (
    LoginError,
    MegaBackend,
    MegaError,
    NotSupportedError,
    OfflineError,
    Progress,
    Quota,
    RemoteEntry,
    basename,
    join,
    norm,
    parent,
)

ROOT = "/Root"
SHORT_TIMEOUT = 120

Runner = Callable[..., subprocess.CompletedProcess]

# ---------------------------------------------------------------------------
# Parsers (pure functions, unit-tested against captured output)
# ---------------------------------------------------------------------------

_DF_RE = re.compile(r"^(Total|Used|Free):\s+(\d+)\s*$", re.M)

# "%-11s %-11s %d %13s %19s %s"  -> handle, owner, type, size, mtime, path
_LS_RE = re.compile(
    r"^(?P<handle>\S+)\s+"
    r"(?:(?P<owner>\S{2,})\s+)?"
    r"(?P<type>[0-4])\s+"
    r"(?P<size>\d+|-)\s+"
    r"(?P<mtime>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})?\s*"
    r"(?P<path>/.*?)\s*$"
)
_LINK_RE = re.compile(r"https://mega(?:\.co)?\.nz/\S+")
_REG_RE = re.compile(r"megatools reg --verify (\S+) @LINK@")
_CONFIRM_RE = re.compile(r"(?:#|/)confirm([A-Za-z0-9_-]{20,512})")
_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{80,512}$")

_OFFLINE_HINTS = (
    "couldn't resolve", "could not resolve", "couldn't connect", "failed to connect",
    "timed out", "timeout", "network is unreachable", "server returned 5",
    "ssl", "curl", "connection reset", "eagain", "http post failed",
)
_LOGIN_HINTS = (
    "can't login", "incorrect password", "you must specify your mega.nz",
    "authentication is required", "eblocked", "enoent", "esid", "can't read master key",
)


def parse_df(out: str) -> Quota:
    vals = {k: int(v) for k, v in _DF_RE.findall(out)}
    if "Total" not in vals or "Used" not in vals:
        raise MegaError(f"Unexpected 'megatools df' output: {out.strip()[:200]!r}")
    return Quota(vals["Used"], vals["Total"])


def to_remote(path: str) -> str:
    """Our path (``/a/b``) -> megatools path (``/Root/a/b``)."""
    p = norm(path)
    return ROOT if p == "/" else ROOT + p


def from_remote(path: str) -> Optional[str]:
    """megatools path -> our path, or None if outside /Root."""
    if path == ROOT:
        return "/"
    if path.startswith(ROOT + "/"):
        return norm(path[len(ROOT):])
    return None


def parse_ls(out: str, remote_dir: str) -> list[RemoteEntry]:
    """Parse ``megatools ls -l``; keep only direct children of ``remote_dir``."""
    want = norm(remote_dir)
    entries = []
    for line in out.splitlines():
        m = _LS_RE.match(line)
        if not m:
            continue
        path = from_remote(m["path"])
        if path is None or path == want or parent(path) != want:
            continue
        typ = int(m["type"])
        if typ not in (0, 1):
            continue
        size = int(m["size"]) if m["size"].isdigit() else 0
        entries.append(RemoteEntry(path, basename(path), typ == 1, size, m["mtime"] or ""))
    return sorted(entries, key=lambda e: (not e.is_dir, e.name.lower()))


def parse_export(out: str) -> str:
    m = _LINK_RE.search(out)
    if not m:
        raise MegaError(f"No link in 'megatools export' output: {out.strip()[:200]!r}")
    return m.group(0)


def parse_reg(out: str) -> str:
    m = _REG_RE.search(out)
    if not m:
        raise MegaError(f"Unexpected 'megatools reg' output: {out.strip()[:200]!r}")
    return m.group(1)


def confirm_key(link: str) -> str:
    """Extract the signup key from a confirmation link (``/#confirm…`` or ``/confirm…``)."""
    link = link.strip()
    m = _CONFIRM_RE.search(link)
    if m:
        return m.group(1)
    if _BARE_KEY_RE.match(link):
        return link
    raise MegaError("Could not find a confirmation key in the link")


def classify_error(stderr: str, stdout: str = "") -> MegaError:
    text = (stderr or stdout or "").strip()
    errors = [ln for ln in text.splitlines() if "ERROR" in ln]
    msg = (errors[0] if errors else (text.splitlines() or ["megatools failed"])[0])
    msg = msg.replace("ERROR: ", "").strip()
    low = text.lower()
    if any(h in low for h in _OFFLINE_HINTS):
        return OfflineError(msg)
    if any(h in low for h in _LOGIN_HINTS):
        return LoginError(msg)
    return MegaError(msg)


def _keyfile_escape(value: str) -> str:
    out = value.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")
    if out.startswith(" "):
        out = "\\s" + out[1:]
    return out


def config_text(acct: Account) -> str:
    return (
        "[Login]\n"
        f"Username = {_keyfile_escape(acct.email)}\n"
        f"Password = {_keyfile_escape(acct.password)}\n"
    )


# ---------------------------------------------------------------------------
# Backend
# ---------------------------------------------------------------------------

class MegatoolsBackend(MegaBackend):
    def __init__(self, binary: str = "megatools", runner: Runner = subprocess.run):
        self.binary = binary
        self.runner = runner

    # ---- plumbing -------------------------------------------------------
    def _exec(self, argv: Sequence[str], timeout: Optional[float], secrets: Sequence[str] = ()) -> str:
        try:
            proc = self.runner(list(argv), capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            raise MegaError(
                f"'{self.binary}' not found. Install megatools (e.g. 'apt install megatools' "
                "or 'brew install megatools')."
            ) from None
        except subprocess.TimeoutExpired:
            raise OfflineError(f"megatools {argv[1]} timed out after {timeout}s") from None
        if proc.returncode != 0:
            err = classify_error(proc.stderr or "", proc.stdout or "")
            text = str(err)
            for s in secrets:
                if s:
                    text = text.replace(s, "***")
            raise type(err)(text)
        return proc.stdout or ""

    def _run(self, sub: str, args: Sequence[str], acct: Account, timeout: Optional[float] = SHORT_TIMEOUT) -> str:
        fd, cfg = tempfile.mkstemp(prefix="megadash-", suffix=".ini")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(config_text(acct))
            if os.name != "nt":
                os.chmod(cfg, 0o600)
            argv = [self.binary, sub, "--config", cfg, "--no-ask-password", *args]
            return self._exec(argv, timeout, secrets=(acct.password,))
        finally:
            try:
                os.unlink(cfg)
            except FileNotFoundError:
                pass

    # ---- MegaBackend ------------------------------------------------------
    def quota(self, acct: Account) -> Quota:
        return parse_df(self._run("df", [], acct))

    def list(self, acct: Account, remote_dir: str) -> list[RemoteEntry]:
        return parse_ls(self._run("ls", ["-l", to_remote(remote_dir)], acct), remote_dir)

    def upload(self, acct: Account, local: Path, remote_dir: str, progress: Progress = None) -> None:
        local = Path(local)
        if not local.is_file():
            raise MegaError(f"Local file not found: {local}")
        self._run("put", ["--no-progress", "--path", to_remote(remote_dir), str(local)], acct, timeout=None)
        if progress:
            size = local.stat().st_size
            progress(size, size)

    def download(self, acct: Account, remote: str, local_dir: Path, progress: Progress = None) -> Path:
        local_dir = Path(local_dir)
        local_dir.mkdir(parents=True, exist_ok=True)
        out = local_dir / basename(remote)
        if out.exists():
            raise MegaError(f"File already exists at {out}")
        self._run("get", ["--no-progress", "--path", str(local_dir), to_remote(remote)], acct, timeout=None)
        if progress and out.exists():
            size = out.stat().st_size
            progress(size, size)
        return out

    def mkdir(self, acct: Account, remote: str) -> None:
        self._run("mkdir", [to_remote(remote)], acct)

    def remove(self, acct: Account, remote: str) -> None:
        if norm(remote) == "/":
            raise MegaError("Refusing to remove the root folder")
        self._run("rm", [to_remote(remote)], acct)

    def move_note(self) -> Optional[str]:
        return ("megatools 1.11 has no 'mv': the file is downloaded, uploaded under the new "
                "path and then deleted. This uses transfer quota; folders cannot be moved.")

    def move(self, acct: Account, src: str, dst: str) -> None:
        src, dst = norm(src), norm(dst)
        siblings = self.list(acct, parent(src))
        entry = next((e for e in siblings if e.path == src), None)
        if entry is None:
            raise MegaError(f"Remote file not found: {src}")
        if entry.is_dir:
            raise NotSupportedError("Moving/renaming folders is not supported with megatools 1.11 (no 'mv').")
        if any(e.path == dst for e in self.list(acct, parent(dst))):
            raise MegaError(f"Destination exists: {dst}")
        with tempfile.TemporaryDirectory(prefix="megadash-mv-") as tmp:
            got = self.download(acct, src, Path(tmp))
            renamed = got.with_name(basename(dst))
            if renamed != got:
                got.rename(renamed)
            self.upload(acct, renamed, parent(dst))
        # Only delete the source once the upload succeeded.
        self.remove(acct, src)

    def export_link(self, acct: Account, remote: str) -> str:
        return parse_export(self._run("export", [to_remote(remote)], acct))

    def register(self, name: str, email: str, password: str) -> str:
        argv = [self.binary, "reg", "--scripted", "--register",
                "--email", email, "--name", name, "--password", password]
        return parse_reg(self._exec(argv, SHORT_TIMEOUT, secrets=(password,)))

    def verify(self, state: str, link: str) -> None:
        self._exec([self.binary, "reg", "--verify", state, confirm_key(link)], SHORT_TIMEOUT)
