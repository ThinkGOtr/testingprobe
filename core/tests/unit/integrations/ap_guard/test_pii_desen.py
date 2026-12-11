"""AP ek PII desenleri (§5.4-2; Kurulum Zekâsı `pii_patterns@policy_version`): güvenli desen
doğrulayıcı, `policy.published` yerel modeli + özet, `ek_desenler` (`guard_pii_desen` en son satırı,
önbellek, proje izolasyonu), AP yükünde maskeleme ve LLM yolunun değişmezliği."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine

from tp_core.features.assistant.maskeleme import mesaj_oturumu
from tp_core.gateway.masking import PiiMasker
from tp_core.integrations.agent_probe.guard import depo, hazirla
from tp_core.integrations.agent_probe.guard import pii_desen as pd
from tp_core.integrations.agent_probe.guard.hazirla import GuardClient, ek_desenler
from tp_core.ports import GuardRequest, GuardSegment
from tp_core.proje import proje_icinde

A, B = "aaaaaaaaaaa1", "bbbbbbbbbbb2"
BAYI = r"\bBY-[0-9]{5}\b"
METIN = "Bayi BY-12345 siparişi"


@pytest.fixture(autouse=True)
def _onbellek() -> Iterator[None]:
    hazirla.ek_desen_onbellegini_temizle()
    yield
    hazirla.ek_desen_onbellegini_temizle()


# ------------------------------------------------------------------ doğrulayıcı


@pytest.mark.parametrize(
    ("desen", "neden"),
    [
        ("", "bos"),
        ("x" * 257, "uzun"),
        ("(a+)+", "ic_ice_niceleyici"),
        ("(ab*)*c", "ic_ice_niceleyici"),
        ("(x+){2}", "ic_ice_niceleyici"),
        ("(?=x)BY", "bakis"),
        ("(?!x)BY", "bakis"),
        ("(?<=x)BY", "bakis"),
        ("(?<!x)BY", "bakis"),
        (r"(a)\1", "geri_basvuru"),
        ("(?P<x>a)(?P=x)", "adli_geri_basvuru"),
        ("(?(1)a|b)", "kosullu"),
        ("(?>ab)", "atomik"),
        (r"\p{L}x", "unicode_sinifi"),
        (r"\P{L}x", "unicode_sinifi"),
        ("ab*+", "sahiplenici"),
        ("ab++", "sahiplenici"),
        ("ab?+", "sahiplenici"),
        ("a{2}+b", "sahiplenici"),
        ("(ab", "derlenemez"),
        ("BY-.*", "olumsuz_sinif_tekrari"),
        # Review tur 1 (ENGELLEYİCİ): eski metin kuralları bunları kabul ediyordu (üstel).
        ("(?:[0-9]|[0-9]){1,60}-", "ic_ice_niceleyici"),
        ("(?:a|a){1,60}b", "ic_ice_niceleyici"),
        ("(a{1,2}){1,30}b", "ic_ice_niceleyici"),
        ("(?:a{0,2}){2,30}b", "ic_ice_niceleyici"),
        ("[^a]{1,64}", "olumsuz_sinif_tekrari"),
        (".{3}x", "olumsuz_sinif_tekrari"),
        (r"\D{3}x", "olumsuz_sinif_tekrari"),
        ("BK\x00[0-9]{4}", "kontrol_karakteri"),
        ("[0-9]{6}", "siradan_metin"),  # "derleme 20261212"
        ("[A-Z]{3}_[A-Z0-9]{1,5}", "siradan_metin"),  # yer tutucuları eşler
        ("BY-[0-9]+", "genis"),
        ("[A-Z]{65}", "genis"),
        ("a?", "fazla_genel"),
        ("x*", "genis"),
        ("x{0,3}", "fazla_genel"),
        ("[a-z]", "fazla_genel"),
        (r"\b", "fazla_genel"),
    ],
)
def test_desen_reddi(desen: str, neden: str) -> None:
    assert pd.desen_reddi(desen) == neden


@pytest.mark.parametrize(
    "desen", [BAYI, r"\bTR-[A-Z]{2}[0-9]{4}\b", "SP-[0-9]{6}", "(?:BY|BK)-[0-9]{5}"]
)
def test_desen_kabul(desen: str) -> None:
    assert pd.desen_reddi(desen) is None


def test_yer_tutucu_ornegi_tur_ile() -> None:
    # Desen kendi türünün yer tutucusunu (`<<PII_KOD_1>>`) eşlerse ret: maske kendini bozardı.
    assert pd.desen_reddi("KOD_1>", "KOD") == "siradan_metin"
    assert pd.desen_reddi("KOD_1>") is None


def test_redos_reddedilir_ve_kabul_edilenler_hizli() -> None:
    import time

    redos = "(?:[0-9]|[0-9]){1,60}-"
    assert pd.desen_reddi(redos) is not None
    ek = hazirla._ek_taniyicilar(
        [
            {"kind": "KOTU", "pattern": redos},
            {"kind": "BAYI_KODU", "pattern": BAYI},
            {"kind": "SIPARIS", "pattern": "SP-[0-9]{6}"},
            {"kind": "BK", "pattern": "(?:BY|BK)-[0-9]{5}"},
        ]
    )
    assert [r.kind for r in ek] == ["BAYI_KODU", "SIPARIS", "BK"]
    o = hazirla._ApOturumu(enabled=True)
    o.ek = ek
    t = time.perf_counter()
    o.mask_text("Siparis no " + "7" * 10_240 + " BY-12345")
    assert time.perf_counter() - t < 0.5


def test_ek_desen_yer_tutucunun_icine_uygulanmaz() -> None:
    import re

    from tp_core.gateway.masking import Recognizer

    o = hazirla._ApOturumu(enabled=True)
    o.ek = (Recognizer("KOD", re.compile(r"[A-Z]{3,5}_[A-Z0-9]+")),)  # doğrulayıcı atlatıldı
    maskeli, bulunan = o.mask_text("mail a@b.com ve <<PII_TCKN_1>> ile ABC_12")
    assert maskeli == "mail <<PII_EMAIL_1>> ve <<PII_TCKN_1>> ile <<PII_KOD_1>>"
    assert [b["type"] for b in bulunan] == ["EMAIL", "KOD"]


@pytest.mark.parametrize("tur", ["IBAN", "TCKN", "EMAIL", "PHONE"])
def test_yerlesik_tur_cakismasi_reddedilir(tur: str) -> None:
    assert pd.oge_reddi(tur, BAYI) == "yerlesik_tur"


@pytest.mark.parametrize("tur", ["bayi", "1BAYI", "BAYI KODU", "B" * 33])
def test_tur_bicimi(tur: str) -> None:
    assert pd.tur_reddi(tur) == "tur_bicimi"


# ------------------------------------------------------------------ yayın modeli + özet


def _yayin(pid: str = A, desenler: list[dict[str, Any]] | None = None, **kw: Any) -> dict:
    desenler = [{"kind": "BAYI_KODU", "pattern": BAYI}] if desenler is None else desenler
    veri = {
        "pid": pid,
        "policy_version": "p-3",
        "pii_patterns": desenler,
        "pii_patterns_digest": pd.desen_ozeti(desenler),
        "published_at": datetime.now(UTC).isoformat(),
    }
    veri.update(kw)
    return veri


def test_ozet_sozlesme_bicimi() -> None:
    # sha256('[{"kind":"BAYI_KODU","pattern":"\\bBY-[0-9]{5}\\b"}]') — anahtar sıralı, boşluksuz.
    import hashlib

    beklenen = hashlib.sha256(
        b'[{"kind":"BAYI_KODU","pattern":"\\\\bBY-[0-9]{5}\\\\b"}]'
    ).hexdigest()
    assert pd.desen_ozeti([{"kind": "BAYI_KODU", "pattern": BAYI}]) == "sha256:" + beklenen
    assert pd.desen_ozeti([]) == "sha256:" + hashlib.sha256(b"[]").hexdigest()


def test_yayin_modeli_ve_ozet() -> None:
    desenler = [{"kind": "BAYI_KODU", "pattern": BAYI, "proposal_id": "prop-1"}]
    y = pd.PiiDesenYayini.model_validate(_yayin(desenler=desenler))
    assert y.ozet_gecerli()  # proposal_id özete girmez
    bozuk = pd.PiiDesenYayini.model_validate(_yayin(pii_patterns_digest="sha256:" + "0" * 64))
    assert not bozuk.ozet_gecerli()
    assert pd.PiiDesenYayini.model_validate(_yayin(desenler=[])).ozet_gecerli()


@pytest.mark.parametrize(
    "bozuk",
    [
        {"policy_version": "3"},
        {"pii_patterns_digest": "md5:abc"},
        {"pii_patterns": [{"kind": "bayi", "pattern": BAYI}]},
        {"pii_patterns": [{"kind": "BAYI", "pattern": "x" * 257}]},
        {"pii_patterns": [{"kind": f"K{i}", "pattern": BAYI} for i in range(17)]},
        {"published_at": "dün"},
    ],
)
def test_yayin_modeli_semaya_uymayani_reddeder(bozuk: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        pd.PiiDesenYayini.model_validate(_yayin(**bozuk))


def test_suz_gecersizleri_sayar() -> None:
    y = pd.PiiDesenYayini.model_validate(
        _yayin(
            desenler=[
                {"kind": "BAYI_KODU", "pattern": BAYI},
                {"kind": "KOTU", "pattern": "(a+)+"},
                {"kind": "IBAN", "pattern": BAYI},
            ]
        )
    )
    assert pd.suz(y.pii_patterns) == ([{"kind": "BAYI_KODU", "pattern": BAYI}], 1 + 1)


# ------------------------------------------------------------------ ek_desenler


def _yaz(engine: Engine, pid: str, seq: str, desenler: list[dict[str, str]], pv: str = "p-1"):
    with engine.begin() as c:
        depo.pii_desen_yaz(
            c,
            pid,
            policy_version=pv,
            desenler=desenler,
            reddedilen=0,
            ozet=pd.desen_ozeti(desenler),
            feed_seq=seq,
        )


def test_ek_desenler_en_son_surumu_okur_ve_proje_izole(engine: Engine) -> None:
    _yaz(engine, A, "s1", [{"kind": "ESKI", "pattern": r"\bES-[0-9]{3}\b"}])
    _yaz(engine, A, "s2", [{"kind": "BAYI_KODU", "pattern": BAYI}], pv="p-2")
    assert [r.kind for r in ek_desenler(A)] == ["BAYI_KODU"]
    assert ek_desenler(B) == ()  # A projesinin deseni B'de yok
    assert ek_desenler(None) == ()


def test_ek_desenler_onbellek_ve_gecersiz_kilma(engine: Engine) -> None:
    _yaz(engine, A, "s1", [{"kind": "BAYI_KODU", "pattern": BAYI}])
    assert [r.kind for r in ek_desenler(A)] == ["BAYI_KODU"]
    _yaz(engine, A, "s2", [])  # yeni sürüm desenleri kaldırdı
    assert [r.kind for r in ek_desenler(A)] == ["BAYI_KODU"]  # TTL içinde önbellek
    hazirla.ek_desen_onbellegini_temizle(A)
    assert ek_desenler(A) == ()


def test_ek_desenler_yuklerken_yeniden_dogrular(engine: Engine) -> None:
    # Doğrulamayı atlatıp tabloya yazılmış (ör. eski sürüm kuralı) desen maskeleyiciye girmez.
    _yaz(
        engine,
        A,
        "s1",
        [{"kind": "KOTU", "pattern": "(a+)+$"}, {"kind": "BAYI_KODU", "pattern": BAYI}]
        + [{"kind": f"K{i}", "pattern": rf"\bK{i}-[0-9]{{4}}\b"} for i in range(20)],
    )
    kinds = [r.kind for r in ek_desenler(A)]
    assert "KOTU" not in kinds and kinds[0] == "BAYI_KODU"
    assert len(kinds) == hazirla.EK_DESEN_TAVANI


def test_ek_desenler_surum_sirasi(engine: Engine) -> None:
    """Sayısal sürüm azalan (p-10 > p-9); aynı sürümde sonraki feed olayı kazanır."""
    _yaz(engine, A, "s1", [{"kind": "ONUNCU", "pattern": r"\bON-[0-9]{3}\b"}], pv="p-10")
    _yaz(engine, A, "s2", [{"kind": "DOKUZ", "pattern": r"\bDK-[0-9]{3}\b"}], pv="p-9")
    assert [r.kind for r in ek_desenler(A)] == ["ONUNCU"]
    _yaz(engine, A, "s3", [{"kind": "YENI", "pattern": r"\bYN-[0-9]{3}\b"}], pv="p-10")
    hazirla.ek_desen_onbellegini_temizle(A)
    assert [r.kind for r in ek_desenler(A)] == ["YENI"]


def test_ek_desenler_okuma_hatasi_kisa_sure_onbelleklenir(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _yaz(engine, A, "s1", [{"kind": "BAYI_KODU", "pattern": BAYI}])
    cagri = {"n": 0}

    def _patla(conn: Any, pid: str) -> list[Any]:
        cagri["n"] += 1
        raise RuntimeError("okuma hatası")

    monkeypatch.setattr(depo, "son_pii_desen", _patla)
    saat = {"t": 1000.0}
    monkeypatch.setattr(hazirla.time, "monotonic", lambda: saat["t"])
    assert ek_desenler(A) == () and ek_desenler(A) == ()
    assert cagri["n"] == 1  # 5 sn negatif önbellek
    saat["t"] += hazirla.EK_DESEN_HATA_TTL_S + 0.1
    monkeypatch.undo()
    monkeypatch.setattr(hazirla.time, "monotonic", lambda: saat["t"])
    assert [r.kind for r in ek_desenler(A)] == ["BAYI_KODU"]


def test_ek_desenler_veritabani_okunamazsa_bos(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import tp_core.db as tp_db

    def _patla() -> Any:
        raise RuntimeError("db yok")

    monkeypatch.setattr(tp_db, "get_engine", _patla)
    with caplog.at_level("WARNING"):
        assert ek_desenler(A) == ()
    assert any("okunamadı" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------------ AP yükü / LLM yolu


def _hazirla(pid: str, metin: str = METIN):
    istek = GuardRequest(
        project_id=pid,
        system="tp.assistant",
        channel="input",
        segments=[GuardSegment(id="s", text=metin)],
    )
    with proje_icinde(pid):
        return GuardClient(bilinen_sirlar=(), llm_maskeleme="off").prepare(istek)


def test_prepare_ap_yukunde_ek_deseni_maskeler(engine: Engine) -> None:
    _yaz(engine, A, "s1", [{"kind": "BAYI_KODU", "pattern": BAYI}])
    h = _hazirla(A)
    assert h.istek.segments[0].text == "Bayi <<PII_BAYI_KODU_1>> siparişi"
    pii = next(s for s in h.istek.signals if s.id == "pii_masked")
    assert pii.counts == {"BAYI_KODU": 1}
    # Proje izolasyonu: B'nin AP yükünde A'nın deseni uygulanmaz.
    assert _hazirla(B).istek.segments[0].text == METIN


def test_baglamdaki_proje_ile_oturum(engine: Engine) -> None:
    """`GuardClient()._oturum()` (pid'siz; asistan etkileşim kaydı) bağlamdaki projeyi kullanır."""
    _yaz(engine, A, "s1", [{"kind": "BAYI_KODU", "pattern": BAYI}])
    with proje_icinde(A):
        maskeli, _ = GuardClient()._oturum().mask_text(METIN)
    assert maskeli == "Bayi <<PII_BAYI_KODU_1>> siparişi"


def test_llm_mesaj_oturumu_ek_deseni_maskelemez(engine: Engine) -> None:
    """LLM'e giden asistan mesajı maskelemesi değişmedi (replay anahtarları korunur)."""
    _yaz(engine, A, "s1", [{"kind": "BAYI_KODU", "pattern": BAYI}])
    with proje_icinde(A):
        assert ek_desenler(A)  # desen projede etkin
        for acik in (True, False):
            o = mesaj_oturumu(PiiMasker(enabled=acik))
            maskeli, bulunan = o.mask_text(METIN)
            assert maskeli == METIN and bulunan == []


@pytest.mark.parametrize(
    "desen",
    [
        r"\d{0,7}" * 8 + "Q",
        r"[0-9]{0,15}" * 4 + "Q",
        r"\w{0,20}" * 3 + "#",
        r"\d{0,21}" * 3 + "X",
    ],
)
def test_ardisik_degisken_tekrar_reddedilir(desen: str) -> None:
    """Güvenlik yeniden review E1: ardışık sınırlı tekrarlar polinom geri izleme yapar."""
    assert pd.desen_reddi(desen, "OZEL") == "coklu_degisken_tekrar"


def test_tek_degisken_tekrar_kabul_ve_hizli() -> None:
    import re
    import time

    desenler = [r"BY-[0-9]{4,6}", r"\+?90[0-9]{10}", r"[A-Z]{2}[0-9]{0,3}-[0-9]{5}"]
    assert all(pd.desen_reddi(d, "OZEL") is None for d in desenler)
    girdiler = ["1" * 50_000, "A" * 50_000, ("BY-1234" * 8000)[:50_000]]
    t = time.monotonic()
    for d in desenler:
        for g in girdiler:
            re.compile(d).search(g)
    assert time.monotonic() - t < 0.5


@pytest.mark.parametrize(
    "desen",
    [
        r"\d{0,47}" + r"(?:\d{1}|\d{2})" * 8 + "Q",
        r"(?:\w|\w\w)" * 8 + r"\w{0,47}#",
        r"(?:\d{1}|\d{2})" * 8 + r"\d{0,47}Q",
        r"(?:\d|\d\d)" * 8 + "Q",
        r"(?:\d{1}|\d{2}|\d{3}|\d{4})" * 3 + r"\d{50}Q",
        r"(?:\d{1}|\d{2})" * 6 + r"\d{50}Q",
        r"\d{0,7}" + r"(?:\d{1}|\d{2})" * 3 + r"\d{40}Q",
    ],
)
def test_farkli_uzunluklu_alternasyon_zinciri_reddedilir(desen):
    """Güvenlik yeniden review E1-b: konum başına yol sayısı tavanı (16)."""
    assert pd.desen_reddi(desen, "OZEL") == "cok_yol"


def test_yol_tavani_icindeki_desen_kabul():
    assert pd.desen_reddi(r"(?:\d|\d\d)(?:\d|\d\d)SP-\d{6}", "OZEL") is None
