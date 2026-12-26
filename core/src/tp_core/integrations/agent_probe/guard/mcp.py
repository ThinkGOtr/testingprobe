"""MCP kanalı Guard'ı (v4.1 §5.4 "Kanca yerleşimi": MCP satırı; mod × kanal matrisi).

- Yalnız AP'li projede (`http` kipi) çalışır; Temel pakette ve REPLAY'de kanal değişmez.
- `get_requirement` çıktısı: gözlemde içerik DEĞİŞMEZ, yalnız `guard` bilgi
  alanı eklenir. Koruma modunda (`tp.mcp`): kayıt `block` (istisnasız) ya da kesin (yüksek/kritik)
  bulgu taşıyorsa gereksinim içeriği yerine uyarı döner. `guard_karar` satırı yoksa (story ön
  incelemeden geçmemiş) senkron kontrol yapılır; AP erişilemezse içerik yerine "denetim
  bekleniyor" uyarısı döner.
- `submit_draft_cases` girdisi (IDE'nin modeli yazdı): yerel T0a; koruma modunda kesin bulgu →
  red, diğer kiplerde bilgi alanı.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final

from tp_core.integrations.agent_probe.ap_kurulum import kurulum
from tp_core.integrations.agent_probe.guard import depo, motor, t0
from tp_core.integrations.agent_probe.guard.hazirla import PidUyusmazligi
from tp_core.integrations.agent_probe.guard.istemci import ApYapilandirmaHatasi
from tp_core.integrations.agent_probe.guard.kip import etkin_mod, guard_kipi, guard_model_kipi
from tp_core.ports import GuardRequest, GuardSegment

SYSTEM: Final = "tp.mcp"
UYARI_DURDU: Final = (
    "Bu gereksinim güvenlik kontrolünde durdu (Agent Probe, olay no {no}); içerik IDE kanalına "
    "verilmiyor. Ayrıntı ve sonraki adım: Testing Probe › gereksinim ayrıntısı."
)
UYARI_BEKLIYOR: Final = (
    "Agent Probe denetimi bekleniyor; içerik IDE kanalına verilmiyor. Biraz sonra yeniden deneyin."
)


def _bilgi(decision: str | None, mode: str, check_id: str | None) -> dict[str, Any]:
    return {
        "decision": decision,
        "mode": mode,
        "olay_no": check_id[-8:] if check_id else None,
    }


def get_requirement_guard(
    sonuc: Mapping[str, Any], *, gateway_mode: str | None = None
) -> dict[str, Any]:
    """`requirement_for_ide` çıktısını mod kuralına göre döndürür (bağlam projesinde)."""
    from tp_core.db import get_engine
    from tp_core.proje.baglam import mevcut_pid

    pid = mevcut_pid()
    ap = kurulum(pid)
    gm = gateway_mode or guard_model_kipi()
    kip = guard_kipi(pid, gateway_mode=gm, ap=ap)
    if kip != "http":
        return dict(sonuc)  # AP'siz projede (Temel paket) ve REPLAY'de kanal değişmez
    mode = etkin_mod(kip, ap, SYSTEM)
    rid = uuid.UUID(str(sonuc["requirement_id"]))
    kaynak_hash = str(sonuc.get("onaylanan_hash") or "")
    engine = get_engine()
    with engine.connect() as c:
        son = depo.son_karar(c, pid, rid, kaynak_hash) if kaynak_hash else None
        istisna = (
            depo.istisna_gecerli(c, pid, kaynak_hash, datetime.now(UTC)) if kaynak_hash else None
        )
    if son is None and mode == "enforce":
        istek = GuardRequest(
            project_id=pid,
            system=SYSTEM,
            channel="input",
            segments=[
                GuardSegment(
                    id=f"mcp:{sonuc.get('requirement_key')}:girdi"[:256],
                    text=str(sonuc.get("girdi") or ""),
                    source="jira",
                )
            ],
            context={"workflow": "mcp"},
            correlation={
                "content_hash": kaynak_hash or None,
                "requirement_ref": sonuc.get("requirement_key"),
            },
        )
        try:
            g = motor.guard_check(istek, gateway_mode=gm, ap=ap)
        except (ApYapilandirmaHatasi, PidUyusmazligi):
            g = None
        if g is None or g.erisilemedi:
            return _uyari(sonuc, UYARI_BEKLIYOR, _bilgi("denetlenmedi", mode, None))
        with engine.begin() as conn:
            depo.karar_yaz(
                conn,
                pid,
                requirement_id=rid,
                kaynak_hash=kaynak_hash or "yok",
                system=SYSTEM,
                karar=g.karar,
                mode=mode if g.karar.kaynak == "ap" else g.karar.mode,
            )
        with engine.connect() as c:
            son = depo.son_karar(c, pid, rid, kaynak_hash or "yok")
    if son is None:
        return {**sonuc, "guard": _bilgi(None, mode, None)}
    bilgi = _bilgi(son.decision, son.mode, son.check_id)
    if mode != "enforce" or istisna:
        return {**sonuc, "guard": bilgi}
    if son.decision == "denetlenmedi":
        return _uyari(sonuc, UYARI_BEKLIYOR, bilgi)
    kesin = any(
        isinstance(b, Mapping) and b.get("severity") in ("high", "critical") for b in son.bulgular
    )
    # Yalnız bağlayıcı engel "durdu"dur: `allow_quoted` (alıntılı güvenlik kuralı) ve `warn`
    # yüksek ciddiyetli bulgu taşısa da geçer (QA Ö-18; §10 adım 15).
    if son.decision == "block" or (
        kesin and son.kaynak == "ap" and son.decision not in ("allow", "allow_quoted", "warn")
    ):
        return _uyari(sonuc, UYARI_DURDU.format(no=bilgi["olay_no"] or "—"), bilgi)
    return {**sonuc, "guard": bilgi}


def _uyari(sonuc: Mapping[str, Any], metin: str, bilgi: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "requirement_id": sonuc.get("requirement_id"),
        "requirement_key": sonuc.get("requirement_key"),
        "durum": sonuc.get("durum"),
        "uyari": metin,
        "guard": dict(bilgi),
    }


class McpTaslakReddi(Exception):
    """Koruma modunda IDE taslağında kesin T0a bulgusu."""


def submit_guard(
    cases: Sequence[Any], ozet: Any, *, gateway_mode: str | None = None
) -> dict[str, Any] | None:
    """IDE taslaklarının yerel T0a denetimi. Korumada kesin bulgu → `McpTaslakReddi`; aksi bilgi."""
    from tp_core.proje.baglam import mevcut_pid

    pid = mevcut_pid()
    ap = kurulum(pid)
    kip = guard_kipi(pid, gateway_mode=gateway_mode or guard_model_kipi(), ap=ap)
    if kip != "http":
        return None
    mode = etkin_mod(kip, ap, SYSTEM)
    metin = json.dumps({"cases": list(cases or []), "ozet": ozet}, ensure_ascii=False, default=str)
    sonuc = t0.tara([("mcp:submit_draft_cases", metin)], "input")
    kodlar = sorted({f.check for f in sonuc.findings})
    if mode == "enforce" and any(f.severity in ("high", "critical") for f in sonuc.findings):
        raise McpTaslakReddi(
            "Taslaklar güvenlik kontrolünde durdu (" + ", ".join(kodlar) + "); gönderilmedi"
        )
    return {"decision": sonuc.decision, "mode": mode, "bulgu": kodlar}
