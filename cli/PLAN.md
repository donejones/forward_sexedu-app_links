# megadash — Implementation Plan

Handoff spec for an AI coding model. Read fully before writing code.

## 1. Goal

A Python terminal app ("megadash") that:

1. Registers a Mega.nz account using a disposable inbox (mail.tm API, and mail.chatgpt.org.uk once its API is verified) and completes the e-mail verification automatically.
2. Shows a **dashboard** listing every connected Mega account with used / total / free space (bar + percentage).
3. Lets the user open one account and **manage its files** in a menu-driven TUI: browse folders, upload, download, rename, move, make folder, delete, show link.

Location: this lives in `cli/` of the repo `forward_sexedu-app_links`. The repo root is an unrelated static landing page (`index.html`, `icon.png`). **Do not modify root files** except adding ignore rules to `.gitignore`.

## 2. Scope rules (important)

- Mega's terms forbid creating multiple accounts to obtain extra free quota. Therefore:
  - Registration is **one account per user action**. No loops, no "create N accounts", no scheduler.
  - **No CAPTCHA solving, proxy rotation, fingerprint spoofing or rate-limit evasion.** If Mega or a mail provider rejects the request, show the error and stop.
  - Also support **adding an existing account** (e-mail + password) — this is the main path for accounts the user already owns.
- Never log or print passwords. Never send user data to any host other than the mail provider and Mega.

## 3. Environment facts and constraints

- Python 3.13 is available. Dependencies: `rich`, `requests` (pin in `requirements.txt`).
- Mega access goes through the **`megatools`** CLI (`apt install megatools`), called with `subprocess` (argument lists, never `shell=True`). Do not re-implement Mega's crypto and do not use the unmaintained `mega.py`.
- In the authoring sandbox the hosts `mega.nz`, `g.api.mega.co.nz`, `api.mail.tm`, `temp-mail.org`, `mail.chatgpt.org.uk` were **blocked**. Nothing network-dependent has been tested. Build against interfaces + fakes first (section 7); mark live behaviour as unverified in the README until someone tests it.
- `temp-mail.org` has no free public API (RapidAPI key needed) — out of scope for v1; leave a stub provider that raises `NotImplementedError` with a clear message.
- The API of `mail.chatgpt.org.uk` is **unknown**. Do not invent endpoints. If network access exists, inspect the site's network calls and implement `ChatGptUkMail`; otherwise leave it as a documented stub.

## 4. Layout

```
cli/
  PLAN.md                 this file
  README.md               usage, risks, "unverified" notes
  requirements.txt        rich, requests, pytest
  megadash/
    __init__.py
    __main__.py           entry: python -m megadash
    config.py             data dir (~/.config/megadash), file perms
    store.py              account store (accounts.json, chmod 600)
    mail/
      base.py             MailProvider ABC, Message dataclass
      mailtm.py           mail.tm implementation
      chatgptuk.py        stub until API verified
    mega/
      base.py             MegaBackend ABC, Quota, RemoteEntry dataclasses
      megatools.py        subprocess implementation
      fake.py             in-memory backend for tests/demo
    register.py           registration flow (mail + mega + verify)
    ui/
      dashboard.py        account table screen
      files.py            per-account file manager screen
      prompts.py          input helpers (menu choice, confirm, path)
  tests/
    test_store.py test_mailtm.py test_megatools_parse.py test_register.py test_ui_smoke.py
```

## 5. Interfaces

```python
@dataclass
class Account:   id: str; email: str; password: str; provider: str  # "mailtm"|"chatgptuk"|"manual"; created: str

@dataclass
class Quota:     used: int; total: int            # bytes
                 free -> total - used

@dataclass
class RemoteEntry: path: str; name: str; is_dir: bool; size: int; mtime: str

class MailProvider(ABC):
    def create_inbox(self) -> tuple[str, str]: ...            # (address, secret)
    def wait_for_message(self, subject_contains: str, timeout=180) -> Message: ...

class MegaBackend(ABC):
    def quota(self, acct) -> Quota
    def list(self, acct, remote_dir) -> list[RemoteEntry]
    def upload(self, acct, local, remote_dir, progress=None)
    def download(self, acct, remote, local_dir, progress=None)
    def mkdir(self, acct, remote)
    def remove(self, acct, remote)
    def move(self, acct, src, dst)       # also used for rename
    def export_link(self, acct, remote) -> str
    def register(self, name, email, password) -> str   # returns verify state
    def verify(self, state, link)
```

### megatools mapping (verify flags against `megatools --help` of the installed version)

| Action | Command |
|---|---|
| quota | `megatools df --free/--total/--used --mb` or `megatools df` (parse) — authenticate with `--username/--password` |
| list | `megatools ls -l /Root/<dir>` |
| upload | `megatools put --path /Root/<dir> <file>` |
| download | `megatools get --path <localdir> /Root/<file>` |
| mkdir | `megatools mkdir /Root/<dir>` |
| remove | `megatools rm /Root/<path>` |
| move | `megatools mv` (if absent in installed version, fall back to copy+rm and say so) |
| link | `megatools export /Root/<path>` |
| register | `megatools reg --scripted --register --email E --name N --password P` → prints a `megatools reg --verify <state> @LINK@` command |
| verify | `megatools reg --verify <state> <link>` |

Pass credentials through a temporary `--config` file with `0600` perms, or `--username/--password` args only if no alternative (args are visible in `ps`; prefer the config file). Parse stdout with strict regexes and unit-test the parsers with captured sample output strings.

## 6. Features in detail

### Dashboard (`ui/dashboard.py`)
- `rich.table` with columns: #, E-mail, Used, Total, Free, usage bar, status (OK / login failed / offline).
- Fetch quotas concurrently (`ThreadPoolExecutor`, max 4) with a spinner; cache for 60 s; `r` refreshes.
- Footer total row: sum of used/total/free over reachable accounts.
- Keys (line-based input is fine; no curses needed): `<number>` open account, `a` add existing account, `n` register new account, `d` remove account from store (does not delete the Mega account), `r` refresh, `q` quit.

### File manager (`ui/files.py`)
- Shows current path breadcrumb, table of entries (dirs first), size, date.
- Commands: `<number>` enter dir / select file, `..` up, `u <local path>` upload, `g <n>` download to `~/Downloads/megadash` (configurable), `m` mkdir, `rn <n> <newname>`, `mv <n> <dest>`, `rm <n>` (confirm), `l <n>` show public link, `b` back to dashboard.
- Show quota line at top; refresh it after upload/delete.

### Registration (`register.py`)
1. User picks provider (mail.tm default).
2. Create inbox → show address.
3. `backend.register(...)` → state.
4. `provider.wait_for_message("MEGA", timeout=180)` → extract the confirmation link with a regex anchored on `https://mega.nz/#confirm` / `https://mega.nz/confirm` (check actual format).
5. `backend.verify(state, link)` → save account → return to dashboard.
- Generate a strong random password with `secrets`. Any failure aborts cleanly with the provider error; no automatic retry loops.

### Account store (`store.py`)
- `~/.config/megadash/accounts.json`, created with `os.open(..., 0o600)`; refuse to read if group/world-readable and warn.
- Passwords are stored in plaintext in v1 (document this). Optional v2: encrypt with a master password (`cryptography` Fernet + scrypt).
- Add `cli/.megadash/` and `accounts.json` to `.gitignore`.

## 7. Testing strategy

Everything must be testable offline:
- `FakeMega` backend with an in-memory tree and quota; the UI takes a backend instance via dependency injection, so `ui_smoke` tests drive it with scripted input (monkeypatch `input`/use `rich.console.Console(file=StringIO)`).
- `mailtm` tests use `requests` mocks (`responses` lib or `unittest.mock`): domains → create account → token → messages.
- megatools parsers tested against fixture strings.
- `python -m megadash --demo` runs the whole UI on `FakeMega` with 3 fake accounts so a human can try the menus without network.

## 8. mail.tm API reference (documented, public)

Base `https://api.mail.tm`
- `GET /domains` → `hydra:member[0].domain`
- `POST /accounts` `{address, password}`
- `POST /token` `{address, password}` → `{token}`; then `Authorization: Bearer <token>`
- `GET /messages` → `hydra:member[]` (id, subject, from, intro)
- `GET /messages/{id}` → full message with `text` and `html`
- Poll every 5 s; rate limit is ~8 requests/s per IP — stay well below.

## 9. Milestones

1. Skeleton, config, store, tests for store.
2. Backend ABC + `FakeMega` + dashboard + file manager + `--demo` mode. (**Fully testable here — start with this.**)
3. `megatools` backend + parser tests.
4. mail.tm provider + registration flow with fakes.
5. README with risks (ToS, plaintext passwords, unverified live paths).
6. Live verification once network is allowed (see section 3); then `chatgptuk.py`.

## 10. Definition of done

- `pytest` green offline.
- `python -m megadash --demo` shows dashboard with 3 accounts and a working file menu.
- README states clearly which parts were verified live and which were not.
- No changes to the repo root other than `.gitignore`.
- Commits go on the branch `ccr-6513fe8f-9xkoyh`; do not open a PR unless asked.
