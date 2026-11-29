"""Guard kip çözümü — yöntem bazında, proje bağlamında, çağrı anında (§5.4).

| Koşul | Kip |
|---|---|
| eval koşusu (`guard_kapali()` içinde / `build_gateway(guard=None)`) | `off` (hiç çalışmaz) |
| geçit `replay` kipinde ya da `TP_AGENT_PROBE=sim` | `sim` (deterministik yerel T0) |
| `installs.ap.state != off` ve AP kurulu/onaylı | `http` (AP; yerel T0a da çalışır) |
| diğer | `tp` (Temel güvenlik paketi: yalnız yerel T0a) |

Guard kararı replay anahtarına ve `input_hash`'e **girmez**; record kipinde kayda yazılmaz.
"""

from __future__ import annotations

import contextvars
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum

GuardKipi = Literal["off", "sim", "tp", "http"]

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


def model_kipi() -> str:
    """Süreç geneli geçit kipi (`TP_MODEL_MODE`; auto → anahtar varsa live, yoksa replay)."""
    from tp_core.gateway.config import GatewaySettings, resolve_mode

    return resolve_mode(GatewaySettings())


def guard_kipi(
    pid: str, *, gateway_mode: str | None = None, ap: ApKurulum | None = None
) -> GuardKipi:
    if _KAPALI.get():
        return "off"
    if (os.environ.get("TP_AGENT_PROBE") or "").strip().lower() == "sim":
        return "sim"
    gm = gateway_mode or model_kipi()
    if gm == "replay":
        return "sim"
    k = ap or kurulum(pid)
    return "http" if k.guard_acik else "tp"
