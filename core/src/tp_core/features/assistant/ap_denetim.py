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


Degerlendirici = Literal["tp", "tp_yedek", "ap_gozlem", "ap_koruma"]

# KR-1 (e2e tur 1, GV-02): AP köprüsü sağlık ölçütleri.
KOPRU_GECIKME_S: Final = 5 * 60  # `guard.mirror` turu 60 sn; daha uzun bekleyen satır = takıldı
KOPRU_RED_ESIGI: Final = 3  # son N etkileşim teslimi hep `rejected` → köprü sağlıksız
CONFIG_BAYAT_S: Final = 15 * 60  # Home config yenileme ≤60 sn; 15 dk alınamadıysa bayat
SAGLIK_TTL_S: Final = 15.0  # yalnız SAĞLIKLI sonuç önbelleklenir (kesinti hemen yansısın)
YEDEK_METNI: Final = "AP'ye ulaşılamadı — TP koruması devrede"
# MG-K3: AP erişilemez değil, bu projede değerlendirmiyor (sim kipi, onay/kurulum yok).
YEDEK_METNI_KIP: Final = "AP bu projede şu an değerlendirme yapmıyor — TP koruması devrede"


def yedek_metni(neden: str | None) -> str:
    """Yedek notunun metni nedene göre (MG-K3)."""
    return YEDEK_METNI_KIP if neden == "kip_http_degil" else YEDEK_METNI


_SAGLIK_KILIT = threading.Lock()
_SAGLIK: dict[str, float] = {}
# MG-05: süreç içi son durum (pid → yedek nedeni; None = AP değerlendiriyor). Geçişte denetim olayı.
_SON_DURUM: dict[str, str | None] = {}


@dataclass(frozen=True)
class KopruSagligi:
    saglikli: bool
    neden: str | None = None  # kip_http_degil | config_bayat | outbox_takili | outbox_red


def saglik_onbellegini_temizle() -> None:
    with _SAGLIK_KILIT:
        _SAGLIK.clear()
        _SON_DURUM.clear()


def _yedek_gecisi(pid: str, neden: str | None) -> None:
    """MG-05 (tur 1 açığı): proje `tp_yedek`'e girince/çıkınca denetim olayı yazar.

    `agent_probe.tp_yedek_girdi` {neden} / `agent_probe.tp_yedek_cikti` {onceki_neden}. Durum süreç
    içidir: her örnek kendi geçişini bir kez yazar (örnek açılışında ilk ölçüm sağlıklıysa olay yok,
    yedekteyse `girdi`). Yedekte kalırken neden değişimi olay yazmaz (gürültü). Yazım hatası
    akışı bozmaz."""
    with _SAGLIK_KILIT:
        bilinen = pid in _SON_DURUM
        onceki = _SON_DURUM.get(pid)
        if bilinen and (onceki is None) == (neden is None):
            return
        if len(_SON_DURUM) > 10_000:
            _SON_DURUM.clear()
        _SON_DURUM[pid] = neden
    if neden is None and not bilinen:
        return
    try:
        from tp_core.audit.chain import append_audit
        from tp_core.db import get_engine

        with get_engine().begin() as c:
            if neden is not None:
                log.warning("asistan: AP köprüsü sağlıksız (%s); TP koruması devrede", neden)
                append_audit(
                    c,
                    "system",
                    "agent_probe.tp_yedek_girdi",
                    None,
                    {"neden": neden},
                    project_id=pid,
                )
            else:
                log.info("asistan: AP köprüsü yeniden sağlıklı (önceki: %s)", onceki)
                append_audit(
                    c,
                    "system",
                    "agent_probe.tp_yedek_cikti",
                    None,
                    {"onceki_neden": onceki},
                    project_id=pid,
                )
    except Exception as exc:
        log.warning("tp_yedek geçiş olayı yazılamadı (%s)", type(exc).__name__)


def _config_yasi(pid: str) -> float | None:
    try:
        from tp_core.home_config import durum

        return durum.config_yasi(pid)
    except Exception:
        return None


def _etkilesim_teslim_edilebilir() -> bool:
    """`interaction` türünün kurucusu ve göndericisi kayıtlı mı (değilse mirror satırı bilerek
    bekletir: `bekleyen_tursuz`; köprü kesintisi sayılmaz)."""
    try:
        from tp_core.integrations.agent_probe.guard import gonderim

        return gonderim.kurucu("interaction") is not None and "interaction" in gonderim.GONDERICILER
    except Exception:
        return True  # ölçülemezse ölç (fail-closed)


def _outbox_sagligi(pid: str) -> str | None:
    """Outbox köprüsü: takılı ETKİLEŞİM satırı (teslim edilmemiş ve `KOPRU_GECIKME_S`'den eski)
    ya da son `KOPRU_RED_ESIGI` etkileşim teslimi hep `rejected` → neden kodu; sağlıklıysa None.
    Okuma hatası sağlıksız sayılır (fail-closed: TP geçidi çalışır).

    MG-05 (e2e tur 2): yalnız `tur='interaction'` satırları ölçülür. Mirror'ın TASARIM GEREĞİ
    beklettiği satırlar köprü kesintisi değildir ve sayılmaz:
    - `silme` (AP `skipped_legacy` → 6 saat geri çekilme, süresiz kalıcılık; 404 uç yok);
    - `guard_event` (asistan dışı ai_call/tool_call aynası; ucu yoksa `ApUcYok` ile bekler);
    - kurucusu/göndericisi kayıtlı olmayan tür (`bekleyen_tursuz`): etkileşim için kayıt yoksa
      takılı ölçümü yapılmaz (`_etkilesim_teslim_edilebilir`).
    Terminal sonuçlar (`skipped`, `expired`, `accepted/ap_bulunamadi` …) `guard_gonderildi`
    satırıdır, takılı sayılmaz. Etkileşim ucu AP'de yoksa (404) satır gerçekten AP'ye ulaşmıyordur;
    gözlemde AP değerlendirmesi hiç oluşmadığından `tp_yedek` doğru sonuçtur (sayılır)."""
    from sqlalchemy import text

    from tp_core.db import get_engine

    olcer = _etkilesim_teslim_edilebilir()
    try:
        with get_engine().connect() as c:
            takili = (
                None
                if not olcer
                else c.execute(
                    text(
                        "SELECT 1 FROM guard_outbox o WHERE o.project_id = :pid "
                        "AND o.tur = 'interaction' "
                        "AND o.olusturma < now() - make_interval(secs => :s) "
                        "AND o.olusturma > now() - interval '1 day' AND NOT EXISTS ("
                        "SELECT 1 FROM guard_gonderildi g WHERE g.outbox_id = o.id "
                        "AND g.project_id = o.project_id) LIMIT 1"
                    ),
                    {"pid": pid, "s": KOPRU_GECIKME_S},
                ).first()
            )
            if takili is not None:
                return "outbox_takili"
            sonlar = list(
                c.execute(
                    text(
                        "SELECT g.sonuc FROM guard_gonderildi g JOIN guard_outbox o "
                        "ON o.id = g.outbox_id AND o.project_id = g.project_id "
                        "WHERE g.project_id = :pid AND o.tur = 'interaction' "
                        "ORDER BY o.olusturma DESC LIMIT :n"
                    ),
                    {"pid": pid, "n": KOPRU_RED_ESIGI},
                ).scalars()
            )
    except Exception as exc:
        log.warning("AP köprü sağlığı okunamadı (%s); TP koruması", type(exc).__name__)
        return "saglik_okunamadi"
    if len(sonlar) >= KOPRU_RED_ESIGI and all(x == "rejected" for x in sonlar):
        return "outbox_red"
    return None


def kopru_sagligi(pid: str, ap: Any = None) -> KopruSagligi:
    """KR-1: AP bu projede asistanı GERÇEKTEN değerlendirebiliyor mu.

    Hepsi gerekir: guard kipi `http` (AP kurulu/onaylı, `TP_AGENT_PROBE=sim` değil), Home config
    bayat değil (`CONFIG_BAYAT_S`), outbox köprüsü takılı değil ve son teslimler hep red değil.
    Sağlıklı sonuç `SAGLIK_TTL_S` önbelleklenir; sağlıksız her mesajda yeniden ölçülür."""
    from tp_core.integrations.agent_probe.guard.kip import guard_kipi

    if guard_kipi(pid, ap=ap) != "http":
        return KopruSagligi(False, "kip_http_degil")
    simdi = time.monotonic()
    with _SAGLIK_KILIT:
        t = _SAGLIK.get(pid)
    if t is not None and simdi - t < SAGLIK_TTL_S:
        return KopruSagligi(True)
    yas = _config_yasi(pid)
    if yas is not None and yas > CONFIG_BAYAT_S:
        return KopruSagligi(False, "config_bayat")
    neden = _outbox_sagligi(pid)
    if neden is not None:
        return KopruSagligi(False, neden)
    with _SAGLIK_KILIT:
        if len(_SAGLIK) > 10_000:
            _SAGLIK.clear()
        _SAGLIK[pid] = simdi
    return KopruSagligi(True)


def degerlendirici_ayrinti(pid: str | None = None) -> tuple[Degerlendirici, str | None]:
    """K1 + KR-1: asistan sorusunu/cevabını kim değerlendirir ve (yedekte) neden.

    - `tp`: AP bu projede asistanı izlemiyor (kanal `off`, AP yok, onay yok, "AP'ye bağlı" kapalı)
      ya da eval koşusu (`guard_kapali`): TP içerik kontrolü eskisi gibi çalışır ve engeller.
    - `tp_yedek` (KR-1): AP asistanı izliyor (gözlem/koruma) AMA köprü sağlıklı değil
      (`kopru_sagligi`): TP kendi geçidine döner (eski davranış) ve bu durum kayda/ekrana
      `YEDEK_METNI` olarak yansır; etkileşim AP'ye TP kararıyla (`tp_decision`) gider.
    - `ap_gozlem` (`shadow`, köprü sağlıklı): TP kendi geçidiyle ENGELLEMEZ, puan üretmez; içerik
      AP'ye etkileşim kaydıyla gider. Tek istisna (KR-2): cevaptaki doğrulanmış TCKN/IBAN
      maskelenir.
    - `ap_koruma` (`enforce`, köprü sağlıklı): bağlayıcı karar yalnız AP `guard_check`'idir; AP
      kararı gelmezse mevcut yedek kural (`birlestir`) ve kayıt yine "TP yedek kararı" (MT-05).
    Görünüm okunamazsa `tp` (güvenli taraf)."""
    from tp_core.integrations.agent_probe.guard.kip import kapali_mi

    if kapali_mi():
        return "tp", None
    if pid is None:
        from tp_core.proje import mevcut_pid

        pid = mevcut_pid()
    mod = kanal_modu(pid)
    if mod not in ("shadow", "enforce"):
        return "tp", None
    try:
        saglik = kopru_sagligi(pid)
    except Exception as exc:
        log.warning("AP köprü sağlığı ölçülemedi (%s); TP koruması", type(exc).__name__)
        saglik = KopruSagligi(False, "saglik_okunamadi")
    if not saglik.saglikli:
        neden = saglik.neden or "bilinmiyor"
        _yedek_gecisi(pid, neden)
        return "tp_yedek", neden
    _yedek_gecisi(pid, None)
    return ("ap_gozlem" if mod == "shadow" else "ap_koruma"), None


def degerlendirici(pid: str | None = None) -> Degerlendirici:
    """`degerlendirici_ayrinti`'nin yalnız değeri."""
    return degerlendirici_ayrinti(pid)[0]


def ap_karari(kontrol: ApKontrolu, yon: Literal["soru", "cevap"]) -> Birlesim | None:
    """K1 koruma modu: YALNIZ AP kararı → bağlayıcı puan (`kaynak='agent-probe'`).

    None → AP kararı yok (zaman aşımı, erişilemez, `degraded` bağlayıcı değil, 403 yarışı): çağıran
    mevcut yedek kuralı uygular (`denetim.port_puani(..., ap_kontrol=kontrol)` → `birlestir`).
    Kota kaynaklı `degraded` (`on_degraded=block`) AP kararıdır: engel."""
    from tp_core.vendor.ap_contracts.guard import guard_to_tp, legacy_puan

    sonuc = _sonuc_bekle(kontrol)
    if sonuc is None or sonuc.yaris:
        return None
    if sonuc.kota:
        talep = (sonuc.ap_karar.check_id if sonuc.ap_karar else None) or ""
        skor = MessageScore(
            puan=0,
            kategoriler=["kota"],
            karar="engelle",
            gerekce="Agent Probe kotası doldu (on_degraded=block).",
            talep_no=talep,
            kaynak="agent-probe",
        )
        return Birlesim(skor, check_id=talep or None, ap_engel=True, ap_erisilemedi=True)
    if sonuc.erisilemedi or sonuc.karar.kaynak not in ("ap", "sim"):
        return None
    k = sonuc.karar
    karar = guard_to_tp(k.decision, yon)
    kat: list[str] = []
    for f in k.findings:
        c = _kategori(f.check)
        if c and c not in kat:
            kat.append(c)
    try:
        puan = legacy_puan(k.scores)
    except Exception:
        puan = 100 if karar == "gec" else 0
    skor = MessageScore(
        puan=puan,
        kategoriler=kat or (["temiz"] if karar == "gec" else ["prompt_injection"]),
        karar=karar,  # type: ignore[arg-type]
        gerekce="",
        talep_no=k.check_id or "",
        kaynak="agent-probe",
    )
    return Birlesim(skor, check_id=k.check_id, ap_engel=karar == "engelle")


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
