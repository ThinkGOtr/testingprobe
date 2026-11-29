"""Geçit kancalarının üretim uygulaması (`gateway.guard_kancasi.GatewayGuard`).

Şerit T-A1 doldurur: `on_call` (`GUARD_KAPSAMI`), araç çağrısı/sonucu, çıktı (asenkron mirror
işareti + codegen senkron). Temel iskelet: hiçbir şey yapmaz (NoOp); geçit davranışı değişmez.
"""

from __future__ import annotations

from tp_core.gateway.guard_kancasi import GatewayGuard, NoOpGuard


def gateway_kancasi() -> GatewayGuard:
    return NoOpGuard()
