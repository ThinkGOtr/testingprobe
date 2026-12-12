"""Jira accountId → görünen ad: kalıcı önbellek (`jira_kisi_adi`, canlı duman 4 T-2/T-3).

Yalnız gösterim (Ayarlar'daki PO onaycıları, gereksinim ayrıntısındaki PO onaylayanı); yetki
kararında ASLA kullanılmaz.

Kök neden: Jira OAuth (3LO) kipinde bağlantı token'ı yalnız yazma kimliği taşıyan süreçte
(core-worker, `TP_BAGLANTI_TOKENI=1`) alınabilir; core-api'deki canlı çözücü (`GET /user`) her
zaman `JiraConfigError` ile düşer ve ekran "Bilinmeyen Jira kullanıcısı" gösterirdi. Bu yüzden
adları worker PO turunda (`run_po_poll`; worker açılışında da bir kez koşar) çözer ve tabloya
yazar; API (`ayarlar.api.kisi_adlari`) önce buradan okur.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

log = logging.getLogger("tp_core.features.ayarlar")

TAZELIK_S = 24 * 3600  # çözülen ad bu süreden eskiyse yeniden sorulur (ad değişikliği)
TUR_SINIRI = 20  # bir PO turunda Jira'ya en çok bu kadar `GET /user`


def hesap_kimligi_mi(k: str) -> bool:
    from tp_core.features.requirements.serialize import JIRA_HESAP_KIMLIGI

    return bool(JIRA_HESAP_KIMLIGI.match(k))


def kayitli_adlar(s: Session, pid: str, kimlikler: Iterable[str]) -> dict[str, str]:
    """Tablodaki adlar (yalnız bulunanlar)."""
    ids = sorted({k for k in kimlikler if k})
    if not ids:
        return {}
    satirlar = s.execute(
        text(
            "SELECT account_id, gorunen_ad FROM jira_kisi_adi "
            "WHERE project_id = :pid AND account_id = ANY(:ids)"
        ),
        {"pid": pid, "ids": ids},
    )
    return {str(a): str(ad) for a, ad in satirlar if ad}


def hedef_kimlikler(s: Session, pid: str, yapilandirilan: Iterable[str]) -> list[str]:
    """Adı gösterilecek hesaplar: yapılandırılmış PO onaycıları + Jira etiketiyle onay vermiş
    olanlar (`requirement.po_onaylayan`). Yalnız accountId biçimi (e-posta/sim kullanıcısı
    değil)."""
    onaylayanlar = s.execute(
        text(
            "SELECT DISTINCT po_onaylayan FROM requirement "
            "WHERE project_id = :pid AND po_onaylayan IS NOT NULL"
        ),
        {"pid": pid},
    ).scalars()
    adaylar = {str(k).strip() for k in (*yapilandirilan, *onaylayanlar) if k}
    return sorted(k for k in adaylar if hesap_kimligi_mi(k))


def _taze_olanlar(s: Session, pid: str) -> set[str]:
    return set(
        s.execute(
            text(
                "SELECT account_id FROM jira_kisi_adi WHERE project_id = :pid "
                "AND guncelleme > now() - make_interval(secs => :sure)"
            ),
            {"pid": pid, "sure": TAZELIK_S},
        ).scalars()
    )


def tazele(
    session_scope: Callable[[], Any],
    pid: str,
    jira_al: Callable[[], Any],
    yapilandirilan: Iterable[str],
) -> dict[str, int]:
    """Eksik/bayat adları Jira'dan çözer ve yazar (worker). Jira'ya ulaşılamazsa tur kesilir
    (sonraki PO turunda yeniden denenir). Jira'da bulunmayan hesabın satırı silinir."""
    with session_scope() as s:
        hedefler = hedef_kimlikler(s, pid, yapilandirilan)
        taze = _taze_olanlar(s, pid) if hedefler else set()
    eksik = [k for k in hedefler if k not in taze][:TUR_SINIRI]
    sonuc = {"cozulen": 0, "bulunamayan": 0, "hata": 0}
    if not eksik:
        return sonuc
    jira = jira_al()
    for k in eksik:
        try:
            ad = jira.kullanici_adi(k)
        except Exception as exc:  # ağ/yetki: kalanlar bu turda denenmez
            log.warning("Jira görünen ad çözülemedi (pid=%s): %s", pid, type(exc).__name__)
            sonuc["hata"] += 1
            break
        with session_scope() as s:
            if ad:
                s.execute(
                    text(
                        "INSERT INTO jira_kisi_adi (project_id, account_id, gorunen_ad) "
                        "VALUES (:pid, :k, :ad) ON CONFLICT (project_id, account_id) "
                        "DO UPDATE SET gorunen_ad = EXCLUDED.gorunen_ad, guncelleme = now()"
                    ),
                    {"pid": pid, "k": k, "ad": str(ad)[:255]},
                )
                sonuc["cozulen"] += 1
            else:
                s.execute(
                    text("DELETE FROM jira_kisi_adi WHERE project_id = :pid AND account_id = :k"),
                    {"pid": pid, "k": k},
                )
                sonuc["bulunamayan"] += 1
    return sonuc
