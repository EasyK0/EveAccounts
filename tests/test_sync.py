"""Saving fetched characters and structure names."""

from test_core import NOW_TS, FakeEve, make_syncer

from evekonta import sso
from evekonta.net import Response
from evekonta.sync import CharData

CID = 90000001


def _syncer(db, vault, fake):
    syncer = make_syncer(db, vault, fake)
    syncer.add_token(sso.refresh("start", "cid", transport=fake, now=NOW_TS), None)
    return syncer


def test_the_same_asset_on_two_pages_is_saved_once(db, vault):
    syncer = _syncer(db, vault, FakeEve())
    item = {"item_id": 1, "type_id": 34, "quantity": 5}
    syncer.store(CID, CharData(assets=[item, dict(item)]))
    assert db.query("SELECT COUNT(*) FROM assets")[0][0] == 1


def test_a_failed_save_changes_nothing_and_shows_an_error(db, vault, monkeypatch):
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


def test_a_structure_name_is_asked_again_after_a_server_error(db, vault):
    fake = Refusing()
    syncer = _syncer(db, vault, fake)
    syncer.sync_all()
    assert 1035466617946 not in db.known_name_ids()
    fake.status = 0
    syncer.sync_all()
    assert "Perimeter" in db.name_of(1035466617946)


def test_a_refused_structure_is_remembered_and_old_marks_are_asked_once_more(db, vault):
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
