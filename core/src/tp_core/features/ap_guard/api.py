"""Gereksinim Guard eylemleri (v4.1 §5.4 "Engel iki yolla kalkar", §8.3-8).

- `POST /requirements/{id}/guard/inceleme-iste {not?}` → AP `POST /v1/guard/feedback`
  (`kind=review_request`, isteyenin uid'i, `content_editors`, `content_hash`, idempotency anahtarı)
  + denetim `guard.inceleme_istegi`. Bu yalnız bir geri bildirim kaydıdır: istisna yalnız AP UI'da
  verilir; TP'de `guard.override` izni YOKTUR.
- `POST /requirements/{id}/guard/yeniden-kontrol` → gereksinim incelemesini yeniden başlatır
  (`flow.start_review`; AP geri geldiyse yeni denetim yapılır).

Yetki: `requirement.review` (analist; mevcut inceleme ucuyla aynı).
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from tp_core.api.deps import DbSession, Principal
from tp_core.api.errors import KodluHata
from tp_core.audit import audit_on_commit
from tp_core.auth.yetki import izin
from tp_core.features.requirements import flow
from tp_core.models import Requirement

router = APIRouter(tags=["requirements"])
Inceler = Annotated[Principal, Depends(izin("requirement.review"))]


class IncelemeIstegi(BaseModel):
    not_metni: str | None = Field(default=None, alias="not", max_length=2000)
    model_config = {"populate_by_name": True}


def _req(session: DbSession, req_id: uuid.UUID, kilit: bool = False) -> Requirement:
    req = session.get(Requirement, req_id, with_for_update=kilit)
    if req is None:
        raise HTTPException(404, "Gereksinim bulunamadı")
    return req


def _uid(request: Request, user: Principal) -> str:
    dis = getattr(request.state, "oturum_external_uid", None)
    deger = str(dis or user.id or user.kullanici_adi)
    return "".join(c if c.isalnum() or c in "_-" else "_" for c in deger)[:128] or "anon"


@router.post("/requirements/{req_id}/guard/inceleme-iste")
def inceleme_iste(
    req_id: uuid.UUID,
    body: IncelemeIstegi,
    request: Request,
    session: DbSession,
    user: Inceler,
) -> dict[str, Any]:
    from tp_core.integrations.agent_probe.ap_kurulum import kurulum
    from tp_core.integrations.agent_probe.guard import istemci as ist
    from tp_core.proje import mevcut_pid
    from tp_core.vendor.ap_contracts import guard as wire

    req = _req(session, req_id)
    pid = mevcut_pid()
    check_id = session.execute(
        text(
            "SELECT check_id FROM guard_karar WHERE project_id = :pid AND requirement_id = :r "
            "AND kaynak_hash = :h AND check_id LIKE 'APG-%' ORDER BY olusturma DESC LIMIT 1"
        ),
        {"pid": pid, "r": req.id, "h": req.kaynak_hash},
    ).scalar()
    if not check_id:
        raise KodluHata(409, "guard_kaydi_yok", "Bu içerik için Agent Probe olay kaydı yok")
    ap = kurulum(pid)
    if not ap.ap_kurulu:
        raise KodluHata(409, "agent_probe_yok", "Agent Probe bu projede etkin değil")
    uid = _uid(request, user)
    anahtar = "fb-" + hashlib.sha256(f"{check_id}|{uid}".encode()).hexdigest()[:40]
    istek = wire.GuardFeedback(
        check_id=check_id,
        kind="review_request",
        requested_by=uid,
        content_hash=req.kaynak_hash,
        note=body.not_metni,
        idempotency_key=anahtar,
    )
    try:
        ack = ist.istemci().feedback(ap, istek)
    except ist.ApHatasi as exc:
        raise KodluHata(
            503, "agent_probe_erisilemiyor", "Agent Probe'a şu an ulaşılamıyor; sonra deneyin"
        ) from exc
    audit_on_commit(
        session,
        user.kullanici_adi,
        "guard.inceleme_istegi",
        f"requirement:{req.id}",
        {
            "check_id": check_id,
            "feedback_id": ack.feedback_id,
            "isteyen": uid,
            "kaynak_hash": req.kaynak_hash,
            "not_var": bool(body.not_metni),
        },
    )
    return {
        "feedback_id": ack.feedback_id,
        "check_id": check_id,
        "mesaj": "İnceleme isteğiniz Politika onaylayıcıya iletildi.",
    }


@router.post("/requirements/{req_id}/guard/yeniden-kontrol", status_code=202)
def yeniden_kontrol(req_id: uuid.UUID, session: DbSession, user: Inceler) -> dict[str, Any]:
    req = _req(session, req_id, kilit=True)
    try:
        basladi = flow.start_review(session, req, user)
    except flow.FlowError as exc:
        raise KodluHata(409, "yeniden_kontrol_yapilamaz", str(exc)) from exc
    audit_on_commit(
        session,
        user.kullanici_adi,
        "guard.yeniden_kontrol",
        f"requirement:{req.id}",
        {"kaynak_hash": req.kaynak_hash},
    )
    return {
        "job_id": str(basladi.job_id),
        "workflow_id": str(basladi.workflow_id),
        "durum": "started",
        "mesaj": basladi.mesaj,
    }
