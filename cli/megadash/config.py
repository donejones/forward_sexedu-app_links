"""Paths and private-file helpers.

The data directory defaults to ``~/.config/megadash`` (or ``$XDG_CONFIG_HOME/megadash``)
and can be overridden with ``MEGADASH_HOME``. Downloads go to ``~/Downloads/megadash``
unless ``MEGADASH_DOWNLOAD_DIR`` is set.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

APP = "megadash"


def data_dir() -> Path:
    env = os.environ.get("MEGADASH_HOME")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base).expanduser() / APP


def ensure_data_dir() -> Path:
    path = data_dir()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        os.chmod(path, 0o700)
    return path


def accounts_path() -> Path:
    return data_dir() / "accounts.json"


def download_dir() -> Path:
    env = os.environ.get("MEGADASH_DOWNLOAD_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "Downloads" / APP


def is_private(path: Path) -> bool:
    """True if no group/other permission bits are set (always True on Windows,
    where POSIX mode bits do not describe the real ACLs)."""
    if os.name == "nt":
        return True
    return stat.S_IMODE(path.stat().st_mode) & 0o077 == 0


def write_private(path: Path, data: str) -> None:
    """Atomically write ``data`` to ``path`` with mode 0600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
        if os.name != "nt":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
