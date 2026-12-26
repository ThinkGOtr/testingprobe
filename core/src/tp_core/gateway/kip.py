"""Modeli çağıran sürecin (core-worker) etkin kipi — modeli çağırmayan süreçlerden de (core-api).

Sorun (B1, 2026-12-26 canlı E2E): `TP_MODEL_MODE=auto` her süreçte `resolve_mode` ile çözülür ve
"bu süreçte `ANTHROPIC_API_KEY` var mı?" sorusuna bağlıdır. Anahtar bilinçli olarak yalnız
core-worker'dadır (sırlar API'ye taşınmaz); core-api `auto`'yu her zaman `replay` çözer. Bu yüzden
API'de verilen "hangi kipte üretilecek?" kararları (REPLAY temel durum engeli, REPLAY rozeti, AP
kaynak/Guard kipi) canlı kurulumda yanlış olur.

`uretim_kipi()`:

| Süreç durumu | Sonuç |
|---|---|
| `TP_MODEL_MODE` açıkça `live`/`replay`/`record` | o kip (`resolve_mode`; iki süreç de aynı) |
| `auto` + bu süreçte anahtar var (core-worker) | `live` (`resolve_mode`) |
| `auto` + anahtar yok (core-api) | core-worker'ın son açılış bildirimi (`worker.model_mode`) |
| bildirim yok / okunamadı | `None` — bilinmiyor; çağıran engellemez, açıkça uyarır |

Bildirim süreç içinde kısa süre önbelleğe alınır (`TP_MODEL_KIPI_ONBELLEK_S`, varsayılan 30 sn;
0 → önbellek yok): her istekte DB sorgusu olmasın. Bildirim worker açılışında yazılır; kip env'den
okunduğu ve env değişikliği konteyneri yeniden başlattığı için açılış bildirimi yeterlidir.
Yalnız başarılı okumalar önbelleğe alınır (DB hatası sonraki çağrıda yeniden denenir).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from tp_core.gateway.config import EffectiveMode, GatewaySettings, resolve_mode

log = logging.getLogger(__name__)

# `features/demo/service.py` `MODEL_DURUMU_EYLEM` ile aynı; sorguda sabit (kısmi indeks, 0030).
WORKER_KIP_EYLEMI = "worker.model_mode"
_GECERLI: frozenset[str] = frozenset({"live", "replay", "record"})

_ONBELLEK: dict[str, tuple[float, dict[str, Any] | None]] = {}
_KILIT = threading.Lock()


def _onbellek_suresi() -> float:
    try:
        return max(0.0, float(os.environ.get("TP_MODEL_KIPI_ONBELLEK_S", "30")))
    except ValueError:
        return 30.0


def onbellegi_temizle() -> None:
    """Testler ve worker bildirimi sonrası (aynı süreçte) için."""
    with _KILIT:
        _ONBELLEK.clear()


def _pid() -> str | None:
    from tp_core.proje.baglam import varsa

    b = varsa()
    return b.pid if b is not None else None


def _bildirim_sorgula(pid: str | None) -> dict[str, Any] | None:
    """Son `worker.model_mode` bildirimi: kurulum zinciri ya da (açılış kancası proje başına
    koştuysa) bağlamdaki projenin zinciri; en yenisi geçerli. `{mod, zaman}` ya da None."""
    from sqlalchemy import text

    from tp_core.db import get_engine
    from tp_core.proje.baglam import KURULUM

    projeler = [KURULUM] if pid in (None, KURULUM) else [pid, KURULUM]
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT ozet->>'mod', zaman FROM audit_event "
                f"WHERE eylem = '{WORKER_KIP_EYLEMI}' AND project_id = ANY(:pids) "
                "ORDER BY id DESC LIMIT 1"
            ),
            {"pids": projeler},
        ).first()
    if row is None or row[0] not in _GECERLI:
        return None
    zaman = row[1]
    return {"mod": row[0], "zaman": zaman.isoformat() if hasattr(zaman, "isoformat") else zaman}


def worker_bildirimi() -> dict[str, Any] | None:
    """core-worker'ın son kip bildirimi (`{mod, zaman}`), yoksa ya da okunamazsa None."""
    pid = _pid()
    anahtar = pid or ""
    sure = _onbellek_suresi()
    simdi = time.monotonic()
    if sure > 0:
        with _KILIT:
            kayit = _ONBELLEK.get(anahtar)
        if kayit is not None and simdi - kayit[0] < sure:
            return kayit[1]
    try:
        deger = _bildirim_sorgula(pid)
    except Exception as exc:
        log.warning("Worker model kipi bildirimi okunamadı: %s", type(exc).__name__)
        return None
    if sure > 0:
        with _KILIT:
            _ONBELLEK[anahtar] = (simdi, deger)
    return deger


def surec_kendisi_cozer(settings: GatewaySettings) -> bool:
    """Bu süreç kipi kendisi doğru çözebilir mi?

    Açık kip (`live`/`replay`/`record`), anahtar bu süreçte ya da yetkili süreç (core-worker,
    `TP_BAGLANTI_TOKENI=1`): modeli bu süreç çağırır, `resolve_mode` gerçeği söyler. Worker'da
    bildirime hiç bakılmaz — proje kapsamlı anahtarı olmayan bir projede (env T/A/P süzgeci)
    `replay` doğru cevaptır, kurulum geneli bildirim onu `live`'a çevirmemeli."""
    if settings.model_mode != "auto":
        return True
    key = settings.anthropic_api_key
    if key and key.get_secret_value():
        return True
    from tp_core.home_config.baglanti import yetkili_surec

    return yetkili_surec()


def uretim_kipi() -> EffectiveMode | None:
    """Model çağrılarının etkin kipi (`live` | `replay` | `record`) ya da None (bilinmiyor)."""
    try:
        gs = GatewaySettings()
    except Exception as exc:
        log.warning("Geçit yapılandırması okunamadı: %s", type(exc).__name__)
        return None
    if surec_kendisi_cozer(gs):
        return resolve_mode(gs)
    bildirim = worker_bildirimi()
    if bildirim is None:
        return None
    mod = bildirim["mod"]
    return mod if mod in _GECERLI else None  # type: ignore[return-value]
