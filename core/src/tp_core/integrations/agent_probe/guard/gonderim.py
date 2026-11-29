"""Outbox gönderim kayıt defteri: outbox `tur`'u → tel kaydı kurucusu.

Outbox içerik değil referans tutar; gönderim anında kurucu kaynağı (ai_call, asistan_mesaj …)
okur, maskeler ve tel kaydını üretir. Kaynak silinmişse `None` döner → `guard_gonderildi.sonuc =
'skipped'` (§7 "TP sohbet içeriği": silinen mesaj gönderilmez).

- `guard_event` (ai_call / tool_call referansı) → `ports.GuardEvent` — T-A2 (`guard.mirror`).
- `interaction` (asistan_mesaj referansı) → `vendor.ap_contracts.evaluation.InteractionRecord` —
  T-B (asistan etkileşim kaydı; tek gönderim kuralı: asistan için guard_mirror'ın yerini alır).
- `silme` (asistan_mesaj referansı) → AP'ye içerik silme olayı — T-B.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import Connection

from tp_core.integrations.agent_probe.guard.depo import OutboxSatiri

Kurucu = Callable[[Connection, OutboxSatiri], Any | None]

KURUCULAR: dict[str, Kurucu] = {}


def kurucu_kaydet(tur: str) -> Callable[[Kurucu], Kurucu]:
    def kaydet(fn: Kurucu) -> Kurucu:
        mevcut = KURUCULAR.get(tur)
        if mevcut is not None and mevcut is not fn:
            raise ValueError(f"outbox kurucusu iki kez kaydedildi: {tur}")
        KURUCULAR[tur] = fn
        return fn

    return kaydet


# Kurucuyu kayıt eden modüller (içe aktarınca `kurucu_kaydet` çalışır).
_KURUCU_MODULLERI: tuple[str, ...] = ("tp_core.features.assistant.etkilesim",)


def kurucu(tur: str) -> Kurucu | None:
    """`tur` için kurucu (kayıt modüllerini gerekirse yükler)."""
    if tur not in KURUCULAR:
        import importlib

        for ad in _KURUCU_MODULLERI:
            importlib.import_module(ad)
    return KURUCULAR.get(tur)
