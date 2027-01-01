# EveAccounts

[![CI](https://github.com/EasyK0/EveAccounts/actions/workflows/ci.yml/badge.svg)](https://github.com/EasyK0/EveAccounts/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/EasyK0/EveAccounts)](https://github.com/EasyK0/EveAccounts/releases)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A Windows desktop app that keeps the logins of many game accounts in an encrypted vault on your own PC and shows what needs attention on each of them.

It is made for EVE Online, an online space game in which one player can own many accounts, each with up to three characters. Skill training, factory jobs and planet colonies go on while the player is offline, so with many accounts it is hard to remember what has to be done where. EveAccounts keeps the login data in one searchable list, puts every character in one sortable table and lists what needs your attention today.

- **Local only.** All data stays in a SQLite file on your PC (`%LOCALAPPDATA%\EveKonta\evekonta.sqlite3`). There is no server, no cloud and no telemetry.
- **Official API only.** Game data comes from ESI, the public web API of CCP, the company behind EVE Online. The app never touches the game client.
- **Standard library only.** Pure Python 3.11+ with Tkinter: nothing to `pip install` to run it.

![Alerts view](docs/alerts.png)

The app window is called **EveKonta** ("konta" is Polish for "accounts").

## Features

Game words: **SP** = skill points, **ISK** = the game's money, **PI** = production on planets, **Omega** = the paid subscription of an account.

| Tab | What it shows |
|---|---|
| **Alerts** | Empty or paused skill queues, queues ending within 24 h, finished industry jobs, stopped or expiring PI extractors, Omega ending soon, and characters whose login has expired |
| **Characters** | SP, queue end, current skill, wallet, asset value, jobs, PI and location for every character, with search |
| **Wealth** | Total ISK and asset value across all characters, plus a "where is my Sabre?" search (a Sabre is a ship) that shows the item, character, account and station |
| **Accounts** | Login, password, e-mail, e-mail password, Omega date and notes. Searchable, with one-click copy. CSV import/export, or paste a list in almost any format |
| **Settings** | EVE application, refresh interval, parallel downloads, language (English / Polish) |

![Characters view](docs/characters.png)

| Wealth: "where is my Sabre?" | Accounts |
|---|---|
| ![Wealth view](docs/wealth.png) | ![Accounts view](docs/accounts.png) |

![Short walk through the tabs](docs/demo.gif)

<sub>Screenshots use generated demo data (made-up accounts and characters).</sub>

## Technologies

Python 3.11+ (standard library only), Tkinter, SQLite, Windows DPAPI and the Win32 clipboard through `ctypes`, OAuth 2.0 with PKCE, REST. Tests with pytest, linting with Ruff, CI and releases with GitHub Actions.

## How it works

Each character logs in once on the official EVE login page (SSO). The app stores the token it gets, encrypted, and uses it to fetch the data of all characters in parallel. Every character is saved in one transaction. The alerts and tables are then built from the local database.

| File | What it does |
|---|---|
| [`gui.py`](evekonta/gui.py) | Tkinter window: tabs, dialogs, background refresh queue |
| [`sync.py`](evekonta/sync.py) | Fetches skills, queue, wallet, location, jobs, PI and assets per character in a thread pool |
| [`net.py`](evekonta/net.py) | ESI client: retries, `Retry-After`, error-limit pause, paging |
| [`sso.py`](evekonta/sso.py) | EVE SSO: PKCE, token exchange and refresh, callback server on localhost |
| [`crypto.py`](evekonta/crypto.py) | Vault: DPAPI plus a key from the master password; a fallback without DPAPI for tests and development on other systems |
| [`storage.py`](evekonta/storage.py) | SQLite schema and queries (WAL mode, thread-safe) |
| [`reports.py`](evekonta/reports.py) | Alerts, totals, "where is" search |
| [`csvio.py`](evekonta/csvio.py) | Import and export of CSV files and pasted account lists |
| [`clip.py`](evekonta/clip.py) | Clipboard writes that Windows keeps out of its history and cloud sync |
| [`i18n.py`](evekonta/i18n.py) | English and Polish texts |

The network layer takes a pluggable transport. The tests use it to run the whole flow (token refresh, ESI paging, retries, sync and alerts) against fake responses, without touching the network.

## Security

| In the database file | Data |
|---|---|
| **Encrypted** | Account names, logins, passwords, e-mails, e-mail passwords, notes, the login tokens of the characters, and the Secret Key of your EVE application if you enter one |
| **Not encrypted** | Character names and which of them share an account, Omega dates, wallet, skill points and skill queue, assets, industry jobs, planets, location, time and errors of the last fetch, and the settings with the Client ID |

- **Two keys are needed to decrypt.** Secrets are encrypted with Windows **DPAPI**, using a key derived from your **master password** (PBKDF2-HMAC-SHA256, 600,000 iterations, random salt) as extra entropy. Reading them takes both your Windows login *and* the master password. In a copy of the file on another PC or Windows account, only the second row of the table can be read.
- **Search still works.** It runs on the decrypted list in memory.
- **Old text does not stay in the file.** Deleted and replaced text is overwritten with zeros, at the latest when the app is closed. The file is also rewritten once after an upgrade from an older version and after every master password change. Copies of the file that you made earlier are not changed by this.
- **Changing the master password is all or nothing.** Everything is encrypted again in one transaction; if any step fails, nothing changes.
- **The master password is not stored.** The app keeps only a salted check value and compares it in constant time.
- **Copied passwords are cleared after 30 seconds** if they are still on the clipboard, and they are kept out of the Windows clipboard history (Win+V) and cloud sync. There are limits: if you close the app before the 30 seconds are over, the password stays on the clipboard. If another program blocks the clipboard at that moment, the app uses the normal way to copy, which Windows may save in the history. Logins and e-mails are always copied the normal way and are not cleared.
- **SSO follows best practice.** OAuth 2.0 Authorization Code with **PKCE** and a random `state`. The one-shot callback server binds to `127.0.0.1` only. You can use the app without a client secret.
- **Least privilege.** It only requests read scopes, plus `esi-planets.manage_planets.v1`, which ESI requires to *read* colony details.
- **The repo stays clean.** A CI job fails if a database, CSV export or account list is ever committed.

> The master password cannot be recovered. Back up your accounts with **Export CSV** and keep the file somewhere safe, such as a password manager or an encrypted drive. An exported CSV is plain text, and the app warns before saving one with passwords into a OneDrive folder. Cells that Excel would run as a formula (starting with `=`, `+`, `-`, `@`) get a `'` in front; importing the file takes it off again.

## Installation

Requires Windows 10/11 and [Python 3.11+](https://www.python.org/downloads/).

1. Download the [latest release](https://github.com/EasyK0/EveAccounts/releases) and unpack it.
2. Run `start.bat`. Use `start-z-konsola.bat` instead ("start with console") to keep a console window open for error output.
3. Choose a master password.

## Usage

1. Add accounts by importing a CSV (see [`konta-przyklad.csv`](konta-przyklad.csv), the example file), pasting a list, or typing them in by hand.
2. To fetch character data, create an application at [developers.eveonline.com](https://developers.eveonline.com/applications) once:
   - **Connection type:** Authentication & API Access, with the scopes listed in the Settings tab (there is a copy button),
   - **Callback URL:** `http://localhost:8765/callback`,
   - paste the **Client ID** into Settings and save.
3. Add characters: select an account, click **Add character to account…** and log in. Use the incognito link to switch between accounts, so SSO doesn't reuse the previous login. After that, tokens refresh automatically.

Data is fetched on demand and every 30 minutes while the app is open (you can change or switch off the interval). Requests run in parallel (6 by default) and respect ESI's error-limit headers, so the first fetch for hundreds of characters takes a while.

## Tests

```sh
pip install -e .[dev]
pytest
ruff check .
```

CI runs the tests on Windows with Python 3.11 and 3.13, along with the lint and private-file checks. Some tests read the raw bytes of a database file and check that no login, e-mail, note or account name can be found in it.

## License

[MIT](LICENSE). EVE Online and the EVE logo are trademarks of CCP hf. This project is not affiliated with or endorsed by CCP.
