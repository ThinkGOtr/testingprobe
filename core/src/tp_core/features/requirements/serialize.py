"""API yanıt biçimleri (review-portal `src/api/types.ts`: Gereksinim, GereksinimDetay, Bulgu)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, literal, select
from sqlalchemy.orm import Session

from tp_core.features.requirements import baseline, guard_girdi, services
from tp_core.features.requirements.content import (
    AC_MISSING_UYARISI,
    _hedef_sirasi,
    ac_items,
    changed_targets,
    hedef_ad,
    injection_warnings,
)
from tp_core.features.requirements.flow import (
    active_reviews,
    bug_draft_for,
    counts_for,
    cycle_start,
    last_failure,
    po_request_status,
    question_refs,
    questions_resolved_by_findings,
    settings,
    untrusted_check,
)
from tp_core.models import AppUser, BugDraft, ConsistencyFinding, Requirement
from tp_core.models.requirements_feature import (
    ConsistencyFindingEk,
    RequirementAkis,
    RequirementKontrol,
    RequirementReviewEk,
)
from tp_core.workflow.service import content_hash_of

PO_ONAYLI = ("po_approved", "modeling", "model_ready", "generating", "cases_ready", "done")


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def po_status(req: Requirement) -> dict[str, Any]:
    kanal = "jira" if req.kaynak == "jira" else "portal"
    if req.durum in PO_ONAYLI and req.po_onaylayan:
        durum = "approved"
    elif (
        req.durum == "failed"
        and req.po_onaylayan
        and req.onaylanan_hash is not None
        and req.onaylanan_hash == content_hash_of(req)
    ):
        # Case üretimi hata ile bittiyse PO onayı hâlâ güncel içeriğe bağlıdır (portal "yeniden
        # dene"de onaylayanı gösterir). İçerik değiştiyse onay bayat sayılır ve gösterilmez.
        durum = "approved"
    elif req.durum == "pending_po":
        durum = "pending"
    else:
        durum = "not_requested"
    return {
        "durum": durum,
        "onaylayan": req.po_onaylayan if durum == "approved" else None,
        "zaman": _iso(req.po_onay_zamani) if durum == "approved" else None,
        "kanal": kanal,
        # PO'nun onayladığı içerik hash'i (portal: içerik onaydan sonra değişti mi?).
        "onaylanan_hash": req.onaylanan_hash if durum == "approved" else None,
    }


def requirement_summary(req: Requirement, sayaclar: dict[str, int]) -> dict[str, Any]:
    return {
        "id": str(req.id),
        "kaynak": req.kaynak,
        "jira_key": req.jira_key,
        "baslik": req.baslik,
        "aciklama": req.aciklama,
        "kabul_kriterleri": ac_items(req.kabul_kriterleri),
        "ac_missing": req.ac_missing,
        "durum": req.durum,
        # Jira durum tetiğinin story'yi son gördüğü durum (013 §3.4; null = tetik durumunda
        # değil ya da hiç görmedi). Portal demo ipucu "zaten durumda" dalı bunu okur.
        "jira_durumu": req.jira_durumu,
        "cekim_zamani": _iso(req.cekim_zamani or req.olusturma),
        "po": po_status(req),
        "sayaclar": sayaclar,
    }


# --------------------------------------------------------------- durum modeli (UX IA-03)
# Gereksinimin "sıradaki adımı ve kimi bekliyor" bilgisi (assistant/tools/probe.py
# REQUIREMENT_KAPILARI ile aynı görev dağılımı; specs/012-rol-yetki §3). `rol` None = sistem işi.
SIRADAKI: dict[str, tuple[int, str, str | None]] = {
    "new": (2, "Ön inceleme", "analyst"),
    "in_review": (2, "Ön inceleme sürüyor", None),
    "findings_open": (2, "Bulgu kararları", "analyst"),
    "doc_final": (3, "PO onayına gönder", "analyst"),
    "pending_po": (3, "PO teyidi", "po"),
    "po_approved": (4, "Case üretimi", "tester"),
    "modeling": (4, "Tasarım modeli üretiliyor", None),
    "model_ready": (4, "Tasarım modeli kararı", "tester"),
    "generating": (4, "Case üretimi sürüyor", None),
    "cases_ready": (4, "Case kararı ve yayın", "tester"),
    "done": (5, "Kod üretimi", "engineer"),
    "failed": (2, "Başarısız işi yeniden dene", "analyst"),
}
_HATA_ADIMI = {"cases.generate": 4, "model.generate": 4}


def _case_kararlari_tamam(s: Session, req: Requirement) -> bool:
    """B30: güncel sürümün (önceki içerik case'leri hariç) karar bekleyen case'i (taslak / Analist
    onayı bekleyen `ready`) yok ve en az bir case onaylı/yayınlı mı."""
    from tp_core.features.cases.service import old_content_case_ids
    from tp_core.models import TestCase

    eski = old_content_case_ids(s, req)
    bekleyen = onayli = 0
    for cid, durum in s.execute(
        select(TestCase.id, TestCase.durum).where(
            TestCase.requirement_id == req.id, TestCase.durum != "superseded"
        )
    ):
        if cid in eski:
            continue
        bekleyen += durum in ("draft", "ready")
        onayli += durum in ("approved", "published")
    return bekleyen == 0 and onayli > 0


def siradaki_adim(
    req: Requirement, son_hata_job: str | None = None, s: Session | None = None
) -> dict[str, Any]:
    """`{adim_no, ad, rol, rol_etiketi}` — akışta sıradaki adım ve kimi bekliyor.

    B30 (tur 3): `cases_ready`'de tüm güncel case'lerin kararı verildiyse (oturum verilirse
    bakılır) "Case kararı ve yayın" denmez: Jira story'sinde sıradaki iş yayındır (adım 4 "Test
    case"in son işi; gereksinim yayınla `done`/adım 5 olur), serbest metinde yayın yoktur, sıradaki
    iş kod üretimidir (adım 5).
    """
    from tp_core.auth.yetki import ROL_ETIKETLERI

    adim, ad, rol = SIRADAKI.get(req.durum, (1, "Ön inceleme", "analyst"))
    if req.durum == "new" and req.ac_missing:
        ad = "Kabul kriteri eksik · PO'ya sor"
    if req.durum == "cases_ready" and s is not None and _case_kararlari_tamam(s, req):
        if req.kaynak == "free_text":
            adim, ad, rol = 5, "Kod üretimi", "engineer"
        else:
            ad = "Case yayını"
    if req.durum == "failed" and son_hata_job in _HATA_ADIMI:
        adim = _HATA_ADIMI[son_hata_job]
    return {
        "adim_no": adim,
        "ad": ad,
        "rol": rol,
        "rol_etiketi": ROL_ETIKETLERI.get(rol, rol) if rol else "Sistem (otomatik)",
    }


def tur_ve_onceki(
    s: Session, reqs: Sequence[Requirement], sayac: dict[uuid.UUID, dict[str, int]]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Gereksinim başına `{tur, onceki_tur}`; `sayac` güncel sürüme indirgenir (yerinde).

    Tur: PO'nun onayladığı farklı içerik sayısı; güncel içerik henüz onaylı değilse +1 (ilk tur
    = 1). Önceki tur ürünleri: güncel PO onaylı içerikten farklı içerik için üretilmiş case'ler
    (`cases.service.old_content_case_ids`; yayınlanmış case, toplam ve birleşmiş PR'lı script).
    Bu case'ler `case_toplam`/`case_onayli` sayaçlarından çıkarılır: liste güncel sürümü sayar.
    """
    from tp_core.features.cases.service import _po_onaylari, old_content_case_ids
    from tp_core.models import Script, ScriptTestCase, TestCase

    out: dict[uuid.UUID, dict[str, Any]] = {}
    for r in reqs:
        hashler: list[str] = []
        for _z, h in _po_onaylari(s, r.id):
            if h and (not hashler or hashler[-1] != h):
                hashler.append(h)
        tur = len(hashler)
        if not (r.onaylanan_hash and hashler and r.onaylanan_hash == hashler[-1]):
            tur += 1
        eski = old_content_case_ids(s, r)
        onceki: dict[str, Any] | None = None
        if eski:
            yayinda = onayli = 0
            for (durum,) in s.execute(select(TestCase.durum).where(TestCase.id.in_(eski))):
                if durum == "published":
                    yayinda += 1
                if durum in ("approved", "published"):
                    onayli += 1
            pr = int(
                s.scalar(
                    select(func.count(func.distinct(Script.id)))
                    .join(ScriptTestCase, ScriptTestCase.script_id == Script.id)
                    .where(ScriptTestCase.test_case_id.in_(eski), Script.durum == "merged")
                )
                or 0
            )
            onceki = {
                "case_toplam": len(eski),
                "case_onayli": onayli,
                "case_yayinda": yayinda,
                "pr_birlesen": pr,
            }
            c = sayac.get(r.id)
            if c is not None:
                c["case_toplam"] = max(0, c["case_toplam"] - len(eski))
                c["case_onayli"] = max(0, c["case_onayli"] - onayli)
        out[r.id] = {"tur": max(1, tur), "onceki_tur": onceki}
    return out


def list_requirements(s: Session, rol: str | None = None) -> list[dict[str, Any]]:
    reqs = list(
        s.scalars(
            select(Requirement).order_by(
                Requirement.jira_key.is_(None), Requirement.jira_key, Requirement.olusturma
            )
        )
    )
    sayac = counts_for(s, [r.id for r in reqs])
    bazlar = baseline.baselines_for(s, [r.id for r in reqs])
    akislar = _otomatik_akislar(s, reqs)
    turlar = tur_ve_onceki(s, reqs, sayac)
    guardlar = guard_girdi.guard_gorunumleri(s, reqs, rol)
    return [
        {
            **requirement_summary(r, sayac[r.id]),
            **turlar[r.id],
            "siradaki": siradaki_adim(r, _son_hata_isi(s, r), s),
            "baseline": bazlar[r.id],
            "otomatik_akis": akislar[r.id],
            # AP Guard (v4.1 §5.4): rozet ve sıradaki adım bu alandan türer (yeni durum yok).
            "guard": guardlar.get(r.id),
        }
        for r in reqs
    ]


def _son_hata_isi(s: Session, req: Requirement) -> str | None:
    if req.durum != "failed":
        return None
    h = last_failure(s, req)
    return (h or {}).get("job_tur")


def _otomatik_akislar(s: Session, reqs: list[Requirement]) -> dict[uuid.UUID, Any]:
    """Jira durum tetiği rozeti (specs/013 K15): `{tetik_zamani, durum: suruyor|durdu|tamam,
    neden}` ya da null (elle akış). Kurallar `otomasyon.jira_tetik.otomatik_akis_hepsi`'nde."""
    from tp_core.features.otomasyon import jira_tetik

    return jira_tetik.otomatik_akis_hepsi(s, reqs)


_SORU_ETIKETI = re.compile(r"(?<![\w])Q(\d{1,2})\s*[:.)\-–]\s*", re.IGNORECASE)


def map_po_answers(
    sorular: Sequence[dict[str, Any]],
    cevaplar: Sequence[dict[str, Any]],
    inceleme: str | None = None,
) -> dict[str, str]:
    """PO yorumlarındaki ``Qn: …`` bölümlerini soru kimliklerine eşler (deterministik).

    Bir yorumda ``Q1: … Q2: …`` gibi birden çok bölüm olabilir; aynı soruya birden çok yorum
    cevap verdiyse sırayla birleştirilir. Etiketsiz yorum hiçbir soruya eşlenmez (portal onu
    "PO cevapları" altında bütün olarak gösterir). Metin güvenilmeyen içeriktir; düz metindir.
    """
    gecerli = {str(q.get("id") or "").upper() for q in sorular}
    out: dict[str, list[str]] = {}
    for c in cevaplar:
        if c.get("kanal") == "portal":
            # Portal kaydı (B2) soruyu yapısal alanda taşır; metin bölünmez ("Q3:" içerse de) ve
            # yalnız yazıldığı incelemeye aittir (`inceleme` verildiyse).
            qid = str(c.get("soru") or "").upper()
            cevap = str(c.get("cevap") or "").strip()
            ayni_inceleme = inceleme is None or c.get("inceleme") in (None, inceleme)
            if qid in gecerli and ayni_inceleme and cevap:
                out.setdefault(qid, []).append(cevap)
            continue
        metin = str(c.get("metin") or "")
        eslesmeler = list(_SORU_ETIKETI.finditer(metin))
        for i, m in enumerate(eslesmeler):
            qid = f"Q{int(m.group(1))}"
            if qid not in gecerli:
                continue
            son = eslesmeler[i + 1].start() if i + 1 < len(eslesmeler) else len(metin)
            parca = metin[m.end() : son].strip()
            if parca:
                out.setdefault(qid, []).append(parca)
    return {k: " / ".join(v) for k, v in out.items()}


def _on_inceleme(s: Session, req: Requirement) -> dict[str, Any] | None:
    aktif = active_reviews(s, req.id)
    if not aktif:
        return None
    rr = aktif[-1]
    ek = s.get(RequirementReviewEk, rr.id)
    cevaplar = map_po_answers(rr.sorular, req.po_cevaplari or [], str(rr.id))
    degisen = (
        changed_targets(ek.aciklama, ek.kabul_kriterleri, req.aciklama, req.kabul_kriterleri)
        if ek is not None
        else set()
    )
    cozulen = questions_resolved_by_findings(s, req.id, list(rr.sorular))
    return {
        "id": str(rr.id),
        "verdict": rr.verdict,
        "questions": [
            {
                **q,
                "cevap": cevaplar.get(str(q.get("id") or "").upper()),
                # Soru ön incelemeden sonra doküman düzeltmesiyle değişen bir AC'ye ait mi?
                "duzeltmeyle_degisti": bool(question_refs(q) & degisen),
                # Tutarlılık bulgusunun insan kararıyla (fix_doc / accept_difference) kapandıysa
                # açıklama ("doküman düzeltmesiyle cevaplandı: F2 (tur 1)"); PO'ya sorulmaz.
                "kararla_cozuldu": cozulen.get(str(q.get("id") or "")),
            }
            for q in rr.sorular
        ],
        "jira_comment_id": rr.jira_comment_id,
        # Mod bilinmiyorsa null: hiçbir koşulda "live" varsayılmaz (REPLAY kuralı).
        "mode": rr.uretim_modu or None,
        # Modelin özeti (şüpheli içerik bildirimi dahil; ör. TPD-3'teki talimat). Karar dayanağı
        # değildir; deterministik uyarı `uyarilar`'dadır.
        "ozet": (ek.ozet or None) if ek is not None else None,
        # B11: özet özgün metne göredir; sonradan düzeltmeyle değişen maddeler (portal etiketi).
        "ozet_sonra_degisen": [hedef_ad(h) for h in sorted(degisen, key=_hedef_sirasi)],
        "zaman": _iso(rr.olusturma),
        "durum": rr.durum,
    }


def _dongu_kosulu(s: Session, req_id: uuid.UUID) -> Any:
    """Varsayılan görünümün kapsamı: güncel inceleme döngüsünün bulguları (`cycle_start`).

    Döngü yoksa (ör. içerik değişip gereksinim `new`'e döndü) hiçbir bulgu güncel değildir.
    """
    bas = cycle_start(s, req_id)
    if bas is None:
        # `false()` değil: SQLAlchemy `x AND false` ifadesini `false`'a indirger ve ORM proje
        # ölçütü (`project_id = …`) metinden düşer; bağlı parametre indirgenmez (sonuç aynı: boş).
        return literal(False)
    return ConsistencyFinding.olusturma >= bas


def finding_counts(s: Session, req_id: uuid.UUID, *, tumu: bool = False) -> dict[str, int]:
    """Bulgu sayaçları; varsayılan olarak `findings_for` ile aynı kapsam (güncel döngü)."""
    q = select(ConsistencyFinding.kanit_dogrulandi, ConsistencyFinding.durum, func.count()).where(
        ConsistencyFinding.requirement_id == req_id
    )
    if not tumu:
        q = q.where(_dongu_kosulu(s, req_id))
        # Varsayılan listeyle aynı: bayat (devralmayan) bulgular sayılmaz.
        q = q.where(
            (ConsistencyFinding.durum != "stale") | ConsistencyFinding.id.in_(_devralanlar())
        )
    rows = s.execute(
        q.group_by(ConsistencyFinding.kanit_dogrulandi, ConsistencyFinding.durum)
    ).all()
    out = {"dogrulanan": 0, "elenen": 0, "acik": 0}
    for dogrulandi, durum, n in rows:
        if dogrulandi:
            out["dogrulanan"] += n
            if durum in ("open", "decided"):
                out["acik"] += n
        else:
            out["elenen"] += n
    return out


# Jira Cloud accountId ("712020:uuid" ya da 24 haneli onaltılık eski kimlik); e-posta ya da
# kullanıcı adı değil.
JIRA_HESAP_KIMLIGI = re.compile(r"^(\d+:[0-9a-f-]{8,}|[0-9a-f]{24})$", re.IGNORECASE)


def po_onaylayan_adi(pid: str | None, kimlik: str, s: Session | None = None) -> str | None:
    """Jira accountId → görünen ad (yalnız gösterim; `jira_kisi_adi` önbelleği); yoksa None."""
    from tp_core.features.ayarlar.api import kisi_adlari

    try:
        return kisi_adlari(pid or "", [kimlik], s).get(kimlik)
    except Exception:  # gösterim yardımcısı: ayrıntı ekranını asla düşürmez
        return None


def requirement_detail(s: Session, req: Requirement, rol: str | None = None) -> dict[str, Any]:
    sayaclar = counts_for(s, [req.id])
    turlar = tur_ve_onceki(s, [req], sayaclar)
    out = requirement_summary(req, sayaclar[req.id])
    out.update(turlar[req.id])
    po = out["po"]
    kimlik = po["onaylayan"] or ""
    if po["durum"] == "approved" and po["kanal"] == "jira" and JIRA_HESAP_KIMLIGI.match(kimlik):
        # Jira etiketiyle onayda `onaylayan` ham accountId'dir; ekranda Jira görünen adı gösterilir
        # (canlı duman 4 T-3; Ayarlar'daki PO onaycılarıyla aynı çözücü ve önbellek). Çözülemezse
        # alan yok.
        ad = po_onaylayan_adi(req.project_id, kimlik, s)
        if ad:
            po["onaylayan_ad"] = ad
    uyarilar = injection_warnings(req.baslik, req.aciklama, *req.kabul_kriterleri)
    if req.ac_missing:
        uyarilar.insert(0, AC_MISSING_UYARISI)
    guvenilmez = untrusted_check(s, req.id) if req.durum == "findings_open" else None
    if guvenilmez is not None:
        uyarilar.append(
            f"Denetim sonucu güvenilir değil ({guvenilmez}); doküman otomatik olarak son hale "
            "alınmadı. Bulguları inceleyip belgeyi açıkça son hale alın (apply-doc-fixes) ya da "
            "yeniden denetleyin."
        )
    po_istegi = po_request_status(s, req)
    if po_istegi is not None and po_istegi["durum"] == "basarisiz":
        uyarilar.append(
            "PO'ya soru yorumu Jira'ya yazılamadı "
            f"({po_istegi['hata']}); PO sorgusu yorumu otomatik olarak yeniden dener. Yorum "
            "yazılmadan konan onay etiketi sayılmaz."
        )
    son_hata = last_failure(s, req)
    out["siradaki"] = siradaki_adim(req, (son_hata or {}).get("job_tur"), s)
    if son_hata is not None:
        uyarilar.append(f"Son işlem başarısız: {son_hata['neden']} — {son_hata['oneri']}")
    son = s.scalars(
        select(RequirementKontrol)
        .where(RequirementKontrol.requirement_id == req.id)
        .order_by(RequirementKontrol.sira.desc())
        .limit(1)
    ).first()
    akis = s.get(RequirementAkis, req.id)
    ust = settings().max_rounds
    out.update(
        {
            "icerik_hash": content_hash_of(req),
            "kaynak_hash": req.kaynak_hash,
            "on_inceleme": _on_inceleme(s, req),
            "kontrol_turu": req.kontrol_turu,
            "kontrol_turu_ust_sinir": ust,
            "insan_karari_gerekli": req.durum == "findings_open"
            and (req.kontrol_turu >= ust or guvenilmez is not None),
            "denetim_guvenilmez": guvenilmez,
            "jira_url": services.jira_url(req.jira_key),
            "uyarilar": uyarilar,
            "bulgu_sayaclari": finding_counts(s, req.id),
            "son_kontrol": None
            if son is None
            else {
                "id": str(son.id),
                "sira": son.sira,
                "tur": son.tur,
                "head_sha": son.head_sha,
                "mode": son.uretim_modu,
                "bulgu": son.bulgu_toplam,
                "dogrulanan": son.dogrulanan,
                "elenen": son.elenen,
                "zaman": _iso(son.olusturma),
            },
            "son_hal_hash": akis.son_hal_hash if akis is not None else None,
            # `failed` iken son hatanın nedeni + Türkçe öneri (yoksa null).
            "son_hata": son_hata,
            # Jira yolunda son haldeki PO soru yorumu: yazildi | bekliyor | basarisiz (yoksa null).
            "po_istegi": po_istegi,
            "po_cevaplari": req.po_cevaplari or [],
            # Story başına manuel baz değer: {deger_s, kaynak: olcum|varsayilan|null, giren,
            # zaman, not, …}; kaynak null = ölçülmedi (sayı yok, uydurulmaz).
            "baseline": baseline.baseline_for(s, req.id),
            # Jira durum tetiğiyle akışa alındıysa rozet (bkz. `_otomatik_akislar`), yoksa null.
            "otomatik_akis": _otomatik_akislar(s, [req])[req.id],
            "guard": guard_girdi.guard_gorunumleri(s, [req], rol).get(req.id),
            # Proje düzeyi AP durumu: yok | onay_bekleniyor | acik | kapali (duman E-1).
            "ap_durumu": guard_girdi.ap_durumu(),
        }
    )
    return out


def finding_label(bulgu_no: str | None, f: ConsistencyFinding) -> str:
    no = bulgu_no or str(f.id)[:8]
    return f"{no} (tur {f.kontrol_turu})"


def finding_out(
    f: ConsistencyFinding,
    ek: ConsistencyFindingEk | None,
    karar_veren: str | None,
    bug_draft_id: uuid.UUID | None,
    onceki: dict[str, Any] | None = None,
    bug_draft_durum: str | None = None,
) -> dict[str, Any]:
    ozet = " — ".join(p for p in ((ek.iddia if ek else ""), (ek.gozlem if ek else "")) if p)
    out = {
        "id": str(f.id),
        "requirement_id": str(f.requirement_id),
        "bulgu_no": ek.bulgu_no if ek else None,
        # Jira düzeltme yorumundaki etiketle aynı ("F2 (tur 1)"): turlar arası aynı numara
        # (2. turun F1'i ≠ 1. turun F1'i) ve Jira yorumu ↔ portal kartı eşlemesi için.
        "bulgu_etiketi": finding_label(ek.bulgu_no if ek else None, f),
        "type": f.tur,
        "doc_ref": f.doc_ref,
        "ozet": ozet,
        "claim": ek.iddia if ek else "",
        "observed": ek.gozlem if ek else "",
        "evidence": f.kanitlar,
        "kanit_dogrulandi": f.kanit_dogrulandi,
        "dogrulama": ek.dogrulama if ek else [],
        "severity": f.severity,
        "mevcut_doc_text": ek.mevcut_doc_text if ek else None,
        "suggested_doc_text": ek.ai_onerisi if ek else f.onerilen_metin,
        # B10: öneri istemci kapsamı eksik diye geri tutulduysa nedeni (portal ipucu).
        "oneri_geri_tutuldu": next(
            (
                str(c.get("neden") or "")
                for c in (ek.dogrulama if ek else []) or []
                if isinstance(c, dict) and c.get("kind") == "istemci_kapsami"
            ),
            None,
        ),
        "karar": f.analist_karari,
        "karar_metni": f.onerilen_metin if f.analist_karari == "fix_doc" else None,
        "gerekce": f.gerekce,
        "karar_veren": karar_veren,
        "karar_zamani": _iso(f.karar_zamani),
        "kontrol_turu": f.kontrol_turu,
        "durum": f.durum,
        "bug_draft_id": str(bug_draft_id) if bug_draft_id else None,
        # Portal bağlantıyı role göre gösterir (Geliştirici yalnız yayınlanmış taslağı açabilir).
        "bug_draft_durum": bug_draft_durum,
        "icerik_hash": content_hash_of(f),
        "mode": f.uretim_modu or None,
        # Aynı fark önceki turda insan kararıyla kapandıysa: o karar (yeniden karar istenmez).
        "onceki_karar": onceki,
    }
    if onceki is not None and f.analist_karari is None:
        # Kart karar özetini göstersin (düğmesiz); karar önceki bulgunun insan kararıdır.
        out["karar"] = onceki["karar"]
        out["gerekce"] = onceki["gerekce"]
        out["karar_veren"] = onceki["karar_veren"]
        out["karar_zamani"] = onceki["karar_zamani"]
    return out


def findings_for(
    s: Session, req_id: uuid.UUID, *, tumu: bool = False
) -> tuple[list[dict[str, Any]], int]:
    """Doğrulanmış bulgular (elenenler hiçbir zaman dönmez) ve elenen bulgu sayısı."""
    q = select(ConsistencyFinding).where(
        ConsistencyFinding.requirement_id == req_id,
        ConsistencyFinding.kanit_dogrulandi.is_(True),
        ConsistencyFinding.durum != "discarded",
    )
    elenen_q = (
        select(func.count())
        .select_from(ConsistencyFinding)
        .where(
            ConsistencyFinding.requirement_id == req_id,
            ConsistencyFinding.kanit_dogrulandi.is_(False),
        )
    )
    if not tumu:
        # Yalnızca güncel inceleme döngüsü (önceki döngülerin çözülmüş/bayat bulguları ve
        # numaraları karışmaz). Döngü içinde bayat bulgular gizlenir; önceki kararı devralan
        # bulgu (son turun parçası) gösterilir.
        dongu = _dongu_kosulu(s, req_id)
        q = q.where(dongu).where(
            (ConsistencyFinding.durum != "stale") | ConsistencyFinding.id.in_(_devralanlar())
        )
        elenen_q = elenen_q.where(dongu)
    bulgular = list(
        s.scalars(q.order_by(ConsistencyFinding.kontrol_turu.desc(), ConsistencyFinding.olusturma))
    )
    elenen = s.scalar(elenen_q) or 0
    return [one_finding(s, f) for f in bulgular], elenen


def _devralanlar() -> Any:
    return select(ConsistencyFindingEk.finding_id).where(
        ConsistencyFindingEk.onceki_finding_id.is_not(None)
    )


def _veren(s: Session, f: ConsistencyFinding) -> str | None:
    return s.get(AppUser, f.karar_veren_id).kullanici_adi if f.karar_veren_id else None


def one_finding(s: Session, f: ConsistencyFinding) -> dict[str, Any]:
    ek = s.get(ConsistencyFindingEk, f.id)
    bug = bug_draft_for(s, f)
    onceki: dict[str, Any] | None = None
    if ek is not None and ek.onceki_finding_id is not None:
        o = s.get(ConsistencyFinding, ek.onceki_finding_id)
        if o is not None:
            o_ek = s.get(ConsistencyFindingEk, o.id)
            onceki = {
                "finding_id": str(o.id),
                "bulgu_no": o_ek.bulgu_no if o_ek else None,
                "kontrol_turu": o.kontrol_turu,
                "karar": o.analist_karari,
                "gerekce": o.gerekce
                or f"Önceki turda (tur {o.kontrol_turu}) verilen karar devralındı.",
                "karar_veren": _veren(s, o),
                "karar_zamani": _iso(o.karar_zamani),
            }
    return finding_out(
        f,
        ek,
        _veren(s, f),
        bug.id if bug is not None else None,
        onceki,
        bug_draft_durum=bug.durum if bug is not None else None,
    )


def bug_draft_out(s: Session, b: BugDraft) -> dict[str, Any]:
    """Portal `BugTaslagi` biçimi (salt okuma; karar/yayın Faz 4 özelliğinde)."""
    from tp_core.features.testveri.service import gizle

    onaylayan = s.get(AppUser, b.onaylayan_id).kullanici_adi if b.onaylayan_id else None
    return {
        "id": str(b.id),
        "kaynak": "consistency" if b.finding_id else "triage",
        "failure_id": str(b.failure_id) if b.failure_id else None,
        "finding_id": str(b.finding_id) if b.finding_id else None,
        "icerik": gizle(s, b.icerik),
        "mukerrer_adaylari": b.mukerrer_adaylari or [],
        "karar": b.karar,
        "durum": b.durum,
        "link_key": b.link_key,
        "icerik_hash": b.icerik_hash,
        "onaylayan": onaylayan,
        "onay_zamani": None,
        "jira_key": b.jira_key,
        "mode": b.uretim_modu or None,
        "olusturma": _iso(b.olusturma),
    }


def bug_drafts(s: Session, requirement_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    q = select(BugDraft).order_by(BugDraft.olusturma.desc())
    if requirement_id is not None:
        q = q.join(ConsistencyFinding, ConsistencyFinding.id == BugDraft.finding_id).where(
            ConsistencyFinding.requirement_id == requirement_id
        )
    return [bug_draft_out(s, b) for b in s.scalars(q)]
