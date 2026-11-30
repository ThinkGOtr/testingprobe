"""AP entegrasyonu bildirimleri — Home bildirim merkezi (`POST /v1/inbox`, CONTRACT v1.7, K15).

Yalnız uygulama içi; e-posta yok. Hata hiçbir zaman çağıranı etkilemez (loglanır). Alıcı
`tp:admin@<pid>`; `dedupe_key` saat dilimine bağlı (aynı devre saatte en çok bir bildirim).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import Any

log = logging.getLogger(__name__)

SABLON_DEVRE: str = "tp.ap_guard.circuit_open"
SABLON_YAPILANDIRMA: str = "tp.ap_guard.misconfigured"


def gonder(
    pid: str,
    template_key: str,
    *,
    params: Mapping[str, Any] | None = None,
    severity: str = "warning",
    dedupe_key: str | None = None,
    alicilar: tuple[str, ...] | None = None,
) -> bool:
    """Home'a bildirim yazar; yazıldıysa True. AI Probe kimliği kapalıysa (yerel kip) no-op."""
    try:
        from tp_core.auth import aiprobe
        from tp_core.auth.sessions import aiprobe_acik
        from tp_core.config import get_settings

        if not aiprobe_acik() or not get_settings().aiprobe_home_run_url:
            return False
        govde: dict[str, Any] = {
            "project": pid,
            "to": list(alicilar or (f"tp:admin@{pid}",)),
            "template_key": template_key,
            "params": dict(params or {}),
            "severity": severity,
        }
        if dedupe_key:
            govde["dedupe_key"] = dedupe_key
        r = aiprobe.home()._post("/v1/inbox", govde)
        if r.status_code >= 400:
            log.warning("Home bildirimi reddedildi: %s (%s)", r.status_code, template_key)
            return False
        return True
    except Exception as exc:
        log.warning("Home bildirimi yazılamadı (%s): %s", template_key, type(exc).__name__)
        return False


def devre_acildi(pid: str) -> None:
    """AP devre kesicisi açıldı (art arda 3 hata → 60 sn çağrı yok; §8.3a)."""
    saat = int(time.time() // 3600)
    gonder(
        pid,
        SABLON_DEVRE,
        params={"sure_s": 60},
        severity="warning",
        dedupe_key=f"ap-devre:{pid}:{saat}",
    )


def yapilandirma_hatasi(pid: str, durum: int, kod: str | None) -> None:
    """AP Guard ucu 401/404 döndü (Guard bağlanmamış ya da TP SA'sı tanınmıyor; SRE-E4) ya da
    TP SA ↔ org bağı tutmuyor (`403 cross_org` / `invalid_caller` / `sa_mismatch`; T3-Ö4).
    Saatte en çok bir bildirim (proje × durum)."""
    saat = int(time.time() // 3600)
    gonder(
        pid,
        SABLON_YAPILANDIRMA,
        params={"durum": durum, "kod": kod or ""},
        severity="error",
        dedupe_key=f"ap-yapilandirma:{pid}:{durum}:{saat}",
    )
