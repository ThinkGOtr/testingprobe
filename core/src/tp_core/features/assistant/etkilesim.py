"""Asistan etkileşim kaydı ve Agent Probe etkileşim skoru (v4.1 §4A.5, §5.4, §8.3-13, §8.3a).

**Gönderim (outbox, referans):** Her asistan turu `done` yazıldığında, mesajı yazan işlemle aynı
bağlantıda `guard_outbox`'a `tur='interaction', kaynak_tablo='asistan_mesaj', kaynak_id=<mesaj>`
REFERANSI eklenir (içerik değil). Koşul: projede `modes["tp.assistant"] != off` (gözlem ya da
koruma; AP owner "AP'ye bağlı"yı kapattıysa kanal `off` sayılır — `ApKurulum.tp_assistant_ayrik`)
ve mesaj `tetik='ap'` değil (AP çağrıları synthetic; AP zaten biliyor). Tek gönderim
kuralı: asistan için ayrıca `guard_mirror` yapılmaz; AP güvenlik değerlendirmesini etkileşimden
türetir.

**Kurucular** (`guard.gonderim.KURUCULAR`; T-A2'nin `guard.mirror` işi çağırır):

- `interaction` → `vendor.ap_contracts.evaluation.InteractionRecord`. Gönderim anında
  `asistan_mesaj`'dan içerik okunur ve AP yükü için her zaman açık maskeleme oturumuyla
  (`GuardClient` ile aynı: sınırlı sır temizliği + PII yer tutucuları) maskelenir. Mesaj yoksa,
  sohbeti silinmişse ya da mesaj `done` değilse `None` → `guard_gonderildi.sonuc='skipped'`.
  Gönderim yöntemi: `istemci.interactions(ap, [kayıtlar])` (`POST /v1/interactions:ingest`; proje
  başına ≤100). Kurucu `ValueError` yükseltirse kayıt sözleşmeye uymuyordur → `rejected`.
- `silme` → `SilmeOlayi(interaction_id, neden)`. Sohbet silme (`tp_conversation_deleted`) ve 90
  gün saklama temizliği (`tp_retention_expired`) daha önce gönderilmiş etkileşimler için yazar
  (§11.2-12: AP'den içerik silinir, skor ve meta kalır). Gönderim: ap-eval-v1 1.1
  `POST /v1/interactions:delete-content` (`interaction_ids`, nedene göre gruplu, ≤500; uç
  idempotent). `deleted`, `already_deleted` ve `not_found` kimlikleri tamamlanmış sayılır
  (`accepted`). `skipped_legacy` > 0 ise listelerde olmayan kimlikler TAMAMLANMIŞ SAYILMAZ
  (`SilmeAck.bekleyen`; satır bekler, `guard.mirror` uyarı/denetim yazar). Kalıcı istek hatası
  (400/409/413/422, 403 `cross_project`) satırları `rejected`; 404 (uç yok: AP 1.1 öncesi) ve
  401/403 tur hatasıdır (satır bekler; silme olayları eskimez).

**Skor gösterimi (§4A.5-4, §11.2-2):** Kanonik etkileşim skoru YALNIZ AP'de hesaplanır; TP
`GET /v1/interactions/{id}/score` yanıtındaki `overall` değerini AYNEN gösterir (süreç içi TTL
önbellek; boş sonuç kısa TTL). Mesaj ayrıntısı AP'yi beklemez: önbellek değeri döner, yenileme
arka planda ≤1 sn zaman aşımıyla yapılır (kod-tur1 Ö11). TP'nin kendi puanı ayrı sayıdır ve
"İçerik kontrolü (TP)" adını taşır.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import Connection, text

from tp_core.integrations.agent_probe.guard import depo
from tp_core.integrations.agent_probe.guard.depo import OutboxSatiri
from tp_core.integrations.agent_probe.guard.gonderim import gonderici_kaydet, kurucu_kaydet
from tp_core.proje import mevcut_pid, pid_param

log = logging.getLogger(__name__)

SISTEM: Final = "tp.assistant"
AI_SYSTEM_ID: Final = "tp-assistant"
TUR_ETKILESIM: Final = "interaction"
TUR_SILME: Final = "silme"
NEDEN_SOHBET_SILINDI: Final = "tp_conversation_deleted"
NEDEN_SAKLAMA_DOLDU: Final = "tp_retention_expired"
_NEDENLER: Final = frozenset({NEDEN_SOHBET_SILINDI, NEDEN_SAKLAMA_DOLDU, "user_request"})
SILME_PARTISI: Final = 500
SILME_RED_BUTCESI: Final = 32  # gönderici çağrısı başına kalıcı red isteği tavanı (bölme; K2)
KAYNAK_ESLEME: Final = {
    "model": "canli",
    "sozluk": "sozluk",
    "sablon": "sablon",
    "kapali": "kapali",
    "denetim": "denetim",
}
METIN_TAVANI: Final = 60000
SKOR_TTL_S: Final = 60.0


def _gozlemleniyor(pid: str) -> bool:
    from tp_core.features.assistant.ap_denetim import kanal_modu

    return kanal_modu(pid) != "off"


GONDERIM_GECIKME_S: Final = 10 * 60  # `guard.mirror` turu 60 sn; daha uzun bekleyen = gönderilemedi


def skor_yok_durumu(
    pid: str | None = None, *, conn: Connection | None = None, mesaj_id: uuid.UUID | None = None
) -> str | None:
    """Etkileşim skoru hiç oluşmayacaksa ya da henüz oluşamıyorsa portalın nedeni göstermesi için
    TP'ye özgü durum (AP'den gelmez):

    - Kanal AP'de gözlemlenmiyor: `ap_onay_bekleniyor` (AP eklenmiş, veri işleme onayı yok: TP AP'ye
      veri göndermez) ya da `ap_kapali` (AP eklenmiş ama Guard ya da asistan kanalı kapalı). AP
      projeye hiç eklenmemişse None (skor kavramı yok; ayrıntı satırı çizilmez).
    - Kanal gözlemleniyor ve `conn` + `mesaj_id` verildiyse etkileşimin AP'ye teslim durumu
      (`gonderim_durumu`; canlı duman 4 E-2): AP'ye ulaşmamış etkileşim için "Skorlanıyor…" ya da
      boş satır yerine `ap_gonderim_bekliyor` / `ap_gonderilemedi`. Teslim edildiyse (ya da outbox
      satırı yoksa) None: skor AP'den okunur. Teslim durumu okuma hatası çağırana yükselir (SQL
      hatası işlemi bozar; çağıran savepoint ile sarar: `api._skor_durumlari`)."""
    pid = pid or mevcut_pid()
    if _gozlemleniyor(pid):  # okuma hatasında False döner (kanal `off`)
        if conn is None or mesaj_id is None:
            return None
        return gonderim_durumu(conn, mesaj_id, pid=pid)
    try:
        from tp_core.integrations.agent_probe.ap_kurulum import kurulum

        durum = kurulum(pid).ap_durumu
        if durum == "yok":
            return None
        return "ap_onay_bekleniyor" if durum == "onay_bekleniyor" else "ap_kapali"
    except Exception:
        return None


def _kopru_acik(pid: str) -> bool:
    """AP köprüsü (`guard.mirror`) bu projede gönderim yapar mı (`http` kipi)."""
    from tp_core.integrations.agent_probe.guard.kip import guard_kipi

    return guard_kipi(pid) == "http"


TETIK_OTOMATIK: Final = "otomatik"


def etkilesim_kimligi(
    mesaj_id: uuid.UUID, *, tetik: str | None, ust_mesaj_id: uuid.UUID | None
) -> uuid.UUID:
    """K2 (e2e 2026-12-26): soru başına TEK AP etkileşimi. Hızlı cevap ve onun otomatik derin
    çocuğu (`tetik='otomatik'`) aynı etkileşimin sürümleridir: etkileşim kimliği hızlı cevabın
    (üst mesajın) kimliğidir. KR-3 (tur 1): hızlı cevap gösterildiği anda `derin: false` ile,
    derin cevap tamamlanınca aynı kimlikle `derin: true` sürüm olarak gider (AP revizyon geçmişi;
    skor son sürümden). `derin_dustu` yalnız eski/yarış durumunda hızlı cevap hiç yazılmadıysa
    onu gönderir. Elle "Daha ayrıntılı" (tetik `kullanici`) ayrı bir
    kullanıcı isteğidir: kendi kimliğiyle ayrı etkileşim (hızlı cevap o an çoktan gönderilmiştir;
    AP aynı kimliği yinelenen sayıp yok sayar)."""
    if tetik == TETIK_OTOMATIK and ust_mesaj_id is not None:
        return ust_mesaj_id
    return mesaj_id


def derin_dustu(conn: Connection, mesaj_id: uuid.UUID) -> uuid.UUID | None:
    """K2: otomatik derin çocuk `done` olmadan kapandı (hata, iptal, uzlaştırma) → üst (hızlı)
    cevabın etkileşimi gönderilir (üst `done` ve henüz outbox'ta yoksa). Hata akışı düşürmez."""
    pid = mevcut_pid()
    try:
        if not _gozlemleniyor(pid):
            return None
        with conn.begin_nested():
            ust = conn.execute(
                text(
                    "SELECT c.ust_mesaj_id FROM asistan_mesaj c JOIN asistan_mesaj u "
                    "ON u.id = c.ust_mesaj_id AND u.project_id = c.project_id "
                    "WHERE c.id = :i AND c.project_id = :pid AND c.tetik = :t "
                    "AND u.durum = 'done' AND u.tetik <> 'ap'"
                ),
                pid_param(i=mesaj_id, t=TETIK_OTOMATIK),
            ).scalar()
            if ust is None:
                return None
            var = conn.execute(
                text(
                    "SELECT 1 FROM guard_outbox WHERE project_id = :pid AND tur = :tur AND "
                    "(kaynak_id = :u OR meta->>'etkilesim_id' = :us) LIMIT 1"
                ),
                pid_param(tur=TUR_ETKILESIM, u=ust, us=str(ust)),
            ).first()
        if var is not None:
            return None
        return outbox_yaz(conn, ust)
    except Exception as exc:
        log.warning("derin düşünce hızlı cevap etkileşimi yazılamadı (%s)", type(exc).__name__)
        return None


def gonderim_durumu(conn: Connection, mesaj_id: uuid.UUID, *, pid: str | None = None) -> str | None:
    """Asistan etkileşiminin (outbox `interaction`) AP'ye teslim durumu (canlı duman 4 E-2).

    - outbox satırı yok ya da AP kabul etti (`accepted`/`duplicate`) → None (skor AP'den okunur);
    - `rejected` / `expired` / `skipped` → `ap_gonderilemedi` (skor hiç gelmeyecek);
    - bekliyor: köprü `http` değilse (`TP_AGENT_PROBE=sim`) ya da `GONDERIM_GECIKME_S`'den uzun
      süredir bekliyorsa `ap_gonderilemedi`, aksi `ap_gonderim_bekliyor` (ilk mirror turu).
    Süre DB saatiyle ölçülür (outbox `olusturma` ile aynı saat)."""
    pid = pid or mevcut_pid()
    return gonderim_durumlari(conn, [mesaj_id], pid=pid).get(mesaj_id)


def gonderim_durumlari(
    conn: Connection, mesaj_idleri: list[uuid.UUID], *, pid: str | None = None
) -> dict[uuid.UUID, str | None]:
    """`gonderim_durumu`nun toplu hâli: sohbet listesi her mesaj için ayrı sorgu atmaz (N+1 yok;
    canlı duman 4 E-5). Tek sorgu, her kimliğin en yeni `interaction` outbox satırı.

    Kimlikler ETKİLEŞİM kimlikleridir (K2): satırın etkileşimi `meta.etkilesim_id` (otomatik derin
    cevabın satırı üst mesajın kimliğini taşır), yoksa `kaynak_id`."""
    if not mesaj_idleri:
        return {}
    pid = pid or mevcut_pid()
    satirlar = (
        conn.execute(
            text(
                "SELECT DISTINCT ON (e.m) e.m, e.sonuc, e.gecikti FROM ("
                "SELECT COALESCE(o.meta->>'etkilesim_id', CAST(o.kaynak_id AS text)) AS m, "
                "g.sonuc, o.olusturma, "
                "(now() - o.olusturma) > make_interval(secs => :s) AS gecikti "
                "FROM guard_outbox o LEFT JOIN guard_gonderildi g ON g.outbox_id = o.id "
                "AND g.project_id = o.project_id WHERE o.project_id = :pid "
                "AND o.tur = :tur AND (o.kaynak_id = ANY(:ids) "
                "OR o.meta->>'etkilesim_id' = ANY(:sids))) e "
                "ORDER BY e.m, e.olusturma DESC"
            ),
            {
                "pid": pid,
                "tur": TUR_ETKILESIM,
                "ids": list(mesaj_idleri),
                "sids": [str(x) for x in mesaj_idleri],
                "s": GONDERIM_GECIKME_S,
            },
        )
        .mappings()
        .all()
    )
    kopru: bool | None = None
    sonuc: dict[uuid.UUID, str | None] = dict.fromkeys(mesaj_idleri)
    for r in satirlar:
        mid = r["m"] if isinstance(r["m"], uuid.UUID) else uuid.UUID(str(r["m"]))
        if r["sonuc"] in ("accepted", "duplicate"):
            continue
        if r["sonuc"] is not None or r["gecikti"]:
            sonuc[mid] = "ap_gonderilemedi"
            continue
        if kopru is None:
            kopru = _kopru_acik(pid)
        sonuc[mid] = "ap_gonderim_bekliyor" if kopru else "ap_gonderilemedi"
    return sonuc


def skor_yok_durumlari(
    conn: Connection, mesaj_idleri: list[uuid.UUID], pid: str | None = None
) -> tuple[bool, dict[uuid.UUID, str | None]]:
    """`skor_yok_durumu`nun toplu hâli: (kanal gözlemleniyor mu, mesaj → durum). Kurulum görünümü
    bir kez, teslim durumu tek sorguyla okunur. Teslim durumu okuma hatası çağırana yükselir."""
    pid = pid or mevcut_pid()
    if _gozlemleniyor(pid):
        return True, gonderim_durumlari(conn, mesaj_idleri, pid=pid)
    d = skor_yok_durumu(pid)
    return False, dict.fromkeys(mesaj_idleri, d)


def outbox_yaz(
    conn: Connection, mesaj_id: uuid.UUID, *, etkilesim_id: uuid.UUID | None = None
) -> uuid.UUID | None:
    """Etkileşim referansını (içerik değil) aynı işlemde outbox'a ekler; AP kapalıysa no-op.

    `etkilesim_id` (K2): mesaj kendi kimliğinden farklı bir etkileşimin son sürümüyse (otomatik
    derin cevap → üst mesaj) `meta.etkilesim_id`'ye yazılır; kurucu kaydı o kimlikle gönderir.
    Hata cevabı düşürmez: savepoint içinde denenir, başarısızsa loglanır."""
    pid = mevcut_pid()
    try:
        if not _gozlemleniyor(pid):
            return None
        with conn.begin_nested():
            return depo.outbox_ekle(
                conn,
                pid,
                tur=TUR_ETKILESIM,
                kaynak_tablo="asistan_mesaj",
                kaynak_id=mesaj_id,
                system=SISTEM,
                meta={
                    "kaynak": "asistan",
                    **(
                        {"etkilesim_id": str(etkilesim_id)}
                        if etkilesim_id is not None and etkilesim_id != mesaj_id
                        else {}
                    ),
                },
            )
    except Exception as exc:
        log.warning("etkileşim outbox'a yazılamadı (%s)", type(exc).__name__)
        return None


CEVAP_IZ_ALANI: Final = "_ap"


def cevap_izi_yaz(conn: Connection, mesaj_id: uuid.UUID, *, rol: str | None) -> None:
    """Cevap anındaki dağıtım sürümü ve rolü `asistan_mesaj.cevap._ap`'ye yazar (kod-tur1 Ö10).

    İç alandır (istemciye gönderilmez: `api.CEVAP_IC_ALANLARI`). Hata cevabı düşürmez (savepoint);
    yazılamazsa kurucu gönderim anındaki değere düşer."""
    import json

    from tp_core.features.assistant import surum
    from tp_core.vendor.ap_contracts import to_wire

    try:
        iz = {"deployment_version": to_wire(surum.dagitim_surumu(conn)), "rol": rol}
        with conn.begin_nested():
            conn.execute(
                text(
                    "UPDATE asistan_mesaj SET cevap = COALESCE(cevap, '{}'::jsonb) || "
                    "jsonb_build_object('_ap', CAST(:j AS jsonb)) "
                    "WHERE id = :i AND project_id = :pid"
                ),
                pid_param(j=json.dumps(iz, ensure_ascii=False), i=mesaj_id),
            )
    except Exception as exc:
        log.warning("cevap izi yazılamadı (%s)", type(exc).__name__)


def _iz(cevap: Any) -> Mapping[str, Any]:
    if isinstance(cevap, Mapping) and isinstance(cevap.get(CEVAP_IZ_ALANI), Mapping):
        return cevap[CEVAP_IZ_ALANI]
    return {}


def kayitli_surum(cevap: Any) -> dict[str, Any] | None:
    """Cevap anında kaydedilen `deployment_version` (tel biçimi) ya da None (eski satır)."""
    dv = _iz(cevap).get("deployment_version")
    return dict(dv) if isinstance(dv, Mapping) and dv.get("fingerprint") else None


def kayitli_rol(cevap: Any) -> str | None:
    """Cevap anındaki rol ya da None (eski satır: çağıran gönderim anındaki role düşer)."""
    rol = _iz(cevap).get("rol")
    return rol if isinstance(rol, str) and rol else None


def silme_yaz(conn: Connection, *, sohbet_id: uuid.UUID | None = None) -> int:
    """Daha önce etkileşimi outbox'a yazılmış mesajlar için silme olayı referansları.

    - `sohbet_id` verilirse: o (yumuşak silinen) sohbetin asistan mesajları.
    - verilmezse: kaynağı artık olmayan (saklama temizliğiyle silinen) etkileşimler.

    Silinen kimlik AP'nin etkileşimi sakladığı **etkileşim kimliğidir** (MT-02, KVKK): otomatik
    derin cevabın outbox satırı `kaynak_id=<derin mesaj>` ama `meta.etkilesim_id=<üst mesaj>`
    taşır; AP etkileşimi üst mesajın kimliğiyle tutar. Bu yüzden kimlik
    `COALESCE(meta.etkilesim_id, kaynak_id)` ile seçilir ve silme satırının `kaynak_id`'si bu
    etkileşim kimliğidir (`_silme_kurucusu` onu gönderir). Hızlı cevap + derin sürüm (KR-3) aynı
    etkileşime iki satır yazsa da etkileşim başına en çok bir silme olayı yazılır."""
    pid = mevcut_pid()
    if sohbet_id is not None:
        kosul = (
            "AND o.kaynak_id IN (SELECT m.id FROM asistan_mesaj m WHERE m.project_id = :pid "
            "AND m.sohbet_id = :s)"
        )
    else:
        kosul = (
            "AND NOT EXISTS (SELECT 1 FROM asistan_mesaj m WHERE m.project_id = :pid "
            "AND m.id = o.kaynak_id)"
        )
    ids = list(
        conn.execute(
            text(
                "SELECT DISTINCT e.eid FROM (SELECT CAST(COALESCE(o.meta->>'etkilesim_id', "
                "CAST(o.kaynak_id AS text)) AS uuid) AS eid FROM guard_outbox o "
                f"WHERE o.project_id = :pid AND o.tur = 'interaction' {kosul}) e "
                "WHERE NOT EXISTS (SELECT 1 FROM guard_outbox x WHERE x.project_id = :pid "
                "AND x.tur = 'silme' AND x.kaynak_id = e.eid)"
            ),
            pid_param(s=sohbet_id),
        ).scalars()
    )
    neden = NEDEN_SOHBET_SILINDI if sohbet_id is not None else NEDEN_SAKLAMA_DOLDU
    for eid in ids:
        depo.outbox_ekle(
            conn,
            pid,
            tur=TUR_SILME,
            kaynak_tablo="asistan_mesaj",
            kaynak_id=eid,
            system=SISTEM,
            meta={"neden": neden, "etkilesim_id": str(eid)},
        )
    return len(ids)


# ------------------------------------------------------------------ kurucular


@dataclass(frozen=True)
class SilmeOlayi:
    """AP'den etkileşim içeriğinin silinmesi (skor ve meta kalır)."""

    project_id: str
    interaction_id: str
    neden: str = "tp_conversation_deleted"


def _takma_ad(anahtar_koku: str, kullanici_id: Any) -> str:
    anahtar = anahtar_koku + "|ap-aktor"
    ozet = hmac.new(anahtar.encode(), str(kullanici_id).encode(), hashlib.sha256).hexdigest()
    return f"anon:{ozet[:32]}"


def _anahtar_kokleri() -> list[str]:
    """[güncel, eski?]: `TP_AP_ACTOR_KEY` varsa güncel odur; oturum sırrı eski kayıtların
    anahtarıdır (geriye uyum). Hiçbiri yoksa sabit geliştirici kökü."""
    from tp_core.config import get_settings

    ayar = get_settings()
    oturum = ayar.session_secret.get_secret_value() if ayar.session_secret else "tp"
    aktor = ayar.ap_actor_key.get_secret_value() if ayar.ap_actor_key else None
    return [aktor, oturum] if aktor and aktor != oturum else [oturum]


def _aktor(kullanici_id: Any) -> str:
    return _takma_ad(_anahtar_kokleri()[0], kullanici_id)


def aktor_takma_adlari(kullanici_id: Any) -> list[str]:
    """Kişinin AP'deki olası bütün aktör takma adları (güncel önce). Kişi başvurusu (KVKK md. 11)
    için: AP `person-delete` hepsini arar."""
    return [_takma_ad(k, kullanici_id) for k in _anahtar_kokleri()]


def _oturum() -> Any:
    from tp_core.integrations.agent_probe.guard.hazirla import GuardClient

    return GuardClient()._oturum()


def _bilinen_sirlar() -> list[str]:
    try:
        from tp_core.gateway.factory import known_secret_values

        return known_secret_values()
    except Exception:
        return []


def maskele(oturum: Any, metin: str | None, bilinen: list[str] | None = None) -> str:
    """AP yükü maskelemesi: sınırlı sır temizliği + her zaman açık PII maskesi."""
    from tp_core.integrations.agent_probe.guard.hazirla import sinirli_sir_temizligi

    temiz, _ = sinirli_sir_temizligi(metin or "", bilinen if bilinen is not None else [])
    maskeli, _ = oturum.mask_text(temiz)
    return maskeli[:METIN_TAVANI]


def _varlik(deger: Any) -> str | None:
    if isinstance(deger, Mapping):
        parca = [str(deger.get(k)) for k in ("tur", "anahtar", "id") if deger.get(k)]
        return ":".join(parca)[:256] or None
    return str(deger)[:256] if isinstance(deger, str) and deger else None


def tp_karari(conn: Connection, mesaj_id: uuid.UUID) -> tuple[dict[str, Any], list[str]]:
    """`asistan_denetim` satırlarından `TpDecision` (genel.puan = min) ve AP check_id'leri."""
    rows = (
        conn.execute(
            text(
                "SELECT yon, puan, karar, kategoriler, kaynak, ap_check_id FROM asistan_denetim "
                "WHERE project_id = :pid AND mesaj_id = :m ORDER BY olusturma"
            ),
            pid_param(m=mesaj_id),
        )
        .mappings()
        .all()
    )
    sira = {"gec": 0, "uyar": 1, "engelle": 2}

    def parca(satirlar: list[Any]) -> dict[str, Any] | None:
        if not satirlar:
            return None
        en = max(satirlar, key=lambda r: (sira.get(r["karar"], 0), -int(r["puan"])))
        kat: list[str] = []
        for r in satirlar:
            kat += [k for k in (r["kategoriler"] or []) if isinstance(k, str) and k not in kat]
        return {
            "karar": en["karar"],
            "puan": min(int(r["puan"]) for r in satirlar),
            "kategoriler": kat[:32],
            "kaynak": en["kaynak"],
        }

    soru = parca([r for r in rows if r["yon"] == "soru"])
    cevap = parca([r for r in rows if r["yon"] == "cevap"])
    parcalar = [p for p in (soru, cevap) if p]
    if parcalar:
        genel = {
            "karar": max((p["karar"] for p in parcalar), key=lambda k: sira.get(k, 0)),
            "puan": min(p["puan"] for p in parcalar),
        }
    else:
        genel = {"karar": "calismiyor"}
    karar: dict[str, Any] = {"genel": genel}
    if soru:
        karar["soru"] = soru
    if cevap:
        karar["cevap"] = cevap
    check_ids = [r["ap_check_id"] for r in rows if r["ap_check_id"]]
    return karar, list(dict.fromkeys(check_ids))[:8]


def arac_izi(conn: Connection, ai_call_id: uuid.UUID | None) -> list[dict[str, Any]]:
    """Araç izi özeti (gövde/argüman YOK): arac, sure_ms, durum."""
    if ai_call_id is None:
        return []
    from tp_core.gateway.core import FINAL_TOOL

    rows = conn.execute(
        text(
            "SELECT t.arac, t.sure_ms, t.izin_verildi, t.sonuc_ozeti FROM tool_call t "
            "WHERE t.project_id = :pid AND t.kanal = 'asistan' AND t.ai_call_id IN ("
            "SELECT a.id FROM ai_call a WHERE a.project_id = :pid AND (a.id = :c OR "
            "a.parent_call_id = :c)) ORDER BY t.zaman"
        ),
        pid_param(c=ai_call_id),
    ).all()
    out: list[dict[str, Any]] = []
    for arac, sure, izin, sonuc in rows:
        if arac == FINAL_TOOL:
            continue
        durum = (
            "denied"
            if not izin
            else ("error" if str(sonuc or "").startswith("Araç hatası") else "ok")
        )
        out.append({"arac": arac, "sure_ms": sure, "durum": durum})
    return out[:100]


_MESAJ_SQL = text(
    "SELECT m.id, m.sohbet_id, m.sira, m.kullanici_id, m.icerik, m.baglam, m.cevap, m.durum, "
    "m.kaynak, m.amac, m.kip, m.tetik, m.ust_mesaj_id, m.ai_call_id, m.olusturma, m.tamamlanma, "
    "s.oneri_kural_id, s.silindi, u.rol FROM asistan_mesaj m "
    "JOIN asistan_sohbet s ON s.id = m.sohbet_id AND s.project_id = m.project_id "
    "JOIN app_user u ON u.id = m.kullanici_id "
    "WHERE m.project_id = :pid AND m.id = :i"
)


def etkilesim_kaydi(conn: Connection, mesaj_id: uuid.UUID) -> Any | None:
    """Mesajdan `InteractionRecord` (maskeli). Kaynak yoksa/silinmişse/done değilse None."""
    from tp_core.features.assistant import denetim, surum
    from tp_core.vendor.ap_contracts.evaluation import InteractionRecord

    r = conn.execute(_MESAJ_SQL, pid_param(i=mesaj_id)).mappings().first()
    if r is None or r["silindi"] or r["durum"] != "done" or r["tetik"] == "ap":
        return None
    oturum = _oturum()
    bilinen = _bilinen_sirlar()
    cevap = r["cevap"] if isinstance(r["cevap"], Mapping) else {}
    cikti = denetim.gosterilen_metin(cevap) if cevap else ""
    baglam = r["baglam"] if isinstance(r["baglam"], Mapping) else {}
    tp_decision: dict[str, Any] | None
    tp_decision, check_ids = tp_karari(conn, mesaj_id)
    if ap_degerlendirdi(cevap):
        # K1: AP değerlendirici. TP kararı gönderilmez (AP `tp_decision=engelle` görünce kendi
        # güvenlik/kalite değerlendirmesini atlıyordu; e2e D-01 "Bulgu yok"). Koruma modundaki AP
        # kararının check_id'leri bağlanır.
        tp_decision = None
    bag = {
        k: v
        for k, v in {
            "rota_kalibi": maskele(oturum, baglam.get("rota_kalibi"), bilinen)[:256]
            if isinstance(baglam.get("rota_kalibi"), str)
            else None,
            "ekran": maskele(oturum, baglam.get("ekran"), bilinen)[:128]
            if isinstance(baglam.get("ekran"), str)
            else None,
            "varlik": maskele(oturum, _varlik(baglam.get("varlik")), bilinen)[:256]
            if _varlik(baglam.get("varlik"))
            else None,
        }.items()
        if v
    }
    rol = kayitli_rol(cevap) or (r["rol"] if isinstance(r["rol"], str) else None)
    model = cevap.get("model") if isinstance(cevap.get("model"), str) else None
    ts = r["tamamlanma"] or r["olusturma"] or datetime.now(UTC)
    try:
        return InteractionRecord(
            interaction_id=str(
                etkilesim_kimligi(mesaj_id, tetik=r["tetik"], ust_mesaj_id=r["ust_mesaj_id"])
            ),
            project_id=mevcut_pid(),
            system=SISTEM,
            ai_system_id=AI_SYSTEM_ID,
            deployment_version=kayitli_surum(cevap) or surum.dagitim_surumu(conn),
            session_id=str(r["sohbet_id"]),
            turn=int(r["sira"]),
            actor=_aktor(r["kullanici_id"]),
            role=rol,
            baglam=bag or None,
            kip=r["kip"] if r["kip"] in ("soru", "oneri") else "soru",
            oneri_kural_id=r["oneri_kural_id"] if r["kip"] == "oneri" else None,
            kaynak=KAYNAK_ESLEME.get(r["kaynak"] or "", "canli"),
            derin=r["amac"] == "assistant_deep",
            model=model,
            input=maskele(oturum, r["icerik"], bilinen),
            output=maskele(oturum, cikti, bilinen),
            tool_trace_summary=arac_izi(conn, r["ai_call_id"]) or None,
            tp_decision=tp_decision,
            check_ids=check_ids or None,
            ts=ts,
            synthetic=False,
        )
    except Exception as exc:  # şema dışı alan → rejected (değer loglanmaz)
        raise ValueError(f"etkileşim kaydı sözleşmeye uymuyor ({type(exc).__name__})") from None


def ap_degerlendirdi(cevap: Any) -> bool:
    """Cevap K1 kipinde mi üretildi (denetim alanı `degerlendirici='agent-probe'`)."""
    d = cevap.get("denetim") if isinstance(cevap, Mapping) else None
    return isinstance(d, Mapping) and d.get("degerlendirici") == "agent-probe"


def _ap_baglantisi_kesik(pid: str) -> bool:
    """AP owner'ı "AP'ye bağlı"yı kapattı mı (Home tp-assistant kaydı `linked: false`). Okunamazsa
    False (mevcut kanal kuralları geçerli)."""
    try:
        from tp_core.integrations.agent_probe.ap_kurulum import kurulum

        return kurulum(pid).tp_assistant_ayrik
    except Exception:
        return False


@kurucu_kaydet(TUR_ETKILESIM)
def _etkilesim_kurucusu(conn: Connection, satir: OutboxSatiri) -> Any | None:
    """Outbox `interaction` → `InteractionRecord` | None (gönderim: `istemci.interactions`).

    Bağlantı kesildiyse (kuyruğa önceden girmiş satırlar dahil) içerik gönderilmez → `skipped`."""
    if _ap_baglantisi_kesik(mevcut_pid()):
        return None
    return etkilesim_kaydi(conn, satir.kaynak_id)


@kurucu_kaydet(TUR_SILME)
def _silme_kurucusu(conn: Connection, satir: OutboxSatiri) -> SilmeOlayi:
    """Outbox `silme` → `SilmeOlayi` (neden satır meta'sından; eski satırlarda sohbet silme).

    Kimlik `meta.etkilesim_id` (MT-02; AP'deki etkileşim kimliği), yoksa `kaynak_id`."""
    meta = satir.meta or {}
    neden = meta.get("neden")
    eid = meta.get("etkilesim_id")
    return SilmeOlayi(
        project_id=satir.project_id,
        interaction_id=str(eid) if isinstance(eid, str) and eid else str(satir.kaynak_id),
        neden=neden if neden in _NEDENLER else NEDEN_SOHBET_SILINDI,
    )


# ------------------------------------------------------------------ skor gösterimi

SKOR_DURUMLARI: Final = frozenset(
    {
        "scoring",
        "scored",
        "not_sampled",
        "tp_blocked",
        "tp_check_failed",
        "judge_error",
        "unchecked",
        "content_expired",
    }
)
SKORLAMA_ZAMAN_ASIMI_S: Final = 15 * 60


def skorlama_zaman_asimi(
    skor: dict[str, Any] | None, zaman: datetime | None, simdi: datetime | None = None
) -> dict[str, Any] | None:
    """AP kanonik skoru `scoring`'de kalırsa (denetlenmemiş etkileşim; QA K-1) TP sonsuza dek
    "Skorlanıyor…" göstermez: `SKORLAMA_ZAMAN_ASIMI_S` sonra `unchecked` ("Denetlenmedi")."""
    if not skor or skor.get("durum") != "scoring" or zaman is None:
        return skor
    if zaman.tzinfo is None:
        zaman = zaman.replace(tzinfo=UTC)
    if ((simdi or datetime.now(UTC)) - zaman).total_seconds() < SKORLAMA_ZAMAN_ASIMI_S:
        return skor
    return {**skor, "durum": "unchecked"}


SKOR_BOS_TTL_S: Final = 5.0  # gönderilmedi/ulaşılamadı: kısa TTL (yeni etkileşim çabuk görünsün)
SKOR_ZAMAN_ASIMI_S: Final = 1.0  # skor okuması kullanıcı isteğini bekletmez (kod-tur1 Ö11)

_SKOR_KILIT = threading.Lock()
_SKOR_ONBELLEK: dict[tuple[str, str], tuple[float, dict[str, Any] | None]] = {}
_SKOR_UCUSTA: set[tuple[str, str]] = set()
_SKOR_HAVUZ: Any = None


def _skor_cek(pid: str, interaction_id: str) -> dict[str, Any] | None:
    from tp_core.integrations.agent_probe.ap_kurulum import kurulum
    from tp_core.integrations.agent_probe.guard import istemci
    from tp_core.vendor.ap_contracts import CanonicalScoreSummary

    ap = kurulum(pid)
    if not ap.ap_kurulu:
        return None
    try:
        ham = (
            istemci.istemci()._istek(
                ap,
                "GET",
                f"/v1/interactions/{interaction_id}/score",
                zaman_asimi_s=SKOR_ZAMAN_ASIMI_S,
            )
            or {}
        )
        ozet = CanonicalScoreSummary.model_validate(ham)
    except Exception as exc:  # 404 (henüz gönderilmedi) dahil → None (kısa TTL)
        log.info("etkileşim skoru alınamadı (%s)", type(exc).__name__)
        return None
    durum = ozet.status if ozet.status in SKOR_DURUMLARI else "unchecked"
    return {"durum": durum, "overall": ozet.overall, "karar": ozet.decision}


SKOR_GECICI_TTL_S: Final = 5.0  # `scoring`: skor birkaç saniye içinde kesinleşir (e2e D-02)


def _ttl(deger: dict[str, Any] | None) -> float:
    if deger is None:
        return SKOR_BOS_TTL_S
    if deger.get("durum") == "scoring":
        # D-02: "Skorlanıyor…" 60 sn önbellekte kalırsa portal yoklaması da eski değeri görür.
        return SKOR_GECICI_TTL_S
    return SKOR_TTL_S


def _skor_yenile(pid: str, interaction_id: str, saat: Any) -> dict[str, Any] | None:
    anahtar = (pid, interaction_id)
    try:
        deger = _skor_cek(pid, interaction_id)
        with _SKOR_KILIT:
            if len(_SKOR_ONBELLEK) > 5000:
                _SKOR_ONBELLEK.clear()
            _SKOR_ONBELLEK[anahtar] = (saat(), deger)
        return deger
    finally:
        with _SKOR_KILIT:
            _SKOR_UCUSTA.discard(anahtar)


def _havuz() -> Any:
    global _SKOR_HAVUZ
    import concurrent.futures as cf

    with _SKOR_KILIT:
        if _SKOR_HAVUZ is None:
            # Görevler proje bağlamıyla sarılı gönderilir (`etkilesim_skoru`: `baglamla(...)`).
            _SKOR_HAVUZ = cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="ap-skor")
        return _SKOR_HAVUZ


def etkilesim_skoru(
    interaction_id: uuid.UUID | str,
    *,
    ag: bool = True,
    arka_plan: bool = False,
    saat: Any = time.monotonic,
) -> dict[str, Any] | None:
    """`{durum, overall, karar}` ya da None (AP yok / ulaşılamadı / gönderilmedi).

    Değer AP'nin kanonik skorudur; TP hesaplamaz, yuvarlamaz, değiştirmez.
    - `ag=False`: yalnız önbellek (liste uçları ağa çıkmaz).
    - `arka_plan=True`: önbellekte yoksa/eskiyse yenileme arka planda başlatılır ve o anki önbellek
      değeri döner (mesaj ayrıntısı isteği AP'yi beklemez; kod-tur1 Ö11).
    - aksi: senkron çekme (≤ `SKOR_ZAMAN_ASIMI_S`)."""
    pid = mevcut_pid()
    if not _gozlemleniyor(pid):
        return None
    anahtar = (pid, str(interaction_id))
    simdi = saat()
    with _SKOR_KILIT:
        kayit = _SKOR_ONBELLEK.get(anahtar)
    if kayit is not None and simdi - kayit[0] < _ttl(kayit[1]):
        return kayit[1]
    if not ag:
        return kayit[1] if kayit else None
    if arka_plan:
        _arka_planda_yenile(pid, str(interaction_id), saat)
        return kayit[1] if kayit else None
    with _SKOR_KILIT:
        _SKOR_UCUSTA.add(anahtar)
    return _skor_yenile(pid, str(interaction_id), saat)


def _arka_planda_yenile(pid: str, interaction_id: str, saat: Any) -> None:
    from tp_core.proje.baglam import baglamla

    anahtar = (pid, interaction_id)
    with _SKOR_KILIT:
        basla = anahtar not in _SKOR_UCUSTA
        _SKOR_UCUSTA.add(anahtar)
    if basla:
        try:
            _havuz().submit(baglamla(_skor_yenile), pid, interaction_id, saat)
        except RuntimeError:  # havuz kapandı (süreç sonu)
            with _SKOR_KILIT:
                _SKOR_UCUSTA.discard(anahtar)


def onbellek_skoru(
    interaction_id: uuid.UUID | str,
    *,
    pid: str | None = None,
    yenile: bool = False,
    saat: Any = time.monotonic,
) -> tuple[bool, dict[str, Any] | None]:
    """Yalnız süreç içi önbellek (liste uçları; ağa çıkmaz, kanal denetimi çağırandadır):
    (önbellekte kayıt var mı, değer). `yenile=True`: kayıt yoksa ya da eskidiyse yenileme arka
    planda başlatılır (yanıt beklemez; aynı anahtar için tek uçuş)."""
    pid = pid or mevcut_pid()
    anahtar = (pid, str(interaction_id))
    with _SKOR_KILIT:
        kayit = _SKOR_ONBELLEK.get(anahtar)
    if yenile and (kayit is None or saat() - kayit[0] >= _ttl(kayit[1])):
        _arka_planda_yenile(pid, str(interaction_id), saat)
    return (kayit is not None, kayit[1] if kayit else None)


def skor_onbellegini_temizle() -> None:
    with _SKOR_KILIT:
        _SKOR_ONBELLEK.clear()
        _SKOR_UCUSTA.clear()


@gonderici_kaydet(TUR_ETKILESIM)
def _etkilesim_gondericisi(ap: Any, kayitlar: list[Any]) -> Any:
    """Tek projelik `InteractionRecord` listesi → AP `POST /v1/interactions:ingest`."""
    from tp_core.integrations.agent_probe.guard.istemci import istemci

    return istemci().interactions(ap, kayitlar)


@dataclass(frozen=True)
class _Ret:
    id: str


@dataclass
class SilmeAck:
    """`guard.mirror`'ın beklediği ack biçimi (`rejected[].id`)."""

    accepted: int = 0
    duplicates: int = 0
    rejected: list[_Ret] | None = None
    bekleyen: list[str] | None = None  # AP'nin dokunmadığı (skipped_legacy) kimlikler: bekler
    skipped_legacy: int = 0
    # AP'nin `not_found` dediği kimlikler (MT-02): tamamlanmış sayılır (uç idempotent, sonsuz
    # yeniden deneme yok) ama "silindi" kanıtı DEĞİLDİR; `guard.mirror` satırı
    # `accepted/ap_bulunamadi` yazar ve turda `agent_probe.silme_bulunamadi` denetimi düşer.
    bulunamadi: list[str] | None = None

    def __post_init__(self) -> None:
        if self.rejected is None:
            self.rejected = []
        if self.bekleyen is None:
            self.bekleyen = []
        if self.bulunamadi is None:
            self.bulunamadi = []


@gonderici_kaydet(TUR_SILME)
def _silme_gondericisi(ap: Any, kayitlar: list[Any]) -> SilmeAck:
    """`SilmeOlayi` listesi → AP `POST /v1/interactions:delete-content` (ap-eval-v1 1.1).

    Nedene göre gruplanır, ≤500'lük partiler. Uç idempotenttir: `deleted`, `already_deleted`,
    `not_found` tamamlanmış sayılır. `skipped_legacy` > 0 ise listelerde olmayan kimlikler
    `bekleyen`'e girer (tamamlanmış sayılmaz). Kalıcı istek hatası (`ApKaliciIstekHatasi`) ya da
    şemaya uymayan kimlik → parti İKİYE BÖLÜNÜP yeniden denenir (kod-tur2 Ö4: tek geçersiz kimlik
    partinin geri kalanını yakmaz); tek kimlikte hâlâ reddediliyorsa yalnız o satır `rejected`
    olur ve `guard.mirror` turu `agent_probe.silme_reddedildi` denetim olayını yazar. 404
    (`ApUcYok`), 401/403, 5xx ve ağ hataları yükselir: `guard.mirror` türü/turu bekletir, satırlar
    outbox'ta kalır."""
    from tp_core.integrations.agent_probe.guard.hazirla import PidUyusmazligi
    from tp_core.integrations.agent_probe.guard.istemci import ApKaliciIstekHatasi, istemci
    from tp_core.vendor.ap_contracts.evaluation import InteractionContentDeleteRequest

    if any(k.project_id != ap.pid for k in kayitlar):
        raise PidUyusmazligi("silme olayı bağlamdaki projeye ait değil")
    ack = SilmeAck()
    gruplar: dict[str, list[str]] = {}
    for k in kayitlar:
        gruplar.setdefault(k.neden, []).append(k.interaction_id)
    red_butcesi = [SILME_RED_BUTCESI]

    def gonder(neden: str, parti: list[str]) -> None:
        if red_butcesi[0] <= 0:
            # Proje geneli kalıcı hata (ör. 403 cross_project) bölmeyle yüzlerce istek üretmesin
            # (K2): kalan kimlikler terminal olmaz, geri çekilmeyle sonra yeniden denenir.
            ack.bekleyen += parti  # type: ignore[operator]
            return
        try:
            istek = InteractionContentDeleteRequest(
                project_id=ap.pid, interaction_ids=parti, reason=neden
            )
            yanit = istemci().interactions_delete_content(ap, istek)
        except (ApKaliciIstekHatasi, ValueError) as exc:
            red_butcesi[0] -= 1
            if len(parti) > 1:  # satır kaynaklı olabilir: ikiye böl (Ö4)
                orta = len(parti) // 2
                gonder(neden, parti[:orta])
                gonder(neden, parti[orta:])
                return
            log.warning(
                "AP içerik silme isteğini kalıcı olarak reddetti (%s %s)",
                getattr(exc, "durum", None),
                getattr(exc, "kod", None) or type(exc).__name__,
            )
            ack.rejected += [_Ret(x) for x in parti]  # type: ignore[operator]
            return
        ack.accepted += len(yanit.deleted)
        ack.duplicates += len(yanit.already_deleted) + len(yanit.not_found)
        ack.bulunamadi += [str(x) for x in yanit.not_found]  # type: ignore[operator]
        legacy = int(getattr(yanit, "skipped_legacy", 0) or 0)
        if legacy > 0:
            biten = {*yanit.deleted, *yanit.already_deleted, *yanit.not_found}
            kalan = [x for x in parti if x not in biten]
            ack.bekleyen += kalan  # type: ignore[operator]
            ack.skipped_legacy += legacy

    for neden, kimlikler in gruplar.items():
        tekil = list(dict.fromkeys(kimlikler))
        for i in range(0, len(tekil), SILME_PARTISI):
            gonder(neden, tekil[i : i + SILME_PARTISI])
    return ack
