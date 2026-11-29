"""AP'nin TP Asistanı'nı çağırma işi (tp-ap-assistant-v1; v4.1 §5.4a, S12, §11.2-4/5).

Akış (`olustur`):
1. İdempotensi `(project_id, run_id, case_id)` → `ap_asistan_isi` (aynı anahtar: mevcut iş,
   `duplicate=true`).
2. Gizli sistem sahibi (`sistem.ap-test`; girişi kapalı, listelerde görünmez) için gizli sohbet
   (`asistan_sohbet.gizli=true`); geçmiş mesajlar + son kullanıcı sorusu + `pending` asistan
   mesajı, hepsi `tetik='ap'`.
3. `assistant.answer` işi (`yuk.tetik='ap'`): akış sabit `ap_test` rolüyle (yalnız okuma
   araçları), AP bütçe kovasıyla (`ai_call.ek.tetik='ap'`, proje günlük $5, kullanıcı hakkından
   düşmez) ve derin yükseltme kapalı cevaplar. Etkileşim kaydı gönderilmez (synthetic).
4. Denetim zinciri: `asistan.ap_cagrisi{run_id, initiated_by, purpose, rol: ap_test}`; aktör
   `ap:<run_id>`. `initiated_by` YALNIZ audit içindir, yetki kararına girmez.

Durum (`durum`): mesajdan türetilir. Çıktı AP yükü maskelemesiyle (`etkilesim.maskele`; sınırlı
sır temizliği + PII yer tutucuları) döner — AP geri açılmış metin görmez. `tool_trace_summary`
gövdesizdir ve yalnız `ap_test` araçlarını içerir; başka araç görülürse iz atılır ve iş
`internal` hatasıyla döner (sözleşme ihlali, AP skorlamaz).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import text
from sqlalchemy.orm import Session

from tp_core.audit import audit_on_commit
from tp_core.features.assistant import budget, etkilesim, sonislem
from tp_core.proje import mevcut_pid, pid_param
from tp_core.vendor.ap_contracts.tp_assistant import (
    AP_TEST_ROLE,
    AssistantJobRequest,
    AssistantJobStatus,
    is_ap_test_tool,
)
from tp_core.workflow import jobs

log = logging.getLogger(__name__)

AP_KULLANICI: Final = "sistem.ap-test"
AP_KULLANICI_ID: Final = uuid.UUID("5a3c1e2f-0a7b-4d0e-9a1c-a00000000001")
AP_TETIK: Final = "ap"
HATA_ESLEME: Final = {
    "butce_asildi": "ap_budget_exhausted",
    "zaman_asimi": "timeout",
}


class ApIsHatasi(Exception):
    def __init__(self, durum: int, kod: str, detay: str, retry_after_s: int | None = None):
        super().__init__(detay)
        self.durum, self.kod, self.detay, self.retry_after_s = durum, kod, detay, retry_after_s


def sistem_kullanicisi(session: Session) -> uuid.UUID:
    """Gizli sahip hesabı (idempotent). Parola hash'i geçersiz (`!`): yerel giriş açılmaz."""
    session.execute(
        text(
            "INSERT INTO app_user (id, kullanici_adi, rol, parola_hash, ad_soyad) "
            "VALUES (:i, :a, 'viewer', '!', 'Agent Probe testi') "
            "ON CONFLICT (kullanici_adi) DO NOTHING"
        ),
        {"i": AP_KULLANICI_ID, "a": AP_KULLANICI},
    )
    return session.execute(
        text("SELECT id FROM app_user WHERE kullanici_adi = :a"), {"a": AP_KULLANICI}
    ).scalar_one()


def _gece_yarisina_s() -> int:
    simdi = datetime.now(UTC)
    yarin = (simdi + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(60, int((yarin - simdi).total_seconds()))


def _hizmet_kontrol(session: Session) -> None:
    from tp_core.features.assistant.api import hizmet_nedeni
    from tp_core.models.asistan import AsistanDurum

    d = session.get(AsistanDurum, mevcut_pid())
    simdi = session.execute(text("SELECT now()")).scalar_one()
    if hizmet_nedeni(d, simdi) is not None or d is None or not d.model_hazir:
        raise ApIsHatasi(503, "asistan_kapali", "TP asistanı şu an yanıt veremiyor")


def _kapasite_kontrol(session: Session) -> None:
    conn = session.connection()
    if budget.ap_proje_gunluk_usd(conn) >= budget.AP_PROJE_GUNLUK_USD:
        raise ApIsHatasi(429, "ap_budget_exhausted", "AP günlük bütçesi doldu", _gece_yarisina_s())
    budget.global_kilit(conn)
    if (
        budget.ap_bekleyen(conn) >= budget.ap_global_pay()
        or budget.global_bekleyen(conn) >= budget.global_sinir()
    ):
        raise ApIsHatasi(429, "rate_limited", "Asistan şu an meşgul", 30)


def _baglam(istek: AssistantJobRequest) -> dict[str, Any] | None:
    from tp_core.features.assistant.schemas import baglam_dogrula

    if istek.baglam is None:
        return None
    ham = {k: v for k, v in istek.baglam.model_dump().items() if v and k != "varlik"}
    try:
        return baglam_dogrula(ham)
    except ValueError:
        return None


def mevcut(session: Session, istek: AssistantJobRequest) -> uuid.UUID | None:
    return session.execute(
        text(
            "SELECT id FROM ap_asistan_isi WHERE project_id = :pid AND run_id = :r AND case_id = :c"
        ),
        pid_param(r=istek.run_id, c=istek.case_id or ""),
    ).scalar()


def olustur(session: Session, istek: AssistantJobRequest) -> tuple[uuid.UUID, bool]:
    """(job_id, duplicate). Çağıranın işleminde yazar."""
    from tp_core.features.assistant.budget import ASISTAN_IS_TURU, IS_ZAMAN_ASIMI_S
    from tp_core.models.asistan import AsistanMesaj, AsistanSohbet

    var = mevcut(session, istek)
    if var is not None:
        return var, True
    _hizmet_kontrol(session)
    _kapasite_kontrol(session)
    sahip = sistem_kullanicisi(session)
    simdi = datetime.now(UTC)
    sohbet = AsistanSohbet(
        id=uuid.uuid4(),
        kullanici_id=sahip,
        baslik=f"AP {istek.run_id}"[:60],
        gizli=True,
        oneri_kural_id=istek.oneri_kural_id if istek.kip == "oneri" else None,
    )
    session.add(sohbet)
    session.flush()
    baglam = _baglam(istek)
    mesajlar: list[AsistanMesaj] = []
    sira = 1
    for m in istek.messages[:-1]:
        if m.role == "user":
            mesajlar.append(
                AsistanMesaj(
                    id=uuid.uuid4(),
                    sohbet_id=sohbet.id,
                    kullanici_id=sahip,
                    sira=sira,
                    rol="user",
                    icerik=m.text,
                    durum="done",
                    kip=istek.kip,
                    tetik=AP_TETIK,
                    tamamlanma=simdi,
                )
            )
        else:
            cevap = sonislem.bos_cevap()
            cevap["cevap_bloklari"] = [{"tur": "paragraf", "metin": m.text, "maddeler": []}]
            mesajlar.append(
                AsistanMesaj(
                    id=uuid.uuid4(),
                    sohbet_id=sohbet.id,
                    kullanici_id=sahip,
                    sira=sira,
                    rol="assistant",
                    icerik=None,
                    cevap=cevap,
                    durum="done",
                    kaynak="model",
                    amac="assistant",
                    kip=istek.kip,
                    tetik=AP_TETIK,
                    tamamlanma=simdi,
                )
            )
        sira += 1
    soru = istek.messages[-1].text
    mesajlar.append(
        AsistanMesaj(
            id=uuid.uuid4(),
            sohbet_id=sohbet.id,
            kullanici_id=sahip,
            sira=sira,
            rol="user",
            icerik=soru,
            baglam=baglam,
            durum="done",
            kip=istek.kip,
            tetik=AP_TETIK,
            tamamlanma=simdi,
        )
    )
    cevap_m = AsistanMesaj(
        id=uuid.uuid4(),
        sohbet_id=sohbet.id,
        kullanici_id=sahip,
        sira=sira + 1,
        rol="assistant",
        icerik=soru,
        baglam=baglam,
        durum="pending",
        kip=istek.kip,
        amac="assistant",
        tetik=AP_TETIK,
    )
    mesajlar.append(cevap_m)
    session.add_all(mesajlar)
    session.flush()
    is_id = uuid.uuid4()
    job = jobs.enqueue(
        session.connection(),
        ASISTAN_IS_TURU,
        {
            "mesaj_id": str(cevap_m.id),
            "kullanici_id": str(sahip),
            "tetik": AP_TETIK,
            "ap_isi_id": str(is_id),
        },
        idempotency_key=f"{ASISTAN_IS_TURU}:{cevap_m.id}",
        max_deneme=1,
        zaman_asimi_s=IS_ZAMAN_ASIMI_S,
    )
    cevap_m.job_id = job
    session.execute(
        text(
            "INSERT INTO ap_asistan_isi (id, project_id, run_id, case_id, purpose, initiated_by, "
            "durum, mesaj_id, job_id, istek) VALUES (:i, :pid, :r, :c, :p, :u, 'queued', :m, :j, "
            "CAST(:ist AS jsonb))"
        ),
        pid_param(
            i=is_id,
            r=istek.run_id,
            c=istek.case_id or "",
            p=istek.purpose,
            u=istek.initiated_by,
            m=cevap_m.id,
            j=job,
            ist=istek.model_dump_json(
                include={"purpose", "kip", "oneri_kural_id", "derin", "locale"}
            ),
        ),
    )
    audit_on_commit(
        session,
        f"ap:{istek.run_id}",
        "asistan.ap_cagrisi",
        f"ap_asistan_isi:{is_id}",
        {
            "run_id": istek.run_id,
            "initiated_by": istek.initiated_by,
            "purpose": istek.purpose,
            "rol": AP_TEST_ROLE,
            "synthetic": True,
        },
    )
    return is_id, False


_DURUM: Final = {
    "pending": "queued",
    "running": "running",
    "done": "done",
    "error": "error",
    "iptal": "error",
}


def durum(session: Session, job_id: uuid.UUID) -> AssistantJobStatus | None:
    """İşin durumu (başka projenin işi → None)."""
    from tp_core.features.assistant import denetim, surum

    r = (
        session.execute(
            text(
                "SELECT i.id, i.mesaj_id, m.durum, m.hata_kodu, m.cevap, m.kaynak, m.amac, "
                "m.maliyet_usd, m.sure_ms, m.ai_call_id FROM ap_asistan_isi i "
                "LEFT JOIN asistan_mesaj m ON m.id = i.mesaj_id AND m.project_id = i.project_id "
                "WHERE i.project_id = :pid AND i.id = :i"
            ),
            pid_param(i=job_id),
        )
        .mappings()
        .first()
    )
    if r is None:
        return None
    d = _DURUM.get(r["durum"] or "pending", "queued")
    jid = r["id"].hex
    if d in ("queued", "running"):
        return AssistantJobStatus(job_id=jid, durum=d)
    if d == "error":
        kod = HATA_ESLEME.get(r["hata_kodu"] or "", "internal")
        return AssistantJobStatus(job_id=jid, durum="error", error=kod)
    conn = session.connection()
    cevap = r["cevap"] if isinstance(r["cevap"], dict) else {}
    iz = etkilesim.arac_izi(conn, r["ai_call_id"])
    if any(not is_ap_test_tool(t["arac"]) for t in iz):
        log.error("ap_test sözleşme ihlali: izde yasak araç (iş %s)", jid)
        return AssistantJobStatus(job_id=jid, durum="error", error="internal")
    oturum = etkilesim._oturum()
    karar, _ = etkilesim.tp_karari(conn, r["mesaj_id"])
    maliyet = float(r["maliyet_usd"]) if r["maliyet_usd"] is not None else None
    return AssistantJobStatus(
        job_id=jid,
        durum="done",
        output_masked=etkilesim.maskele(
            oturum, denetim.gosterilen_metin(cevap), etkilesim._bilinen_sirlar()
        ),
        deployment_version=surum.dagitim_surumu(conn),
        tool_trace_summary=iz or None,
        tp_decision=karar,
        kaynak=etkilesim.KAYNAK_ESLEME.get(r["kaynak"] or "", "canli"),
        model=cevap.get("model") if isinstance(cevap.get("model"), str) else None,
        derin=r["amac"] == "assistant_deep",
        maliyet_usd=min(maliyet, 100.0) if maliyet is not None else None,
        latency_ms=r["sure_ms"],
    )
