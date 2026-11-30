"""Gereksinim girdisinin Guard segmentleri (§5.4 "Gereksinim girdisi" satırı).

Segmentler yapısal gönderilir: `jira:<key>:summary`, `jira:<key>:description`, `jira:<key>:ac[i]`;
PO cevapları ayrı segmentlerdir (`jira:<key>:po[i]`). Özellik katmanı kancası (ön inceleme) ve
`guard.telafi` aynı kurucuyu kullanır; böylece telafi aynı içeriği yeniden gönderir.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tp_core.ports import GuardRequest, GuardSegment

SISTEM_GEREKSINIM = "tp.requirement_review"


def _metin(deger: Any) -> str:
    if isinstance(deger, str):
        return deger
    if isinstance(deger, Mapping):
        return str(deger.get("metin") or deger.get("text") or deger.get("cevap") or "")
    return "" if deger is None else str(deger)


def gereksinim_istegi(
    pid: str,
    *,
    requirement_id: Any,
    anahtar: str | None,
    baslik: str,
    aciklama: str,
    kabul_kriterleri: Sequence[Any],
    po_cevaplari: Sequence[Any] = (),
    kaynak_hash: str,
    content_editors: Sequence[str] = (),
    system: str = SISTEM_GEREKSINIM,
    job_id: str | None = None,
) -> GuardRequest:
    kok = f"jira:{anahtar}" if anahtar else f"tp:{requirement_id}"
    segler = [
        GuardSegment(id=f"{kok}:summary", text=baslik or "", source="jira"),
        GuardSegment(id=f"{kok}:description", text=aciklama or "", source="jira"),
    ]
    segler += [
        GuardSegment(id=f"{kok}:ac[{i}]", text=_metin(ac), source="jira")
        for i, ac in enumerate(kabul_kriterleri or [])
        if _metin(ac)
    ]
    segler += [
        GuardSegment(id=f"{kok}:po[{i}]", text=_metin(c), source="jira")
        for i, c in enumerate(po_cevaplari or [])
        if _metin(c)
    ]
    baglam: dict[str, Any] = {"workflow": "requirement_review"}
    editorler = [e if e.startswith("jira:") else f"jira:{e}" for e in content_editors if e]
    if editorler:
        baglam["content_editors"] = editorler[:200]
    korelasyon: dict[str, Any] = {"content_hash": kaynak_hash}
    if anahtar:
        korelasyon["requirement_ref"] = anahtar
    if job_id:
        korelasyon["job_id"] = job_id
    return GuardRequest(
        project_id=pid,
        system=system,
        channel="input",
        segments=segler,
        context=baglam,
        correlation=korelasyon,
    )


def requirement_istegi(pid: str, req: Any, **kw: Any) -> GuardRequest:
    """ORM `Requirement` nesnesinden istek."""
    return gereksinim_istegi(
        pid,
        requirement_id=req.id,
        anahtar=req.jira_key,
        baslik=req.baslik,
        aciklama=req.aciklama,
        kabul_kriterleri=req.kabul_kriterleri or [],
        po_cevaplari=req.po_cevaplari or [],
        kaynak_hash=req.kaynak_hash,
        **kw,
    )
