"""Projenin Agent Probe kurulum görünümü — K/H şeritlerine bağlı ADAPTÖR NOKTASI.

Kaynak (§5.4 kip çözümü, §8.0, §8.3a; CONTRACT v1.7, UYGULAMA-PLANI-R1 §6 rev2): Home etkin config
yanıtındaki salt okunur `installs.ap.{state, modes, observed_state, desired_state, consent,
guard_endpoint, eval_endpoint}` (H), `org.oid` ve `project.ai_systems` (K).

TP'nin tüm AP kip kararları **yalnız** `ApKurulumKaynagi` arayüzünden okunur:

- `HomeInstallsKaynagi` (varsayılan): projenin Home etkin config'inden (`home_config.durum.etkin`)
  `installs.ap` bloğunu proje bazında okur. Home config yoksa (`CONFIG_SOURCE=env`, geliştirici
  kipi) ya da yanıtta `installs` yoksa (geri doldurma öncesi) `EnvApKurulumKaynagi`'na düşer.
- `EnvApKurulumKaynagi`: bugünkü proje config görünümü (`proje.ayar`) — legacy anahtarlar:

| Alan | Legacy anahtar (proje görünümü) | Home |
|---|---|---|
| `state` | `TP_AP_GUARD_STATE` | `installs.ap.state` |
| `modes` | `TP_AP_MODES` (JSON nesne) | `installs.ap.modes` |
| `on_unavailable` | `TP_AP_ON_UNAVAILABLE` | (`installs.ap.on_unavailable`; yoksa legacy) |
| `onay` | `TP_AP_CONSENT` | `installs.ap.consent` |
| `ap_url` | `TP_AP_URL` | `installs.ap.guard_endpoint` kökü |
| `audience` | `TP_AP_AUDIENCE` (vars. `agent-probe`) | aynı |
| `ai_systems` | `TP_AP_AI_SYSTEMS` (JSON; geri dönüş) | `values["project.ai_systems"]` (K) |
| `org_id` | `AIPROBE_ORG_ID` | `org.oid` |
| `tp_assistant_bagli` | `TP_AP_TP_ASSISTANT_BAGLI` (geri dönüş) | tp-assistant kaydı (K) |

Kurallar:
- `state` onaysız projede **her zaman** `off`; Home `state`'i zaten
  `desired_state=enabled ∧ observed_state ∈ {setup, active} ∧ consent` değilse `off` yazar.
- Bilinmeyen `state`/mod değeri `off` sayılır (AP'ye gidilmez; Temel paket sürer). Legacy blok
  (`{state: on|off, source: legacy}`) Guard için `off`'tur.
- Okuma her çağrıda yapılır; AP etkinleşince kip değişimi config yenileme periyodu kadar sürer
  (≤60 sn, §8.3-18).
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal, Protocol, runtime_checkable

log = logging.getLogger(__name__)

GuardState = Literal["off", "shadow", "enforce_partial", "enforce"]
KanalModu = Literal["off", "shadow", "enforce"]
OnUnavailable = Literal["defer_then_close", "defer_then_open"]

STATES: Final[frozenset[str]] = frozenset({"off", "shadow", "enforce_partial", "enforce"})
MODLAR: Final[frozenset[str]] = frozenset({"off", "shadow", "enforce"})
TP_ASSISTANT_ID: Final = "tp-assistant"

# Legacy anahtar adları (proje görünümü). K/H sonrası Home `installs`/`project.*` okunur.
ANAHTAR_STATE: Final = "TP_AP_GUARD_STATE"
ANAHTAR_MODES: Final = "TP_AP_MODES"
ANAHTAR_ON_UNAVAILABLE: Final = "TP_AP_ON_UNAVAILABLE"
ANAHTAR_ONAY: Final = "TP_AP_CONSENT"
ANAHTAR_URL: Final = "TP_AP_URL"
ANAHTAR_AUDIENCE: Final = "TP_AP_AUDIENCE"
ANAHTAR_AI_SYSTEMS: Final = "TP_AP_AI_SYSTEMS"
ANAHTAR_ORG: Final = "AIPROBE_ORG_ID"
ANAHTAR_TP_ASISTAN_BAGLI: Final = "TP_AP_TP_ASSISTANT_BAGLI"


@dataclass(frozen=True)
class AiSistemi:
    """Home `project.ai_systems[]` kaydı (TP'nin gördüğü alt küme)."""

    id: str
    ad: str
    tur: str = "agent"
    hazir: bool = True
    aciklama: str = ""


@dataclass(frozen=True)
class ApKurulum:
    """Bir projenin AP kurulum görünümü (salt okunur)."""

    pid: str
    state: GuardState = "off"
    modes: Mapping[str, str] = field(default_factory=dict)
    on_unavailable: OnUnavailable = "defer_then_close"
    onay: bool = False
    ap_url: str | None = None
    audience: str = "agent-probe"
    org_id: str | None = None
    ai_systems: tuple[AiSistemi, ...] = ()
    tp_assistant_bagli: bool = False
    observed_state: str | None = None
    eval_url: str | None = None

    @property
    def ap_kurulu(self) -> bool:
        """AP bu projede kurulu ve onaylı mı (adres + onay)."""
        return bool(self.ap_url) and self.onay

    @property
    def guard_acik(self) -> bool:
        """`state != off` ve AP'ye erişim bilgisi var: Guard çağrıları `http` kipinde."""
        return self.state != "off" and self.ap_kurulu

    def kanal_modu(self, system: str) -> KanalModu:
        """`modes[system]` (ör. `tp.assistant`, `tp.requirement_review`) — Guard kapalıysa `off`.

        Açık mod verilmemişse: `state=enforce` → `enforce`, diğerleri (`shadow`,
        `enforce_partial`) → `shadow` (kısmi korumada yalnız açıkça listelenen kanal korumadadır).
        """
        if not self.guard_acik:
            return "off"
        mod = self.modes.get(system)
        if mod in MODLAR:
            return mod  # type: ignore[return-value]
        return "enforce" if self.state == "enforce" else "shadow"

    @property
    def case_audit_ap(self) -> bool:
        """`modes["tp.case_audit"] = on` ve AP kurulu (§5.4b)."""
        return self.ap_kurulu and self.modes.get("tp.case_audit") == "on"

    def ai_sistemi(self, sid: str) -> AiSistemi | None:
        return next((s for s in self.ai_systems if s.id == sid), None)


@runtime_checkable
class ApKurulumKaynagi(Protocol):
    """K/H adaptör arayüzü: `oku(pid)` her çağrıda güncel görünümü döndürür."""

    def oku(self, pid: str) -> ApKurulum: ...


def _bool(deger: str | None) -> bool:
    return (deger or "").strip().lower() in {"1", "true", "yes", "on", "evet"}


def _json(deger: str | None, ad: str, pid: str) -> Any:
    if not (deger or "").strip():
        return None
    try:
        return json.loads(deger or "")
    except ValueError:
        log.warning("%s geçersiz JSON (proje %s); yok sayıldı", ad, pid)
        return None


def ayristir(pid: str, degerler: Mapping[str, str | None], org_id: str | None = None) -> ApKurulum:
    """Legacy anahtar haritasından görünüm (saf işlev; testlerde ve iki kaynakta ortak)."""
    onay = _bool(degerler.get(ANAHTAR_ONAY))
    state_ham = (degerler.get(ANAHTAR_STATE) or "off").strip().lower()
    state: str = state_ham if state_ham in STATES else "off"
    if not onay:
        state = "off"
    modes_ham = _json(degerler.get(ANAHTAR_MODES), ANAHTAR_MODES, pid)
    modes: dict[str, str] = {}
    if isinstance(modes_ham, Mapping):
        for k, v in modes_ham.items():
            if isinstance(k, str) and isinstance(v, str):
                modes[k.strip()] = v.strip().lower()
    on_unav = (degerler.get(ANAHTAR_ON_UNAVAILABLE) or "").strip()
    sistemler: list[AiSistemi] = []
    ham = _json(degerler.get(ANAHTAR_AI_SYSTEMS), ANAHTAR_AI_SYSTEMS, pid)
    if isinstance(ham, list):
        for s in ham:
            if not isinstance(s, Mapping) or not isinstance(s.get("id"), str):
                continue
            sistemler.append(
                AiSistemi(
                    id=s["id"].strip(),
                    ad=str(s.get("ad") or s.get("name") or s["id"]),
                    tur=str(s.get("tur") or s.get("type") or "agent"),
                    hazir=bool(s.get("hazir", s.get("ready", True))),
                    aciklama=str(s.get("aciklama") or ""),
                )
            )
    return ApKurulum(
        pid=pid,
        state=state,  # type: ignore[arg-type]
        modes=modes,
        on_unavailable="defer_then_open" if on_unav == "defer_then_open" else "defer_then_close",
        onay=onay,
        ap_url=_kok(degerler.get(ANAHTAR_URL), "/v1/guard"),
        audience=(degerler.get(ANAHTAR_AUDIENCE) or "").strip() or "agent-probe",
        org_id=(org_id or (degerler.get(ANAHTAR_ORG) or "").strip() or None),
        ai_systems=tuple(sistemler),
        tp_assistant_bagli=_bool(degerler.get(ANAHTAR_TP_ASISTAN_BAGLI)),
    )


_ANAHTARLAR: Final = (
    ANAHTAR_STATE,
    ANAHTAR_MODES,
    ANAHTAR_ON_UNAVAILABLE,
    ANAHTAR_ONAY,
    ANAHTAR_URL,
    ANAHTAR_AUDIENCE,
    ANAHTAR_AI_SYSTEMS,
    ANAHTAR_ORG,
    ANAHTAR_TP_ASISTAN_BAGLI,
)


def _home_org(pid: str) -> str | None:
    try:
        from tp_core.home_config import durum

        op = durum.org_proje(pid)
    except Exception:  # Home config yoksa (env kipi) sessizce legacy anahtara düşülür
        return None
    if not op:
        return None
    oid = (op[0] or {}).get("oid")
    return oid if isinstance(oid, str) and oid else None


class EnvApKurulumKaynagi:
    """Bugünkü config okuması (proje görünümü + Home `org.oid`)."""

    def oku(self, pid: str) -> ApKurulum:
        from tp_core.proje.ayar import ayar

        degerler = {ad: ayar(ad, pid=pid) for ad in _ANAHTARLAR}
        return ayristir(pid, degerler, _home_org(pid))


def _kok(endpoint: Any, sonek: str) -> str | None:
    """`https://ap…/v1/guard` → `https://ap…` (yalnız https; yerelde http://localhost)."""
    if not isinstance(endpoint, str) or not endpoint.strip():
        return None
    u = endpoint.strip().rstrip("/")
    if not (
        u.startswith("https://")
        or u.startswith("http://localhost")
        or u.startswith("http://127.0.0.1")
    ):
        log.warning("installs.ap uç adresi https değil; yok sayıldı")
        return None
    return u[: -len(sonek)] if u.endswith(sonek) else u


def ai_sistemleri(ham: list[Mapping[str, Any]]) -> tuple[tuple[AiSistemi, ...], bool]:
    """K alanı `project.ai_systems` öğelerinden (sistemler, tp-assistant bağlı mı).

    TP Asistanı kaydı (`id=tp-assistant` ya da `kind=tp_assistant`) Home tarafından TP etkin
    projede otomatik eklenir (§5.4a); kaydın varlığı "AP'ye bağlı" demektir. Kayıtta açık
    `linked: false` varsa bağlı sayılmaz."""
    sistemler: list[AiSistemi] = []
    bagli = False
    for s in ham:
        sid = str(s["id"]).strip()
        tur = str(s.get("kind") or s.get("tur") or s.get("type") or "agent")
        pub = s.get("public") if isinstance(s.get("public"), Mapping) else {}
        sistemler.append(
            AiSistemi(
                id=sid,
                ad=str(s.get("name") or s.get("ad") or sid),
                tur=tur,
                hazir=bool(s.get("ready", s.get("hazir", True))),
                aciklama=str(
                    s.get("aciklama") or s.get("description") or pub.get("description") or ""
                ),
            )
        )
        if (sid == TP_ASSISTANT_ID or tur == "tp_assistant") and s.get("linked") is not False:
            bagli = True
    return tuple(sistemler), bagli


def installs_ayristir(
    pid: str, cfg_ham: Mapping[str, Any], yedek: ApKurulum | None = None
) -> ApKurulum | None:
    """Home etkin config yanıtından görünüm. `installs` de `project.ai_systems` de yoksa None
    (çağıran legacy'ye düşer). AI sistemleri ve `tp_assistant_bagli` K alanından okunur; alan yoksa
    legacy (`TP_AP_AI_SYSTEMS`, `TP_AP_TP_ASSISTANT_BAGLI`) yalnız geri dönüş yoludur."""
    from tp_core.home_config.installs import ai_systems_ham, ap_blogu

    installs = cfg_ham.get("installs")
    k_listesi = ai_systems_ham(cfg_ham)
    if not isinstance(installs, Mapping) and k_listesi is None:
        return None
    org = cfg_ham.get("org") if isinstance(cfg_ham.get("org"), Mapping) else {}
    oid = org.get("oid") if isinstance(org.get("oid"), str) else None
    if k_listesi is not None:
        sistemler, tp_bagli = ai_sistemleri(k_listesi)
    else:
        sistemler = yedek.ai_systems if yedek else ()
        tp_bagli = yedek.tp_assistant_bagli if yedek else False
    if not isinstance(installs, Mapping):  # eski Home: installs yok, yalnız AI sistemleri
        taban = yedek or ApKurulum(pid=pid)
        return replace(taban, ai_systems=sistemler, tp_assistant_bagli=tp_bagli)
    ap_ham = installs.get("ap")
    if not isinstance(ap_ham, Mapping):  # L5: AP projede kurulu değil → off
        return ApKurulum(pid=pid, org_id=oid, ai_systems=sistemler, tp_assistant_bagli=tp_bagli)
    v = ap_blogu(ap_ham)
    onay = v["consent"]
    state = v["state"]
    if not onay or v["source"] == "legacy":
        state = "off"
    modes = {str(k).strip(): str(m).strip().lower() for k, m in v["modes"].items()}
    on_unav = ap_ham.get("on_unavailable") or (yedek.on_unavailable if yedek else None)
    return ApKurulum(
        pid=pid,
        state=state,  # type: ignore[arg-type]
        modes=modes,
        on_unavailable="defer_then_open" if on_unav == "defer_then_open" else "defer_then_close",
        onay=onay,
        ap_url=_kok(v["guard_endpoint"], "/v1/guard"),
        eval_url=_kok(v["eval_endpoint"], "/v1/eval"),
        audience=yedek.audience if yedek else "agent-probe",
        org_id=oid or (yedek.org_id if yedek else None),
        ai_systems=sistemler,
        tp_assistant_bagli=tp_bagli,
        observed_state=v["observed_state"],
    )


class HomeInstallsKaynagi:
    """Home etkin config (K şeridinin okuyucusu `home_config.durum.etkin` — aynı istemci ve aynı
    bellek içi önbellek; ayrı bir Home çağrısı yapılmaz): `installs.ap` (H, CONTRACT v1.7) ve
    `project.ai_systems` (K). Home config yoksa legacy env görünümü."""

    def __init__(self, yedek: ApKurulumKaynagi | None = None) -> None:
        self.yedek = yedek or EnvApKurulumKaynagi()

    def oku(self, pid: str) -> ApKurulum:
        legacy = self.yedek.oku(pid)
        try:
            from tp_core.home_config import durum

            cfg = durum.etkin(pid)
        except Exception:
            cfg = None
        if cfg is None:
            return legacy
        return installs_ayristir(pid, cfg.ham, legacy) or legacy


_KILIT = threading.Lock()
_KAYNAK: ApKurulumKaynagi = HomeInstallsKaynagi()


def kaynak_ayarla(kaynak: ApKurulumKaynagi | None) -> None:
    """Kaynağı bağlar (testler: sabit görünüm). None → varsayılan (`HomeInstallsKaynagi`)."""
    global _KAYNAK
    with _KILIT:
        _KAYNAK = kaynak or HomeInstallsKaynagi()


def kurulum(pid: str | None = None) -> ApKurulum:
    """Projenin güncel AP görünümü (`pid` yoksa bağlamdaki proje). Okuma hatası → `off`."""
    if pid is None:
        from tp_core.proje.baglam import mevcut_pid

        pid = mevcut_pid()
    with _KILIT:
        k = _KAYNAK
    try:
        return k.oku(pid)
    except Exception as exc:  # görünüm okunamazsa AP'ye gidilmez; Temel paket sürer
        log.warning("AP kurulum görünümü okunamadı (proje %s): %s", pid, type(exc).__name__)
        return ApKurulum(pid=pid)


class SabitApKurulumKaynagi:
    """Test/geliştirme: pid → görünüm (bilinmeyen pid `off`)."""

    def __init__(self, gorunumler: Mapping[str, ApKurulum] | None = None) -> None:
        self.gorunumler = dict(gorunumler or {})

    def oku(self, pid: str) -> ApKurulum:
        return self.gorunumler.get(pid) or ApKurulum(pid=pid)
