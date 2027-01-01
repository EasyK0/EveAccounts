"""CSV import and export."""

import pytest

from evekonta import csvio
from evekonta.storage import Db


@pytest.mark.parametrize("passwords", [
    ['a"b;c', "x"], ["it's", "o'k"], ['"quoted"', ""], ["a,b,c", "d,e,f"], ['x""y', "line\nbreak"], ["tab\tin", "|"],
])
def test_exported_passwords_come_back_the_same(db, vault, tmp_path, passwords):
    for i, pw in enumerate(passwords):
        db.add_account(login=f"pilot{i}", password_enc=vault.encrypt(pw))
    csvio.export_accounts(db, vault, tmp_path / "out.csv", include_passwords=True)
    db2 = Db(":memory:")
    report = csvio.import_accounts_report(db2, vault, tmp_path / "out.csv")
    assert report.added == len(passwords) and report.skipped == []
    assert [vault.decrypt(a["password_enc"]) for a in db2.list_accounts()] == passwords
    db2.close()


@pytest.mark.parametrize("sep", [";", ",", "\t"])
def test_the_header_line_decides_the_separator(db, vault, tmp_path, sep):
    path = tmp_path / "in.csv"
    others = ";,\t".replace(sep, "")
    path.write_text(sep.join(["login", "password"]) + "\n" + sep.join(["pilot", f"p{others}{others}w"]) + "\n",
                    encoding="utf-8")
    report = csvio.import_accounts_report(db, vault, path)
    assert report.added == 1 and report.skipped == []
    assert vault.decrypt(db.list_accounts()[0]["password_enc"]) == f"p{others}{others}w"


def test_an_omega_date_that_cannot_be_read_is_reported(db, vault, tmp_path):
    path = tmp_path / "in.csv"
    path.write_text("login;omega\na;31/12/2026\nb;2026-12-31\nc;\n", encoding="utf-8")
    report = csvio.import_accounts_report(db, vault, path)
    assert report.added == 3 and report.skipped == []
    assert [(w.line, "31/12/2026" in w.reason) for w in report.warnings] == [(2, True)]
