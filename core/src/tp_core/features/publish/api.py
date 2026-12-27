"""Yayın uçları (MIMARI-SOZLESME §5) ve IDE (MCP) kanalının bağlantı noktası.

| Yöntem | Yol | Rol |
|---|---|---|
| GET  | `/publish/preview?requirement_id=` | `publish.preview` — hedef başına gövde (dry-run) |
| GET  | `/publish/xray-baglanti` | `publish.preview` — son Xray bağlantı kontrolü (B16) |
| POST | `/publish/xray-baglanti?yenile=` | `publish.preview` — kontrol işi, kısa bekler (B16) |
| POST | `/publish` `{case_ids[]}` | `case.publish` (Test Uzmanı) — yayın işini başlatır, sonucu bekler |
| MCP  | `/mcp` | `Authorization: Bearer tpt_…` — `tp_core.mcp_server` (çerez kullanılmaz) |

`POST /publish` işi kuyruğa koyar (Jira/Xray yazma kimliği yalnızca core-worker'da) ve en fazla
`BEKLEME_S` saniye bekler: iş bittiyse `YayinSonucu` (200), bitmediyse
`{job_id, durum, sonuclar: []}` (202), iş çöktüyse 502.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from tp_core.auth.deps import DbSession
from tp_core.auth.yetki import izin
from tp_core.db import get_engine
from tp_core.features.publish import service
from tp_core.integrations.jira import get_jira_settings
from tp_core.mcp_server import MCP_METHODS, MCP_PATH, mcp_asgi_app
from tp_core.models import session_scope
from tp_core.workflow.service import Principal

router = APIRouter(tags=["publish"])

Yayinci = Annotated[Principal, Depends(izin("case.publish"))]
Onizleyici = Annotated[Principal, Depends(izin("publish.preview"))]


class PublishIn(BaseModel):
    case_ids: list[uuid.UUID] = Field(min_length=1, max_length=service.MAX_CASE)


@router.get("/publish/preview")
def preview(requirement_id: uuid.UUID, session: DbSession, _user: Onizleyici) -> dict[str, Any]:
    return service.preview(session, requirement_id)


@router.get("/publish/xray-baglanti")
def xray_baglanti(session: DbSession, _user: Onizleyici) -> dict[str, Any]:
    hedef = get_jira_settings().test_mgmt
    return {
        "hedef": hedef,
        "baglanti": service.xray_baglanti_son(session) if hedef == "xray" else None,
    }


@router.post("/publish/xray-baglanti")
async def xray_baglanti_test(
    user: Onizleyici, response: Response, yenile: bool = False
) -> dict[str, Any]:
    """Xray kimlik doğrulama denemesi (worker işi). `yenile` yoksa son `XRAY_BAGLANTI_TAZE_S`,
    varsa son `XRAY_BAGLANTI_YENILE_ALT_S` içindeki sonuç döner (Xray'e art arda istek atılmaz);
    kuyrukta/süren kontrol işi yeniden kullanılır."""
    hedef = get_jira_settings().test_mgmt
    if hedef != "xray":
        return {"hedef": hedef, "durum": "done", "baglanti": None}

    def taze_ya_da_kuyruk() -> tuple[dict[str, Any] | None, uuid.UUID | None]:
        with session_scope() as s:
            # `yenile` ile bile son XRAY_BAGLANTI_YENILE_ALT_S içindeki sonuç döner (review N2:
            # art arda tıklama Xray'e istek yağdırmaz); süren kontrol varsa o iş beklenir.
            taze = service.XRAY_BAGLANTI_YENILE_ALT_S if yenile else service.XRAY_BAGLANTI_TAZE_S
            son = service.xray_baglanti_son(s, taze)
            if son is not None:
                return son, None
            return None, service.request_xray_baglanti(s, user)

    son, job_id = await run_in_threadpool(taze_ya_da_kuyruk)
    if son is not None:
        return {"hedef": hedef, "durum": "done", "baglanti": son}
    assert job_id is not None
    durum, sonuc, hata = await service.await_job(
        get_engine(), job_id, service.XRAY_BAGLANTI_BEKLEME_S
    )
    if durum == "done" and isinstance(sonuc, dict):
        return {"hedef": hedef, "durum": durum, "job_id": str(job_id), "baglanti": sonuc}
    if durum in ("failed", "cancelled"):
        raise HTTPException(502, f"Xray bağlantı kontrolü başarısız: {hata or durum}")
    response.status_code = 202
    return {"hedef": hedef, "durum": durum, "job_id": str(job_id), "baglanti": None}


@router.post("/publish")
async def publish(body: PublishIn, user: Yayinci, response: Response) -> dict[str, Any]:
    def kuyruga_al() -> uuid.UUID:
        with session_scope() as s:
            return service.request_publish(s, body.case_ids, user)

    job_id = await run_in_threadpool(kuyruga_al)
    durum, sonuc, hata = await service.await_job(get_engine(), job_id)
    if durum == "done":
        return {**(sonuc or {}), "job_id": str(job_id)}
    if durum in ("failed", "cancelled"):
        raise HTTPException(502, f"Yayın işi başarısız: {hata or durum}")
    response.status_code = 202
    return {
        "hedef": get_jira_settings().test_mgmt,
        "job_id": str(job_id),
        "durum": durum,
        "sonuclar": [],
        "mesaj": "Yayın kuyrukta; sonuç iş tamamlanınca case durumlarında görünür.",
    }


# IDE (Claude Code) kanalı: streamable HTTP MCP uç noktası (bearer token, yalnızca localhost).
router.add_route(MCP_PATH, mcp_asgi_app, methods=list(MCP_METHODS), include_in_schema=False)
