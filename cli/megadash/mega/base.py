"""Mega backend interface.

Remote paths are POSIX-style and relative to the account's cloud drive root:
``/`` is the root, ``/Docs/a.txt`` a file in it. Backends map them to their own
namespace (megatools uses ``/Root/...``).
"""
from __future__ import annotations

import posixpath
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..store import Account

Progress = Optional[Callable[[int, int], None]]  # (done_bytes, total_bytes)


class MegaError(Exception):
    """Any failure reported by the backend."""


class LoginError(MegaError):
    """Wrong credentials, unverified or blocked account."""


class OfflineError(MegaError):
    """Network problem: host unreachable, DNS, timeouts, 5xx."""


class NotSupportedError(MegaError):
    """Operation not available in this backend/version."""


@dataclass(frozen=True)
class Quota:
    used: int
    total: int

    @property
    def free(self) -> int:
        return max(self.total - self.used, 0)

    @property
    def percent(self) -> float:
        return 0.0 if self.total <= 0 else min(100.0, 100.0 * self.used / self.total)


@dataclass(frozen=True)
class RemoteEntry:
    path: str
    name: str
    is_dir: bool
    size: int
    mtime: str


def norm(path: str) -> str:
    """Normalise a remote path to an absolute POSIX path without trailing slash."""
    path = (path or "/").replace("\\", "/")
    if not path.startswith("/"):
        path = "/" + path
    out = posixpath.normpath(path)
    return "/" if out in ("/", "//", ".") else out


def join(directory: str, name: str) -> str:
    return norm(posixpath.join(norm(directory), name))


def parent(path: str) -> str:
    return norm(posixpath.dirname(norm(path)))


def basename(path: str) -> str:
    return posixpath.basename(norm(path))


def valid_name(name: str) -> bool:
    return bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name


class MegaBackend(ABC):
    @abstractmethod
    def quota(self, acct: Account) -> Quota: ...

    @abstractmethod
    def list(self, acct: Account, remote_dir: str) -> list[RemoteEntry]: ...

    @abstractmethod
    def upload(self, acct: Account, local: Path, remote_dir: str, progress: Progress = None) -> None: ...

    @abstractmethod
    def download(self, acct: Account, remote: str, local_dir: Path, progress: Progress = None) -> Path: ...

    @abstractmethod
    def mkdir(self, acct: Account, remote: str) -> None: ...

    @abstractmethod
    def remove(self, acct: Account, remote: str) -> None: ...

    def move_note(self) -> Optional[str]:
        """Warning to show before a move/rename, or None if moves are cheap."""
        return None

    @abstractmethod
    def move(self, acct: Account, src: str, dst: str) -> None:
        """Move/rename ``src`` to the full new path ``dst``."""

    @abstractmethod
    def export_link(self, acct: Account, remote: str) -> str: ...

    @abstractmethod
    def register(self, name: str, email: str, password: str) -> str:
        """Start registration; returns an opaque state for :meth:`verify`."""

    @abstractmethod
    def verify(self, state: str, link: str) -> None: ...
