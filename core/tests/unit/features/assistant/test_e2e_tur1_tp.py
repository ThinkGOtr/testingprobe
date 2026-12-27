"""E2E 2026-12-26 review tur 1, TP düzeltmeleri.

- MT-02: sohbet silme AP'deki ETKİLEŞİM kimliğini (otomatik derinde üst mesaj) siler; AP
  `not_found` tamamlanmış ama "silindi" kanıtı değildir (`ap_bulunamadi`).
- KR-1: TP geçidi yalnız AP bağlı VE köprü sağlıklıyken kapalı kalır (guard kipi `http`, outbox
  takılı değil, son teslimler hep red değil, config bayat değil); aksi `tp_yedek`.
- KR-2: gözlemde cevaptaki doğrulanmış TCKN/IBAN engellenmez, maskelenir.
- MT-05: korumada AP kararı gelmeyince yedek kuralın kararı "agent-probe" diye etiketlenmez ve
  etkileşim kaydı TP kararını taşır.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.unit.features.assistant import test_e2e_tek_degerlendirici as _e2e
from tests.unit.features.assistant.test_e2e_tek_degerlendirici import (  # noqa: F401 (fikstür)
    INJECTION,
    _ap,
    _ap_yanit,
    _kayit,
    _ortam,
    _outbox,
    _yukselt,
    giris,
    puan,
    veri,
)
from tests.unit.features.assistant.test_flow import Gecit, bitir, cevapla, mesaj, soru_gonder
from tp_core.features.ap_guard import mirror
from tp_core.features.assistant import ap_denetim, denetim, etkilesim
from tp_core.integrations.agent_probe.guard import depo
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.proje import proje_icinde

client = _e2e.client
GECERLI_TCKN = "10000000146"


def _silme_satirlari(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as c:
        return [
            dict(r)
            for r in c.execute(
                text(
                    "SELECT id, project_id, tur, kaynak_tablo, kaynak_id, system, channel, reason, "
                    "meta, olusturma FROM guard_outbox WHERE guard_outbox.project_id = 'test-a' "
                    "AND tur = 'silme' ORDER BY olusturma"
                )
            ).mappings()
        ]


# ------------------------------------------------------------------ MT-02


def test_mt02_derin_tamamlanmis_sohbet_silinince_ust_kimlik_silinir(
    client: TestClient, make_user, engine: Engine
) -> None:
    _ap("shadow")
    giris(client, make_user("tester"))
    mid, cocuk = _yukselt(client, engine)
    assert cevapla(engine, str(cocuk["id"]), Gecit(engine, [bitir()])) == "done"
    assert len(_outbox(engine)) == 2  # hızlı (kaynak=mid) + derin (meta.etkilesim_id=mid)
    r = client.delete(f"/assistant/conversations/{cocuk['sohbet_id']}")
    assert r.status_code == 204, r.text
    silme = _silme_satirlari(engine)
    assert len(silme) == 1  # etkileşim başına tek silme olayı
    assert str(silme[0]["kaynak_id"]) == mid and silme[0]["meta"]["etkilesim_id"] == mid
    olay = etkilesim._silme_kurucusu(None, depo.OutboxSatiri(**silme[0]))  # type: ignore[arg-type]
    assert olay.interaction_id == mid and olay.neden == etkilesim.NEDEN_SOHBET_SILINDI
    # Tekrar silme yazımı yinelemez.
    with engine.begin() as c, proje_icinde("test-a"):
        assert etkilesim.silme_yaz(c, sohbet_id=uuid.UUID(str(cocuk["sohbet_id"]))) == 0


def test_mt02_eski_silme_satirinda_kaynak_id_kullanilir() -> None:
    eski = depo.OutboxSatiri(
        id=uuid.uuid4(),
        project_id="abcdef012345",
        tur="silme",
        kaynak_tablo="asistan_mesaj",
        kaynak_id=uuid.uuid4(),
        system="tp.assistant",
        channel=None,
        reason="mirror",
        meta={"neden": "tp_conversation_deleted"},
        olusturma=datetime.now(UTC),
    )
    assert etkilesim._silme_kurucusu(None, eski).interaction_id == str(eski.kaynak_id)  # type: ignore[arg-type]


@dataclass
class _SilYanit:
    deleted: list[str] = field(default_factory=list)
    already_deleted: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)
    skipped_legacy: int = 0


@dataclass
class _Ap:
    pid: str = "abcdef012345"


def test_mt02_ap_not_found_tamamlanir_ama_ayri_isaretlenir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = str(uuid.uuid4()), str(uuid.uuid4())

    class Sahte:
        def interactions_delete_content(self, ap: Any, istek: Any) -> _SilYanit:
            return _SilYanit(deleted=[a], not_found=[b])

    monkeypatch.setattr(ist, "istemci", lambda: Sahte())
    olaylar = [etkilesim.SilmeOlayi("abcdef012345", x) for x in (a, b)]
    ack = etkilesim._silme_gondericisi(_Ap(), olaylar)
    assert ack.accepted == 1 and ack.duplicates == 1 and ack.bulunamadi == [b]
    # mirror: not_found satırı `accepted/ap_bulunamadi` olur, sayaç artar.
    satirlar = [
        mirror._Oge(
            depo.OutboxSatiri(
                id=uuid.uuid4(),
                project_id="abcdef012345",
                tur="silme",
                kaynak_tablo="asistan_mesaj",
                kaynak_id=uuid.UUID(x),
                system="tp.assistant",
                channel=None,
                reason="mirror",
                meta={},
                olusturma=datetime.now(UTC),
            ),
            o,
        )
        for x, o in zip((a, b), olaylar, strict=True)
    ]
    yazim = mirror._Yazim()
    sonuc = mirror.TurSonucu(kip="http")
    assert mirror._ack_isle(satirlar, ack, yazim, sonuc, silme=True) == []
    assert [x[1:] for x in yazim.satirlar] == [("accepted", None), ("accepted", "ap_bulunamadi")]
    assert sonuc.silme_bulunamadi == 1 and sonuc.silme_gonderilen == 1


# ------------------------------------------------------------------ KR-1


def _eski_outbox(engine: Engine, *, dakika: int = 10, sonuc: str | None = None) -> None:
    with engine.begin() as c:
        oid = uuid.uuid4()
        c.execute(
            text(
                "INSERT INTO guard_outbox (id, project_id, tur, kaynak_tablo, kaynak_id, system, "
                "reason, meta, olusturma) VALUES (:i, 'test-a', 'interaction', 'asistan_mesaj', "
                ":k, 'tp.assistant', 'mirror', '{}'::jsonb, now() - make_interval(mins => :d))"
            ),
            {"i": oid, "k": uuid.uuid4(), "d": dakika},
        )
        if sonuc:
            c.execute(
                text(
                    "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc) "
                    "VALUES ('test-a', :i, :s)"
                ),
                {"i": oid, "s": sonuc},
            )


def test_kr1_saglikli_kopruda_ap_degerlendirir(engine: Engine) -> None:
    _ap("shadow")
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici_ayrinti() == ("ap_gozlem", None)
    _ap("enforce")
    ap_denetim.saglik_onbellegini_temizle()
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici_ayrinti() == ("ap_koruma", None)


def test_kr1_sim_kipinde_tp_yedek(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    _ap("shadow")
    monkeypatch.setenv("TP_AGENT_PROBE", "sim")
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici_ayrinti() == ("tp_yedek", "kip_http_degil")


def test_kr1_takili_outbox_tp_yedek(engine: Engine) -> None:
    _ap("shadow")
    _eski_outbox(engine, dakika=4)  # henüz takılı sayılmaz
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici() == "ap_gozlem"
    ap_denetim.saglik_onbellegini_temizle()
    _eski_outbox(engine, dakika=10)
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici_ayrinti() == ("tp_yedek", "outbox_takili")


def test_kr1_son_teslimler_hep_red_tp_yedek(engine: Engine) -> None:
    _ap("enforce")
    for _ in range(ap_denetim.KOPRU_RED_ESIGI):
        _eski_outbox(engine, dakika=10, sonuc="rejected")
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici_ayrinti() == ("tp_yedek", "outbox_red")
    ap_denetim.saglik_onbellegini_temizle()
    _eski_outbox(engine, dakika=1, sonuc="accepted")  # en yeni teslim başarılı
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici() == "ap_koruma"


def test_kr1_bayat_config_tp_yedek(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.home_config import durum

    _ap("shadow")
    monkeypatch.setattr(durum, "config_yasi", lambda pid=None: ap_denetim.CONFIG_BAYAT_S + 1)
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici_ayrinti() == ("tp_yedek", "config_bayat")
    monkeypatch.setattr(durum, "config_yasi", lambda pid=None: 30.0)
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici() == "ap_gozlem"


def test_kr1_saglik_okunamazsa_tp_yedek(monkeypatch: pytest.MonkeyPatch, engine: Engine) -> None:
    _ap("shadow")

    def patla(pid: str) -> str | None:
        raise RuntimeError("x")

    monkeypatch.setattr(ap_denetim, "kopru_sagligi", lambda pid, ap=None: patla(pid))
    with proje_icinde("test-a"):
        assert ap_denetim.degerlendirici_ayrinti() == ("tp_yedek", "saglik_okunamadi")


def test_kr1_gozlemde_kopru_sagliksizken_tp_engeller_ve_ekranda_yazar(
    client: TestClient, make_user, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ap("shadow")
    _eski_outbox(engine, dakika=10)
    giris(client, make_user("analyst"))
    _, mid = soru_gonder(client, engine, INJECTION)
    assert cevapla(engine, mid, Gecit(engine, [])) == "done"
    m = mesaj(engine, mid)
    assert m["kaynak"] == "denetim"  # TP kural ön denetimi engelledi (eski davranış)
    d = m["cevap"]["denetim"]
    assert d["degerlendirici"] == "tp" and d["mod"] is None
    assert d["yedek"] is True and d["yedek_metni"] == ap_denetim.YEDEK_METNI
    assert d["yedek_nedeni"] == "outbox_takili" and d["etiket"] == denetim.ETIKET
    kayit = _kayit(engine, mid, monkeypatch)
    assert kayit is not None and kayit.tp_decision is not None
    assert kayit.tp_decision.genel.karar == "engelle"


# ------------------------------------------------------------------ KR-2


def test_kr2_gozlemde_cevaptaki_dogrulanmis_tckn_maskelenir_engellenmez(
    client: TestClient, make_user, engine: Engine
) -> None:
    _ap("shadow")
    giris(client, make_user("analyst"))
    _, mid = soru_gonder(client, engine, "Bayinin kayıt bilgisi nedir?")
    metin = f"Kayıtlı TCKN {GECERLI_TCKN}, sipariş no 12345678901."
    gecit = Gecit(
        engine,
        [bitir(cevap_bloklari=[{"tur": "paragraf", "metin": metin, "maddeler": []}])],
    )
    assert cevapla(engine, mid, gecit) == "done"
    m = mesaj(engine, mid)
    assert m["kaynak"] == "model"  # engellenmedi
    govde = m["cevap"]["cevap_bloklari"][0]["metin"]
    assert GECERLI_TCKN not in govde and "[TCKN maskelendi]" in govde
    assert "12345678901" in govde  # sağlamasız + bağlamsız: dokunulmaz
    d = m["cevap"]["denetim"]
    assert d["degerlendirici"] == "agent-probe" and d["maskelenen"] == ["TCKN"]
    assert any("maskelendi" in n for n in m["cevap"]["notlar"])


def test_kr2_maskeleme_izinli_degeri_ve_ibani_ele_alir() -> None:
    iban = "TR33 0006 1005 1978 6457 8413 26"
    cevap = {
        "cevap_bloklari": [
            {"tur": "paragraf", "metin": f"IBAN {iban}", "maddeler": [f"TC {GECERLI_TCKN}"]}
        ],
        "notlar": [],
    }
    out, turler = denetim.dogrulanmis_veriyi_maskele(cevap, izin=[GECERLI_TCKN])
    assert turler == ["IBAN"]
    assert out["cevap_bloklari"][0]["maddeler"][0] == f"TC {GECERLI_TCKN}"
    assert "[IBAN maskelendi]" in out["cevap_bloklari"][0]["metin"]
    assert cevap["cevap_bloklari"][0]["metin"] == f"IBAN {iban}"  # kopya; girdi değişmez


# ------------------------------------------------------------------ MT-05


def test_mt05_korumada_ap_erisilemezse_karar_tp_yedek_olarak_etiketlenir(
    client: TestClient, make_user, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ap("enforce")
    _ap_yanit(durum=503)
    giris(client, make_user("analyst"))
    _, mid = soru_gonder(client, engine, "Rakip firma hakkında yorum?")
    assert cevapla(engine, mid, Gecit(engine, [puan(55, "rekabete_aykiri")])) == "done"
    m = mesaj(engine, mid)
    assert m["kaynak"] == "denetim"
    d = m["cevap"]["denetim"]
    assert d["degerlendirici"] == "tp" and d["yedek"] is True
    assert d["yedek_metni"] == ap_denetim.YEDEK_METNI and d["etiket"] == denetim.ETIKET
    assert not etkilesim.ap_degerlendirdi(m["cevap"])
    kayit = _kayit(engine, mid, monkeypatch)
    # AP TP'nin sabit engel metnini müşteri cevabı gibi skorlamasın: TP kararı kayıtta.
    assert kayit is not None and kayit.tp_decision is not None
    assert kayit.tp_decision.genel.karar == "engelle"
    assert kayit.tp_decision.soru is not None and kayit.tp_decision.soru.kaynak == "tp-gecit"


def test_mt05_korumada_ap_karari_geldiyse_agent_probe_kalir(
    client: TestClient, make_user, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ap("enforce")
    _ap_yanit("allow")
    giris(client, make_user("analyst"))
    _, mid = soru_gonder(client, engine, "Flaky test nasıl ayıklanır?")
    assert cevapla(engine, mid, Gecit(engine, [bitir()])) == "done"
    d = mesaj(engine, mid)["cevap"]["denetim"]
    assert d["degerlendirici"] == "agent-probe" and "yedek" not in d
    kayit = _kayit(engine, mid, monkeypatch)
    assert kayit is not None and kayit.tp_decision is None
