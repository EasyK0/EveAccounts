"""What can be read in the raw database file."""

import pytest

from evekonta import csvio, reports
from evekonta.crypto import Vault
from evekonta.storage import Db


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
