"""`guard.mirror` turu: outbox boşaltma + AP feed çekme (v4.1 §5.1 "AP → TP", §5.4 outbox).

Tur (proje başına, bağlamdaki projede):

1. **Eskime ve üst sınır** (her kipte, `tur='silme'` HARİÇ): `ESKIME_GUN` günden eski bekleyen
   satırlar ve proje başına `UST_SINIR` üstündeki en eski bekleyenler `guard_gonderildi.sonuc=
   'expired'` olur (UPDATE yok; yeni satır). Tarama `TARAMA_PENCERESI_GUN` ile sınırlıdır
   (mimar Ö9). **Silme olayları süresiz kalıcıdır** (§11.2-12, KVKK): AP geri gelene ya da AP
   kaldırılınca AP tarafı silene kadar bekler; büyük silme dalgası kendi satırlarını düşürmez.
2. **Silme kuyruğu önce ve ayrı** gider (kendi parti döngüsü): diğer türlerin hatası silmeyi,
   silmenin hatası diğer türleri engellemez. Kip `http` değilken de AP kurulu ve onaylıysa
   (`ap_kurulu`; ör. Guard `state=off` ama ürün kurulu) silmeler gönderilir. AP yanıtındaki
   `skipped_legacy` > 0 ise o kimlikler TAMAMLANMIŞ SAYILMAZ: satır bekler (süreç içi 6 saat geri
   çekilme), uyarı logu ve `agent_probe.silme_atlandi` denetim olayı (günde bir) yazılır. Biriken
   silme sayısı eşik üstündeyse `agent_probe.silme_birikti` (günde bir) yazılır.
3. **Kip `http` değilse** (AP kapalı/onaysız, `TP_AGENT_PROBE=sim`, eval `off`) silme dışı gönderim
   ve feed YAPILMAZ (pipeline `TP_MODEL_MODE=replay` köprü kipini etkilemez; duman 4 E-1);
   bekleyen satırlar olduğu gibi kalır. Eskime yine uygulanır.
4. **Gönderim:** bekleyenler `tur`'a göre `gonderim.KURUCULAR`'daki kurucuyla tel kaydına çevrilir
   (içerik gönderim anında okunur ve `GuardClient.prepare()` ile maskelenir). Kurucusu kayıtlı
   olmayan tür atlanır — gönderilmiş SAYILMAZ, satır bekler. Kaynak silinmişse kurucu `None` döner
   → `skipped`. Her istek ≤ `PARTI` olay, ≤ `PARTI_BAYT` tel baytı (AP sınırı 1 MB) ve yalnız bu
   projeye aittir. Hata sınıfları (kod-tur1 E2):
   - kalıcı istek hatası (`ApKaliciIstekHatasi`: 400/409/413/422, 403 `cross_project`) → parti
     ikiye bölünüp yeniden denenir; tek satırda hâlâ reddediliyorsa satır `rejected` (kuyruk
     tıkanmaz);
   - `ApUcYok` (404: uç bu AP sürümünde yok) → yalnız o tür bu turda bekler, diğerleri sürer;
   - yapılandırma hatası (401, 403 `cross_org`/`invalid_caller`, eksik org/adres) ve erişilemezlik
     → tur durur, satırlar bekler.
   `agent_probe.guard_dusus` yalnız durum değişiminde yazılır (aynı kanal/kod son `DUSUS_SESSIZ_S`
   içinde yazıldıysa tekrar yazılmaz); pid uyuşmazlığı `agent_probe.pid_uyusmazligi`.
4. **Feed:** `GET /v1/guard/feed?since=<imleç>` (sayfa başına ≤500, turda en çok `FEED_SAYFA`
   sayfa). `finding.created` → `guard_bulgu`; `exception.granted|revoked` → `guard_istisna`;
   `exception.granted` ayrıca `guard.istisna_inceleme` işini `(project_id, kaynak_hash, check_id)`
   idempotency anahtarıyla kuyruğa koyar (yalnız `guard_karar.check_id` bu projede doğrulanırsa);
   `review.resolved` → denetim zinciri (yalnız TP'nin açtığı istek; bilinmeyen `feedback_id` yok
   sayılır); `policy.published` (vendored sözleşmede yok; yerel model
   `pii_desen.PiiDesenYayini`) → doğrulanan ek PII desenleri `guard_pii_desen`'e (§5.4-2; pid ya da
   özet uyuşmazlığında, şemaya uymayan veride yazılmaz, denetim olayı yazılır, imleç ilerler);
   `interaction.scored` yok sayılır (skor `GET /v1/interactions/{id}/score` ile okunur);
   bilinmeyen tür atlanır. Her sayfadan sonra imleç `guard_feed_imlec`'e yazılır.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from pydantic import ValidationError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tp_core.audit.chain import append_audit
from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum
from tp_core.integrations.agent_probe.guard import depo, gonderim, pii_desen
from tp_core.integrations.agent_probe.guard.hazirla import (
    GuardClient,
    PidUyusmazligi,
    ek_desen_onbellegini_temizle,
)
from tp_core.integrations.agent_probe.guard.istemci import (
    ApErisilemez,
    ApKaliciIstekHatasi,
    ApSozlesmeHatasi,
    ApUcYok,
    ApYapilandirmaHatasi,
    ApYarisi,
    istemci,
)
from tp_core.integrations.agent_probe.guard.kip import guard_kipi
from tp_core.ports import GuardEvent, GuardSegment
from tp_core.vendor.ap_contracts import guard as wire

log = logging.getLogger(__name__)

AKTOR: Final = "agent-probe"
PARTI: Final = 100
ESKIME_GUN: Final = 7
UST_SINIR: Final = 10_000
TUR_PARTI_SINIRI: Final = 20  # turda en çok 2000 olay (uzun kuyruk birkaç turda boşalır)
FEED_SAYFA: Final = 5
SEGMENT_TAVANI: Final = 32 * 1024
OLAY_METIN_TAVANI: Final = 224 * 1024  # AP istek yumuşak sınırı 256 KB (Ö-13: 32 KB'ta kırpma yok)


def _segmentler(segment_id: str, metin: str) -> list[GuardSegment]:
    """Uzun içerik ≤32 KB parçalara bölünür (AP segment sınırı); toplam ≤`OLAY_METIN_TAVANI`."""
    metin = metin[:OLAY_METIN_TAVANI]
    if len(metin) <= SEGMENT_TAVANI:
        return [GuardSegment(id=segment_id, text=metin, source="model")]
    return [
        GuardSegment(
            id=f"{segment_id}#{i // SEGMENT_TAVANI}",
            text=metin[i : i + SEGMENT_TAVANI],
            source="model",
        )
        for i in range(0, len(metin), SEGMENT_TAVANI)
    ]


PARTI_BAYT: Final = 900 * 1024  # AP `/v1/guard/events` ve `:ingest` gövde sınırı 1 MB
TARAMA_PENCERESI_GUN: Final = depo.TARAMA_PENCERESI_GUN
TUR_SILME: Final = depo.TUR_SILME
DUSUS_SESSIZ_S: Final = 6 * 3600  # aynı guard_dusus (kanal, kod) bu süre içinde tekrar yazılmaz
UYARI_SESSIZ_S: Final = 24 * 3600  # silme uyarıları günde bir
SILME_GERI_CEKILME_S: Final = 6 * 3600  # skipped_legacy kimlikleri bu süre yeniden denenmez
SILME_BIRIKTI_ESIGI: Final = 100
SILME_BIRIKTI_YAS_S: Final = 24 * 3600


@dataclass
class TurSonucu:
    kip: str
    gonderilen: int = 0
    reddedilen: int = 0
    atlanan: int = 0
    bekleyen_tursuz: int = 0
    eskiyen: int = 0
    silme_gonderilen: int = 0
    silme_bekleyen: int = 0
    silme_legacy: int = 0
    silme_reddedilen: int = 0
    silme_bulunamadi: int = 0
    silme_red_kodlari: list[str] = field(default_factory=list)
    feed_olay: int = 0
    hata: str | None = None
    notlar: list[str] = field(default_factory=list)

    def ozet(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v not in (None, [], 0) or k == "kip"}


# ------------------------------------------------------------------ eskime


def eskit(conn: Connection, pid: str) -> int:
    """Eskime + üst sınır: yeni `guard_gonderildi` satırları (`expired`). Silme olayları hariç
    (süresiz). Tarama son `TARAMA_PENCERESI_GUN` günle sınırlıdır: daha eski silme dışı satırlar
    önceki turlarda zaten eskitilmiştir (mirror 30 günden uzun durmadıysa)."""
    n = conn.execute(
        text(
            "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc, hata) "
            "SELECT o.project_id, o.id, 'expired', 'eskime' FROM guard_outbox o "
            "WHERE o.project_id = :pid AND o.tur <> 'silme' "
            "AND o.olusturma < now() - make_interval(days => :g) "
            "AND o.olusturma >= now() - make_interval(days => :pg) "
            "AND NOT EXISTS (SELECT 1 FROM guard_gonderildi g WHERE g.outbox_id = o.id) "
            "ON CONFLICT ON CONSTRAINT guard_gonderildi_outbox_uq DO NOTHING"
        ),
        {"pid": pid, "g": ESKIME_GUN, "pg": TARAMA_PENCERESI_GUN},
    ).rowcount
    n += conn.execute(
        text(
            "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc, hata) "
            "SELECT b.project_id, b.id, 'expired', 'ust_sinir' FROM ("
            "SELECT o.project_id, o.id, row_number() OVER (ORDER BY o.olusturma DESC, o.id DESC) "
            "AS sira FROM guard_outbox o WHERE o.project_id = :pid AND o.tur <> 'silme' "
            "AND o.olusturma >= now() - make_interval(days => :g) AND NOT EXISTS "
            "(SELECT 1 FROM guard_gonderildi g WHERE g.outbox_id = o.id)) b WHERE b.sira > :u "
            "ON CONFLICT ON CONSTRAINT guard_gonderildi_outbox_uq DO NOTHING"
        ),
        {"pid": pid, "u": UST_SINIR, "g": ESKIME_GUN + 1},
    ).rowcount
    return int(n or 0)


# ------------------------------------------------------------------ guard_event kurucusu


def _yerel_karar(meta: dict[str, Any]) -> dict[str, Any] | None:
    if meta.get("karar") not in ("allow", "allow_quoted", "warn", "redact", "block"):
        return None
    kaynak = meta.get("kaynak") or "tp-t0"
    return {
        "decision": meta["karar"],
        "source": kaynak if kaynak in ("tp-gecit", "tp-t0", "app") else "tp-t0",
    }


def _metin(deger: Any) -> str:
    if deger is None:
        return ""
    if isinstance(deger, str):
        return deger
    return json.dumps(deger, ensure_ascii=False, default=str)


@gonderim.kurucu_kaydet("guard_event")
def guard_event_kur(conn: Connection, o: depo.OutboxSatiri) -> GuardEvent | None:
    """`ai_call` / `tool_call` referansından `GuardEvent` (içerik gönderim anında okunur)."""
    if o.kaynak_tablo == "ai_call":
        r = conn.execute(
            text(
                "SELECT amac, workflow_id, maskeli_girdi, cikti FROM ai_call "
                "WHERE id = :i AND project_id = :pid"
            ),
            {"i": o.kaynak_id, "pid": o.project_id},
        ).first()
        if r is None:
            return None
        kanal = o.channel or "output"
        ham = r.cikti if kanal == "output" else r.maskeli_girdi
        segment_id = f"ai_call:{r.amac}:{kanal}"
        workflow_id = r.workflow_id
    elif o.kaynak_tablo == "guard_icerik":
        # Asenkron içerik aynası (Ö9 / Y-Ö3): maskeli tam gövde, segmentler hazır.
        from tp_core.integrations.agent_probe.guard import ayna

        okunan = ayna.oku(conn, o.project_id, o.kaynak_id)
        if okunan is None:
            return None
        segler = [
            GuardSegment(
                id=str(sg.get("id") or "segment"),
                text=str(sg.get("text") or ""),
                source=str(sg.get("source") or "model"),
            )
            for sg in okunan[0]
            if isinstance(sg, dict) and str(sg.get("text") or "").strip()
        ]
        if not segler:
            return None
        meta = o.meta or {}
        kor = {k: v for k, v in okunan[1].items() if v is not None}
        if meta.get("workflow_id") and "job_id" not in kor:
            kor["job_id"] = str(meta["workflow_id"])
        return GuardEvent(
            event_id=str(o.id),
            project_id=o.project_id,
            occurred_at=o.olusturma,
            system=o.system,
            channel=(o.channel or "tool_result"),  # type: ignore[arg-type]
            segments=segler,
            correlation=kor,
            local_decision=_yerel_karar(meta),
            reason=o.reason if o.reason in ("mirror", "telafi", "sample") else "mirror",  # type: ignore[arg-type]
        )
    elif o.kaynak_tablo == "tool_call":
        r = conn.execute(
            text("SELECT arac, sonuc_ozeti FROM tool_call WHERE id = :i AND project_id = :pid"),
            {"i": o.kaynak_id, "pid": o.project_id},
        ).first()
        if r is None:
            return None
        kanal = o.channel or "tool_result"
        ham = r.sonuc_ozeti
        segment_id = f"tool:{r.arac}"
        workflow_id = None
    else:
        return None
    metin = _metin(ham)
    if not metin.strip():
        return None
    meta = o.meta or {}
    yerel = _yerel_karar(meta)
    korelasyon: dict[str, Any] = {"call_id": str(o.kaynak_id)}
    if workflow_id or meta.get("workflow_id"):
        korelasyon["job_id"] = str(workflow_id or meta.get("workflow_id"))
    return GuardEvent(
        event_id=str(o.id),
        project_id=o.project_id,
        occurred_at=o.olusturma,
        system=o.system,
        channel=kanal,  # type: ignore[arg-type]
        segments=_segmentler(segment_id, metin),
        correlation=korelasyon,
        local_decision=yerel,
        reason=o.reason if o.reason in ("mirror", "telafi", "sample") else "mirror",  # type: ignore[arg-type]
    )


# ------------------------------------------------------------------ gönderim

Durum = Literal["tamam", "tur_bekle", "dur"]

# Süreç içi geri çekilme: AP'nin `skipped_legacy` ile dokunmadığı silme satırları (outbox_id →
# yeniden deneme zamanı, monotonic). Yeniden başlatmada bir kez daha denenir; zararsız.
_GERI_CEKILME: dict[uuid.UUID, float] = {}
_GERI_CEKILME_KILIT = threading.Lock()


def _geri_cekilenler(saat: Callable[[], float] = time.monotonic) -> list[uuid.UUID]:
    simdi = saat()
    with _GERI_CEKILME_KILIT:
        for k in [k for k, t in _GERI_CEKILME.items() if t <= simdi]:
            _GERI_CEKILME.pop(k, None)
        return list(_GERI_CEKILME)


def _geri_cek(idler: Sequence[uuid.UUID], saat: Callable[[], float] = time.monotonic) -> None:
    t = saat() + SILME_GERI_CEKILME_S
    with _GERI_CEKILME_KILIT:
        if len(_GERI_CEKILME) > 100_000:
            _GERI_CEKILME.clear()
        for i in idler:
            _GERI_CEKILME[i] = t


def geri_cekilmeyi_sifirla() -> None:
    with _GERI_CEKILME_KILIT:
        _GERI_CEKILME.clear()


def _tel_bayti(kayit: Any) -> int:
    from tp_core.vendor.ap_contracts import to_wire

    try:
        govde = to_wire(kayit)
    except Exception:
        govde = getattr(kayit, "__dict__", {})
    return len(json.dumps(govde, ensure_ascii=False, default=str).encode("utf-8"))


@dataclass
class _Oge:
    o: depo.OutboxSatiri
    kayit: Any  # kurucu çıktısı (guard_event'te tel kaydı)
    bayt: int = 0


def _bayt_partileri(ogeler: list[_Oge]) -> list[list[_Oge]]:
    """≤ PARTI öğe ve ≤ PARTI_BAYT tel baytlı alt partiler (sıra korunur)."""
    out: list[list[_Oge]] = []
    cur: list[_Oge] = []
    toplam = 0
    for g in ogeler:
        if cur and (len(cur) >= PARTI or toplam + g.bayt > PARTI_BAYT):
            out.append(cur)
            cur, toplam = [], 0
        cur.append(g)
        toplam += g.bayt
    if cur:
        out.append(cur)
    return out


@dataclass
class _Yazim:
    satirlar: list[tuple[uuid.UUID, str, str | None]] = field(default_factory=list)


def _gonder(ap: ApKurulum, tur: str, grup: list[_Oge]) -> Any:
    if tur == "guard_event":
        return istemci().events(ap, [g.kayit for g in grup])
    gonderici = gonderim.GONDERICILER.get(tur)
    if gonderici is None:
        return None
    return gonderici(ap, [g.kayit for g in grup])


def _ack_isle(
    grup: list[_Oge], ack: Any, yazim: _Yazim, sonuc: TurSonucu, *, silme: bool
) -> list[uuid.UUID]:
    """Ack'i satır sonuçlarına çevirir; bekleyecek (yazılmayan) outbox kimliklerini döndürür."""
    reddedilen = {r.id for r in (ack.rejected or [])}
    bekleyen_kimlik = {str(x) for x in (getattr(ack, "bekleyen", None) or [])}
    bulunamadi = {str(x) for x in (getattr(ack, "bulunamadi", None) or [])} if silme else set()
    bekleyen: list[uuid.UUID] = []
    for g in grup:
        kimlik = getattr(g.kayit, "event_id", None) or getattr(g.kayit, "interaction_id", None)
        k = str(kimlik) if kimlik is not None else None
        if k is not None and k in bekleyen_kimlik:
            bekleyen.append(g.o.id)
        elif str(g.o.id) in reddedilen or (k is not None and k in reddedilen):
            yazim.satirlar.append((g.o.id, "rejected", "ap_reddi"))
            sonuc.reddedilen += 1
            if silme:
                _silme_reddi(sonuc, "ap_reddi")
        elif k is not None and k in bulunamadi:
            # MT-02: AP bu etkileşimi tanımıyor — tamamlanmış (yeniden denenmez) ama "silindi"
            # kanıtı değil; ayrı neden ve tur sonunda denetim olayı.
            yazim.satirlar.append((g.o.id, "accepted", "ap_bulunamadi"))
            sonuc.gonderilen += 1
            sonuc.silme_bulunamadi += 1
        else:
            yazim.satirlar.append((g.o.id, "accepted", None))
            sonuc.gonderilen += 1
            if silme:
                sonuc.silme_gonderilen += 1
    return bekleyen


def _silme_reddi(sonuc: TurSonucu, kod: str) -> None:
    sonuc.silme_reddedilen += 1
    if kod not in sonuc.silme_red_kodlari and len(sonuc.silme_red_kodlari) < 20:
        sonuc.silme_red_kodlari.append(kod)


def _grup_gonder(
    engine: Engine,
    ap: ApKurulum,
    tur: str,
    grup: list[_Oge],
    yazim: _Yazim,
    sonuc: TurSonucu,
) -> Durum:
    """Bir alt partiyi gönderir; kalıcı istek hatasında ikiye bölerek yeniden dener."""
    pid = ap.pid
    try:
        ack = _gonder(ap, tur, grup)
    except PidUyusmazligi as exc:
        _denetim(engine, pid, "agent_probe.pid_uyusmazligi", {"tur": tur, "hata": str(exc)})
        yazim.satirlar += [(g.o.id, "rejected", "pid_uyusmazligi") for g in grup]
        return "tamam"
    except ApKaliciIstekHatasi as exc:
        if len(grup) > 1:
            orta = len(grup) // 2
            for parca in (grup[:orta], grup[orta:]):
                d = _grup_gonder(engine, ap, tur, parca, yazim, sonuc)
                if d != "tamam":
                    return d
            return "tamam"
        log.warning("AP outbox satırını kalıcı olarak reddetti (%s %s)", exc.durum, exc.kod)
        yazim.satirlar.append((grup[0].o.id, "rejected", f"kalici:{exc.durum}:{exc.kod or ''}"))
        sonuc.reddedilen += 1
        if tur == TUR_SILME:
            _silme_reddi(sonuc, f"{exc.durum}:{exc.kod or ''}")
        return "tamam"
    except ApUcYok as exc:
        _dusus(engine, pid, {"kanal": "mirror", "tur": tur, "durum": exc.durum, "kod": "uc_yok"})
        return "tur_bekle"
    except ApYapilandirmaHatasi as exc:
        _dusus(engine, pid, {"kanal": "mirror", "durum": exc.durum, "kod": exc.kod})
        sonuc.hata = f"yapilandirma:{exc.kod}"
        return "dur"
    except (ApErisilemez, ApYarisi, ApSozlesmeHatasi) as exc:
        sonuc.hata = type(exc).__name__
        return "dur"
    if ack is None:  # AP'de karşılık gelen uç yok (gönderici None döndürür)
        yazim.satirlar += [(g.o.id, "skipped", f"ap_{tur}_ucu_yok") for g in grup]
        return "tamam"
    bekleyen = _ack_isle(grup, ack, yazim, sonuc, silme=tur == TUR_SILME)
    if bekleyen:
        _geri_cek(bekleyen)
        legacy = getattr(ack, "skipped_legacy", None)
        sonuc.silme_legacy += len(bekleyen) if legacy is None else int(legacy)
    return "tamam"


def _gonder_parti(
    engine: Engine, ap: ApKurulum, satirlar: Sequence[depo.OutboxSatiri], sonuc: TurSonucu
) -> bool:
    """Bir partiyi gönderir; tur sürebilirse True (yapılandırma hatası/erişilemezlikte False).
    `ApUcYok` yalnız o türü bu turda bekletir."""
    pid = ap.pid
    yazim = _Yazim()
    ogeler: dict[str, list[_Oge]] = {}
    with engine.connect() as conn:
        for o in satirlar:
            if o.tur in sonuc_bekleyen_turler(sonuc):
                continue
            kurucu = gonderim.kurucu(o.tur)
            if kurucu is None:
                sonuc.bekleyen_tursuz += 1
                continue
            try:
                kayit = kurucu(conn, o)
            except Exception as exc:  # bozuk kaynak: satır reddedilir, tur sürer
                log.warning("outbox kaydı kurulamadı (%s): %s", o.id, type(exc).__name__)
                yazim.satirlar.append((o.id, "rejected", f"kurucu: {type(exc).__name__}"))
                continue
            if kayit is None:
                yazim.satirlar.append((o.id, "skipped", "kaynak yok"))
                continue
            ogeler.setdefault(o.tur, []).append(_Oge(o, kayit))
    devam = True
    c = GuardClient()
    for tur, liste in ogeler.items():
        if tur != "guard_event" and tur not in gonderim.GONDERICILER:
            sonuc.bekleyen_tursuz += len(liste)
            continue
        hazir: list[_Oge] = []
        for g in liste:
            if tur == "guard_event":
                try:
                    g.kayit = c.prepare_event(g.kayit)
                except PidUyusmazligi as exc:
                    _denetim(
                        engine, pid, "agent_probe.pid_uyusmazligi", {"tur": tur, "hata": str(exc)}
                    )
                    yazim.satirlar.append((g.o.id, "rejected", "pid_uyusmazligi"))
                    continue
            g.bayt = _tel_bayti(g.kayit)
            if g.bayt > PARTI_BAYT:
                yazim.satirlar.append((g.o.id, "rejected", "boyut"))
                sonuc.reddedilen += 1
                continue
            hazir.append(g)
        for grup in _bayt_partileri(hazir):
            d = _grup_gonder(engine, ap, tur, grup, yazim, sonuc)
            if d == "tur_bekle":
                if f"bekle:{tur}" not in sonuc.notlar:
                    sonuc.notlar.append(f"bekle:{tur}")
                break
            if d == "dur":
                devam = False
                break
        if not devam:
            break
    sonuc.atlanan += sum(1 for _, s, _h in yazim.satirlar if s == "skipped")
    if yazim.satirlar:
        with engine.begin() as conn:
            depo.gonderildi_yaz(conn, pid, yazim.satirlar)
    return devam


def sonuc_bekleyen_turler(sonuc: TurSonucu) -> set[str]:
    """Bu turda `ApUcYok` nedeniyle bekletilen türler."""
    return {n.split(":", 1)[1] for n in sonuc.notlar if n.startswith("bekle:")}


def _bosalt(
    engine: Engine,
    ap: ApKurulum,
    sonuc: TurSonucu,
    *,
    turler: Sequence[str] | None,
    haric_turler: Sequence[str] | None,
    pencere_gun: int | None,
) -> None:
    gorulen: list[uuid.UUID] = []
    haric_ek = _geri_cekilenler() if turler is not None and TUR_SILME in turler else []
    for _ in range(TUR_PARTI_SINIRI):
        bekleyen_tur = sonuc_bekleyen_turler(sonuc)
        haric = list(haric_turler or []) + sorted(bekleyen_tur)
        if turler is not None and set(turler) <= bekleyen_tur:
            return
        with engine.connect() as conn:
            satirlar = depo.bekleyenler(
                conn,
                ap.pid,
                limit=PARTI,
                turler=turler,
                haric_turler=haric or None,
                haric_idler=gorulen + haric_ek,
                pencere_gun=pencere_gun,
            )
        if not satirlar:
            return
        gorulen += [o.id for o in satirlar]
        if not _gonder_parti(engine, ap, satirlar, sonuc):
            return


def silme_bosalt(engine: Engine, ap: ApKurulum, sonuc: TurSonucu) -> None:
    """Öncelikli silme kuyruğu (süresiz; pencere yok)."""
    _bosalt(engine, ap, sonuc, turler=[TUR_SILME], haric_turler=None, pencere_gun=None)


def outbox_bosalt(engine: Engine, ap: ApKurulum, sonuc: TurSonucu) -> None:
    """Önce silme kuyruğu, ardından (silme turunun hatasından bağımsız) diğer türler."""
    silme_bosalt(engine, ap, sonuc)
    if sonuc.hata and sonuc.hata.startswith("yapilandirma:"):
        return  # kimlik/yapılandırma hatası tüm türler için aynıdır
    silme_hata, sonuc.hata = sonuc.hata, None
    _bosalt(
        engine,
        ap,
        sonuc,
        turler=None,
        haric_turler=[TUR_SILME],
        pencere_gun=TARAMA_PENCERESI_GUN,
    )
    sonuc.hata = sonuc.hata or silme_hata


# ------------------------------------------------------------------ feed


def _karar_gereksinimi(
    conn: Connection, pid: str, check_id: str, content_hash: str | None = None
) -> uuid.UUID | None:
    """Bulgunun gereksinimi: önce `check_id` (senkron karar), yoksa içerik hash'i (gözlemde
    asenkron aynayla giden girdi; Y-Ö3 — karar satırında AP `check_id`'si yoktur)."""
    rid = conn.execute(
        text(
            "SELECT requirement_id FROM guard_karar WHERE project_id = :pid AND check_id = :c "
            "ORDER BY olusturma DESC LIMIT 1"
        ),
        {"pid": pid, "c": check_id},
    ).scalar()
    if rid is not None or not content_hash:
        return rid
    return conn.execute(
        text(
            "SELECT requirement_id FROM guard_karar WHERE project_id = :pid AND kaynak_hash = :h "
            "AND requirement_id IS NOT NULL ORDER BY olusturma DESC LIMIT 1"
        ),
        {"pid": pid, "h": content_hash},
    ).scalar()


def _tp_inceleme_istegi_mi(conn: Connection, pid: str, feedback_id: str) -> bool:
    """`feedback_id` TP'den gönderilmiş bir inceleme isteği mi (`api.inceleme_iste` denetimi)."""
    return (
        conn.execute(
            text(
                "SELECT 1 FROM audit_event WHERE project_id = :pid "
                "AND eylem = 'guard.inceleme_istegi' AND ozet->>'feedback_id' = :f LIMIT 1"
            ),
            {"pid": pid, "f": feedback_id},
        ).first()
        is not None
    )


def _feed_olayi(conn: Connection, pid: str, olay: wire.FeedEvent) -> None:
    if olay.project_id != pid:
        append_audit(
            conn,
            AKTOR,
            "agent_probe.pid_uyusmazligi",
            None,
            {"kanal": "feed", "seq": olay.seq},
            project_id=pid,
        )
        return
    if olay.type == pii_desen.OLAY_TURU:
        _pii_desen_yayini(conn, pid, olay)
        return
    veri = olay.parsed()
    if isinstance(veri, wire.FindingCreatedData):
        depo.bulgu_yaz(
            conn,
            pid,
            system=veri.system,
            channel=veri.channel,
            decision=veri.decision,
            mode=veri.mode,
            severity=veri.finding.severity,
            bulgu=veri.finding.check,
            kaynak="ap",
            check_id=veri.check_id,
            kaynak_hash=veri.content_hash,
            requirement_id=_karar_gereksinimi(conn, pid, veri.check_id, veri.content_hash),
            korelasyon=veri.correlation.model_dump(exclude_none=True) if veri.correlation else {},
            feed_seq=olay.seq,
        )
    elif isinstance(veri, wire.ExceptionGrantedData):
        yeni = depo.istisna_yaz(
            conn,
            pid,
            exception_id=veri.exception_id,
            check_id=veri.check_id,
            kaynak_hash=veri.kaynak_hash,
            olay="granted",
            veren=veri.veren,
            gerekce=veri.gerekce,
            son_gecerlilik=veri.son_gecerlilik,
            feed_seq=olay.seq,
        )
        rid = _karar_gereksinimi(conn, pid, veri.check_id)
        if yeni and rid is not None:
            from tp_core.features.ap_guard import isler

            isler.istisna_incelemesi_kuyruga(conn, rid, veri.kaynak_hash, veri.check_id)
    elif isinstance(veri, wire.ExceptionRevokedData):
        depo.istisna_yaz(
            conn,
            pid,
            exception_id=veri.exception_id,
            check_id=veri.check_id,
            kaynak_hash=veri.kaynak_hash,
            olay="revoked",
            gerekce=veri.reason,
            feed_seq=olay.seq,
        )
    elif isinstance(veri, wire.ReviewResolvedData):
        if not _tp_inceleme_istegi_mi(conn, pid, veri.feedback_id):
            # E2E 2026-12-26 B-03: AP arayüzünden açılan inceleme (`caller=ap_ui`) de sonuçlanınca
            # feed'e düşer; TP'nin bilmediği `feedback_id` hatasız yok sayılır (imleç ilerler).
            log.info(
                "review.resolved: TP'nin bilmediği feedback_id yok sayıldı (proje %s, seq %s)",
                pid,
                olay.seq,
            )
            return
        append_audit(
            conn,
            AKTOR,
            "guard.inceleme_sonucu",
            f"guard:{veri.check_id}",
            {
                "feedback_id": veri.feedback_id,
                "sonuc": veri.outcome,
                "exception_id": veri.exception_id,
            },
            project_id=pid,
        )
    # interaction.scored ve bilinmeyen türler: yok sayılır (imleç ilerler).


def _pii_desen_yayini(conn: Connection, pid: str, olay: wire.FeedEvent) -> None:
    """`policy.published` → `guard_pii_desen` (§5.4-2). Denetim özetine desen metni YAZILMAZ;
    yalnız sürüm, neden ve sayılar. Hatalı veri feed'i kilitlemez (atlanır, imleç ilerler)."""
    ham = olay.data if isinstance(olay.data, dict) else {}
    surum = ham.get("policy_version")
    if not (isinstance(surum, str) and pii_desen.SURUM_RE.match(surum)):
        surum = None  # biçimsiz değer denetime taşınmaz
    try:
        yayin = pii_desen.PiiDesenYayini.model_validate(ham)
    except ValidationError:
        append_audit(
            conn,
            AKTOR,
            "agent_probe.pii_desen_reddi",
            None,
            {"seq": olay.seq, "policy_version": surum, "neden": "sema"},
            project_id=pid,
        )
        return
    if yayin.pid != pid:
        append_audit(
            conn,
            AKTOR,
            "agent_probe.pid_uyusmazligi",
            None,
            {"kanal": "feed", "seq": olay.seq, "tur": pii_desen.OLAY_TURU},
            project_id=pid,
        )
        return
    if not yayin.ozet_gecerli():
        append_audit(
            conn,
            AKTOR,
            "agent_probe.pii_desen_reddi",
            None,
            {
                "seq": olay.seq,
                "policy_version": yayin.policy_version,
                "neden": "ozet_uyusmazligi",
                "desen": len(yayin.pii_patterns),
            },
            project_id=pid,
        )
        return
    desenler, reddedilen = pii_desen.suz(yayin.pii_patterns)
    try:
        # Savepoint: yazım hatası (ör. sütun sınırı) yalnız bu olayı geri alır; sayfanın diğer
        # olayları ve imleç yazılır, feed kilitlenmez.
        with conn.begin_nested():
            yeni = depo.pii_desen_yaz(
                conn,
                pid,
                policy_version=yayin.policy_version,
                desenler=desenler,
                reddedilen=reddedilen,
                ozet=yayin.pii_patterns_digest,
                feed_seq=olay.seq,
            )
    except DBAPIError as exc:
        log.warning("AP ek PII desen sürümü yazılamadı (%s): %s", olay.seq, type(exc).__name__)
        append_audit(
            conn,
            AKTOR,
            "agent_probe.pii_desen_reddi",
            None,
            {"seq": olay.seq, "policy_version": yayin.policy_version, "neden": "yazim"},
            project_id=pid,
        )
        return
    ek_desen_onbellegini_temizle(pid)
    if yeni:
        append_audit(
            conn,
            AKTOR,
            "agent_probe.pii_desen_yayini",
            None,
            {
                "policy_version": yayin.policy_version,
                "desen": len(desenler),
                "reddedilen": reddedilen,
            },
            project_id=pid,
        )


def feed_cek(engine: Engine, ap: ApKurulum, sonuc: TurSonucu) -> None:
    for _ in range(FEED_SAYFA):
        with engine.connect() as conn:
            imlec = depo.imlec_oku(conn, ap.pid)
        try:
            yanit = istemci().feed(ap, imlec)
        except ApYapilandirmaHatasi as exc:
            _dusus(engine, ap.pid, {"kanal": "feed", "durum": exc.durum, "kod": exc.kod})
            sonuc.hata = sonuc.hata or f"feed_yapilandirma:{exc.kod}"
            return
        except (ApErisilemez, ApYarisi, ApSozlesmeHatasi, ValueError) as exc:
            sonuc.hata = sonuc.hata or f"feed:{type(exc).__name__}"
            return
        with engine.begin() as conn:
            for olay in yanit.events:
                _feed_olayi(conn, ap.pid, olay)
                sonuc.feed_olay += 1
            if yanit.next_cursor and yanit.next_cursor != imlec:
                depo.imlec_yaz(conn, ap.pid, yanit.next_cursor)
        if any(o.type == pii_desen.OLAY_TURU for o in yanit.events):
            # İşlem içindeki temizlikle commit arasında başka iş parçacığı eski kümeyi
            # önbelleğe almış olabilir: commit sonrası bir kez daha.
            ek_desen_onbellegini_temizle(ap.pid)
        if not yanit.has_more:
            return


def _denetim(engine: Engine, pid: str, eylem: str, ozet: dict[str, Any]) -> None:
    try:
        with engine.begin() as conn:
            append_audit(conn, AKTOR, eylem, None, ozet, project_id=pid)
    except Exception:
        log.warning("denetim olayı yazılamadı: %s", eylem)


# Sessizleştirilen (dedupe'lu) denetim olayları; 0057 kısmi dizini bu listeyi kapsar.
SESSIZ_OLAYLAR: Final = (
    "agent_probe.guard_dusus",
    "agent_probe.silme_atlandi",
    "agent_probe.silme_birikti",
)


def _yakin_olaylar(conn: Connection, pid: str, eylem: str, sessiz_s: float) -> list[dict[str, Any]]:
    """Projede son `sessiz_s` içindeki `eylem` kayıtlarının özetleri (en yeni önce, ≤50). Eylem
    sabit listeden gelir (literal SQL: 0057 kısmi dizini planlayıcıca kullanılsın)."""
    if eylem not in SESSIZ_OLAYLAR:
        raise ValueError(eylem)
    rows = conn.execute(
        text(
            "SELECT ozet FROM audit_event "
            f"WHERE project_id = :pid AND eylem = '{eylem}' "
            "AND zaman > now() - make_interval(secs => :s) ORDER BY id DESC LIMIT 50"
        ),
        {"pid": pid, "s": float(sessiz_s)},
    ).scalars()
    return [r if isinstance(r, dict) else {} for r in rows]


def _sessiz_denetim(
    engine: Engine,
    pid: str,
    eylem: str,
    ozet: dict[str, Any],
    *,
    anahtar: Sequence[str],
    sessiz_s: float,
) -> bool:
    """Aynı (`anahtar` alanları eşit) olay son `sessiz_s` içinde yazıldıysa yazmaz (dedupe).
    Yazdıysa True."""
    try:
        with engine.begin() as conn:
            for eski in _yakin_olaylar(conn, pid, eylem, sessiz_s):
                if all(eski.get(a) == ozet.get(a) for a in anahtar):
                    return False
            append_audit(conn, AKTOR, eylem, None, ozet, project_id=pid)
            return True
    except Exception:
        log.warning("denetim olayı yazılamadı: %s", eylem)
        return False


def _dusus(engine: Engine, pid: str, ozet: dict[str, Any]) -> bool:
    """`agent_probe.guard_dusus` — durum değişiminde bir kez (kanal, tur, durum, kod)."""
    return _sessiz_denetim(
        engine,
        pid,
        "agent_probe.guard_dusus",
        ozet,
        anahtar=("kanal", "tur", "durum", "kod"),
        sessiz_s=DUSUS_SESSIZ_S,
    )


def silme_uyarilari(engine: Engine, pid: str, sonuc: TurSonucu) -> None:
    """Biriken, AP'nin legacy diye atladığı ve kalıcı reddettiği silmeler için uyarı + denetim.

    Kalıcı red (Ö4, KVKK §11.2-12) terminaldir ama SESSİZ değildir: turda reddedilen her silme
    `agent_probe.silme_reddedildi` (sayı + hata kodları) denetim olayıyla ve error logla
    kaydedilir; `bekleyen_silme` reddedilenleri de sayar, birikme uyarısı onları da gösterir."""
    with engine.connect() as conn:
        n, en_eski, reddedilen = depo.bekleyen_silme(conn, pid)
        yas = conn.execute(text("SELECT now()")).scalar_one() - en_eski if en_eski else None
    sonuc.silme_bekleyen = n
    if sonuc.silme_reddedilen:
        log.error(
            "AP %d silme olayını kalıcı olarak reddetti (proje %s, kodlar %s); içerik AP'de "
            "saklama süresine kadar kalır — elle müdahale gerekir",
            sonuc.silme_reddedilen,
            pid,
            ",".join(sonuc.silme_red_kodlari),
        )
        _denetim(
            engine,
            pid,
            "agent_probe.silme_reddedildi",
            {
                "sayi": sonuc.silme_reddedilen,
                "kodlar": list(sonuc.silme_red_kodlari),
                "toplam_reddedilen": reddedilen,
            },
        )
    if sonuc.silme_bulunamadi:
        log.warning(
            "AP %d silme olayında etkileşimi bulamadı (proje %s); içerik AP'de yoktu ya da "
            "etkileşim kimliği eşleşmedi",
            sonuc.silme_bulunamadi,
            pid,
        )
        _denetim(engine, pid, "agent_probe.silme_bulunamadi", {"sayi": sonuc.silme_bulunamadi})
    if sonuc.silme_legacy:
        log.warning(
            "AP %d silme olayını legacy diye atladı (proje %s); satırlar bekliyor",
            sonuc.silme_legacy,
            pid,
        )
        _sessiz_denetim(
            engine,
            pid,
            "agent_probe.silme_atlandi",
            {"skipped_legacy": sonuc.silme_legacy, "bekleyen": n},
            anahtar=(),
            sessiz_s=UYARI_SESSIZ_S,
        )
    eski = yas is not None and yas.total_seconds() > SILME_BIRIKTI_YAS_S
    if n and (n >= SILME_BIRIKTI_ESIGI or eski):
        log.warning("AP'ye gönderilemeyen %d silme olayı birikti (proje %s)", n, pid)
        _sessiz_denetim(
            engine,
            pid,
            "agent_probe.silme_birikti",
            {
                "bekleyen": n,
                "reddedilen": reddedilen,
                "en_eski": en_eski.isoformat() if en_eski else None,
            },
            anahtar=(),
            sessiz_s=UYARI_SESSIZ_S,
        )


# ------------------------------------------------------------------ tur


def tur(
    engine: Engine, pid: str, *, ap: ApKurulum | None = None, gateway_mode: str | None = None
) -> TurSonucu:
    ap = ap or kurulum(pid)
    kip = guard_kipi(pid, gateway_mode=gateway_mode, ap=ap)
    sonuc = TurSonucu(kip=kip)
    with engine.begin() as conn:
        sonuc.eskiyen = eskit(conn, pid)
    if kip == "http":
        outbox_bosalt(engine, ap, sonuc)
        if not (sonuc.hata or "").startswith("yapilandirma:"):  # aynı kimlik hatası: feed denenmez
            feed_cek(engine, ap, sonuc)
    elif kip == "tp" and ap.ap_kurulu:
        # Guard kapalı ama AP kurulu/onaylı: içerik silme yükümlülüğü sürer (§11.2-12).
        silme_bosalt(engine, ap, sonuc)
    if kip not in ("off", "sim"):
        silme_uyarilari(engine, pid, sonuc)
    _ayna_temizle(engine, pid)
    return sonuc


def _ayna_temizle(engine: Engine, pid: str) -> None:
    """Sonucu yazılmış ya da eskimiş geçici ayna içeriği silinir (`guard_icerik`; her kipte)."""
    from tp_core.integrations.agent_probe.guard import ayna

    try:
        with engine.begin() as conn:
            ayna.temizle(conn, pid)
    except Exception as exc:  # temizlik turu etkilemez; bir sonraki turda yeniden denenir
        log.warning("guard_icerik temizlenemedi (proje %s): %s", pid, type(exc).__name__)
