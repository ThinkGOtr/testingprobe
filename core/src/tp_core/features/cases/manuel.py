"""Elle test case ekleme (specs/015-manuel-case/ANALIZ.md §4.1, §4.3; K2, K3, K6, K7).

`create_manual` (Test Uzmanı, `case.create`, `POST /requirements/{id}/cases`):

1. Ön koşullar (`on_kosullar`; asistan yardımı başlatma da aynısını uygular). Gereksinim kilitlenir
   (sıra no ayırma ve tekrar denetimi yarışını kapatır). IDE taslağıyla (`service.submit_drafts`)
   aynı mantık, 409 kodları 015 §4.4: ajan ürününe bağlı gereksinim `ajan_urunu`; süren case
   üretimi / tasarım modeli üretimi (`generating`, `modeling`) ya da süren derinleştirme
   `uretim_suruyor`; gereksinim `cases_ready | done` değil (K6: yayınlanmış gereksinime de ek case
   açılır, onaylanınca ayrı yayınlanır) ya da PO onayı güncel içerikte değil `cakisma`; Jira
   etiketiyle verilmiş PO onayı şu an geçerli değil `kapi_kapali`.
2. İçerik tam v3 case'tir; istemcinin gönderdiği `case_id` / `id` yok sayılır (kimliği sunucu
   atar). `tags`'teki `AI-generated` etiketi sessizce çıkarılır (elle case AI çıktısı değildir;
   kaynağı `kanal="manuel"` söyler, Jira'da `tp-mod-manuel`). Denetim
   `content_errors(manuel=True)` (şemanın `AI-generated` zorunluluğu elle case'e uygulanmaz):
   şema (en az bir AC atfı zorunlu — K7), gereksinimde olmayan AC atfı ve tutarlılık.
   Tutarlılık özeti, case'in sonraki kararlarında (kabul, son onay, kart
   uyarıları) denetlendiği özetle AYNIDIR: case'in eklendiği üretimin denetim özeti
   (`ozet.AuditSummaries.of`; derinleştirme üretiminde önceki birleşik özet + kendi özeti). Böylece
   kaydedilen case, eklendiği sette "tanımsız atıf" yüzünden kabul edilemez hâle düşmez.
   Bu özet `kayit_ozeti`'dir; `GET /requirements/{id}/case-summary` aynı özeti `kayit_ozeti`
   alanında verir (portal seçicileri ve asistan yardımı yalnız bunu kullanır; 015 §4.4).
   Test verisi kuralları düzeltme (`decide` edit) ile aynıdır (`service.test_verisi_kurallari`):
   katalogda olmayan `{veri:…}` atfı, maskeli değer ve atfa çevrilemeyen düz gizli değer
   reddedilir; düz yazılmış gizli değer kaydedilmeden atfa çevrilir. Dönüşümün denetim kaydı
   (`testveri.gizli_duzeltme`) kayıtla AYNI işlemdedir: 409 ile biten kayıtta iz kalmaz (güvenlik
   review K4). İhlal → 422 (`hatalar`). Ardından katalogdaki düz (gizli olmayan) değerler AI ve IDE
   case'leri gibi `{veri:anahtar}` atfına çevrilir (013 K9, `_katalog_esle`); case eşlenmiş
   içerikle saklanır ve tekrar denetimi eşlenmiş içerikle yapılır. Düzeltme (`decide` edit) bu
   eşlemeyi yapmaz (013 §3.3 "zorla eşleme yok"): insanın düzelttiği düz değer olduğu gibi kalır.
2b. K8 — yeni kapsam öğeleri (`yeni_kapsam_ogeleri`, isteğe bağlı, en çok 5): her öğe şemadaki
   `coverage_items` öğesi biçimindedir (`kapsam_ogesi_hatalari`): kimlik deseni / teknik ailesi,
   gereksinimdeki AC, mevcut özetteki (kayıt özeti + güncel setin birleşik özeti) ve listedeki
   kimliklerle çakışmama. İhlal → 422 `yeni_kapsam_ogeleri[i].alan: mesaj`. Öğeler kayıtla aynı
   işlemde güncel üretimin `case_uretim.ozet.coverage_items` listesine `kaynak: "manuel"` ile
   eklenir; içerik denetimi eklenmiş özetle yapılır (case `covers` ile atıf yapabilir). Güncel
   üretimin kayıtlı özeti yoksa (IDE özetsiz üretim) öğe eklenemez (422): özetsiz üretimde kapsam
   öğesi denetimi yoktur, yalnız elle öğelerden oluşan bir özet oraya yazılsa aynı üretimin
   mevcut case'lerinin atıfları tanımsız düşerdi.
3. Gereksinimin güncel (superseded olmayan, eski PO içeriğine ait olmayan) bir case'iyle aynı
   içerik hash'i — düzeltilmiş case'in AI özgün içeriği dahil (`store_cases` ile aynı tekrar
   tanımı) — 409 `ayni_icerik`.
4. Yazım: `draft`, `kanal="manuel"`, `ai_generated=False`, `uretim_modu=None`. `uretim_no`
   güncel üretimin numarası (`guncel_uretim_no`: gereksinimin en büyük üretim numarası; case ya da
   üretim özeti), `sira_no` o üretimdeki sıradaki boş numara (`service.sonraki_sira_no`), kimlik
   `case_id(req, sira_no, uretim_no)` (metamorfik türetmeyle aynı kural). Elle case üretim satırı
   (`case_uretim`) yazmaz; yalnız K8 öğelerini mevcut satırın özetine ekler.
5. `ai_call_id` = `yardim_call_id`, yalnız çağrı bu gereksinim için bu kullanıcının başlattığı bir
   asistan yardımı (`case_manual_assist`) çağrısıysa. Aksi hâlde kayıt engellenmez, bağ yazılmaz
   (`ai_call_id=None`) ve nedeni denetim kaydına düşer: iz bağı yardımcı bilgidir, kullanıcının
   yazdığı case'i kaydetmesini engellemez; başkasının çağrısına bağlanamaz.
6. Aynı işlemde: `case.generated` olayı (`kanal: "manuel"`), `case.manual_created` denetim kaydı
   (aktör, gereksinim, hash, yardım bağı, eklenen kapsam öğesi kimlikleri) ve gereksinimin geçerli
   karar tablosu varsa oracle kontrol işi (`oracle.service.uretim_sonrasi`, `neden: "manuel"`).

Sonraki akış değişmez (K2): Test Uzmanı kabulü → Analist son onayı (onaylayan son kabul edenden
farklı olmalı; dört göz) → yayın. P8 review / P9 denetimi otomatik açılmaz; set imzası değiştiği
için mevcut review/denetim kararı bayat olur (mevcut davranış).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final

from jsonschema import Draft202012Validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from tp_core.audit import audit_on_commit, content_hash
from tp_core.events.bus import publish_tx
from tp_core.features.cases import deepen, service
from tp_core.features.cases import ozet as ozet_modulu
from tp_core.features.cases.schema import (
    AI_ETIKETI,
    MANUEL_KANAL,
    ai_etiketini_ayikla,
    content_errors,
    coverage_item_schema,
    unknown_ac_refs,
)
from tp_core.features.testveri import atif
from tp_core.features.testveri import service as testveri
from tp_core.models import (
    AiCall,
    CaseUretim,
    Requirement,
    TestCase,
    WorkflowInstance,
    case_id,
)
from tp_core.workflow.service import Principal, WorkflowError

KANAL: Final = MANUEL_KANAL
# Asistan yardımının model amacı (Ş3; `rules/prompts/case-manual.md`). Tek tanım: serileştirme
# (`yardim_ile`) ve yardım bağı bunu kullanır.
YARDIM_AMACI: Final = "case_manual_assist"
ORACLE_NEDENI: Final = "manuel"
# K8: elle eklenen kapsam öğesinin özet kaydındaki köken işareti ve istek başına üst sınır.
KAPSAM_KAYNAGI: Final = MANUEL_KANAL
MAX_YENI_KAPSAM: Final = 5
YENI_KAPSAM_ALANI: Final = "yeni_kapsam_ogeleri"
# İstemcinin gönderebileceği ama sunucunun atadığı kimlik alanları (yok sayılır).
SUNUCU_ALANLARI: Final = ("case_id", "id")
# Case üretiminin / tasarım modeli üretiminin sürdüğü gereksinim durumları.
URETIM_SURUYOR: Final = frozenset({"generating", "modeling"})
KIMLIK_ORNEKLERI: Final = (
    "EP-V1, EP-I1, BV-1, DT-R1, ST-T1, ST-X1, PW-1, UC-MF, UC-AF1, UC-EF1, EG-1, CL-1"
)


class UretimSuruyor(WorkflowError):
    """Gereksinimde süren case üretimi ya da tasarım modeli üretimi var (409)."""

    status_code = 409
    kod = deepen.URETIM_SURUYOR_KODU


class AyniIcerik(WorkflowError):
    """Gereksinimin güncel setinde aynı içerikte case var (409)."""

    status_code = 409
    kod = "ayni_icerik"


# ---------------------------------------------------------------------- yardımcılar


def guncel_uretim_no(session: Session, requirement_id: uuid.UUID) -> int:
    """Elle case'in ekleneceği üretim (tek tanım; kayıt, `kayit_ozeti`, asistan yardımı):
    gereksinimin en son üretimi (case ya da üretim özeti satırı olan en büyük numara; hiç yoksa
    1)."""
    return max(service.next_uretim_no(session, requirement_id) - 1, 1)


def kayit_ozeti(session: Session, req: Requirement) -> dict[str, Any] | None:
    """Elle kaydın içeriği doğruladığı özet: güncel üretimin denetim özeti
    (`AuditSummaries.of(guncel_uretim_no)`, `normalize_ozet` biçimi; derinleştirme üretiminde
    önceki birleşik özet + kendi özeti). None: güncel üretimin kayıtlı özeti yok (kapsam öğesi
    tanımlılığı denetlenmez). `GET case-summary` `kayit_ozeti` alanı ve asistan yardımı bunu
    kullanır."""
    return ozet_modulu.AuditSummaries(session, req).of(guncel_uretim_no(session, req.id))


def on_kosullar(session: Session, requirement_id: uuid.UUID) -> Requirement:
    """Elle kaydın (ve asistan yardımı başlatmanın) ön koşulları; gereksinimi kilitleyip döner.

    409 kodları (015 §4.4): `ajan_urunu`, `uretim_suruyor` (süren üretim ya da derinleştirme),
    `cakisma` (durum `cases_ready | done` değil ya da PO onayı bayat), `kapi_kapali` (Jira PO
    etiketi artık yok); 404 gereksinim yok."""
    req = service.get_requirement(session, requirement_id, lock=True)
    service._ajan_urunu_engeli(session, req.id)
    if req.durum in URETIM_SURUYOR:
        raise UretimSuruyor(
            "Bu gereksinimde süren bir case üretimi var; bitmesini bekleyip yeniden deneyin"
        )
    engel = service.requirement_change_reason(req)
    if engel is not None:
        raise service.RequirementChanged(engel)
    service._jira_po_etiketi_denetle(req)
    if deepen.running(session, req.id):
        raise deepen.DeepeningConflict.suruyor(
            "Bu gereksinimde süren bir derinleştirme var; bitmesini bekleyip yeniden deneyin"
        )
    return req


def _mevcut_hashler(session: Session, req: Requirement) -> set[str]:
    """Tekrar denetimi kümesi (`service.store_cases` ile aynı tanım): güncel case'lerin hash'leri
    ve düzeltilmiş case'lerin AI/IDE özgün içeriklerinin hash'leri; eski PO içeriğine ait
    case'ler hariç."""
    eski = service.old_content_case_ids(session, req)
    satirlar = [
        satir
        for satir in session.execute(
            select(TestCase.id, TestCase.icerik_hash, TestCase.icerik).where(
                TestCase.requirement_id == req.id, TestCase.durum != "superseded"
            )
        ).all()
        if satir.id not in eski
    ]
    guncel = {satir.id: satir.icerik_hash for satir in satirlar}
    # Elle case `AI-generated` taşımaz (kayıtta çıkarılır): AI case'iyle yalnız bu etiketle ayrılan
    # içerik yine tekrardır.
    ayiklanmis = {
        content_hash(ai_etiketini_ayikla(satir.icerik))
        for satir in satirlar
        if isinstance(satir.icerik, Mapping)
    }
    return set(guncel.values()) | ayiklanmis | service._original_content_hashes(session, guncel)


def _tekrar_hashleri(icerik: Mapping[str, Any]) -> set[str]:
    """Elle case içeriğinin tekrar denetiminde aranan hash'leri: kendisi ve (düzeltilmiş AI case'in
    özgün içeriğiyle karşılaştırma için) `AI-generated` başa eklenmiş hâli."""
    etiketler = [t for t in icerik.get("tags") or [] if isinstance(t, str)]
    return {content_hash(icerik), content_hash({**icerik, "tags": [AI_ETIKETI, *etiketler]})}


def yardim_cagrisi_engeli(
    session: Session, req: Requirement, user: Principal, call_id: uuid.UUID
) -> str | None:
    """`yardim_call_id` bu case'e bağlanamıyorsa nedeni (None = bağlanır).

    Bağlanır: çağrı var, amacı `case_manual_assist`, iş akışı bu gereksinime ait ve işi bu
    kullanıcı başlatmış (`workflow_instance.baslatan`)."""
    satir = session.execute(
        select(AiCall.amac, WorkflowInstance.nesne_id, WorkflowInstance.baslatan)
        .outerjoin(WorkflowInstance, WorkflowInstance.id == AiCall.workflow_id)
        .where(AiCall.id == call_id)
    ).first()
    if satir is None:
        return "yardım çağrısı bulunamadı"
    if satir.amac != YARDIM_AMACI:
        return f"çağrı elle case yardımı değil (amaç: {satir.amac})"
    if satir.nesne_id != req.id:
        return "yardım çağrısı başka bir gereksinime ait"
    if satir.baslatan != user.kullanici_adi:
        return "yardım çağrısı başka bir kullanıcıya ait"
    return None


def _katalog_esle(session: Session, icerik: Mapping[str, Any]) -> dict[str, Any]:
    """Katalogdaki düz test verisi değerlerini `{veri:anahtar}` atfına çevirir (013 K9/K18;
    `service.store_cases` ve IDE kanalıyla aynı eşleme, `testveri.case_esle`). Gizli değerler
    `test_verisi_kurallari`'nda zaten atfa çevrilmiştir.

    Silme yarışı (`store_cases` ile aynı, review B11): eşlemenin eklediği anahtarların katalog
    satırları bu işlemde `FOR SHARE` ile kilitlenir; biri bu arada silinmişse eşleme yapılmaz,
    içerik eşlenmemiş (yalnız gizli değerleri atıflı) hâliyle kalır."""
    esli = testveri.case_esle(session, icerik)
    if esli == dict(icerik):
        return esli
    eklenen = set(atif.case_tum_atiflari(esli)) - set(atif.case_tum_atiflari(icerik))
    if eklenen - testveri.kilitli_anahtarlar(session, eklenen):
        return dict(icerik)
    return esli


# ---------------------------------------------------------------------- K8: yeni kapsam öğeleri


def mevcut_kapsam_kimlikleri(
    session: Session, req: Requirement, ozet: Mapping[str, Any] | None
) -> set[str]:
    """Yeni öğenin çakışamayacağı kimlikler: kayıt özetindeki ve güncel setin birleşik özetindeki
    (kapsam matrisinin kullandığı) kapsam öğeleri."""
    birlesik = ozet_modulu.merged_summary(session, req, ozet_modulu.current_cases(session, req))
    return {
        str(o.get("id"))
        for kaynak in (ozet or {}, birlesik)
        for o in kaynak.get("coverage_items") or []
        if isinstance(o, Mapping) and o.get("id") is not None
    }


def kapsam_ogesi_hatalari(
    ogeler: Any, mevcut_kimlikler: Iterable[str], kabul_kriterleri: Sequence[Any]
) -> list[str]:
    """`yeni_kapsam_ogeleri` denetimi (boş = geçerli); satır `yeni_kapsam_ogeleri[i].alan: mesaj`.

    Liste (en çok `MAX_YENI_KAPSAM`), her öğe `coverage_items` öğesi şeması (kimlik deseni = teknik
    ailesi), `ac_ref` gereksinimde, kimlik mevcut özetle ve listedeki öncekilerle çakışmaz."""
    if not isinstance(ogeler, list):
        return [f"{YENI_KAPSAM_ALANI}: liste olmalı"]
    if len(ogeler) > MAX_YENI_KAPSAM:
        return [f"{YENI_KAPSAM_ALANI}: en çok {MAX_YENI_KAPSAM} öğe eklenebilir ({len(ogeler)})"]
    dogrulayici = Draft202012Validator(coverage_item_schema())
    gorulen = set(mevcut_kimlikler)
    hatalar: list[str] = []
    for i, oge in enumerate(ogeler):
        on = f"{YENI_KAPSAM_ALANI}[{i}]"
        sema = sorted(dogrulayici.iter_errors(oge), key=lambda e: [str(p) for p in e.absolute_path])
        for h in sema:
            yol = ".".join(str(p) for p in h.absolute_path)
            mesaj = h.message
            if yol == "id" and h.validator == "pattern":
                mesaj = f"geçersiz kimlik deseni ya da teknik ailesi ({KIMLIK_ORNEKLERI})"
            hatalar.append(f"{on}.{yol}: {mesaj}" if yol else f"{on}: {mesaj}")
        if sema:
            continue
        kimlik = str(oge["id"])
        if kimlik in gorulen:
            hatalar.append(f"{on}.id: mevcut kapsam öğesiyle çakışıyor: {kimlik}")
        gorulen.add(kimlik)
        ac = oge.get("ac_ref")
        if ac and unknown_ac_refs({"acceptance_criteria_refs": [ac]}, kabul_kriterleri):
            hatalar.append(f"{on}.ac_ref: gereksinimde olmayan kabul kriteri: {ac}")
    return hatalar


def _ozete_ekle(
    session: Session, req: Requirement, uretim_no: int, eklenecek: Sequence[Mapping[str, Any]]
) -> None:
    """Öğeleri güncel üretimin kendi özetine ekler (satır kilitli; aynı işlem)."""
    satir = session.scalars(
        select(CaseUretim)
        .where(CaseUretim.requirement_id == req.id, CaseUretim.uretim_no == uretim_no)
        .with_for_update()
    ).one()
    ozet = dict(satir.ozet or {})
    ozet["coverage_items"] = [*(ozet.get("coverage_items") or []), *map(dict, eklenecek)]
    satir.ozet = ozet  # yeni nesne: JSON sütunu değişikliği izlenir


# ---------------------------------------------------------------------- oluşturma


def create_manual(
    session: Session,
    requirement_id: uuid.UUID,
    icerik: Any,
    user: Principal,
    *,
    yardim_call_id: uuid.UUID | None = None,
    yeni_kapsam_ogeleri: Any = None,
) -> TestCase:
    """`POST /requirements/{id}/cases`: Test Uzmanının elle yazdığı case'i taslak olarak ekler.

    İzin (`case.create`) API'dedir. Kurallar modül belgesindedir."""
    if not isinstance(icerik, Mapping):
        raise service.InvalidCaseContent("Case içeriği bir nesne olmalı", ["icerik: nesne değil"])
    icerik = ai_etiketini_ayikla({k: v for k, v in icerik.items() if k not in SUNUCU_ALANLARI})

    req = on_kosullar(session, requirement_id)
    uretim_no = guncel_uretim_no(session, req.id)
    sira = service.sonraki_sira_no(session, req.id, uretim_no)
    cid = case_id(req, sira, uretim_no)
    ozet = ozet_modulu.AuditSummaries(session, req).of(uretim_no)  # = kayit_ozeti

    eklenecek: list[dict[str, Any]] = []
    if yeni_kapsam_ogeleri:
        if ozet is None:
            raise service.InvalidCaseContent(
                "Güncel üretimin kayıtlı özeti yok; yeni kapsam öğesi eklenemez",
                [
                    f"{YENI_KAPSAM_ALANI}: güncel üretimin kayıtlı özeti yok (özetsiz IDE "
                    "üretimi); öğe eklenemez, case kapsam öğesi denetimi olmadan kaydedilebilir"
                ],
            )
        hatalar = kapsam_ogesi_hatalari(
            yeni_kapsam_ogeleri,
            mevcut_kapsam_kimlikleri(session, req, ozet),
            req.kabul_kriterleri,
        )
        if hatalar:
            raise service.InvalidCaseContent("Yeni kapsam öğeleri geçersiz; kaydedilmedi", hatalar)
        eklenecek = [{**oge, "kaynak": KAPSAM_KAYNAGI} for oge in yeni_kapsam_ogeleri]
        ozet = ozet_modulu.overlay(ozet, {"coverage_items": eklenecek})

    hatalar = content_errors(icerik, req.kabul_kriterleri, ozet=ozet, manuel=True)
    if hatalar:
        raise service.InvalidCaseContent(
            "Case şemaya uymuyor ya da gereksinimle / üretim özetiyle tutarsız; kaydedilmedi",
            hatalar,
        )
    icerik, donusen = service.test_verisi_kurallari(session, icerik, user.kullanici_adi, str(cid))
    esli = _katalog_esle(session, icerik)
    h = content_hash(esli)
    # Tekrar denetimi eşlenmiş içerikle (AI case'i eşlenerek saklanır) + eşlenmemiş hâliyle
    # (katalogdan önce yazılmış case; `store_cases` ile aynı).
    if (_tekrar_hashleri(esli) | _tekrar_hashleri(icerik)) & _mevcut_hashler(session, req):
        raise AyniIcerik("Gereksinimde aynı içerikte bir case zaten var")
    icerik = esli

    yardim: uuid.UUID | None = None
    yardim_engeli: str | None = None
    if yardim_call_id is not None:
        yardim_engeli = yardim_cagrisi_engeli(session, req, user, yardim_call_id)
        yardim = yardim_call_id if yardim_engeli is None else None

    if eklenecek:
        _ozete_ekle(session, req, uretim_no, eklenecek)
    tc = TestCase(
        id=cid,
        requirement_id=req.id,
        sira_no=sira,
        uretim_no=uretim_no,
        kanal=KANAL,
        icerik=icerik,
        icerik_hash=h,
        ai_generated=False,
        ai_call_id=yardim,
        uretim_modu=None,
    )
    session.add(tc)
    session.flush()

    baslik = service._baslik_gorunumu(session)
    publish_tx(
        session.connection(),
        "case.generated",
        {
            "id": tc.id,
            "requirement_id": req.id,
            "title": baslik(icerik.get("title")),
            "kanal": KANAL,
            "mode": None,
        },
    )
    from tp_core.features.oracle import service as oracle_service

    is_id = oracle_service.uretim_sonrasi(session, req.id, neden=ORACLE_NEDENI)
    if donusen is not None:
        # Güvenlik review K4: düz gizli değerin atfa çevrilmesi kayıtla aynı işlemde denetime
        # yazılır (409/422 ile biten kayıtta iz kalmaz).
        testveri.gizli_duzeltme_denetimi_islemde(session, user.kullanici_adi, str(cid), donusen)
    audit_on_commit(
        session,
        user.kullanici_adi,
        "case.manual_created",
        f"test_case:{tc.id}",
        {
            "requirement_id": req.id,
            "case_id": tc.id,
            "uretim_no": uretim_no,
            "sira_no": sira,
            "icerik_hash": h,
            "yardim_call_id": yardim,
            # Bağlanamayan yardım kimliği yok sayıldı: kimlik ve neden iz için yazılır.
            "yardim_reddi": (
                {"call_id": yardim_call_id, "neden": yardim_engeli} if yardim_engeli else None
            ),
            "yeni_kapsam_ogeleri": [str(o["id"]) for o in eklenecek],
            "oracle_job_id": is_id,
        },
    )
    return tc


__all__ = [
    "KANAL",
    "MAX_YENI_KAPSAM",
    "ORACLE_NEDENI",
    "YARDIM_AMACI",
    "AyniIcerik",
    "UretimSuruyor",
    "create_manual",
    "guncel_uretim_no",
    "kapsam_ogesi_hatalari",
    "kayit_ozeti",
    "mevcut_kapsam_kimlikleri",
    "on_kosullar",
    "yardim_cagrisi_engeli",
]
