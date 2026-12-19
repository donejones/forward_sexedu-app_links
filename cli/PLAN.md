# mega-helpers (improved fork) — Implementation Plan

Handoff spec for an AI coding model. Read fully before writing code.

## 1. Context

This work happens in **the user's own fork of https://github.com/tazzuu/mega-helpers** (a separate repo, not any other repo). Upstream is a small set of bash scripts around the `megatools` CLI plus a Python helper:

| Upstream file | What it does |
|---|---|
| `login.sh` | Reads `logins.txt` (`email:password` per line, `#` comments), runs `megatools ls -u U -p P` per account to "revive" accounts that would be deleted for inactivity |
| `register.sh` | Registers accounts via `megatools reg -e E -p P -n NAME --register`, appends `email<TAB>password<TAB>token` to `registered_users.txt` |
| `search.py` | Scrapes a `mutt`-exported mbox for `To:` addresses and `https://mega.nz/#confirm...` links |
| `verify.sh` | Runs `megatools reg --verify TOKEN LINK` per account |
| `muttrc`, `password.txt`, `README.md`, `TODO.md`, `pics/` | Gmail IMAP + mutt setup, shared password, docs |

Upstream TODO (these are the user's wishes): merge verified accounts back into the logins list (one file format), script to see files and free space per account, file chunking/upload script, maybe a more capable language than bash.

**Goal of the fork:** a friendlier, safer, more capable version:

1. One unified account store (replaces `logins.txt` + `registered_users.txt` + token files).
2. **Dashboard**: all accounts with used / total / free space, status, totals.
3. **File manager** per account in a menu-driven terminal UI.
4. **Keep-alive** login for all accounts (the original purpose of `login.sh`), fixed and parallel.
5. **Account creation** (single and a capped batch of up to 5) using durable addresses on the owner's own domain via IMAP catch-all (recommended), Gmail `+N` over IMAP, or temp mail (mail.tm / mail.gw for tests; mail.chatgpt.org.uk stub), with automatic verification (replaces the `mutt` + `search.py` + `join` pipeline).
6. Keep the original bash scripts working (move to `legacy/` only at the end, with README note).

## 2. Hard rules for the implementer

- Python 3.10+, deps: `rich`, `requests`, `pytest` only. Mega access **only** via the `megatools` CLI (`subprocess`, argument lists, never `shell=True`). Do not re-implement Mega crypto; do not use `mega.py`.
- Never print or log passwords. Never send account data anywhere except Mega and the chosen mail provider.
- Do **not** add CAPTCHA solving, proxy/IP rotation, fingerprint spoofing, or rate-limit evasion anywhere. If Mega or a mail provider refuses a request, surface the error and stop.
- Account creation (section 7) has a single-account mode and a batch mode capped at **5 accounts per run** (hard limit in code, not just a default; not overridable by flag or config). The owner will **upgrade every created account to a paid Mega plan right after the batch** and cannot keep up with more than 5 at a time. The cap must be enforced even if a caller passes a larger number (raise an error, do not truncate silently).
- Do not touch upstream files until milestone 7 (legacy move). Add new code alongside.

## 3. Known upstream bugs to fix in the new code

- `login.sh`: `cmd || echo ERROR && echo success` prints "successful login" even after failure (bash precedence). Unquoted `$username $password` break on special characters.
- `logins.txt` uses `:` as delimiter, but passwords/tokens/URLs may contain `:` → forced tab-delimited second format. New store must not have this problem.
- `verify.sh` reads space-separated fields while the `join` output and URLs may contain odd characters; fragile.
- `search.py` assumes a specific mbox layout (first `To:` then URL line) and an exact `https://mega.nz/#confirm` prefix; newer links may be `https://mega.nz/confirm...` — accept both, parse with `email` stdlib (`mailbox`), decode quoted-printable/HTML parts.
- Passwords in plaintext files with `grep -v '#'` for comments.
- Credentials passed as CLI args are visible in `ps`.

## 4. Environment facts / limits of the authoring sandbox

- The sandbox blocked `mega.nz`, `g.api.mega.co.nz`, `api.mail.tm`, `temp-mail.org`, `mail.chatgpt.org.uk`. **Nothing network-dependent has been verified live.** Build against interfaces + fakes first; the README must list which paths are verified live and which are not.
- The API of `mail.chatgpt.org.uk` is **unknown** → implement as a stub until its real endpoints can be inspected. Do not invent endpoints. `temp-mail.org` has no free public API (needs a RapidAPI key) → stub, optional.
- Install tool: `megatools` (apt/brew). Verify flags with `megatools <cmd> --help` for the installed version (upstream used 1.11.1).

## 5. Layout (additions to the fork)

```
megadash/                       python package  (python -m megadash)
  __main__.py                   CLI entry + argument parsing (subcommands below)
  config.py                     data dir (~/.config/megadash), permissions helpers
  store.py                      account store + importers/exporters
  backend/
    base.py                     MegaBackend ABC, Quota, RemoteEntry
    megatools.py                subprocess implementation + output parsers
    fake.py                     in-memory backend for tests and --demo
  mail/
    base.py                     MailProvider ABC, Message
    mailtm.py                   mail.tm (documented API)
    mailgw.py                   mail.gw (same API as mail.tm; same class, other base URL)
    imap_inbox.py               any IMAP inbox, configurable address pattern (replaces mutt)
    chatgptuk.py                stub until API verified
    tempmailorg.py              stub (needs RapidAPI key)
  keepalive.py                  parallel login of all accounts
  register.py                   register_one() and register_batch() (max 5): see section 7
  ui/
    dashboard.py  files.py  prompts.py
tests/                          offline pytest suite + fixtures
PLAN.md  (this file)
```

CLI subcommands: `megadash` (opens dashboard), `megadash keepalive`, `megadash import <file>`, `megadash export`, `megadash add`, `megadash register` (single), `megadash --demo`.

## 6. Features

### 6.1 Account store (`store.py`)
- File `~/.config/megadash/accounts.json` (list of `{id, email, password, source, created, last_ok, note}`), created `0600`; warn if group/world readable. Plaintext in v1 (documented); optional later: encrypt with a master password (scrypt + Fernet).
- **Importers**: upstream `logins.txt` (`email:password`, `#` comments, split on the *first* `:` only), `registered_users.txt` (tab-separated `email  password  token`; keep unverified token in a `pending` list). **Exporter** back to `logins.txt` format for compatibility.
- Atomic writes (temp file + `os.replace`).

### 6.2 Backend (`backend/megatools.py`)
Methods: `quota`, `list`, `upload`, `download`, `mkdir`, `remove`, `move/rename`, `export_link`, `login_check`, `register`, `verify`.

| Action | megatools command (verify flags!) |
|---|---|
| login check | `megatools ls -u U -p P /Root` (exit code decides, not text) |
| quota | `megatools df -u U -p P` (parse total/used/free; also try `--mb`/`--gb` flags) |
| list | `megatools ls -l -u U -p P /Root/<dir>` |
| upload | `megatools put --path /Root/<dir> -u U -p P <file>` |
| download | `megatools get --path <localdir> -u U -p P /Root/<file>` |
| mkdir / rm / mv / export | `megatools mkdir|rm|mv|export ...` |
| register | `megatools reg -e E -p P -n NAME --register` → stdout contains `megatools reg --verify <TOKEN> @LINK@` |
| verify | `megatools reg --verify TOKEN LINK` |

Credentials: prefer a temporary `--config` (`.megarc`) file with `0600` perms per call so they do not show in `ps`; upstream notes `.megarc` supports only one account, which is fine per-call. Parsers are unit-tested with fixture strings of real megatools output (add samples captured when live access exists; write best-guess fixtures marked `# UNVERIFIED` until then).

### 6.3 Dashboard (`ui/dashboard.py`)
- `rich` table: #, e-mail, used, total, free, usage bar, status (OK / login failed / offline / unverified), last_ok. Footer: sums over reachable accounts.
- Quotas fetched concurrently (ThreadPoolExecutor, max 4), spinner, 60 s cache.
- Keys (line input is fine): `<n>` open account, `a` add existing, `n` register one new, `k` run keep-alive, `i` import, `d` remove from store (never deletes the Mega account), `r` refresh, `q` quit.

### 6.4 File manager (`ui/files.py`)
Breadcrumb + table (dirs first, size, date) and quota line. Commands: `<n>` enter/select, `..` up, `u <local>` upload, `g <n>` download (default `~/Downloads/megadash`), `m` mkdir, `rn <n> <name>`, `mv <n> <dest>`, `rm <n>` (confirm), `l <n>` public link, `b` back.

### 6.5 Keep-alive (`keepalive.py`)
Parallel (max 4) `login_check` + `ls /Root` for each account, update `last_ok`, print a summary table, non-zero exit code if any failed. Correct error handling (fixes the upstream precedence bug). Optional `--older-than 30d` filter.

### 6.6 Upstream TODO "file chunking & uploading script"
Optional, last. Per-account only: split a large file into N-byte parts and upload to **one chosen account** with reassembly instructions. Do not auto-spread data across accounts in v1.

## 7. Account creation (single account + capped batch)

**Why durable inboxes:** the owner will buy a paid Mega plan for every account created. Disposable inboxes can expire or be deleted, and without the inbox the account cannot be recovered, so the default and recommended provider is **`imap_inbox` on the owner's own domain with a catch-all** (e.g. Cloudflare Email Routing → one mailbox): addresses like `mega1@owner-domain`, `mega2@owner-domain`, … all land in one IMAP inbox. mail.tm / mail.gw are for tests and throwaway use only and the UI must warn about that when they are chosen for a real account. Some disposable domains may also be rejected by Mega or the payment provider.

`register.register_one(provider, backend, name="Bob") -> Account`:
1. Obtain an inbox: mail.tm (create inbox; documented API below), or mail.gw (same code), or `imap_inbox` (recommended: user supplies IMAP host/user/app password and an address pattern such as `mega{n}@owner-domain` for a catch-all domain or `base+{n}@gmail.com`; `{n}` is the account counter), or the stub providers.
2. Generate a strong random password with `secrets` (letters+digits only; the store has no delimiter problem, but keep it shell-friendly).
3. `backend.register(email, password, name)` → parse the verify token from stdout.
4. `provider.wait_for_message(subject_contains="MEGA", timeout=180)` (poll every 5 s) → extract the confirmation link; accept both `https://mega.nz/#confirm...` and `https://mega.nz/confirm...`; use `email` stdlib and decode QP/HTML parts.
5. `backend.verify(token, link)` → save to store with `source="registered"` → return.
Any failure aborts with the provider/megatools error text. No retries, no CAPTCHA handling.

### Batch creation (`register_batch(count, ...)`, CLI `megadash register --count N`)
- `MAX_BATCH = 5`, a module constant. `count > 5` (or < 1) raises `ValueError` before anything is created; no flag, env var or config option can raise it. Reason: the owner will manually **upgrade every account created in the batch to a paid Mega plan right after the batch finishes** and cannot keep up with more than 5 at a time.
- Sequential, one `register_one()` after the other, with a short fixed pause between accounts (e.g. 10 s). **Stop the whole batch at the first failure** (no skipping, no retry, no evasion) and report which accounts were created and which were not.
- Address numbering continues from the highest number already used for that pattern in the store (no duplicates).
- At the end print a **"to upgrade" checklist**: e-mail, password location (store, never the password itself on screen), and status `pending upgrade`. Store the field `plan: "free" | "pro-pending" | "paid"` per account; add a dashboard column and a command to mark an account `paid` once the owner has upgraded it (the tool does not buy or upgrade anything itself).
- Tests: count 6 raises; count 5 with FakeMega + fake provider creates 5; failure on account 3 stops and leaves exactly 2 in the store.

### mail.tm reference (documented, public) — base `https://api.mail.tm`
`GET /domains` → `hydra:member[0].domain` · `POST /accounts {address,password}` · `POST /token {address,password}` → `{token}` (Bearer) · `GET /messages` → `hydra:member[]` · `GET /messages/{id}` → `text`, `html`. Stay well below ~8 req/s.

### IMAP provider (`imap_inbox.py`)
`imaplib.IMAP4_SSL(host)` (Gmail: `imap.gmail.com`, app password, 2FA required by Google; own domain: the mailbox host the catch-all forwards to), search `FROM "mega"`/subject MEGA, filter by the `To:` header (also check `Delivered-To` / `X-Original-To`, because catch-all forwarding often rewrites `To`) matching the target address. Read-only (`readonly=True`). Replaces the `mutt` workflow in upstream README.

## 8. Testing

All offline: `FakeMega` backend (in-memory tree + quota) injected into the UI; scripted input via monkeypatched `input` and `Console(file=StringIO())`; `mailtm` tested with `unittest.mock`/`responses`; megatools parsers vs fixtures; importers vs upstream-format sample files (including passwords containing `:`); store permission test (0600) ; `--demo` runs everything on `FakeMega` with 3 fake accounts.

## 9. Milestones

1. Package skeleton, config, store (+ importers/exporter), tests.
2. `MegaBackend` ABC + `FakeMega` + dashboard + file manager + `--demo`. **(Fully testable offline — start here.)**
3. `megatools` backend + parser tests.
4. Keep-alive command.
5. Mail providers (mail.tm/mail.gw, IMAP) + `register_one` and capped `register_batch` with fakes.
6. README rewrite (install, quick start, security notes, verified/unverified list) and TODO.md update.
7. Move original bash scripts to `legacy/` with a note (only now).
8. Live verification once network allows; implement `chatgptuk.py`; optional chunked upload (6.6).

## 10. Definition of done

- `pytest` green offline; `python -m megadash --demo` works end to end.
- Upstream `logins.txt` can be imported unchanged; dashboard shows quotas.
- README states exactly which parts were verified live.
- Batch creation refuses more than 5 accounts (tested) and prints the upgrade checklist.
- Work is on a feature branch in the fork; no PR unless the user asks.
