"""Dashboard screen: all accounts with their quota."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from rich.table import Table
from rich.text import Text

from ..mega.base import LoginError, MegaBackend, MegaError, OfflineError, Quota
from ..store import Account, AccountStore
from .files import FileManager
from .prompts import Prompter, fmt_size, usage_bar

CACHE_SECONDS = 60
MAX_WORKERS = 4

# register_fn(prompter) -> new Account or None
RegisterFn = Callable[[Prompter], Optional[Account]]


@dataclass
class QuotaResult:
    quota: Optional[Quota]
    status: str  # "OK" | "login failed" | "offline" | "error"
    detail: str = ""


def fetch_quota(backend: MegaBackend, acct: Account) -> QuotaResult:
    try:
        return QuotaResult(backend.quota(acct), "OK")
    except LoginError as exc:
        return QuotaResult(None, "login failed", str(exc))
    except OfflineError as exc:
        return QuotaResult(None, "offline", str(exc))
    except MegaError as exc:
        return QuotaResult(None, "error", str(exc))


STATUS_STYLE = {"OK": "green", "login failed": "red", "offline": "yellow", "error": "red"}


class Dashboard:
    def __init__(
        self,
        store: AccountStore,
        backend: MegaBackend,
        prompter: Prompter,
        download_dir: Path,
        register_fn: Optional[RegisterFn] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.store = store
        self.backend = backend
        self.p = prompter
        self.console = prompter.console
        self.download_dir = download_dir
        self.register_fn = register_fn
        self.clock = clock
        self._cache: dict[str, tuple[float, QuotaResult]] = {}

    # ---- data -----------------------------------------------------------
    def invalidate(self, account_id: Optional[str] = None) -> None:
        if account_id is None:
            self._cache.clear()
        else:
            self._cache.pop(account_id, None)

    def results(self) -> dict[str, QuotaResult]:
        now = self.clock()
        accts = self.store.accounts()
        stale = [a for a in accts if a.id not in self._cache or now - self._cache[a.id][0] > CACHE_SECONDS]
        if stale:
            with self.console.status(f"Fetching quota for {len(stale)} account(s)…"):
                with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
                    fetched = list(pool.map(lambda a: fetch_quota(self.backend, a), stale))
            for a, r in zip(stale, fetched):
                self._cache[a.id] = (now, r)
        return {a.id: self._cache[a.id][1] for a in accts}

    # ---- rendering --------------------------------------------------------
    def render(self) -> None:
        accts = self.store.accounts()
        results = self.results()
        table = Table(title="megadash — Mega accounts", header_style="bold", show_footer=True)
        table.add_column("#", justify="right", footer="")
        table.add_column("E-mail", footer="Total (reachable)")
        for name in ("Used", "Total", "Free"):
            table.add_column(name, justify="right")
        table.add_column("Usage")
        table.add_column("Status")
        used = total = free = 0
        for i, a in enumerate(accts, 1):
            r = results[a.id]
            if r.quota:
                q = r.quota
                used, total, free = used + q.used, total + q.total, free + q.free
                row = [fmt_size(q.used), fmt_size(q.total), fmt_size(q.free), usage_bar(q.percent)]
            else:
                row = ["-", "-", "-", Text(r.detail[:40], style="dim")]
            table.add_row(str(i), a.email, *row, Text(r.status, style=STATUS_STYLE.get(r.status, "")))
        if not accts:
            table.add_row("", Text("no accounts yet — press a or n", style="dim"), "", "", "", "", "")
        table.columns[2].footer = fmt_size(used)
        table.columns[3].footer = fmt_size(total)
        table.columns[4].footer = fmt_size(free)
        table.columns[5].footer = usage_bar(100 * used / total) if total else ""
        self.console.print(table)
        self.console.print("[dim]<n> open · a add existing · n register new · d remove from list · "
                           "r refresh · q quit[/dim]")

    # ---- actions ------------------------------------------------------------
    def _pick(self, token: str) -> Optional[Account]:
        accts = self.store.accounts()
        if token.isdigit() and 1 <= int(token) <= len(accts):
            return accts[int(token) - 1]
        self.p.error(f"no account #{token}")
        return None

    def run(self) -> None:
        while True:
            self.render()
            try:
                line = self.p.ask(">").strip()
            except EOFError:
                return
            if line == "q":
                return
            try:
                self.handle(line)
            except EOFError:
                return

    def handle(self, line: str) -> None:
        cmd, _, rest = line.partition(" ")
        rest = rest.strip()
        if not cmd:
            return
        if cmd.isdigit():
            self.open(cmd)
        elif cmd == "a":
            self.add_existing()
        elif cmd == "n":
            self.register_new()
        elif cmd == "d":
            self.remove(rest or self.p.ask("Remove which account #"))
        elif cmd == "r":
            self.invalidate()
        else:
            self.p.error(f"unknown command {cmd!r}")

    def open(self, token: str) -> None:
        acct = self._pick(token)
        if not acct:
            return
        fm = FileManager(acct, self.backend, self.p, self.download_dir)
        fm.run()
        self.invalidate(acct.id)

    def add_existing(self) -> None:
        email = self.p.ask("Mega e-mail")
        if not email:
            return
        if self.store.find_email(email):
            self.p.error(f"{email} is already in the list")
            return
        password = self.p.secret("Password")
        probe = Account("probe", email, password)
        with self.console.status("Checking login…"):
            r = fetch_quota(self.backend, probe)
        if r.status != "OK":
            self.p.error(f"{r.status}: {r.detail}")
            if not self.p.confirm("Save the account anyway?", default=False):
                return
        try:
            acct = self.store.add(email, password, "manual")
        except ValueError as exc:
            self.p.error(exc)
            return
        if r.quota:
            self._cache[acct.id] = (self.clock(), r)
        self.p.info(f"[green]Added[/green] {email}")

    def register_new(self) -> None:
        if self.register_fn is None:
            self.p.error("registration is not available in this mode")
            return
        acct = self.register_fn(self.p)
        if acct:
            self.p.info(f"[green]Registered and saved[/green] {acct.email}")

    def remove(self, token: str) -> None:
        acct = self._pick(token)
        if not acct:
            return
        if self.p.confirm(f"Remove {acct.email} from megadash? (the Mega account itself is not deleted)"):
            self.store.remove(acct.id)
            self.invalidate(acct.id)
            self.p.info(f"Removed {acct.email}")
