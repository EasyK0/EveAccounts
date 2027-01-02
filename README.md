# EveAccounts

[![CI](https://github.com/EasyK0/EveAccounts/actions/workflows/ci.yml/badge.svg)](https://github.com/EasyK0/EveAccounts/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/EasyK0/EveAccounts)](https://github.com/EasyK0/EveAccounts/releases)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

EveAccounts is a Windows desktop app that keeps the logins of many game accounts encrypted on your own PC and shows what needs attention on each of them.

It is made for EVE Online, an online space game in which one player can own many accounts, each with up to three characters. Skill training, factory jobs and planet colonies go on while the player is offline, so with many accounts it is hard to remember what has to be done where.

![Alerts view](docs/alerts.png)

The app window is called EveKonta ("konta" is Polish for "accounts"). The pictures use made-up accounts and characters.

## What it does

- The Alerts tab lists what needs you today: empty or paused skill queues, queues that end within 24 hours, finished factory jobs, planet extractors that stopped or end soon, subscriptions that run out and characters whose login has expired.
- The Characters tab puts every character in one sortable table: skill points, skill queue, wallet, asset value, jobs, planets and location.
- The Wealth tab adds up money and assets, and answers "where is my Sabre?" (a Sabre is a ship) with the character, account and station.
- The Accounts tab holds logins, passwords, e-mails, subscription dates and notes. You can search it, copy a field with one click, import and export CSV, or paste a list in almost any format.

The app is in English and Polish.

![Characters view](docs/characters.png)

| Wealth: "where is my Sabre?" | Accounts |
|---|---|
| ![Wealth view](docs/wealth.png) | ![Accounts view](docs/accounts.png) |

![Short walk through the tabs](docs/demo.gif)

Words of the game you will see in the app: SP are skill points, ISK is the game's money, PI is production on planets, and Omega is the paid subscription of an account.

## Installation

You need Windows 10 or 11 and [Python 3.11+](https://www.python.org/downloads/). Nothing else has to be installed.

1. Download the [latest release](https://github.com/EasyK0/EveAccounts/releases) and unpack it.
2. Run `start.bat`, or `start-with-console.bat` to keep a console window open for error output.
3. Choose a master password.

The master password cannot be recovered. Back up your accounts with **Export CSV** and keep the file somewhere safe, such as a password manager or an encrypted drive, because an exported CSV is plain text.

## Usage

1. Add accounts: import a CSV (see [`example-accounts.csv`](example-accounts.csv)), paste a list, or type them in by hand.
2. To fetch character data, create an application once at [developers.eveonline.com](https://developers.eveonline.com/applications). Choose the connection type "Authentication & API Access", the scopes listed in the Settings tab (there is a copy button) and the callback URL `http://localhost:8765/callback`. Then paste its Client ID into Settings and save.
3. Select an account, click **Add character to account…** and log in on the official EVE login page. Use the incognito link to switch between accounts, so that the page does not reuse the previous login. Each character logs in once; after that the app renews its access by itself.

Data is fetched on demand and every 30 minutes while the app is open; you can change the interval or switch it off. Six characters are fetched at a time by default, and the app slows down when the game's API asks for it, so the first fetch for hundreds of characters takes a while.

## Security

All data stays in one SQLite file on your PC, `%LOCALAPPDATA%\EveKonta\evekonta.sqlite3`. The app has no server and no telemetry. Game data comes from ESI, the public web API of CCP, the company behind EVE Online. The app never touches the game client.

| In the database file | Data |
|---|---|
| Encrypted | Account names, logins, passwords, e-mails, e-mail passwords, notes, the login tokens of the characters, and the Secret Key of your EVE application if you enter one |
| Not encrypted | Character names and which of them share an account, Omega dates, wallet, skill points and skill queue, assets, industry jobs, planets, location, time and errors of the last fetch, and the settings with the Client ID |

- Reading the encrypted data takes both your Windows login and the master password. It is encrypted with Windows DPAPI, with a key derived from the master password (PBKDF2-HMAC-SHA256, 600,000 iterations, random salt) as extra entropy. In a copy of the file on another PC or Windows account only the second row of the table can be read.
- The master password is not stored, only a salted check value. Changing it encrypts everything again in one transaction; if any step fails, nothing changes.
- Deleted and replaced text is overwritten with zeros, at the latest when the app is closed. The file is also rewritten once after an upgrade from an older version and after every master password change. Copies of the file that you made earlier are not changed by this.
- A copied password is cleared after 30 seconds if it is still on the clipboard, and it is kept out of the Windows clipboard history (Win+V) and cloud sync. If you close the app before that, the password stays on the clipboard. If another program blocks the clipboard at that moment, the app uses the normal way to copy, which Windows may save in the history. Logins and e-mails are always copied the normal way and are not cleared.
- Characters log in with OAuth 2.0 with PKCE and a random `state`; a client secret is optional. The callback server listens on `127.0.0.1` only. The app requests read scopes, plus `esi-planets.manage_planets.v1`, which ESI requires to read colony details.
- The app warns before it saves a CSV with passwords into a OneDrive folder. Cells that Excel would run as a formula (starting with `=`, `+`, `-`, `@`) get a `'` in front; importing the file takes it off again.
- A CI check fails if a database, a CSV export or the account list `konta-lista.txt` is committed to this repo.

## How it works

The app is written in Python with Tkinter and SQLite and uses only the standard library. It fetches the data of all characters in parallel and saves each character in one transaction. The alerts and tables are then built from the local database.

| File | What it does |
|---|---|
| [`gui.py`](evekonta/gui.py) | Window: tabs, dialogs, background refresh |
| [`sync.py`](evekonta/sync.py) | Fetches and saves the data of each character |
| [`net.py`](evekonta/net.py) | ESI client: retries, error limit, paging |
| [`sso.py`](evekonta/sso.py) | EVE login: PKCE, tokens, callback server |
| [`crypto.py`](evekonta/crypto.py) | Encryption with DPAPI and the master password, and a fallback without DPAPI for tests and development on other systems |
| [`storage.py`](evekonta/storage.py) | SQLite schema and queries |
| [`reports.py`](evekonta/reports.py) | Alerts, totals, "where is" search |
| [`csvio.py`](evekonta/csvio.py) | CSV files and pasted account lists |
| [`clip.py`](evekonta/clip.py) | Clipboard writes that Windows keeps out of its history |
| [`i18n.py`](evekonta/i18n.py) | English and Polish texts |

## Tests

```sh
pip install -e .[dev]
pytest
ruff check .
```

The tests run the whole flow, from token refresh to alerts, against fake API responses and need no network. Some of them read the raw bytes of a database file and check that no login, e-mail, note or account name can be found in it. Run them on Windows: on other systems a few of them fail. CI uses Windows with Python 3.11 and 3.13.

## License

[MIT](LICENSE). EVE Online and the EVE logo are trademarks of CCP hf. This project is not affiliated with or endorsed by CCP.
