"""Modeli çağıran sürecin (core-worker) etkin kipi — modeli çağırmayan süreçlerden de (core-api).

Sorun (B1, 2026-12-26 canlı E2E): `TP_MODEL_MODE=auto` her süreçte `resolve_mode` ile çözülür ve
"bu süreçte `ANTHROPIC_API_KEY` var mı?" sorusuna bağlıdır. Anahtar bilinçli olarak yalnız
core-worker'dadır (sırlar API'ye taşınmaz); core-api `auto`'yu her zaman `replay` çözer. Bu yüzden
API'de verilen "hangi kipte üretilecek?" kararları (REPLAY temel durum engeli, REPLAY rozeti, AP
ajan testi kaynağı) canlı kurulumda yanlış olur.

`uretim_kipi()`:

| Süreç durumu | Sonuç |
|---|---|
| `TP_MODEL_MODE` açıkça `live`/`replay`/`record` | o kip (`resolve_mode`; iki süreç de aynı) |
| `auto` + anahtar bu süreçte ya da yetkili süreç (core-worker) | `resolve_mode` (yerel gerçek) |
| `auto` + anahtar yok (core-api) | core-worker'ın açılış bildirimi (`worker.model_mode`) |
| bildirim yok / okunamadı | `None` — bilinmiyor; çağıran engellemez, açıkça uyarır |

Bildirim proje başınadır: worker açılış kancası her etkin projenin bağlamında koşar ve kipi o
projenin anahtarıyla çözer (varsayılan dışı projede env T/A/P adları süzülür). Okuma önce
bağlamdaki projenin kaydına bakar; yoksa kurulum geneli (`_kurulum`, eski sürüm) kayda düşer.

Güvenlik: bildirim yalnız bilgi/UX kararlarında (etiket, REPLAY temel durum engeli, ajan testi
kaynağı) kullanılır. AP Guard'ın `sim`'e düşmesi (koruma gevşer) bildirimden türetilmez —
`guard/kip.guard_model_kipi` yalnız sürecin kendi çözdüğü kipi kullanır; paylaşılan DB'ye bağlanan
başka bir worker (yerel/prova) "replay" yazarak korumayı kapatamaz.

Bildirim süreç içinde kısa süre önbelleğe alınır (`TP_MODEL_KIPI_ONBELLEK_S`, varsayılan 30 sn;
0 → önbellek yok; en çok 300): her istekte DB sorgusu olmasın. Kip env'den okunur ve env
değişikliği konteyneri yeniden başlatır; açılış bildirimi yeterlidir. Yalnız başarılı okumalar
önbelleğe alınır (DB hatası ya da kayıt yokluğu sonraki çağrıda yeniden denenir).
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from typing import Any

from tp_core.gateway.config import EffectiveMode, GatewaySettings, resolve_mode

log = logging.getLogger(__name__)

# `features/demo/service.py` `MODEL_DURUMU_EYLEM` ile aynı; sorguda sabit (kısmi indeks, 0030).
WORKER_KIP_EYLEMI = "worker.model_mode"
_GECERLI: frozenset[str] = frozenset({"live", "replay", "record"})
_VARSAYILAN_SURE = 30.0
_EN_COK_SURE = 300.0

_ONBELLEK: dict[str, tuple[float, dict[str, Any] | None]] = {}
_KILIT = threading.Lock()


def _onbellek_suresi() -> float:
    try:
        sure = float(os.environ.get("TP_MODEL_KIPI_ONBELLEK_S", str(_VARSAYILAN_SURE)))
    except ValueError:
        return _VARSAYILAN_SURE
    if not math.isfinite(sure):
        return _VARSAYILAN_SURE
    return min(max(0.0, sure), _EN_COK_SURE)


def onbellegi_temizle() -> None:
    """Testler ve worker bildirimi sonrası (aynı süreçte) için."""
    with _KILIT:
        _ONBELLEK.clear()


def _pid() -> str | None:
    from tp_core.proje.baglam import varsa

    b = varsa()
    return b.pid if b is not None else None


def _bildirim_sorgula(pid: str | None) -> dict[str, Any] | None:
    """Bağlamdaki projenin son `worker.model_mode` bildirimi; yoksa kurulum geneli son bildirim.

    En yeni kazanmaz: projenin kendi kaydı varsa daha yeni bir kurulum kaydı onu ezmez (çok
    projeli kurulumda projeler farklı kipte olabilir). `{mod, zaman, kapsam}` ya da None."""
    from sqlalchemy import text

    from tp_core.db import get_engine
    from tp_core.proje.baglam import KURULUM

    sorgu = text(
        "SELECT ozet->>'mod', zaman FROM audit_event "
        f"WHERE eylem = '{WORKER_KIP_EYLEMI}' AND project_id = :pid "
        "ORDER BY id DESC LIMIT 1"
    )
    kapsamlar = [KURULUM] if pid in (None, KURULUM) else [pid, KURULUM]
    with get_engine().connect() as conn:
        for kapsam in kapsamlar:
            row = conn.execute(sorgu, {"pid": kapsam}).first()
            if row is None:
                continue
            if row[0] not in _GECERLI:
                return None
            zaman = row[1]
            return {
                "mod": row[0],
                "zaman": zaman.isoformat() if hasattr(zaman, "isoformat") else zaman,
                "kapsam": kapsam,
            }
    return None


def worker_bildirimi() -> dict[str, Any] | None:
    """core-worker'ın bu proje için son kip bildirimi (`{mod, zaman, kapsam}`) ya da None."""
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
    # Yalnız bulunan bildirim önbelleğe alınır: yeni kurulumda worker ilk kaydını yazınca API onu
    # hemen görsün ("bilinmiyor" 30 sn takılı kalmasın).
    if sure > 0 and deger is not None:
        with _KILIT:
            _ONBELLEK[anahtar] = (simdi, deger)
    return deger


def surec_kendisi_cozer(settings: GatewaySettings) -> bool:
    """Bu süreç kipi kendisi doğru çözebilir mi?

    Açık kip (`live`/`replay`/`record`), anahtar bu süreçte ya da yetkili süreç (core-worker,
    `TP_BAGLANTI_TOKENI=1`): modeli bu süreç çağırır, `resolve_mode` gerçeği söyler. Worker'da
    bildirime hiç bakılmaz — proje kapsamlı anahtarı olmayan bir projede (env T/A/P süzgeci)
    `replay` doğru cevaptır."""
    if settings.model_mode != "auto":
        return True
    key = settings.anthropic_api_key
    if key and key.get_secret_value():
        return True
    from tp_core.home_config.baglanti import yetkili_surec

    return yetkili_surec()


def yerel_kip() -> EffectiveMode | None:
    """Yalnız bu sürecin kendisinin çözebildiği kip; çözemiyorsa (core-api `auto`) None.

    Güvenlik kararları (AP Guard `sim`'e düşüşü) bunu kullanır: başka bir sürecin DB'ye yazdığı
    bildirim korumayı gevşetemez."""
    try:
        gs = GatewaySettings()
    except Exception as exc:
        log.warning("Geçit yapılandırması okunamadı: %s", type(exc).__name__)
        return None
    return resolve_mode(gs) if surec_kendisi_cozer(gs) else None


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
