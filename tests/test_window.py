"""The window: one at a time, its messages and the order of the tables."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from test_core import NOW

from evekonta import reports
from evekonta.crypto import Vault, derive_key, new_salt, verifier_for
from evekonta.storage import lock_data_dir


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


def test_a_database_from_another_windows_account_says_so(db, boxes, monkeypatch):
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


def test_an_export_that_cannot_be_saved_shows_a_message(db, vault, boxes, monkeypatch, tmp_path):
    from evekonta import gui

    monkeypatch.setattr(gui.messagebox, "askyesnocancel", lambda *a, **k: False)
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **k: str(tmp_path / "missing" / "out.csv"))
    gui.App.export_csv(SimpleNamespace(db=db, vault=vault, set_status=lambda text: None))
    assert len(boxes) == 1 and "out.csv" in boxes[0]


def test_times_sort_by_time_not_by_text(db):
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
