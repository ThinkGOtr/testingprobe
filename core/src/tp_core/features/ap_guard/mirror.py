"""`guard.mirror` turu: outbox boşaltma + AP feed çekme (v4.1 §5.1 "AP → TP", §5.4 outbox).

Tur (proje başına, bağlamdaki projede):

1. **Eskime ve üst sınır** (her kipte): `ESKIME_GUN` günden eski bekleyen satırlar ve proje başına
   `UST_SINIR` üstündeki en eski bekleyenler `guard_gonderildi.sonuc='expired'` olur (UPDATE yok;
   yeni satır). Böylece AP uzun süre yokken kuyruk sınırsız büyümez.
2. **Kip `http` değilse** (AP kapalı/onaysız, REPLAY `sim`, eval `off`) gönderim ve feed YAPILMAZ;
   bekleyen satırlar olduğu gibi kalır (AP etkinleşince/geri gelince sıradaki tur gönderir — bu
   telafidir). Eskime yine uygulanır.
3. **Gönderim:** bekleyenler `tur`'a göre `gonderim.KURUCULAR`'daki kurucuyla tel kaydına çevrilir
   (içerik gönderim anında okunur ve `GuardClient.prepare()` ile maskelenir). Kurucusu kayıtlı
   olmayan tür (ör. B şeridi gelmeden `interaction`) atlanır — gönderilmiş SAYILMAZ, satır bekler.
   Kaynak silinmişse kurucu `None` döner → `skipped`. Her istek ≤ `PARTI` olay ve yalnız bu
   projeye aittir. AP erişilemez / yarış / yapılandırma hatası → satırlar bekler (tur düşmez);
   yapılandırma hatası `agent_probe.guard_dusus`, pid uyuşmazlığı `agent_probe.pid_uyusmazligi`
   denetim olayı yazar.
4. **Feed:** `GET /v1/guard/feed?since=<imleç>` (sayfa başına ≤500, turda en çok `FEED_SAYFA`
   sayfa). `finding.created` → `guard_bulgu`; `exception.granted|revoked` → `guard_istisna`;
   `exception.granted` ayrıca `guard.istisna_inceleme` işini `(project_id, kaynak_hash, check_id)`
   idempotency anahtarıyla kuyruğa koyar (yalnız `guard_karar.check_id` bu projede doğrulanırsa);
   `review.resolved` → denetim zinciri; `interaction.scored` yok sayılır (skor `GET
   /v1/interactions/{id}/score` ile okunur); bilinmeyen tür atlanır. Her sayfadan sonra imleç
   `guard_feed_imlec`'e yazılır.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import Connection, Engine, text

from tp_core.audit.chain import append_audit
from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum
from tp_core.integrations.agent_probe.guard import depo, gonderim
from tp_core.integrations.agent_probe.guard.hazirla import GuardClient, PidUyusmazligi
from tp_core.integrations.agent_probe.guard.istemci import (
    ApErisilemez,
    ApSozlesmeHatasi,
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


@dataclass
class TurSonucu:
    kip: str
    gonderilen: int = 0
    reddedilen: int = 0
    atlanan: int = 0
    bekleyen_tursuz: int = 0
    eskiyen: int = 0
    feed_olay: int = 0
    hata: str | None = None
    notlar: list[str] = field(default_factory=list)

    def ozet(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v not in (None, [], 0) or k == "kip"}


# ------------------------------------------------------------------ eskime


def eskit(conn: Connection, pid: str) -> int:
    """Eskime + üst sınır: yeni `guard_gonderildi` satırları (`expired`)."""
    n = conn.execute(
        text(
            "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc, hata) "
            "SELECT o.project_id, o.id, 'expired', 'eskime' FROM guard_outbox o "
            "WHERE o.project_id = :pid AND o.olusturma < now() - make_interval(days => :g) "
            "AND NOT EXISTS (SELECT 1 FROM guard_gonderildi g WHERE g.outbox_id = o.id) "
            "ON CONFLICT ON CONSTRAINT guard_gonderildi_outbox_uq DO NOTHING"
        ),
        {"pid": pid, "g": ESKIME_GUN},
    ).rowcount
    n += conn.execute(
        text(
            "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc, hata) "
            "SELECT b.project_id, b.id, 'expired', 'ust_sinir' FROM ("
            "SELECT o.project_id, o.id, row_number() OVER (ORDER BY o.olusturma DESC, o.id DESC) "
            "AS sira FROM guard_outbox o WHERE o.project_id = :pid AND NOT EXISTS "
            "(SELECT 1 FROM guard_gonderildi g WHERE g.outbox_id = o.id)) b WHERE b.sira > :u "
            "ON CONFLICT ON CONSTRAINT guard_gonderildi_outbox_uq DO NOTHING"
        ),
        {"pid": pid, "u": UST_SINIR},
    ).rowcount
    return int(n or 0)


# ------------------------------------------------------------------ guard_event kurucusu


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
    yerel = None
    if meta.get("karar") in ("allow", "allow_quoted", "warn", "redact", "block"):
        yerel = {"decision": meta["karar"], "source": meta.get("kaynak") or "tp-t0"}
        if yerel["source"] not in ("tp-gecit", "tp-t0", "app"):
            yerel["source"] = "tp-t0"
    korelasyon: dict[str, Any] = {"call_id": str(o.kaynak_id)}
    if workflow_id or meta.get("workflow_id"):
        korelasyon["job_id"] = str(workflow_id or meta.get("workflow_id"))
    return GuardEvent(
        event_id=str(o.id),
        project_id=o.project_id,
        occurred_at=o.olusturma,
        system=o.system,
        channel=kanal,  # type: ignore[arg-type]
        segments=[GuardSegment(id=segment_id, text=metin[:SEGMENT_TAVANI], source="model")],
        correlation=korelasyon,
        local_decision=yerel,
        reason=o.reason if o.reason in ("mirror", "telafi", "sample") else "mirror",  # type: ignore[arg-type]
    )


# ------------------------------------------------------------------ gönderim


def _gonder_parti(
    engine: Engine, ap: ApKurulum, satirlar: Sequence[depo.OutboxSatiri], sonuc: TurSonucu
) -> bool:
    """Bir partiyi gönderir; devam edilebilirse True (AP erişilemezse False)."""
    pid = ap.pid
    yazilacak: list[tuple[uuid.UUID, str, str | None]] = []
    olaylar: dict[str, list[tuple[depo.OutboxSatiri, Any]]] = {}
    with engine.connect() as conn:
        for o in satirlar:
            kurucu = gonderim.kurucu(o.tur)
            if kurucu is None:
                sonuc.bekleyen_tursuz += 1
                continue
            try:
                kayit = kurucu(conn, o)
            except Exception as exc:  # bozuk kaynak: satır reddedilir, tur sürer
                log.warning("outbox kaydı kurulamadı (%s): %s", o.id, type(exc).__name__)
                yazilacak.append((o.id, "rejected", f"kurucu: {type(exc).__name__}"))
                continue
            if kayit is None:
                yazilacak.append((o.id, "skipped", "kaynak yok"))
                continue
            olaylar.setdefault(o.tur, []).append((o, kayit))
    devam = True
    for tur, ciftler in olaylar.items():
        try:
            if tur == "guard_event":
                c = GuardClient()
                tel = [c.prepare_event(k) for _, k in ciftler]
                ack = istemci().events(ap, tel)
            else:
                gonderici = gonderim.GONDERICILER.get(tur)
                if gonderici is None:
                    sonuc.bekleyen_tursuz += len(ciftler)
                    continue
                ack = gonderici(ap, [k for _, k in ciftler])
                if ack is None:  # AP'de karşılık gelen uç yok (ör. silme, ap-eval-v1 1.0)
                    yazilacak += [(o.id, "skipped", f"ap_{tur}_ucu_yok") for o, _ in ciftler]
                    continue
        except PidUyusmazligi as exc:
            _denetim(engine, pid, "agent_probe.pid_uyusmazligi", {"tur": tur, "hata": str(exc)})
            yazilacak += [(o.id, "rejected", "pid_uyusmazligi") for o, _ in ciftler]
            continue
        except ApYapilandirmaHatasi as exc:
            _denetim(
                engine,
                pid,
                "agent_probe.guard_dusus",
                {"kanal": "mirror", "durum": exc.durum, "kod": exc.kod},
            )
            sonuc.hata = f"yapilandirma:{exc.kod}"
            devam = False
            break
        except (ApErisilemez, ApYarisi, ApSozlesmeHatasi) as exc:
            sonuc.hata = type(exc).__name__
            devam = False
            break
        reddedilen = {r.id for r in ack.rejected}
        for o, k in ciftler:
            kimlik = getattr(k, "event_id", None) or getattr(k, "interaction_id", None)
            if str(o.id) in reddedilen or (kimlik is not None and str(kimlik) in reddedilen):
                yazilacak.append((o.id, "rejected", "ap_reddi"))
                sonuc.reddedilen += 1
            else:
                yazilacak.append((o.id, "accepted", None))
                sonuc.gonderilen += 1
    sonuc.atlanan += sum(1 for _, s, _h in yazilacak if s == "skipped")
    if yazilacak:
        with engine.begin() as conn:
            depo.gonderildi_yaz(conn, pid, yazilacak)
    return devam


def outbox_bosalt(engine: Engine, ap: ApKurulum, sonuc: TurSonucu) -> None:
    gorulen: set[uuid.UUID] = set()
    for _ in range(TUR_PARTI_SINIRI):
        with engine.connect() as conn:
            satirlar = [
                o
                for o in depo.bekleyenler(conn, ap.pid, limit=PARTI + len(gorulen))
                if o.id not in gorulen
            ][:PARTI]
        if not satirlar:
            return
        gorulen.update(o.id for o in satirlar)
        if not _gonder_parti(engine, ap, satirlar, sonuc):
            return


# ------------------------------------------------------------------ feed


def _karar_gereksinimi(conn: Connection, pid: str, check_id: str) -> uuid.UUID | None:
    return conn.execute(
        text(
            "SELECT requirement_id FROM guard_karar WHERE project_id = :pid AND check_id = :c "
            "ORDER BY olusturma DESC LIMIT 1"
        ),
        {"pid": pid, "c": check_id},
    ).scalar()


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
            requirement_id=_karar_gereksinimi(conn, pid, veri.check_id),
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


def feed_cek(engine: Engine, ap: ApKurulum, sonuc: TurSonucu) -> None:
    for _ in range(FEED_SAYFA):
        with engine.connect() as conn:
            imlec = depo.imlec_oku(conn, ap.pid)
        try:
            yanit = istemci().feed(ap, imlec)
        except ApYapilandirmaHatasi as exc:
            _denetim(
                engine,
                ap.pid,
                "agent_probe.guard_dusus",
                {"kanal": "feed", "durum": exc.durum, "kod": exc.kod},
            )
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
        if not yanit.has_more:
            return


def _denetim(engine: Engine, pid: str, eylem: str, ozet: dict[str, Any]) -> None:
    try:
        with engine.begin() as conn:
            append_audit(conn, AKTOR, eylem, None, ozet, project_id=pid)
    except Exception:
        log.warning("denetim olayı yazılamadı: %s", eylem)


# ------------------------------------------------------------------ tur


def tur(
    engine: Engine, pid: str, *, ap: ApKurulum | None = None, gateway_mode: str | None = None
) -> TurSonucu:
    ap = ap or kurulum(pid)
    kip = guard_kipi(pid, gateway_mode=gateway_mode, ap=ap)
    sonuc = TurSonucu(kip=kip)
    with engine.begin() as conn:
        sonuc.eskiyen = eskit(conn, pid)
    if kip != "http":
        return sonuc
    outbox_bosalt(engine, ap, sonuc)
    feed_cek(engine, ap, sonuc)
    return sonuc
