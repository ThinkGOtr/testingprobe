"""Asistan verisinin saklama temizliği (AI-ASISTAN-PLANI §8, Şerit KK).

Kalıcı bir bakım zamanlayıcısı yok; periyodik işler kendini yeniden planlayan kuyruk işleridir
(`triage.sweep`, `requirements.po_poll` deseni). `assistant.cleanup` da öyle: worker açılışında
(`features.assistant.jobs.on_worker_start` → `planla`) kuyrukta bekleyen yoksa hemen eklenir, her
koşunun sonunda (hata olsa da) `TP_ASISTAN_TEMIZLIK_S` (varsayılan 6 saat; 0 = kapalı) sonrasına
yeniden planlanır. Genel şeritte koşar (asistan şeridini meşgul etmez).

Saklama süresi `TP_ASISTAN_SAKLAMA_GUN` (varsayılan 90; geçersiz değer varsayılana döner, en az 1):

- **Sohbet:** son etkinliği (`guncelleme`, `silinme`, en yeni mesajın `olusturma`'sı) süreden eski
  sohbet fiziksel olarak silinir; **yumuşak silinenler dahil** (`silindi` fark etmez). Bekleyen
  (`pending`/`running`) mesajı olan sohbete dokunulmaz. Mesajlar `ON DELETE CASCADE` ile gider.
- **Mesaj:** etkin (silinmeyen) sohbette de süreden eski, bitmiş (`done`/`error`/`iptal`) mesaj
  tek tek silinir: panel "sohbet 90 gün saklanır" der; kullanılan sohbet eski mesajları süresiz
  taşımaz. "Daha ayrıntılı" çifti yarım kalmaz: süresi dolmamış ya da bitmemiş çocuğu
  (`ust_mesaj_id`) olan mesaj çocukla birlikte sonraki koşuda gider (CASCADE).
- **Öneri geri bildirimi** (`asistan_oneri_geri_bildirim`): süreden eski satırlar silinir; "Gizle"
  bastırması da bu süre sonunda kalkar.
- **Güvenlik olayı** (`asistan_guvenlik_olay`, specs/013 §6.1): süreden eski satırlar silinir
  (aynı `TP_ASISTAN_SAKLAMA_GUN`).
- **Hız sayacı** (`asistan_hiz`): 1 günden eski pencereler (`hiz.hiz_temizle`).
- `ai_call` ve `tool_call` append-only denetim kayıtlarıdır, **dokunulmaz** (kişi bağı
  `ai_call.ek` ile kalır; Kontrol Kulesi maliyeti bu yüzden saklama süresinden etkilenmez).

- **Cevap işleri** (`job`, `tur='assistant.answer'`): bitmiş ve süreden eski satırlar silinir
  (yük kullanıcı ve mesaj kimliği taşır; sayaç sorguları büyüyen tabloyu taramasın).
  `asistan_mesaj.job_id` yabancı anahtar değildir.
- **Elle case yardım işleri** (`job`, `tur='cases.manual_assist'`, specs/015): aynı kuralla
  (bitmiş, süreden eski). Yük Test Uzmanının talimatını ve form içeriğini, sonuç asistan taslağını
  taşır; asistan verisiyle aynı süre saklanır. Bağlı `workflow_instance` satırı (talimat taşımaz)
  ve `ai_call` dokunulmaz.

Çok proje (TP-COK-PROJE-PLANI §5.2, §5.3): temizlik **proje başına** bir iştir; `planla` bağlamsız
çağrıldığında (worker açılışı) her aktif projeye (`kurulu_projeler`) ayrı iş planlar, iş kendi
projesinin bağlamında koşar ve yalnız o projenin satırlarını siler. Süre ve aralık o projenin
ayarıdır (`ayar()`). Hız sayacı kurulum genelidir (her koşuda aynı temizlik, zararsız).

Silinen satır sayıları iş sonucuna yazılır; içerik (soru/cevap metni) hiçbir yere yazılmaz.
Temizlik işinin kendi bitmiş kayıtları 1 günden sonra `job` tablosundan silinir.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from tp_core.db import get_engine
from tp_core.features.assistant import hiz
from tp_core.features.assistant.budget import ASISTAN_IS_TURU
from tp_core.features.otomasyon.proje_dongusu import projelerde
from tp_core.proje import pid_param
from tp_core.proje.ayar import ayar
from tp_core.workflow import jobs as jobq
from tp_core.workflow.jobs import JobContext, job_handler

log = logging.getLogger("tp_core.worker")

TEMIZLIK_IS_TURU: Final = "assistant.cleanup"
# 015 elle case formu asistan yardımı işi (`cases.manuel_yardim.YARDIM_JOB`; döngüsel içe
# aktarma olmasın diye değer burada, eşitliği testte denetlenir).
YARDIM_IS_TURU: Final = "cases.manual_assist"
VARSAYILAN_SAKLAMA_GUN: Final = 90
VARSAYILAN_ARALIK_S: Final = 6 * 3600
# Temizlik işinin bitmiş kendi `job` kayıtlarının saklama süresi.
IS_KAYDI_SAKLAMA: Final = timedelta(days=1)


def _oku(ad: str, ortam: Mapping[str, str] | None) -> str | None:
    return ortam.get(ad) if ortam is not None else ayar(ad)


def saklama_gun(ortam: Mapping[str, str] | None = None) -> int:
    """`TP_ASISTAN_SAKLAMA_GUN` (varsayılan 90; geçersiz → varsayılan; en az 1)."""
    ham = (_oku("TP_ASISTAN_SAKLAMA_GUN", ortam) or "").strip()
    if not ham:
        return VARSAYILAN_SAKLAMA_GUN
    try:
        return max(int(ham), 1)
    except ValueError:
        return VARSAYILAN_SAKLAMA_GUN


def aralik_s(ortam: Mapping[str, str] | None = None) -> float:
    """`TP_ASISTAN_TEMIZLIK_S` (varsayılan 6 saat; 0 = periyodik temizlik kapalı)."""
    ham = (_oku("TP_ASISTAN_TEMIZLIK_S", ortam) or "").strip()
    if not ham:
        return float(VARSAYILAN_ARALIK_S)
    try:
        return max(float(ham), 0.0)
    except ValueError:
        return float(VARSAYILAN_ARALIK_S)


_SOHBET_SIL = text(
    """
    DELETE FROM asistan_sohbet s
    -- GREATEST NULL'ları yok sayar: silinmemiş ya da mesajsız sohbette `guncelleme` belirler.
    WHERE s.project_id = :pid
      AND GREATEST(
            s.guncelleme,
            s.silinme,
            (SELECT max(m.olusturma) FROM asistan_mesaj m
             WHERE m.sohbet_id = s.id AND m.project_id = :pid)
          ) < now() - make_interval(days => :g)
      AND NOT EXISTS (
            SELECT 1 FROM asistan_mesaj m
            WHERE m.sohbet_id = s.id AND m.project_id = :pid
              AND m.durum IN ('pending', 'running')
          )
    """
)

# `ust_mesaj_id` FK'sı ON DELETE CASCADE: eski kök silinirse tüm alt ağacı gider. Bu yüzden taze
# ya da bitmemiş bir mesajın bütün ataları (zincir ≤ 10 kademe; "Daha ayrıntılı" → yeniden
# "Daha ayrıntılı") korunur; yalnız doğrudan çocuğa bakmak torunu süresinden önce silerdi.
# Kullanıcı sorusu ile kök cevabı arasında FK yok (yalnız ardışık `sira`): korunan bir cevabın
# hemen öncesindeki `user` sorusu da korunur, geçmişte cevap sorusuz kalmasın.
_MESAJ_SIL = text(
    """
    WITH RECURSIVE korunan (id, derinlik) AS (
        SELECT c.ust_mesaj_id, 1 FROM asistan_mesaj c
        WHERE c.project_id = :pid AND c.ust_mesaj_id IS NOT NULL
          AND (c.olusturma >= now() - make_interval(days => :g)
               OR c.durum NOT IN ('done', 'error', 'iptal'))
        UNION
        SELECT a.ust_mesaj_id, k.derinlik + 1 FROM asistan_mesaj a
        JOIN korunan k ON a.id = k.id
        WHERE a.project_id = :pid AND a.ust_mesaj_id IS NOT NULL AND k.derinlik < 10
    ),
    korunan_soru (id) AS (
        SELECT q.id FROM korunan k
        JOIN asistan_mesaj a ON a.id = k.id AND a.project_id = :pid AND a.rol = 'assistant'
        JOIN asistan_mesaj q
          ON q.project_id = :pid AND q.sohbet_id = a.sohbet_id AND q.sira = a.sira - 1
         AND q.rol = 'user'
    )
    DELETE FROM asistan_mesaj m
    WHERE m.project_id = :pid
      AND m.olusturma < now() - make_interval(days => :g)
      AND m.durum IN ('done', 'error', 'iptal')
      AND NOT EXISTS (SELECT 1 FROM korunan k WHERE k.id = m.id)
      AND NOT EXISTS (SELECT 1 FROM korunan_soru q WHERE q.id = m.id)
    """
)

_CEVAP_ISI_SIL = text(
    "DELETE FROM job WHERE tur = :t AND project_id = :pid "
    "AND durum IN ('done', 'failed', 'cancelled') "
    "AND COALESCE(bitis, guncelleme) < now() - make_interval(days => :g)"
)

_GERI_BILDIRIM_SIL = text(
    "DELETE FROM asistan_oneri_geri_bildirim "
    "WHERE project_id = :pid AND olusturma < now() - make_interval(days => :g)"
)


_GUVENLIK_OLAY_SIL = text(
    "DELETE FROM asistan_guvenlik_olay "
    "WHERE project_id = :pid AND zaman < now() - make_interval(days => :g)"
)


def temizle(session: Session, *, gun: int | None = None) -> dict[str, int]:
    """Bağlamdaki projenin saklama süresini aşan asistan verisini çağıranın işleminde siler;
    tablo başına sayılar.

    Silinen sohbetlerin mesajları (CASCADE) `sohbet`'in içindedir; `mesaj` kalan sohbetlerden
    tek tek silinenlerdir.
    """
    g = saklama_gun() if gun is None else max(int(gun), 1)
    sohbet = session.execute(_SOHBET_SIL, pid_param(g=g)).rowcount or 0
    mesaj = session.execute(_MESAJ_SIL, pid_param(g=g)).rowcount or 0
    cevap_isi = session.execute(_CEVAP_ISI_SIL, pid_param(t=ASISTAN_IS_TURU, g=g)).rowcount or 0
    yardim_isi = session.execute(_CEVAP_ISI_SIL, pid_param(t=YARDIM_IS_TURU, g=g)).rowcount or 0
    geri_bildirim = session.execute(_GERI_BILDIRIM_SIL, pid_param(g=g)).rowcount or 0
    guvenlik_olay = session.execute(_GUVENLIK_OLAY_SIL, pid_param(g=g)).rowcount or 0
    hiz_sayisi = hiz.hiz_temizle(session)
    # §11.2-12: saklama süresiyle silinen etkileşimlerin AP'deki içeriği de silinir.
    from tp_core.features.assistant import etkilesim

    silme = etkilesim.silme_yaz(session.connection())
    return {
        "saklama_gun": g,
        "sohbet": int(sohbet),
        "mesaj": int(mesaj),
        "cevap_isi": int(cevap_isi),
        "yardim_isi": int(yardim_isi),
        "oneri_geri_bildirim": int(geri_bildirim),
        "guvenlik_olay": int(guvenlik_olay),
        "hiz": int(hiz_sayisi),
        "ap_silme": int(silme),
    }


def planla(conn: Connection, *, gecikme_s: float = 0.0) -> Any:
    """Temizlik işi kuyrukta bekleyen yoksa ekler (proje başına tek bekleyen iş); kapalıysa None.

    Bağlam varsa bağlamdaki proje için; yoksa her aktif proje için (son planlanan iş döner)."""
    planlanan = [j for j in projelerde(conn, lambda: _planla(conn, gecikme_s)) if j is not None]
    return planlanan[-1] if planlanan else None


def _planla(conn: Connection, gecikme_s: float) -> Any:
    if aralik_s() <= 0:
        return None
    jobq.idempotency_lock(conn, TEMIZLIK_IS_TURU)
    bekleyen = conn.execute(
        text(
            "SELECT id FROM job WHERE tur = :t AND project_id = :pid "
            "AND durum IN ('queued', 'retry') LIMIT 1"
        ),
        pid_param(t=TEMIZLIK_IS_TURU),
    ).scalar_one_or_none()
    if bekleyen is not None:
        return None
    zaman = datetime.now(UTC) + timedelta(seconds=gecikme_s) if gecikme_s > 0 else None
    return jobq.enqueue(conn, TEMIZLIK_IS_TURU, {}, run_after=zaman)


def is_kayitlarini_sil(engine: Engine, saklama: timedelta = IS_KAYDI_SAKLAMA) -> int:
    """Temizlik işinin bitmiş eski `job` kayıtları (kuyruk şişmesin)."""
    with engine.begin() as conn:
        return int(
            conn.execute(
                text(
                    "DELETE FROM job WHERE tur = :t AND project_id = :pid "
                    "AND durum IN ('done', 'failed', 'cancelled') "
                    "AND COALESCE(bitis, guncelleme) < now() - make_interval(secs => :sn)"
                ),
                pid_param(t=TEMIZLIK_IS_TURU, sn=saklama.total_seconds()),
            ).rowcount
            or 0
        )


@job_handler(TEMIZLIK_IS_TURU, max_deneme=1, zaman_asimi_s=300, periyodik=True)
def temizlik(_ctx: JobContext) -> dict[str, Any]:
    engine = get_engine()
    try:
        with Session(engine) as session, session.begin():
            sonuc = temizle(session)
        sonuc["is_kaydi"] = is_kayitlarini_sil(engine)
        if any(
            sonuc[k]
            for k in (
                "sohbet",
                "mesaj",
                "cevap_isi",
                "yardim_isi",
                "oneri_geri_bildirim",
                "guvenlik_olay",
            )
        ):
            log.info(
                "asistan saklama temizliği (%d gün): %d sohbet, %d mesaj, %d cevap işi, "
                "%d elle case yardım işi, %d öneri geri bildirimi, %d güvenlik olayı",
                sonuc["saklama_gun"],
                sonuc["sohbet"],
                sonuc["mesaj"],
                sonuc["cevap_isi"],
                sonuc["yardim_isi"],
                sonuc["oneri_geri_bildirim"],
                sonuc["guvenlik_olay"],
            )
        return sonuc
    finally:
        # Zincir kopmasın: hata olsa da bir sonraki temizlik planlanır.
        with engine.begin() as conn:
            planla(conn, gecikme_s=aralik_s())
