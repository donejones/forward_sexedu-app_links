"""Entry point: ``python -m megadash [--demo]``."""
from __future__ import annotations

import argparse
import sys
from typing import Optional

from rich.console import Console

from . import __version__, config
from .store import AccountStore, InsecureStoreError
from .ui.dashboard import Dashboard
from .ui.prompts import Prompter


def build_demo(prompter: Prompter, download_dir):
    from .mega.fake import demo_backend

    store = AccountStore(None)
    backend = demo_backend(store)
    return Dashboard(store, backend, prompter, download_dir)


def build_live(prompter: Prompter, download_dir):
    from .mega.megatools import MegatoolsBackend

    store = AccountStore.default()
    backend = MegatoolsBackend()
    return Dashboard(store, backend, prompter, download_dir)


def main(argv: Optional[list[str]] = None, prompter: Optional[Prompter] = None) -> int:
    parser = argparse.ArgumentParser(prog="megadash", description=__doc__)
    parser.add_argument("--demo", action="store_true", help="run on an in-memory fake backend (no network)")
    parser.add_argument("--download-dir", help="where downloads go (default ~/Downloads/megadash)")
    parser.add_argument("--version", action="version", version=f"megadash {__version__}")
    args = parser.parse_args(argv)

    prompter = prompter or Prompter(Console())
    download_dir = args.download_dir or config.download_dir()
    try:
        dash = build_demo(prompter, download_dir) if args.demo else build_live(prompter, download_dir)
    except InsecureStoreError as exc:
        prompter.error(exc)
        return 2
    if args.demo:
        prompter.info("[yellow]Demo mode: fake backend, nothing leaves this machine, nothing is saved.[/yellow]")
    try:
        dash.run()
    except KeyboardInterrupt:
        prompter.info("")
    return 0


if __name__ == "__main__":
    sys.exit(main())
