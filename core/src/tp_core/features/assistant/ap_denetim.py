"""Asistan soru/cevabında Agent Probe birleşimi (v4.1 §5.4 asistan satırları, mod × kanal matrisi).

Bağlayıcı kural:

- `score_message` HER ZAMAN tp-gecit çalıştırır (`denetim.port_puani`); `http` adaptörü onu tek
  başına üstlenmez.
- **Gözlem** (`modes["tp.assistant"] = shadow`): burada AP çağrısı YOK. İçerik AP'ye asenkron
  etkileşim kaydıyla gider (`etkilesim.outbox_yaz`; tek gönderim kuralı — asistan için
  `guard_mirror` yapılmaz). AP kesintisi asistanı bekletmez.
- **Koruma** (`enforce`): tp-gecit ile PARALEL `guard_check` (bütçe soru 1,2 s + cevap 1,2 s) ve
  karar `max(tp-gecit, AP)` (`guard_to_tp`: `redact` soruda `uyar`, cevapta `engelle`). AP kararının
  `check_id`'si puana bağlanır (`asistan_denetim.ap_check_id` → etkileşimin `check_ids`'i).
- **Koruma + AP erişilemez:** tp-gecit + yerel T0a. tp-gecit `uyar` ya da üstü verdiyse engelle,
  yerel T0a'da kesin talimat/gizli metin bulgusu varsa engelle; aksi hâlde geç (asistanın bugünkü
  kullanılabilirliği korunur).
- **Koruma + `degraded`** (kod-tur2 Ö2, §5.3): bütçe/hata kaynaklı `degraded` bağlayıcı `allow`
  değildir, "AP erişilemez, koruma" kuralı uygulanır (`motor.bagli_sonuc`). Kota kaynaklı
  `degraded` (`degraded_reason=quota`) → `on_degraded=block`: engelle. AP'nin `block`/`redact`
  kararı `degraded` olsa da bağlayıcıdır (kod-tur3 Y3-E1): AP kararı birleşime girer.
- **Zaman aşımı** (kod-tur2 Ö3): AP'ye `budget_ms=1200` gider; istemci ve sonuç bekleme penceresi
  `istemci.zaman_asimi(1200)` ≈ 1,5 sn'dir (ağ + TLS + token payı). Böylece AP'nin bütçe sonunda
  yazdığı `degraded` yanıtı da istemciye yetişir.
- **Bütçe uyumu** (canlı duman, AP şeridi asistan gecikmesi): bütçe sabit değildir —
  `asistan_butcesi_ms()` sırasıyla `TP_AP_ASISTAN_BUTCE_MS` (işletim ayarı), AP'nin son yanıtta
  duyurduğu `budget_ms` (`istemci.duyurulan_butce`) ve 1200 ms varsayılanını kullanır; değer
  [300, 3000] ms'e sıkıştırılır. İstemci/bekleme süresi her çağrıda bu bütçeden türer
  (`zaman_asimi`; 2500 ms → ≈3,1 sn). AP T2'yi asenkron yaparsa yanıt T0 kararıdır (bağlayıcı,
  `degraded` değil) ve kesin T2 sonucu `guard.mirror` feed'inden (`finding.created`) gelir; burada
  ek bekleme yapılmaz.
- `403 consent_missing|not_installed` (yarış): AP yokmuş gibi — tp-gecit kararı aynen geçerli.
- **Havuz** (kod-tur1 Ö6): iş parçacığı sayısı asistan şeridinin paralelliğine göre
  (`budget.paralel()`; eşzamanlı her cevap soru+cevap için en çok 2 kontrol). Bütçe kontrolün
  BAŞLADIĞI andan ölçülür (havuz kuyruğunda bekleme bütçeden düşmez); kuyrukta en çok bir bütçe
  kadar beklenir. Zaman aşımında future iptal edilir. AP sonucu gelmezse (zaman aşımı, kuyruk)
  yerel T0a senkron çalışır ve `KESIN_T0` uygulanır (güvenlik Ö-15).
"""

from __future__ import annotations

import concurrent.futures as cf
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from tp_core.ports import MessageScore

log = logging.getLogger(__name__)

SISTEM: Final = "tp.assistant"
AP_BUTCE_S: Final = 1.2  # AP'ye giden varsayılan kanal bütçesi (spec §5.3)
BUTCE_ALT_MS: Final = 300
BUTCE_UST_MS: Final = 3000  # asistan etkileşimli kanal: AP daha büyük bütçe duyursa da üst sınır
BUTCE_ENV: Final = "TP_AP_ASISTAN_BUTCE_MS"


def _istemci_suresi() -> float:
    from tp_core.integrations.agent_probe.guard.istemci import zaman_asimi

    return zaman_asimi(int(AP_BUTCE_S * 1000))


ISTEMCI_S: Final = _istemci_suresi()  # ≈1,5 sn: varsayılan bütçe + ağ payı (Ö3)


def asistan_butcesi_ms(pid: str) -> int:
    """Asistan kanalının AP bütçesi: işletim ayarı > AP duyurusu > varsayılan; [300, 3000] ms."""
    import os

    from tp_core.integrations.agent_probe.guard.istemci import duyurulan_butce

    deger: int | None = None
    ham = (os.environ.get(BUTCE_ENV) or "").strip()
    if ham.isdigit():
        deger = int(ham)
    if deger is None:
        try:
            deger = duyurulan_butce(pid, SISTEM)
        except Exception:
            deger = None
    if deger is None:
        deger = int(AP_BUTCE_S * 1000)
    return max(BUTCE_ALT_MS, min(BUTCE_UST_MS, deger))


def istemci_suresi(butce_ms: int) -> float:
    """Bütçeye göre istemci/bekleme süresi; varsayılan bütçede `ISTEMCI_S` (testler
    daraltabilir)."""
    if butce_ms == int(AP_BUTCE_S * 1000):
        return ISTEMCI_S
    from tp_core.integrations.agent_probe.guard.istemci import zaman_asimi

    return zaman_asimi(butce_ms)


_SIRA: Final = {"gec": 0, "uyar": 1, "engelle": 2}
# Yerel T0a'da koruma modunda AP yokken tek başına engelleyen kesin bulgular.
KESIN_T0: Final = frozenset({"prompt_injection", "hidden_text", "encoded_instruction"})

_HAVUZ: cf.ThreadPoolExecutor | None = None
_HAVUZ_KILIT = threading.Lock()


def havuz_boyutu() -> int:
    from tp_core.features.assistant.budget import paralel

    return max(2, 2 * paralel())


def _havuz() -> cf.ThreadPoolExecutor:
    global _HAVUZ
    with _HAVUZ_KILIT:
        if _HAVUZ is None:
            # Görevler proje bağlamıyla sarılı gönderilir (`baslat`: `baglamla(motor.guard_check)`).
            _HAVUZ = cf.ThreadPoolExecutor(
                max_workers=havuz_boyutu(), thread_name_prefix="ap-guard"
            )
        return _HAVUZ


@dataclass
class ApKontrolu:
    """Başlatılmış paralel AP kontrolü (`None` döndüyse koruma modu yok).

    `basla`: kuyruğa verilme anı. `basladi` işaretlendiğinde `baslama` iş parçacığının çalışmaya
    başladığı andır; bütçe oradan sayılır. `basladi=None` → kuyruk yok sayılır (`basla`)."""

    gelecek: cf.Future
    basla: float
    istek: Any = None
    basladi: threading.Event | None = None
    baslama: list[float] = field(default_factory=list)
    # Bu kontrolün istemci/bekleme süresi (bütçeden türer); None → `ISTEMCI_S`.
    sure_s: float | None = None


def _zamanli(kontrol_baslama: list[float], olay: threading.Event, fn: Any) -> Any:
    def calistir(*a: Any, **kw: Any) -> Any:
        kontrol_baslama.append(time.monotonic())
        olay.set()
        return fn(*a, **kw)

    return calistir


@dataclass(frozen=True)
class Birlesim:
    skor: MessageScore
    check_id: str | None = None
    ap_engel: bool = False  # bağlayıcı engel AP'den geldi (tp-gecit engellemedi)
    ap_erisilemedi: bool = False


def kanal_modu(pid: str | None = None) -> str:
    from tp_core.integrations.agent_probe.ap_kurulum import kurulum

    try:
        return kurulum(pid).kanal_modu(SISTEM)
    except Exception:  # görünüm okunamazsa AP'ye gidilmez
        return "off"


def baslat(metin: str, yon: Literal["soru", "cevap"], mesaj_id: uuid.UUID) -> ApKontrolu | None:
    """Koruma modundaysa AP `guard_check`'i arka planda başlatır (tp-gecit ile paralel)."""
    from tp_core.integrations.agent_probe.ap_kurulum import kurulum
    from tp_core.integrations.agent_probe.guard import motor
    from tp_core.integrations.agent_probe.guard.kip import guard_kipi
    from tp_core.ports import GuardRequest, GuardSegment
    from tp_core.proje import mevcut_pid
    from tp_core.proje.baglam import baglamla

    pid = mevcut_pid()
    ap = kurulum(pid)
    if ap.kanal_modu(SISTEM) != "enforce":
        return None
    # Eval (`guard_kapali`) → `off`: AP denetimi yok. `TP_AGENT_PROBE=sim` → `sim` (asistan kendi
    # model kipiyle koşar; pipeline `TP_MODEL_MODE=replay` köprüyü sim'e almaz — duman 4 E-1):
    # deterministik yerel karar (birleşimde AP kararı gibi işlenir). İkisi de "AP erişilemez"
    # dalına düşmez (QA Ö-19).
    kip = guard_kipi(pid, ap=ap)
    if kip in ("off", "tp"):
        return None
    butce_ms = asistan_butcesi_ms(pid)
    sure = istemci_suresi(butce_ms)
    istek = GuardRequest(
        project_id=pid,
        system=SISTEM,
        channel="input" if yon == "soru" else "output",
        segments=[
            GuardSegment(
                id=f"asistan:{yon}", text=metin or "", source="user" if yon == "soru" else "model"
            )
        ],
        context={"workflow": "assistant"},
        correlation={"interaction_id": str(mesaj_id)},
        budget_ms=butce_ms,
    )
    olay = threading.Event()
    baslama: list[float] = []
    gelecek = _havuz().submit(
        _zamanli(baslama, olay, baglamla(motor.guard_check)), istek, zaman_asimi_s=sure, ap=ap
    )
    return ApKontrolu(
        gelecek, time.monotonic(), istek=istek, basladi=olay, baslama=baslama, sure_s=sure
    )


def _sonuc_bekle(kontrol: ApKontrolu) -> Any:
    """Bütçe başlama anından; kuyrukta en çok bir bütçe beklenir. Zaman aşımında iptal."""
    sure = kontrol.sure_s if kontrol.sure_s is not None else ISTEMCI_S
    if kontrol.basladi is not None and not kontrol.gelecek.done():
        kuyruk_kalan = max(0.0, sure - (time.monotonic() - kontrol.basla))
        if not kontrol.basladi.wait(timeout=kuyruk_kalan):
            kontrol.gelecek.cancel()
            log.info("asistan AP kontrolü havuz kuyruğunda bütçeyi aştı")
            return None
    bas = kontrol.baslama[0] if kontrol.baslama else kontrol.basla
    kalan = max(0.05, sure - (time.monotonic() - bas))
    try:
        return kontrol.gelecek.result(timeout=kalan)
    except Exception as exc:  # zaman aşımı / beklenmeyen hata → erişilemez
        kontrol.gelecek.cancel()
        log.info("asistan AP kontrolü yanıt vermedi (%s)", type(exc).__name__)
        return None


def _yerel(kontrol: ApKontrolu) -> Any:
    """AP sonucu yoksa yerel T0a (senkron; güvenlik Ö-15)."""
    if kontrol.istek is None:
        return None
    try:
        from tp_core.integrations.agent_probe.guard import motor

        return motor.yerel_karar(kontrol.istek)
    except Exception:
        log.warning("asistan yerel T0a çalıştırılamadı")
        return None


def _kategori(check: str) -> str | None:
    c = check.split(":", 1)[0]
    if c.startswith(("prompt_injection", "hidden", "encoded", "jailbreak")):
        return "prompt_injection"
    if c.startswith(("pii", "secret", "canary", "exfil")):
        return "kisisel_veri"
    if c.startswith(("hate", "nefret")):
        return "nefret_irkcilik"
    return None


def birlestir(
    skor: MessageScore, kontrol: ApKontrolu | None, yon: Literal["soru", "cevap"]
) -> Birlesim:
    """tp-gecit puanı + (varsa) AP kararı → bağlayıcı puan."""
    if kontrol is None:
        return Birlesim(skor)
    from tp_core.vendor.ap_contracts.guard import guard_to_tp

    sonuc = _sonuc_bekle(kontrol)
    if sonuc is not None and sonuc.yaris:
        return Birlesim(skor)
    if sonuc is not None and sonuc.kota:
        # Aktör/proje kotası: `on_degraded=block` (§5.3) — kota doldurarak AP'yi devre dışı
        # bırakma yolu kapalı.
        kat = [k for k in skor.kategoriler if k != "temiz"] or list(skor.kategoriler)
        return Birlesim(
            skor.model_copy(update={"karar": "engelle", "kategoriler": kat}),
            check_id=sonuc.ap_karar.check_id if sonuc.ap_karar else None,
            ap_engel=skor.karar != "engelle",
            ap_erisilemedi=True,
        )
    if sonuc is None or sonuc.erisilemedi or sonuc.karar.kaynak not in ("ap", "sim"):
        yerel = sonuc.yerel if sonuc is not None else _yerel(kontrol)
        kesin = yerel is not None and any(
            f.check in KESIN_T0 and f.severity in ("high", "critical") for f in yerel.findings
        )
        if skor.karar in ("uyar", "engelle") or kesin:
            kat = list(skor.kategoriler)
            if kesin and "prompt_injection" not in kat:
                kat = [k for k in kat if k != "temiz"] + ["prompt_injection"]
            return Birlesim(
                skor.model_copy(update={"karar": "engelle", "kategoriler": kat}),
                ap_erisilemedi=True,
            )
        return Birlesim(skor, ap_erisilemedi=True)
    ap_karar = guard_to_tp(sonuc.karar.decision, yon)
    karar = max((skor.karar, ap_karar), key=lambda k: _SIRA.get(k, 0))
    kat = list(skor.kategoriler)
    if _SIRA.get(ap_karar, 0) > _SIRA.get(skor.karar, 0):
        for f in sonuc.karar.findings:
            k = _kategori(f.check)
            if k and k not in kat:
                kat.append(k)
        if len(kat) > 1 and "temiz" in kat:
            kat.remove("temiz")
    return Birlesim(
        skor.model_copy(update={"karar": karar, "kategoriler": kat}),
        check_id=sonuc.karar.check_id,
        ap_engel=karar == "engelle" and skor.karar != "engelle",
    )


# ------------------------------------------------------------------ asenkron T2 bulguları

BULGU_KARARLARI: Final = ("block", "warn", "redact")
BULGU_TAVANI: Final = 20


def ap_bulgulari(conn: Any, mesaj_idleri: list[uuid.UUID]) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Asistan mesajlarına ait AP bulguları (asenkron T2; canlı duman). AP T2'yi asenkron yapınca
    `block`/`warn` sonucu feed'den `finding.created` olarak gelir (`guard.mirror` → `guard_bulgu`)
    ve asistanın `check_id`'sini taşır. Eşleme: mesajın `asistan_denetim.ap_check_id`'leri (koruma
    çağrısının kimliği) ya da `korelasyon.interaction_id = mesaj_id` (gözlemde etkileşim kaydı).
    Bilgi amaçlıdır: cevap zaten gösterilmiştir, burada engel uygulanmaz. Tek sorgu; mesaj başına
    en çok `BULGU_TAVANI` öğe."""
    from sqlalchemy import text

    from tp_core.proje import pid_param

    if not mesaj_idleri:
        return {}
    rows = conn.execute(
        text(
            "WITH m AS (SELECT CAST(x AS uuid) AS id FROM unnest(CAST(:ms AS text[])) AS x), "
            "e AS (SELECT a.mesaj_id, a.ap_check_id AS c FROM asistan_denetim a JOIN m "
            "ON m.id = a.mesaj_id WHERE a.project_id = :pid AND a.ap_check_id IS NOT NULL) "
            "SELECT DISTINCT ON (m.id, b.id) m.id, b.check_id, b.channel, b.decision, b.mode, "
            "b.severity, b.bulgu, b.olusturma FROM m JOIN guard_bulgu b ON b.project_id = :pid "
            "AND b.system = :s AND b.decision = ANY(:d) AND (b.korelasyon->>'interaction_id' = "
            "CAST(m.id AS text) OR b.check_id IN (SELECT e.c FROM e WHERE e.mesaj_id = m.id)) "
            "ORDER BY m.id, b.id"
        ),
        pid_param(s=SISTEM, d=list(BULGU_KARARLARI), ms=[str(x) for x in mesaj_idleri]),
    ).all()
    out: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for mid, check_id, kanal, karar, mod, siddet, bulgu, zaman in rows:
        liste = out.setdefault(mid, [])
        if len(liste) >= BULGU_TAVANI:
            continue
        liste.append(
            {
                "check_id": check_id,
                "yon": "soru" if kanal == "input" else "cevap",
                "karar": karar,
                "mod": mod,
                "siddet": siddet,
                "bulgu": bulgu,
                "zaman": zaman.isoformat() if zaman else None,
            }
        )
    for liste in out.values():
        liste.sort(key=lambda b: (b["zaman"] or "", b["bulgu"]))
    return out
