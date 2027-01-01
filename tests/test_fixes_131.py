"""Fixes of 1.3.1."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from test_core import NOW, NOW_TS, FakeEve, db, make_syncer, vault  # noqa: F401 - fixtures

from evekonta import csvio, reports, sso
from evekonta.crypto import Vault, derive_key, new_salt, verifier_for
from evekonta.net import Response
from evekonta.storage import Db, lock_data_dir
from evekonta.sync import CharData

CID = 90000001


# --- CSV import -----------------------------------------------------------------


@pytest.mark.parametrize("passwords", [
    ['a"b;c', "x"], ["it's", "o'k"], ['"quoted"', ""], ["a,b,c", "d,e,f"], ['x""y', "line\nbreak"], ["tab\tin", "|"],
])
def test_exported_passwords_come_back_the_same(db, vault, tmp_path, passwords):  # noqa: F811
    for i, pw in enumerate(passwords):
        db.add_account(login=f"pilot{i}", password_enc=vault.encrypt(pw))
    csvio.export_accounts(db, vault, tmp_path / "out.csv", include_passwords=True)
    db2 = Db(":memory:")
    report = csvio.import_accounts_report(db2, vault, tmp_path / "out.csv")
    assert report.added == len(passwords) and report.skipped == []
    assert [vault.decrypt(a["password_enc"]) for a in db2.list_accounts()] == passwords
    db2.close()


@pytest.mark.parametrize("sep", [";", ",", "\t"])
def test_the_header_line_decides_the_separator(db, vault, tmp_path, sep):  # noqa: F811
    path = tmp_path / "in.csv"
    others = ";,\t".replace(sep, "")
    path.write_text(sep.join(["login", "password"]) + "\n" + sep.join(["pilot", f"p{others}{others}w"]) + "\n",
                    encoding="utf-8")
    report = csvio.import_accounts_report(db, vault, path)
    assert report.added == 1 and report.skipped == []
    assert vault.decrypt(db.list_accounts()[0]["password_enc"]) == f"p{others}{others}w"


def test_an_omega_date_that_cannot_be_read_is_reported(db, vault, tmp_path):  # noqa: F811
    path = tmp_path / "in.csv"
    path.write_text("login;omega\na;31/12/2026\nb;2026-12-31\nc;\n", encoding="utf-8")
    report = csvio.import_accounts_report(db, vault, path)
    assert report.added == 3 and report.skipped == []
    assert [(w.line, "31/12/2026" in w.reason) for w in report.warnings] == [(2, True)]


# --- fetching ---------------------------------------------------------------------


def _syncer(db, vault, fake):  # noqa: F811
    syncer = make_syncer(db, vault, fake)
    syncer.add_token(sso.refresh("start", "cid", transport=fake, now=NOW_TS), None)
    return syncer


def test_the_same_asset_on_two_pages_is_saved_once(db, vault):  # noqa: F811
    syncer = _syncer(db, vault, FakeEve())
    item = {"item_id": 1, "type_id": 34, "quantity": 5}
    syncer.store(CID, CharData(assets=[item, dict(item)]))
    assert db.query("SELECT COUNT(*) FROM assets")[0][0] == 1


def test_a_failed_save_changes_nothing_and_shows_an_error(db, vault, monkeypatch):  # noqa: F811
    syncer = _syncer(db, vault, FakeEve())
    syncer.store(CID, CharData(wallet=1.0, assets=[{"item_id": 1, "type_id": 34}]))
    monkeypatch.setattr(syncer, "fetch", lambda cid, token: CharData(wallet=2.0, assets=[{"item_id": 2}]))  # no type
    errors = syncer.sync_all()
    assert "Alt Jeden" in errors
    db.set_setting("later", "commit")  # must not save a half-done character
    assert [r[0] for r in db.query("SELECT item_id FROM assets")] == [1]
    row = db.list_characters()[0]
    assert row["wallet"] == 1.0 and "KeyError" in row["last_error"]


class Refusing(FakeEve):
    status = 503

    def __call__(self, method, url, headers, body):
        if "/universe/structures/" in url and self.status:
            return Response(self.status, {}, b'{"error":"x"}')
        return super().__call__(method, url, headers, body)


def test_a_structure_name_is_asked_again_after_a_server_error(db, vault):  # noqa: F811
    fake = Refusing()
    syncer = _syncer(db, vault, fake)
    syncer.sync_all()
    assert 1035466617946 not in db.known_name_ids()
    fake.status = 0
    syncer.sync_all()
    assert "Perimeter" in db.name_of(1035466617946)


def test_a_refused_structure_is_remembered_and_old_marks_are_asked_once_more(db, vault):  # noqa: F811
    fake = Refusing()
    syncer = _syncer(db, vault, fake)
    db.save_names({1035466617946: ("Structure 1035466617946 (no access)", "structure")})  # saved by 1.3.0
    fake.status = 0
    syncer.sync_all()
    assert "Perimeter" in db.name_of(1035466617946)
    db.execute("DELETE FROM names WHERE id=1035466617946")
    fake.status = 403
    syncer.sync_all()
    assert "(no access)" in db.name_of(1035466617946)
    asked = len(fake.calls)
    syncer.resolve_names()
    assert not any("/universe/structures/" in url for _, url in fake.calls[asked:])


# --- window -------------------------------------------------------------------------


def test_only_one_window_opens_the_database(tmp_path):
    first = lock_data_dir(tmp_path)
    assert first is not None and lock_data_dir(tmp_path) is None
    first.close()
    again = lock_data_dir(tmp_path)
    assert again is not None
    again.close()


@pytest.fixture
def boxes(monkeypatch):
    from evekonta import gui

    shown = []
    for name in ("showerror", "showinfo", "showwarning"):
        monkeypatch.setattr(gui.messagebox, name, lambda title, text, **_: shown.append(text))
    return shown


def test_a_database_from_another_windows_account_says_so(db, boxes, monkeypatch):  # noqa: F811
    from evekonta import gui

    salt = new_salt()
    key = derive_key("haslo-glowne", salt)
    for name, value in (("salt", salt.hex()), ("verifier", verifier_for(key)), ("iterations", "600000")):
        db.set_setting("master_" + name, value)
    db.vault = Vault(derive_key("other account", salt, 1), use_dpapi=False)  # what DPAPI refuses here
    db.add_account(login="pilot")
    db.vault = None
    monkeypatch.setattr(gui.simpledialog, "askstring", lambda *a, **k: "haslo-glowne")
    assert gui.ask_master_password(None, db) is None
    assert len(boxes) == 1 and "Windows account" in boxes[0]


def test_an_export_that_cannot_be_saved_shows_a_message(db, vault, boxes, monkeypatch, tmp_path):  # noqa: F811
    from evekonta import gui

    monkeypatch.setattr(gui.messagebox, "askyesnocancel", lambda *a, **k: False)
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **k: str(tmp_path / "missing" / "out.csv"))
    gui.App.export_csv(SimpleNamespace(db=db, vault=vault, set_status=lambda text: None))
    assert len(boxes) == 1 and "out.csv" in boxes[0]


def test_times_sort_by_time_not_by_text(db):  # noqa: F811
    soon, late = datetime(2026, 1, 2, tzinfo=timezone.utc), datetime(2026, 1, 11, tzinfo=timezone.utc)
    alerts = [reports.Alert(1, "a", "x", "w", when) for when in (late, None, soon)]
    ordered = sorted(alerts, key=lambda a: a.when_sort)
    assert [a.when for a in ordered] == [soon, late, None]
    for cid, expiry in ((1, "2026-10-21T00:00:00Z"), (2, "2026-10-12T00:00:00Z"), (3, None)):
        db.upsert_character(cid, f"P{cid}", b"", "", None)
        db.execute("INSERT INTO planets VALUES(?, 1, 'gas', 1, 1, ?)", (cid, expiry))
    db.upsert_character(4, "P4", b"", "", None)
    rows = sorted(reports.character_rows(db, NOW), key=lambda r: r["_sort"]["pi"])
    assert [r["character_id"] for r in rows] == [3, 2, 1, 4]
