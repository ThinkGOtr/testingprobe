"""Gereksinim ve bulgu uçları (MIMARI-SOZLESME §5). `registry` bu `router`'ı otomatik bağlar.

Yanıt biçimleri review-portal'ın `src/api/types.ts` sözleşmesini izler. Karar gövdeleri,
kullanıcının ekranda gördüğü içeriğin `icerik_hash`'ini taşır (eksikse 422, eskiyse 409).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, StrictInt, StringConstraints

from tp_core.api.deps import DbSession, Principal
from tp_core.api.errors import KodluHata
from tp_core.auth.yetki import izin
from tp_core.features.requirements import baseline, flow, serialize, services
from tp_core.models import BugDraft, ConsistencyFinding, Requirement

router = APIRouter(tags=["requirements"])

# İzinler: specs/012-rol-yetki §4 (tek kaynak `tp_core.auth.yetki`).
Okur = Annotated[Principal, Depends(izin("requirement.read"))]
IceAktarir = Annotated[Principal, Depends(izin("requirement.import"))]
Inceler = Annotated[Principal, Depends(izin("requirement.review"))]
PoSerbestMetin = Annotated[Principal, Depends(izin("requirement.po_approve_free_text"))]
PoSerbestMetinRed = Annotated[Principal, Depends(izin("requirement.po_reject_free_text"))]
BazYonetir = Annotated[Principal, Depends(izin("baseline.manage"))]
BugOkur = Annotated[Principal, Depends(izin("bug.read"))]
GuardGozlemci = Annotated[Principal, Depends(izin("guard.observe"))]

ELENEN_BASLIGI = "X-Elenen-Bulgu-Sayisi"


class SerbestMetin(BaseModel):
    baslik: str = Field(max_length=200)
    aciklama: str = Field(default="", max_length=10000)
    ac: list[Annotated[str, Field(max_length=2000)]] = Field(default_factory=list, max_length=30)


class BulguKarari(BaseModel):
    karar: Literal["fix_doc", "code_defect", "accept_difference"]
    icerik_hash: str | None = Field(default=None, max_length=128)
    metin: str | None = Field(default=None, max_length=4000)
    gerekce: str | None = Field(default=None, max_length=2000)


class DuzeltmeUygulama(BaseModel):
    # Düzeltme, aynı döngüdeki 'bilinçli fark' kararıyla çelişiyorsa (409) bilinçli uygulama.
    cakismayi_onayla: bool = False


# Ö2: soru kimliği kısa ("Q12"); cevap metni iş kuralıyla aynı üst sınırda
# (flow.PO_CEVAP_UST_SINIR).
SoruKimligi = Annotated[str, StringConstraints(max_length=10)]
PoCevapMetni = Annotated[str, StringConstraints(max_length=4000)]


class PoOnayi(BaseModel):
    icerik_hash: str | None = Field(default=None, max_length=128)
    # B2: serbest metin yolunda ön inceleme sorularının PO cevapları (soru kimliği → cevap).
    # Jira yolunda cevap Jira yorumundadır; bu alan yalnız portal teyidinde okunur.
    cevaplar: dict[SoruKimligi, PoCevapMetni] | None = Field(default=None, max_length=50)


class PoReddi(BaseModel):
    gerekce: str = Field(min_length=1, max_length=2000)
    icerik_hash: str | None = Field(default=None, max_length=128)


class BazDeger(BaseModel):
    """Story başına manuel test tasarımı süresi (saniye) + kaynak notu ('F0 ölçümü – İsmail')."""

    model_config = {"populate_by_name": True}

    # Katı tam sayı: "3600" ya da 3600.5 kabul edilmez (birim karışıklığı sessizce yutulmaz).
    deger_s: StrictInt
    not_metni: str = Field(alias="not", max_length=baseline.NOT_UST_SINIR)


def _req(session: DbSession, req_id: uuid.UUID, kilit: bool = False) -> Requirement:
    req = session.get(Requirement, req_id, with_for_update=kilit)
    if req is None:
        raise HTTPException(404, "Gereksinim bulunamadı")
    return req


def _is(started: flow.Started | flow.Finalized | None, mesaj: str | None = None) -> dict[str, Any]:
    if isinstance(started, flow.Finalized):
        return {
            "job_id": None,
            "workflow_id": None,
            "durum": "done",
            "mesaj": started.mesaj,
            "kabul_edilen_uyarilar": started.kabul_edilen,
        }
    if started is None:
        return {"job_id": None, "workflow_id": None, "durum": "done", "mesaj": mesaj}
    return {
        "job_id": str(started.job_id),
        "workflow_id": str(started.workflow_id),
        "durum": "started",
        "mesaj": started.mesaj,
    }


@router.get("/requirements")
def list_requirements(session: DbSession, _u: Okur) -> list[dict[str, Any]]:
    return serialize.list_requirements(session, _u.rol)


@router.post("/requirements/sync")
def sync(session: DbSession, user: IceAktarir) -> dict[str, Any]:
    from tp_core.integrations import jira_vekil
    from tp_core.integrations.jira import JiraError

    try:
        if jira_vekil.gerekli():
            # Jira OAuth kipi: core-api Jira istemcisi kuramaz → eşitleme core-worker'da.
            ozet = jira_vekil.calistir(
                "ice_aktar", {"aktor": jira_vekil.aktor_yuk(user)}, bekleme_s=25.0
            )
            return {"job_id": None, "durum": "done", **ozet}
        jira = services.jira()
        rapor = flow.sync_from_jira(session, jira, user)
    except JiraError as exc:
        raise HTTPException(502, f"Jira'ya erişilemedi: {exc}") from exc
    return {
        "job_id": None,
        "durum": "done",
        "mesaj": rapor.mesaj(),
        "proje": rapor.proje,
        "sonuc": rapor.sonuc,
        "baz_dosyasi": rapor.baz_dosyasi,
    }


@router.post("/requirements/free-text", status_code=201)
def free_text(body: SerbestMetin, session: DbSession, user: IceAktarir) -> dict[str, Any]:
    req = flow.create_free_text(session, user, body.baslik, body.aciklama, body.ac)
    return serialize.requirement_detail(session, req)


@router.get("/requirements/{req_id}")
def detail(req_id: uuid.UUID, session: DbSession, _u: Okur) -> dict[str, Any]:
    return serialize.requirement_detail(session, _req(session, req_id), _u.rol)


@router.get("/requirements/{req_id}/guard")
def guard_gozlem(req_id: uuid.UUID, session: DbSession, _u: GuardGozlemci) -> dict[str, Any]:
    """Denetçinin salt okunur Guard görünümü (v4.1 §5.4): gereksinim içeriği DÖNMEZ; yalnız kimlik,
    Jira anahtarı ve rol süzgeçli `guard` alanı (gözlem olay sayısı admin/auditor'a)."""
    from tp_core.features.requirements import guard_girdi

    req = _req(session, req_id)
    return {
        "id": str(req.id),
        "jira_key": req.jira_key,
        "guard": guard_girdi.guard_gorunumleri(session, [req], _u.rol).get(req.id),
        "ap_durumu": guard_girdi.ap_durumu(),
    }


@router.post("/requirements/{req_id}/review", status_code=202)
def review(req_id: uuid.UUID, session: DbSession, user: Inceler) -> dict[str, Any]:
    return _is(flow.start_review(session, _req(session, req_id, kilit=True), user))


@router.get("/requirements/{req_id}/findings")
def findings(
    req_id: uuid.UUID,
    session: DbSession,
    response: Response,
    _u: Okur,
    tumu: Annotated[bool, Query(description="Bayatlamış (stale) bulguları da getir")] = False,
) -> list[dict[str, Any]]:
    _req(session, req_id)
    bulgular, elenen = serialize.findings_for(session, req_id, tumu=tumu)
    response.headers[ELENEN_BASLIGI] = str(elenen)
    return bulgular


@router.post("/findings/{finding_id}/decision")
def decision(
    finding_id: uuid.UUID, body: BulguKarari, session: DbSession, user: Inceler
) -> dict[str, Any]:
    f = session.get(ConsistencyFinding, finding_id)
    if f is None or not f.kanit_dogrulandi:
        raise HTTPException(404, "Bulgu bulunamadı")
    flow.decide_finding(
        session, f, user, body.karar, body.icerik_hash, metin=body.metin, gerekce=body.gerekce
    )
    session.flush()
    return serialize.one_finding(session, f)


@router.post("/requirements/{req_id}/apply-doc-fixes", status_code=202)
def apply_doc_fixes(
    req_id: uuid.UUID,
    session: DbSession,
    user: Inceler,
    body: DuzeltmeUygulama | None = None,
) -> dict[str, Any]:
    started = flow.start_apply(
        session,
        _req(session, req_id, kilit=True),
        user,
        cakismayi_onayla=bool(body and body.cakismayi_onayla),
    )
    return _is(started)


@router.post("/requirements/{req_id}/po-approve")
def po_approve(
    req_id: uuid.UUID, body: PoOnayi, session: DbSession, user: PoSerbestMetin
) -> dict[str, Any]:
    """PO teyidi portaldan yalnız serbest metin gereksiniminde verilir (Jira kaydı yoktur).

    Jira kaynaklı gereksinimde 410 `po_onayi_jira` (K6): teyit, PO listesindeki aktörün Jira'da
    koyduğu `tp-po-approved` etiketi ve içerik hash'i eşleşmesiyle verilir. Simülatör kipinde
    etiket simüle Jira'ya konur; PO etiket sorgusu (`requirement.po_poll`) onayı işler.
    """
    req = _req(session, req_id, kilit=True)
    if req.kaynak == "jira":
        raise KodluHata(
            410,
            "po_onayi_jira",
            "Jira gereksiniminde PO onayı portaldan verilmez; Jira'da tp-po-approved etiketi "
            "konmalıdır",
        )
    flow.po_approve_portal(session, req, user, body.icerik_hash, body.cevaplar)
    session.flush()
    return serialize.requirement_detail(session, req)


PO_ONAYI_JIRA = (
    "Jira gereksiniminde PO kararı portaldan verilmez; Jira'da tp-po-approved etiketi konmalıdır"
)


@router.post("/requirements/{req_id}/po-reject")
def po_reject(
    req_id: uuid.UUID, body: PoReddi, session: DbSession, user: PoSerbestMetinRed
) -> dict[str, Any]:
    """T04: serbest metin gereksiniminde gerekçeli PO reddi (`pending_po` → `new`, Analist'e).

    Jira kaynaklı gereksinimde 410 `po_onayi_jira` (K6). Gerekçe boşsa 422; hash eskiyse 409.
    """
    if not body.gerekce.strip():
        raise HTTPException(422, "PO reddi gerekçe ister")
    req = _req(session, req_id, kilit=True)
    if req.kaynak == "jira":
        raise KodluHata(410, "po_onayi_jira", PO_ONAYI_JIRA)
    flow.po_reject_portal(session, req, user, body.icerik_hash, body.gerekce.strip())
    session.flush()
    return serialize.requirement_detail(session, req)


# ------------------------------------------------------------- manuel baz değer (Faz 5)
# Story başına manuel test tasarımı süresi. PO girer (K7, `baseline.manage`); her giriş geçmişte
# kalır ve hash zincirli denetim olayı yazar. Ölçüm yoksa TP_MANUAL_BASELINE_S "varsayılan" olarak
# kullanılır; ikisi de yoksa "ölçülmedi" (değer uydurulmaz).


def _baz_yanit(
    session: DbSession, req: Requirement, v: dict[str, Any], degisti: bool
) -> dict[str, Any]:
    return {
        "requirement_id": str(req.id),
        "jira_key": req.jira_key,
        "baseline": v,
        "degisti": degisti,
        "gecmis": baseline.history(session, req.id),
    }


@router.get("/requirements/{req_id}/baseline")
def get_baseline(req_id: uuid.UUID, session: DbSession, _u: Okur) -> dict[str, Any]:
    req = _req(session, req_id)
    return _baz_yanit(session, req, baseline.baseline_for(session, req.id), False)


@router.put("/requirements/{req_id}/baseline")
def put_baseline(
    req_id: uuid.UUID, body: BazDeger, session: DbSession, user: BazYonetir
) -> dict[str, Any]:
    req = _req(session, req_id, kilit=True)
    try:
        v, degisti = baseline.set_baseline(session, req, user, body.deger_s, body.not_metni)
    except baseline.BaselineError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _baz_yanit(session, req, v, degisti)


@router.delete("/requirements/{req_id}/baseline")
def delete_baseline(
    req_id: uuid.UUID,
    session: DbSession,
    user: BazYonetir,
    not_metni: Annotated[str | None, Query(alias="not", max_length=baseline.NOT_UST_SINIR)] = None,
) -> dict[str, Any]:
    req = _req(session, req_id, kilit=True)
    try:
        v, degisti = baseline.clear_baseline(session, req, user, not_metni)
    except baseline.BaselineError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _baz_yanit(session, req, v, degisti)


# rules/baz-degerler.yaml: `make reset`'ten sağ çıkan, story anahtarlı F0 ölçümleri. Eşitlemede
# kendiliğinden uygulanır; buradaki uçlar demo öncesi denetim ve dosya düzenlendikten sonra
# yeniden uygulama içindir (portal girişini ezmez).


@router.get("/baseline-file")
def baseline_file_status(session: DbSession, _u: Okur) -> dict[str, Any]:
    from tp_core.features.requirements import baseline_dosya

    return baseline_dosya.durum(session)


@router.post("/baseline-file/apply")
def baseline_file_apply(session: DbSession, user: BazYonetir) -> dict[str, Any]:
    from tp_core.features.requirements import baseline_dosya

    sonuc = baseline_dosya.uygula_hepsi(session, user.kullanici_adi)
    session.flush()
    return {**sonuc, "durum": baseline_dosya.durum(session)["girdiler"]}


# ----------------------------------------------------------- bug taslakları (salt okuma)
# Tutarlılık bulgusundaki "kod/veri hatalı" kararı bug taslağı açar; portaldaki "Bug taslağına
# git" bağlantısı bu uçlara gelir (MIMARI-SOZLESME §5: GET /bug-drafts · /bug-drafts/{id}).
# Karar/yayın (`POST /bug-drafts/{id}/decision`, publish_bug) Faz 4 özelliğindedir.


@router.get("/bug-drafts")
def bug_drafts(
    session: DbSession,
    user: BugOkur,
    requirement_id: Annotated[uuid.UUID | None, Query()] = None,
) -> list[dict[str, Any]]:
    from tp_core.features.bugs import serialize as bugs_serialize

    # Faz 4: `bug_draft_view` Faz 2 `bug_draft_out`'un üst kümesidir; triage kaynaklı
    # taslaklar da gereksinim süzgecine girer.
    return bugs_serialize.bug_draft_list(session, requirement_id, rol=user.rol)


@router.get("/bug-drafts/{draft_id}")
def bug_draft(draft_id: uuid.UUID, session: DbSession, user: BugOkur) -> dict[str, Any]:
    from tp_core.features.bugs import serialize as bugs_serialize

    b = session.get(BugDraft, draft_id)
    if b is None or not bugs_serialize.gorunur_mu(user.rol, b.durum):
        raise HTTPException(404, "Bug taslağı bulunamadı")

    return bugs_serialize.bug_draft_view(session, b)


class GuardKapiAc(BaseModel):
    eylem: Literal["case_yayini", "bug_yayini", "codegen_pr", "codegen_merge", "po_yorumu"]
    nesne: Annotated[str, Field(min_length=3, max_length=128, pattern=r"^[a-z_]+:[0-9a-f-]{36}$")]
    gerekce: Annotated[str, Field(min_length=10, max_length=1000)]


@router.post("/guard/kapi-ac", status_code=204)
def guard_kapi_ac(body: GuardKapiAc, session: DbSession, user: Okur) -> Response:
    """AP Guard dış yazım kapısını tek iş için açar (v4.1 §5.4; yalnız TP `admin` — owner).

    İstisna DEĞİLDİR (istisna yalnız AP'de verilir): yalnız bu `(eylem, nesne)` için kapı
    sorgusu açılışı görür; açılış gerekçesiyle append-only denetim zincirine yazılır."""
    from tp_core.integrations.agent_probe.guard import kapi
    from tp_core.proje import mevcut_pid

    if user.rol != "admin":
        raise KodluHata(403, "yetkisiz", "Kapıyı yalnız yönetici (admin) açabilir")
    try:
        kapi.kapiyi_ac(
            session.connection(),
            mevcut_pid(),
            eylem=body.eylem,
            nesne=body.nesne,
            aktor=user.kullanici_adi,
            gerekce=body.gerekce,
        )
    except ValueError as exc:
        raise KodluHata(422, "gecersiz", str(exc)) from exc
    return Response(status_code=204)
