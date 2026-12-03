"""Geburtstage: freiwillig, nur Tag und Monat."""
from datetime import date

import pytest

from tests.conftest import Family


@pytest.fixture
def fam(tmp_path):
    f = Family(tmp_path / "geburtstage.db")
    f.c.birthdays._today = lambda: date(2026, 12, 3)
    return f


def test_eintragen_und_anzeigen_naechster_zuerst(fam):
    assert fam.call("Lena", "geburtstag_eintragen", person="Lena", tag=14, monat=3) == \
        {"person": "Lena", "geburtstag": "14.03.", "in_tagen": 101}
    fam.call("Papa", "geburtstag_eintragen", person="Papa", tag=3, monat=12)
    fam.call("Mama", "geburtstag_eintragen", person="Oma", tag=24, monat=12)          # Oma hat keinen Login

    assert fam.call("Mama", "geburtstage_anzeigen") == {"geburtstage": [
        {"name": "Papa", "geburtstag": "03.12.", "in_tagen": 0},
        {"name": "Oma", "geburtstag": "24.12.", "in_tagen": 21},
        {"name": "Lena", "geburtstag": "14.03.", "in_tagen": 101}]}

    assert fam.call("Lena", "geburtstag_eintragen", person="Lena", loeschen=True) == {"geburtstag_entfernt": "Lena"}
    assert [b["name"] for b in fam.call("Mama", "geburtstage_anzeigen")["geburtstage"]] == ["Papa", "Oma"]


def test_regeln(fam):
    assert "selbst" in fam.call("Mama", "geburtstag_eintragen", person="Papa", tag=1, monat=1)["fehler"]
    assert "gibt es nicht" in fam.call("Mama", "geburtstag_eintragen", person="Mama", tag=31, monat=2)["fehler"]
    assert "fehler" in fam.call("Mama", "geburtstag_eintragen", person="Mama", tag=1)
    assert fam.call("Mama", "geburtstage_anzeigen") == {"geburtstage": []}


def test_29_februar_kommt_im_naechsten_schaltjahr(fam):
    assert fam.call("Mama", "geburtstag_eintragen", person="Mama", tag=29, monat=2)["in_tagen"] == \
        (date(2028, 2, 29) - date(2026, 12, 3)).days
