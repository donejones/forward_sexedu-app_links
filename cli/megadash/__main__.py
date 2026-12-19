"""Entry point: ``python -m megadash [--demo]``."""
from __future__ import annotations

import argparse
import functools
import sys
from typing import Optional

from rich.console import Console

from . import __version__, config
from .register import interactive_register
from .store import AccountStore, InsecureStoreError
from .ui.dashboard import Dashboard
from .ui.prompts import Prompter


def build_demo(prompter: Prompter, download_dir):
    from .mail.fake import FakeMail, FakeMailServer
    from .mega.fake import demo_backend

    server = FakeMailServer()
    store = AccountStore(None)
    backend = demo_backend(store, mailer=server.deliver)
    providers = {"fake": ("fake inbox (demo, offline)", lambda: FakeMail(server))}
    reg = functools.partial(interactive_register, store=store, backend=backend,
                            providers=providers, default="fake")
    return Dashboard(store, backend, prompter, download_dir, register_fn=reg)


def build_live(prompter: Prompter, download_dir):
    from .mail.chatgptuk import ChatGptUkMail
    from .mail.mailtm import MailTm
    from .mail.tempmail import TempMailOrg
    from .mega.megatools import MegatoolsBackend

    store = AccountStore.default()
    backend = MegatoolsBackend()
    providers = {
        "mailtm": (MailTm.label, MailTm),
        "chatgptuk": (ChatGptUkMail.label, ChatGptUkMail),
        "tempmail": (TempMailOrg.label, TempMailOrg),
    }
    reg = functools.partial(interactive_register, store=store, backend=backend, providers=providers)
    return Dashboard(store, backend, prompter, download_dir, register_fn=reg)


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
