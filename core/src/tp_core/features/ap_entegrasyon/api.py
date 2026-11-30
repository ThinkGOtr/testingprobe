"""AP → TP gelen uçları (tp-ap-assistant-v1) ve `GET /surum` (v4.1 §5.4a, §8.3a).

Yollar ters vekilde `/api` önekiyle yayınlanır: `POST {tp}/api/ap/v1/agents/assistant/jobs`.

Doğrulama sırası (§5.4a):
1. Google OIDC: `aud = AIPROBE_TP_AUDIENCE`, `email` ∈ {Home SA, AP SA} (`auth.servis_kimligi`).
   AP SA yalnız bu uçları çağırabilir (diğer servis uçları yalnız Home SA'yı kabul eder).
2. Proje: `X-Aiprobe-Project` kurulu TP projesi; AP projede kurulu ve onaylı (değilse
   `403 not_installed`), `tp-assistant` AP'ye bağlı (`403 system_not_linked`),
   `X-Aiprobe-Org` = projenin org'u (`403 cross_org` + güvenlik olayı).
3. Bağlam: istek `proje_icinde(pid)` içinde işlenir; `GET` başka projenin işini görmez (404).

Hata gövdesi sözleşmedeki `ErrorResponse`: `{error, detail, retry_after_s?}`.
"""

from __future__ import annotations

import hmac
import logging
import re
import uuid
from typing import Any, Final

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from tp_core.api.errors import KodluHata
from tp_core.auth import servis_kimligi
from tp_core.auth.sessions import aiprobe_acik
from tp_core.features.ap_entegrasyon import asistan_isi
from tp_core.proje.baglam import proje_icinde
from tp_core.vendor.ap_contracts import to_wire
from tp_core.vendor.ap_contracts.tp_assistant import AssistantJobRef, AssistantJobRequest

log = logging.getLogger(__name__)

router = APIRouter(tags=["agent-probe"])
UC: Final = "ap-asistan-isi"
GECERLI_KURULUM: Final = frozenset({"setup", "active"})
_PID: Final = re.compile(r"^[0-9a-f]{12}$|^[a-z0-9][a-z0-9_-]{0,63}$")


def _hata(durum: int, kod: str, detay: str, retry_after_s: int | None = None) -> JSONResponse:
    govde: dict[str, Any] = {"error": kod, "detail": detay}
    basliklar: dict[str, str] = {}
    if retry_after_s is not None:
        govde["retry_after_s"] = retry_after_s
        basliklar["Retry-After"] = str(retry_after_s)
    return JSONResponse(govde, status_code=durum, headers=basliklar)


def _cagiran(request: Request) -> str:
    if not aiprobe_acik():
        raise KodluHata(404, "bulunamadi", "Not Found")
    return servis_kimligi.dogrula(
        request, [servis_kimligi.home_sa(), servis_kimligi.ap_sa()], uc=UC
    )


def _proje(request: Request) -> tuple[str, str]:
    pid = (request.headers.get("x-aiprobe-project") or "").strip()
    oid = (request.headers.get("x-aiprobe-org") or "").strip()
    if not pid or not _PID.match(pid) or not oid:
        raise asistan_isi.ApIsHatasi(
            400, "bad_request", "X-Aiprobe-Project ve X-Aiprobe-Org gerekli"
        )
    return pid, oid


def _proje_kontrol(session: Any, pid: str, oid: str, cagiran: str) -> None:
    from tp_core.audit import audit_on_commit
    from tp_core.integrations.agent_probe.ap_kurulum import kurulum

    kurulu = session.execute(
        text("SELECT 1 FROM tp_proje WHERE pid = :p AND aktif"), {"p": pid}
    ).first()
    if kurulu is None:
        raise asistan_isi.ApIsHatasi(403, "not_installed", "Proje bu TP kurulumunda yok")
    ap = kurulum(pid)
    if not ap.ap_kurulu:
        raise asistan_isi.ApIsHatasi(403, "not_installed", "Agent Probe projede kurulu değil")
    if ap.observed_state is not None and ap.observed_state not in GECERLI_KURULUM:
        # K-18: kurulum kaldırılıyor/askıda ise AP çağrısı kabul edilmez.
        raise asistan_isi.ApIsHatasi(403, "not_installed", "Agent Probe kurulumu etkin değil")
    if not ap.org_id or not hmac.compare_digest(ap.org_id.encode(), oid.encode()):
        audit_on_commit(
            session, f"svc:{cagiran}", "agent_probe.cross_org", f"proje:{pid}", {"uc": UC}
        )
        session.commit()
        raise asistan_isi.ApIsHatasi(403, "cross_org", "Organizasyon uyuşmuyor")
    if not ap.tp_assistant_bagli:
        raise asistan_isi.ApIsHatasi(
            403, "system_not_linked", "Testing Probe Asistanı Agent Probe'a bağlı değil"
        )


def _olustur(
    pid: str, oid: str, cagiran: str, istek: AssistantJobRequest
) -> tuple[uuid.UUID, bool]:
    """Senkron DB işi (olay döngüsü dışında; mimar K9). İdempotensi yarışında (aynı
    `(run_id, case_id)` eşzamanlı) tekil kısıt ihlali 500 değil mevcut iş olur (K-18)."""
    from sqlalchemy.exc import IntegrityError

    from tp_core.models import new_session

    with proje_icinde(pid, kaynak="sistem"):
        with new_session() as session:
            try:
                _proje_kontrol(session, pid, oid, cagiran)
                sonuc = asistan_isi.olustur(session, istek)
                session.commit()
                return sonuc
            except asistan_isi.ApIsHatasi:
                session.rollback()
                raise
            except IntegrityError:
                session.rollback()
        with new_session() as session:
            var = asistan_isi.mevcut(session, istek)
            session.rollback()
        if var is None:
            raise asistan_isi.ApIsHatasi(409, "conflict", "İş kaydı yarışı; yeniden deneyin")
        return var, True


@router.post("/ap/v1/agents/assistant/jobs", status_code=202)
async def is_olustur(request: Request) -> JSONResponse:
    try:
        cagiran = _cagiran(request)
        pid, oid = _proje(request)
    except KodluHata as exc:
        return _hata(exc.status_code, getattr(exc, "kod", "yetkisiz"), str(exc.detail))
    except asistan_isi.ApIsHatasi as exc:
        return _hata(exc.durum, exc.kod, exc.detay)
    try:
        ham = await request.json()
    except ValueError:
        return _hata(400, "bad_request", "Gövde JSON değil")
    if isinstance(ham, dict):
        ham.pop("rol", None)  # istekte gelen rol yok sayılır (S12: sabit ap_test)
        ham.pop("role", None)
    try:
        istek = AssistantJobRequest.model_validate(ham)
    except ValidationError:
        return _hata(400, "bad_request", "İstek sözleşmeye uymuyor")
    try:
        job_id, tekrar = await run_in_threadpool(_olustur, pid, oid, cagiran, istek)
    except asistan_isi.ApIsHatasi as exc:
        return _hata(exc.durum, exc.kod, exc.detay, exc.retry_after_s)
    ref = AssistantJobRef(job_id=job_id.hex, durum="queued", duplicate=True if tekrar else None)
    return JSONResponse(to_wire(ref), status_code=200 if tekrar else 202)


@router.get("/ap/v1/agents/assistant/jobs/{job_id}")
def is_durumu(job_id: str, request: Request) -> JSONResponse:
    try:
        cagiran = _cagiran(request)
        pid, oid = _proje(request)
    except KodluHata as exc:
        return _hata(exc.status_code, getattr(exc, "kod", "yetkisiz"), str(exc.detail))
    except asistan_isi.ApIsHatasi as exc:
        return _hata(exc.durum, exc.kod, exc.detay)
    try:
        jid = uuid.UUID(hex=job_id) if len(job_id) == 32 else uuid.UUID(job_id)
    except ValueError:
        return _hata(404, "unknown_job", "İş bulunamadı")
    from tp_core.models import new_session

    with proje_icinde(pid, kaynak="sistem"), new_session() as session:
        try:
            _proje_kontrol(session, pid, oid, cagiran)
        except asistan_isi.ApIsHatasi as exc:
            return _hata(exc.durum, exc.kod, exc.detay)
        sonuc = asistan_isi.durum(session, jid)
        session.rollback()
    if sonuc is None:
        return _hata(404, "unknown_job", "İş bulunamadı")
    return JSONResponse(to_wire(sonuc))


KISI_UC: Final = "kisi-basvurusu"


async def _kisi_istegi(request: Request) -> tuple[str, str] | JSONResponse:
    """Yalnız Home SA (TP örneğinin kendi audience'ı: `AIPROBE_TP_AUDIENCE`); gövde
    `{uid, request_id}`."""
    if not aiprobe_acik():
        return _hata(404, "bulunamadi", "Not Found")
    try:
        servis_kimligi.dogrula(request, [servis_kimligi.home_sa()], uc=KISI_UC)
    except KodluHata as exc:
        return _hata(exc.status_code, getattr(exc, "kod", "yetkisiz"), str(exc.detail))
    try:
        ham = await request.json()
    except ValueError:
        return _hata(400, "bad_request", "Gövde JSON değil")
    uid = ham.get("uid") if isinstance(ham, dict) else None
    rid = ham.get("request_id") if isinstance(ham, dict) else None
    if not isinstance(uid, str) or not 0 < len(uid) <= 128 or not isinstance(rid, str) or not rid:
        return _hata(400, "bad_request", "uid ve request_id gerekli")
    return uid, rid


@router.post("/internal/privacy/person-actors")
async def kisi_aktorleri(request: Request) -> JSONResponse:
    """Kişi → AP aktör takma adları (CONTRACT v1.10 (7); veri-KVKK Y-Ö5)."""
    from tp_core.features.ap_entegrasyon import kisi

    g = await _kisi_istegi(request)
    if isinstance(g, JSONResponse):
        return g
    return JSONResponse({"actors": await run_in_threadpool(kisi.aktorler, g[0], g[1])})


def _ap_aktor(pid: str, oid: str | None, uid: str) -> list[str]:
    from tp_core.features.ap_entegrasyon import kisi
    from tp_core.integrations.agent_probe.ap_kurulum import kurulum
    from tp_core.models import new_session

    with proje_icinde(pid, kaynak="sistem"), new_session() as session:
        kurulu = session.execute(
            text("SELECT 1 FROM tp_proje WHERE pid = :p AND aktif"), {"p": pid}
        ).first()
        session.rollback()
        if kurulu is None:
            raise asistan_isi.ApIsHatasi(403, "not_installed", "Proje bu TP kurulumunda yok")
        ap = kurulum(pid)
        if not ap.ap_kurulu:
            raise asistan_isi.ApIsHatasi(403, "not_installed", "Agent Probe projede kurulu değil")
        if oid and (not ap.org_id or not hmac.compare_digest(ap.org_id.encode(), oid.encode())):
            raise asistan_isi.ApIsHatasi(403, "cross_org", "Organizasyon uyuşmuyor")
    return kisi.aktorler(uid)


@router.post("/ap/v1/privacy/actor")
async def ap_kisi_aktoru(request: Request) -> JSONResponse:
    """AP `person-delete` için kişinin TP takma adı (AP-2). Yalnız AP SA (`ap-run@`); proje
    `X-Aiprobe-Project` başlığıyla bağlı olmalı (TP'de kurulu, AP projede kurulu; `X-Aiprobe-Org`
    verilirse projenin org'u). Gövde `{uid}`. Yanıt `{actor, actors}`: `actor` güncel anahtarlı
    takma ad (kimlik bağı yoksa null), `actors` anahtar geçişindeki eski takma adlar dahil hepsi
    (Home ucu `person-actors` ile aynı fonksiyon: `kisi.aktorler`)."""
    if not aiprobe_acik():
        return _hata(404, "bulunamadi", "Not Found")
    try:
        servis_kimligi.dogrula(request, [servis_kimligi.ap_sa()], uc=KISI_UC)
    except KodluHata as exc:
        return _hata(exc.status_code, getattr(exc, "kod", "yetkisiz"), str(exc.detail))
    pid = (request.headers.get("x-aiprobe-project") or "").strip()
    oid = (request.headers.get("x-aiprobe-org") or "").strip() or None
    if not pid or not _PID.match(pid):
        return _hata(400, "bad_request", "X-Aiprobe-Project gerekli")
    try:
        ham = await request.json()
    except ValueError:
        return _hata(400, "bad_request", "Gövde JSON değil")
    uid = ham.get("uid") if isinstance(ham, dict) else None
    if not isinstance(uid, str) or not 0 < len(uid) <= 128:
        return _hata(400, "bad_request", "uid gerekli")
    try:
        adlar = await run_in_threadpool(_ap_aktor, pid, oid, uid)
    except asistan_isi.ApIsHatasi as exc:
        return _hata(exc.durum, exc.kod, exc.detay)
    return JSONResponse({"actor": adlar[0] if adlar else None, "actors": adlar})


@router.post("/internal/privacy/person-delete")
async def kisi_sil(request: Request) -> JSONResponse:
    """Kişinin TP verisinin silinmesi (CONTRACT v1.10 (7)); ayrıntı `kisi.kisi_sil`."""
    from tp_core.features.ap_entegrasyon import kisi

    g = await _kisi_istegi(request)
    if isinstance(g, JSONResponse):
        return g
    return JSONResponse(await run_in_threadpool(kisi.kisi_sil, g[0], g[1]))


@router.get("/surum")
def surum(project: str | None = None) -> dict[str, Any]:
    """Dağıtım sürümü (kimliksiz; sır yok). `project` verilirse o projenin ürün bilgi paketi
    commit'iyle (parmak izi proje başınadır)."""
    from tp_core.db import get_engine
    from tp_core.features.assistant import surum as s

    if project and _PID.match(project):
        try:
            with proje_icinde(project, kaynak="sistem"), get_engine().connect() as conn:
                return s.surum_ozeti(conn)
        except Exception as exc:
            log.info("surum: proje okunamadı (%s)", type(exc).__name__)
    return s.surum_ozeti(None)
