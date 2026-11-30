"""Kod review tur 2 (TP Ö4, Ö9, mimar Y-Ö3): silme reddi görünürlüğü ve bölme, araç sonucunun
tam gövdesinin asenkron aynası (`guard_icerik`), ayna içeriğinin temizliği."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import Engine, text

from tests.unit.platform.test_ap_guard_mirror import P1
from tests.unit.platform.test_ap_guard_mirror import projeler as projeler
from tests.unit.platform.test_ap_guard_mirror_k1 import Ap, _olay_sayisi, _silme, _sonuclar
from tests.unit.platform.test_ap_guard_mirror_k1 import ap as ap
from tp_core.audit.recorder import PgCallRecorder
from tp_core.features.ap_guard import mirror
from tp_core.integrations.agent_probe.guard import depo
from tp_core.integrations.agent_probe.guard import kancalar as kc
from tp_core.proje import proje_icinde


def _kimlikler(engine: Engine, outbox: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    with engine.connect() as c:
        return {
            r[0]: str(r[1])
            for r in c.execute(
                text("SELECT id, kaynak_id FROM guard_outbox WHERE id = ANY(:i)"),
                {"i": outbox},
            )
        }


def test_silme_partisi_ikiye_bolunur_yalniz_kotu_satir_reddedilir(engine: Engine, ap: Ap) -> None:
    with proje_icinde(P1):
        oid = _silme(engine, 6)
        kotu = _kimlikler(engine, oid)[oid[3]]

        def silme(govde):
            if kotu in govde["interaction_ids"]:
                return httpx.Response(400, json={"error": "invalid_request"})
            return httpx.Response(
                200,
                json={
                    "deleted": govde["interaction_ids"],
                    "already_deleted": [],
                    "not_found": [],
                    "skipped_legacy": 0,
                },
            )

        ap.silme = silme
        s = mirror.tur(engine, P1, gateway_mode="live")
    sonuclar = sorted(x[0] for x in _sonuclar(engine, "silme"))
    assert sonuclar == ["accepted"] * 5 + ["rejected"]
    assert s.silme_gonderilen == 5 and s.silme_reddedilen == 1
    assert _olay_sayisi(engine, "agent_probe.silme_reddedildi") == 1
    with engine.connect() as c:
        olay = c.execute(
            text("SELECT ozet FROM audit_event WHERE eylem = 'agent_probe.silme_reddedildi'")
        ).scalar_one()
        assert olay["sayi"] == 1 and olay["toplam_reddedilen"] == 1
        assert depo.bekleyen_silme(c, P1)[2] == 1  # reddedilen sayılır


def test_proje_geneli_kalici_red_istek_butcesini_asmaz(engine: Engine, ap: Ap) -> None:
    from tp_core.features.assistant import etkilesim

    ap.silme = lambda govde: httpx.Response(403, json={"error": "cross_project"})
    with proje_icinde(P1):
        _silme(engine, 80)
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert len(ap.yol("/v1/interactions:delete-content")) <= etkilesim.SILME_RED_BUTCESI
    # Bütçe aşılınca kalan satırlar terminal olmaz, geri çekilmeyle bekler.
    with engine.connect() as c:
        bekleyen, _, reddedilen = depo.bekleyen_silme(c, P1)
    assert bekleyen > 0 and bekleyen + reddedilen == 80
    assert s.silme_reddedilen == reddedilen
    mirror.geri_cekilmeyi_sifirla()


def test_gozlemde_arac_sonucu_tam_govde_maskeli_aynalanir(engine: Engine, ap: Ap) -> None:
    """Ö9: `tool_call.sonuc_ozeti` 500 karakter; AP tam gövdeyi (≤224 KB, 32 KB segment,
    maskeli) alır. Outbox yine referans tutar; içerik gönderildikten sonra silinir."""
    govde = ("satır verisi " * 4000) + " müşteri ali.veli@ornek.com " + ("x" * 40_000)
    with proje_icinde(P1):
        rec = PgCallRecorder(engine)
        cid = rec.record_ai_call(
            {"amac": "assistant", "saglayici": "fake", "model": "m", "mod": "live", "cikti": {}}
        )
        kc._ARAC_AYNASI.set(
            {
                "system": "tp.assistant.tool_result",
                "channel": "tool_result",
                "reason": "mirror",
                "karar": "allow",
                "kaynak": "tp-t0",
                "metin": govde,
                "arac": "jira_ara",
            }
        )
        tid = rec.record_tool_call(
            {
                "ai_call_id": cid,
                "kanal": "asistan",
                "arac": "jira_ara",
                "arguman_ozeti": {},
                "sonuc_ozeti": govde[:500],
                "izin_verildi": True,
            }
        )
        with engine.connect() as c:
            o = c.execute(
                text("SELECT kaynak_tablo, meta FROM guard_outbox WHERE project_id = :p"),
                {"p": P1},
            ).one()
            assert o.kaynak_tablo == "guard_icerik" and "metin" not in o.meta
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.gonderilen == 1
    [(_, istek, _)] = ap.yol("/v1/guard/events")
    olay = istek["events"][0]
    metin = "".join(sg.get("text") or "" for sg in olay["segments"])
    assert len(metin) > 50_000  # 500 karakterlik özet değil
    assert len(olay["segments"]) >= 2 and all(
        len(sg.get("text") or "") <= 32 * 1024 for sg in olay["segments"]
    )
    assert "ali.veli@ornek.com" not in metin
    assert olay["correlation"]["call_id"] == str(tid)
    with engine.connect() as c:  # gönderildi → geçici içerik silindi
        assert c.execute(text("SELECT count(*) FROM guard_icerik")).scalar_one() == 0


def test_guard_icerik_update_yok_delete_var(engine: Engine, projeler: None) -> None:
    """0058: geçici ayna tablosu `tp_app` için SELECT/INSERT/DELETE; UPDATE yok."""
    import psycopg
    import pytest

    from tp_core.integrations.agent_probe.guard import ayna

    with proje_icinde(P1), engine.begin() as c:
        ayna.icerik_aynasi(
            c, P1, system="tp.x", channel="output", segmentler=[("s", "metin", "model")]
        )
    with engine.begin() as c, pytest.raises(Exception) as e:
        c.execute(text("UPDATE guard_icerik SET korelasyon = '{}'::jsonb"))
    assert isinstance(e.value.orig, psycopg.errors.InsufficientPrivilege)  # type: ignore[attr-defined]
    with engine.begin() as c:
        c.execute(text("DELETE FROM guard_icerik WHERE project_id = :p"), {"p": P1})
