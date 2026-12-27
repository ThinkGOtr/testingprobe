"""`probe_*` araçları: servis fonksiyonları, uç-düzeyi rol kısıtı, alan izin listesi, maskeleme.

AI-ASISTAN-PLANI §5.2, §13 (şablon rol kısıtı: Test Uzmanı analiste özel alanı göremez).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from tp_core.audit import append_audit
from tp_core.features.assistant.tools import AracBaglami, AracHatasi, AracSarmalayici, probe
from tp_core.gateway.masking import PiiMasker
from tp_core.models import (
    BugDraft,
    Failure,
    Job,
    Requirement,
    Review,
    Run,
    TestCase,
    WorkflowInstance,
    session_scope,
)
from tp_core.models.guard import allow_state_write
from tp_core.models.triage_feature import FailureEk

SAHTE_TOKEN = "gh" + "p_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6"


def _baglam(rol: str, *, maske: bool = True) -> AracBaglami:
    from tp_core.models import new_session

    return AracBaglami(
        kullanici_id=uuid.uuid4(),
        rol=rol,
        oturum=PiiMasker(enabled=maske).new_session(),
        db=new_session,
    )


def _sar(baglam: AracBaglami) -> AracSarmalayici:
    return AracSarmalayici(baglam, yeni=probe.ARACLAR)


@pytest.fixture
def veri(engine: Engine, make_user: Any) -> dict[str, Any]:
    """TPD-3 (PO onayı bekliyor, PO cevabında e-posta), taslak case, bug taslağı, hatalı koşu."""
    analist = make_user("analyst")
    with session_scope() as s, allow_state_write():
        req = Requirement(
            kaynak="jira",
            jira_key="TPD-3",
            baslik=f"Sepet kampanyası (eski token {SAHTE_TOKEN})",
            aciklama="Bayi sepete ürün ekler.",
            kabul_kriterleri=["AC1: Sepete eklenir"],
            kaynak_hash="h",
            durum="pending_po",
            po_cevaplari=[{"metin": "Q1: evet, iletişim po.kisi@ornek.com"}],
        )
        serbest = Requirement(
            kaynak="free_text", baslik="Serbest", kaynak_hash="h2", durum="findings_open"
        )
        s.add_all([req, serbest])
        s.flush()
        tc = TestCase(
            id=uuid.uuid4(),
            requirement_id=req.id,
            sira_no=1,
            icerik={"title": "Sepete ekleme", "type": "positive", "risk": "high", "steps": []},
            icerik_hash="c1",
        )
        bug = BugDraft(icerik={"ozet": "İndirim yanlış"}, icerik_hash="b1", jira_key="TPD-9")
        run = Run(tetik="manual", sonuc="error", artefaktlar={"hata": "runner çöktü"})
        s.add_all([tc, bug, run])
        s.flush()
        wf = WorkflowInstance(
            tur="case_generation", baslatan="analist", nesne_turu="requirement", nesne_id=req.id
        )
        s.add(wf)
        s.flush()
        s.add(
            Job(
                tur="cases.generate",
                durum="failed",
                workflow_id=wf.id,
                son_hata=f"Model hatası\nTraceback… {SAHTE_TOKEN}",
            )
        )
        s.add(Job(tur="requirements.review", durum="done", yuk={"requirement_id": str(req.id)}))
        s.add(
            Review(
                nesne_turu="test_case",
                nesne_id=tc.id,
                user_id=analist.id,
                karar="reject",
                ret_nedeni="duplicate",
                onaylanan_hash="c1",
            )
        )
        append_audit(
            s.connection(),
            "analist1",
            "requirement.transition",
            f"requirement:{req.id}",
            {"from": "doc_final", "to": "pending_po", "token": SAHTE_TOKEN},
        )
        return {"req": req.id, "serbest": serbest.id, "case": tc.id, "bug": bug.id, "run": run.id}


# ------------------------------------------------------------------ probe_get


def test_probe_get_anahtarla_kapi_sorumlu_rota_ve_po_cevabi(veri: dict[str, Any]) -> None:
    baglam = _baglam("po")
    cikti = _sar(baglam)("probe_get", {"tur": "requirement", "id_or_key": "TPD-3"})
    assert cikti.startswith("[kanit:k1]\n<untrusted")
    assert "bekleyen_kapi: PO onayı bekleniyor" in cikti
    assert "sorumlu_rol: po (Ürün Sahibi (PO))" in cikti
    assert f"ekran_rotasi: /gereksinimler/{veri['req']}" in cikti
    assert "jira_key: TPD-3" in cikti
    # PII'li PO cevabı maskeli gider; alıntı aynı oturumla açılınca doğrulanır.
    assert "po.kisi@ornek.com" not in cikti
    assert "po.kisi@ornek.com" in baglam.oturum.unmask(cikti)
    # Sır temizlenir; alan izin listesi dışı alanlar (URL, hash) gitmez.
    assert SAHTE_TOKEN not in cikti
    for yasak in ("jira_url", "icerik_hash", "kaynak_hash", "onaylanan_hash", "http"):
        assert yasak not in cikti


def test_sablon_rol_kisiti_developer_onizlemeyi_goremez(veri: dict[str, Any]) -> None:
    """Yayın önizlemesi `publish.preview` (specs/012-rol-yetki §4.1) izni ister: developer yok."""
    gelistirici = _sar(_baglam("developer"))(
        "probe_get", {"tur": "requirement", "id_or_key": "TPD-3"}
    )
    for rol in ("tester", "analyst", "po"):
        cikti = _sar(_baglam(rol))("probe_get", {"tur": "requirement", "id_or_key": "TPD-3"})
        assert "yayin_onizleme" in cikti, rol
    assert "yayin_onizleme" not in gelistirici
    # Ortak kısım aynı.
    assert "bekleyen_kapi: PO onayı bekleniyor" in gelistirici


def test_developer_case_detayi_kisitli(veri: dict[str, Any], session: Session) -> None:
    """Geliştirici: taslak case bulunamaz; onaylı case karar/ret nedeni olmadan döner."""
    sar = _sar(_baglam("developer", maske=False))
    with pytest.raises(AracHatasi, match="bulunamadı"):
        sar("probe_get", {"tur": "case", "id_or_key": str(veri["case"])})
    with allow_state_write():
        tc = session.get(TestCase, veri["case"])
        tc.durum = "approved"
        session.commit()
    cikti = sar("probe_get", {"tur": "case", "id_or_key": str(veri["case"])})
    assert "icerik.title: Sepete ekleme" in cikti
    assert "karar:" not in cikti and "ret_nedeni" not in cikti and "duplicate" not in cikti
    testci = _sar(_baglam("tester", maske=False))(
        "probe_get", {"tur": "case", "id_or_key": str(veri["case"])}
    )
    assert "ret_nedeni: duplicate" in testci


def test_probe_get_case_script_run_bug(veri: dict[str, Any]) -> None:
    sar = _sar(_baglam("engineer", maske=False))
    case = sar("probe_get", {"tur": "case", "id_or_key": str(veri["case"])})
    assert "icerik.title: Sepete ekleme" in case
    assert f"ekran_rotasi: /gereksinimler/{veri['req']}/caseler" in case
    assert "sorumlu_rol: tester (Test Uzmanı)" in case  # taslak case: Test Uzmanı kararı
    kosu = sar("probe_get", {"tur": "run", "id_or_key": str(veri["run"])})
    assert "bekleyen_kapi: Testler koşmadı: CI ortam hatası incelenmeli" in kosu
    assert "son_hata: runner çöktü" in kosu
    bug = sar("probe_get", {"tur": "bug_draft", "id_or_key": "TPD-9"})
    assert "sorumlu_rol: tester (Test Uzmanı)" in bug and "icerik.ozet: İndirim yanlış" in bug


def test_probe_get_failure_ic_kodlari_etiketler(veri: dict[str, Any]) -> None:
    """F-B6-01: hata kaydı modele ham kodla (product_defect, rule, karar_tablosu, bug_draft,
    merged) gitmez; portal etiketi ve sınıfın gerekçesi (eşleşen sinyaller) gider."""
    with session_scope() as s, allow_state_write():
        f = Failure(
            run_id=veri["run"],
            test_adi="TPD-1 C3 › 6 adet kampanyalı üründe bedava ürün verilmez",
            hata_imzasi="imza",
            sinif="product_defect",
            karar_kaynagi="rule",
            oneri_turu="bug_draft",
            oneri_durumu="merged",
            eslesen_sinyaller=[
                {
                    "kod": "karar_tablosu_uyumlu",
                    "aciklama": "Test beklentisi onaylı karar tablosu ile aynı, uygulama farklı",
                    "kaynak": "onaylı karar tablosu",
                    "kanit": None,
                }
            ],
        )
        s.add(f)
        s.flush()
        s.add(FailureEk(failure_id=f.id, anahtar=f"ek-{f.id}", kural="karar_tablosu"))
        fid = f.id
    metin = _sar(_baglam("tester", maske=False))(
        "probe_get", {"tur": "failure", "id_or_key": str(fid)}
    )
    assert "sinif: Ürün hatası" in metin
    assert "karar_kaynagi: otomatik kural" in metin
    assert "kural: onaylı karar tablosu kuralı" in metin
    assert "oneri_turu: bug taslağı" in metin
    assert "oneri_durumu: karar verildi; bug Jira'ya yazıldı" in metin
    assert "eslesen_sinyaller: Test beklentisi onaylı karar tablosu ile aynı" in metin
    # Alan adları (oneri_turu, bug_draft_id) kalır; değerlerde iç kod yok.
    for kod in ("product_defect", ": rule", ": karar_tablosu", ": bug_draft", "merged"):
        assert kod not in metin, kod
    assert "bekleyen_kapi: -" in metin  # karar verilmiş: bekleyen adım yok


def test_probe_get_bulunamadi_ve_gecersiz(veri: dict[str, Any]) -> None:
    sar = _sar(_baglam("analyst"))
    with pytest.raises(AracHatasi, match="bulunamadı"):
        sar("probe_get", {"tur": "requirement", "id_or_key": "TPD-404"})
    with pytest.raises(AracHatasi, match="bulunamadı"):
        sar("probe_get", {"tur": "run", "id_or_key": str(uuid.uuid4())})
    with pytest.raises(AracHatasi, match="'tur'"):
        sar("probe_get", {"tur": "kullanici", "id_or_key": "x"})
    with pytest.raises(AracHatasi, match="bilinmeyen argüman"):
        sar("probe_get", {"tur": "requirement", "id_or_key": "TPD-3", "rol": "analyst"})
    assert len(sar.havuz) == 0


# ------------------------------------------------------------------ probe_list


def test_probe_list_durum_filtresi(veri: dict[str, Any]) -> None:
    sar = _sar(_baglam("tester", maske=False))
    cikti = sar("probe_list", {"tur": "requirement", "durum": "pending_po", "limit": 5})
    assert "1 kayıt" in cikti and "TPD-3" in cikti and "Serbest" not in cikti
    hepsi = sar("probe_list", {"tur": "requirement"})
    assert "2 kayıt" in hepsi
    with pytest.raises(AracHatasi, match="'durum'"):
        sar("probe_list", {"tur": "requirement", "durum": "yok"})
    assert "error" in sar("probe_list", {"tur": "run", "durum": "error"})


def test_probe_list_kismi_liste_toplami_ve_meta_doner(veri: dict[str, Any]) -> None:
    """B28: limit/sayfalama listeyi kestiğinde modele kısmi olduğu ve toplam açıkça söylenir;
    havuz meta'sı son işlemin sayım kontrolü için toplam/kısmi/durum dağılımını taşır."""
    sar = _sar(_baglam("tester", maske=False))
    kismi = sar("probe_list", {"tur": "requirement", "limit": 1})
    assert "2 kayıt, ilk 1 gösteriliyor" in kismi
    assert "kısmi liste: sayım için toplam 2 kaydı kullanın" in kismi
    meta = list(sar.havuz)[-1].meta
    assert meta["liste"] is True and meta["toplam"] == 2 and meta["gosterilen"] == 1
    assert meta["kismi"] is True and "durum_sayilari" not in meta
    tam = sar("probe_list", {"tur": "requirement"})
    assert "kısmi" not in tam
    meta = list(sar.havuz)[-1].meta
    assert meta["kismi"] is False and meta["toplam"] == 2
    assert meta["durum_sayilari"] == {"pending_po": 1, "findings_open": 1}


# ------------------------------------------------------------------ probe_jobs / probe_audit


def test_probe_jobs_akis_ve_yuk_ile_bulunur_hata_kisadir(veri: dict[str, Any]) -> None:
    cikti = _sar(_baglam("analyst"))("probe_jobs", {"varlik_id": str(veri["req"])})
    assert "cases.generate | failed" in cikti and "hata: Model hatası" in cikti
    assert "requirements.review | done" in cikti
    assert "Traceback" not in cikti and SAHTE_TOKEN not in cikti


def test_probe_audit_gecis_karar_ozet(veri: dict[str, Any]) -> None:
    # `audit.read_own` (Test Uzmanı): yalnız kendi olayları — bu kullanıcının olayı yok.
    kendi = _sar(_baglam("tester"))("probe_audit", {"varlik_id": str(veri["req"])})
    assert "kayıt yok" in kendi and "requirement.transition" not in kendi
    sar = _sar(_baglam("admin"))  # `audit.read_all`
    izi = sar("probe_audit", {"varlik_id": str(veri["req"])})
    assert "requirement.transition" in izi and "to=pending_po" in izi
    assert SAHTE_TOKEN not in izi and "token=" not in izi
    karar = sar("probe_audit", {"varlik_id": str(veri["case"]), "limit": 3})
    assert "reject | kanal: portal, ret nedeni: duplicate" in karar
    with pytest.raises(AracHatasi, match="bulunamadı"):
        sar("probe_audit", {"varlik_id": str(uuid.uuid4())})
    with pytest.raises(AracHatasi, match="UUID"):
        sar("probe_audit", {"varlik_id": "TPD-3"})


# ------------------------------------------------------------------ probe_my_queue


@pytest.mark.parametrize(
    ("rol", "beklenen", "olmayan"),
    [
        ("po", "PO onayı bekleniyor (Jira'da etiketle)", "Case kararı"),
        ("analyst", "Tutarlılık bulguları analist kararı bekliyor", "PO onayı bekleniyor"),
        ("tester", "Bug taslağı kararı bekleniyor", "PO onayı"),
        ("engineer", "CI ortam hatası", "Bug taslağı"),
        ("admin", "Otomasyon Mühendisi inceliyor", "Case kararı"),
    ],
)
def test_probe_my_queue_rolden(veri: dict[str, Any], rol: str, beklenen: str, olmayan: str) -> None:
    cikti = _sar(_baglam(rol, maske=False))("probe_my_queue", {})
    assert beklenen in cikti and olmayan not in cikti


def test_bekleyen_isler_sayimi(veri: dict[str, Any], session: Session) -> None:
    toplam, isler = probe.bekleyen_isler(session, "analyst")
    assert toplam == len(isler) == 1  # serbest gereksinim (bulgular)
    assert {i.tur for i in isler} == {"requirement"}
    # Taslak case Test Uzmanı kararını bekler (specs/012-rol-yetki §5).
    _, testci = probe.bekleyen_isler(session, "tester")
    assert "case" in {i.tur for i in testci}


# ------------------------------------------------------------------ uç-düzeyi rol hizası


def _api_rotalari(rotalar: Any) -> Iterator[Any]:
    from fastapi.routing import APIRoute

    for r in rotalar:
        if isinstance(r, APIRoute):
            yield r
        elif getattr(r, "original_router", None) is not None:  # dahil edilmiş router
            yield from _api_rotalari(r.original_router.routes)


def _route_rolleri() -> dict[str, frozenset[str] | None]:
    from tp_core.api.main import create_app
    from tp_core.auth import yetki

    out: dict[str, frozenset[str] | None] = {}
    for r in _api_rotalari(create_app().routes):
        if "GET" not in r.methods:
            continue
        roller: frozenset[str] | None = None
        for dep in r.dependant.dependencies:
            cagri = dep.call
            izinler = (
                (cagri.izin_adi,)
                if hasattr(cagri, "izin_adi")
                else tuple(getattr(cagri, "izin_adlari", ()))
            )
            if izinler:
                kume = frozenset().union(*(yetki.roller_icin(i) for i in izinler))
                roller = None if kume == yetki.ROLLER else kume
        out[f"GET {r.path}"] = roller
    return out


def test_uc_rolleri_routerla_ayni(db: Any) -> None:
    rotalar = _route_rolleri()
    for uc, roller in probe.UC_ROLLERI.items():
        assert uc in rotalar, uc
        assert rotalar[uc] == roller, uc


def test_kirpma_sinirindaki_yarim_token_maskelenir() -> None:
    """Kırpma işaretinden önce temizlik: sınırda yarım kalan token düz geçmez."""
    token = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    metin = "runner hata " + "z" * (probe.METIN_UST - 25) + " " + token
    cikti = probe._kirp(metin)
    assert cikti.endswith("…") and "***" in cikti and token[:6] not in cikti
    assert probe._kirp("kısa " + token) == "kısa " + token  # kırpılmayan metin aynen (sarmalayıcı)


def test_cases_ready_bekleyen_kapi_case_durumundan(engine: Engine) -> None:
    """UX4 Bulgu 6: `cases_ready` her zaman "Case incelemesi ve yayın" değildir; taslak yoksa
    yayın (ya da yayın engeli), hepsi yayınlandıysa bekleyen kapı yok."""
    with session_scope() as s, allow_state_write():
        req = Requirement(
            kaynak="jira", jira_key="TPD-7", baslik="Kapı", kabul_kriterleri=["AC1: x"],
            kaynak_hash="h7", durum="cases_ready",
        )  # fmt: skip
        s.add(req)
        s.flush()
        tc = TestCase(
            id=uuid.uuid4(), requirement_id=req.id, sira_no=1,
            icerik={"title": "t", "steps": []}, icerik_hash="c7",
        )  # fmt: skip
        s.add(tc)
        s.flush()
        rid, cid = req.id, tc.id
    with Session(engine) as s:
        kapi = probe._cases_ready_kapisi(s, s.get(Requirement, rid))
    assert kapi is not None and kapi.ad == "Case incelemesi (1 case Test Uzmanı kararı bekliyor)"
    assert kapi.rol == "tester"
    # 012: Test Uzmanı kabulünden sonra (`ready`) kapı Analist son onayıdır.
    with allow_state_write(), session_scope() as s:
        s.get(TestCase, cid).durum = "ready"
    with Session(engine) as s:
        kapi = probe._cases_ready_kapisi(s, s.get(Requirement, rid))
    assert kapi is not None and kapi.ad == "Analist son onayı (1 case bekliyor)"
    assert kapi.rol == "analyst"
    with allow_state_write(), session_scope() as s:
        s.get(TestCase, cid).durum = "approved"
    with Session(engine) as s:
        kapi = probe._cases_ready_kapisi(s, s.get(Requirement, rid))
    assert kapi is not None and kapi.ad.startswith(("Yayın engeli:", "Onaylı 1 case'in"))
    with allow_state_write(), session_scope() as s:
        s.get(TestCase, cid).durum = "published"
    with Session(engine) as s:
        assert probe._cases_ready_kapisi(s, s.get(Requirement, rid)) is None


def test_okunur_ayrinti_ham_kayit_dokmez() -> None:
    from tp_core.features.assistant.sablon import okunur_ayrinti

    uid = "61c55dca-ea51-4d03-9090-83f99def8b05"
    satirlar = okunur_ayrinti(
        [
            f"requirement {uid}",
            f"id: {uid}",
            "durum: cases_ready",
            "kabul_kriterleri: {ref=AC1, metin=Sepete eklenir}; {ref=AC2, metin=Kampanya}",
            "po.zaman: 2026-11-13T09:15:00+00:00",
            "bekleyen_kapi: -",
            "yayin_onizleme.islemler: create=15",
        ]
    )
    assert satirlar == [
        "Durum: Case'ler üretildi",
        "Kabul kriterleri: AC1: Sepete eklenir; AC2: Kampanya",
        "PO onay zamanı: 13.11.2026 12:15",
        "Yayın önizlemesi: 15 oluşturulacak",
    ]
