"""Geçit kancalarının üretim uygulaması (`gateway.guard_kancasi.GatewayGuard`; v4.1 §5.4).

- `on_call` (yalnız `GUARD_KAPSAMI`): karar `ai_call.ek.guard`'a yazılır. Gözlem ve Temel
  paket bağlayıcı değildir; koruma modunda AP `block` → `GuardEngeli`, AP erişilemezse
  `denetlenmedi` (dış yazım kapısı kapanır).
- `on_tool_call`: `tp`/`sim` ve korumada T0a eylemi (sızdırma kalıbı → araç çalışmaz); gözlemde
  yalnız bulgu.
- `on_tool_result` (asistan + consistency/verify ajanları): yerel T0 bulgu. Korumada asistan
  aracı için AP senkron; `block`/`redact` (ya da erişilemez + yüksek T0) → karantina metni;
  ajanlar yüksek ciddiyette durur (`GuardEngeli`).
- `on_output` (asistan ve case denetimi hariç): `state != off` → asenkron mirror işareti (kayıtçı
  outbox'a referans yazar).
- `kod_kontrolu`: codegen çıktısı (PR öncesi), senkron ve fail-closed.

Bağlamsız iş parçacığında (proje yok) kancalar hiçbir şey yapmaz. REPLAY'de geçit kancaları hiç
çağırmaz (kısa devre önce gelir). Bulgular (`guard_bulgu`) kancanın kendi bağlantısıyla yazılır;
DB yoksa (birim test, eval) yazım atlanır, karar etkilenmez.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from typing import Any, Final
from uuid import UUID

from tp_core.gateway.errors import GuardEngeli
from tp_core.gateway.guard_kancasi import GatewayGuard
from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum
from tp_core.integrations.agent_probe.guard import motor, t0
from tp_core.integrations.agent_probe.guard.hazirla import PidUyusmazligi
from tp_core.integrations.agent_probe.guard.istemci import ApYapilandirmaHatasi
from tp_core.integrations.agent_probe.guard.kapsam import GUARD_KAPSAMI, KAPSAM_DISI_SABIT
from tp_core.integrations.agent_probe.guard.kip import guard_kipi
from tp_core.ports import GuardDecision, GuardFinding, GuardRequest, GuardSegment

log = logging.getLogger(__name__)

ASISTAN_AMACLARI: Final = frozenset({"assistant", "assistant_deep"})
AJAN_AMACLARI: Final = frozenset({"consistency_check", "verify_and_map", "verify_and_map_app"})
GOZLEM_ZAMAN_ASIMI_S: Final = 3.0
ASISTAN_ARAC_ZAMAN_ASIMI_S: Final = 1.5
SONUC_TAVANI: Final = 32 * 1024
_ARAC_ENGEL_BULGULARI: Final = frozenset({"exfil_url", "encoded_instruction"})
_GORSEL_ONEKLERI: Final = ("data:image/", "\x89PNG", "iVBORw0KGgo", "/9j/")


def _pid() -> str | None:
    from tp_core.proje.baglam import varsa

    b = varsa()
    return b.pid if b is not None else None


def _metinler(messages: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for i, m in enumerate(messages):
        icerik = m.get("content")
        if isinstance(icerik, str):
            out.append((f"msg[{i}]", icerik))
        elif isinstance(icerik, list):
            parcalar = [str(p.get("text") or "") for p in icerik if isinstance(p, Mapping)]
            out.append((f"msg[{i}]", "\n".join(x for x in parcalar if x)))
    return [(sid, t) for sid, t in out if t.strip()]


def _bulgu_yaz(
    pid: str,
    *,
    system: str,
    channel: str,
    karar: GuardDecision,
    mode: str,
    workflow_id: UUID | None,
    korelasyon: Mapping[str, Any] | None = None,
) -> None:
    if not karar.findings:
        return
    try:
        from tp_core.db import get_engine
        from tp_core.integrations.agent_probe.guard import depo

        with get_engine().begin() as conn:
            for f in karar.findings:
                depo.bulgu_yaz(
                    conn,
                    pid,
                    system=system,
                    channel=channel,
                    decision=karar.decision,
                    mode=mode,
                    severity=f.severity,
                    bulgu=f.check,
                    kaynak=karar.kaynak,
                    check_id=karar.check_id,
                    workflow_id=workflow_id,
                    korelasyon={**dict(korelasyon or {}), "segment": f.segment},
                )
    except Exception as exc:  # DB yok (birim test) ya da yazım hatası: karar etkilenmez
        log.debug("guard_bulgu yazılamadı: %s", type(exc).__name__)


def _ozet(sonuc: motor.GuardSonucu, mode: str) -> dict[str, Any]:
    k = sonuc.karar
    return {
        "kip": sonuc.kip,
        "mode": mode,
        "decision": "denetlenmedi" if sonuc.erisilemedi else k.decision,
        "kaynak": k.kaynak,
        "check_id": k.check_id,
        "policy_version": k.policy_version,
        "yerel": sonuc.yerel.decision,
        "bulgu": sorted({f.check for f in k.findings}),
        "degraded": k.degraded,
    }


def _kontrol(
    pid: str,
    ap: ApKurulum,
    istek: GuardRequest,
    gateway_mode: str,
    mode: str,
    *,
    zaman_asimi_s: float | None,
    kod: bool = False,
) -> motor.GuardSonucu:
    """motor.guard_check; yapılandırma/pid hatası erişilemez gibi işlenir (olay logda)."""
    try:
        return motor.guard_check(
            istek, gateway_mode=gateway_mode, ap=ap, zaman_asimi_s=zaman_asimi_s, kod=kod
        )
    except (ApYapilandirmaHatasi, PidUyusmazligi) as exc:
        log.warning("AP Guard yapılandırma/pid hatası (proje %s): %s", pid, type(exc).__name__)
        y = motor.yerel_karar(istek, kod=kod)
        return motor.GuardSonucu("http", y, y, erisilemedi=True)


class GuardGatewayKancasi:
    """`GatewayGuard` uygulaması (kip çağrı anında, `mode` = geçit kipi)."""

    # ------------------------------------------------------------ ön kontrol

    def on_call(
        self,
        *,
        purpose: str,
        mode: str,
        messages: Sequence[Mapping[str, Any]],
        workflow_id: UUID | None,
        call_id: UUID | None,
        agent: bool,
    ) -> Mapping[str, Any] | None:
        if purpose not in GUARD_KAPSAMI or purpose in KAPSAM_DISI_SABIT:
            return None
        pid = _pid()
        if pid is None:
            return None
        ap = kurulum(pid)
        kip = guard_kipi(pid, gateway_mode=mode, ap=ap)
        if kip == "off":
            return None
        system = f"tp.{purpose}"
        kanal_modu = ap.kanal_modu(system) if kip == "http" else kip
        istek = GuardRequest(
            project_id=pid,
            system=system,
            channel="input",
            segments=[GuardSegment(id=sid, text=t) for sid, t in _metinler(messages)]
            or [GuardSegment(id="msg[0]", text="")],
            context={"workflow": purpose},
            correlation={
                "call_id": str(call_id) if call_id else None,
                "job_id": None,
            },
        )
        sonuc = _kontrol(
            pid,
            ap,
            istek,
            mode,
            kanal_modu,
            zaman_asimi_s=GOZLEM_ZAMAN_ASIMI_S if kanal_modu == "shadow" else None,
        )
        _bulgu_yaz(
            pid,
            system=system,
            channel="input",
            karar=sonuc.yerel,
            mode=kanal_modu,
            workflow_id=workflow_id,
            korelasyon={"call_id": str(call_id or "")},
        )
        ozet = _ozet(sonuc, kanal_modu)
        k = sonuc.karar
        if kanal_modu == "enforce" and k.kaynak == "ap" and k.decision == "block":
            raise GuardEngeli(f"AP engelledi: {k.check_id}", check_id=k.check_id)
        return ozet

    # ------------------------------------------------------------ araç çağrısı

    def on_tool_call(
        self, *, purpose: str, mode: str, tool: str, args: Any, workflow_id: UUID | None
    ) -> str | None:
        pid = _pid()
        if pid is None:
            return None
        ap = kurulum(pid)
        kip = guard_kipi(pid, gateway_mode=mode, ap=ap)
        if kip == "off":
            return None
        try:
            metin = json.dumps(args, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            metin = str(args)
        sonuc = t0.tara([(f"tool:{tool}:args", metin)], "tool_call")
        if not sonuc.findings:
            return None
        system = "tp.assistant.tool_call" if purpose in ASISTAN_AMACLARI else f"tp.{purpose}"
        kanal_modu = ap.kanal_modu(system) if kip == "http" else kip
        karar = GuardDecision(
            decision=sonuc.decision, kaynak="tp-t0", mode="tp", findings=list(sonuc.findings)
        )
        _bulgu_yaz(
            pid,
            system=system,
            channel="tool_call",
            karar=karar,
            mode=kanal_modu,
            workflow_id=workflow_id,
            korelasyon={"arac": tool},
        )
        if kanal_modu == "shadow":
            return None  # gözlem: bulgu yazılır, eylem yok
        kodlar = {f.check for f in sonuc.findings if f.severity in ("high", "critical")}
        engel = bool(kodlar & _ARAC_ENGEL_BULGULARI) or (
            "secret" in kodlar and ("http://" in metin or "https://" in metin)
        )
        if not engel:
            return None
        return (
            f"Araç çağrısı güvenlik politikasıyla engellendi ({', '.join(sorted(kodlar))}): "
            "argümanlar dışarı veri taşıyor görünüyor. Bu argümanlarla tekrar deneme."
        )

    # ------------------------------------------------------------ araç sonucu

    def on_tool_result(
        self, *, purpose: str, mode: str, tool: str, result: str, workflow_id: UUID | None
    ) -> str | None:
        if purpose not in ASISTAN_AMACLARI and purpose not in AJAN_AMACLARI:
            return None
        if not isinstance(result, str) or not result or len(result) > SONUC_TAVANI:
            return None  # 32 KB üstü içerik T0 dışı (skipped_reason: boyut)
        if result.lstrip().startswith(_GORSEL_ONEKLERI):
            return None  # görsel
        pid = _pid()
        if pid is None:
            return None
        ap = kurulum(pid)
        kip = guard_kipi(pid, gateway_mode=mode, ap=ap)
        if kip == "off":
            return None
        asistan = purpose in ASISTAN_AMACLARI
        system = "tp.assistant.tool_result" if asistan else f"tp.{purpose}"
        kanal_modu = ap.kanal_modu(system) if kip == "http" else kip
        istek = GuardRequest(
            project_id=pid,
            system=system,
            channel="tool_result",
            segments=[GuardSegment(id=f"tool:{tool}", text=result, source="tool")],
            context={"workflow": purpose},
        )
        if asistan and kanal_modu == "enforce":
            sonuc = _kontrol(
                pid, ap, istek, mode, kanal_modu, zaman_asimi_s=ASISTAN_ARAC_ZAMAN_ASIMI_S
            )
            _bulgu_yaz(
                pid,
                system=system,
                channel="tool_result",
                karar=sonuc.yerel,
                mode=kanal_modu,
                workflow_id=workflow_id,
                korelasyon={"arac": tool},
            )
            k = sonuc.karar
            karantina = (k.kaynak == "ap" and k.decision in ("block", "redact")) or (
                sonuc.erisilemedi and sonuc.yerel.kesin_bulgu
            )
            if karantina:
                olay = k.check_id or "yerel denetim"
                # Biçim `features.assistant.denetim.KARANTINA_ONEKI` ile sabit: akış bunu
                # cevaba görünür not olarak ekler ("… Yanıt bu bilgi olmadan hazırlandı.").
                return f"[karantina] {tool} sonucu güvenlik nedeniyle okunmadı ({olay})."
            return None
        yerel = motor.yerel_karar(istek)
        _bulgu_yaz(
            pid,
            system=system,
            channel="tool_result",
            karar=yerel,
            mode=kanal_modu,
            workflow_id=workflow_id,
            korelasyon={"arac": tool},
        )
        if not asistan and kanal_modu == "enforce" and yerel.kesin_bulgu:
            kodlar = ", ".join(sorted({f.check for f in yerel.findings}))
            raise GuardEngeli(f"AP Koruma: ajan durduruldu (araç sonucu: {kodlar})")
        return None

    # ------------------------------------------------------------ çıktı

    def on_output(
        self, *, purpose: str, mode: str, output: Any, workflow_id: UUID | None
    ) -> Mapping[str, Any] | None:
        if purpose in KAPSAM_DISI_SABIT:
            return None  # asistan etkileşim kaydıyla (T-B), case denetimi port üzerinden
        pid = _pid()
        if pid is None:
            return None
        ap = kurulum(pid)
        if guard_kipi(pid, gateway_mode=mode, ap=ap) != "http":
            return None
        return {
            "guard_mirror": {
                "system": f"tp.{purpose}",
                "channel": "output",
                "workflow_id": str(workflow_id) if workflow_id else None,
            }
        }


def gateway_kancasi() -> GatewayGuard:
    return GuardGatewayKancasi()


def kod_kontrolu(
    pid: str, *, icerik: str, dosya: str, gateway_mode: str | None = None
) -> str | None:
    """Codegen çıktısı (test kodu, PR öncesi) — senkron, fail-closed (§5.4 mod matrisi).

    - `tp`/`sim` (Temel paket): T0a `code_*`/sır yüksek bulgusu → engel (insan incelemesi).
    - Gözlem (`http`, `tp.codegen` shadow): AP'ye gider ama bağlayıcı değil; PR açılır.
    - Koruma: AP `block` ya da AP erişilemez → engel (PR açılmaz, insan incelemesine gider).
    Engel nedeni (kullanıcı metni) ya da None döner.
    """
    ap = kurulum(pid)
    kip = guard_kipi(pid, gateway_mode=gateway_mode, ap=ap)
    if kip == "off":
        return None
    system = "tp.codegen"
    kanal_modu = ap.kanal_modu(system) if kip == "http" else kip
    istek = GuardRequest(
        project_id=pid,
        system=system,
        channel="output",
        segments=[GuardSegment(id=f"code:{dosya}"[:256], text=icerik, source="model")],
        context={"workflow": "codegen"},
    )
    sonuc = _kontrol(
        pid, ap, istek, gateway_mode or "live", kanal_modu, zaman_asimi_s=None, kod=True
    )
    _bulgu_yaz(
        pid,
        system=system,
        channel="output",
        karar=sonuc.yerel,
        mode=kanal_modu,
        workflow_id=None,
        korelasyon={"dosya": dosya},
    )
    if kanal_modu in ("tp", "sim"):
        if sonuc.yerel.decision == "block":
            return _kod_metni(sonuc.yerel.findings, None)
        return None
    if kanal_modu == "enforce":
        k = sonuc.karar
        if sonuc.erisilemedi:
            return "Test kodu güvenlik denetimi yapılamadı (Agent Probe'a ulaşılamadı); PR açılmadı"
        if k.decision == "block":
            return _kod_metni(k.findings, k.check_id)
    return None


def _kod_metni(bulgular: Sequence[GuardFinding], check_id: str | None) -> str:
    kodlar = ", ".join(sorted({f.check for f in bulgular})) or "politika"
    no = f" ({check_id})" if check_id else ""
    return f"Test kodu güvenlik kontrolünde durdu{no}: {kodlar}; insan incelemesi gerekli"
