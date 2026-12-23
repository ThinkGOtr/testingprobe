"""Elle test case ekleme (specs/015-manuel-case/ANALIZ.md §4.1, §4.3; K2, K3, K6, K7).

`create_manual` (Test Uzmanı, `case.create`, `POST /requirements/{id}/cases`):

1. Gereksinim kilitlenir (sıra no ayırma ve tekrar denetimi yarışını kapatır). Ön koşullar IDE
   taslağıyla (`service.submit_drafts`) aynı mantıktır: ajan ürününe bağlı gereksinimde 409
   `ajan_urunu`; süren case üretimi / tasarım modeli üretimi (`generating`, `modeling`) ya da
   derinleştirme varsa 409; gereksinim `cases_ready | done` (K6: yayınlanmış gereksinime de ek case
   açılır, onaylanınca ayrı yayınlanır) ve PO onayı güncel içerikte olmalı (409); Jira etiketiyle
   verilmiş PO onayı şu an da geçerli olmalı.
2. İçerik tam v3 case'tir; istemcinin gönderdiği `case_id` / `id` yok sayılır (kimliği sunucu
   atar). `tags`'teki `AI-generated` etiketi sessizce çıkarılır (elle case AI çıktısı değildir;
   kaynağı `kanal="manuel"` söyler, Jira'da `tp-mod-manuel`). Denetim
   `content_errors(manuel=True)` (şemanın `AI-generated` zorunluluğu elle case'e uygulanmaz):
   şema (en az bir AC atfı zorunlu — K7), gereksinimde olmayan AC atfı ve tutarlılık.
   Tutarlılık özeti, case'in sonraki kararlarında (kabul, son onay, kart
   uyarıları) denetlendiği özetle AYNIDIR: case'in eklendiği üretimin denetim özeti
   (`ozet.AuditSummaries.of`; derinleştirme üretiminde önceki birleşik özet + kendi özeti). Böylece
   kaydedilen case, eklendiği sette "tanımsız atıf" yüzünden kabul edilemez hâle düşmez.
   Test verisi kuralları düzeltme (`decide` edit) ile aynıdır: katalogda olmayan `{veri:…}` atfı,
   maskeli değer ve atfa çevrilemeyen düz gizli değer reddedilir; düz yazılmış gizli değer
   kaydedilmeden atfa çevrilir (fren + ayrı denetim kaydı). İhlal → 422 (`hatalar`).
3. Gereksinimin güncel (superseded olmayan, eski PO içeriğine ait olmayan) bir case'iyle aynı
   içerik hash'i — düzeltilmiş case'in AI özgün içeriği dahil (`store_cases` ile aynı tekrar
   tanımı) — 409 `ayni_icerik`.
4. Yazım: `draft`, `kanal="manuel"`, `ai_generated=False`, `uretim_modu=None`. `uretim_no`
   güncel üretimin numarası (gereksinimin en büyük üretim numarası; case ya da üretim özeti),
   `sira_no` o üretimdeki sıradaki boş numara, kimlik `case_id(req, sira_no, uretim_no)`
   (metamorfik türetmeyle aynı kural). Elle case üretim satırı (`case_uretim`) yazmaz.
5. `ai_call_id` = `yardim_call_id`, yalnız çağrı bu gereksinim için bu kullanıcının başlattığı bir
   asistan yardımı (`case_manual_assist`) çağrısıysa. Aksi hâlde kayıt engellenmez, bağ yazılmaz
   (`ai_call_id=None`) ve nedeni denetim kaydına düşer: iz bağı yardımcı bilgidir, kullanıcının
   yazdığı case'i kaydetmesini engellemez; başkasının çağrısına bağlanamaz.
6. Aynı işlemde: `case.generated` olayı (`kanal: "manuel"`), `case.manual_created` denetim kaydı
   (aktör, gereksinim, hash, yardım bağı) ve gereksinimin geçerli karar tablosu varsa oracle kontrol
   işi (`oracle.check_requirement`, `neden: "manuel"`).

Sonraki akış değişmez (K2): Test Uzmanı kabulü → Analist son onayı (onaylayan son kabul edenden
farklı olmalı; dört göz) → yayın. P8 review / P9 denetimi otomatik açılmaz; set imzası değiştiği
için mevcut review/denetim kararı bayat olur (mevcut davranış).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy import func, select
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
)
from tp_core.features.testveri import atif
from tp_core.features.testveri import service as testveri
from tp_core.models import AiCall, Requirement, TestCase, WorkflowInstance, case_id
from tp_core.workflow.service import Principal, WorkflowError

KANAL: Final = MANUEL_KANAL
# Asistan yardımının model amacı (Ş3; `rules/prompts/case-manual.md`).
YARDIM_AMACI: Final = "case_manual_assist"
ORACLE_NEDENI: Final = "manuel"
# İstemcinin gönderebileceği ama sunucunun atadığı kimlik alanları (yok sayılır).
SUNUCU_ALANLARI: Final = ("case_id", "id")
# Case üretiminin / tasarım modeli üretiminin sürdüğü gereksinim durumları.
URETIM_SURUYOR: Final = frozenset({"generating", "modeling"})


class UretimSuruyor(WorkflowError):
    """Gereksinimde süren case üretimi ya da tasarım modeli üretimi var (409)."""

    status_code = 409
    kod = "uretim_suruyor"


class AyniIcerik(WorkflowError):
    """Gereksinimin güncel setinde aynı içerikte case var (409)."""

    status_code = 409
    kod = "ayni_icerik"


# ---------------------------------------------------------------------- yardımcılar


def guncel_uretim_no(session: Session, requirement_id: uuid.UUID) -> int:
    """Elle case'in ekleneceği üretim: gereksinimin en son üretimi (case ya da üretim özeti
    satırı olan en büyük numara; hiç yoksa 1)."""
    return max(service.next_uretim_no(session, requirement_id) - 1, 1)


def _sonraki_sira(session: Session, requirement_id: uuid.UUID, uretim_no: int) -> int:
    son = session.scalar(
        select(func.max(TestCase.sira_no)).where(
            TestCase.requirement_id == requirement_id, TestCase.uretim_no == uretim_no
        )
    )
    return int(son or 0) + 1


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


def _icerik_denetimi(
    session: Session,
    req: Requirement,
    icerik: dict[str, Any],
    ozet: Mapping[str, Any] | None,
    user: Principal,
    cid: uuid.UUID,
) -> dict[str, Any]:
    """Şema + AC + tutarlılık + test verisi kuralları; geçerse kaydedilecek içerik (düz gizli
    değerler atfa çevrilmiş). İhlal → `InvalidCaseContent` (422)."""
    hatalar = content_errors(icerik, req.kabul_kriterleri, ozet=ozet, manuel=True)
    if hatalar:
        raise service.InvalidCaseContent(
            "Case şemaya uymuyor ya da gereksinimle / üretim özetiyle tutarsız; kaydedilmedi",
            hatalar,
        )
    bilinmeyen_veri = atif.bilinmeyen_atiflar(icerik, testveri.anahtarlar(session))
    if bilinmeyen_veri:
        raise service.InvalidCaseContent(
            "Katalogda olmayan test verisi anahtarı",
            ["test_data: katalogda olmayan anahtar: " + ", ".join(bilinmeyen_veri)],
        )
    if atif.maske_iceriyor_mu(icerik):
        raise service.InvalidCaseContent(
            service.MASKELI_DUZELTME_METNI, [service.MASKELI_DUZELTME_METNI]
        )
    # Gizli değer işlemleri düzeltmeyle aynı (review tur 4): aktör başına fren her kayıtta sınanır;
    # düz yazılmış gizli değer kaydedilmeden atfa çevrilir, çevrilemeyen reddedilir. İkisi de ayrı
    # işlemde denetime yazılır (`testveri.gizli_duzeltme`).
    testveri.cakisma_freni(session, user.kullanici_adi)
    esli = atif.case_gizli_esle(icerik, testveri.gizli_eslemi(session))
    kalan = atif.gizli_kalan(esli, testveri.gizli_degerler(session))
    if kalan or esli != icerik:
        testveri.gizli_duzeltme_denetimi(
            user.kullanici_adi, str(cid), atif.donusen_anahtarlar(icerik, esli)
        )
    if kalan:
        raise service.InvalidCaseContent(
            service.DUZ_GIZLI_DUZELTME_METNI, [service.DUZ_GIZLI_DUZELTME_METNI]
        )
    return dict(esli)


def _oracle_isi(session: Session, requirement_id: uuid.UUID) -> uuid.UUID | None:
    """Gereksinimin geçerli karar tablosu varsa kontrol işi (`neden: "manuel"`); yoksa iş açılmaz
    (`oracle.service.uretim_sonrasi` ile aynı kural)."""
    from tp_core.features.oracle import service as oracle_service
    from tp_core.features.oracle.tablolar import gecerli_tablolar

    if not gecerli_tablolar(session, requirement_id):
        return None
    return oracle_service.gereksinim_kontrolu_kuyruga_al(session, requirement_id, ORACLE_NEDENI)


# ---------------------------------------------------------------------- oluşturma


def create_manual(
    session: Session,
    requirement_id: uuid.UUID,
    icerik: Any,
    user: Principal,
    *,
    yardim_call_id: uuid.UUID | None = None,
) -> TestCase:
    """`POST /requirements/{id}/cases`: Test Uzmanının elle yazdığı case'i taslak olarak ekler.

    İzin (`case.create`) API'dedir. Kurallar modül belgesindedir."""
    if not isinstance(icerik, Mapping):
        raise service.InvalidCaseContent("Case içeriği bir nesne olmalı", ["icerik: nesne değil"])
    icerik = ai_etiketini_ayikla({k: v for k, v in icerik.items() if k not in SUNUCU_ALANLARI})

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
        raise deepen.DeepeningConflict(
            "Bu gereksinimde süren bir derinleştirme var; bitmesini bekleyip yeniden deneyin"
        )

    uretim_no = guncel_uretim_no(session, req.id)
    sira = _sonraki_sira(session, req.id, uretim_no)
    cid = case_id(req, sira, uretim_no)
    ozet = ozet_modulu.AuditSummaries(session, req).of(uretim_no)
    icerik = _icerik_denetimi(session, req, icerik, ozet, user, cid)
    h = content_hash(icerik)
    if _tekrar_hashleri(icerik) & _mevcut_hashler(session, req):
        raise AyniIcerik("Gereksinimde aynı içerikte bir case zaten var")

    yardim: uuid.UUID | None = None
    yardim_engeli: str | None = None
    if yardim_call_id is not None:
        yardim_engeli = yardim_cagrisi_engeli(session, req, user, yardim_call_id)
        yardim = yardim_call_id if yardim_engeli is None else None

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
    is_id = _oracle_isi(session, req.id)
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
            "oracle_job_id": is_id,
        },
    )
    return tc


__all__ = [
    "KANAL",
    "ORACLE_NEDENI",
    "YARDIM_AMACI",
    "AyniIcerik",
    "UretimSuruyor",
    "create_manual",
    "guncel_uretim_no",
    "yardim_cagrisi_engeli",
]
