import base64
import json
import sys
import urllib.parse
from datetime import datetime, timezone

import pytest

from evekonta import csvio, i18n, reports, sso
from evekonta.crypto import OLD_PBKDF2_ITERATIONS, Vault, WrongPassword, derive_key, new_salt, verifier_for
from evekonta.net import EsiClient, EsiError, Response
from evekonta.storage import Db
from evekonta.sync import CharData, Syncer, resolve_asset_roots, summarize_queue

NOW = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
NOW_TS = NOW.timestamp()


def jwt_for(cid, name):
    payload = base64.urlsafe_b64encode(json.dumps(
        {"sub": f"CHARACTER:EVE:{cid}", "name": name, "scp": sso.SCOPES}).encode()).rstrip(b"=").decode()
    return f"x.{payload}.y"


def ok(data, headers=None):
    return Response(200, headers or {}, json.dumps(data).encode())


@pytest.fixture
def vault():
    salt = new_salt()
    key = derive_key("tajne", salt)
    return Vault(key, use_dpapi=False)


@pytest.fixture
def db():
    d = Db(":memory:")
    yield d
    d.close()


def test_vault_roundtrip_and_wrong_password():
    salt = new_salt()
    key = derive_key("haslo-glowne", salt)
    v = Vault(key, use_dpapi=False)
    blob = v.encrypt("MojeHaslo!ąę")
    assert blob and b"MojeHaslo" not in blob
    assert v.decrypt(blob) == "MojeHaslo!ąę"
    assert v.encrypt("") is None and v.decrypt(None) == ""
    with pytest.raises(WrongPassword):
        Vault.unlock("zle", salt, verifier_for(key))
    other = Vault(derive_key("inne", salt), use_dpapi=False)
    with pytest.raises(WrongPassword):
        other.decrypt(blob)


def test_fallback_uses_separate_keys_and_reads_old_data():
    import hashlib
    import hmac
    import os

    key = derive_key("haslo-glowne", new_salt())
    v = Vault(key, use_dpapi=False)
    blob = v.encrypt("sekret")
    assert blob[:2] == b"F2"
    # Any changed byte is caught by the MAC.
    for i in (2, 20, len(blob) - 1):
        bad = bytearray(blob)
        bad[i] ^= 1
        with pytest.raises(WrongPassword):
            v.decrypt(bytes(bad))
    with pytest.raises(WrongPassword):
        v.decrypt(b"F2short")
    # Data saved by older versions (F1: one key for keystream and MAC) still opens.
    nonce, data = os.urandom(16), b"stare-haslo"
    stream = hashlib.sha256(key + nonce + (0).to_bytes(8, "big")).digest()
    ct = bytes(a ^ b for a, b in zip(data, stream[: len(data)], strict=True))
    old = b"F1" + nonce + ct + hmac.new(key, nonce + ct, hashlib.sha256).digest()
    assert v.decrypt(old) == "stare-haslo"
    # The F2 keystream is not the F1 one, so the vault key is not used twice.
    assert blob[18:-32] != bytes(a ^ b for a, b in zip(b"sekret", stream[:6], strict=True))


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI exists only on Windows")
def test_windows_encryption_needs_the_right_key_and_unchanged_data():
    salt = new_salt()
    v = Vault(derive_key("main password", salt))  # no use_dpapi: the same choice as in the app
    blob = v.encrypt("My password!ąę")
    assert blob[:2] == b"D1" and b"My password" not in blob
    assert v.decrypt(blob) == "My password!ąę"
    with pytest.raises(WrongPassword):
        Vault(derive_key("other password", salt)).decrypt(blob)
    for i in (len(blob) // 2, len(blob) - 1):
        bad = bytearray(blob)
        bad[i] ^= 1
        with pytest.raises(WrongPassword):
            v.decrypt(bytes(bad))


def test_queue_summary():
    q = [
        {"skill_id": 3300, "finished_level": 5, "queue_position": 0,
         "start_date": "2026-10-10T00:00:00Z", "finish_date": "2026-10-11T18:00:00Z"},
        {"skill_id": 3301, "finished_level": 4, "queue_position": 1,
         "start_date": "2026-10-11T18:00:00Z", "finish_date": "2026-10-13T00:00:00Z"},
        {"skill_id": 1, "finished_level": 1, "queue_position": -1, "finish_date": "2026-10-01T00:00:00Z"},
    ]
    s = summarize_queue(q, NOW)
    assert s["queue_len"] == 2 and s["queue_end"] == "2026-10-13T00:00:00Z"
    assert s["training_type_id"] == 3300 and not s["queue_paused"]
    assert summarize_queue([], NOW)["queue_len"] == 0
    paused = summarize_queue([{"skill_id": 5, "finished_level": 1, "queue_position": 0}], NOW)
    assert paused["queue_paused"] and paused["queue_end"] is None


def test_asset_roots():
    assets = [
        {"item_id": 1, "type_id": 11, "location_id": 60003760, "location_type": "station"},
        {"item_id": 2, "type_id": 12, "location_id": 1, "location_type": "item"},
        {"item_id": 3, "type_id": 13, "location_id": 2, "location_type": "item"},
        {"item_id": 4, "type_id": 14, "location_id": 1035466617946, "location_type": "item"},
        {"item_id": 5, "type_id": 15, "location_id": 30000142, "location_type": "solar_system"},
    ]
    resolve_asset_roots(assets)
    assert assets[2]["root_location_id"] == 60003760 and assets[2]["root_location_type"] == "station"
    assert assets[3]["root_location_type"] == "structure"
    assert assets[4]["root_location_type"] == "solar_system"


class FakeEve:
    """Fakes SSO and ESI for one character."""

    def __init__(self):
        self.refresh_calls = 0
        self.invalid = False
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        if url == sso.TOKEN_URL:
            form = urllib.parse.parse_qs(body.decode())
            assert form["client_id"] == ["cid"]
            if self.invalid:
                return Response(400, {}, b'{"error":"invalid_grant"}')
            self.refresh_calls += 1
            return ok({"access_token": jwt_for(90000001, "Alt Jeden"), "expires_in": 1199,
                       "refresh_token": f"rt{self.refresh_calls}"})
        path = urllib.parse.urlparse(url).path
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if method == "GET" and path != "/markets/prices" and not path.startswith("/universe"):
            assert headers["Authorization"].startswith("Bearer ")
        base = "/characters/90000001"
        routes = {
            base + "/skills": {"total_sp": 25_000_000, "unallocated_sp": 0},
            base + "/skillqueue": [],
            base + "/wallet": 1_500_000_000.5,
            base + "/location": {"solar_system_id": 30000142},
            base + "/industry/jobs": [{"job_id": 7, "activity_id": 1, "blueprint_type_id": 999,
                                       "product_type_id": 587, "runs": 1, "status": "active",
                                       "end_date": "2026-10-11T10:00:00Z"}],
            base + "/planets": [{"planet_id": 40000001, "planet_type": "barren", "solar_system_id": 30000142}],
            base + "/planets/40000001": {"pins": [
                {"pin_id": 1, "extractor_details": {"heads": []}, "expiry_time": "2026-10-11T14:00:00Z"},
                {"pin_id": 2}]},
            "/markets/prices": [{"type_id": 587, "average_price": 400_000}, {"type_id": 34, "average_price": 5}],
            "/universe/structures/1035466617946": {"name": "Perimeter - Tranquility Trading Tower"},
        }
        if path == base + "/assets":
            page = int(query["page"][0])
            items = {
                1: [{"item_id": 100, "type_id": 587, "location_id": 60003760, "location_type": "station",
                     "location_flag": "Hangar", "quantity": 1, "is_singleton": True}],
                2: [{"item_id": 101, "type_id": 34, "location_id": 100, "location_type": "item",
                     "location_flag": "Cargo", "quantity": 1000, "is_singleton": False},
                    {"item_id": 102, "type_id": 587, "location_id": 1035466617946, "location_type": "item",
                     "location_flag": "Hangar", "quantity": 2, "is_singleton": False},
                    {"item_id": 103, "type_id": 999, "location_id": 60003760, "location_type": "station",
                     "location_flag": "Hangar", "quantity": 1, "is_singleton": True,
                     "is_blueprint_copy": True}],
            }[page]
            return ok(items, {"x-pages": "2"})
        if path == "/universe/names":
            ids = json.loads(body)
            known = {587: ("Rifter", "inventory_type"), 34: ("Tritanium", "inventory_type"),
                     999: ("Rifter Blueprint", "inventory_type"),
                     30000142: ("Jita", "solar_system"), 60003760: ("Jita IV - Moon 4 - CNAP", "station")}
            if any(i not in known for i in ids):
                return Response(404, {}, b'{"error":"Ensure all IDs are valid"}')
            return ok([{"id": i, "name": known[i][0], "category": known[i][1]} for i in ids])
        if path in routes:
            return ok(routes[path])
        return Response(404, {}, b'{"error":"not found"}')


def make_syncer(db, vault, fake):
    return Syncer(db, vault, "cid", transport=fake, esi=EsiClient(fake, sleep=lambda s: None),
                  clock=lambda: NOW_TS)


def test_full_sync_flow(db, vault):
    fake = FakeEve()
    acc = db.add_account(name="Konto 1", login="demo1", email="demo1@example.com", password_enc=vault.encrypt("pw1"))
    syncer = make_syncer(db, vault, fake)
    tokens = sso.refresh("start", "cid", transport=fake, now=NOW_TS)
    syncer.add_token(tokens, acc)

    errors = syncer.sync_all(workers=2)
    assert errors == {}
    c = db.list_characters()[0]
    assert c["name"] == "Alt Jeden" and c["account_name"] == "Konto 1"
    assert c["total_sp"] == 25_000_000 and c["wallet"] == pytest.approx(1_500_000_000.5)
    assert c["queue_len"] == 0
    # 3 Rifters * 400k; BP copy, and Tritanium (5 ISK * 1000) by price
    assert c["assets_value"] == pytest.approx(3 * 400_000 + 5000)
    # token from cache (no new refresh), refresh token stored encrypted
    assert fake.refresh_calls == 1
    assert vault.decrypt(c["refresh_enc"]) == "rt1"

    found = reports.find_items(db, "rift")
    locations = {(r["item"], r["location"]) for r in found}
    assert ("Rifter", "Jita IV - Moon 4 - CNAP") in locations
    assert ("Rifter", "Perimeter - Tranquility Trading Tower") in locations
    assert any(r["item"] == "Rifter Blueprint (BP copy)" and r["value"] == 0 for r in found)
    trit = reports.find_items(db, "trit")[0]
    assert trit["location"] == "Jita IV - Moon 4 - CNAP" and trit["qty"] == 1000

    alerts = reports.build_alerts(db, NOW)
    whats = [a.what for a in alerts]
    assert "Skill queue empty" in whats
    assert any(w.startswith("Manufacturing ready: Rifter") for w in whats)
    assert any(w.startswith("PI extractor ending: Jita") for w in whats)
    assert alerts[0].severity == 0

    rows = reports.character_rows(db, NOW)
    assert rows[0]["queue"] == "EMPTY" and rows[0]["jobs"] == "1/1" and rows[0]["system"] == "Jita"
    assert rows[0]["wallet"] == "1.50B"

    t = reports.totals(db)
    assert t["accounts"] == 1 and t["chars"] == 1

    i18n.set_language("pl")
    try:
        whats = [a.what for a in reports.build_alerts(db, NOW)]
        assert "Kolejka skilli pusta" in whats
        assert any(w.startswith("Produkcja gotowa: Rifter") for w in whats)
        assert reports.character_rows(db, NOW)[0]["queue"] == "PUSTA"
    finally:
        i18n.set_language("en")


def test_invalid_token_marks_character(db, vault):
    fake = FakeEve()
    syncer = make_syncer(db, vault, fake)
    syncer.add_token(sso.refresh("start", "cid", transport=fake, now=NOW_TS), None)
    syncer._tokens.clear()
    fake.invalid = True
    assert "log the character in again" in syncer.sync_character(90000001)
    assert db.list_characters()[0]["token_ok"] == 0
    alerts = reports.build_alerts(db, NOW)
    assert alerts[0].what.startswith("Login expired")
    # sync_all skips characters with an invalid token
    assert syncer.sync_all() == {}


def test_names_bisect_skips_unknown_ids(db, vault):
    fake = FakeEve()
    syncer = make_syncer(db, vault, fake)
    db.execute("INSERT INTO characters(character_id, name, solar_system_id) VALUES(1, 'x', 30000142)")
    db.execute("INSERT INTO planets VALUES(1, 5, 'gas', 31999999, 1, NULL)")
    syncer.resolve_names()
    assert db.name_of(30000142) == "Jita"
    assert db.name_of(31999999) == "31999999"


def test_esi_retries_then_raises():
    calls = []

    def transport(method, url, headers, body):
        calls.append(url)
        return Response(502, {}, b"")

    client = EsiClient(transport, sleep=lambda s: None)
    with pytest.raises(EsiError) as exc:
        client.get("/status")
    assert exc.value.status == 502 and len(calls) == 4


def test_account_search_and_csv(db, vault, tmp_path):
    db.vault = vault
    src = tmp_path / "konta.csv"
    src.write_text("nazwa;login;hasło;email;haslo_email;omega;notatki\n"
                   "Main;demo_main;Pw1;main@example.com;mailpw;2026-10-12;\n"
                   "Alt 2;alt2;Pw2;alt2@example.com;;;farma\n"
                   "Dup;DEMO_MAIN;x;;;;\n", encoding="utf-8")
    report = csvio.import_accounts_report(db, vault, src)
    assert report.added == 2 and len(report.skipped) == 1
    acc = db.list_accounts("ALT2@")
    assert len(acc) == 1 and acc[0]["login"] == "alt2"
    assert vault.decrypt(acc[0]["password_enc"]) == "Pw2"
    main = db.list_accounts("demo_main")[0]
    assert vault.decrypt(main["email_password_enc"]) == "mailpw"

    db.execute("INSERT INTO characters(character_id, name, account_id) VALUES(5, 'Pochven Pilot', ?)", (main["id"],))
    assert db.list_accounts("pochven")[0]["login"] == "demo_main"

    alerts = reports.build_alerts(db, NOW)
    assert any(a.what == "Omega ends tomorrow" and a.account == "Main" for a in alerts)

    out = tmp_path / "out.csv"
    assert csvio.export_accounts(db, vault, out, include_passwords=True) == 2
    text = out.read_text(encoding="utf-8-sig")
    assert "Pw1" in text and "mailpw" in text
    assert text.splitlines()[0] == "name;login;password;email;email_password;omega;notes;characters"
    # an English export can be imported again
    db2 = Db(":memory:")
    report = csvio.import_accounts_report(db2, vault, out)
    assert report.added == 2 and report.skipped == []
    db2.close()
    csvio.export_accounts(db, vault, out, include_passwords=False)
    assert "Pw1" not in out.read_text(encoding="utf-8-sig")

    db.delete_account(main["id"])
    assert db.list_characters()[0]["account_id"] is None


def test_csv_import_reports_skipped_rows(db, vault, tmp_path):
    db.add_account(name="Old", login="old_alt", email="", password_enc=vault.encrypt("x"))
    src = tmp_path / "broken.csv"
    src.write_text("login;haslo;email;notatki\n"
                   "alt1;Pw1;alt1@example.com;\n"    # line 2: added
                   ";;;only a note\n"                 # line 3: no login, no e-mail
                   "OLD_ALT;Pw;;\n"                   # line 4: already in the database
                   "\n"                               # line 5: empty, ignored
                   "Alt1;Pw9;;\n"                     # line 6: repeats line 2
                   ";;only@example.com;\n"           # line 7: e-mail only is fine
                   'alt3;"two\nline pw";;\n'          # lines 8-9: quoted cell over two lines, added
                   "alt3;again;;\n", encoding="utf-8", newline="")  # line 10: repeats line 8
    report = csvio.import_accounts_report(db, vault, src)
    assert report.added == 3
    assert [(s.line, s.reason) for s in report.skipped] == [
        (3, "no login and no e-mail"),
        (4, "login OLD_ALT is already in the database"),
        (6, "login Alt1 repeats line 2"),
        (10, "login alt3 repeats line 8"),
    ]
    assert vault.decrypt(db.list_accounts("alt3")[0]["password_enc"]) == "two\nline pw"
    # without old_alt in the database its row is added too
    report = csvio.import_accounts_report(Db(":memory:"), vault, src)
    assert report.added == 4 and len(report.skipped) == 3


def test_csv_import_reasons_in_polish(db, vault, tmp_path):
    src = tmp_path / "pl.csv"
    src.write_text("login;email;notatki\n;;only a note\nx;;\n", encoding="utf-8")
    i18n.set_language("pl")
    try:
        report = csvio.import_accounts_report(db, vault, src)
    finally:
        i18n.set_language("en")
    assert [(s.line, s.reason) for s in report.skipped] == [(2, "brak loginu i e-maila")]


def test_auth_url_and_callback_server():
    import threading
    import urllib.request

    _verifier, challenge = sso.make_pkce()
    url = sso.build_auth_url("cid", 8799, "st4te", challenge)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert q["redirect_uri"] == ["http://localhost:8799/callback"] and q["code_challenge_method"] == ["S256"]

    server = sso.CallbackServer(8799, "st4te")
    threading.Thread(target=lambda: urllib.request.urlopen(
        "http://127.0.0.1:8799/callback?code=abc&state=st4te").read(), daemon=True).start()
    assert server.wait(5) == "abc"


def test_parse_pasted_formats(db, vault):
    rows = csvio.parse_pasted("login;haslo;email\nalt1;Pw:1;alt1@example.com\n\nalt2;Pw2;alt2@example.com;farma PI\n")
    assert rows == [
        {"login": "alt1", "password": "Pw:1", "email": "alt1@example.com", "notes": ""},
        {"login": "alt2", "password": "Pw2", "email": "alt2@example.com", "notes": "farma PI"},
    ]
    rows = csvio.parse_pasted("alt3:Haslo3\nalt4:Haslo4:alt4@example.com\n")
    assert rows[0] == {"login": "alt3", "password": "Haslo3", "email": "", "notes": ""}
    assert rows[1]["email"] == "alt4@example.com" and rows[1]["password"] == "Haslo4"
    rows = csvio.parse_pasted("mail5@example.com Haslo5\n")
    assert rows[0] == {"login": "mail5@example.com", "password": "Haslo5", "email": "mail5@example.com", "notes": ""}
    rows = csvio.parse_pasted("alt6;alt6@example.com\nalt7 alt7@example.com Pochven\n", with_passwords=False)
    assert rows == [{"login": "alt6", "password": "", "email": "alt6@example.com", "notes": ""},
                    {"login": "alt7", "password": "", "email": "alt7@example.com", "notes": "Pochven"}]
    # the header decides the columns, also without the "no passwords" option
    rows = csvio.parse_pasted("login;email\ndemo_pilot1;shared@example.com\ndemo_pilot2;shared@example.com\n")
    assert rows[0]["login"] == "demo_pilot1" and rows[0]["email"] == "shared@example.com"
    assert rows[0]["password"] == "" and len(rows) == 2
    # a password with the separator or spaces in it stays whole and never lands in the notes
    assert csvio.parse_pasted("pilot1:pa:ss\npilot2:abc")[0] == {"login": "pilot1", "password": "pa:ss",
                                                                  "email": "", "notes": ""}
    assert csvio.parse_pasted("pilot1;Secr;et1;pilot1@example.com;farm")[0] == {
        "login": "pilot1", "password": "Secr;et1", "email": "pilot1@example.com", "notes": "farm"}
    assert csvio.parse_pasted("pilot1 my secret pass")[0]["password"] == "my secret pass"
    added, skipped = csvio.add_parsed(db, vault, csvio.parse_pasted("a:1\nb:2\nA:3"))
    assert (added, skipped) == (2, 1)
    assert vault.decrypt(db.list_accounts("b")[0]["password_enc"]) == "2"


def test_check_app_finds_rejected_scope():
    enabled = set(sso.SCOPES) - {"esi-assets.read_assets.v1"}

    def transport(method, url, headers, body):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if q["client_id"] != ["good"]:
            return Response(400, {}, b'{"error":"invalid_client","error_description":"Unknown client"}')
        bad = [s for s in q["scope"][0].split() if s not in enabled]
        if bad:
            body = {"error": "invalid_scope", "error_description": f"The requested '{bad[0]}' scope is not valid."}
            return Response(400, {}, json.dumps(body).encode())
        return Response(200, {}, b"<html>login</html>")

    r = sso.check_app("good", 8765, transport)
    assert not r.ok and r.rejected == ["esi-assets.read_assets.v1"]
    assert "esi-assets.read_assets.v1" in sso.explain_check(r, 8765)
    r = sso.check_app("bad", 8765, transport)
    assert r.error == "invalid_client" and "Client ID" in sso.explain_check(r, 8765)
    enabled.add("esi-assets.read_assets.v1")
    assert sso.check_app("good", 8765, transport).ok


def test_private_clipboard_falls_back_outside_windows(monkeypatch):
    from evekonta import clip

    monkeypatch.setattr(clip.sys, "platform", "linux")
    assert clip.copy_private("secret") is False


def test_alerts_omega_days_sorting_and_account_filter(db):
    main = db.add_account(name="Main", login="main_login", omega_until="2026-10-13")
    db.add_account(name="Alt", login="alt_login", omega_until="2026-10-12")
    db.add_account(name="Lapsed", login="lapsed_login", omega_until="2026-10-01")
    db.add_account(name="Later", login="later_login", omega_until="2026-12-01")
    db.add_account(name="NoDate", login="nodate_login")
    db.execute("INSERT INTO characters(character_id, name, account_id, token_ok) VALUES(7, 'Pilot', ?, 0)", (main,))

    alerts = reports.build_alerts(db, NOW)
    by_account = {a.account: a for a in alerts if a.omega_days is not None}
    assert by_account["Main"].what == "Omega ends in 2 days" and by_account["Main"].omega_days == 2
    assert by_account["Alt"].what == "Omega ends tomorrow" and by_account["Alt"].omega_days == 1
    assert by_account["Lapsed"].what == "Omega expired (by your date)" and by_account["Lapsed"].omega_days == -10
    assert "Later" not in by_account and "NoDate" not in by_account

    # default order: most urgent first (the expired login is severity 0)
    assert alerts[0].what.startswith("Login expired")
    # Omega order: Omega alerts first, expired and soonest end on top, other alerts after them
    omega = reports.sort_alerts(alerts, reports.SORT_OMEGA)
    assert [a.account for a in omega] == ["Lapsed", "Alt", "Main", "Main"]
    assert omega[-1].omega_days is None
    assert reports.sort_alerts(omega) == alerts

    assert reports.alert_accounts(alerts) == ["Alt", "Lapsed", "Main"]
    only_main = reports.filter_alerts(alerts, "Main")
    assert {a.account for a in only_main} == {"Main"} and len(only_main) == 2
    assert reports.filter_alerts(alerts, None) == alerts and reports.filter_alerts(alerts, "") == alerts
    assert reports.filter_alerts(alerts, "Nobody") == []


def test_omega_text_in_polish():
    i18n.set_language("pl")
    try:
        assert reports.omega_text(0) == "Omega kończy się dziś"
        assert reports.omega_text(1) == "Omega kończy się jutro"
        assert reports.omega_text(3) == "Omega kończy się za 3 dni"
    finally:
        i18n.set_language("en")


def test_asset_value_drops_to_zero_when_everything_is_gone(db, vault):
    db.upsert_character(1, "A", None, "", None)
    syncer = Syncer(db, vault, "id")
    db.save_prices({34: 10.0})
    syncer.store(1, CharData(assets=[{"item_id": 1, "type_id": 34, "quantity": 100}]))
    syncer.compute_values()
    assert db.query("SELECT assets_value FROM characters")[0][0] == 1000
    syncer.store(1, CharData(assets=None))  # assets not fetched this time: value kept
    syncer.compute_values()
    assert db.query("SELECT assets_value FROM characters")[0][0] == 1000
    syncer.store(1, CharData(assets=[]))  # sold everything
    syncer.compute_values()
    assert db.query("SELECT assets_value FROM characters")[0][0] == 0


def test_login_email_and_notes_are_encrypted_and_still_searchable(db, vault):
    plain_id = db.add_account(name="Old", login="old_login", email="old@example.com", notes="from 1.2")
    db.vault = vault
    db.seal_accounts()  # an older database: plain text gets encrypted at unlock
    db.add_account(name="Main", login="demo_main", email="main@example.com", notes="farm alt")
    raw = " ".join(str(v) for r in db.query("SELECT login, email, notes FROM accounts") for v in tuple(r))
    for secret in ("old_login", "old@example.com", "from 1.2", "demo_main", "main@example.com", "farm alt"):
        assert secret not in raw
    assert db.get_account(plain_id)["login"] == "old_login"
    assert [a["login"] for a in db.list_accounts("FARM")] == ["demo_main"]
    assert [a["login"] for a in db.list_accounts()] == ["demo_main", "old_login"]
    db.update_account(plain_id, notes="changed")
    assert db.list_accounts("changed")[0]["email"] == "old@example.com"
    assert db.account_logins() == {"old_login", "demo_main"}
    db.execute("INSERT INTO characters(character_id, name, account_id) VALUES(5, 'Pilot', ?)", (plain_id,))
    assert db.list_characters()[0]["account_login"] == "old_login"


def test_master_password_change_is_all_or_nothing(db, vault):
    db.vault = vault
    acc = db.add_account(login="main", password_enc=vault.encrypt("Pw1"))
    db.add_account(login="alt", password_enc=vault.encrypt("Pw2"))
    db.set_setting("client_secret_enc", vault.encrypt("app-secret").hex())
    db.set_setting("master_salt", "aa")
    before = [tuple(r) for r in db.query("SELECT * FROM accounts")]

    class Broken(Vault):
        calls = 0

        def encrypt(self, text):
            Broken.calls += 1
            if Broken.calls > 3:
                raise OSError("disk full")
            return super().encrypt(text)

    with pytest.raises(OSError):
        db.rekey(Broken(derive_key("new", new_salt(), 1000), use_dpapi=False), {"master_salt": "bb"})
    assert [tuple(r) for r in db.query("SELECT * FROM accounts")] == before
    assert db.get_setting("master_salt") == "aa" and db.vault is vault

    new = Vault(derive_key("new", new_salt(), 1000), use_dpapi=False)
    db.rekey(new, {"master_salt": "bb"})
    assert db.get_setting("master_salt") == "bb" and db.vault is new
    assert new.decrypt(db.get_account(acc)["password_enc"]) == "Pw1"
    assert db.get_account(acc)["login"] == "main"
    assert new.decrypt(bytes.fromhex(db.get_setting("client_secret_enc"))) == "app-secret"


def test_old_vaults_unlock_with_their_iteration_count():
    salt = new_salt()
    old_key = derive_key("haslo-glowne", salt, OLD_PBKDF2_ITERATIONS)
    assert old_key != derive_key("haslo-glowne", salt)
    Vault.unlock("haslo-glowne", salt, verifier_for(old_key), OLD_PBKDF2_ITERATIONS)
    with pytest.raises(WrongPassword):
        Vault.unlock("haslo-glowne", salt, verifier_for(old_key))


def test_csv_export_guards_formulas_and_import_restores_them(db, vault, tmp_path):
    db.add_account(name="=HYPERLINK(\"x\")", login="+alt", email="@mail", notes="'quoted",
                   password_enc=vault.encrypt("-pw"))
    out = tmp_path / "out.csv"
    csvio.export_accounts(db, vault, out, include_passwords=True)
    line = out.read_text(encoding="utf-8-sig").splitlines()[1]
    assert line.startswith('"\'=HYPERLINK') and ";'+alt;'-pw;'@mail;" in line
    db2 = Db(":memory:")
    report = csvio.import_accounts_report(db2, vault, out)
    assert report.added == 1 and report.skipped == []
    acc = db2.list_accounts()[0]
    assert (acc["name"], acc["login"], acc["email"], acc["notes"]) == ("=HYPERLINK(\"x\")", "+alt", "@mail", "'quoted")
    assert vault.decrypt(acc["password_enc"]) == "-pw"
    db2.close()
