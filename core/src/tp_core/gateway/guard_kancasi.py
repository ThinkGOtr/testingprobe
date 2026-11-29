"""Model geçidinin AP Guard kanca arayüzü (v4.1 §5.4 "Kanca yerleşimi").

Geçit bu arayüzü bilir, uygulamasını bilmez (`integrations.agent_probe.guard.kancalar`).

- `on_call`: `call` / `run_agent` içinde `_key_material`, `_prior` (tamamlanmış çağrı) ve REPLAY
  kısa devrelerinden SONRA, `budget.check`'ten ÖNCE. Dönüş `ai_call.ek.guard` alanıdır;
  `GuardEngeli` / `GuardErtele` yükseltebilir.
- `on_tool_call`: ajan aracı çalışmadan önce; engel metni dönerse araç çalışmaz.
- `on_tool_result`: `_execute` sonrası, maskelemeden önce; karantina metni yerine konur.
- `on_output`: son çıktı kaydından önce, geri açma ÖNCESİ (maskeli); satırın `ek`ine eklenecek
  alanlar (ör. outbox işareti `guard_mirror`).

Değişmezler: REPLAY kipinde kanca çağrılmaz; kanca kararı replay anahtarına, `input_hash`'e ve
replay kaydına girmez; tamamlanmış çağrı yeniden denetlenmez; eval geçidi kancasızdır.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable
from uuid import UUID


@runtime_checkable
class GatewayGuard(Protocol):
    def on_call(
        self,
        *,
        purpose: str,
        mode: str,
        messages: Sequence[Mapping[str, Any]],
        workflow_id: UUID | None,
        call_id: UUID | None,
        agent: bool,
    ) -> Mapping[str, Any] | None: ...

    def on_tool_call(
        self, *, purpose: str, mode: str, tool: str, args: Any, workflow_id: UUID | None
    ) -> str | None: ...

    def on_tool_result(
        self, *, purpose: str, mode: str, tool: str, result: str, workflow_id: UUID | None
    ) -> str | None: ...

    def on_output(
        self, *, purpose: str, mode: str, output: Any, workflow_id: UUID | None
    ) -> Mapping[str, Any] | None: ...


class NoOpGuard:
    """Hiçbir şey yapmayan kanca (testler; açıkça kapatma)."""

    def on_call(self, **_: Any) -> None:
        return None

    def on_tool_call(self, **_: Any) -> None:
        return None

    def on_tool_result(self, **_: Any) -> None:
        return None

    def on_output(self, **_: Any) -> None:
        return None
