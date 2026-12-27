"""E2E 2026-12-26 review tur 2, TP düzeltmeleri.

- MG-05: KR-1 köprü sağlığı yalnız teslim bekleyen ETKİLEŞİM satırlarını ölçer; mirror'ın tasarım
  gereği beklettiği satırlar (silme `skipped_legacy`, `guard_event`, kurucusu/göndericisi olmayan
  tür, terminal sonuçlar) projeyi `tp_yedek`'e itmez. Gerçek kesinti yine yakalanır.
- MG-05 / tur 1 açığı: `tp_yedek`'e giriş/çıkış denetim olayı (geçişte bir kez).
- MG-K3: yedek notu nedene göre (`kip_http_degil` → "AP ... değerlendirme yapmıyor").
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from tests.unit.features.assistant.test_e2e_tek_degerlendirici import (  # noqa: F401 (fikstür)
    _ap,
    _ortam,
)
from tp_core.features.assistant import ap_denetim
from tp_core.integrations.agent_probe.guard import gonderim
from tp_core.proje import proje_icinde

_KAYNAK = {"interaction": "asistan_mesaj", "silme": "asistan_mesaj", "guard_event": "ai_call"}


def _outbox(
    engine: Engine,
    tur: str,
    *,
    dakika: int = 10,
    sonuc: str | None = None,
    hata: str | None = None,
) -> None:
    with engine.begin() as c:
        oid = uuid.uuid4()
        c.execute(
            text(
                "INSERT INTO guard_outbox (id, project_id, tur, kaynak_tablo, kaynak_id, system, "
                "reason, meta, olusturma) VALUES (:i, 'test-a', :t, :kt, :k, 'tp.assistant', "
                "'mirror', '{}'::jsonb, now() - make_interval(mins => :d))"
            ),
            {"i": oid, "t": tur, "kt": _KAYNAK[tur], "k": uuid.uuid4(), "d": dakika},
        )
        if sonuc:
            c.execute(
                text(
                    "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc, hata) "
                    "VALUES ('test-a', :i, :s, :h)"
                ),
                {"i": oid, "s": sonuc, "h": hata},
            )


def _ayrinti() -> tuple[str, str | None]:
    ap_denetim.saglik_onbellegini_temizle()
    with proje_icinde("test-a"):
        return ap_denetim.degerlendirici_ayrinti()


def _olaylar(engine: Engine, eylem: str) -> list[dict[str, Any]]:
    with engine.connect() as c:
        return [
            r if isinstance(r, dict) else {}
            for r in c.execute(
                text(
                    "SELECT ozet FROM audit_event WHERE project_id = 'test-a' AND eylem = :e "
                    "ORDER BY id"
                ),
                {"e": eylem},
            ).scalars()
        ]


# ------------------------------------------------------------------ MG-05: dışlanan durumlar


def test_mg05_bekleyen_silme_satiri_kopruyu_bozmaz(engine: Engine) -> None:
    """AP `skipped_legacy` → silme satırı 6 saat geri çekilir, süresiz kalır: kesinti değil."""
    _ap("shadow")
    _outbox(engine, "silme", dakika=6 * 60)
    assert _ayrinti() == ("ap_gozlem", None)


def test_mg05_bekleyen_guard_event_kopruyu_bozmaz(engine: Engine) -> None:
    """Asistan dışı ayna (ucu yoksa `ApUcYok` ile bekler) asistan köprüsünü ölçmez."""
    _ap("enforce")
    _outbox(engine, "guard_event", dakika=30)
    assert _ayrinti() == ("ap_koruma", None)


def test_mg05_gondericisi_kayitsiz_etkilesim_bilerek_bekler(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kurucusu/göndericisi kayıtlı olmayan tür mirror'da bekler (`bekleyen_tursuz`)."""
    _ap("shadow")
    _outbox(engine, "interaction", dakika=30)
    gondericiler = {k: v for k, v in gonderim.GONDERICILER.items() if k != "interaction"}
    monkeypatch.setattr(gonderim, "GONDERICILER", gondericiler)
    assert _ayrinti() == ("ap_gozlem", None)


@pytest.mark.parametrize(
    ("sonuc", "hata"),
    [("skipped", "kaynak yok"), ("expired", None), ("accepted", "ap_bulunamadi")],
)
def test_mg05_terminal_etkilesim_satiri_takili_sayilmaz(
    engine: Engine, sonuc: str, hata: str | None
) -> None:
    _ap("shadow")
    _outbox(engine, "interaction", dakika=60, sonuc=sonuc, hata=hata)
    assert _ayrinti() == ("ap_gozlem", None)


def test_mg05_gun_penceresi_disindaki_etkilesim_sayilmaz(engine: Engine) -> None:
    _ap("shadow")
    _outbox(engine, "interaction", dakika=25 * 60)
    assert _ayrinti() == ("ap_gozlem", None)


# ------------------------------------------------------------------ MG-05: gerçek kesinti


def test_mg05_gercek_kesinti_takili_etkilesim_tp_yedek(engine: Engine) -> None:
    """Tasarım gereği bekleyen satırlar varken de takılı etkileşim satırı kesintidir."""
    _ap("shadow")
    _outbox(engine, "silme", dakika=60)
    _outbox(engine, "guard_event", dakika=60)
    _outbox(engine, "interaction", dakika=4)  # henüz takılı değil
    assert _ayrinti() == ("ap_gozlem", None)
    _outbox(engine, "interaction", dakika=10)
    assert _ayrinti() == ("tp_yedek", "outbox_takili")


def test_mg05_kayit_okunamazsa_etkilesim_olculur(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kayıt defteri okunamazsa ölçüm atlanmaz (fail-closed)."""
    _ap("shadow")
    _outbox(engine, "interaction", dakika=10)

    def patla(tur: str) -> Any:
        raise RuntimeError("x")

    monkeypatch.setattr(gonderim, "kurucu", patla)
    assert _ayrinti() == ("tp_yedek", "outbox_takili")


# ------------------------------------------------------------------ geçiş denetim olayı


def test_mg05_tp_yedek_gecisi_denetim_olayi_bir_kez(engine: Engine) -> None:
    _ap("shadow")
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici() == "ap_gozlem"  # ilk ölçüm sağlıklı: olay yok
    assert _olaylar(engine, "agent_probe.tp_yedek_girdi") == []

    _outbox(engine, "interaction", dakika=10)
    ap_denetim._SAGLIK.clear()  # yalnız sağlık önbelleği (son durum kalsın)
    with proje_icinde("test-a"):
        for _ in range(3):  # sağlıksız sonuç önbelleklenmez; her mesajda ölçülür
            assert ap_denetim.degerlendirici_ayrinti() == ("tp_yedek", "outbox_takili")
    assert _olaylar(engine, "agent_probe.tp_yedek_girdi") == [{"neden": "outbox_takili"}]

    with engine.begin() as c:  # mirror boşalttı
        c.execute(
            text(
                "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc) "
                "SELECT project_id, id, 'accepted' FROM guard_outbox o WHERE project_id = 'test-a' "
                "AND NOT EXISTS (SELECT 1 FROM guard_gonderildi g WHERE g.outbox_id = o.id)"
            )
        )
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici() == "ap_gozlem"
        assert ap_denetim.degerlendirici() == "ap_gozlem"
    assert _olaylar(engine, "agent_probe.tp_yedek_cikti") == [{"onceki_neden": "outbox_takili"}]
    assert len(_olaylar(engine, "agent_probe.tp_yedek_girdi")) == 1


def test_mg05_ilk_olcum_yedekteyse_girdi_yazilir(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ap("shadow")
    monkeypatch.setenv("TP_AGENT_PROBE", "sim")
    assert _ayrinti() == ("tp_yedek", "kip_http_degil")
    assert _olaylar(engine, "agent_probe.tp_yedek_girdi") == [{"neden": "kip_http_degil"}]


def test_mg05_olay_yazilamazsa_akis_bozulmaz(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.audit import chain

    def patla(*a: Any, **kw: Any) -> int:
        raise RuntimeError("x")

    monkeypatch.setattr(chain, "append_audit", patla)
    _ap("shadow")
    _outbox(engine, "interaction", dakika=10)
    assert _ayrinti() == ("tp_yedek", "outbox_takili")


# ------------------------------------------------------------------ MG-K3


def test_mgk3_yedek_metni_nedene_gore() -> None:
    assert ap_denetim.yedek_metni("kip_http_degil") == ap_denetim.YEDEK_METNI_KIP
    assert "değerlendirme yapmıyor" in ap_denetim.YEDEK_METNI_KIP
    for neden in ("outbox_takili", "outbox_red", "config_bayat", "saglik_okunamadi", None):
        assert ap_denetim.yedek_metni(neden) == ap_denetim.YEDEK_METNI
