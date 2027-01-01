"""What can be read in the raw database file."""

import sqlite3

import pytest

from evekonta import csvio, reports
from evekonta.crypto import OLD_PBKDF2_ITERATIONS, Vault, derive_key, new_salt, verifier_for
from evekonta.storage import SCHEMA, Db


@pytest.fixture
def vault():
    return Vault(b"k" * 32, use_dpapi=False)


def raw(path) -> bytes:
    """Every byte of the database file and its -wal file."""
    return b"".join(p.read_bytes() for p in (path, path.with_name(path.name + "-wal")) if p.exists())


def test_a_pasted_account_leaves_nothing_readable(vault, tmp_path):
    path = tmp_path / "accounts.sqlite3"
    db = Db(path)
    db.vault = vault
    csvio.add_parsed(db, vault, csvio.parse_pasted(
        "pasted_login;Pw-pasted;pasted@example.com;pasted note\nonly@example.com Pw-only\n"))
    while_open = raw(path)
    assert sorted(a["name"] for a in db.list_accounts()) == ["only@example.com", "pasted_login"]
    db.close()
    for text in (b"pasted_login", b"Pw-pasted", b"pasted@example.com", b"pasted note", b"only@example.com", b"Pw-only"):
        assert text not in while_open and text not in raw(path)


def test_names_look_the_same_everywhere_after_they_are_encrypted(vault, tmp_path):
    db = Db(":memory:")
    beta = db.add_account(name="beta", login="login1", omega_until="2026-01-01", notes="from 1.3.1")
    db.add_account(name="Alpha", login="login2", omega_until="2026-01-01")
    db.add_account(login="login3")
    db.execute("INSERT INTO characters(character_id, name, account_id, token_ok) VALUES(1, 'Pilot', ?, 0)", (beta,))
    db.execute("INSERT INTO characters(character_id, name) VALUES(2, 'Loner')")
    db.execute("INSERT INTO assets VALUES(1, 1, 587, 1, '', 60003760, 'station', 0, 0)")
    db.save_names({587: ("Rifter", "inventory_type")})

    def shown():
        csvio.export_accounts(db, vault, tmp_path / "out.csv", include_passwords=False)
        return (
            [a["name"] for a in db.list_accounts()],
            [a["login"] for a in db.list_accounts("ALPHA")],
            db.get_account(beta)["name"],
            [(c["name"], c["account_name"] or "", c["account_login"]) for c in db.list_characters()],
            [r["account"] for r in reports.character_rows(db)],
            [(a.account, a.what) for a in reports.build_alerts(db)],
            [(r["account"], r["item"]) for r in reports.find_items(db, "rifter")],
            (tmp_path / "out.csv").read_text(encoding="utf-8-sig"),
        )

    before = shown()
    assert before[0] == ["", "Alpha", "beta"] and before[6] == [("beta", "Rifter")]
    db.vault = vault
    db.seal_accounts()
    stored = [r["name"] for r in db.query("SELECT name FROM accounts ORDER BY id")]
    assert [s[:4] for s in stored] == ["enc:", "enc:", ""]
    assert shown() == before

    db.update_account(beta, name="Gamma")
    assert "Gamma" not in db.query("SELECT name FROM accounts WHERE id=?", (beta,))[0]["name"]
    db.rekey(Vault(b"n" * 32, use_dpapi=False), {})
    assert [a["name"] for a in db.list_accounts()] == ["", "Alpha", "Gamma"]
    db.close()


def test_old_text_that_starts_like_encrypted_text_still_opens(vault):
    db = Db(":memory:")
    texts = ["enc:", "enc: main", "enc:ab"]
    for text in texts:
        db.add_account(name=text, notes=text)
    db.vault = vault
    db.list_accounts()  # the check at unlock, before anything is encrypted
    db.seal_accounts()
    assert [(a["name"], a["notes"]) for a in db.list_accounts()] == [(t, t) for t in texts]
    assert not set(texts) & {v for r in db.query("SELECT name, notes FROM accounts") for v in tuple(r)}
    db.close()


OLD_TEXTS = (b"old_login", b"old@example.com", b"old note", b"old name")


def old_database(path, *, sealed_with: Vault | None = None):
    """A database file with 40 accounts as 1.2 left it (all plain text), or, with a vault,
    as 1.3 left it after its upgrade: only the name is still plain in the table, but the
    old rows can be read in the free space of the file."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA secure_delete=OFF")
    conn.executescript(SCHEMA)
    for i in range(40):
        conn.execute("INSERT INTO accounts(name, login, email, notes, created_at) VALUES(?,?,?,?,'')",
                     (f"old name {i}", f"old_login{i}", f"old@example.com{i}", f"old note {i} " * 20))
    conn.commit()
    if sealed_with:
        for row in conn.execute("SELECT login, email, notes, id FROM accounts").fetchall():
            conn.execute("UPDATE accounts SET login=?, email=?, notes=? WHERE id=?",
                         [*("enc:" + sealed_with.encrypt(text).hex() for text in row[:3]), row[3]])
        conn.commit()
    conn.close()
    assert all(text in raw(path) for text in OLD_TEXTS)


def test_nothing_of_an_old_plain_database_is_readable_after_unlock(monkeypatch, tmp_path):
    from evekonta import gui

    path = tmp_path / "accounts.sqlite3"
    old_database(path)
    db = Db(path)
    salt = new_salt()
    db.set_setting("master_salt", salt.hex())
    db.set_setting("master_verifier", verifier_for(derive_key("main password", salt, OLD_PBKDF2_ITERATIONS)))
    monkeypatch.setattr(gui.simpledialog, "askstring", lambda *a, **k: "main password")
    assert gui.ask_master_password(None, db) is not None
    while_open = raw(path)
    accounts = db.list_accounts()
    assert len(accounts) == 40 and accounts[0]["name"] == "old name 0" and accounts[0]["login"] == "old_login0"
    db.close()
    for text in OLD_TEXTS:
        assert text not in while_open and text not in raw(path)


def test_a_database_upgraded_by_1_3_is_cleaned_once(vault, tmp_path):
    path = tmp_path / "accounts.sqlite3"
    old_database(path, sealed_with=vault)
    for start in (1, 2):
        db = Db(path)
        db.vault = vault
        statements = []
        db.conn.set_trace_callback(statements.append)
        db.seal_accounts()
        assert statements.count("VACUUM") == (1 if start == 1 else 0)
        for text in OLD_TEXTS:
            assert text not in raw(path)
        assert db.get_account(1)["login"] == "old_login0" and len(db.list_accounts("old note")) == 40
        db.close()

    # an older version was used in between and saved a plain name: clean again
    conn = sqlite3.connect(path)
    conn.execute("UPDATE accounts SET name='old name again' WHERE id=1")
    conn.commit()
    conn.close()
    db = Db(path)
    db.vault = vault
    db.seal_accounts()
    assert b"old name" not in raw(path) and db.get_account(1)["name"] == "old name again"
    db.close()


def test_a_failed_clean_up_loses_nothing_and_is_tried_again(vault, tmp_path):
    path = tmp_path / "accounts.sqlite3"
    db = Db(path)
    db.vault = vault
    db.add_account(name="main", login="main_login")
    db.conn.execute("PRAGMA busy_timeout=0")
    other = sqlite3.connect(path)
    other.execute("BEGIN IMMEDIATE")  # another program writes: VACUUM is refused
    db.seal_accounts()
    assert db.get_setting("file_cleaned") == "" and db.get_account(1)["login"] == "main_login"
    other.rollback()
    other.execute("BEGIN")
    other.execute("SELECT * FROM accounts").fetchall()  # another program reads: the -wal file must stay
    db.seal_accounts()
    assert db.get_setting("file_cleaned") == "" and db.get_account(1)["login"] == "main_login"
    other.close()
    db.seal_accounts()
    assert db.get_setting("file_cleaned") == "1" and db.get_account(1)["login"] == "main_login"
    db.close()


def test_deleted_and_re_encrypted_data_leaves_the_file(vault, tmp_path):
    path = tmp_path / "accounts.sqlite3"
    db = Db(path)
    db.vault = vault
    db.seal_accounts()
    gone = db.add_account(login="gone_login")
    kept = db.add_account(login="kept_login")
    old = [row["login"].encode() for row in db.query("SELECT login FROM accounts")]
    assert all(text in raw(path) for text in old)
    db.delete_account(gone)
    db.rekey(Vault(b"n" * 32, use_dpapi=False), {})
    assert not any(text in raw(path) for text in old)
    assert db.get_account(kept)["login"] == "kept_login" and db.get_setting("file_cleaned") == "1"
    db.close()


def test_a_deleted_account_leaves_the_file_when_the_app_closes(vault, tmp_path):
    path = tmp_path / "accounts.sqlite3"
    db = Db(path)
    db.vault = vault
    db.seal_accounts()
    gone = db.add_account(login="gone_login")
    db.add_account(login="kept_login")
    old = db.query("SELECT login FROM accounts WHERE id=?", (gone,))[0]["login"].encode()
    db.delete_account(gone)
    db.close()
    assert old not in raw(path)


def test_a_clean_up_missed_after_a_password_change_is_done_at_the_next_unlock(vault, tmp_path, monkeypatch):
    path = tmp_path / "accounts.sqlite3"
    db = Db(path)
    db.vault = vault
    db.add_account(login="main_login")
    db.seal_accounts()
    new_vault = Vault(b"n" * 32, use_dpapi=False)
    with monkeypatch.context() as m:
        m.setattr(db, "clean_file", lambda: None)  # the app ends before the file is rewritten
        db.rekey(new_vault, {})
    assert db.get_setting("file_cleaned") == ""
    db.vault = new_vault
    db.seal_accounts()
    assert db.get_setting("file_cleaned") == "1" and db.get_account(1)["login"] == "main_login"
    db.close()
