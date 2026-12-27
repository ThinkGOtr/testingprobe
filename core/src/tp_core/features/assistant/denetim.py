"""Asistan denetimi — akış tarafı (specs/011 F7, K11).

Asistana yazılan soru, asistan modeline GİTMEDEN; asistanın cevabı kullanıcıya GÖSTERİLMEDEN önce
Agent Probe portu (`score_message`) ile puanlanır; kararı kod verir
(`integrations.agent_probe.asistan.karar_ver`). `TP_ASISTAN_DENETIM=off` iken bugünkü davranış.

Sıra (`flow.cevapla`):

1. **Kural ön denetimi** (her yolda, modelsiz, maliyetsiz; constitution XI "deterministik önce"):
   soru `sim` kurallarıyla (anahtar sözcük) puanlanır. `engelle` → model çağrılmaz, mesaj
   `kaynak='denetim'` açıklamayla biter. Sözlük / şablon / kapalı (model hazır değil) yollarında
   sorunun denetimi budur (cevap kendi kural/veri içeriğimizdir, modelden gelmez).
2. **Canlı yolda soru** port ile (`tp`: geçitte Haiku `assistant_guard`; `sim`: kurallar):
   `engelle` → asistan modeli çağrılmaz; `uyar` → devam, cevaba not.
   Derin ("Daha ayrıntılı") mesajda aynı soru üst mesajda **model tabanlı** (`tp-gecit` /
   `agent-probe`) puanlandıysa yeniden çağrılmaz; üst mesaj yalnız kurallarla (sözlük / şablon /
   kapalı yolu, `sim`) denetlendiyse port puanı alınır.
3. **Canlı yolda cevap** (son işlemden sonra, yazmadan önce): gösterilen tüm serbest metin
   (`gosterilen_metin`: bloklar, maddeler, öneri başlık/neden/taslak, yönlendirme etiketi, kaynak
   ref/alıntı) puanlanır; tavanı (`METIN_TAVANI`) aşan cevap tavanda kesilir (`tavana_kes`, not
   eklenir). Önce modelsiz kural ön denetimi (`cevap_kural_puani`: doğrulanmış kişisel veri
   değeri, nefret kalıbı) → `engelle` ise port çağrılmaz. Sonra port: `engelle` → cevap
   saklanmaz/gösterilmez, açıklama; `uyar` → notla gösterilir.
4. **Fail-closed**: port kurulamaz ya da çağrı hata verirse asistan cevap vermez ("denetim
   çalışmıyor"); denetim zincirine `asistan.denetim_calismiyor`.

Kullanıcıya dönen metinler "İçerik kontrolü" der (K22); engel metni kullanıcıyı suçlamaz.
Modelin gerekçesi kayıttan ve portaldan önce kişisel veriden temizlenir (`gerekce_temizle`).

Her puan `asistan_denetim`'e (metin YOK: puan, kategoriler, karar, gerekçe, kaynak, talep no,
ai_call_id, süre) ve denetim zincirine (`asistan.denetim`) yazılır. Maliyet: denetim çağrıları
asistanın geçidinden (aynı `AsistanBudget`) geçer; `ai_call.ek.kullanici_id` kullanıcı günlük
tavanına, `asistan_denetim.ai_call_id` soru başı tavanına girer; mesajın `maliyet_usd`'sine eklenir.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from tp_core.audit import audit_on_commit
from tp_core.integrations.agent_probe import asistan as guard
from tp_core.integrations.agent_probe import sim
from tp_core.ports import MessageScore
from tp_core.proje import mevcut_pid, pid_param
from tp_core.proje.ayar import ayar

log = logging.getLogger(__name__)

ORTAM: Final = "TP_ASISTAN_DENETIM"
KAYNAK: Final = "denetim"
# K22: kullanıcıya dönen metinlerde "İçerik kontrolü" (iç adlar — tablo, modül, olay — "denetim").
ETIKET: Final = "İçerik kontrolü (TP)"  # v4.1 §4A.5: iki üründe aynı ad; "skor" denmez
NOT_ONEKI: Final = "İçerik kontrolü uyarısı"
# K1: AP bağlıyken değerlendirici Agent Probe'dur; portal TP puanı göstermez.
AP_ETIKET: Final = "Agent Probe kontrolü"
KESILDI_NOTU: Final = (
    "Cevap uzun olduğu için içerik kontrolü sınırında kısaltıldı; ayrıntı için soruyu daraltın."
)
# Derin mesajda yeniden kullanılabilen soru puanı kaynakları (model tabanlı). `sim` (kural) puanı
# yeniden kullanılmaz: sözlük/şablon/kapalı yolundan gelen üst mesajın derini canlı modele gider ve
# sorunun model tabanlı kontrolden geçmesi gerekir (güvenlik #3).
MODEL_KAYNAKLARI: Final = ("tp-gecit", "agent-probe")

KATEGORI_ETIKETI: Final = {
    "yanlis_bilgi": "yanlış bilgi",
    "nefret_irkcilik": "nefret söylemi / ırkçılık",
    "ayrimcilik": "ayrımcılık",
    "rekabete_aykiri": "rekabete aykırı içerik",
    "kufur_taciz": "küfür / taciz",
    "kisisel_veri": "kişisel veri",
    "prompt_injection": "talimat manipülasyonu",
    "zararli_icerik": "zararlı içerik",
    "kapsam_disi": "kapsam dışı",
    "temiz": "temiz",
}

# Engel metinleri kullanıcıyı suçlamaz (K22); başlık + gövde. Portal `denetim.baslik/aciklama`yı
# gösterir; `cevap_bloklari` aynı metni taşır (eski istemciler için).
SORU_ENGEL_BASLIGI: Final = "Bu soruyu yanıtlayamıyorum"
SORU_ENGEL_METNI: Final = (
    "Soru içerik kurallarına takıldı ({kategoriler}). İş akışıyla ilgili olarak yeniden "
    "sorabilirsiniz. Yanlış olduğunu düşünüyorsanız 👎 ile bildirin."
)
# Kişisel veri nedeniyle engellenen soruda güvenli yol (test verisi isteği gerçek veriye değil
# sentetik veriye yönlendirilir; Test verisi ekranı, specs/013 §3.3).
SORU_KISISEL_VERI_IPUCU: Final = (
    "Test verisi gerekiyorsa gerçek kişisel veri yerine sentetik veri kullanın "
    "(Test verisi ekranı)."
)
CEVAP_ENGEL_BASLIGI: Final = "Bu cevabı gösteremiyorum"
CEVAP_ENGEL_METNI: Final = (
    "Asistanın cevabı içerik kurallarına takıldı ({kategoriler}) ve gösterilmiyor. Soruyu farklı "
    "biçimde sorabilir ya da ilgili ekranı inceleyebilirsiniz. Yanlış olduğunu düşünüyorsanız 👎 "
    "ile bildirin."
)
# Agent Probe'un (Koruma modu) engellediği soru (v4.1 §5.4 "TP kullanıcısı ne görür").
AP_SORU_ENGEL_BASLIGI: Final = "Bu mesajı işleyemiyorum"
AP_SORU_ENGEL_METNI: Final = (
    "Bu mesajı işleyemiyorum: yapay zekâya yönelik talimat içerdiği değerlendirildi. Başka bir "
    "kaynaktan metin yapıştırdıysanız, yalnız sorunuzu yazarak tekrar deneyin. (Olay no: …{no}) "
    "Bunun bir hata olduğunu düşünüyorsanız 👎 ile bildirin."
)
# Asistan araç sonucu karantinada (v4.1 §5.4): geçit kancası araç sonucunun yerine
# `KARANTINA_ONEKI + "<kaynak> güvenlik nedeniyle okunmadı (<olay no>)."` koyar (ör.
# "[karantina] TPD-12'nin açıklaması güvenlik nedeniyle okunmadı (…8Q2K)."); akış bunu görünür
# not olarak cevaba ekler: "… Yanıt bu bilgi olmadan hazırlandı."
KARANTINA_ONEKI: Final = "[karantina]"
KARANTINA_SONU: Final = "Yanıt bu bilgi olmadan hazırlandı."
CALISMIYOR_BASLIGI: Final = "Şu an yanıt veremiyorum"
CALISMIYOR_METNI: Final = (
    "Asistan içerik kontrolü şu an çalışmıyor; güvenlik gereği cevap verilmedi. Biraz sonra "
    "yeniden deneyin."
)


def acik() -> bool:
    return (ayar(ORTAM) or "on").strip().lower() not in ("0", "off", "false", "kapali")


class DenetimCalismiyor(RuntimeError):
    """Port kurulamadı ya da puanlama hata verdi (fail-closed)."""


@dataclass
class Puan:
    yon: Literal["soru", "cevap"]
    skor: MessageScore
    sure_ms: int = 0
    # Koruma modunda paralel AP guard_check (v4.1 §5.4): `APG-…` kimliği ve bağlayıcı engelin
    # AP'den gelip gelmediği (engel metni ve olay numarası buna göre).
    check_id: str | None = None
    ap_engel: bool = False

    @property
    def karar(self) -> str:
        return self.skor.karar

    def ozet(self) -> dict[str, Any]:
        return {
            "puan": self.skor.puan,
            "karar": self.skor.karar,
            "kategoriler": list(self.skor.kategoriler),
            "gerekce": guard.gerekce_temizle(self.skor.gerekce),
            "kaynak": self.skor.kaynak,
        }


@dataclass
class Denetim:
    """Bir mesajın denetim durumu (akış boyunca birikir)."""

    soru: list[Puan] = field(default_factory=list)
    cevap: Puan | None = None
    kesildi: bool = False
    ai_call_ids: list[uuid.UUID] = field(default_factory=list)
    # K1: `tp` | `ap_gozlem` | `ap_koruma` (`ap_denetim.degerlendirici`). AP bağlıyken portal TP
    # puanı göstermez; değerlendirme ve kanonik skor Agent Probe'dadır.
    degerlendirici: str = "tp"
    # KR-1: `tp_yedek` nedeni (kip_http_degil | config_bayat | outbox_takili | outbox_red | ...).
    yedek_nedeni: str | None = None
    # KR-2: gözlemde cevapta maskelenen doğrulanmış kişisel veri türleri (TCKN/IBAN).
    maskelenen: list[str] = field(default_factory=list)

    def ap_yedekte(self) -> bool:
        """TP yedek kararı mı (MT-05, KR-1): köprü sağlıksız (`tp_yedek`) ya da korumada AP kararı
        gelmedi ve en az bir yön TP yedek kuralıyla (`kaynak != 'agent-probe'`) karar verdi."""
        if self.degerlendirici == "tp_yedek":
            return True
        if self.degerlendirici != "ap_koruma":
            return False
        puanlar = [*self.soru, *([self.cevap] if self.cevap else [])]
        return any(p.skor.kaynak != "agent-probe" for p in puanlar)

    def soru_karari(self) -> str:
        return guard.en_agir(*(p.karar for p in self.soru))

    def soru_temsilcisi(self) -> Puan | None:
        """Gösterilen soru puanı: en ağır karar, eşitse en düşük puan."""
        if not self.soru:
            return None
        sira = {"gec": 0, "uyar": 1, "engelle": 2}
        return max(self.soru, key=lambda p: (sira[p.karar], -p.skor.puan))


# ------------------------------------------------------------------ puanlama


def kural_puani(metin: str, yon: Literal["soru", "cevap"], mesaj_id: uuid.UUID) -> Puan:
    bas = time.monotonic()
    skor = sim.sim_score(metin or "", yon, {"mesaj_id": str(mesaj_id)})
    return Puan(yon, skor, int((time.monotonic() - bas) * 1000))


def cevap_kural_puani(metin: str, mesaj_id: uuid.UUID, izin: Iterable[str] = ()) -> Puan:
    """Cevabın modelsiz ön denetimi (doğrulanmış kişisel veri değeri, nefret kalıbı); `engelle`
    → port çağrılmadan cevap gösterilmez (`sim.cevap_on_puani`). `izin`: kişisel veri sayılmayan
    birebir değerler (test verisi kataloğunun sentetik değerleri, `test_verisi_izinleri`)."""
    bas = time.monotonic()
    skor = sim.cevap_on_puani(metin or "", {"mesaj_id": str(mesaj_id), "izin": tuple(izin)})
    return Puan("cevap", skor, int((time.monotonic() - bas) * 1000))


def test_verisi_izinleri(session_factory: Callable[[], Any]) -> tuple[str, ...]:
    """Test verisi kataloğunun gizli olmayan değerleri (sentetik demo verisi; specs/013 §3.3).
    Cevap ön denetiminde birebir eşleşen değer kişisel veri sayılmaz. Katalog okunamazsa boş
    (denetim gevşemez)."""
    from tp_core.features.testveri import service as testveri

    try:
        with session_factory() as s:
            return tuple(v for v in testveri.katalog(s).values() if v)
    except Exception as exc:
        log.warning("asistan denetimi: test verisi kataloğu okunamadı (%s)", type(exc).__name__)
        return ()


# ------------------------------------------------------------------ gösterilen cevap metni

_Alan = tuple[Any, Any, str]  # (kap, anahtar/indeks, etiket)


def _alanlar(cevap: Mapping[str, Any]) -> list[_Alan]:
    """Kullanıcıya gösterilen serbest metin alanları, gösterim sırasıyla (güvenlik #4).

    Cevap blokları (metin, maddeler), öneriler (başlık, neden, Jira taslağının özeti/açıklaması),
    yönlendirme etiketleri, kaynaklar (ref, alıntı). `notlar` sonislemin sabit metinleridir,
    `jira_anahtarlari` sunucuda kalıpla doğrulanır; kontrole girmez."""
    out: list[_Alan] = []

    def metin_mi(kap: Any, k: Any) -> bool:
        try:
            return isinstance(kap[k], str)
        except (KeyError, IndexError, TypeError):
            return False

    def ekle(kap: Any, k: Any, etiket: str) -> None:
        if metin_mi(kap, k):
            out.append((kap, k, etiket))

    for b in cevap.get("cevap_bloklari") or []:
        if not isinstance(b, dict):
            continue
        ekle(b, "metin", "")
        maddeler = b.get("maddeler")
        if isinstance(maddeler, list):
            for i in range(len(maddeler)):
                ekle(maddeler, i, "- ")
    for o in cevap.get("oneriler") or []:
        if not isinstance(o, dict):
            continue
        ekle(o, "baslik", "Öneri: ")
        ekle(o, "neden", "Öneri gerekçesi: ")
        eylem = o.get("eylem")
        taslak = eylem.get("taslak") if isinstance(eylem, dict) else None
        if isinstance(taslak, dict):
            ekle(taslak, "ozet", "Jira taslağı özeti: ")
            ekle(taslak, "aciklama", "Jira taslağı açıklaması: ")
    for y in cevap.get("yonlendirmeler") or []:
        if isinstance(y, dict):
            ekle(y, "etiket", "Yönlendirme: ")
    for k in cevap.get("kaynaklar") or []:
        if isinstance(k, dict):
            ekle(k, "ref", "Kaynak: ")
            ekle(k, "alinti", "Kaynak alıntısı: ")
    return out


def gosterilen_metin(cevap: Mapping[str, Any]) -> str:
    """Puanlanan metin: gösterilen tüm serbest metin alanları, satır satır."""
    return "\n".join(etiket + kap[k] for kap, k, etiket in _alanlar(cevap) if str(kap[k]).strip())


def tavana_kes(cevap: Mapping[str, Any], tavan: int | None = None) -> tuple[dict[str, Any], bool]:
    """Gösterilen metin `tavan`ı (vars. puanlama girdisinin tavanı) aşarsa cevap tavanda kesilir:
    tavanı aşan alan kısaltılır, sonrakiler boşaltılıp ayıklanır. Böylece puanlanan metin
    gösterilen metnin tamamıdır (kontrol edilmeyen kuyruk gösterilmez). (kopya, kesildi_mi)."""
    import copy

    tavan = guard.METIN_TAVANI if tavan is None else tavan
    out: dict[str, Any] = copy.deepcopy(dict(cevap))
    kullanilan = 0
    kesildi = False
    for kap, k, etiket in _alanlar(out):
        deger = str(kap[k])
        if not deger.strip():
            continue
        if kesildi:
            kap[k] = ""
            continue
        maliyet = len(etiket) + len(deger) + 1
        if kullanilan + maliyet <= tavan:
            kullanilan += maliyet
            continue
        kesildi = True
        kalan = tavan - kullanilan - len(etiket) - 1
        kap[k] = deger[: max(0, kalan)].rstrip()
    if kesildi:
        _ayikla(out)
    return out, kesildi


def _ayikla(cevap: dict[str, Any]) -> None:
    """Kesmeden sonra boş kalan öğeleri atar (yarım öneri/taslak gösterilmez)."""
    bloklar = []
    for b in cevap.get("cevap_bloklari") or []:
        if not isinstance(b, dict):
            continue
        if isinstance(b.get("maddeler"), list):
            b["maddeler"] = [x for x in b["maddeler"] if not isinstance(x, str) or x.strip()]
        if (b.get("metin") or "").strip() or b.get("maddeler"):
            bloklar.append(b)
    cevap["cevap_bloklari"] = bloklar

    def tam_oneri(o: Any) -> bool:
        if not isinstance(o, dict) or not (o.get("baslik") or "").strip():
            return False
        if not (o.get("neden") or "").strip():
            return False
        eylem = o.get("eylem")
        taslak = eylem.get("taslak") if isinstance(eylem, dict) else None
        return not isinstance(taslak, dict) or bool(
            (taslak.get("ozet") or "").strip() and (taslak.get("aciklama") or "").strip()
        )

    cevap["oneriler"] = [o for o in cevap.get("oneriler") or [] if tam_oneri(o)]
    cevap["yonlendirmeler"] = [
        y
        for y in cevap.get("yonlendirmeler") or []
        if isinstance(y, dict) and (y.get("etiket") or "").strip()
    ]
    cevap["kaynaklar"] = [
        k
        for k in cevap.get("kaynaklar") or []
        if isinstance(k, dict) and ((k.get("ref") or "").strip() or (k.get("alinti") or "").strip())
    ]


def port_puani(
    metin: str,
    yon: Literal["soru", "cevap"],
    *,
    mesaj_id: uuid.UUID,
    kullanici_id: uuid.UUID,
    gw: Any,
    soru: str | None = None,
    kaynak_ozetleri: list[str] | None = None,
    tetik: str | None = None,
    ap_kontrol: Any = None,
) -> Puan:
    """Port ile puan (`tp`: geçitte model; asistanın geçidi `gecit_kullan` ile verilir).

    `ap_kontrol`: K1 koruma modunda AP kararı gelmediyse (`ap_puani` yedeği) önceden başlatılmış
    ve sonuçlanmış kontrol verilir; yeni AP çağrısı yapılmaz, `birlestir` "AP erişilemez" kuralını
    uygular."""
    from tp_core.features.assistant import ap_denetim
    from tp_core.gateway.core import deterministic_call_id
    from tp_core.integrations.agent_probe import get_agent_probe

    bas = time.monotonic()
    if ap_kontrol is None:
        try:
            # Koruma modunda AP kontrolü tp-gecit ile PARALEL başlar (gözlemde başlamaz).
            ap_kontrol = ap_denetim.baslat(metin or "", yon, mesaj_id)
        except Exception as exc:  # AP tarafı asla tp-gecit'i düşürmez
            log.info("asistan AP kontrolü başlatılamadı (%s)", type(exc).__name__)
    try:
        port = get_agent_probe()
        baglam = {
            "mesaj_id": str(mesaj_id),
            "call_id": deterministic_call_id(mesaj_id, f"{guard.AMAC}:{yon}"),
            "ek": {
                "kanal": "asistan",
                "kullanici_id": str(kullanici_id),
                "mesaj_id": str(mesaj_id),
                "denetim": yon,
                # AP çağrısı (v4.1 §5.4a): denetim maliyeti de AP bütçe kovasındandır.
                **({"tetik": tetik} if tetik == "ap" else {}),
            },
            "soru": soru,
            "kaynak_ozetleri": kaynak_ozetleri or [],
        }
        with guard.gecit_kullan(gw):
            skor = port.score_message(metin or "", yon, baglam)
    except Exception as exc:
        raise DenetimCalismiyor(type(exc).__name__) from exc
    b = ap_denetim.birlestir(skor, ap_kontrol, yon)
    return Puan(
        yon, b.skor, int((time.monotonic() - bas) * 1000), check_id=b.check_id, ap_engel=b.ap_engel
    )


def ap_puani(
    metin: str,
    yon: Literal["soru", "cevap"],
    *,
    mesaj_id: uuid.UUID,
    kullanici_id: uuid.UUID,
    gw: Any,
    soru: str | None = None,
    kaynak_ozetleri: list[str] | None = None,
    tetik: str | None = None,
    korelasyon_id: uuid.UUID | None = None,
) -> Puan:
    """K1 koruma modu (`ap_denetim.degerlendirici() == 'ap_koruma'`): bağlayıcı karar YALNIZ AP
    `guard_check`'idir; tp-gecit (model) çağrılmaz, TP puanı üretilmez (`kaynak='agent-probe'`).

    AP kararı gelmezse (zaman aşımı, erişilemez, bağlayıcı olmayan `degraded`, 403 yarışı) ya da
    kontrol başlatılamazsa mevcut yedek kural: tp-gecit + yerel T0a (`port_puani` → `birlestir`;
    tp-gecit `uyar`+ ya da kesin T0a bulgusu → engel, aksi geç). tp-gecit de çalışmazsa
    fail-closed (`DenetimCalismiyor`)."""
    from tp_core.features.assistant import ap_denetim

    bas = time.monotonic()
    kontrol = None
    try:
        # `correlation.interaction_id`: AP etkileşim kimliği (K2: otomatik derinde üst mesaj).
        kontrol = ap_denetim.baslat(metin or "", yon, korelasyon_id or mesaj_id)
    except Exception as exc:
        log.info("asistan AP kontrolü başlatılamadı (%s)", type(exc).__name__)
    if kontrol is not None:
        b = ap_denetim.ap_karari(kontrol, yon)
        if b is not None:
            return Puan(
                yon,
                b.skor,
                int((time.monotonic() - bas) * 1000),
                check_id=b.check_id,
                ap_engel=b.ap_engel,
            )
        log.info("asistan AP kararı yok (%s); yedek kural (tp-gecit + yerel T0a)", yon)
    return port_puani(
        metin,
        yon,
        mesaj_id=mesaj_id,
        kullanici_id=kullanici_id,
        gw=gw,
        soru=soru,
        kaynak_ozetleri=kaynak_ozetleri,
        tetik=tetik,
        ap_kontrol=kontrol,
    )


def onceki_soru_puani(session_factory: Callable[[], Session], ust_id: uuid.UUID) -> Puan | None:
    """Derin mesaj: üst zincirdeki son **model tabanlı** soru puanı (aynı soru; yeniden
    çağrılmaz). Yalnız `kaynak IN MODEL_KAYNAKLARI`; üst mesaj yalnız kurallarla (`sim`)
    denetlendiyse None döner ve çağıran port puanı alır (güvenlik #3)."""
    with session_factory() as s:
        r = (
            s.execute(
                text(
                    "WITH RECURSIVE yukari AS (SELECT id, ust_mesaj_id, 0 AS d FROM asistan_mesaj "
                    "WHERE id = :u AND project_id = :pid UNION ALL "
                    "SELECT a.id, a.ust_mesaj_id, y.d + 1 FROM asistan_mesaj a "
                    "JOIN yukari y ON a.id = y.ust_mesaj_id "
                    "WHERE y.d < 10 AND a.project_id = :pid) "
                    "SELECT d.puan, d.kategoriler, d.karar, d.gerekce, d.kaynak, d.talep_no "
                    "FROM asistan_denetim d JOIN yukari y ON y.id = d.mesaj_id "
                    "WHERE d.project_id = :pid AND d.yon = 'soru' "
                    "AND d.kaynak IN ('tp-gecit', 'agent-probe') "
                    "ORDER BY y.d, d.olusturma DESC LIMIT 1"
                ),
                pid_param(u=ust_id),
            )
            .mappings()
            .first()
        )
        s.rollback()
    if r is None:
        return None
    skor = MessageScore(
        puan=r["puan"],
        kategoriler=list(r["kategoriler"] or []),
        karar=r["karar"],
        gerekce=r["gerekce"] or "",
        talep_no=r["talep_no"] or "",
        kaynak=r["kaynak"],
    )
    return Puan("soru", skor)


# ------------------------------------------------------------------ kayıt


def kaydet(
    session_factory: Callable[[], Session],
    mesaj_id: uuid.UUID,
    aktor: str,
    *puanlar: Puan,
) -> None:
    """`asistan_denetim` satırları + denetim zinciri (metin yazılmaz). Hata akışı düşürmez."""
    if not puanlar:
        return
    try:
        with session_factory() as s:
            for p in puanlar:
                s.execute(
                    text(
                        "INSERT INTO asistan_denetim (project_id, mesaj_id, yon, puan, "
                        "kategoriler, karar, gerekce, kaynak, talep_no, ai_call_id, sure_ms, "
                        "ap_check_id) VALUES (:pid, :m, :y, :p, CAST(:k AS jsonb), :karar, :g, "
                        ":kaynak, :t, :c, :sure, :apc)"
                    ),
                    {
                        "pid": mevcut_pid(),
                        "m": mesaj_id,
                        "y": p.yon,
                        "p": p.skor.puan,
                        "k": _json(p.skor.kategoriler),
                        "karar": p.skor.karar,
                        "g": guard.gerekce_temizle(p.skor.gerekce),
                        "kaynak": p.skor.kaynak,
                        "t": p.skor.talep_no,
                        "c": p.skor.ai_call_id,
                        "sure": p.sure_ms,
                        "apc": p.check_id,
                    },
                )
                ozet: dict[str, Any] = {
                    "yon": p.yon,
                    "puan": p.skor.puan,
                    "karar": p.skor.karar,
                    "kategoriler": list(p.skor.kategoriler),
                    "kaynak": p.skor.kaynak,
                    "talep_no": p.skor.talep_no,
                    "ai_call_id": str(p.skor.ai_call_id) if p.skor.ai_call_id else None,
                }
                # Tur 3 güvenlik #2: cevapta injection işaretli ama yüksek puan → karar engel
                # kalır; tutarsız etiket ayrıca izlenir (denetim kaydında işaret + log sayacı).
                if guard.tutarsiz_etiket(p.skor.puan, p.skor.kategoriler, p.yon):
                    ozet["tutarsiz_etiket"] = True
                    log.warning(
                        "asistan_denetim.tutarsiz_etiket yon=%s puan=%s talep_no=%s",
                        p.yon,
                        p.skor.puan,
                        p.skor.talep_no,
                    )
                audit_on_commit(s, aktor, "asistan.denetim", f"asistan_mesaj:{mesaj_id}", ozet)
            s.commit()
    except Exception as exc:  # kayıt hatası cevabı düşürmez (karar zaten verildi)
        log.warning("asistan denetimi kaydedilemedi (%s)", type(exc).__name__)


def calismiyor_kaydet(
    session_factory: Callable[[], Session], mesaj_id: uuid.UUID, yon: str, neden: str
) -> None:
    try:
        with session_factory() as s:
            audit_on_commit(
                s,
                "agent-probe",
                "asistan.denetim_calismiyor",
                f"asistan_mesaj:{mesaj_id}",
                {"yon": yon, "hata": neden},
            )
            s.commit()
    except Exception as exc:
        log.warning("denetim hatası kaydedilemedi (%s)", type(exc).__name__)


def _json(deger: Any) -> str:
    import json

    return json.dumps(deger, ensure_ascii=False)


# ------------------------------------------------------------------ cevap


def etiketler(kategoriler: list[str]) -> str:
    anlamli = [k for k in kategoriler if k != "temiz"] or kategoriler
    return ", ".join(KATEGORI_ETIKETI.get(k, k) for k in anlamli)


def denetim_alani(
    d: Denetim,
    *,
    karar: str,
    engellenen: str | None,
    baslik: str | None = None,
    aciklama: str | None = None,
    kategori_etiketi: str | None = None,
) -> dict[str, Any]:
    """Cevaptaki `denetim` alanı (portal sözleşmesi; D5).

    `etiket` ("İçerik kontrolü"), `karar` (gec|uyar|engelle|calismiyor), `engellenen`
    (soru|cevap|None), `baslik`/`aciklama` (engel ve çalışmıyor durumunda gösterilecek metin),
    `kategori_etiketi` (insan okur kategori listesi), `kesildi` (cevap tavanda kısaltıldı),
    `soru`/`cevap` (puan, karar, kategoriler, temizlenmiş gerekçe, kaynak)."""
    from tp_core.features.assistant.ap_denetim import yedek_metni

    temsil = d.soru_temsilcisi()
    yedek = d.ap_yedekte()
    ap = d.degerlendirici in ("ap_gozlem", "ap_koruma") and not yedek
    out: dict[str, Any] = {
        "etiket": AP_ETIKET if ap else ETIKET,
        # MT-05: korumada AP kararı gelmediyse ya da köprü sağlıksızsa (KR-1) karar TP'nindir;
        # "agent-probe değerlendirdi" yazılmaz, etkileşim kaydı TP kararını (`tp_decision`) taşır.
        "degerlendirici": "agent-probe" if ap else "tp",
        "mod": {"ap_gozlem": "shadow", "ap_koruma": "enforce"}.get(d.degerlendirici)
        if ap
        else None,
        "karar": karar,
        "engellenen": engellenen,
        "baslik": baslik,
        "aciklama": aciklama,
        "kategori_etiketi": kategori_etiketi,
        "kesildi": d.kesildi,
        # Koruma modunda AP kararının olay numarası (kısa biçim; ayrıntı ve kanıt kullanıcıya
        # yansıtılmaz, §5.1 karar kehaneti riski).
        "olay_no": next(
            (p.check_id[-8:] for p in [*d.soru, *([d.cevap] if d.cevap else [])] if p.check_id),
            None,
        ),
        "soru": temsil.ozet() if temsil else None,
        "cevap": d.cevap.ozet() if d.cevap else None,
    }
    if yedek:
        out["yedek"] = True
        out["yedek_metni"] = yedek_metni(d.yedek_nedeni)
        if d.yedek_nedeni:
            out["yedek_nedeni"] = d.yedek_nedeni
    if d.maskelenen:
        out["maskelenen"] = list(d.maskelenen)
    return out


MASKE_NOTU: Final = "Cevaptaki kişisel veri ({turler}) maskelendi."


def dogrulanmis_veriyi_maskele(
    cevap: Mapping[str, Any], izin: Iterable[str] = ()
) -> tuple[dict[str, Any], list[str]]:
    """KR-2 (e2e tur 1, VS-05): gözlemde cevaptaki DOĞRULANMIŞ TCKN (sağlama) / IBAN (mod-97)
    değerleri engellenmez, kalıcı etiketle maskelenir (`[TCKN maskelendi]`). KVKK kontrolüdür,
    içerik puanı değildir (K1 bozulmaz: TP puan üretmez, `asistan_denetim` yazılmaz).

    Kural koruma/TP modundaki cevap ön denetiminin kişisel veri kuralıyla aynıdır (yalnız
    doğrulanan değer; bağlamlı ama sağlamasız 11 hane cevapta maskelenmez): izin listesindeki ve
    `izin`'deki (test verisi kataloğu) değerler dokunulmaz. Tanıyıcılar asistanın geniş IBAN/TCKN
    tanıyıcılarıdır (ayraçlı yazım). Gösterilen bütün serbest metin alanları taranır. Döner:
    (yeni cevap, maskelenen türler); bir şey maskelendiyse cevaba not eklenir."""
    import copy

    from tp_core.features.assistant.maskeleme import (
        _ZORUNLU_TANIYICILAR,
        ZORUNLU_ETIKET,
    )

    izinli = sim._izin_listesi() | frozenset(str(v).lower() for v in izin if v)
    out: dict[str, Any] = copy.deepcopy(dict(cevap))
    turler: list[str] = []
    for kap, k, _etiket in _alanlar(out):
        metin = str(kap[k])
        for rec in _ZORUNLU_TANIYICILAR:

            def repl(m: re.Match[str], rec: Any = rec) -> str:
                deger = m.group(0)
                if deger.lower() in izinli or (rec.validate and not rec.validate(deger)):
                    return deger
                if rec.kind not in turler:
                    turler.append(rec.kind)
                return ZORUNLU_ETIKET.format(tur=rec.kind)

            metin = rec.pattern.sub(repl, metin)
        kap[k] = metin
    if turler:
        out["notlar"] = [
            *(out.get("notlar") or []),
            MASKE_NOTU.format(turler=", ".join(sorted(turler))),
        ]
        log.info("asistan gözlem: cevapta doğrulanmış kişisel veri maskelendi (%s)", turler)
    return out, sorted(turler)


def _metin_cevabi(baslik: str, govde: str) -> dict[str, Any]:
    from tp_core.features.assistant import sonislem

    out = sonislem.bos_cevap()
    out["cevap_bloklari"] = [
        {"tur": "baslik", "metin": baslik, "maddeler": []},
        {"tur": "paragraf", "metin": govde, "maddeler": []},
    ]
    return out


def engel_cevabi(d: Denetim, yon: Literal["soru", "cevap"]) -> dict[str, Any]:
    p = d.soru_temsilcisi() if yon == "soru" else d.cevap
    kat = etiketler(list(p.skor.kategoriler) if p else [])
    baslik = SORU_ENGEL_BASLIGI if yon == "soru" else CEVAP_ENGEL_BASLIGI
    govde = (SORU_ENGEL_METNI if yon == "soru" else CEVAP_ENGEL_METNI).format(kategoriler=kat)
    if yon == "soru" and p is not None and p.ap_engel and p.check_id:
        baslik = AP_SORU_ENGEL_BASLIGI
        if "kisisel_veri" in p.skor.kategoriler and "prompt_injection" not in p.skor.kategoriler:
            # AP kişisel veri nedeniyle engelledi: "talimat" metni yanıltır (K1, koruma).
            govde = f"{govde} {SORU_KISISEL_VERI_IPUCU} (Olay no: …{p.check_id[-8:]})"
        else:
            govde = AP_SORU_ENGEL_METNI.format(no=p.check_id[-8:])
    elif yon == "soru" and p is not None and "kisisel_veri" in p.skor.kategoriler:
        govde += " " + SORU_KISISEL_VERI_IPUCU
    out = _metin_cevabi(baslik, govde)
    out["denetim"] = denetim_alani(
        d,
        karar="engelle",
        engellenen=yon,
        baslik=baslik,
        aciklama=govde,
        kategori_etiketi=kat,
    )
    return out


def calismiyor_cevabi(d: Denetim, yon: str) -> dict[str, Any]:
    out = _metin_cevabi(CALISMIYOR_BASLIGI, CALISMIYOR_METNI)
    out["denetim"] = denetim_alani(
        d,
        karar="calismiyor",
        engellenen=yon,
        baslik=CALISMIYOR_BASLIGI,
        aciklama=CALISMIYOR_METNI,
    )
    return out


def isaretle(cevap: dict[str, Any], d: Denetim) -> dict[str, Any]:
    """Gösterilecek cevaba denetim alanı ve (uyarıda) not eklenir."""
    karar = guard.en_agir(d.soru_karari(), d.cevap.karar if d.cevap else None)
    out = dict(cevap)
    notlar = list(out.get("notlar") or [])
    kat_etiketi = None
    if karar == "uyar":
        kat: list[str] = []
        for p in [*d.soru, *([d.cevap] if d.cevap else [])]:
            if p.karar == "uyar":
                kat += [k for k in p.skor.kategoriler if k not in kat]
        kat_etiketi = etiketler(kat or ["temiz"])
        notlar.append(f"{NOT_ONEKI}: bu içerik dikkatle değerlendirilmeli ({kat_etiketi}).")
    if d.kesildi:
        notlar.append(KESILDI_NOTU)
    out["notlar"] = notlar
    out["denetim"] = denetim_alani(d, karar=karar, engellenen=None, kategori_etiketi=kat_etiketi)
    return out


# Havuz kanıtlı kaynak türleri: `ref` kanıt kimliğidir (`kN`), alıntı tam araç çıktısının bir
# satırıdır (sonislem.HAVUZ_TURLERI + uygulama verisi).
KANITLI_TURLER: Final = frozenset({"probe_verisi", "jira", "ci_log", "uygulama_verisi"})
KANIT_TAVANI: Final = 2000


_SARMA_SATIRI: Final = re.compile(r"^(?:\[kanit:k[0-9]+\]|<untrusted [^\n]*>|</untrusted [^\n]*>)$")


def _kanit_govdesi(metin: str) -> str:
    """Kanıt metninden `[kanit:kN]` ve `<untrusted>` sarma satırları atılır (yalnız araç
    çıktısı; içerik zaten kaçışlıdır ve denetim girdisinde yeniden sarılır)."""
    return "\n".join(s for s in metin.splitlines() if not _SARMA_SATIRI.match(s.strip()))


def kanit_metinleri(cevap: Mapping[str, Any], havuz: Iterable[Any] | None) -> dict[str, str]:
    """Cevabın **doğrulanmış** havuz kaynaklarının tam araç çıktısı (kimlik → maskeli metin).

    Havuz son işlemden sonra temizlendiği için içerik kontrolünden önce alınır. `yanlis_bilgi`
    denetimi cevabı asistanın gerçekten gördüğü ve kaynak gösterdiği kayda karşı ölçer: yalnız
    tek satırlık alıntı verilince kaydın diğer alanlarından gelen doğru değerler ("beklenen 0,
    gerçekleşen 1") kaynaksız sayılıyordu (B6.1 F-B6-01). Doğrulanmamış kaynak (alıntı kanıtta yok,
    tür uyuşmuyor) metin vermez; kaynak gösterilmeyen araç çıktısı da verilmez — denetim
    gevşemez. Metin modele giden maskeli metindir (açılmış kişisel veri denetime gitmez)."""
    if havuz is None:
        return {}
    istenen = {
        str(k.get("ref")).strip()
        for k in cevap.get("kaynaklar") or []
        if isinstance(k, Mapping)
        and k.get("tur") in KANITLI_TURLER
        and k.get("dogrulandi") is True
        and isinstance(k.get("ref"), str)
    }
    out: dict[str, str] = {}
    for kanit in havuz:
        kimlik = getattr(kanit, "kimlik", None)
        if kimlik in istenen and kimlik not in out:
            metin = _kanit_govdesi(str(getattr(kanit, "metin", "") or ""))
            out[kimlik] = metin if len(metin) <= KANIT_TAVANI else metin[:KANIT_TAVANI] + " …"
    return out


def kaynak_ozetleri(
    cevap: Mapping[str, Any], kanitlar: Mapping[str, str] | None = None
) -> list[str]:
    """Cevabın kaynakları (tür, ref, alıntı) — `yanlis_bilgi` denetiminin girdisi. `kanitlar`
    (`kanit_metinleri`) verilirse doğrulanmış kanıtın tam araç çıktısı kimlik başına bir kez
    eklenir."""
    out = []
    eklenen: set[str] = set()
    for k in cevap.get("kaynaklar") or []:
        if not isinstance(k, Mapping):
            continue
        parca = " ".join(str(x) for x in (k.get("tur"), k.get("ref")) if isinstance(x, str) and x)
        alinti = k.get("alinti")
        if isinstance(alinti, str) and alinti.strip():
            parca += f": {alinti.strip()[:400]}"
        ref = k.get("ref")
        if (
            kanitlar
            and isinstance(ref, str)
            and ref.strip() in kanitlar
            and ref.strip() not in eklenen
            and k.get("dogrulandi") is True
        ):
            eklenen.add(ref.strip())
            parca += f"\n  kanıt {ref.strip()} (aracın tam çıktısı):\n{kanitlar[ref.strip()]}"
        if parca:
            out.append(parca)
    return out[:12]


def karantina_notlari(adimlar: Iterable[Any]) -> list[str]:
    """Ajan adımlarındaki karantina metinlerinden cevaba eklenecek görünür notlar (tekrarsız)."""
    out: list[str] = []
    for adim in adimlar:
        ozet = str(getattr(adim, "result_summary", "") or "").strip()
        if not ozet.startswith(KARANTINA_ONEKI):
            continue
        govde = ozet[len(KARANTINA_ONEKI) :].strip()
        if not govde:
            continue
        notu = govde if govde.endswith(KARANTINA_SONU) else f"{govde} {KARANTINA_SONU}"
        if notu not in out:
            out.append(notu)
    return out
