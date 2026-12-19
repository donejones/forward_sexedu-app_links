"""Per-account file manager screen."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from rich.table import Table
from rich.text import Text

from ..mega.base import (
    MegaBackend,
    MegaError,
    RemoteEntry,
    basename,
    join,
    norm,
    parent,
    valid_name,
)
from ..store import Account
from .prompts import Prompter, fmt_size, usage_bar

HELP = """\
[bold]Commands[/bold]
  <n>              open folder n / show file n
  ..               parent folder
  u <local path>   upload a local file here
  g <n>            download file n to {dl}
  m [name]         make folder
  rn <n> <name>    rename entry n
  mv <n> <folder>  move entry n into remote folder (absolute, or relative to here)
  rm <n>           delete entry n (asks first)
  l <n>            show public link of entry n
  r                refresh      ?  help      b  back to dashboard"""


class FileManager:
    def __init__(
        self,
        acct: Account,
        backend: MegaBackend,
        prompter: Prompter,
        download_dir: Path,
    ):
        self.acct = acct
        self.backend = backend
        self.p = prompter
        self.console = prompter.console
        self.download_dir = Path(download_dir)
        self.cwd = "/"
        self.entries: list[RemoteEntry] = []
        self.quota_line: Text = Text("")
        self.changed = False  # tells the dashboard to refresh this account

    # ---- data ------------------------------------------------------------
    def refresh_quota(self) -> None:
        try:
            q = self.backend.quota(self.acct)
            self.quota_line = (
                Text(f"{fmt_size(q.used)} of {fmt_size(q.total)} used, {fmt_size(q.free)} free  ")
                + usage_bar(q.percent)
            )
        except MegaError as exc:
            self.quota_line = Text(f"quota unavailable: {exc}", style="red")

    def refresh_list(self) -> bool:
        try:
            self.entries = self.backend.list(self.acct, self.cwd)
            return True
        except MegaError as exc:
            self.p.error(exc)
            self.entries = []
            return False

    # ---- rendering -------------------------------------------------------
    def render(self) -> None:
        self.console.rule(f"[bold]{self.acct.email}[/bold]")
        self.console.print(self.quota_line)
        self.console.print(Text("Path: ", style="bold") + Text(self.cwd, style="cyan"))
        table = Table(show_edge=False, header_style="bold")
        table.add_column("#", justify="right")
        table.add_column("Name")
        table.add_column("Size", justify="right")
        table.add_column("Modified")
        for i, e in enumerate(self.entries, 1):
            name = Text(e.name + "/", style="bold blue") if e.is_dir else Text(e.name)
            table.add_row(str(i), name, "" if e.is_dir else fmt_size(e.size), e.mtime)
        if not self.entries:
            table.add_row("", Text("(empty)", style="dim"), "", "")
        self.console.print(table)
        self.console.print("[dim]u upload · g download · m mkdir · rn rename · mv move · "
                           "rm delete · l link · .. up · ? help · b back[/dim]")

    # ---- helpers ----------------------------------------------------------
    def _entry(self, token: str) -> Optional[RemoteEntry]:
        if token.isdigit() and 1 <= int(token) <= len(self.entries):
            return self.entries[int(token) - 1]
        self.p.error(f"no entry #{token} (1-{len(self.entries)})")
        return None

    def _move_ok(self) -> bool:
        note = self.backend.move_note()
        if note is None:
            return True
        self.p.info(f"[yellow]Note:[/yellow] {note}")
        return self.p.confirm("Continue?", default=True)

    def _resolve(self, path: str) -> str:
        return norm(path) if path.startswith("/") else join(self.cwd, path)

    # ---- loop ---------------------------------------------------------------
    def run(self) -> None:
        self.refresh_quota()
        self.refresh_list()
        while True:
            self.render()
            try:
                line = self.p.ask(">").strip()
            except EOFError:
                return
            if line in ("b", "q"):
                return
            try:
                self.handle(line)
            except MegaError as exc:
                self.p.error(exc)

    def handle(self, line: str) -> None:
        cmd, _, rest = line.partition(" ")
        rest = rest.strip()
        if not cmd:
            return
        if cmd.isdigit() and not rest:
            e = self._entry(cmd)
            if e and e.is_dir:
                self.cwd = e.path
                self.refresh_list()
            elif e:
                self.p.info(f"[bold]{e.name}[/bold]  {fmt_size(e.size)}  {e.mtime}  {e.path}\n"
                            f"[dim]g {cmd} to download, l {cmd} for a link[/dim]")
        elif cmd == "..":
            self.cwd = parent(self.cwd)
            self.refresh_list()
        elif cmd in ("?", "h", "help"):
            self.p.info(HELP.format(dl=self.download_dir))
        elif cmd == "r":
            self.refresh_quota()
            self.refresh_list()
        elif cmd == "u":
            self.cmd_upload(rest)
        elif cmd == "g":
            self.cmd_download(rest)
        elif cmd == "m":
            self.cmd_mkdir(rest)
        elif cmd == "rn":
            self.cmd_rename(rest)
        elif cmd == "mv":
            self.cmd_move(rest)
        elif cmd == "rm":
            self.cmd_remove(rest)
        elif cmd == "l":
            self.cmd_link(rest)
        else:
            self.p.error(f"unknown command {cmd!r} (? for help)")

    def cmd_upload(self, rest: str) -> None:
        raw = rest.strip().strip('"').strip("'")
        if not raw:
            raw = self.p.ask("Local file to upload")
        local = Path(raw).expanduser()
        if not local.is_file():
            self.p.error(f"not a file: {local}")
            return
        with self.console.status(f"Uploading {local.name}…"):
            self.backend.upload(self.acct, local, self.cwd)
        self.p.info(f"[green]Uploaded[/green] {local.name}")
        self.changed = True
        self.refresh_quota()
        self.refresh_list()

    def cmd_download(self, rest: str) -> None:
        e = self._entry(rest)
        if not e:
            return
        if e.is_dir:
            self.p.error("downloading folders is not supported yet")
            return
        with self.console.status(f"Downloading {e.name}…"):
            out = self.backend.download(self.acct, e.path, self.download_dir)
        self.p.info(f"[green]Saved[/green] {out}")

    def cmd_mkdir(self, rest: str) -> None:
        name = rest or self.p.ask("Folder name")
        if not valid_name(name):
            self.p.error(f"invalid folder name {name!r}")
            return
        self.backend.mkdir(self.acct, join(self.cwd, name))
        self.refresh_list()

    def cmd_rename(self, rest: str) -> None:
        idx, _, name = rest.partition(" ")
        e = self._entry(idx)
        if not e:
            return
        name = name.strip() or self.p.ask("New name", e.name)
        if not valid_name(name):
            self.p.error(f"invalid name {name!r}")
            return
        if name == e.name or not self._move_ok():
            return
        self.backend.move(self.acct, e.path, join(parent(e.path), name))
        self.refresh_list()

    def cmd_move(self, rest: str) -> None:
        idx, _, dest = rest.partition(" ")
        e = self._entry(idx)
        if not e:
            return
        dest = dest.strip() or self.p.ask("Destination folder")
        target_dir = self._resolve(dest)
        if target_dir == parent(e.path):
            self.p.error("entry is already in that folder")
            return
        if not self._move_ok():
            return
        self.backend.move(self.acct, e.path, join(target_dir, basename(e.path)))
        self.p.info(f"Moved {e.name} → {target_dir}")
        self.refresh_list()

    def cmd_remove(self, rest: str) -> None:
        e = self._entry(rest)
        if not e:
            return
        kind = "folder (and everything in it)" if e.is_dir else "file"
        if not self.p.confirm(f"Delete {kind} {e.path}?", default=False):
            self.p.info("Cancelled.")
            return
        self.backend.remove(self.acct, e.path)
        self.p.info(f"[green]Deleted[/green] {e.path}")
        self.changed = True
        self.refresh_quota()
        self.refresh_list()

    def cmd_link(self, rest: str) -> None:
        e = self._entry(rest)
        if not e:
            return
        with self.console.status("Creating link…"):
            link = self.backend.export_link(self.acct, e.path)
        self.p.info(Text(link, style="bold underline"))
