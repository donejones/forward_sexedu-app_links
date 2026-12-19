"""In-memory Mega backend for tests and ``--demo``."""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from ..store import Account
from .base import (
    LoginError,
    MegaBackend,
    MegaError,
    OfflineError,
    Progress,
    Quota,
    RemoteEntry,
    basename,
    join,
    norm,
    parent,
)

GIB = 1024**3
FREE_TOTAL = 20 * GIB

# mailer(to_address, subject, body)
Mailer = Callable[[str, str, str], None]


@dataclass
class _Node:
    is_dir: bool
    data: bytes = b""
    size: int = 0
    mtime: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


@dataclass
class _FakeAccount:
    password: str
    total: int
    verified: bool = True
    offline: bool = False
    nodes: dict[str, _Node] = field(default_factory=lambda: {"/": _Node(True)})

    def used(self) -> int:
        return sum(n.size for n in self.nodes.values() if not n.is_dir)


class FakeMega(MegaBackend):
    def __init__(self, mailer: Optional[Mailer] = None):
        self.mailer = mailer
        self._accounts: dict[str, _FakeAccount] = {}
        self._pending: dict[str, tuple[str, str]] = {}  # state -> (email, key)
        self.calls: list[tuple] = []

    # ---- helpers for tests / demo -------------------------------------
    def add_account(self, email: str, password: str, total: int = FREE_TOTAL, *, offline: bool = False) -> None:
        self._accounts[email.lower()] = _FakeAccount(password, total, offline=offline)

    def add_file(self, email: str, path: str, size: int, data: bytes | None = None) -> None:
        fa = self._accounts[email.lower()]
        path = norm(path)
        self._ensure_dirs(fa, parent(path))
        fa.nodes[path] = _Node(False, data if data is not None else b"", size)

    def add_dir(self, email: str, path: str) -> None:
        self._ensure_dirs(self._accounts[email.lower()], norm(path))

    @staticmethod
    def _ensure_dirs(fa: _FakeAccount, path: str) -> None:
        parts = [p for p in path.split("/") if p]
        cur = "/"
        for p in parts:
            cur = join(cur, p)
            fa.nodes.setdefault(cur, _Node(True))

    def _login(self, acct: Account) -> _FakeAccount:
        self.calls.append(("login", acct.email))
        fa = self._accounts.get(acct.email.lower())
        if fa is not None and fa.offline:
            raise OfflineError("Couldn't connect to g.api.mega.co.nz (fake)")
        if fa is None or fa.password != acct.password or not fa.verified:
            raise LoginError("Can't login to mega.nz: Incorrect password (fake)")
        return fa

    @staticmethod
    def _node(fa: _FakeAccount, path: str) -> _Node:
        node = fa.nodes.get(norm(path))
        if node is None:
            raise MegaError(f"Remote file not found: {path}")
        return node

    # ---- MegaBackend ---------------------------------------------------
    def quota(self, acct: Account) -> Quota:
        fa = self._login(acct)
        return Quota(fa.used(), fa.total)

    def list(self, acct: Account, remote_dir: str) -> list[RemoteEntry]:
        fa = self._login(acct)
        d = norm(remote_dir)
        if not self._node(fa, d).is_dir:
            raise MegaError(f"Not a folder: {d}")
        out = []
        for path, n in fa.nodes.items():
            if path != "/" and parent(path) == d:
                out.append(RemoteEntry(path, basename(path), n.is_dir, n.size, n.mtime))
        return sorted(out, key=lambda e: (not e.is_dir, e.name.lower()))

    def upload(self, acct: Account, local: Path, remote_dir: str, progress: Progress = None) -> None:
        fa = self._login(acct)
        local = Path(local)
        if not local.is_file():
            raise MegaError(f"Local file not found: {local}")
        if not self._node(fa, remote_dir).is_dir:
            raise MegaError(f"Not a folder: {remote_dir}")
        data = local.read_bytes()
        if fa.used() + len(data) > fa.total:
            raise MegaError("Upload failed: over quota")
        target = join(remote_dir, local.name)
        if target in fa.nodes:
            raise MegaError(f"File already exists at {target}")
        fa.nodes[target] = _Node(False, data, len(data))
        if progress:
            progress(len(data), len(data))

    def download(self, acct: Account, remote: str, local_dir: Path, progress: Progress = None) -> Path:
        fa = self._login(acct)
        node = self._node(fa, remote)
        if node.is_dir:
            raise MegaError("Downloading folders is not supported")
        local_dir = Path(local_dir)
        local_dir.mkdir(parents=True, exist_ok=True)
        out = local_dir / basename(remote)
        if out.exists():
            raise MegaError(f"File already exists at {out}")
        out.write_bytes(node.data or b"\0" * min(node.size, 1024))
        if progress:
            progress(node.size, node.size)
        return out

    def mkdir(self, acct: Account, remote: str) -> None:
        fa = self._login(acct)
        remote = norm(remote)
        if remote in fa.nodes:
            raise MegaError(f"Can't create directory {remote}: already exists")
        if not self._node(fa, parent(remote)).is_dir:
            raise MegaError(f"Parent is not a folder: {parent(remote)}")
        fa.nodes[remote] = _Node(True)

    def remove(self, acct: Account, remote: str) -> None:
        fa = self._login(acct)
        remote = norm(remote)
        if remote == "/":
            raise MegaError("Refusing to remove the root folder")
        self._node(fa, remote)
        for p in [p for p in fa.nodes if p == remote or p.startswith(remote + "/")]:
            del fa.nodes[p]

    def move(self, acct: Account, src: str, dst: str) -> None:
        fa = self._login(acct)
        src, dst = norm(src), norm(dst)
        self._node(fa, src)
        if dst in fa.nodes:
            raise MegaError(f"Destination exists: {dst}")
        if not self._node(fa, parent(dst)).is_dir:
            raise MegaError(f"Not a folder: {parent(dst)}")
        if dst.startswith(src + "/"):
            raise MegaError("Cannot move a folder into itself")
        for p in sorted([p for p in fa.nodes if p == src or p.startswith(src + "/")]):
            fa.nodes[dst + p[len(src):]] = fa.nodes.pop(p)

    def export_link(self, acct: Account, remote: str) -> str:
        fa = self._login(acct)
        self._node(fa, remote)
        return f"https://mega.nz/#!fake{abs(hash((acct.email, norm(remote)))) % 10**8}!key"

    def register(self, name: str, email: str, password: str) -> str:
        self.calls.append(("register", email))
        if email.lower() in self._accounts:
            raise MegaError("Registration failed: EEXIST")
        self._accounts[email.lower()] = _FakeAccount(password, FREE_TOTAL, verified=False)
        state = secrets.token_hex(8)
        key = secrets.token_urlsafe(66)
        self._pending[state] = (email.lower(), key)
        if self.mailer:
            body = (
                f"Hello {name},\n\nPlease confirm your account:\n"
                f"https://mega.nz/confirm{key}\n\nThe MEGA team"
            )
            self.mailer(email, "MEGA Signup", body)
        return state

    def verify(self, state: str, link: str) -> None:
        self.calls.append(("verify", state))
        pending = self._pending.get(state)
        if pending is None or not link.endswith(pending[1]):
            raise MegaError("Verification failed: invalid link or state")
        self._accounts[pending[0]].verified = True
        del self._pending[state]


def demo_backend(store, mailer: Optional[Mailer] = None) -> FakeMega:
    """Create a FakeMega with three demo accounts and add them to ``store``."""
    mb = 1024**2
    fake = FakeMega(mailer=mailer)
    specs = [
        ("alice@demo.invalid", "demo-a", [("/Photos/beach.jpg", 4 * mb), ("/Photos/2025/cat.png", 2 * mb),
                                          ("/Docs/notes.txt", 12_000), ("/backup.zip", 3 * GIB)]),
        ("bob@demo.invalid", "demo-b", [("/Music/song.flac", 41 * mb), ("/video.mp4", 17 * GIB)]),
        ("carol@demo.invalid", "demo-c", []),
    ]
    for email, pw, files in specs:
        fake.add_account(email, pw, offline=email.startswith("carol"))
        for path, size in files:
            fake.add_file(email, path, size)
        store.add(email, pw, "fake")
    fake.add_dir("alice@demo.invalid", "/Empty")
    return fake
