"""Geçit kancalarının üretim uygulaması (`gateway.guard_kancasi.GatewayGuard`; v4.1 §5.4).

- `on_call` (yalnız `GUARD_KAPSAMI`): karar `ai_call.ek.guard`'a yazılır. **Gözlemde AP'ye
  senkron gidilmez** (kod-tur1 Ö6): yerel T0a çalışır, girdi `ek.guard.mirror_input` işaretiyle
  outbox'a (asenkron) yazılır; iş hiç beklemez. Koruma modunda AP senkron (`budget_ms` kanal
  bütçesi), `block` → `GuardEngeli`, erişilemezse `denetlenmedi` (dış yazım kapısı kapanır).
- `on_tool_call`: Temel paketin yerel kesin engeli (sızdırma kalıbı → araç çalışmaz) HER modda
  uygulanır; AP kararı bunu gevşetemez (güvenlik E-3).
- `on_tool_result` (asistan + consistency/verify ajanları): yerel T0 (32 KB üstü pencereli
  taranır). Korumada asistan aracı için AP senkron (`kalan_sure()`'ye göre); `block`/`redact`
  (ya da erişilemez + yüksek T0) → karantina metni; ajanlar yüksek ciddiyette durur. Gözlemde
  asistan araç sonuçları ve ajanlarda iş başına ilk `ORNEKLEM_N` sonuç + T0 isabetleri outbox'a
  gider (kod-tur1 Ö9; kayıtçı `arac_aynasi_al`). Gönderilen içerik sonucun TAM gövdesidir
  (`tool_call.sonuc_ozeti` 500 karakterle kırpılır): kayıtçı maskeli gövdeyi ≤32 KB segmentlerle
  (toplam ≤224 KB) `guard_icerik`'e yazar, outbox yine referans tutar (kod-tur2 Ö9).
- `on_output` (asistan ve case denetimi hariç): `state != off` → asenkron mirror işareti (kayıtçı
  outbox'a referans yazar).
- `kod_kontrolu`: codegen çıktısı (PR öncesi), fail-closed. Yerel kesin engeller (sır, `code_*`)
  her modda bağlayıcıdır: bağlayıcı karar `max(yerel T0a, AP (yalnız koruma))`. Gözlemde AP
  senkron BEKLENMEZ (mimar Y-Ö3): içerik asenkron aynayla (`guard_icerik` + outbox) gider.
- Koruma modunda AP'nin `degraded` yanıtı bağlayıcı `allow` değildir (kod-tur2 Ö2;
  `motor.bagli_sonuc`): kanal erişilemez kuralını uygular, kota kaynaklıda asistan aracı karantina.
  `degraded` + `block`/`redact` ise bağlayıcıdır (kod-tur3 Y3-E1): normal karantina/engel yolu.

Bağlamsız iş parçacığında (proje yok) kancalar hiçbir şey yapmaz. REPLAY'de geçit kancaları hiç
çağırmaz (kısa devre önce gelir). Bulgular (`guard_bulgu`) kancanın kendi bağlantısıyla yazılır;
DB yoksa (birim test, eval) yazım atlanır, karar etkilenmez.
"""

from __future__ import annotations

import contextvars
import json
import logging
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any, Final
from uuid import UUID

from tp_core.gateway.errors import GuardEngeli
from tp_core.gateway.guard_kancasi import GatewayGuard
from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum
from tp_core.integrations.agent_probe.guard import motor, t0
from tp_core.integrations.agent_probe.guard.hazirla import PidUyusmazligi
from tp_core.integrations.agent_probe.guard.istemci import ApYapilandirmaHatasi
from tp_core.integrations.agent_probe.guard.kapsam import GUARD_KAPSAMI, KAPSAM_DISI_SABIT
from tp_core.integrations.agent_probe.guard.kip import baglayici, etkin_mod, guard_kipi
from tp_core.ports import GuardDecision, GuardFinding, GuardRequest, GuardSegment

log = logging.getLogger(__name__)

ASISTAN_AMACLARI: Final = frozenset({"assistant", "assistant_deep"})
AJAN_AMACLARI: Final = frozenset({"consistency_check", "verify_and_map", "verify_and_map_app"})
GOZLEM_ZAMAN_ASIMI_S: Final = 3.0
ASISTAN_ARAC_ZAMAN_ASIMI_S: Final = 1.5
TOPLU_BUTCE_MS: Final = 15000  # AP toplu kanal asgari bütçesi (policy BULK_BUDGET_MS)
ARAC_SONUCU_ASGARI_MS: Final = 300
SONUC_TAVANI: Final = 32 * 1024  # AP'ye segment başına
AP_ARAC_TAVANI: Final = (
    256 * 1024
)  # korumada AP'ye giden araç sonucu üst sınırı (aşılırsa karantina)
ORNEKLEM_N: Final = 20  # gözlemde ajan araç sonucu örneklemi (iş başına ilk N)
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
    ap_k = sonuc.ap_karar
    return {
        "kip": sonuc.kip,
        "mode": mode,
        "decision": "denetlenmedi" if sonuc.erisilemedi else k.decision,
        "kaynak": k.kaynak,
        "check_id": k.check_id or (ap_k.check_id if ap_k else None),
        "policy_version": k.policy_version,
        "yerel": sonuc.yerel.decision,
        "bulgu": sorted({f.check for f in k.findings}),
        "degraded": k.degraded or sonuc.degraded is not None,
        "degraded_reason": sonuc.degraded,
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
        _dusus_denetimi(pid, istek.system, exc)
        y = motor.yerel_karar(istek, kod=kod)
        return motor.GuardSonucu("http", y, y, erisilemedi=True)


_DUSUS_KILIT = threading.Lock()
_DUSUS_SON: dict[tuple[str, str, str], float] = {}
DUSUS_ARALIGI_S: Final = 3600.0


def _dusus_denetimi(pid: str, system: str, exc: Exception) -> None:
    """`agent_probe.guard_dusus` / `pid_uyusmazligi` denetim olayı (proje × tür × kod saatte bir;
    SRE-E4, K4). Yazım hatası çağrıyı etkilemez."""
    import time

    pid_hatasi = isinstance(exc, PidUyusmazligi)
    eylem = "agent_probe.pid_uyusmazligi" if pid_hatasi else "agent_probe.guard_dusus"
    kod = str(getattr(exc, "kod", None) or type(exc).__name__)
    anahtar = (pid, eylem, kod)
    simdi = time.monotonic()
    with _DUSUS_KILIT:
        son = _DUSUS_SON.get(anahtar)
        if son is not None and simdi - son < DUSUS_ARALIGI_S:
            return
        _DUSUS_SON[anahtar] = simdi
    try:
        from tp_core.audit.chain import append_audit
        from tp_core.db import get_engine

        with get_engine().begin() as conn:
            append_audit(
                conn,
                "system",
                "agent_probe.pid_uyusmazligi" if pid_hatasi else "agent_probe.guard_dusus",
                None,
                {"system": system, "durum": getattr(exc, "durum", None), "kod": kod},
                project_id=pid,
            )
    except Exception as e:  # DB yok (birim test) ya da yazım hatası
        log.debug("guard_dusus denetimi yazılamadı: %s", type(e).__name__)


# ------------------------------------------------------------------ araç sonucu aynası (Ö9)

_ARAC_AYNASI: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "tp_guard_arac_aynasi", default=None
)
_ORNEKLEM_KILIT = threading.Lock()
_ORNEKLEM: dict[str, int] = {}


def _orneklem_hakki(anahtar: str) -> bool:
    """İş başına ilk `ORNEKLEM_N` araç sonucu (süreç içi sayaç; sınırlı)."""
    with _ORNEKLEM_KILIT:
        if len(_ORNEKLEM) > 10_000:
            _ORNEKLEM.clear()
        n = _ORNEKLEM.get(anahtar, 0)
        if n >= ORNEKLEM_N:
            return False
        _ORNEKLEM[anahtar] = n + 1
        return True


_SENTETIK: contextvars.ContextVar[bool] = contextvars.ContextVar("tp_guard_sentetik", default=False)


@contextmanager
def sentetik(acik: bool = True) -> Iterator[None]:
    """AP'nin başlattığı (synthetic) asistan çağrısı: araç sonuçları AP'ye aynalanmaz."""
    t = _SENTETIK.set(bool(acik))
    try:
        yield
    finally:
        _SENTETIK.reset(t)


def arac_aynasi_al() -> dict[str, Any] | None:
    """Kayıtçı (`record_tool_call`) için: bu araç sonucu için bekleyen outbox işareti (tüketir)."""
    isaret = _ARAC_AYNASI.get()
    if isaret is not None:
        _ARAC_AYNASI.set(None)
    return isaret


def _arac_butcesi_ms() -> int:
    """Asistan araç sonucu bütçesi: `kalan_sure()`'ye göre (≤1,5 s, ≥300 ms; K7)."""
    try:
        from tp_core.gateway.is_suresi import kalan_sure

        kalan = kalan_sure()
    except Exception:
        kalan = None
    s = (
        ASISTAN_ARAC_ZAMAN_ASIMI_S
        if kalan is None
        else min(ASISTAN_ARAC_ZAMAN_ASIMI_S, kalan - 1.0)
    )
    return max(ARAC_SONUCU_ASGARI_MS, int(s * 1000))


def _parcalar(tool: str, metin: str) -> list[GuardSegment]:
    """Araç sonucunu ≤`SONUC_TAVANI` parçalara böler (AP segment sınırı; Ö-13)."""
    if len(metin) <= SONUC_TAVANI:
        return [GuardSegment(id=f"tool:{tool}", text=metin, source="tool")]
    return [
        GuardSegment(
            id=f"tool:{tool}#{i // SONUC_TAVANI}", text=metin[i : i + SONUC_TAVANI], source="tool"
        )
        for i in range(0, len(metin), SONUC_TAVANI)
    ]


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
        kanal_modu = etkin_mod(kip, ap, system)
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
            budget_ms=TOPLU_BUTCE_MS,
        )
        if kanal_modu == "shadow":
            # Gözlem: AP'ye senkron gidilmez; girdi kayıtçı tarafından outbox'a (asenkron) yazılır.
            yerel = motor.yerel_karar(istek)
            sonuc = motor.GuardSonucu("http", yerel, yerel)
        else:
            sonuc = _kontrol(pid, ap, istek, mode, kanal_modu, zaman_asimi_s=None)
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
        if kanal_modu == "shadow":
            ozet["kaynak"] = "tp-t0"
            ozet["mirror_input"] = {
                "system": system,
                "channel": "input",
                "workflow_id": str(workflow_id) if workflow_id else None,
                "karar": sonuc.yerel.decision,
                "kaynak": "tp-t0",
            }
        k = sonuc.karar
        if baglayici(kanal_modu) and k.kaynak in ("ap", "sim") and k.decision == "block":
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
        kanal_modu = etkin_mod(kip, ap, system)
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
        # Yerel kesin engel (Temel paket) HER modda geçerlidir; gözlem/AP kararı gevşetemez (E-3).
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
        _ARAC_AYNASI.set(None)
        if purpose not in ASISTAN_AMACLARI and purpose not in AJAN_AMACLARI:
            return None
        if not isinstance(result, str) or not result:
            return None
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
        kanal_modu = etkin_mod(kip, ap, system)
        istek = GuardRequest(
            project_id=pid,
            system=system,
            channel="tool_result",
            segments=_parcalar(tool, result),
            context={"workflow": purpose},
        )
        if asistan and kanal_modu == "enforce":
            if len(result) > AP_ARAC_TAVANI:
                # Koruma: AP tavanı aşan içerik denetlenemez → fail-closed (Ö-13).
                return f"[karantina] {tool} sonucu güvenlik nedeniyle okunmadı (boyut sınırı)."
            istek = istek.model_copy(update={"budget_ms": _arac_butcesi_ms()})
            sonuc = _kontrol(pid, ap, istek, mode, kanal_modu, zaman_asimi_s=None)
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
            # Erişilemez / degraded (Ö2): yerel kesin bulgu → karantina; kota kaynaklı degraded
            # → asistanın `on_degraded=block`'u (karantina).
            karantina = (k.kaynak == "ap" and k.decision in ("block", "redact")) or (
                sonuc.erisilemedi and (sonuc.yerel.kesin_bulgu or sonuc.kota)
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
        if (
            kanal_modu == "shadow"
            and not _SENTETIK.get()
            and (
                asistan
                or bool(yerel.findings)
                or _orneklem_hakki(f"{pid}:{workflow_id or 'yok'}:{purpose}")
            )
        ):
            # Gözlem: AP'ye asenkron (kayıtçı tool_call satırıyla aynı işlemde outbox'a yazar).
            _ARAC_AYNASI.set(
                {
                    "system": system,
                    "channel": "tool_result",
                    "reason": "mirror" if asistan or yerel.findings else "sample",
                    "workflow_id": str(workflow_id) if workflow_id else None,
                    "karar": yerel.decision,
                    "kaynak": "tp-t0",
                    # Tam gövde (Ö9): kayıtçı maskeleyip `guard_icerik`'e yazar; işarette kalmaz.
                    "metin": result,
                    "arac": tool,
                }
            )
        if not asistan and baglayici(kanal_modu) and yerel.kesin_bulgu:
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
        kip = guard_kipi(pid, gateway_mode=mode, ap=ap)
        if kip != "http" or etkin_mod(kip, ap, f"tp.{purpose}") == "tp":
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

    Bağlayıcı karar her kipte `max(yerel T0a, AP (yalnız koruma))` (güvenlik E-3):
    - Yerel kesin engel (Temel paket: sır, `code_exec`/`code_network`/`code_secret_read` yüksek
      bulgusu) HER modda engeldir (insan incelemesi); AP kararı bunu gevşetemez.
    - Gözlem: AP'ye gider ama AP kararı bağlayıcı değil; yerel temizse PR açılır.
    - Koruma: AP `block` ya da AP erişilemez → engel (PR açılmaz, insan incelemesine gider).
    Engel nedeni (kullanıcı metni) ya da None döner.
    """
    ap = kurulum(pid)
    kip = guard_kipi(pid, gateway_mode=gateway_mode, ap=ap)
    if kip == "off":
        return None
    system = "tp.codegen"
    kanal_modu = etkin_mod(kip, ap, system)
    istek = GuardRequest(
        project_id=pid,
        system=system,
        channel="output",
        segments=[GuardSegment(id=f"code:{dosya}"[:256], text=icerik, source="model")],
        context={"workflow": "codegen"},
        budget_ms=TOPLU_BUTCE_MS,
    )
    if kanal_modu == "shadow":
        # Gözlem TP'yi bekletmez (mimar Y-Ö3): yalnız yerel T0a; AP'ye asenkron ayna.
        yerel = motor.yerel_karar(istek, kod=True)
        sonuc = motor.GuardSonucu("http", yerel, yerel)
        _icerik_aynasi(
            pid,
            system=system,
            channel="output",
            segmentler=[(f"code:{dosya}"[:200], icerik, "model")],
            karar=yerel,
            korelasyon={},
        )
    else:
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
    if sonuc.yerel.decision == "block":
        return _kod_metni(sonuc.yerel.findings, None)
    if baglayici(kanal_modu):
        k = sonuc.karar
        if sonuc.erisilemedi:
            if sonuc.degraded:
                return (
                    "Test kodu güvenlik denetimi tamamlanamadı (Agent Probe yanıtı eksik: "
                    f"{sonuc.degraded}); PR açılmadı"
                )
            return "Test kodu güvenlik denetimi yapılamadı (Agent Probe'a ulaşılamadı); PR açılmadı"
        if k.decision == "block":
            return _kod_metni(k.findings, k.check_id)
    return None


def _icerik_aynasi(
    pid: str,
    *,
    system: str,
    channel: str,
    segmentler: Sequence[tuple[str, str, str]],
    karar: GuardDecision,
    korelasyon: Mapping[str, Any],
    workflow_id: UUID | None = None,
) -> None:
    """Gözlemde içerik AP'ye asenkron (outbox + `guard_icerik`); yazım hatası işi etkilemez."""
    try:
        from tp_core.db import get_engine
        from tp_core.integrations.agent_probe.guard import ayna

        with get_engine().begin() as conn:
            ayna.icerik_aynasi(
                conn,
                pid,
                system=system,
                channel=channel,
                segmentler=segmentler,
                meta={
                    "karar": karar.decision,
                    "kaynak": "tp-t0",
                    "workflow_id": str(workflow_id) if workflow_id else None,
                },
                korelasyon=korelasyon,
            )
    except Exception as exc:  # DB yok (birim test) ya da yazım hatası: gözlem işi bekletmez
        log.debug("guard içerik aynası yazılamadı: %s", type(exc).__name__)


def _kod_metni(bulgular: Sequence[GuardFinding], check_id: str | None) -> str:
    kodlar = ", ".join(sorted({f.check for f in bulgular})) or "politika"
    no = f" ({check_id})" if check_id else ""
    return f"Test kodu güvenlik kontrolünde durdu{no}: {kodlar}; insan incelemesi gerekli"
