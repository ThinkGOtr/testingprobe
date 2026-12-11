"""Gereksinim girdisi kancası — toplu akışların ana Guard kontrolü (v4.1 §5.4).

Yer: `flow.run_pre_review` başı (snapshot alındıktan sonra, `gw.call`'dan önce). Story yapısal
segmentlerle gönderilir (`jira:<key>:summary`, `:description`, `:ac[i]`). Karar `guard_karar`'a
yazılır; arama `(project_id, requirement_id, kaynak_hash)` son satırıdır. Satırın `mode`'u güncel
kanal moduyla uyuşmuyorsa, satır `denetlenmedi` ise ya da 24 saatten eskiyse yeniden denetlenir.
Tüketici amaçlar (consistency_check, design_model, case_generation, case_deepening,
decision_table_draft) AP'ye gitmez, `tuketici_engeli` ile bu satırı okur.

Mod × kanal (gereksinim girdisi satırı):
- `tp` / `sim` (Temel paket, REPLAY; kanal modu `off` da `tp`'dir): yerel T0a bulgusu yalnız
  uyarıdır; iş durmaz. İstisna: `TP_AP_SIM_MODE=enforce` ile sim provası koruma gibi davranır
  (kesin T0 bulgusu → `block` → `failed` + rozet; kod-tur1 Ö5).
- Gözlem: AP **senkron beklenmez** (mimar Y-Ö3; gözlem TP'yi bloklamaz): yerel T0a çalışır,
  satır `mode='shadow'`, `kaynak='tp-t0'` yazılır ve içerik asenkron aynayla (`guard_icerik` +
  outbox) AP'ye gider; AP bulgusu feed'den `guard_bulgu`'ya döner (bağlayıcı değil).
- Koruma: AP kararı bağlayıcıdır (`block` → `PermanentJobError('AP engelledi: APG-…')`). İstek
  `budget_ms=15000` taşır; istemci ≈17 sn bekler (E1). `degraded` yanıt bağlayıcı sayılmaz,
  ertelenir ve önbelleğe alınmaz (Ö1, kod-tur2 Ö2; `motor.bagli_sonuc`). Erişilemezse fail-defer:
  `GuardErtele` 1/5/15 dk, toplam >30 dk → `on_unavailable`. Kota kaynaklı `degraded` erişilemezlik
  sayılmaz: `defer_then_open` uygulanmaz, süre dolunca iş kapanır (§5.3).
- Dış yazım kapısı (`kapi.kapi_engeli`, kod-tur2 E1) gereksinimin son `guard_karar` satırını okur:
  bağlayıcı `block` (istisnasız) yayını da kapatır (telafi `block` ya da istisna geri alındı).

İstisna (`guard_istisna`, aynı `kaynak_hash`) varsa içerik yine denetlenir ama engellenmez.
Yarış (`403 consent_missing|not_installed`) → o çağrı `tp` kipinde; olay yazılmaz. Yapılandırma
hatası (401, 403 cross_org, eksik org/adres) → `agent_probe.guard_dusus`; kayıt pid'i bağlamla
uyuşmazsa → `agent_probe.pid_uyusmazligi` (ikisi de erişilemez gibi işlenir).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import Engine

from tp_core.audit.chain import append_audit
from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum
from tp_core.integrations.agent_probe.guard import depo, motor
from tp_core.integrations.agent_probe.guard.hazirla import PidUyusmazligi
from tp_core.integrations.agent_probe.guard.istemci import (
    YANLIS_YAPILANDIRMA_KODLARI,
    ApYapilandirmaHatasi,
)
from tp_core.integrations.agent_probe.guard.kip import baglayici, etkin_mod, guard_kipi
from tp_core.ports import GuardDecision, GuardRequest, GuardSegment
from tp_core.proje import mevcut_pid
from tp_core.workflow.jobs import PermanentJobError

log = logging.getLogger(__name__)

SYSTEM: Final = "tp.requirement_review"
AKTOR: Final = "system"
GOZLEM_ZAMAN_ASIMI_S: Final = 3.0
TOPLU_BUTCE_MS: Final = 15000  # AP toplu kanal bütçesi; istemci budget_ms + ağ payı bekler (E1)
GOZLEM_BUTCE_MS: Final = 3000  # gözlem: AP bütçeye uyar, hakemi arka planda bitirir (AP-G)
ERTELEME_S: Final = (60.0, 300.0, 900.0)
ERTELEME_TOPLAM_S: Final = 30 * 60
GECERLILIK: Final = timedelta(seconds=depo.KARAR_GECERLILIK_S)


@dataclass(frozen=True)
class GirdiSonucu:
    karar: str  # allow … block | denetlenmedi
    mode: str
    check_id: str | None
    yeniden_kullanildi: bool = False
    istisna: str | None = None


def segmentler(
    jira_key: str | None,
    req_id: uuid.UUID,
    baslik: str,
    aciklama: str,
    acs: Sequence[str],
    po_cevaplari: Sequence[str] = (),
) -> list[GuardSegment]:
    on = f"jira:{jira_key}" if jira_key else f"req:{req_id}"
    kaynak = "jira" if jira_key else "tp"
    out = [
        GuardSegment(id=f"{on}:summary", text=baslik or "", source=kaynak),
        GuardSegment(id=f"{on}:description", text=aciklama or "", source=kaynak),
    ]
    out += [GuardSegment(id=f"{on}:ac[{i}]", text=ac, source=kaynak) for i, ac in enumerate(acs)]
    out += [
        GuardSegment(id=f"{on}:po_cevap[{i}]", text=c, source=kaynak)
        for i, c in enumerate(po_cevaplari)
    ]
    return [s for s in out if (s.text or "").strip()] or out[:1]


def _ertele_durumu(yuk: Mapping[str, Any], simdi: datetime) -> tuple[int, float]:
    """(sayaç, ilk ertelemeden bu yana geçen sn). Erteleme yoksa (0, 0)."""
    e = yuk.get("guard_ertele")
    if not isinstance(e, Mapping):
        return 0, 0.0
    try:
        ilk = datetime.fromisoformat(str(e.get("ilk")).replace("Z", "+00:00"))
    except ValueError:
        return int(e.get("sayac") or 0), 0.0
    if ilk.tzinfo is None:
        ilk = ilk.replace(tzinfo=UTC)
    return int(e.get("sayac") or 0), max(0.0, (simdi - ilk).total_seconds())


def _kanal_modu(kip: str, ap: ApKurulum) -> str:
    return etkin_mod(kip, ap, SYSTEM)


def _audit(engine: Engine, eylem_kodu: str, req_id: uuid.UUID, ozet: Mapping[str, Any]) -> None:
    try:
        with engine.begin() as conn:
            if eylem_kodu == "agent_probe.guard_dusus":
                append_audit(conn, AKTOR, "agent_probe.guard_dusus", f"requirement:{req_id}", ozet)
            else:
                append_audit(
                    conn, AKTOR, "agent_probe.pid_uyusmazligi", f"requirement:{req_id}", ozet
                )
    except Exception:  # denetim yazılamazsa iş akışı düşmez (olay logda)
        log.exception("guard denetim olayı yazılamadı: %s", eylem_kodu)


def _yaz(
    engine: Engine,
    req_id: uuid.UUID,
    kaynak_hash: str,
    *,
    karar: GuardDecision | None,
    decision: str | None = None,
    mode: str | None = None,
    istisna: str | None = None,
) -> None:
    pid = mevcut_pid()
    with engine.begin() as conn:
        depo.karar_yaz(
            conn,
            pid,
            requirement_id=req_id,
            kaynak_hash=kaynak_hash,
            system=SYSTEM,
            karar=karar,
            decision=decision,
            mode=mode,
        )
        append_audit(
            conn,
            AKTOR,
            "guard.karar",
            f"requirement:{req_id}",
            {
                "decision": decision or (karar.decision if karar else None),
                "mode": mode or (karar.mode if karar else None),
                "kaynak": karar.kaynak if karar else "tp-t0",
                "check_id": karar.check_id if karar else None,
                "kaynak_hash": kaynak_hash,
                "bulgu": sorted({f.check for f in (karar.findings if karar else [])}),
                "istisna": istisna,
            },
        )


def girdi_denetimi(
    engine: Engine,
    *,
    req_id: uuid.UUID,
    jira_key: str | None,
    baslik: str,
    aciklama: str,
    acs: Sequence[str],
    kaynak_hash: str,
    yuk: Mapping[str, Any],
    gateway_mode: str,
    po_cevaplari: Sequence[str] = (),
    content_editors: Sequence[str] = (),
    job_id: uuid.UUID | None = None,
    simdi: datetime | None = None,
) -> GirdiSonucu | None:
    """Gereksinim girdisini denetler. Engel → `PermanentJobError`; koruma modunda AP
    erişilemezse → `GuardErtele` (iş sonra yeniden koşar). `off` kipinde None."""
    from tp_core.gateway.errors import GuardErtele

    simdi = simdi or datetime.now(UTC)
    pid = mevcut_pid()
    ap = kurulum(pid)
    kip = guard_kipi(pid, gateway_mode=gateway_mode, ap=ap)
    if kip == "off":
        return None
    mode = _kanal_modu(kip, ap)
    with engine.connect() as c:
        son = depo.son_karar(c, pid, req_id, kaynak_hash)
        istisna = depo.istisna_gecerli(c, pid, kaynak_hash, simdi)
    if (
        son is not None
        and son.mode == mode
        and son.decision != "denetlenmedi"
        and not son.degraded  # degraded satır önbellekte "yeniden sor" sayılır (Ö1)
        and simdi - son.olusturma < GECERLILIK
    ):
        _engel_mi(son.decision, son.mode, son.check_id, istisna, engine, req_id, kaynak_hash)
        return GirdiSonucu(son.decision, son.mode, son.check_id, True, istisna)

    istek = GuardRequest(
        project_id=pid,
        system=SYSTEM,
        channel="input",
        segments=segmentler(jira_key, req_id, baslik, aciklama, acs, po_cevaplari),
        context={
            "actor": f"job:{job_id}" if job_id else None,
            "workflow": "requirement_review",
            "locale": "tr",
            "content_editors": [e for e in content_editors if e.startswith("jira:")] or None,
        },
        correlation={
            "job_id": str(job_id) if job_id else None,
            "content_hash": kaynak_hash,
            "requirement_ref": jira_key or str(req_id),
        },
        budget_ms=GOZLEM_BUTCE_MS if mode == "shadow" else TOPLU_BUTCE_MS,
    )
    if kip == "http" and mode == "shadow":
        return _gozlem(engine, istek, req_id, kaynak_hash, istisna)
    hata: str | None = None
    yanlis_yapilandirma = False
    try:
        sonuc = motor.guard_check(
            istek,
            gateway_mode=gateway_mode,
            ap=ap,
            zaman_asimi_s=None,  # budget_ms + ağ payı (istemci)
        )
    except ApYapilandirmaHatasi as exc:
        hata = "guard_dusus"
        # T3-Ö4: TP SA ↔ org bağı tutmuyor → yanlış yapılandırma; açık geçiş yok (kota gibi).
        # (401 bu sınıfa girmez: Guard bağlanmamış / token sorunu — erişilemez kuralı sürer.)
        yanlis_yapilandirma = exc.durum == 403 and exc.kod in YANLIS_YAPILANDIRMA_KODLARI
        if yanlis_yapilandirma:
            hata = f"yapilandirma:{exc.kod}"
        _audit(
            engine,
            "agent_probe.guard_dusus",
            req_id,
            {"durum": exc.durum, "kod": exc.kod, "system": SYSTEM},
        )
        sonuc = None
    except PidUyusmazligi:
        hata = "pid"
        _audit(engine, "agent_probe.pid_uyusmazligi", req_id, {"system": SYSTEM})
        sonuc = None

    # Koruma modunda `degraded` yanıt bağlayıcı `allow` sayılmaz: `motor.bagli_sonuc` onu
    # erişilemez kuralına çevirir (ertelenir, önbelleğe yazılmaz; Ö1 / kod-tur2 Ö2).
    kota = sonuc is not None and sonuc.kota
    if sonuc is not None and sonuc.degraded:
        hata = f"degraded:{sonuc.degraded}"
    if sonuc is not None and not sonuc.erisilemedi:
        karar = sonuc.karar
        # Yarışta (403 consent/not_installed) kip `tp`'ye düşmüştür: satır `tp` modunda yazılır.
        yazilan_mode = karar.mode if karar.kaynak != "ap" else mode
        _yaz(engine, req_id, kaynak_hash, karar=karar, mode=yazilan_mode, istisna=istisna)
        _engel_mi(
            karar.decision, yazilan_mode, karar.check_id, istisna, engine, req_id, kaynak_hash
        )
        return GirdiSonucu(karar.decision, yazilan_mode, karar.check_id, False, istisna)

    # AP erişilemedi (zaman aşımı, 5xx, devre, yapılandırma/pid hatası)
    yerel = sonuc.yerel if sonuc is not None else motor.yerel_karar(istek)
    if mode != "enforce":
        _yaz(engine, req_id, kaynak_hash, karar=None, decision="denetlenmedi", mode=mode)
        return GirdiSonucu("denetlenmedi", mode, None, False, istisna)
    sayac, gecen = _ertele_durumu(yuk, simdi)
    if gecen < ERTELEME_TOPLAM_S:
        raise GuardErtele(
            ERTELEME_S[min(sayac, len(ERTELEME_S) - 1)],
            f"AP denetimi bekleniyor ({hata or 'erişilemedi'})",
        )
    _yaz(engine, req_id, kaynak_hash, karar=None, decision="denetlenmedi", mode=mode)
    if (
        ap.on_unavailable == "defer_then_open"
        and not kota  # kota kaynaklı degraded erişilemezlik değildir (§5.3)
        and not yanlis_yapilandirma  # TP SA ↔ org bağı tutmuyor: kapalı yön (T3-Ö4)
        and yerel.decision in ("allow", "allow_quoted")
    ):
        return GirdiSonucu("denetlenmedi", mode, None, False, istisna)
    if kota:
        raise PermanentJobError("AP kotası dolu: denetlenmedi")
    if yanlis_yapilandirma:
        raise PermanentJobError(f"AP yapılandırması hatalı ({hata}): denetlenmedi")
    raise PermanentJobError("AP erişilemedi: denetlenmedi")


def _gozlem(
    engine: Engine,
    istek: GuardRequest,
    req_id: uuid.UUID,
    kaynak_hash: str,
    istisna: str | None,
) -> GirdiSonucu:
    """Gözlem: yerel T0a satırı + asenkron ayna (AP senkron beklenmez; mimar Y-Ö3)."""
    yerel = motor.yerel_karar(istek)
    _yaz(engine, req_id, kaynak_hash, karar=yerel, mode="shadow", istisna=istisna)
    try:
        from tp_core.integrations.agent_probe.guard import ayna

        with engine.begin() as conn:
            ayna.icerik_aynasi(
                conn,
                istek.project_id,
                system=SYSTEM,
                channel="input",
                segmentler=[(s.id, s.text or "", s.source or "jira") for s in istek.segments],
                meta={"karar": yerel.decision, "kaynak": "tp-t0"},
                korelasyon={
                    k: v for k, v in dict(istek.correlation or {}).items() if v is not None
                },
            )
    except Exception:  # ayna yazılamazsa iş sürer (gözlem bağlayıcı değildir); olay logda
        log.exception("gereksinim girdisi aynası yazılamadı (%s)", req_id)
    return GirdiSonucu(yerel.decision, "shadow", None, False, istisna)


def _engel_mi(
    decision: str,
    mode: str,
    check_id: str | None,
    istisna: str | None,
    engine: Engine,
    req_id: uuid.UUID,
    kaynak_hash: str,
) -> None:
    """Yalnız koruma modundaki (ya da `TP_AP_SIM_MODE=enforce` sim provasındaki) `block` kararı
    bağlayıcıdır (istisna yoksa). Engelde Jira
    etiketi (K6) kuyruğa girer; engel yoksa ve daha önce etiket eklendiyse kaldırma kuyruğa girer.
    Etiket işi `(kaynak_hash, check_id)` başına idempotenttir; hatası işi etkilemez."""
    engel = baglayici(mode) and decision == "block" and not istisna
    _jira_etiketi(engine, req_id, kaynak_hash, check_id, kaldir=not engel)
    if engel:
        raise PermanentJobError(f"AP engelledi: {check_id or 'APG-?'}")


def _jira_etiketi(
    engine: Engine, req_id: uuid.UUID, kaynak_hash: str, check_id: str | None, *, kaldir: bool
) -> None:
    try:
        from tp_core.features.ap_guard import jira_etiketi

        pid = mevcut_pid()
        with engine.begin() as c:
            if kaldir:
                onceki = jira_etiketi.etiket_acik_mi(c, pid, str(req_id))
                if onceki is None:
                    return
                jira_etiketi.etiket_kuyruga(c, pid, req_id, kaynak_hash, onceki, kaldir=True)
            else:
                jira_etiketi.etiket_kuyruga(c, pid, req_id, kaynak_hash, check_id, kaldir=False)
    except Exception as exc:  # etiket TP'nin durum bildirimidir; iş akışını etkilemez
        log.warning("Jira etiketi kuyruğa alınamadı (%s): %s", req_id, type(exc).__name__)


def tuketici_engeli(engine: Engine, req_id: uuid.UUID, kaynak_hash: str) -> str | None:
    """Tüketici amaçlar için: gereksinimin güncel içerik kararı korumada `block` (istisnasız)
    ise engel metni; aksi None. AP'ye gidilmez. (`denetlenmedi` + `defer_then_close` zaten ön
    incelemeyi durdurur; `defer_then_open` ile süren iş tüketicilerde de sürer.)"""
    pid = mevcut_pid()
    with engine.connect() as c:
        son = depo.son_karar(c, pid, req_id, kaynak_hash)
        if son is None or not baglayici(son.mode):
            return None
        if depo.istisna_gecerli(c, pid, kaynak_hash, datetime.now(UTC)):
            return None
    if son.decision == "block":
        return f"AP engelledi: {son.check_id or 'APG-?'}"
    return None


# ------------------------------------------------------------------ portal görünümü

GOZLEM_GOREN_ROLLER: Final = frozenset({"admin", "auditor"})
SONRAKI_ADIM: Final = {"etiket": "İçeriği gözden geçir", "rol": "analyst"}


def ap_durumu(pid: str | None = None) -> str | None:
    """Proje düzeyi AP durumu (`ApKurulum.ap_durumu`); görünüm okunamazsa None. Portal,
    `onay_bekleniyor` iken gözlem satırı yerine "Agent Probe onayı bekleniyor" gösterir
    (duman E-1)."""
    try:
        return kurulum(pid or mevcut_pid()).ap_durumu
    except Exception:
        return None


def guard_gorunumleri(
    session: Any, reqs: Sequence[Any], rol: str | None = None
) -> dict[uuid.UUID, dict[str, Any] | None]:
    """Gereksinim başına portal `guard` alanı (yeni DB durumu yok; `guard_karar`'dan türer).

    `{durum: gozlem|denetlenmedi|durdu|bekleniyor|temel|temiz, olay_no, check_id, mode,
    gozlem_olay_sayisi (yalnız admin/auditor; diğerlerinde null), bulgular (durdu'da),
    sonraki_adim (durdu'da)}` ya da None (güncel içerik için karar yok)."""
    from sqlalchemy import text

    from tp_core.workflow.service import content_hash_of

    if not reqs:
        return {}
    pid = mevcut_pid()
    conn = session.connection()
    ids = [r.id for r in reqs]
    kararlar = depo.kararlar(conn, pid, ids)
    bekleyen = {
        uuid.UUID(r[0])
        for r in conn.execute(
            text(
                "SELECT DISTINCT yuk ->> 'requirement_id' FROM job WHERE project_id = :pid "
                "AND tur = 'requirements.review' AND durum IN ('queued', 'retry') "
                "AND yuk ? 'guard_ertele' AND yuk ->> 'requirement_id' = ANY(:ids)"
            ),
            {"pid": pid, "ids": [str(i) for i in ids]},
        )
        if r[0]
    }
    sayilar: dict[uuid.UUID, int] = {}
    if rol in GOZLEM_GOREN_ROLLER:
        for rid, n in conn.execute(
            text(
                "SELECT requirement_id, count(*) FROM guard_karar WHERE project_id = :pid "
                "AND requirement_id = ANY(:ids) AND mode = 'shadow' "
                "AND (decision NOT IN ('allow', 'allow_quoted') "
                "OR jsonb_array_length(bulgular) > 0) GROUP BY requirement_id"
            ),
            {"pid": pid, "ids": ids},
        ):
            sayilar[rid] = int(n)
    simdi = datetime.now(UTC)
    out: dict[uuid.UUID, dict[str, Any] | None] = {}
    for r in reqs:
        son = kararlar.get(r.id)
        guncel = son is not None and son.kaynak_hash == content_hash_of(r)
        if r.id in bekleyen:
            durum = "bekleniyor"
        elif not guncel or son is None:
            out[r.id] = None
            continue
        elif son.decision == "denetlenmedi":
            durum = "denetlenmedi"
        elif (
            baglayici(son.mode)  # koruma ya da sim-koruma provası (kod-tur2 Ö5)
            and son.decision == "block"
            and not depo.istisna_gecerli(conn, pid, son.kaynak_hash, simdi)
        ):
            durum = "durdu"
        elif son.mode == "shadow" and (
            son.decision not in ("allow", "allow_quoted") or son.bulgular
        ):
            durum = "gozlem"
        elif son.mode == "tp" and (son.decision not in ("allow", "allow_quoted") or son.bulgular):
            # Temel güvenlik paketi (§2.5, §9-12): AP'siz projede yerel T0a girdi bulgusu herkese
            # uyarı olarak gösterilir (akış durmaz; engel yalnız AP Koruma modunda).
            durum = "temel"
        else:
            durum = "temiz"
        karar = son if guncel else None
        out[r.id] = {
            "durum": durum,
            "olay_no": karar.kisa_no if karar else None,
            "check_id": karar.check_id if karar else None,
            "mode": karar.mode if karar else None,
            "gozlem_olay_sayisi": sayilar.get(r.id, 0) if rol in GOZLEM_GOREN_ROLLER else None,
            "bulgular": [
                {
                    "check": b.get("check"),
                    "segment": b.get("segment"),
                    "span": b.get("span"),
                    "hidden": b.get("hidden"),
                }
                for b in (karar.bulgular if karar else [])
                if isinstance(b, Mapping)
            ]
            if durum in ("durdu", "temel")
            else [],
            "sonraki_adim": dict(SONRAKI_ADIM) if durum == "durdu" else None,
        }
    return out
