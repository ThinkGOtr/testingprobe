"""Guard yöntemlerinin kip bazında yürütülmesi (`guard_check`, `guard_mirror`).

- `tp`: Temel güvenlik paketi — yalnız yerel T0a (`kaynak='tp-t0'`, `mode='tp'`).
- `sim`: deterministik yerel T0 (`kaynak='sim'`, `check_id='SIM-…'`); REPLAY ve geliştirici kipi.
- `http`: `GuardClient.prepare()` + AP. Yerel T0a her durumda ayrıca çalışır (derin savunma) ve
  sonucu `GuardSonucu.yerel`'dedir. `403 consent_missing|not_installed` → yarış: o çağrı `tp`
  kipine düşer, denetim olayı yazılmaz.
- **`degraded` (kod-tur2 Ö2, §5.3):** koruma modundaki kanalda AP'nin `degraded` yanıtı bağlayıcı
  `allow` SAYILMAZ. Bütün kanallar (asistan, codegen, gateway ön kontrolü, asistan araç sonucu,
  gereksinim girdisi, telafi) bu tek noktadan geçer: sonuç `erisilemedi=True` + `degraded=<neden>`
  olur; kanal kendi "AP erişilemez, koruma" kuralını uygular (toplu: fail-defer; asistan: tp-gecit
  uyar+ ya da kesin T0 → engel; codegen: PR açılmaz; araç sonucu: kesin T0 → karantina).
  `degraded_reason=quota` ayrıca `kota=True`'dur: kanalın `on_degraded`'ı uygulanır (asistan ve
  asistan aracı: engel; toplu: bekletme ve kapatma — `defer_then_open` uygulanmaz).

`guard_check` kararı replay anahtarına girmez, record kipinde replay kaydına yazılmaz.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum
from tp_core.integrations.agent_probe.guard import t0
from tp_core.integrations.agent_probe.guard.hazirla import GuardClient
from tp_core.integrations.agent_probe.guard.istemci import (
    ApErisilemez,
    ApSozlesmeHatasi,
    ApYarisi,
    istemci,
)
from tp_core.integrations.agent_probe.guard.kip import GuardKipi, guard_kipi, sim_koruma
from tp_core.ports import GuardDecision, GuardEvent, GuardFinding, GuardMirrorResult, GuardRequest

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class GuardSonucu:
    """Kancaların gördüğü birleşik sonuç."""

    kip: GuardKipi
    karar: GuardDecision  # bağlayıcı adayı (http'de AP, diğerlerinde yerel)
    yerel: GuardDecision  # yerel T0a (her zaman)
    erisilemedi: bool = False  # http istendi ama AP'ye ulaşılamadı (ya da koruma + degraded)
    yaris: bool = False  # 403 consent_missing/not_installed
    degraded: str | None = None  # koruma modunda bağlayıcı sayılmayan degraded yanıtın nedeni
    ap_karar: GuardDecision | None = None  # degraded'da AP'nin (bağlayıcı olmayan) yanıtı

    @property
    def kota(self) -> bool:
        """Aktör/proje kotası kaynaklı degraded (§5.3: `on_degraded` uygulanır)."""
        return self.degraded == "quota"


def _segment_ciftleri(istek: GuardRequest) -> list[tuple[str, str]]:
    return [(s.id, s.text or "") for s in istek.segments if s.trust == "untrusted"]


def yerel_karar(istek: GuardRequest, *, kod: bool = False, sim: bool = False) -> GuardDecision:
    sonuc = t0.tara(_segment_ciftleri(istek), istek.channel, kod=kod)
    if sim:
        ozet = hashlib.sha256(
            "|".join(f"{a}:{b}" for a, b in _segment_ciftleri(istek)).encode()
        ).hexdigest()[:8]
        karar = sonuc.decision
        if sim_koruma() and any(
            f.severity in ("high", "critical") for f in sonuc.findings
        ):  # prova: koruma semantiğiyle AP `block` taklidi (kod-tur1 Ö5)
            karar = "block"
        return GuardDecision(
            decision=karar,
            kaynak="sim",
            mode="sim",
            check_id=f"SIM-{ozet}",
            findings=list(sonuc.findings),
        )
    return GuardDecision(
        decision=sonuc.decision, kaynak="tp-t0", mode="tp", findings=list(sonuc.findings)
    )


VARSAYILAN_BUTCE_MS = 15000  # AP toplu kanal bütçesi; budget_ms her istekte gönderilir (AP-G)


def _ap_karari(
    ap: ApKurulum, istek: GuardRequest, kod: bool, zaman_asimi_s: float | None
) -> tuple[GuardDecision, GuardDecision]:
    if istek.budget_ms is None:
        istek = istek.model_copy(update={"budget_ms": VARSAYILAN_BUTCE_MS})
    hazir = GuardClient().prepare(istek, kod=kod)
    yerel = GuardDecision(
        decision=hazir.t0.decision, kaynak="tp-t0", mode="tp", findings=list(hazir.t0.findings)
    )
    yanit = istemci().check(ap, hazir.istek, zaman_asimi_s=zaman_asimi_s)
    if any(f.check == "unknown_signal" for f in (yanit.findings or [])):
        # TP'nin sinyal kimlikleri AP'nin bildiği listeyle uyuşmuyor (sözleşme kayması).
        log.warning(
            "AP unknown_signal bulgusu (proje %s, %s): TP T0a sinyal kimlikleri AP ile uyuşmuyor",
            istek.project_id,
            istek.system,
        )
    karar = GuardDecision(
        decision=yanit.decision,
        kaynak="ap",
        mode=yanit.mode,
        check_id=yanit.check_id,
        policy_version=yanit.policy_version,
        scores=dict(yanit.scores or {}),
        findings=[
            GuardFinding(
                check=f.check,
                severity=f.severity,
                segment=f.segment,
                span=tuple(f.span) if f.span else None,
                hidden=f.hidden,
                tier=f.tier,
            )
            for f in (yanit.findings or [])
        ],
        degraded=yanit.degraded,
        degraded_reason=yanit.degraded_reason,
    )
    return karar, yerel


def guard_check(
    istek: GuardRequest,
    *,
    kod: bool = False,
    gateway_mode: str | None = None,
    zaman_asimi_s: float | None = None,
    ap: ApKurulum | None = None,
) -> GuardSonucu:
    """Kip çözümü + yürütme. `off` kipinde çağıran kancayı hiç çalıştırmamalıdır; yine de
    çağrılırsa yerel karar döner (asla AP'ye gidilmez)."""
    ap = ap or kurulum(istek.project_id)
    kip = guard_kipi(istek.project_id, gateway_mode=gateway_mode, ap=ap)
    if kip == "http" and ap.kanal_modu(istek.system) == "off":
        kip = "tp"  # kanal açıkça kapalı: AP'ye gidilmez, Temel paket (QA E-4)
    if kip in ("off", "tp"):
        y = yerel_karar(istek, kod=kod)
        return GuardSonucu(kip, y, y)
    if kip == "sim":
        y = yerel_karar(istek, kod=kod, sim=True)
        return GuardSonucu(kip, y, y)
    try:
        karar, yerel = _ap_karari(ap, istek, kod, zaman_asimi_s)
    except ApYarisi:
        y = yerel_karar(istek, kod=kod)
        return GuardSonucu("tp", y, y, yaris=True)
    except (ApErisilemez, ApSozlesmeHatasi) as exc:
        log.info("AP erişilemedi (proje %s): %s", istek.project_id, exc)
        y = yerel_karar(istek, kod=kod)
        return GuardSonucu(kip, y, y, erisilemedi=True)
    return bagli_sonuc(GuardSonucu(kip, karar, yerel), ap.kanal_modu(istek.system))


SIKI_KARARLAR: Final = frozenset({"block", "redact"})


def bagli_sonuc(sonuc: GuardSonucu, kanal_modu: str) -> GuardSonucu:
    """Koruma modunda `degraded` AP yanıtı bağlayıcı `allow` değildir (Ö2): erişilemez kuralına
    çevrilir (`erisilemedi=True`, `degraded=<neden>`; kota → `kota`). Gözlemde aynen döner (karar
    zaten bağlayıcı değildir; gereksinim girdisi satırı `degraded` işaretiyle yazar).

    Sıkı karar (`block`/`redact`) `degraded` olsa da bağlayıcıdır (kod-tur3 Y3-E1): AP bütçeye
    yetişmeyen hedefte bile engel bulduysa (ya da `t0b_fallback=block`) karar aynen döner ve
    tüketicinin `kaynak=ap` karantina/engel yolu çalışır. Erişilemez kuralı yalnız gevşek
    kararlara (`allow`, `allow_quoted`) uygulanır."""
    k = sonuc.karar
    if sonuc.erisilemedi or k.kaynak != "ap" or not k.degraded or kanal_modu != "enforce":
        return sonuc
    if k.decision in SIKI_KARARLAR:
        log.info(
            "AP degraded yanıtı (%s) sıkı karar taşıyor (%s): bağlayıcı (check %s)",
            k.degraded_reason or "budget",
            k.decision,
            k.check_id,
        )
        return sonuc
    neden = k.degraded_reason or "budget"
    log.info(
        "AP degraded yanıtı (%s) koruma modunda bağlayıcı sayılmadı (check %s)", neden, k.check_id
    )
    return GuardSonucu(
        sonuc.kip,
        sonuc.yerel,
        sonuc.yerel,
        erisilemedi=True,
        degraded=neden,
        ap_karar=k,
    )


def guard_mirror(
    olaylar: Sequence[GuardEvent], *, ap: ApKurulum | None = None, gateway_mode: str | None = None
) -> GuardMirrorResult:
    """Tek projelik olayları AP'ye yansıtır (`http`); diğer kiplerde no-op (kabul sayılır)."""
    if not olaylar:
        return GuardMirrorResult()
    pidler = {o.project_id for o in olaylar}
    if len(pidler) != 1:
        raise ValueError("guard_mirror tek projeye ait olaylar alır (proje başına gruplayın)")
    pid = next(iter(pidler))
    ap = ap or kurulum(pid)
    kip = guard_kipi(pid, gateway_mode=gateway_mode, ap=ap)
    if kip != "http":
        return GuardMirrorResult(accepted=len(olaylar))
    c = GuardClient()
    tel = [c.prepare_event(o) for o in olaylar]
    ack = istemci().events(ap, tel)
    return GuardMirrorResult(
        accepted=ack.accepted, duplicates=ack.duplicates, rejected=[r.id for r in ack.rejected]
    )
