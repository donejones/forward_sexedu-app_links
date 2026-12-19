# megadash

A terminal dashboard and file manager for your Mega.nz accounts.

- **Dashboard:** shows every saved account with used, total and free space, a usage bar and a status (OK, login failed, offline).
- **File manager:** browse, upload, download, rename, move, make folders, delete and get public links.
- **Registration:** creates **one** new Mega account with a disposable mail.tm inbox and confirms it automatically.

## Status: what has been verified

| Part | Status |
|---|---|
| Account store, dashboard, file manager, `--demo` | Tested offline (pytest + manual run of `--demo`) |
| megatools backend: command construction, output parsers, error mapping | Unit-tested against **synthetic** output built from the megatools 1.11.1 format strings |
| megatools backend against the real Mega API | **UNVERIFIED.** The real binary accepted our flags and config file, but `g.api.mega.co.nz` was blocked in the build sandbox |
| mail.tm provider | Unit-tested with mocked HTTP. **Live API UNVERIFIED** (`api.mail.tm` blocked) |
| Full registration flow | Tested with fakes only. **Live UNVERIFIED** |
| mail.chatgpt.org.uk | **Not implemented.** Its API is unknown and could not be inspected |
| temp-mail.org | Not supported. It needs a paid RapidAPI key |

Try the live paths carefully the first time: start with `a` (add an existing account), then run one registration.

## Install

You need Python 3.11 or newer (developed on 3.13) and megatools.

```bash
# megatools: Debian/Ubuntu: apt install megatools   macOS: brew install megatools
# Windows: binaries from https://megatools.megous.com (megatools.exe must be on PATH)
cd cli
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```bash
python -m megadash --demo     # fake backend with 3 accounts; no network, nothing saved
python -m megadash            # real accounts via megatools
python -m pytest              # offline test suite
```

Options: `--download-dir PATH` (or `MEGADASH_DOWNLOAD_DIR`), default `~/Downloads/megadash`.
`MEGADASH_HOME` overrides the data directory (default `~/.config/megadash`).

### Dashboard keys
`<n>` open account · `a` add existing account · `n` register one new account ·
`d <n>` remove from megadash (the Mega account itself is **not** deleted) · `r` refresh · `q` quit.
Quotas are fetched in parallel (max 4) and cached for 60 s.

### File manager commands
| Command | Action |
|---|---|
| `<n>` | open folder n, or show details of file n |
| `..` | parent folder |
| `u <local path>` | upload a file into the current folder |
| `g <n>` | download file n to the download dir |
| `m [name]` | make folder |
| `rn <n> <name>` | rename |
| `mv <n> <folder>` | move into a remote folder (absolute, or relative to the current one) |
| `rm <n>` | delete (asks first) |
| `l <n>` | public link |
| `r`, `?`, `b` | refresh, help, back |

## Risks and limitations (please read)

- **Mega's terms of service** forbid creating several accounts to get more free storage. megadash creates one account per `n` keypress. It never loops, never retries, and has no CAPTCHA solving, proxies or any other evasion. If Mega or the mail provider refuses, it shows the error and stops. Using it to collect free quota breaks Mega's terms and can get accounts closed. The main path is adding accounts you already own (`a`).
- **Disposable inboxes are public-ish and short-lived.** Anyone who gets the mail.tm address and its password could read the mail, and the inbox may expire. Password reset for an account registered this way then becomes impossible. Mega cannot recover files without the password or recovery key. Don't keep anything important there unless you change the account's e-mail to one you control.
- **Passwords are stored in plaintext** in `~/.config/megadash/accounts.json`. The file is created with mode 0600, and megadash refuses to start if it is group- or world-readable. On Windows, POSIX permission bits don't apply and this check is skipped. Planned for v2: encryption with a master password.
- **Credentials and `ps`:** for login, megatools gets the password through a temporary 0600 config file that is deleted right after each call. `megatools reg` has no such option, so during registration the generated password is briefly visible in the process list.
- **No `mv` in megatools 1.11:** rename and move are done as download → upload → delete, only for files. The source is deleted only after the upload succeeds. This uses transfer quota. Moving or renaming folders is not supported.
- **Cache:** megatools keeps its own short-lived filesystem cache. Changes made in the Mega web app may take a few minutes to show up.
- No progress bars for transfers yet (megatools runs with `--no-progress`; a spinner is shown).
- Downloading whole folders is not supported yet.

## Layout

See `PLAN.md` section 4. In short: `megadash/mega/` holds the backends (`megatools.py` real, `fake.py` in-memory), `megadash/mail/` the inbox providers, `megadash/ui/` the screens, and `register.py` the registration flow.
