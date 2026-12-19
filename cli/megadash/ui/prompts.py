"""Line-based input helpers and formatting shared by the screens.

All input goes through :class:`Prompter` so tests can script it.
"""
from __future__ import annotations

import getpass
from typing import Callable, Iterable, Optional

from rich.console import Console
from rich.text import Text


class Prompter:
    def __init__(
        self,
        console: Optional[Console] = None,
        input_fn: Callable[[], str] = input,
        secret_fn: Optional[Callable[[], str]] = None,
    ):
        self.console = console or Console()
        self._input = input_fn
        if secret_fn is None:
            secret_fn = (lambda: getpass.getpass("")) if input_fn is input else input_fn
        self._secret = secret_fn

    def ask(self, prompt: str, default: str | None = None) -> str:
        suffix = f" [dim]\\[{default}][/dim]" if default else ""
        self.console.print(f"{prompt}{suffix}: ", end="")
        answer = self._input().strip()
        return answer if answer else (default or "")

    def secret(self, prompt: str) -> str:
        self.console.print(f"{prompt} [dim](hidden)[/dim]: ", end="")
        return self._secret()

    def confirm(self, prompt: str, default: bool = False) -> bool:
        hint = "Y/n" if default else "y/N"
        answer = self.ask(f"{prompt} [{hint}]").lower()
        if not answer:
            return default
        return answer in ("y", "yes", "j", "ja")

    def choose(self, prompt: str, options: Iterable[tuple[str, str]], default: str) -> str:
        """``options`` is (key, label). Returns the chosen key."""
        opts = list(options)
        for key, label in opts:
            self.console.print(f"  [bold]{key}[/bold]  {label}")
        keys = {k for k, _ in opts}
        while True:
            answer = self.ask(prompt, default)
            if answer in keys:
                return answer
            self.console.print(f"[red]Choose one of: {', '.join(k for k, _ in opts)}[/red]")

    def error(self, msg: str) -> None:
        self.console.print(Text("Error: ", style="bold red") + Text(str(msg)))

    def info(self, msg: str) -> None:
        self.console.print(msg)


def fmt_size(n: int | None) -> str:
    if n is None:
        return "-"
    size = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"  # pragma: no cover


def usage_bar(percent: float, width: int = 20) -> Text:
    filled = int(round(width * percent / 100))
    style = "green" if percent < 70 else "yellow" if percent < 90 else "red"
    bar = Text("█" * filled, style=style) + Text("░" * (width - filled), style="dim")
    return bar + Text(f" {percent:5.1f}%")
