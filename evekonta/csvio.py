"""Account list import/export as CSV (e.g. from Excel)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from dataclasses import field as dc_field
from pathlib import Path

from .crypto import Vault
from .i18n import get_language, tr
from .reports import parse_omega
from .storage import Db

COLUMNS = {
    "name": ("nazwa", "name", "konto", "account"),
    "login": ("login", "username", "user", "uzytkownik", "użytkownik"),
    "password": ("haslo", "hasło", "password", "pass"),
    "email": ("email", "e-mail", "mail"),
    "email_password": ("haslo_email", "hasło_email", "haslo email", "hasło email", "email_password",
                       "haslo do maila", "hasło do maila"),
    "omega_until": ("omega", "omega_do", "omega do", "omega_until"),
    "notes": ("notatki", "notes", "uwagi"),
}

# export header per language (import accepts both)
EXPORT_HEADERS = {
    "en": {"name": "name", "login": "login", "password": "password", "email": "email",
           "email_password": "email_password", "omega": "omega", "notes": "notes", "characters": "characters"},
    "pl": {"name": "nazwa", "login": "login", "password": "haslo", "email": "email",
           "email_password": "haslo_email", "omega": "omega", "notes": "notatki", "characters": "postacie"},
}


# Excel runs a cell that starts with one of these as a formula ("CSV injection"), so the
# export puts ' in front (Excel shows the text as it is) and the import takes it off again.
_FORMULA_START = "=+-@\t\r'"  # ' too, so a value that really starts with ' comes back whole


def _guard(cell: str) -> str:
    return "'" + cell if cell[:1] and cell[0] in _FORMULA_START else cell


def _unguard(cell: str) -> str:
    return cell[1:] if len(cell) > 1 and cell[0] == "'" and cell[1] in _FORMULA_START else cell


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1250"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _map_header(header: list[str]) -> dict[str, int]:
    norm = [h.strip().lower() for h in header]
    mapping = {}
    for field, names in COLUMNS.items():
        for i, h in enumerate(norm):
            if h in names:
                mapping[field] = i
                break
    return mapping


@dataclass
class SkippedRow:
    line: int  # line number in the file (the header is line 1)
    reason: str


@dataclass
class ImportReport:
    added: int = 0
    skipped: list[SkippedRow] = dc_field(default_factory=list)
    warnings: list[SkippedRow] = dc_field(default_factory=list)  # imported, but something in the row is off


def import_accounts_report(db: Db, vault: Vault, path: Path) -> ImportReport:
    """Imports accounts and says which rows were skipped and why: login already in the
    database, login repeated in the file, or a row with neither login nor e-mail."""
    text = _read_text(Path(path))
    # Only the separator is guessed, from the header; a guess from the rows can take a
    # password's own characters for separators or quotes and cut it.
    header_line = text.lstrip().partition("\n")[0]
    reader = csv.reader(io.StringIO(text), delimiter=max(";,\t", key=header_line.count))
    report = ImportReport()
    header = next(reader, None)
    if header is None:
        return report
    mapping = _map_header(header)
    if "login" not in mapping and "email" not in mapping:
        raise ValueError(tr("The file needs a header row with a 'login' or 'email' column"))
    in_db = db.account_logins()
    seen_at: dict[str, int] = {}  # login -> line where this file added it

    def get(row, name):
        i = mapping.get(name)
        return _unguard(row[i].strip()) if i is not None and i < len(row) else ""

    while True:
        start = reader.line_num + 1  # a quoted cell can span lines; report where the row starts
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            report.skipped.append(SkippedRow(start, tr("unreadable row ({error})", error=exc)))
            continue
        if not any(cell.strip() for cell in row):
            continue
        login, email = get(row, "login"), get(row, "email")
        key = login.lower()
        if not login and not email:
            report.skipped.append(SkippedRow(start, tr("no login and no e-mail")))
            continue
        if key and key in in_db:
            report.skipped.append(SkippedRow(start, tr("login {login} is already in the database", login=login)))
            continue
        if key and key in seen_at:
            report.skipped.append(SkippedRow(start, tr("login {login} repeats line {line}", login=login,
                                                       line=seen_at[key])))
            continue
        omega = get(row, "omega_until")
        if omega and parse_omega(omega) is None:
            report.warnings.append(SkippedRow(start, tr("Omega date {date} is not YYYY-MM-DD, so it gives no alerts",
                                                        date=omega)))
        db.add_account(
            name=get(row, "name"), login=login, email=email,
            password_enc=vault.encrypt(get(row, "password")),
            email_password_enc=vault.encrypt(get(row, "email_password")),
            omega_until=omega, notes=get(row, "notes"),
        )
        if key:
            seen_at[key] = start
        report.added += 1
    return report


def import_accounts(db: Db, vault: Vault, path: Path) -> tuple[int, int]:
    """Returns (added, skipped). See import_accounts_report for the reasons."""
    report = import_accounts_report(db, vault, path)
    return report.added, len(report.skipped)


def export_accounts(db: Db, vault: Vault, path: Path, include_passwords: bool) -> int:
    rows = db.list_accounts()
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh, delimiter=";")
        h = EXPORT_HEADERS.get(get_language(), EXPORT_HEADERS["en"])
        header = [h["name"], h["login"], h["email"], h["omega"], h["notes"], h["characters"]]
        if include_passwords:
            header[2:2] = [h["password"]]
            header.insert(4, h["email_password"])
        writer.writerow(header)
        for r in rows:
            line = [r["name"], r["login"], r["email"], r["omega_until"], r["notes"], r["characters"]]
            if include_passwords:
                line[2:2] = [vault.decrypt(r["password_enc"])]
                line.insert(4, vault.decrypt(r["email_password_enc"]))
            writer.writerow([_guard(str(cell or "")) for cell in line])
    return len(rows)


# --- pasting an account list (any format, one account per line) -------------

_SEPARATORS = ["\t", ";", "|", ":", ","]
_HEADER_WORDS = {"login", "haslo", "hasło", "password", "email", "e-mail", "mail", "nazwa", "name", "username"}


def _is_email(text: str) -> bool:
    text = text.strip()
    return "@" in text and "." in text.split("@")[-1] and " " not in text


def _pick_separator(lines: list[str]) -> str | None:
    best, best_count = None, 0
    for sep in _SEPARATORS:
        count = sum(1 for line in lines if sep in line)
        if count > best_count:
            best, best_count = sep, count
    # the separator must be in most lines, otherwise split on spaces
    return best if best and best_count >= max(1, len(lines) // 2) else None


def parse_pasted(text: str, with_passwords: bool = True) -> list[dict]:
    """Recognizes lists like `login:password`, `login;password;mail`, `mail password`,
    `login | password | mail | note`. The field with @ is the e-mail and the first field
    before it is the login. Everything between the login and the e-mail is the password
    (it may contain the separator or spaces); fields after the e-mail go to notes."""
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("#")]
    if not lines:
        return []
    sep = _pick_separator(lines)
    accounts = []
    header: dict[str, int] = {}
    for index, line in enumerate(lines):
        parts = [p.strip() for p in (line.split(sep) if sep and sep in line else line.split())]
        if not header:
            parts = [p for p in parts if p]
        if not parts:
            continue
        if index == 0 and sum(1 for p in parts if p.lower() in _HEADER_WORDS) >= 2:
            header = _map_header(parts)  # the header says which column is which
            continue
        if header:
            def col(field, header=header, parts=parts):
                i = header.get(field)
                return parts[i] if i is not None and i < len(parts) else ""
            row = {"login": col("login") or col("email"), "password": col("password"),
                   "email": col("email"),
                   "notes": " ".join(x for x in [col("notes")] + [p for i, p in enumerate(parts)
                                     if i not in header.values() and p] if x)}
            if col("name"):
                row["name"] = col("name")
            if any(row.values()):
                accounts.append(row)
            continue
        at = next((i for i, p in enumerate(parts) if _is_email(p)), None)
        email = parts[at] if at is not None else ""
        before = parts[:at] if at is not None else parts
        after = parts[at + 1:] if at is not None else []
        rest = before + after
        if not with_passwords:
            login = rest[0] if rest else email
            password, notes = "", " ".join(rest[1:])
        elif not before:
            # "mail password [note]"
            login, password, notes = email, after[0] if after else "", " ".join(after[1:])
        else:
            # "login password... [mail [note]]": a password may hold the separator or spaces,
            # so everything between the login and the e-mail is the password, never a note.
            login = before[0]
            password = (sep if sep and sep in line else " ").join(before[1:])
            notes = " ".join(after)
        accounts.append({"login": login, "password": password, "email": email, "notes": notes})
    return accounts


def add_parsed(db: Db, vault: Vault, accounts: list[dict]) -> tuple[int, int]:
    existing = db.account_logins()
    added = skipped = 0
    for acc in accounts:
        login = acc["login"]
        if login and login.lower() in existing:
            skipped += 1
            continue
        db.add_account(name=acc.get("name") or login, login=login, email=acc.get("email", ""),
                       password_enc=vault.encrypt(acc.get("password", "")), notes=acc.get("notes", ""))
        if login:
            existing.add(login.lower())
        added += 1
    return added, skipped
