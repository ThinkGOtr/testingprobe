"""AP yükü maskelemesi (güvenlik Ö-11): geniş IBAN/TCKN tanıyıcıları + AP'nin ek desenleri."""

from __future__ import annotations

import re

from tp_core.gateway.masking import Recognizer
from tp_core.integrations.agent_probe.guard.hazirla import GuardClient, ek_desenler
from tp_core.ports import GuardRequest, GuardSegment
from tp_core.proje import proje_icinde

PID = "abcdef012345"


def _maskeli(metin: str, **kw) -> str:
    istek = GuardRequest(
        project_id=PID,
        system="tp.assistant",
        channel="input",
        segments=[GuardSegment(id="s", text=metin)],
    )
    with proje_icinde(PID):
        h = GuardClient(bilinen_sirlar=(), llm_maskeleme="off", **kw).prepare(istek)
    return h.istek.segments[0].text or ""


def test_ayracli_iban_ve_tckn_maskelenir() -> None:
    m = _maskeli("IBAN TR33-0006-1005-1978-6457-8413-26 ve TCKN 100 000 001 46")
    assert "TR33" not in m and "<<PII_IBAN_1>>" in m
    assert "100 000 001 46" not in m and "<<PII_TCKN_1>>" in m


def test_hazir_yer_tutucu_bozulmaz() -> None:
    assert _maskeli("Merhaba <<PII_NAME_1>>") == "Merhaba <<PII_NAME_1>>"


def test_ek_tanimayici_verilebilir() -> None:
    bayi = Recognizer("BAYI", re.compile(r"\bBY-\d{6}\b"))
    assert "<<PII_BAYI_1>>" in _maskeli("Bayi BY-123456", ek_tanimayicilar=[bayi])


def test_ek_desen_kaynagi_yoksa_bos(monkeypatch) -> None:
    """Kaynak artık kurulum görünümü değil `guard_pii_desen` (0060); veritabanı yoksa boş.
    Kapsamlı testler: `test_pii_desen.py`."""
    import tp_core.db as tp_db
    from tp_core.integrations.agent_probe.guard import hazirla

    def _yok():
        raise RuntimeError("veritabanı yok")

    monkeypatch.setattr(tp_db, "get_engine", _yok)
    hazirla.ek_desen_onbellegini_temizle()
    assert ek_desenler(PID) == ()
    assert _maskeli("Bayi BY-123456") == "Bayi BY-123456"


def test_baglamli_tckn_ap_yukunde_de_maskelenir() -> None:
    """D-04: sağlaması tutmayan ama TC bağlamındaki 11 hane AP'ye maskesiz gitmez."""
    m = _maskeli("T.C. kimlik no 12345678901 olan bayinin bakiyesi")
    assert "12345678901" not in m and "<<PII_TCKN_1>>" in m
    assert "12345678901" in _maskeli("Sipariş no 12345678901 kargoda")
