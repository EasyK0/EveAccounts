# Changelog

All notable changes to EveKonta. Adding a new version at the top publishes a GitHub release for it.

## [Unreleased]

- `start-z-konsola.bat` is now `start-with-console.bat`, and the example file `konta-przyklad.csv` is now `example-accounts.csv`. The database and its folder keep their names.
- The app tells the EVE servers the address of this repo in its User-Agent. The README is shorter.
- Looking up names asks the EVE servers once less when one of the IDs is unknown.

## [1.3.2] - 2027-01-01

**Please update.** In older versions some logins could be read in the database file `%LOCALAPPDATA%\EveKonta\evekonta.sqlite3` without the master password, by anyone who could open that file or a copy of it.

What could be read:

- The names of all accounts. "Paste accounts" uses the login as the name when the list has no names (or the e-mail when there is no login either), so these logins and e-mails could be read too.
- Logins, e-mails and notes saved before 1.3.0. Version 1.3.0 encrypted them, but parts of the old text stayed in unused space of the file.

Passwords, e-mail passwords and character tokens were always encrypted, with one exception: before 1.3.0 the end of a password could be saved in the notes or the e-mail, which were not encrypted then. This happened to a password with the separator or a space in it that was added with "Paste accounts" (in 1.2.1 only when the list had a header line), and to a password with a quote together with the separator that came from "Import CSV".

What to do:

1. Start 1.3.2 and enter your master password once. The app encrypts the names and cleans the file by itself. What you see, search and export stays the same.
2. Delete copies and backups of the database file made with older versions, because the text can still be read there.
3. If you added a password like that before 1.3.0, change it.
4. Do not open the database with 1.3.1 or older again. It shows unreadable account names, and after a master password change there the new version cannot open the database any more.

Changes:

- Security: account names are encrypted like logins, e-mails and notes. Existing names are encrypted when you unlock the app.
- Security: the database file is rewritten once at unlock, and again after every master password change, so that no old text is left in it. Deleted or replaced text is now overwritten with zeros.
- An old name or note that starts with `enc:` no longer stops the database from opening.
- README: a list of what is encrypted in the database and what is not, the limits of clearing the clipboard, and a first paragraph for people who do not play EVE Online.
- The example CSV and the help text of "Paste accounts" use example.com addresses.
- New tests search the raw database file for readable text and check the Windows encryption.
- New screenshots, taken on Windows 11.

## [1.3.1] - 2026-12-22

- **Import CSV cut some passwords** that contain a quote together with the separator (`a"b;c` became `a"b`), and could swallow the next row. If you imported a CSV before, check passwords with `"` in them. An Omega date the app cannot read (like `31/12/2026`) is now reported after the import.
- A character whose assets changed during a fetch could be saved only in part and still show "OK". Now it is saved whole or not at all, and the error shows in the Status column.
- Only one EveKonta window opens at a time: after a master password change in one window, another one could save data with the old password.
- A database copied from another PC or Windows account gives a clear message instead of closing at the start; the same for a CSV export that cannot be saved (for example the file is open in Excel).
- Structure names: "(no access)" stays only when access is really refused, not after a server error. Names already marked that way are asked for once more.
- The "When" column in Alerts and the PI column sort by time, not by text.
- Paste accounts: the help text says that without an e-mail everything after the login is the password.

## [1.3.0] - 2026-12-16

- Security: logins, e-mails and notes are now encrypted in the database like the passwords. An older database is encrypted on the first unlock. Search works as before (it runs on the decrypted list).
- Security: the master key now uses 600,000 PBKDF2 iterations (was 300,000), and the count is saved in the vault. Vaults from older versions open with their old count and are moved to the new one at unlock. Unlocking takes about 0.3 s longer.
- Changing the master password is all or nothing: everything is decrypted first and written again in one transaction. Before, an error halfway (for example damaged data) could leave part of the vault under the old password.
- Export CSV: cells starting with `=`, `+`, `-` or `@` get a `'` in front, so Excel never runs them as formulas; Import CSV takes it off again. Saving a CSV with passwords into a OneDrive folder asks first.

## [1.2.1] - 2026-12-15

- Paste accounts: a password with the separator or spaces in it (`pilot1:pa:ss`, `pilot1 my secret pass`) was cut at the first one, and the rest was saved in the notes, which are not encrypted. Everything between the login and the e-mail is now the password; only fields after the e-mail go to notes.
- The asset value of a character that sold or moved everything kept its old number in the wealth report; it now drops to 0.
- README: new screenshots of every main tab and a short GIF, all on made-up demo data.

## [1.2.0] - 2026-12-09

- Removed the `evekonta.egg-info/` build folder that was committed by mistake; `*.egg-info/` is now ignored.
- Security (Linux and macOS only; Windows keeps DPAPI): passwords are now encrypted with separate keys for encryption and for the integrity check, both derived from the master password (format F2). Data saved by older versions still opens and is written in the new format on the next save.
- Alerts tab: pick one account to see only its alerts, and sort by "Omega ending first" or "Most urgent first". The tab title still counts urgent alerts of all accounts.
- Omega alerts say how many days are left ("Omega ends in 2 days", "tomorrow", "today"). The alert builder can also sort Omega alerts first (expired and soonest end on top) and keep only one account's alerts; new tests cover both.
- Import CSV window: the summary lists each skipped row as "Line N: reason" (first 20, then how many more), in English or Polish.
- CSV import says which rows it skipped and why, with the line number in the file: login already in the database, login repeated in the same file (with the line it repeats), a row with neither login nor e-mail (these were imported as empty accounts before), or an unreadable row. A quoted cell spanning several lines is counted from the line where its row starts.
- Copied passwords are kept out of the Windows clipboard history and cloud clipboard sync.
- `pyproject.toml` (installable with `pip install -e .[dev]`), ruff lint in CI, code cleanups.
- MIT license, screenshots and a rewritten README with the security model and architecture.
- CI: tests run on Windows with Python 3.11 and 3.13, and a check fails the build if an account list, export or database file is ever committed.

## [1.1.0] - 2026-10-28

- The app is now in English by default, with Polish as a second language (Settings → Language / Język). The window switches language right away.
- Alerts, table columns, dialogs, error messages and the SSO login page follow the chosen language.
- CSV export uses English column names (Polish ones in Polish mode); import accepts both.
- New tests check that every text has a Polish translation with the same placeholders.

## [1.0.0] - 2026-10-11

- Encrypted account vault (Windows DPAPI + master password) with CSV import and export.
- EVE SSO login per character; one table with skills, wallet, assets, industry jobs, PI and location for all characters.
- Alerts for empty skill queues, finished jobs, PI extractors, Omega expiry and expired logins.
- "Where is my item" search across all characters.
