"""Guard kip çözümü — yöntem bazında, proje bağlamında, çağrı anında (§5.4).

| Koşul | Kip |
|---|---|
| eval koşusu (`guard_kapali()` içinde / `build_gateway(guard=None)`) | `off` (hiç çalışmaz) |
| `TP_AGENT_PROBE=sim` (açık geliştirici/prova ayarı) | `sim` (deterministik yerel T0) |
| çağıran geçit kipini `replay` diye **açıkça** verdiyse (pipeline LLM kancaları) | `sim` |
| `installs.ap.state != off` ve AP kurulu/onaylı | `http` (AP; yerel T0a da çalışır) |
| diğer | `tp` (Temel güvenlik paketi: yalnız yerel T0a) |

Kanal modu (`etkin_mod`): `http` kipinde `modes[system]`; kanal açıkça `off` ise o kanal için
`tp` (Temel paket: yalnız yerel T0a, AP'ye gidilmez, `guard_karar.mode='tp'`). `sim` kipinde
`TP_AP_SIM_MODE=enforce` ise sim kararı koruma gibi bağlayıcıdır (prova senaryosu; kod-tur1 Ö5).

Guard kararı replay anahtarına ve `input_hash`'e **girmez**; record kipinde kayda yazılmaz.

**Köprü kipi pipeline model kipinden ayrıdır (canlı duman 4, E-1).** `gateway_mode` verilmezse
süreç geneli `TP_MODEL_MODE` OKUNMAZ: AP köprüsü (`guard.mirror` outbox/feed, `motor.guard_mirror`)
ve kendi model kipiyle (`TP_ASISTAN_MODEL_MODE`) koşan asistan kanalı yalnız kurulum bilgisine
göre `http`/`tp` olur. `replay → sim` yalnız geçit kipini açıkça geçiren pipeline kancalarında
kalır (ön/son kontrol, gereksinim girdisi, codegen, MCP): REPLAY koşusunda o kancalar AP'ye
gitmez, outbox'a yazmaz ve karar deterministiktir (golden/eval provaları değişmez). Köprüyü
sim'e almak için tek açık ayar `TP_AGENT_PROBE=sim`; boş/`tp` değer sim DEĞİLDİR (varsayılan).
"""

from __future__ import annotations

import contextvars
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum

GuardKipi = Literal["off", "sim", "tp", "http"]
EtkinMod = Literal["tp", "sim", "shadow", "enforce"]

_KAPALI: contextvars.ContextVar[bool] = contextvars.ContextVar("tp_guard_kapali", default=False)


@contextmanager
def guard_kapali() -> Iterator[None]:
    """Eval/değerlendirme koşuları: bu blokta Guard kancaları çalışmaz (`off`)."""
    t = _KAPALI.set(True)
    try:
        yield
    finally:
        _KAPALI.reset(t)


def kapali_mi() -> bool:
    return _KAPALI.get()


def model_kipi() -> str | None:
    """Model çağrılarının etkin kipi (`live` | `replay` | `record`) ya da None (bilinmiyor).

    `gateway.kip.uretim_kipi`: core-api'de anahtar yoktur; `auto` eskiden burada her zaman
    `replay` çözülüyor, Guard `sim`'e, AP kaynağı `sim`'e düşüyordu (B1). Bilinmiyorsa None:
    çağıranlar yalnız açık `replay`'de sim'e geçer (koruma bilinmeyen kipte gevşemez)."""
    from tp_core.gateway.kip import uretim_kipi

    return uretim_kipi()


def guard_model_kipi() -> str | None:
    """Guard kararı (`sim`'e düşüş = koruma gevşer) için kip: yalnız bu sürecin KENDİ çözdüğü
    kip; çözemiyorsa (core-api `auto`) None → koruma açık kalır.

    Worker bildirimi burada kullanılmaz: paylaşılan DB'ye bağlanan başka bir worker (yerel,
    prova) "replay" yazarak core-api'deki MCP Guard'ını kapatamaz (B1 tur 2 güvenlik review'u).
    REPLAY provalarında `TP_MODEL_MODE=replay` iki süreçte de açıkça verilir → `sim` korunur."""
    from tp_core.gateway.kip import yerel_kip

    return yerel_kip()


def guard_kipi(
    pid: str, *, gateway_mode: str | None = None, ap: ApKurulum | None = None
) -> GuardKipi:
    if _KAPALI.get():
        return "off"
    if (os.environ.get("TP_AGENT_PROBE") or "").strip().lower() == "sim":
        return "sim"
    if gateway_mode == "replay":  # yalnız açıkça verilen geçit kipi (süreç kipine düşülmez)
        return "sim"
    k = ap or kurulum(pid)
    return "http" if k.guard_acik else "tp"


def etkin_mod(kip: str, ap: ApKurulum, system: str) -> EtkinMod:
    """Kanalın etkin modu: `http` → `modes[system]` (`off` → `tp`); diğer kipler aynen."""
    if kip == "http":
        m = ap.kanal_modu(system)
        return "tp" if m == "off" else m  # type: ignore[return-value]
    return kip  # type: ignore[return-value]


def sim_koruma() -> bool:
    """`sim` kipinde koruma semantiği (yalnız geliştirici/REPLAY provası).

    `TP_AP_SIM_MODE=enforce` ile açılır."""
    return (os.environ.get("TP_AP_SIM_MODE") or "").strip().lower() == "enforce"


def baglayici(mode: str) -> bool:
    """Bu moddaki karar iş akışını durdurabilir mi (koruma ya da sim-koruma)."""
    return mode == "enforce" or (mode == "sim" and sim_koruma())
