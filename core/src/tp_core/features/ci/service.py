"""Yerel CI ve koşu sonuçları (TEKNIK-TASARIM §8.5, §8.11; MIMARI-SOZLESME §5). AI yok (II).

Akış:

1. `enqueue_ci(session, sha, trigger, pr_number)` → `run` satırı (`queued`) + `ci.run` işi
   (idempotency `ci.run:<run_id>`) + `ci.status` olayı + denetim kaydı. Aynı commit/tetik/PR için
   kuyrukta ya da koşmakta olan bir koşu varsa yeni koşu açılmaz (o koşunun kimliği döner).
   `anahtar` verilirse (`ci_tetik.anahtar` UNIQUE) aynı anahtarla ikinci koşu asla açılmaz
   (gece zamanlayıcısı: `nightly:<tarih>`).
2. `ci.run` işi:
   - **local** (`TP_FORGE=local`): toolchain-worker `POST /check` (tüm testler, `retries=1`,
     `repeat_each=1` — CI ile aynı). `/check` `checks/<sha>.json`'u (LocalForge merge kapısının
     okuduğu `local-ci` kontrolü) kendisi yazar; çekirdek bu dosyayı yazmaz, yalnızca okuyup
     koşu kaydına tutarlılığını işler (core-worker artefakt volume'ünü salt okur).
     JUnit XML + JSON rapor `test_result` (+ `test_result_ek`) satırlarına yazılır.
   - **github**: dispatch gerekiyorsa (deploy → `repository_dispatch` `deploy`; gece (zamanlanmış
     ya da elle) → `workflow_dispatch` `tetik=nightly`) idempotent gönderilir (`external_ref`),
     sonra `ci.github_poll` işi workflow koşusunu bulana ve bitene kadar kendini yeniden planlar;
     `test-local-results` artefaktındaki junit.xml/results.json aynı ayrıştırıcıdan geçer,
     `sauce-results` içindeki Sauce job linkleri koşuya yazılır.
3. Gece: `ci.nightly` işi (idempotency `ci.nightly:<tarih>`) `TP_CI_NIGHTLY_SAAT`'te
   (varsayılan 02:00 Europe/Istanbul) koşar, `_enqueue(..., anahtar="nightly:<tarih>")` çağırır ve
   ertesi günü planlar. Worker açılışında plan yoksa eklenir. GitHub kipinde gece koşusunu çekirdek
   kendisi `workflow_dispatch` (`tetik=nightly`, `istek_id=<run_id>`) ile başlatır; GitHub'ın
   `schedule` cron'u beklenmez (saatlerce gecikiyordu) ve web iş akışlarında (`ci.yml`,
   `web-java.yml`) `schedule:` yoktur (çift koşu olmasın). Koşu GitHub koşusuna yalnız koşu adındaki
   `[<istek_id>]` ile bağlanır (`_aday_sec`).
"""

from __future__ import annotations

import logging
import os
import re
import time as _time
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, time, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Final

from sqlalchemy import func, or_, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from tp_core.api.errors import ProjeAyariEksik
from tp_core.audit import audit_on_commit
from tp_core.events import publish_tx
from tp_core.features.ci import dil as dilmod
from tp_core.features.ci import github_artifacts, services
from tp_core.features.ci.clients import (
    RESULTS_ARTIFACT,
    SAUCE_ARTIFACT,
    GitHubCiError,
    ToolchainError,
    _zip_dosyalari,
    parse_gh_time,
    surefire_dosyalari,
)
from tp_core.features.ci.parse import (
    ARIA_DOSYA_KALIPLARI,
    ERROR_CONTEXT_AD,
    ArtefaktEkleri,
    Ayristirma,
    KosuDizini,
    RaporHatasi,
    TestSatiri,
    aria_dosyalari,
    dil_ayristirmasi,
    java_ayristirmasi,
    parse_files,
    parse_reports,
    sayilar,
    surefire_ayristir,
    temiz,
)
from tp_core.features.ci.projeler import toolchain_projesi
from tp_core.features.codegen import depo as depolar
from tp_core.features.codegen import platform as platformlar
from tp_core.models import (
    ExternalRef,
    Failure,
    Job,
    Requirement,
    Run,
    Script,
    ScriptTestCase,
    TestCase,
    TestResult,
)
from tp_core.models.ci_feature import CI_TETIK, CiTetik, RunAria, TestResultEk
from tp_core.proje import kurulu_projeler, mevcut_pid, pid_param
from tp_core.proje import ortam as ortamlar
from tp_core.proje.ayar import ayar
from tp_core.workflow import jobs as jobq

log = logging.getLogger(__name__)

JOB_RUN = "ci.run"
JOB_GITHUB_POLL = "ci.github_poll"
JOB_NIGHTLY = "ci.nightly"

CI_RETRIES = 1
CI_REPEAT_EACH = 1
AKTIF = ("queued", "running")
BITMIS = ("passed", "failed", "error")
TOOLCHAIN_ADIMLAR = ("deps", "tsc", "eslint", "ast_guard", "run")
# Java (Appium + TestNG, 009 §2.3) yolunun adımları: toolchain `worker/java.py` `STEPS` ile aynı.
TOOLCHAIN_ADIMLAR_JAVA = ("app", "deps", "guard", "compile", "run")
ISTANBUL_SABIT = timezone(timedelta(hours=3), "+03")
RUN_DIR_RE = re.compile(r"^runs/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")
SAUCE_URL_RE = re.compile(r"^https://[A-Za-z0-9.-]*saucelabs\.com/[^\s\"'<>]{1,300}$")

# Tetik → GitHub olay(lar)ı (ci.yml `on:`). Gece koşusunu çekirdek `workflow_dispatch` ile başlatır;
# `schedule` yalnız bu sürümden önce açılmış, dispatch'siz eski gece kayıtları içindir (`_olaylar`).
GITHUB_OLAY = {
    "pr": ("pull_request",),
    "push": ("push",),
    "nightly": ("schedule", "workflow_dispatch"),
    "deploy": ("repository_dispatch",),
    # Elle koşu (specs/012-rol-yetki: `run.trigger_manual`) ci.yml workflow_dispatch `tetik=manual`.
    "manual": ("workflow_dispatch",),
    # Elle Sauce Labs turu: kendi iş akışı (`SAUCE_IS_AKISI`) workflow_dispatch `tetik=sauce`.
    "sauce": ("workflow_dispatch",),
}
# Kullanıcının portaldan başlattığı tetikler (`POST /ci/trigger`); koşu `run.tetik`'ine aynen
# yazılır (`manual` deploy gibi main'in head'inde koşar).
ELLE_TETIKLER = ("deploy", "nightly", "manual", "sauce")
# Elle Sauce Labs turu (Koşular › "Sauce Labs turunu başlat"): demo deposunun ayrı iş akışı; web
# (Windows 11 · Chromium / Edge) + Android emülatör + iOS simülatör duman seti Sauce'ta. Push, gece
# ve deploy koşuları Sauce'u kullanmaz (deneme hesabı dakikası). Sonuç `sauce` işinin
# `sauce-results` artefaktında (sauce.json + junit.xml + ci-meta.json).
SAUCE_TETIK = "sauce"
SAUCE_IS_AKISI = "sauce-demo.yml"
SAUCE_CHECK = "sauce"
SAUCE_PLATFORMLARI = ("web", "android", "ios")
GITHUB_SONUC = {
    "success": "passed",
    "failure": "failed",
    "neutral": "passed",
    "skipped": "passed",
}


# `_enqueue(ortam=...)` verilmediğinde: bağlamdaki ortam, yoksa projenin varsayılan ortamı.
_ORTAM_SEC: Final = object()


def _kosu_ortami_sec(ortam: Any) -> ortamlar.Ortam | None:
    if ortam is not _ORTAM_SEC:
        return ortam  # type: ignore[no-any-return]
    return ortamlar.islem_ortami()


def kosu_ortami(run: Run) -> ortamlar.Ortam | None:
    """Koşunun kayıtlı test ortamı (0048; koşu anındaki ad/tür). Ortamsız → None."""
    if not run.ortam_eid:
        return None
    return ortamlar.Ortam(
        pid=run.project_id,
        eid=run.ortam_eid,
        ad=run.ortam_adi or run.ortam_eid,
        tur=run.ortam_turu or "test",
    )


class CiError(ValueError):
    """Geçersiz CI isteği (API 422)."""


# =============================================================================== yardımcılar


def _istanbul() -> Any:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Europe/Istanbul")
    except Exception:  # tzdata yoksa: Türkiye 2016'dan beri sabit UTC+3
        return ISTANBUL_SABIT


def _int_env(ad: str, varsayilan: int) -> int:
    """Kurulum (D) zaman aşımları: süreç ortamı."""
    try:
        return int(float((os.environ.get(ad) or "").strip() or varsayilan))
    except ValueError:
        return varsayilan


def _int_ayar(ad: str, varsayilan: int) -> int:
    """Proje/ürün (T/P) sayısal ayarı: bağlamdaki projenin config'i (`ayar()`)."""
    try:
        return int(float((ayar(ad) or "").strip() or varsayilan))
    except ValueError:
        return varsayilan


def _etkinlik(conn: Connection, run: Run, **ek: Any) -> None:
    publish_tx(
        conn,
        "ci.status",
        {
            "id": str(run.id),
            "run_id": str(run.id),
            "durum": run.sonuc,
            "tetik": run.tetik,
            "kaynak": run.kaynak,
            "commit": run.commit,
            "pr_no": run.pr_no,
            "script_id": str(run.script_id) if run.script_id else None,
            **ek,
        },
    )


def _kaynak() -> str:
    return "github" if services.mode() == "github" else "local"


def validate_sha(sha: str | None) -> str | None:
    if sha is None:
        return None
    if not isinstance(sha, str) or not REF_RE.fullmatch(sha) or ".." in sha:
        raise CiError(f"geçersiz commit: {sha!r}")
    return sha


# =============================================================================== kuyruğa alma


def enqueue_ci(
    session: Session,
    sha: str | None,
    trigger: str,
    pr_number: int | None = None,
    *,
    isteyen: str = "system",
    anahtar: str | None = None,
    ref: str | None = None,
    script_id: uuid.UUID | None = None,
    ortam: Any = _ORTAM_SEC,
) -> uuid.UUID:
    """CI koşusunu kuyruğa alır ve `run.id` döndürür (çağıranın işleminde; commit çağırana).

    `trigger`: `pr` | `push` | `nightly` | `deploy`. `sha` None ise iş `ref`'in (main) o anki
    head'ini çözer. Codegen şeridi PR açılınca/güncellenince `('pr', pr_number)`, merge sonrası
    `('push')` ile çağırır.

    **Platform (009 §2.9):** koşunun platformu `script_id`'nin `script.platform`'udur (script yoksa
    `web`) ve `run.ortam.platform`'a yazılır. Uygulama platformunda (`android|ios|windows`) yerel
    iş toolchain `/check`'e `lang=java` + `platform` gönderir: tam kapsamlı Java koşusu merge
    kapısının okuduğu `local-ci-<platform>` kaydını yazar; GitHub kipinde platformun iş akışı
    (`mobil-android.yml` …) izlenir.

    **Dil (011 §2.8, K-T1/K-T2):** koşunun dili `script.dil`'dir ve `run.ortam.dil`'e yazılır.
    Web + Java script'inde yerel iş `/check`'e `lang=java` + `platform=web` gönderir, kayıt
    `local-ci-web-java`'dır (`platform.check_adi`); GitHub kipinde `web-java.yml` izlenir.
    Script'siz koşuda dil işte çözülür (`_dilleri_dagit`): PR'da değişen web test köklerine göre
    (`e2e/` → ts, `e2e-java/` → java; ikisi de değiştiyse iki koşu), paket koşusunda (push |
    nightly | deploy) repoda web testi bulunan her tam hat dili ayrı koşuda koşar. Script'li push
    da paket koşusudur: ana koşu script'in dilinde, repodaki diğer diller kardeş koşuda.

    **Depo (platform-depo 0046):** koşunun deposu script'in kayıtlı deposudur (`script.depo`;
    script yoksa platformun güncel deposu) ve `run.ortam.depo`'ya yazılır (`''` = varsayılan
    depo). Forge/Actions çağrıları bu depoyla yapılır; PR numarası yalnız (depo, numara) ile
    tekildir. `ref` verilmezse deponun ana dalı (varsayılan depoda `main`).

    **Test ortamı (0048):** `ortam` verilmezse bağlamdaki ortam, yoksa projenin varsayılan Home
    ortamı (yoksa ortamsız: proje ayarları). Koşu kaydına `ortam_eid/adi/turu` yazılır; yerel
    koşuda toolchain bloğu o ortamın adres/hesaplarıyla gider (`run_job`).
    """
    return _enqueue(
        session,
        sha,
        trigger,
        pr_number,
        isteyen=isteyen,
        anahtar=anahtar,
        ref=ref,
        script_id=script_id,
        ortam=ortam,
    )["run_id"]


def _enqueue(
    session: Session,
    sha: str | None,
    trigger: str,
    pr_number: int | None = None,
    *,
    isteyen: str = "system",
    anahtar: str | None = None,
    ref: str | None = None,
    script_id: uuid.UUID | None = None,
    dispatch: bool = False,
    dil: str | None = None,
    platform: str | None = None,
    depo: str | None = None,
    ortam: Any = _ORTAM_SEC,
) -> dict[str, Any]:
    """`dil`: yalnızca script'siz koşuda anlamlıdır (paket koşusunun kardeş dili); script varsa
    dil script'ten gelir. `platform` / `depo`: yalnızca script'siz koşuda (platform deposunun
    gece koşusu, kardeş koşu); script varsa ikisi de script'ten gelir."""
    if trigger not in CI_TETIK:
        raise CiError(f"geçersiz tetik: {trigger!r} (pr | push | nightly | deploy)")
    if trigger == "pr" and pr_number is None:
        raise CiError("pr tetiği için pr_number gerekli")
    sha = validate_sha(sha)
    test_ortami = _kosu_ortami_sec(ortam)
    platform, depo = _kosu_hedefi(session, script_id, platform, depo)
    ref = ref or depolar.ana_dal(platform, depo)
    if not REF_RE.fullmatch(ref) or ".." in ref:
        raise CiError(f"geçersiz ref: {ref!r}")
    kaynak = _kaynak()
    conn = session.connection()
    if anahtar is not None and depo:
        # 0046: platform deposunun tetik anahtarı varsayılan deponunkiyle çakışmaz.
        anahtar = f"{anahtar}@{depo}"
    if anahtar is not None and test_ortami is not None and not anahtar.startswith("nightly:"):
        # 0048: aynı anahtarlı (elle) koşu başka ortamda ayrı koşudur. Gece anahtarı günlük
        # tektir (yalnız varsayılan ortamda koşar).
        anahtar = f"{anahtar}#{test_ortami.eid}"
    if anahtar is not None:
        jobq.idempotency_lock(conn, f"ci_tetik:{anahtar}")
        mevcut = session.scalar(select(CiTetik).where(CiTetik.anahtar == anahtar))
        if mevcut is not None:
            return {"run_id": mevcut.run_id, "job_id": None, "yeni": False}
    dil = _istenen_dil(session, script_id, platform, trigger, dil)
    # Aynı commit/tetik/PR/platform için etkin koşu varsa ikinci koşu açılmaz (merge sonrası main'de
    # web ve android koşuları ayrı kontrollerdir: biri ötekinin yerine geçmez). Web'de dil de
    # ayırır (011): aynı commit'in TS ve Java koşuları birbirini yutmaz. Web + TS anahtarı ve
    # sorgusu değişmez; dili henüz çözülmemiş istek (dil None) etkin ana koşuya uyar.
    kilit = (
        f"ci_aktif:{trigger}:{kaynak}:{sha or ref}:{pr_number}"
        + (f"@{depo}" if depo else "")
        + (f"#{test_ortami.eid}" if test_ortami is not None else "")
    )
    web_java = dilmod.web_java_mi(platform, dil)
    jobq.idempotency_lock(
        conn,
        f"{kilit}:java"
        if web_java
        else kilit
        if platform == platformlar.WEB
        else f"{kilit}:{platform}",
    )
    q = select(Run).where(
        Run.tetik == trigger,
        Run.kaynak == kaynak,
        Run.sonuc.in_(AKTIF),
        Run.pr_no.is_(None) if pr_number is None else Run.pr_no == pr_number,
        func.coalesce(Run.ortam["platform"].astext, platformlar.WEB) == platform,
        # 0046: PR numarası ve ref depo içinde anlamlı; başka deponun koşusu bunu yutmaz.
        func.coalesce(Run.ortam["depo"].astext, "") == depo,
        # 0048: başka ortamın koşusu bunu yutmaz (aynı commit Staging'de ve Test'te ayrı koşar).
        Run.ortam_eid.is_(None) if test_ortami is None else Run.ortam_eid == test_ortami.eid,
    )
    if platform == platformlar.WEB and dil is not None:
        q = q.where(func.coalesce(Run.ortam["dil"].astext, platformlar.TS) == dil)
    elif platform == platformlar.WEB:
        # Dili çözülmemiş istek yalnız ana koşuya uyar; süren bir kardeş (Java) koşu yeni
        # paket koşusunu engellemez. Script'siz PR isteği script'li PR koşusuna uymaz (onun dili
        # script'indir; script'siz PR'ın dilleri değişen yollardan çözülür).
        q = q.where(Run.ortam["kardes_kosu"].astext.is_(None))
        if trigger == "pr":
            q = q.where(Run.script_id.is_(None))
    q = q.where(Run.commit == sha) if sha else q.where(Run.ortam["ref"].astext == ref)
    aktif = session.scalars(q.order_by(Run.olusturma.desc()).limit(1)).first()
    # İşi bitmiş (worker öldü, son deneme beklenmedik hatayla düştü) ama `queued/running`'de
    # kalmış koşu yeni tetiği sonsuza dek engellemesin: önce `error` ile kapatılır.
    if aktif is not None and anahtar is None and recover_stuck_run(session, aktif):
        aktif = None
    if (
        aktif is not None
        and anahtar is None
        and dispatch
        and kaynak == "github"
        and not (aktif.ortam or {}).get("dispatch")
    ):
        # Dispatch'siz (eski sürümden kalma, GitHub cron'unu bekleyen) gece koşusu varken elle
        # tetik geldi: aynı kayıt tetiklemeye yükseltilir (yeni koşu açılmaz, istek GitHub'a gider).
        aktif.ortam = {**(aktif.ortam or {}), "dispatch": trigger, "isteyen": isteyen}
        session.flush()
        # Yoklama işi her turda `_dispatch` çağırır: hemen bir tur kuyruğa alınır.
        job_id = jobq.enqueue(
            conn,
            JOB_GITHUB_POLL,
            {"run_id": str(aktif.id), "tur": 0},
            idempotency_key=f"ci.github_poll:{aktif.id}:dispatch",
        )
        audit_on_commit(
            session,
            isteyen,
            "ci.dispatch_requested",
            f"run:{aktif.id}",
            {"tetik": trigger, "kaynak": kaynak, "job_id": str(job_id)},
        )
        return {"run_id": aktif.id, "job_id": job_id, "yeni": True}
    if aktif is not None and anahtar is None:
        return {"run_id": aktif.id, "job_id": None, "yeni": False}

    run = Run(
        id=uuid.uuid4(),
        script_id=script_id,
        pr_no=pr_number,
        commit=sha,
        kaynak=kaynak,
        tetik=trigger,
        sonuc="queued",
        ortam={
            "retries": CI_RETRIES,
            "repeat_each": CI_REPEAT_EACH,
            "isteyen": isteyen,
            "ref": None if sha else ref,
            "break_campaign": False,
            "dispatch": trigger if (dispatch and kaynak == "github") else None,
            # 009 §2.9: `script.platform` (web | android | ios | windows).
            "platform": platform,
            # 0046: koşunun deposu (`''` = varsayılan; ayrı platform deposunda `sahip/ad`).
            "depo": depo,
            # 011 §2.8: koşunun dili (ts | java). None: script'siz web koşusu — iş dilleri
            # çözünce yazar (`_dilleri_dagit`).
            **({"dil": dil} if dil is not None else {}),
        },
        artefaktlar={},
        ortam_eid=test_ortami.eid if test_ortami else None,
        ortam_adi=test_ortami.ad if test_ortami else None,
        ortam_turu=test_ortami.tur if test_ortami else None,
    )
    session.add(run)
    session.flush()
    session.add(
        CiTetik(
            anahtar=anahtar or f"{trigger}:{run.id}",
            tetik=trigger,
            kaynak=kaynak,
            run_id=run.id,
            ref=None if sha else ref,
            commit=sha,
            pr_no=pr_number,
            isteyen=isteyen,
        )
    )
    session.flush()
    job_id = jobq.enqueue(
        conn, JOB_RUN, {"run_id": str(run.id)}, idempotency_key=f"ci.run:{run.id}"
    )
    _etkinlik(conn, run)
    audit_on_commit(
        session,
        isteyen,
        "ci.queued",
        f"run:{run.id}",
        {
            "tetik": trigger,
            "kaynak": kaynak,
            "commit": sha,
            "ref": None if sha else ref,
            "pr_no": pr_number,
            "anahtar": anahtar,
            "job_id": str(job_id),
            "platform": platform,
            "depo": depo,
            "dil": dil,
            **({"test_ortami": test_ortami.ozet()} if test_ortami else {}),
        },
    )
    return {"run_id": run.id, "job_id": job_id, "yeni": True}


def _kosu_hedefi(
    session: Session,
    script_id: uuid.UUID | None,
    platform: str | None,
    depo: str | None,
) -> tuple[str, str]:
    """Yeni koşunun (platform, depo)'su. Script'li: script'in platformu ve KAYITLI deposu.
    Script'siz: verilen platform (bilinmeyen/None → web) ve verilen depo (yoksa platformun
    güncel deposu)."""
    if script_id is not None:
        p = script_platformu(session, script_id)
        sc = session.get(Script, script_id)
        return p, depolar.normalize(sc.depo if sc is not None else "")
    p = platform if platform in platformlar.UYGULAMA_PLATFORMLARI else platformlar.WEB
    if depo is not None:
        return p, depolar.normalize(depo)
    return p, depolar.depo_anahtari(p)


def kosu_deposu(run: Run) -> str:
    """`run.ortam.depo` (eski kayıtlarda yok → `''` = varsayılan depo)."""
    deger = (run.ortam or {}).get("depo")
    return depolar.normalize(deger) if isinstance(deger, str) else ""


def kosu_forge(run: Run) -> Any:
    """Koşunun deposunun forge'u (`run.ortam.depo`)."""
    return services.forge(kosu_deposu(run), kosu_platformu(run))


def kosu_github(run: Run) -> Any:
    """Koşunun deposunun GitHub Actions istemcisi (`run.ortam.depo`)."""
    return services.github(kosu_deposu(run), kosu_platformu(run))


def script_platformu(session: Session, script_id: uuid.UUID | None) -> str:
    """Koşunun platformu: script'in `platform`'u; script yoksa ya da bilinmeyen değerse `web`."""
    if script_id is None:
        return platformlar.WEB
    sc = session.get(Script, script_id)
    deger = getattr(sc, "platform", None) if sc is not None else None
    return deger if deger in platformlar.UYGULAMA_PLATFORMLARI else platformlar.WEB


def kosu_platformu(run: Run) -> str:
    """`run.ortam.platform` (eski kayıtlarda yok → `web`)."""
    deger = (run.ortam or {}).get("platform")
    return deger if deger in platformlar.UYGULAMA_PLATFORMLARI else platformlar.WEB


def script_dili(session: Session, script_id: uuid.UUID | None) -> str | None:
    """Script'in üretim dili (`script.dil`; boşsa platformun varsayılanı); script yoksa None."""
    sc = session.get(Script, script_id) if script_id is not None else None
    return dilmod.script_dili(sc) if sc is not None else None


def kosu_dili(run: Run) -> str:
    """Koşunun dili (011): `run.ortam.dil` → `run.ortam.lang` → platformun varsayılanı
    (`web → ts`, uygulama → `java`; eski kayıtlar)."""
    return dilmod.kosu_dili(run)


def java_kosusu_mu(run: Run) -> bool:
    """Rapor/artefakt biçimi sorusu (Surefire, Java adımları): koşunun dili Java mı? Uygulama
    koşusu her zaman Java'dır; web koşusu `ortam.dil=java` ise."""
    return (
        kosu_platformu(run) in platformlar.UYGULAMA_PLATFORMLARI
        or kosu_dili(run) == platformlar.JAVA
    )


def _istenen_dil(
    session: Session, script_id: uuid.UUID | None, platform: str, trigger: str, dil: str | None
) -> str | None:
    """Yeni koşunun dili. Uygulama → `java`. Web: script'in dili; script'siz koşu verilen `dil`
    (kardeş koşu) ya da None (işte çözülür: PR'da değişen yollar, paket koşusunda repo)."""
    istenen = script_dili(session, script_id) if script_id is not None else dil
    if platform in platformlar.UYGULAMA_PLATFORMLARI:
        if istenen in (None, platformlar.JAVA, platformlar.TS):
            return platformlar.JAVA
        # 014: uygulamada yeni tam hat dili (ör. python); müşteri CI hattı TP'de koşmaz.
        if platformlar.tam_hat_mi(istenen, platform):
            return istenen
        raise CiError(f"'{istenen}' dili {platform} platformunda TP CI'ında koşmaz")
    if istenen is None:
        return None
    if istenen not in platformlar.TAM_HAT_DILLERI and not platformlar.tam_hat_mi(istenen, platform):
        # K3: doğrulanmamış diller (csharp | python) derlenmez/koşulmaz; PR'a ve CI'a giremez.
        raise CiError(f"'{istenen}' dili CI'da koşmaz (yalnızca ts | java tam hattır)")
    return istenen


def gh_is_akisi(run: Run) -> dict[str, str]:
    """GitHub kipinde koşunun iş akışı: web `ci.yml` (varsayılan, argüman verilmez → mevcut
    istemci çağrısı değişmez), uygulama `mobil-android.yml` | `mobil-ios.yml` |
    `masaustu-windows.yml` (PR'da `pull_request` ile kendiliğinden koşar; elle gece/deploy
    `workflow_dispatch` ile aynı dosyaya gider), web + Java `web-java.yml` (011 §2.8)."""
    from tp_core.integrations.forge import GITHUB_PLATFORM_WORKFLOWS, WEB_JAVA_WORKFLOW

    if run.tetik == SAUCE_TETIK:
        return {"workflow": SAUCE_IS_AKISI}
    p = kosu_platformu(run)
    if (ad := _yeni_dil_is_adi(run)) is not None:
        return {"workflow": f"{ad}.yml"}
    if p in platformlar.UYGULAMA_PLATFORMLARI:
        return {"workflow": GITHUB_PLATFORM_WORKFLOWS[p]}
    return {"workflow": WEB_JAVA_WORKFLOW} if kosu_dili(run) == platformlar.JAVA else {}


def _yeni_dil_is_adi(run: Run) -> str | None:
    """014: ts/java dışı dilin koşusunda (platform, dil) iş akışı/job adı (`web-python` …)."""
    d = kosu_dili(run)
    if d in (platformlar.TS, platformlar.JAVA):
        return None
    return platformlar.gh_check_adi(kosu_platformu(run), d)


def gh_sonuc_artefakti(run: Run) -> str:
    """Sonuç artefaktının adı: web `test-local-results`, uygulama ve web + Java `<job>-results`
    (.github/CI.md "Uygulama iş akışları"; web + Java'da `web-java-results`)."""
    from tp_core.integrations.forge import GITHUB_PLATFORM_CHECKS, WEB_JAVA_CHECK

    if run.tetik == SAUCE_TETIK:
        return SAUCE_ARTIFACT
    p = kosu_platformu(run)
    if (ad := _yeni_dil_is_adi(run)) is not None:
        return f"{ad}-results"
    if p in platformlar.UYGULAMA_PLATFORMLARI:
        return f"{GITHUB_PLATFORM_CHECKS[p]}-results"
    if kosu_dili(run) == platformlar.JAVA:
        return f"{WEB_JAVA_CHECK}-results"
    return RESULTS_ARTIFACT


def gh_check_adi(run: Run) -> str:
    """Koşunun GitHub job/check adı: web + TS `test-local`, web + Java `web-java`, uygulama
    `mobil-android` | `mobil-ios` | `masaustu-windows` (`gh_sonuc_artefakti` ile aynı mantık)."""
    from tp_core.integrations.forge import (
        GITHUB_PLATFORM_CHECKS,
        GITHUB_WEB_TS_CHECK,
        WEB_JAVA_CHECK,
    )

    if run.tetik == SAUCE_TETIK:
        return SAUCE_CHECK
    p = kosu_platformu(run)
    if (ad := _yeni_dil_is_adi(run)) is not None:
        return ad
    if p in platformlar.UYGULAMA_PLATFORMLARI:
        return GITHUB_PLATFORM_CHECKS[p]
    if kosu_dili(run) == platformlar.JAVA:
        return WEB_JAVA_CHECK
    return GITHUB_WEB_TS_CHECK


def check_body_platformu(platform: str, dil: str | None = None) -> dict[str, Any]:
    """toolchain `/check` gövdesinin dil alanları: web + TS için boş (istek baytları değişmez),
    uygulama için `lang=java` + `platform` (toolchain `/check` Java yolu, `local-ci-<platform>`
    kaydı), web + Java için `lang=java` + `platform=web` (011 K-T1; kayıt `local-ci-web-java`)."""
    if dil not in (None, platformlar.TS, platformlar.JAVA) and platformlar.gecerli_cift(
        platform, dil
    ):
        # 014: yeni diller toolchain'e dil + platformla gider (worker eklentisi; kayıt
        # `local-ci-<platform>-<dil>`).
        return {"lang": dil, "platform": platform}
    if platform in platformlar.UYGULAMA_PLATFORMLARI:
        return {"lang": "java", "platform": platform}
    if dil == platformlar.JAVA:
        return {"lang": "java", "platform": platformlar.WEB}
    return {}


# iOS duman koşusu (Koşular › "iOS duman koşusu başlat"): elle tetik, mobil-ios.yml `kapsam=duman`
# (giriş, sepete ekleme, sipariş). PR, gece ve deploy koşuları her zaman tam kapsamdır.
DUMAN_KAPSAMI = "duman"
DUMAN_PLATFORMLARI = ("ios",)


def trigger_manual(
    session: Session,
    tetik: str,
    isteyen: str,
    ortam: Any = _ORTAM_SEC,
    *,
    platform: str | None = None,
    kapsam: str | None = None,
) -> dict[str, Any]:
    """Portal düğmesi (`POST /ci/trigger`): deploy | nightly | manual, main'in o anki head'inde.

    local: CI'yı main head'inde koşturur. github: iş `repository_dispatch` (deploy) ya da
    `workflow_dispatch` (`tetik=nightly|manual`) gönderir ve GitHub koşusunu alır. Rol kontrolü
    API'dedir (`run.trigger_scheduled` / `run.trigger_manual`).
    """
    if tetik not in ELLE_TETIKLER:
        raise CiError("tetik yalnızca deploy | nightly | manual | sauce olabilir")
    if tetik == SAUCE_TETIK and _kaynak() != "github":
        raise CiError(
            "Sauce Labs turu yalnız GitHub kipinde koşar (demo deposunun sauce-demo iş akışı)"
        )
    if kapsam is not None and (
        kapsam != DUMAN_KAPSAMI or tetik != "manual" or platform not in DUMAN_PLATFORMLARI
    ):
        raise CiError("duman kapsamı yalnız elle (manual) iOS koşusunda kullanılır")
    if platform is not None and (kapsam is None or tetik != "manual"):
        raise CiError("platform seçimi yalnız iOS duman koşusunda")
    if kapsam is not None and _kaynak() != "github":
        raise CiError("iOS duman koşusu yalnız GitHub kipinde koşar (mobil-ios iş akışı)")
    # 0048: `ortam` verilmezse projenin varsayılan ortamı (yoksa ortamsız). Sauce turu uygulamayı
    # runner'da kendisi başlatır: Home ortamı yoktur. Dil sabit `ts` (dil kardeşi dağıtılmaz).
    # iOS duman koşusu da uygulamayı runner'da başlatır (Home ortamı yok).
    test_ortami = None if tetik == SAUCE_TETIK or kapsam else _kosu_ortami_sec(ortam)
    sonuc = _enqueue(
        session,
        None,
        tetik,
        isteyen=isteyen,
        dispatch=True,
        ortam=test_ortami,
        **({"dil": platformlar.TS} if tetik == SAUCE_TETIK else {}),
        **({"platform": platform} if platform else {}),
    )
    if kapsam and sonuc["yeni"] and sonuc["run_id"]:
        kosu = session.get(Run, sonuc["run_id"])
        if kosu is not None:
            kosu.ortam = {**(kosu.ortam or {}), "kapsam": kapsam}
            session.flush()
    # 0046: elle gece koşusu da ayrı platform depolarında ayrı tetiklenir (aynı işlemde).
    platform_kosulari: list[dict[str, Any]] = []
    if tetik == "nightly":
        try:
            hedefler = depolar.ayri_depolu_platformlar()
        except Exception as exc:
            log.warning("platform depoları okunamadı; platform koşuları atlandı: %s", exc)
            hedefler = []
        for platform, depo in hedefler:
            ps = _enqueue(
                session,
                None,
                tetik,
                isteyen=isteyen,
                dispatch=True,
                platform=platform,
                depo=depo,
                ortam=test_ortami,
            )
            platform_kosulari.append(
                {
                    "platform": platform,
                    "depo": depo,
                    "run_id": str(ps["run_id"]) if ps["run_id"] else None,
                    "job_id": str(ps["job_id"]) if ps.get("job_id") else None,
                    "yeni": ps["yeni"],
                }
            )
    kaynak = _kaynak()
    if not sonuc["yeni"]:
        mesaj = "Aynı tetik için koşu zaten kuyrukta ya da sürüyor."
        durum = "zaten_kuyrukta"
    elif kaynak == "github":
        olay = (
            "repository_dispatch (deploy)" if tetik == "deploy" else f"workflow_dispatch ({tetik})"
        )
        mesaj = f"GitHub Actions tetikleniyor: {olay}; sonuç GitHub API'den alınacak."
        if kapsam:
            mesaj = (
                "iOS duman koşusu başlatıldı (giriş, sepete ekleme, sipariş; GitHub mobil-ios). "
                "Sonuç koşu bitince bu listede görünür."
            )
        if tetik == SAUCE_TETIK:
            mesaj = (
                "Sauce Labs turu başlatıldı: web (Windows 11 · Chromium ve Edge), Android emülatör "
                "ve iOS simülatörde kısa duman testleri. Sonuç ve Sauce video bağlantıları koşu "
                "bitince bu listede görünür."
            )
        durum = "queued"
    else:
        mesaj = f"Yerel CI ({tetik}) main üzerinde kuyruğa alındı."
        durum = "queued"
    return {
        "job_id": sonuc["job_id"],
        "run_id": sonuc["run_id"],
        "durum": durum,
        "mesaj": mesaj,
        "kaynak": kaynak,
        "tetik": tetik,
        "test_ortami": test_ortami.ozet() if test_ortami else None,
        **({"platform_kosulari": platform_kosulari} if platform_kosulari else {}),
        **({"platform": platform, "kapsam": kapsam} if kapsam else {}),
    }


# =============================================================================== koşu sonucu


def _bitir(
    session: Session,
    run: Run,
    sonuc: str,
    *,
    hata: str | None = None,
    sure_ms: int | None = None,
) -> None:
    simdi = services.now()
    run.sonuc = sonuc
    run.bitis = simdi
    if sure_ms is None and run.baslama is not None:
        sure_ms = int((simdi - run.baslama).total_seconds() * 1000)
    run.sure_ms = sure_ms
    if hata:
        run.artefaktlar = {**(run.artefaktlar or {}), "hata": temiz(hata)}
    session.flush()
    sayac = sayilar(
        {"sonuc": s}
        for (s,) in session.execute(select(TestResult.sonuc).where(TestResult.run_id == run.id))
    )
    _etkinlik(session.connection(), run, **sayac)
    audit_on_commit(
        session,
        "system",
        "ci.completed",
        f"run:{run.id}",
        {
            "sonuc": sonuc,
            "tetik": run.tetik,
            "kaynak": run.kaynak,
            "commit": run.commit,
            "pr_no": run.pr_no,
            "github_run_id": run.github_run_id,
            "sure_ms": sure_ms,
            "hata": temiz(hata, 300) if hata else None,
            **sayac,
        },
    )
    # Faz 4: kırmızı koşu → triage.classify (çağıranın işleminde; yeşilde no-op).
    from tp_core.features.triage import on_run_finished

    on_run_finished(session, run)


def _case_eslemesi(
    session: Session, testler: Sequence[TestSatiri]
) -> dict[tuple[str, str], uuid.UUID]:
    """Test → onaylı case: testin dosyası bir üretilen script'in dosyasıysa (script_test_case).

    Script tek case'e bağlıysa o case; birden çok case'e bağlıysa test adında case başlığı geçen.
    """
    scriptler = session.execute(
        select(Script.dosya_yolu, ScriptTestCase.test_case_id)
        .join(ScriptTestCase, ScriptTestCase.script_id == Script.id)
        .where(Script.tur == "test")
    ).all()
    if not scriptler:
        return {}
    dosyaya: dict[str, set[uuid.UUID]] = defaultdict(set)
    for yol, tc in scriptler:
        dosyaya[PurePosixPath(yol).as_posix()].add(tc)
    basliklar = {
        tc.id: str((tc.icerik or {}).get("title") or "").casefold()
        for tc in session.scalars(
            select(TestCase).where(TestCase.id.in_({tc for _, tc in scriptler}))
        )
    }
    out: dict[tuple[str, str], uuid.UUID] = {}
    for t in testler:
        if not t.dosya:
            continue
        adaylar: set[uuid.UUID] = set()
        for yol, ids in dosyaya.items():
            if yol == t.dosya or yol.endswith("/" + t.dosya.lstrip("/")):
                adaylar |= ids
        if len(adaylar) == 1:
            out[t.anahtar] = next(iter(adaylar))
        elif adaylar:
            ad = t.test_adi.casefold()
            eslesen = [c for c in adaylar if basliklar.get(c) and basliklar[c] in ad]
            if len(eslesen) == 1:
                out[t.anahtar] = eslesen[0]
    return out


def record_results(session: Session, run: Run, ayr: Ayristirma) -> dict[str, int]:
    """Ayrıştırılmış testleri koşuya yazar. Koşunun satırları zaten varsa yeniden yazılmaz."""
    var = session.scalar(select(func.count()).where(TestResult.run_id == run.id)) or 0
    if var:
        hata_baglami_doldur(session, run, ayr)
        return sayilar(
            {"sonuc": s}
            for (s,) in session.execute(select(TestResult.sonuc).where(TestResult.run_id == run.id))
        )
    eslesme = _case_eslemesi(session, ayr.testler)
    satirlar: list[tuple[TestResult, TestSatiri]] = []
    for t in ayr.testler:
        tr = TestResult(
            id=uuid.uuid4(),
            run_id=run.id,
            test_case_id=eslesme.get(t.anahtar),
            test_adi=t.test_adi,
            dosya=t.dosya,
            sonuc=t.sonuc,
            sure_ms=t.sure_ms,
            retry=t.retry,
            commit=run.commit,
            tetik=run.tetik,
            kaynak=run.kaynak,
            hata_mesaji=t.hata_mesaji,
        )
        session.add(tr)
        satirlar.append((tr, t))
    # Ek satırları ayrı flush'ta: ORM ilişkisi olmadığından ekleme sırası garanti değildir.
    session.flush()
    for tr, t in satirlar:
        session.add(
            TestResultEk(
                test_result_id=tr.id,
                a11y_ihlal=t.a11y_ihlal,
                a11y_kritik=t.a11y_kritik,
                a11y=t.a11y,
                ekler=t.ekler,
                denemeler=t.denemeler,
                proje=t.proje,
                satir=t.satir,
                hata_baglami=t.hata_baglami,
            )
        )
    session.flush()
    return sayilar(ayr.testler)


def hata_baglami_doldur(session: Session, run: Run, ayr: Ayristirma) -> int:
    """Koşunun mevcut satırlarına eksik hata bağlamını yazar (yeniden içe aktarma / geri doldurma).

    Yalnızca `hata_baglami` boş olan `test_result_ek` satırları güncellenir; eşleşme (dosya, ad)
    iledir. Güncellenen satır sayısı döner.
    """
    bagl = {t.anahtar: t.hata_baglami for t in ayr.testler if t.hata_baglami}
    if not bagl:
        return 0
    n = 0
    for tr, ek in session.execute(
        select(TestResult, TestResultEk)
        .join(TestResultEk, TestResultEk.test_result_id == TestResult.id)
        .where(TestResult.run_id == run.id, TestResultEk.hata_baglami.is_(None))
    ):
        hb = bagl.get((tr.dosya or "", tr.test_adi))
        if hb:
            ek.hata_baglami = hb
            n += 1
    session.flush()
    return n


# ------------------------------------------------------------------------------ yerel koşu


def _rel(yol: Any, uzak_dizin: str | None) -> str | None:
    """toolchain'in mutlak yolunu koşu dizinine göre göreli yola çevirir (dışındaysa None)."""
    if not isinstance(yol, str) or not yol or not uzak_dizin:
        return None
    try:
        rel = PurePosixPath(yol).relative_to(PurePosixPath(uzak_dizin))
    except ValueError:
        return None
    if ".." in rel.parts:
        return None
    return rel.as_posix() or None


def _rapor_html(rr: Mapping[str, Any], uzak: str | None, ad: str) -> str | None:
    """`reports.<ad>` (rapor dizini + `index.html`) üretildiyse koşu dizinine göre yolu."""
    raporlar = rr.get("reports") if isinstance(rr.get("reports"), Mapping) else {}
    ah = (raporlar or {}).get(ad)
    if not isinstance(ah, Mapping) or not ah.get("exists"):
        return None
    dizin = _rel(ah.get("path"), uzak)
    return f"{dizin.rstrip('/')}/index.html" if dizin else None


def _allure_html(rr: Mapping[str, Any], uzak: str | None) -> str | None:
    """`reports.allure_html` (`allure-report/` + `index.html`) varsa koşu dizinine göre yolu."""
    return _rapor_html(rr, uzak, "allure_html")


def _adim_ozeti(adim: Any) -> dict[str, Any]:
    if not isinstance(adim, Mapping):
        return {"ok": False, "atlandi": True}
    out: dict[str, Any] = {"ok": bool(adim.get("ok")), "atlandi": bool(adim.get("skipped"))}
    for k in ("reason", "error", "mode", "status"):
        if adim.get(k) is not None:
            out[k] = temiz(adim.get(k), 500)
    return out


def _checks_dosyasi(sha: str | None, ad: str = platformlar.YEREL_CHECK) -> dict[str, Any] | None:
    """toolchain'in yazdığı `checks/<sha>.json`'u okur (çekirdek bu dosyayı YAZMAZ). `durum` /
    `conclusion` koşunun kendi kontrolüdür (`platform.check_adi`): web + TS `local-ci`, web +
    Java `local-ci-web-java`, uygulama `local-ci-<platform>`."""
    if not sha or not SHA_RE.fullmatch(sha):
        return None
    yol = services.checks_root() / f"{sha}.json"
    import json

    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"yol": f"checks/{sha}.json", "var": False}
    except (OSError, ValueError) as exc:
        return {"yol": f"checks/{sha}.json", "var": True, "hata": temiz(exc, 200)}
    checks = veri.get("checks") if isinstance(veri, dict) else None
    local = next((c for c in checks or [] if isinstance(c, dict) and c.get("name") == ad), None)
    # Kontroller platform/dil başına ayrı kayıttır (web `local-ci`, web + Java
    # `local-ci-web-java`, uygulama `local-ci-<platform>`); portal her birini ayrıntı
    # bağlantısıyla gösterir.
    yerel = platformlar.YEREL_CHECK
    kontroller = {
        str(c["name"]): {
            "durum": c.get("status"),
            "conclusion": c.get("conclusion"),
            "details_url": c.get("url") if isinstance(c.get("url"), str) else None,
        }
        for c in checks or []
        if isinstance(c, dict) and isinstance(c.get("name"), str)
        and (c["name"] == yerel or c["name"].startswith(f"{yerel}-"))
    }  # fmt: skip
    return {
        "yol": f"checks/{sha}.json",
        "var": True,
        "durum": (local or {}).get("status"),
        "conclusion": (local or {}).get("conclusion"),
        **({"platformlar": kontroller} if kontroller else {}),
    }


def _ast_guard_mode(run: Run) -> str:
    if run.pr_no is None:
        return "pr"
    try:
        from tp_core.integrations.forge import REPAIR_BRANCH_PREFIX, REPAIR_LABEL

        pr = kosu_forge(run).get_pr(run.pr_no)
    except Exception:
        return "pr"
    if pr.branch.startswith(REPAIR_BRANCH_PREFIX) or REPAIR_LABEL in (pr.labels or []):
        return "repair"
    return "pr"


def kirmizi_denetimi_ozeti(kd: Mapping[str, Any]) -> dict[str, Any]:
    """test-runner `kirmizi_denetimi` (`ok`, `kirmizi[]`, `kotu[]`; test başlıkları güvenilmeyen
    test çıktısıdır) → kırpılmış, sınırlı kopya."""

    def liste(x: Any) -> list[str]:
        return [temiz(v, 200) for v in (x if isinstance(x, list) else [])[:20]]

    return {
        "ok": kd.get("ok") is True,
        "kirmizi": liste(kd.get("kirmizi")),
        "kotu": liste(kd.get("kotu")),
    }


def rapor_platformu(report: Mapping[str, Any]) -> str | None:
    """`/check` raporunun platformu: üst düzey `platform` (toolchain) ya da `run.platform`
    (test-runner Java yolu); `lang=java` ise ve platform yoksa None (bilinmiyor)."""
    rr = report.get("run") if isinstance(report.get("run"), Mapping) else {}
    for aday in (report.get("platform"), (rr or {}).get("platform")):
        if aday in platformlar.UYGULAMA_PLATFORMLARI or aday == platformlar.WEB:
            # `platform=web` açıkça bildirilmişse web'dir (011: web + Java raporu
            # `lang=java, platform=web` taşır).
            return str(aday)
    if rapor_dili(report) == platformlar.JAVA:
        return None
    return platformlar.WEB


def rapor_dili(report: Mapping[str, Any]) -> str | None:
    """`/check` raporunun dili: üst düzey `lang` ya da `run.lang` (`java`); bildirilmemişse None
    (TS raporu `lang` taşımaz)."""
    rr = report.get("run") if isinstance(report.get("run"), Mapping) else {}
    for aday in (report.get("lang"), (rr or {}).get("lang")):
        # 014: TP CI'ında koşan yeni diller de (python, csharp; `dilmod.tam_hat_dili`).
        if (d := dilmod.tam_hat_dili(aday)) is not None:
            return d
    return None


def ingest_check_report(session: Session, run: Run, report: Mapping[str, Any]) -> str:
    """toolchain `/check` yanıtını koşuya işler; koşunun sonucunu döndürür (testten bağımsız).

    Java raporu (009 Appium; 011 web + Playwright for Java): adımlar `app → deps → guard →
    compile → run`; test-runner JSON rapor yazmaz (`run.json` null), sonuçlar Surefire'dan
    birleştirilmiş `run.junit`'ten okunur ve test kimliği test-runner/triage ile aynı biçime
    çevrilir (`parse.java_junit_satirlari`). `run.ortam.platform` ve `run.ortam.dil` rapordan
    (yoksa koşunun kendi platformu / dili) yazılır. "Java mı" sorusu platforma değil dile bakar:
    rapor `lang=java` ise ya da (rapor dil bildirmiyorsa) koşunun dili Java ise.
    """
    rr = report.get("run") if isinstance(report.get("run"), Mapping) else {}
    platform = rapor_platformu(report) or kosu_platformu(run)
    kosu_dili = rapor_dili(report) or dilmod.ortam_dili(run.ortam)
    # 014: ts/java dışı dil (python, csharp) kendi kimlik kuralıyla; adımları Java ile aynı.
    yeni_dil = kosu_dili not in (None, platformlar.TS, platformlar.JAVA)
    java = not yeni_dil and (
        platform in platformlar.UYGULAMA_PLATFORMLARI or kosu_dili == platformlar.JAVA
    )
    adim_adlari = TOOLCHAIN_ADIMLAR_JAVA if java or yeni_dil else TOOLCHAIN_ADIMLAR
    adimlar = {k: _adim_ozeti(report.get(k)) for k in adim_adlari}
    uzak = rr.get("artifacts_dir") if isinstance(rr.get("artifacts_dir"), str) else None
    dizin_rel = rr.get("artifacts_rel") if isinstance(rr.get("artifacts_rel"), str) else None
    if dizin_rel is not None and not RUN_DIR_RE.fullmatch(dizin_rel):
        dizin_rel = None
    yerel = services.artifacts_root() / dizin_rel if dizin_rel else None
    yollar = {
        "junit": _rel(rr.get("junit_path") or rr.get("junit"), uzak),
        "json": _rel(rr.get("json_path") or rr.get("json"), uzak),
        "html": _rel(rr.get("html_dir"), uzak),
        "allure": _rel(rr.get("allure_dir"), uzak),
        # test-runner'ın ürettiği statik, tek dosyalık Allure raporu (yalnızca üretildiyse).
        "allure_html": _allure_html(rr, uzak),
        # Java (Appium + TestNG) koşusunun Extent raporu (`target/extent-report/index.html`);
        # web koşusu ve dinleyicisi olmayan eski commit üretmez → anahtar yazılmaz.
        "extent_html": _rapor_html(rr, uzak, "extent_html"),
        "log": _rel(rr.get("log"), uzak),
    }
    uyarilar: list[str] = []
    ayr: Ayristirma | None = None
    if yerel is not None and uzak and (yollar["junit"] or yollar["json"]):
        try:
            ayr = parse_files(
                yerel / yollar["junit"] if yollar["junit"] else None,
                yerel / yollar["json"] if yollar["json"] else None,
                KosuDizini(uzak, yerel),
            )
            if java:
                ayr = java_ayristirmasi(ayr)
            elif yeni_dil:
                ayr = dil_ayristirmasi(ayr, str(kosu_dili))
            uyarilar.extend(ayr.uyarilar)
        except RaporHatasi as exc:
            uyarilar.append(str(exc))
    elif adimlar["run"].get("atlandi"):
        uyarilar.append("Testler koşmadı: önceki CI adımı başarısız.")
    sayac = record_results(session, run, ayr) if ayr is not None else sayilar([])
    saglik = rr.get("saglik") if isinstance(rr.get("saglik"), Mapping) else None
    conclusion = report.get("conclusion")
    runner_durum = rr.get("status")
    # Statik adım (bağımlılık, tsc, eslint, AST koruması) kırmızıysa CI kırmızıdır (failed);
    # test-runner koşamadıysa (sağlık, süre aşımı, rapor yok) error.
    if conclusion == "success":
        sonuc = "passed"
    elif runner_durum == "error":
        sonuc = "error"
    else:
        sonuc = "failed"
    koruma = adimlar.get("guard" if java else "ast_guard") or {}
    run.ortam = {
        **(run.ortam or {}),
        "saglik": dict(saglik) if saglik else None,
        "ast_guard_mode": koruma.get("mode"),
        "platform": platform,
        # 014: yeni dil (python, csharp) kendi adıyla kalır; `ts`ye düşerse koşu listesi/süzgeci
        # ve sonraki triage dili yanlış okur.
        "dil": platformlar.JAVA if java else (str(kosu_dili) if yeni_dil else platformlar.TS),
        **({"lang": "java"} if java else {}),
    }
    run.artefaktlar = {
        **(run.artefaktlar or {}),
        "dizin": dizin_rel,
        **{k: v for k, v in yollar.items() if v},
        "adimlar": adimlar,
        "ozet": temiz(report.get("summary"), 500) if report.get("summary") else None,
        "conclusion": conclusion,
        "basarisiz_adimlar": [str(x) for x in report.get("failed_steps") or []][:10],
        "raporlar": ayr.raporlar if ayr else {"junit": False, "json": False},
        "istatistik": ayr.istatistik if ayr else {},
        "uyarilar": uyarilar[:20],
        # Koşunun kendi kontrolü (011 K-T1): web + TS `local-ci`, web + Java
        # `local-ci-web-java`, uygulama `local-ci-<platform>`.
        "checks": _checks_dosyasi(
            run.commit,
            platformlar.check_adi(platform, platformlar.JAVA if java else platformlar.TS),
        ),
        # Kırarak doğrulamanın kırmızı denetimi (test-runner Java yolu; KirmiziDenetimi kuralı).
        **(
            {"kirmizi_denetimi": kirmizi_denetimi_ozeti(rr["kirmizi_denetimi"])}
            if isinstance(rr.get("kirmizi_denetimi"), Mapping)
            else {}
        ),
        "runner_hata": temiz(rr.get("error"), 1000) if rr.get("error") else None,
        "sayilar": sayac,
    }
    sure = report.get("duration_ms") if isinstance(report.get("duration_ms"), int) else None
    _bitir(session, run, sonuc, sure_ms=sure)
    return sonuc


def _kilitle(session: Session, run_id: uuid.UUID) -> Run | None:
    return session.scalars(select(Run).where(Run.id == run_id).with_for_update()).first()


def run_job(engine: Engine, run_id: uuid.UUID, *, deneme: int, son_deneme: bool) -> dict[str, Any]:
    """`ci.run` işinin gövdesi.

    Son denemede (ya da kalıcı hatada) beklenmeyen her hata koşuyu `error` ile kapatır; aksi
    halde koşu `running`'de kalır ve aynı tetiği engeller (bkz. `recover_stuck_run`).
    """
    try:
        return _run_job(engine, run_id, deneme=deneme, son_deneme=son_deneme)
    except Exception as exc:
        if son_deneme or isinstance(exc, jobq.PermanentJobError):
            try:
                finalize_error(engine, run_id, f"CI işi beklenmeyen hatayla bitti: {exc}")
            except Exception:  # asıl hata yüzeye çıksın; kalan koşuyu tarama kapatır
                log.exception("ci.run %s: koşu error olarak kapatılamadı", run_id)
        raise


def _run_job(engine: Engine, run_id: uuid.UUID, *, deneme: int, son_deneme: bool) -> dict[str, Any]:
    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = _kilitle(session, run_id)
        if run is None:
            return {"durum": "yok", "run_id": str(run_id)}
        if run.sonuc in BITMIS:
            return {"durum": "atlandi", "sonuc": run.sonuc}
        if run.kaynak == "github":
            _dilleri_dagit(session, run)
            jobq.enqueue(
                session.connection(),
                JOB_GITHUB_POLL,
                {"run_id": str(run.id), "tur": 0},
                idempotency_key=f"ci.github_poll:{run.id}:0",
            )
            return {"durum": "github_bekleniyor", "run_id": str(run.id)}
        try:
            if not run.commit:
                ref = (run.ortam or {}).get("ref") or depolar.ana_dal(
                    kosu_platformu(run), kosu_deposu(run)
                )
                run.commit = kosu_forge(run).head_sha(ref)
        except Exception as exc:
            if not son_deneme:
                raise
            _bitir(session, run, "error", hata=f"Commit çözülemedi: {exc}")
            return {"durum": "error", "run_id": str(run.id)}
        if run.sonuc != "running":
            run.sonuc = "running"
            run.baslama = services.now()
            _etkinlik(session.connection(), run)
            audit_on_commit(
                session, "system", "ci.started", f"run:{run.id}", {"commit": run.commit}
            )
        _dilleri_dagit(session, run)
        sha = run.commit
        mode = _ast_guard_mode(run)
        platform = kosu_platformu(run)
        dil = kosu_dili(run)
        test_ortami = kosu_ortami(run)

    body = {
        "sha": sha,
        "test_files": [],
        "repeat_each": CI_REPEAT_EACH,
        "retries": CI_RETRIES,
        "ast_guard_mode": mode,
        "run_id": f"ci-{run_id}-{deneme}",
        # Uygulama koşusu: tam kapsamlı Java koşusu → `local-ci-<platform>` (009 §2.7).
        # Web + Java: `lang=java, platform=web` → `local-ci-web-java` (011 K-T1).
        **check_body_platformu(platform, dil),
    }
    try:
        # 0048: koşunun ortamı bağlamında blok o ortamın adres/hesaplarıyla kurulur.
        try:
            with ortamlar.ortam_icinde(test_ortami):
                govde = toolchain_projesi(body)
        except ProjeAyariEksik as exc:
            # Ortam/proje ayarı çözülemedi: koşu başka ortamın değerlerine düşmeden kapanır.
            with Session(engine, expire_on_commit=False) as session, session.begin():
                run = _kilitle(session, run_id)
                if run is not None and run.sonuc not in BITMIS:
                    _bitir(session, run, "error", hata=str(exc))
            raise jobq.PermanentJobError(str(exc)) from exc
        report = services.toolchain().check(govde)
    except ToolchainError as exc:
        if exc.gecici and not son_deneme:
            raise
        with Session(engine, expire_on_commit=False) as session, session.begin():
            run = _kilitle(session, run_id)
            if run is not None and run.sonuc not in BITMIS:
                _bitir(session, run, "error", hata=str(exc))
        if exc.gecici:
            raise
        raise jobq.PermanentJobError(str(exc)) from exc

    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = _kilitle(session, run_id)
        if run is None or run.sonuc in BITMIS:
            return {"durum": "atlandi"}
        sonuc = ingest_check_report(session, run, report)
        return {"durum": sonuc, "run_id": str(run_id), **(run.artefaktlar.get("sayilar") or {})}


def _web_dilleri(run: Run) -> tuple[str, ...]:
    """Script'siz web koşusunun dilleri (sıra `ts`, `java`; ilk dil ana koşunundur).

    PR (K-T1, K-T11): PR'ın değiştirdiği web test kökleri (`dilmod.degisen_web_dilleri`); test
    kökleri dışında bir değişiklik (uygulama kodu) varsa repodaki tüm tam hat dilleri (merge
    kapısı da aynı kuralla `local-ci` + `local-ci-web-java` ister); fark okunamazsa repodaki tüm
    tam hat dilleri (güvenli taraf: kapı her iki check'i görebilir).
    Paket koşusu (push | nightly | deploy): repoda web testi bulunan diller. Forge okunamazsa
    `ts` (bugünkü davranış)."""
    from tp_core.features.codegen import service as cg

    o = run.ortam or {}
    ref = run.commit or o.get("ref") or depolar.ana_dal(kosu_platformu(run), kosu_deposu(run))
    try:
        forge = kosu_forge(run)
    except Exception as exc:  # forge kurulamadı: koşu engellenmez, bugünkü davranış
        log.warning("ci.run %s: forge kurulamadı (%s); ts koşuyor", run.id, exc)
        return (platformlar.TS,)
    # Test kökleri tek listeden (MİM-O1): LocalForge kapısı da `e2e_kokleri` kullanır.
    kokler = platformlar.e2e_kokleri(cg.app_root())
    try:
        repodaki = dilmod.repodaki_web_dilleri(
            forge.list_files, ref, e2e=kokler.e2e, e2e_java=kokler.e2e_java
        )
    except Exception as exc:  # forge dosya listesi sunmuyor: bugünkü davranış
        log.warning("ci.run %s: repodaki diller okunamadı (%s); ts", run.id, exc)
        repodaki = (platformlar.TS,)
    if run.tetik == "pr" and run.pr_no is not None and run.commit:
        try:
            taban = forge.merge_base(forge.get_pr(run.pr_no).base, run.commit)
            degisen = forge.changed_paths(taban, run.commit)
        except Exception as exc:
            log.warning("ci.run %s: PR farkı okunamadı (%s); repodaki diller", run.id, exc)
            degisen = None
        if degisen is not None:
            # K-T11: test kökleri dışında değişiklik → repodaki tüm tam hat dilleri.
            return kokler.degisen_web_dilleri(degisen, repodaki)
    return repodaki


def _github_etkin_diller() -> tuple[str, ...]:
    """GitHub kipinde kardeş koşusu açılabilen web dilleri (K-T3): `TP_WEB_DILLERI`. Java iş
    akışı (`web-java.yml`) etkin değilse Java kardeşi dağıtılmaz (gelmeyecek olayı beklemez).
    Geçersiz değer → yalnız `ts`."""
    from tp_core.integrations.forge import ForgeValidationError, etkin_web_dilleri

    try:
        return etkin_web_dilleri()
    except ForgeValidationError as exc:
        log.warning("ci: TP_WEB_DILLERI geçersiz (%s); yalnız ts", exc)
        return (platformlar.TS,)


def _dilleri_dagit(session: Session, run: Run) -> list[uuid.UUID]:
    """Web koşusunun kardeş dillerini dağıtır (011 §2.8, K-T1, K-T2, K-T3).

    - Script'siz koşu (PR ya da paket): dilleri `_web_dilleri` çözer; bu koşu ilk dili alır
      (`run.ortam.dil`), diğer her dil için aynı commit/tetik/PR ile KARDEŞ koşu açılır
      (`ortam.kardes_kosu` = bu koşu). Kardeşler farklı check'leri yazar (`local-ci` /
      `local-ci-web-java`): birbirini ezmez.
    - Script'li push (K-T2): merge sonrası push da paket koşusudur; ana koşu script'in dilinde
      kalır, repodaki diğer tam hat dilleri kardeş koşuda koşar.
    - Script'li PR: dağıtım yok (koşu script'in dilindedir).
    - GitHub kipi (K-T3): yalnız `TP_WEB_DILLERI`'nde etkin diller kardeş alır. LocalForge'da
      repodaki dosyalar belirler.

    İdempotent: dağıtım `ortam.dil_dagitimi`'na yazılır (yeniden denemede tekrarlanmaz);
    kardeş koşular ve dili önceden belli script'siz koşular (eski kayıtlar) dağıtılmaz. Dönüş:
    açılan kardeş koşular.
    """
    o = run.ortam or {}
    if (
        kosu_platformu(run) != platformlar.WEB
        or o.get("kardes_kosu")
        or "dil_dagitimi" in o
        or (run.script_id is not None and run.tetik == "pr")
        or (run.script_id is None and dilmod.ortam_dili(o) is not None)
    ):
        return []
    ana = dilmod.ortam_dili(o) if run.script_id is not None else None
    if ana is not None:
        # Script'li push: repodaki diller (PR farkı değil); ana koşu script'in dilinde.
        diller = (ana, *(d for d in _web_dilleri(run) if d != ana))
    else:
        diller = _web_dilleri(run)
    if run.kaynak == "github":
        etkin = _github_etkin_diller()
        kalan = tuple(d for d in diller if d in etkin)
        diller = (ana, *(d for d in kalan if d != ana)) if ana else (kalan or (platformlar.TS,))
    run.ortam = {**o, "dil": diller[0], "dil_dagitimi": list(diller)}
    session.flush()
    kardesler: list[uuid.UUID] = []
    for d in diller[1:]:
        sonuc = _enqueue(
            session,
            run.commit,
            run.tetik,
            run.pr_no if run.tetik == "pr" else None,
            isteyen=str(o.get("isteyen") or "system"),
            ref=str(o.get("ref") or depolar.ana_dal(kosu_platformu(run), kosu_deposu(run))),
            # Kardeş koşu ana koşunun deposunda (web: varsayılan depo).
            platform=kosu_platformu(run),
            depo=kosu_deposu(run),
            # Elle tetik (GitHub): kardeşin iş akışı ayrı dosyadır, kendi `workflow_dispatch`'i
            # gerekir (deploy'un `repository_dispatch`'i `web-java.yml`'e ulaşmaz).
            dispatch=bool(o.get("dispatch")),
            dil=d,
        )
        if sonuc["yeni"]:
            kardes = session.get(Run, sonuc["run_id"])
            if kardes is not None:
                kardes.ortam = {**(kardes.ortam or {}), "kardes_kosu": str(run.id)}
            kardesler.append(sonuc["run_id"])
    if kardesler:
        audit_on_commit(
            session,
            "system",
            "ci.diller_dagitildi",
            f"run:{run.id}",
            {"diller": list(diller), "kardes_kosular": [str(k) for k in kardesler]},
        )
    return kardesler


def finalize_error(engine: Engine, run_id: uuid.UUID, hata: str) -> None:
    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = _kilitle(session, run_id)
        if run is not None and run.sonuc not in BITMIS:
            _bitir(session, run, "error", hata=hata)


YARIM_KALDI = "CI işi yarıda kaldı (worker durdu, süre aşıldı ya da iş başarısız oldu)"


def _son_is_hatasi(session: Session, run_id: uuid.UUID) -> tuple[bool, str | None]:
    """Koşunun işleri (`ci.run`, `ci.github_poll`): (hâlâ süren iş var mı, son işin hatası)."""
    isler = session.execute(
        select(Job.durum, Job.son_hata)
        .where(
            or_(
                Job.idempotency_key == f"ci.run:{run_id}",
                Job.idempotency_key.like(f"ci.github_poll:{run_id}:%"),
            )
        )
        .order_by(Job.guncelleme.desc())
    ).all()
    if any(d in ("queued", "retry", "running") for d, _ in isler):
        return True, None
    if not isler:
        return False, "iş kaydı yok"
    durum, hata = isler[0]
    return False, str(hata or durum)


def recover_stuck_run(session: Session, run: Run) -> bool:
    """İşi bitmiş ama `queued/running`'de kalmış koşuyu `error` yapar (çağıranın işleminde).

    İşleyici son denemede koşuyu kendisi kapatır; worker öldürülür, süre aşılır ya da nabız kesilir
    (`reap_stale`/`release_orphans`) ise yalnızca iş `failed` olur. Yeni tetik (`_enqueue`) ve
    worker açılışı (`sweep_stuck_runs`) bu koşuları kapatır.
    """
    if run.sonuc not in AKTIF:
        return False
    suruyor, _ = _son_is_hatasi(session, run.id)
    if suruyor:
        return False
    kilitli = _kilitle(session, run.id)
    if kilitli is None or kilitli.sonuc not in AKTIF:
        return False
    suruyor, neden = _son_is_hatasi(session, run.id)
    if suruyor:
        return False
    _bitir(session, kilitli, "error", hata=f"{YARIM_KALDI}: {neden}")
    return True


def sweep_stuck_runs(session: Session) -> int:
    """`queued/running`'de kalıp işi bitmiş tüm koşuları `error` yapar (worker açılışı)."""
    n = 0
    for run in session.scalars(select(Run).where(Run.sonuc.in_(AKTIF))).all():
        n += recover_stuck_run(session, run)
    return n


# ------------------------------------------------------------------------------ zaman aşımı

JOB_ZAMAN_ASIMI = "ci.zaman_asimi"
# Sırada / sürüyor kalan koşunun kapatılma sınırı (canlı: bir koşu 13 Kas'tan beri "Sırada" kaldı).
ZAMAN_ASIMI_VARSAYILAN_S = 6 * 3600
ZAMAN_ASIMI_EN_AZ_S = 600
ZAMAN_ASIMI_TARAMA_S = 900
ZAMAN_ASIMI_ORTAM = "TP_CI_KOSU_ZAMAN_ASIMI_S"


def kosu_zaman_asimi_s() -> int | None:
    """`TP_CI_KOSU_ZAMAN_ASIMI_S` (sn; varsayılan 6 saat, en az 10 dk); `0`/`kapali` → kural kapalı.
    Geçersiz değer varsayılana düşer."""
    ham = (ayar(ZAMAN_ASIMI_ORTAM) or "").strip().lower()
    if not ham:
        return ZAMAN_ASIMI_VARSAYILAN_S
    if ham in ("0", "kapali", "off"):
        return None
    try:
        return max(ZAMAN_ASIMI_EN_AZ_S, int(ham))
    except ValueError:
        log.warning("%s geçersiz (%r); varsayılan kullanılıyor", ZAMAN_ASIMI_ORTAM, ham)
        return ZAMAN_ASIMI_VARSAYILAN_S


def _saat_metni(saniye: float) -> str:
    saat = int(saniye // 3600)
    return f"{saat} saattir" if saat >= 1 else f"{max(1, int(saniye // 60))} dakikadır"


def timeout_stale_runs(session: Session, simdi: datetime | None = None) -> int:
    """`queued/running`'de zaman aşımı sınırını geçen koşuları `error` yapar (`artefaktlar.
    zaman_asimi = true`; portal "Zaman aşımı" gösterir). Sonradan biten iş koşuyu yeniden açmaz
    (`run_job` / yoklama bitmiş koşuya dokunmaz)."""
    esik = kosu_zaman_asimi_s()
    if esik is None:
        return 0
    simdi = simdi or services.now()
    sinir = simdi - timedelta(seconds=esik)
    n = 0
    for run in session.scalars(
        select(Run).where(Run.sonuc.in_(AKTIF), Run.olusturma < sinir).order_by(Run.olusturma)
    ).all():
        if _zaman_capasi(run) >= sinir:
            continue
        kilitli = _kilitle(session, run.id)
        if kilitli is None or kilitli.sonuc not in AKTIF:
            continue
        durum = "sırada" if kilitli.sonuc == "queued" else "sürüyor"
        gecen = (simdi - _zaman_capasi(kilitli)).total_seconds()
        _bitir(
            session,
            kilitli,
            "error",
            hata=(
                f"Zaman aşımı: koşu {_saat_metni(gecen)} {durum}; "
                f"{esik // 3600 if esik >= 3600 else esik // 60} "
                f"{'saat' if esik >= 3600 else 'dakika'} sınırı aşıldı ve kapatıldı"
            ),
        )
        kilitli.artefaktlar = {**(kilitli.artefaktlar or {}), "zaman_asimi": True}
        n += 1
    return n


def plan_timeout_sweep(conn: Connection, simdi: datetime | None = None) -> uuid.UUID | None:
    """Sonraki zaman aşımı taramasını planlar; kuyrukta bekleyen tarama varsa yenisini eklemez
    (worker yeniden başlasa da tek zincir)."""
    if kosu_zaman_asimi_s() is None:
        return None
    # Tarama proje başınadır (iş bağlamın projesinde koşar): bekleyen iş de o projede aranır.
    bekleyen = conn.execute(
        text(
            "SELECT id FROM job WHERE project_id = :pid AND tur = :t "
            "AND durum IN ('queued', 'retry') LIMIT 1"
        ),
        pid_param(t=JOB_ZAMAN_ASIMI),
    ).first()
    if bekleyen is not None:
        return None
    zaman = (simdi or services.now()) + timedelta(seconds=ZAMAN_ASIMI_TARAMA_S)
    dilim = int(zaman.timestamp()) // ZAMAN_ASIMI_TARAMA_S
    return jobq.enqueue(
        conn,
        JOB_ZAMAN_ASIMI,
        {},
        idempotency_key=f"{JOB_ZAMAN_ASIMI}:{dilim}",
        run_after=zaman,
    )


def timeout_sweep_job(engine: Engine) -> dict[str, Any]:
    with Session(engine, expire_on_commit=False) as session, session.begin():
        n = timeout_stale_runs(session)
    return {"kapatilan": n}


# ------------------------------------------------------------------------------ GitHub


def _zaman_capasi(run: Run) -> datetime:
    """Süre sınırı ve koşu eşlemesi için başlangıç: koşu kaydı ya da (sonradan elle tetiklenen
    gece koşusunda) dispatch denemesi anı — hangisi daha yeniyse."""
    capa = run.olusturma
    deneme = parse_gh_time((run.ortam or {}).get("dispatch_deneme_zamani"))
    return max(capa, deneme) if deneme is not None else capa


def _dispatch(engine: Engine, run_id: uuid.UUID) -> None:
    """GitHub kipinde deploy/elle gece için dispatch — tek seferlik (`external_ref`).

    Dispatch kendi işlemlerinde yapılır ve koşu araması bundan sonra ayrı işlemdedir: arama
    hatası (GitHub 5xx) dispatch kaydını geri almaz. Akış: (1) `intent` + deneme zamanı commit;
    (2) API çağrısı (işlem dışında); (3) `created` + denetim commit. Çağrı hata verirse `hata`
    yazılır (yeniden denemede tekrar dispatch güvenlidir). `intent` hatasız kaldıysa (süreç
    çağrıdan sonra öldü) önce GitHub'da koşu aranır; bulunursa `created` işaretlenir; bulunamazsa
    `TP_CI_DISPATCH_GRACE_S` (180 sn) dolana kadar yeniden dispatch edilmez.
    """
    key = f"github:dispatch:{run_id}"
    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = _kilitle(session, run_id)
        if run is None or run.sonuc in BITMIS:
            return
        tetik = (run.ortam or {}).get("dispatch")
        if not tetik:
            return
        ref = session.scalar(
            select(ExternalRef).where(ExternalRef.idempotency_key == key).with_for_update()
        )
        if ref is not None and ref.durum == "created":
            return
        simdi = services.now()
        if ref is not None and ref.hata is None:
            # Önceki deneme çağrıyı yapmış olabilir: kör tekrar yok.
            gh = kosu_github(run)
            adaylar: list[dict[str, Any]] = []
            for olay in _olaylar(run):
                adaylar += gh.workflow_runs(head_sha=None, event=olay, **gh_is_akisi(run))
            if _aday_sec(session, run, adaylar) is not None:
                ref.durum = "created"
                ref.external_key = ref.external_key or _dispatch_olayi(
                    tetik, bool(gh_is_akisi(run))
                )
                audit_on_commit(
                    session,
                    "system",
                    "ci.github_dispatch_recovered",
                    f"run:{run.id}",
                    {"tetik": tetik, "olay": ref.external_key},
                )
                return
            onceki = parse_gh_time((run.ortam or {}).get("dispatch_deneme_zamani"))
            bekle = _int_env("TP_CI_DISPATCH_GRACE_S", 180)
            if onceki is not None and simdi - onceki < timedelta(seconds=bekle):
                return
        if ref is None:
            ref = ExternalRef(
                entity_turu="run",
                entity_id=run.id,
                sistem="github",
                idempotency_key=key,
                durum="intent",
            )
            session.add(ref)
        ref.hata = None
        deneme = int((run.ortam or {}).get("dispatch_deneme") or 0) + 1
        run.ortam = {
            **(run.ortam or {}),
            "dispatch_deneme": deneme,
            "dispatch_deneme_zamani": simdi.isoformat(),
        }
        hedef_ref = (run.ortam or {}).get("ref") or depolar.ana_dal(
            kosu_platformu(run), kosu_deposu(run)
        )
        isteyen = str((run.ortam or {}).get("isteyen") or "system")
        is_akisi = gh_is_akisi(run)
        kapsam = (run.ortam or {}).get("kapsam")
        # 0046: dispatch koşunun deposuna (platform deposunun gece koşusu o deponun iş akışı).
        gh_depo, gh_platform = kosu_deposu(run), kosu_platformu(run)
    # (2) API çağrısı: işlem dışında; `intent` kalıcı.
    gh = services.github(gh_depo, gh_platform)
    try:
        if tetik == "deploy" and not is_akisi:
            gh.repository_dispatch("deploy", {"tetik": "deploy", "tp_run_id": str(run_id)})
        else:
            # Kendi iş akışı dosyası olan koşu (011: web + Java kardeş koşusu) deploy'da da
            # `workflow_dispatch` ile gider: `repository_dispatch` depo geneli olaydır ve `ci.yml`
            # koşusunu ikinci kez tetiklerdi. `istek_id` koşu adına `[<run_id>]` olarak girer
            # (ci.yml `run-name`): aynı anda bekleyen elle/gece koşuları `_aday_sec`'te karışmaz.
            girdiler = {"tetik": tetik, "istek_id": str(run_id)}
            if kapsam == DUMAN_KAPSAMI:
                girdiler["kapsam"] = kapsam  # yalnız mobil-ios.yml tanır (trigger_manual denetler)
            gh.workflow_dispatch(hedef_ref, girdiler, **is_akisi)
    except Exception as exc:
        # Yanıt okunamadıysa (zaman aşımı/bağlantı koptu) istek GitHub'a ulaşmış olabilir: `hata`
        # yazılmaz → sonraki deneme önce koşuyu arar (kör tekrar yok).
        if not _belirsiz_hata(exc):
            with Session(engine, expire_on_commit=False) as session, session.begin():
                ref = session.scalar(select(ExternalRef).where(ExternalRef.idempotency_key == key))
                if ref is not None and ref.durum == "intent":
                    ref.hata = temiz(exc, 500) or type(exc).__name__
        raise
    # (3) `created`
    with Session(engine, expire_on_commit=False) as session, session.begin():
        ref = session.scalar(
            select(ExternalRef).where(ExternalRef.idempotency_key == key).with_for_update()
        )
        run = session.get(Run, run_id)
        if ref is None or run is None:
            return
        ref.durum = "created"
        ref.hata = None
        ref.external_key = _dispatch_olayi(tetik, bool(is_akisi))
        run.ortam = {**(run.ortam or {}), "dispatch_zamani": services.now().isoformat()}
        audit_on_commit(
            session,
            isteyen,
            "ci.github_dispatched",
            f"run:{run.id}",
            {
                "tetik": tetik,
                "olay": ref.external_key,
                "repo": getattr(gh, "repo", None),
                "deneme": deneme,
            },
        )


def _belirsiz_hata(exc: BaseException) -> bool:
    import httpx

    e: BaseException | None = exc
    for _ in range(6):
        if e is None:
            return False
        if isinstance(e, (httpx.TimeoutException, httpx.RemoteProtocolError, httpx.ReadError)):
            return True
        e = e.__cause__ or e.__context__
    return False


def _dispatch_olayi(tetik: str, is_akisi: bool = False) -> str:
    if tetik == "deploy":
        return "workflow_dispatch:deploy" if is_akisi else "repository_dispatch:deploy"
    return f"workflow_dispatch:{tetik}"


def _olaylar(run: Run) -> tuple[str, ...]:
    if run.tetik == "nightly":
        # Çekirdeğin dispatch ettiği gece (zamanlanmış ya da elle) → workflow_dispatch; dispatch'siz
        # eski kayıt (GitHub'ın kendi cron'unu bekleyen) → schedule.
        return ("workflow_dispatch",) if (run.ortam or {}).get("dispatch") else ("schedule",)
    if run.tetik == "deploy" and (run.ortam or {}).get("dispatch") and gh_is_akisi(run):
        return ("workflow_dispatch",)  # kendi iş akışına elle deploy (bkz. `_dispatch`)
    return GITHUB_OLAY[run.tetik]


_ISTEK_ISARETI = re.compile(r"\[([A-Za-z0-9._-]{1,64})\]\s*$")
_DISPATCH_OLAYLARI = frozenset({"workflow_dispatch", "repository_dispatch"})


def _istek_isareti(aday: Mapping[str, Any]) -> str | None:
    """Dispatch koşusunun adındaki `[<istek_id>]` (ci.yml `run-name`); yoksa / `elle` ise None."""
    for alan in ("display_title", "name"):
        m = _ISTEK_ISARETI.search(str(aday.get(alan) or ""))
        if m and m.group(1) != "elle":
            return m.group(1)
    return None


def _aday_sec(
    session: Session, run: Run, adaylar: Iterable[Mapping[str, Any]]
) -> dict[str, Any] | None:
    """Koşuya karşılık gelen GitHub koşusunu seçer.

    Çekirdeğin dispatch ettiği koşular adında `[<run_id>]` taşır (workflow_dispatch `istek_id`,
    repository_dispatch `tp_run_id`): işaretli aday yalnız kendi koşusuna eşlenir, işaret
    eşleşirse olay/zaman süzgeci aranmaz. Çekirdeğin dispatch ettiği koşu (`ortam.dispatch`) YALNIZ
    kendi işaretiyle eşlenir: işaretsiz ya da `[elle]` aday (GitHub arayüzünden elle tetik, eski
    cron koşusu) zamana göre ona bağlanmaz. İşaretsiz adaylar için olay + zaman eşlemesi yalnız
    dispatch'siz koşularda (PR, push, eski kayıtlar) kalır.
    """
    dispatchli = bool((run.ortam or {}).get("dispatch"))
    kullanilan = set(
        session.scalars(
            select(Run.github_run_id).where(Run.github_run_id.is_not(None), Run.id != run.id)
        )
    )
    alt_sinir = _zaman_capasi(run) - timedelta(seconds=120)
    secilen: list[dict[str, Any]] = []
    for a in adaylar:
        if str(a.get("id")) in kullanilan:
            continue
        if a.get("event") not in _olaylar(run):
            continue
        isaret = _istek_isareti(a) if a.get("event") in _DISPATCH_OLAYLARI else None
        if isaret is not None:
            if isaret == str(run.id):
                return dict(a)
            continue  # başka bir istek / koşunun dispatch'i
        if dispatchli:
            continue  # kesin bağ: dispatch edilen koşu zamana göre eşlenmez
        olusma = parse_gh_time(a.get("created_at"))
        if run.tetik in ELLE_TETIKLER and (olusma is None or olusma < alt_sinir):
            continue
        if run.commit and run.tetik in ("pr", "push") and a.get("head_sha") != run.commit:
            continue
        if run.tetik == "pr" and run.pr_no is not None:
            prs = [p.get("number") for p in a.get("pull_requests") or [] if isinstance(p, dict)]
            if prs and run.pr_no not in prs:
                continue
        secilen.append(dict(a))
    secilen.sort(key=lambda a: str(a.get("created_at") or ""), reverse=True)
    return secilen[0] if secilen else None


def _sauce_bilgisi(
    gh: Any, artefaktlar: list[dict[str, Any]], isler: list[dict[str, Any]]
) -> dict[str, Any] | None:
    is_ = next((j for j in isler if str(j.get("name") or "").lower() == "sauce"), None)
    urls: list[str] = []
    # sauce.json (scripts/github-sauce-summary.sh): passed | failed | error (Sauce'a ulaşılamadı) |
    # atlandi. Job sonucu tek başına yetmez: altyapı hatasında job bilerek yeşil biter.
    ozet: dict[str, Any] = {}
    art = next((a for a in artefaktlar if a.get("name") == SAUCE_ARTIFACT), None)
    if art is not None:
        try:
            import json

            dosyalar = gh.artifact_files(art, ("saucectl-report.json", "sauce.json"))
            for ad, icerik in dosyalar.items():
                try:
                    veri = json.loads(icerik.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    continue
                # Yalnız artefakt kökündeki sauce.json (özet betiği); artifacts/** altındaki
                # Sauce VM çıktısı güvenilmez test çıktısıdır.
                if str(ad) == "sauce.json" and isinstance(veri, dict):
                    ozet = veri
                    if veri.get("job_url"):
                        urls.append(str(veri["job_url"]))
                else:
                    urls.extend(_urlleri_topla(veri))
        except GitHubCiError as exc:
            log.warning("sauce artefaktı okunamadı: %s", exc)
    platformlar = sauce_platformlari(ozet.get("platformlar"))
    urls.extend(i["url"] for p in platformlar for i in p["isler"])
    # Önce özetin ilk iş bağlantısı (elle turda ilk platformun ilk işi), sonra sıralı kalanlar.
    ilk = ozet.get("job_url") if isinstance(ozet.get("job_url"), str) else None
    urls = sorted({u for u in urls if SAUCE_URL_RE.fullmatch(u)})[:40]
    if ilk in urls:
        urls = [ilk, *(u for u in urls if u != ilk)]
    if is_ is None and not urls and not ozet:
        return None
    durum = ozet.get("durum")
    return {
        "url": urls[0] if urls else None,
        "urls": urls,
        "is_sonucu": (is_ or {}).get("conclusion"),
        "is_url": (is_ or {}).get("html_url"),
        "durum": durum if durum in SAUCE_DURUMLARI else None,
        "neden": temiz(ozet.get("neden"), 300) if ozet.get("neden") else None,
        # Elle Sauce turu (sauce-demo.yml): platform satırları (web Chromium/Edge, Android, iOS).
        **({"platformlar": platformlar} if platformlar else {}),
    }


SAUCE_DURUMLARI = ("passed", "failed", "error", "atlandi")
SAUCE_ETIKET_RE = re.compile(r"^[^\x00-\x1f<>]{1,60}$")


def sauce_platformlari(ham: Any) -> list[dict[str, Any]]:
    """`sauce.json` `platformlar[]` (scripts/github-sauce-tur-ozeti.py) → doğrulanmış satırlar.

    Güvenilmeyen CI çıktısıdır: platform yalnız web | android | ios, etiket kısa düz metin, durum
    bilinen küme, sayılar negatif olmayan tamsayı, iş bağlantıları yalnız `SAUCE_URL_RE`. En çok 8
    satır, satır başına 20 iş."""
    if not isinstance(ham, list):
        return []
    out: list[dict[str, Any]] = []
    for p in ham[:8]:
        if not isinstance(p, Mapping) or p.get("platform") not in SAUCE_PLATFORMLARI:
            continue
        etiket = temiz(p.get("etiket"), 60) if isinstance(p.get("etiket"), str) else None
        if not etiket or not SAUCE_ETIKET_RE.fullmatch(etiket):
            etiket = str(p["platform"])
        durum = p.get("durum") if p.get("durum") in SAUCE_DURUMLARI else "error"
        sayilar = {
            k: v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10_000 else 0
            for k in ("toplam", "gecen", "basarisiz", "atlanan")
            for v in (p.get(k),)
        }
        isler = []
        for i in (p.get("isler") or [])[:20] if isinstance(p.get("isler"), list) else []:
            if not isinstance(i, Mapping):
                continue
            url = i.get("url")
            if not isinstance(url, str) or not SAUCE_URL_RE.fullmatch(url):
                continue
            isler.append(
                {
                    "ad": temiz(i.get("ad"), 120) if isinstance(i.get("ad"), str) else None,
                    "url": url,
                    "durum": i.get("durum") if i.get("durum") in ("passed", "failed") else None,
                }
            )
        out.append(
            {
                "platform": p["platform"],
                "etiket": etiket,
                "durum": durum,
                "neden": temiz(p.get("neden"), 300) if isinstance(p.get("neden"), str) else None,
                **sayilar,
                "isler": isler,
            }
        )
    return out


def _urlleri_topla(veri: Any, derinlik: int = 0) -> list[str]:
    if derinlik > 8:
        return []
    out: list[str] = []
    if isinstance(veri, dict):
        for k, v in veri.items():
            if k == "url" and isinstance(v, str):
                out.append(v)
            else:
                out.extend(_urlleri_topla(v, derinlik + 1))
    elif isinstance(veri, list):
        for v in veri[:200]:
            out.extend(_urlleri_topla(v, derinlik + 1))
    return out


def _sec_dosya(dosyalar: Mapping[str, bytes], ad: str) -> bytes | None:
    adaylar = sorted(
        (y for y in dosyalar if y.rsplit("/", 1)[-1] == ad),
        key=lambda y: (not y.startswith("results/"), len(y)),
    )
    return dosyalar[adaylar[0]] if adaylar else None


def _artefakt_ekleri(dosyalar: Mapping[str, bytes]) -> ArtefaktEkleri:
    """GitHub artefaktındaki `error-context.md` kopyaları: triage'ın hata anı aria snapshot'ı.

    GitHub kipinde yerel koşu dizini (`run.json`, kanıt dosyaları) yoktur; snapshot içe aktarımda
    `test_result_ek.hata_baglami`'na yazılmazsa triage locator kuralı (kural 3) hiç çalışamaz.
    """
    return ArtefaktEkleri(
        {y: v for y, v in dosyalar.items() if y.rsplit("/", 1)[-1] == ERROR_CONTEXT_AD}
    )


# Sonuç artefaktından rapor dışı okunan ek dosyalarının ad kalıpları: hata anı bağlamı (0015) ve
# yeşil koşunun sayfa başına aria snapshot'ları (0016).
EK_KALIPLARI = (ERROR_CONTEXT_AD, *ARIA_DOSYA_KALIPLARI)
ARIA_KAYNAK_INGEST = "github_artefakt"
ARIA_KAYNAK_GERI_DOLDURMA = "github_artefakt_geri_doldurma"


def aria_kaydet(
    session: Session, run: Run, dosyalar: Mapping[str, bytes], kaynak: str = ARIA_KAYNAK_INGEST
) -> dict[str, int]:
    """Artefakttaki `<sayfa>.aria.yml` dosyalarını `run_aria`'ya yazar (GitHub kipi, 0016).

    GitHub kipinde yerel koşu dizini yoktur; locator onarımının son yeşil aria kanıtı
    (`repair.service.aria_kaniti`) bu kopyayı okur. İdempotent: koşuda aynı yol zaten varsa
    yeniden yazılmaz. {bulunan, eklenen} döner.
    """
    adaylar = aria_dosyalari(dosyalar)
    if not adaylar:
        return {"bulunan": 0, "eklenen": 0}
    var = set(session.scalars(select(RunAria.yol).where(RunAria.run_id == run.id)))
    eklenen = 0
    for yol, metin in adaylar:
        if yol in var:
            continue
        session.add(
            RunAria(
                run_id=run.id,
                yol=yol,
                ad=yol.rsplit("/", 1)[-1],
                icerik=metin,
                boyut=len(metin.encode("utf-8")),
                kaynak=kaynak,
            )
        )
        eklenen += 1
    session.flush()
    return {"bulunan": len(adaylar), "eklenen": eklenen}


def _sonuc_artefakti(run: Run) -> tuple[Any, Mapping[str, Any]]:
    if run.kaynak != "github" or not run.github_run_id:
        raise CiError("koşu GitHub kaynaklı değil ya da GitHub koşu kimliği yok")
    gh = kosu_github(run)
    art = next(
        (a for a in gh.artifacts(run.github_run_id) if a.get("name") == RESULTS_ARTIFACT), None
    )
    if art is None:
        raise CiError(f"'{RESULTS_ARTIFACT}' artefaktı yok")
    return gh, art


def github_aria_doldur(session: Session, run: Run, isteyen: str = "system") -> dict[str, Any]:
    """Önceden içe aktarılmış GitHub koşusunun aria snapshot'larını artefakttan geri doldurur.

    0016 öncesi içe aktarılan koşular için (artefakt GitHub'da saklama süresi içindeyken).
    Yalnızca core-worker'da çalışır (GitHub kimlik bilgisi). İdempotent: var olan yollar yeniden
    yazılmaz. Denetim kaydı `ci.aria_snapshots_backfilled`.
    """
    gh, art = _sonuc_artefakti(run)
    dosyalar = gh.artifact_files(art, (), ARIA_DOSYA_KALIPLARI)
    sonuc = aria_kaydet(session, run, dosyalar, kaynak=ARIA_KAYNAK_GERI_DOLDURMA)
    audit_on_commit(
        session,
        isteyen,
        "ci.aria_snapshots_backfilled",
        f"run:{run.id}",
        {"github_run_id": run.github_run_id, **sonuc},
    )
    return {"run_id": str(run.id), "github_run_id": run.github_run_id, **sonuc}


def github_hata_baglami_doldur(session: Session, run: Run) -> dict[str, Any]:
    """Önceden içe aktarılmış GitHub koşusunun hata bağlamını artefakttan yeniden okur.

    0015 öncesi içe aktarılan koşular için (artefakt GitHub'da saklama süresi içindeyken).
    Test satırları yeniden yazılmaz; yalnızca boş `hata_baglami` doldurulur.
    """
    gh, art = _sonuc_artefakti(run)
    dosyalar = gh.artifact_files(art, ("results.json",), (ERROR_CONTEXT_AD,))
    ayr = parse_reports(
        None, _sec_dosya(dosyalar, "results.json"), ekler=_artefakt_ekleri(dosyalar)
    )
    bulunan = sum(1 for t in ayr.testler if t.hata_baglami)
    n = hata_baglami_doldur(session, run, ayr)
    audit_on_commit(
        session,
        "system",
        "ci.failure_context_backfilled",
        f"run:{run.id}",
        {"github_run_id": run.github_run_id, "bulunan": bulunan, "guncellenen": n},
    )
    return {"run_id": str(run.id), "bulunan": bulunan, "guncellenen": n}


# ci-meta.json'dan koşu kaydına alınan alanlar (portal özeti; `.github/CI.md` "ci-meta.json").
CI_META_ALANLARI = (
    "tetik",
    "sha",
    "event",
    "run_id",
    "job",
    "ref",
    "durum",
    "hata",
    "exit_code",
    "playwright",
)


def _ci_meta(ham: bytes | None, uyarilar: list[str]) -> dict[str, Any]:
    if not ham:
        return {}
    import json

    try:
        m = json.loads(ham.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        uyarilar.append("ci-meta.json okunamadı.")
        return {}
    return m if isinstance(m, dict) else {}


def _gh_kosu_dizini(yerel: Mapping[str, Any], results_kok: Any) -> tuple[KosuDizini | None, str]:
    """Yerel kopya varsa: (results.json'daki runner yollarını kopyaya eşleyen dizin, ek öneki).

    `results_kok` (ci-meta.json) ek yollarının runner'daki köküdür; artefakt kökü (results.json'ın
    dizini) ona karşılık gelir. Ek yolları önce o köke, sonra öneke göre koşu dizinine göreli olur.
    """
    if yerel.get("durum") not in ("indirildi", "mevcut") or not isinstance(results_kok, str):
        return None, ""
    p = github_artifacts.yol(yerel.get("dizin"))
    json_rel = (yerel.get("yollar") or {}).get("json")
    if p is None or not isinstance(json_rel, str) or not results_kok.startswith("/"):
        return None, ""
    onek = PurePosixPath(json_rel).parent.as_posix()
    return KosuDizini(results_kok.rstrip("/") or "/", p / onek), onek


def _github_yerel(
    session: Session,
    gh: Any,
    artefaktlar: Sequence[Mapping[str, Any]],
    gh_dizin: str | None,
    sonuc_zip: bytes | None = None,
) -> dict[str, Any]:
    """GitHub artefaktlarının yerel kopyasını hazırlar (bkz. `github_artifacts`); saklama dışına
    düşen eski kopyaların koşu kayıtlarını `budandi` yapar. Hata alımı düşürmez."""
    if gh_dizin is None:
        return {"dizin": None, "durum": "hata", "hata": "GitHub koşu kimliği yok", "yollar": {}}
    sonuc = github_artifacts.hazirla(gh, artefaktlar, gh_dizin, sonuc_zip=sonuc_zip)
    if sonuc["durum"] == "indirildi":
        try:
            silinen = github_artifacts.budama(koru=(gh_dizin,))
        except Exception:  # saklama hatası alımı düşürmez
            log.exception("GitHub artefakt kopyaları budanamadı")
            silinen = []
        if silinen:
            # Yerel kopya dizini kurulum diskinde ortaktır: budama her projenin koşusunu
            # etkileyebilir → işaretleme kurulu tüm projelerde (açık pid listesiyle).
            pidler = sorted({mevcut_pid(), *kurulu_projeler(session.connection())})
            session.execute(
                text(
                    "UPDATE run SET artefaktlar = jsonb_set(artefaktlar, '{github_yerel,durum}', "
                    "'\"budandi\"') WHERE project_id = ANY(:pidler) "
                    "AND artefaktlar->'github_yerel'->>'dizin' = ANY(:d)"
                ),
                {"d": silinen, "pidler": pidler},
            )
    return {k: v for k, v in sonuc.items() if k != "indirilen"}


def github_artefakt_indir(session: Session, run: Run, isteyen: str = "system") -> dict[str, Any]:
    """Önceden içe aktarılmış GitHub koşusunun artefaktlarını yerel kopyaya alır (geri doldurma).

    Yerel kopya özelliğinden önce alınan koşular için (artefakt GitHub'da saklama süresi
    içindeyken). Yalnızca core-worker'da çalışır (GitHub kimlik bilgisi + yazılabilir volume).
    İdempotent: kopya varsa indirme yapılmaz. Test satırları yeniden yazılmaz. Denetim kaydı
    `ci.github_artifacts_mirrored`.
    """
    if run.kaynak != "github" or not run.github_run_id:
        raise CiError("koşu GitHub kaynaklı değil ya da GitHub koşu kimliği yok")
    a = run.artefaktlar or {}
    gh_bilgi = a.get("github") if isinstance(a.get("github"), dict) else {}
    gh_dizin = github_artifacts.dizin_adi(run.github_run_id, gh_bilgi.get("deneme"))
    gh = kosu_github(run)
    artefaktlar = [] if github_artifacts.mevcut(gh_dizin) else gh.artifacts(run.github_run_id)
    yerel = _github_yerel(session, gh, artefaktlar, gh_dizin)
    run.artefaktlar = {**a, "github_yerel": yerel}
    audit_on_commit(
        session,
        isteyen,
        "ci.github_artifacts_mirrored",
        f"run:{run.id}",
        {"github_run_id": run.github_run_id, "durum": yerel["durum"], "dizin": yerel["dizin"]},
    )
    return {"run_id": str(run.id), "github_run_id": run.github_run_id, **yerel}


def github_ingest(session: Session, run: Run, wr: Mapping[str, Any]) -> str:
    """Tamamlanmış GitHub workflow koşusunu koşu kaydına işler."""
    gh = kosu_github(run)
    artefaktlar = gh.artifacts(wr["id"])
    isler = gh.jobs(wr["id"])
    uyarilar: list[str] = []
    ayr: Ayristirma | None = None
    meta: dict[str, Any] = {}
    dosyalar: Mapping[str, bytes] = {}
    # 009: uygulama iş akışının artefaktı `<job>-results` (Surefire TEST-*.xml + ci-meta.json).
    # 011: web + Java iş akışı (`web-java.yml`) da aynı düzendedir (`web-java-results`).
    java = java_kosusu_mu(run)
    art_adi = gh_sonuc_artefakti(run)
    surefire: dict[str, bytes] = {}
    surefire_uyari: list[str] = []
    sonuc_art = next((a for a in artefaktlar if a.get("name") == art_adi), None)
    gh_dizin = github_artifacts.dizin_adi(wr.get("id"), wr.get("run_attempt"))
    yerel_kopya = None if java else github_artifacts.mevcut(gh_dizin)
    sonuc_zip: bytes | None = None
    okundu = False
    if sonuc_art is None:
        uyarilar.append(f"'{art_adi}' artefaktı yok (testler no-op olabilir).")
    else:
        try:
            adlar = ("junit.xml", "results.json", "ci-meta.json")
            dosyalar = None
            if yerel_kopya is not None:
                # Yeniden alım (iş yeniden denemesi): yerel kopya varsa yeniden indirilmez. Kopya
                # okunamazsa (ör. budama sildi) zip'e düşülür; yerel kopya alımı düşürmez.
                try:
                    dosyalar = github_artifacts.disk_dosyalari(yerel_kopya, adlar, EK_KALIPLARI)
                except OSError as exc:
                    log.warning("yerel artefakt kopyası okunamadı, indiriliyor: %s", exc)
                    dosyalar = None
                # os.walk hataları yutar: kopya okuma sırasında silindiyse sonuç boş/eksik gelir.
                if (
                    dosyalar is None
                    or github_artifacts.mevcut(gh_dizin) is None
                    or not any(
                        k.rsplit("/", 1)[-1] in ("junit.xml", "results.json") for k in dosyalar
                    )
                ):
                    dosyalar = None
                    yerel_kopya = None
            if dosyalar is None:
                sonuc_zip = gh.artifact_zip(sonuc_art)
                dosyalar = _zip_dosyalari(sonuc_zip, adlar, EK_KALIPLARI)
                if java:
                    # Surefire raporları ek değil rapordur: kendi boyut/sayı sınırı + uyarı.
                    surefire, surefire_uyari = surefire_dosyalari(sonuc_zip)
            okundu = True
        except GitHubCiError as exc:
            uyarilar.append(str(exc))
    # Raporların yerel kopyası (portal GitHub'a gitmeden açar); ayrıştırma için indirilen zip
    # yeniden kullanılır. Hata alımı düşürmez.
    # Uygulama artefaktı yerel kopya düzeninde (`test-local-results`) değildir: zip verilmez.
    yerel = _github_yerel(session, gh, artefaktlar, gh_dizin, None if java else sonuc_zip)
    sonuc_zip = None  # büyük zip bellekte tutulmaz
    if okundu:
        ham_meta = _sec_dosya(dosyalar, "ci-meta.json")
        m = _ci_meta(ham_meta, uyarilar)
        meta = {k: temiz(m.get(k), 200) for k in CI_META_ALANLARI if m.get(k) not in (None, "")}
        kosu_dizini, ek_onek = _gh_kosu_dizini(yerel, m.get("results_kok"))
        if java:
            ayr = surefire_ayristir(surefire, surefire_uyari)
        else:
            ayr = parse_reports(
                _sec_dosya(dosyalar, "junit.xml"),
                _sec_dosya(dosyalar, "results.json"),
                kosu_dizini=kosu_dizini,
                ekler=_artefakt_ekleri(dosyalar),
            )
        if ek_onek:
            # Ek yolları sonuç köküne göreli → koşu (yerel kopya) dizinine göreli.
            for t in ayr.testler:
                for e in t.ekler:
                    e["yol"] = f"{ek_onek}/{e['yol']}"
        # Sauce turu yalnız JUnit üretir (Playwright JSON'u Sauce VM'inde kalır): eksik JSON uyarısı
        # kullanıcıya gösterilmez.
        uyarilar.extend(
            u
            for u in ayr.uyarilar
            if not (run.tetik == SAUCE_TETIK and u.startswith("JSON rapor (results.json)"))
        )
    if wr.get("head_sha") and SHA_RE.fullmatch(str(wr["head_sha"])):
        run.commit = str(wr["head_sha"])
    sayac = record_results(session, run, ayr) if ayr is not None else sayilar([])
    # Yeşil koşunun sayfa başına aria snapshot'ları: GitHub kipinde onarımın son yeşil kanıtı.
    aria_kayit = aria_kaydet(session, run, dosyalar)
    sauce = _sauce_bilgisi(gh, artefaktlar, isler)
    html = str(wr.get("html_url") or "") or None
    sonuc = GITHUB_SONUC.get(str(wr.get("conclusion") or ""), "error")
    run.artefaktlar = {
        **(run.artefaktlar or {}),
        "ci_url": html,
        "rapor_url": f"{html}#artifacts" if html and sonuc_art else None,
        "allure_url": f"{html}#artifacts" if html and sonuc_art else None,
        "github": {
            "run_id": wr.get("id"),
            "olay": wr.get("event"),
            "conclusion": wr.get("conclusion"),
            "deneme": wr.get("run_attempt"),
            "isler": [
                {
                    "ad": temiz(j.get("name"), 100),
                    "sonuc": j.get("conclusion"),
                    "url": j.get("html_url"),
                }
                for j in isler[:30]
            ],
            "artefaktlar": [
                {
                    "ad": temiz(a.get("name"), 100),
                    "id": a.get("id"),
                    "boyut": a.get("size_in_bytes"),
                }
                for a in artefaktlar[:30]
            ],
            "meta": meta,
            "aria_dosya": aria_kayit["bulunan"],
        },
        "sauce": sauce,
        "github_yerel": yerel,
        "raporlar": ayr.raporlar if ayr else {"junit": False, "json": False},
        "istatistik": ayr.istatistik if ayr else {},
        "uyarilar": uyarilar[:20],
        "sayilar": sayac,
    }
    bas = parse_gh_time(wr.get("run_started_at")) or parse_gh_time(wr.get("created_at"))
    son = parse_gh_time(wr.get("updated_at"))
    if bas is not None:
        run.baslama = bas
    sure = int((son - bas).total_seconds() * 1000) if bas and son and son >= bas else None
    _bitir(session, run, sonuc, sure_ms=sure)
    return sonuc


REPO_YOK_HATA = "GitHub deposu bağlı değil (projede GITHUB_REPO yok); koşu yapılamaz"


def _repo_yoksa_kapat(engine: Engine, run_id: uuid.UUID) -> bool:
    """B8/B21: koşunun deposu bağlı değilse (GitHub kipi, `GITHUB_REPO` yok) yeniden denemek hep
    aynı hatayı verir (yoklama işi 5 denemede `failed` oluyordu): koşu bir kez, açık nedenle
    kapanır ve iş başarıyla biter. Kapattıysa True."""
    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = _kilitle(session, run_id)
        if run is None or run.sonuc in BITMIS:
            return False
        if services.repo_bagli((run.ortam or {}).get("depo") or ""):
            return False
        _bitir(session, run, "error", hata=REPO_YOK_HATA)
    log.warning("koşu %s kapatıldı: %s", run_id, REPO_YOK_HATA)
    return True


def github_poll(engine: Engine, run_id: uuid.UUID, tur: int) -> dict[str, Any]:
    """`ci.github_poll`: koşuyu bul → bitene kadar bekle → artefaktları al → PR yorumu."""
    aralik = _int_env("TP_CI_GITHUB_POLL_S", 30)
    if _repo_yoksa_kapat(engine, run_id):
        return {"durum": "atlandi", "neden": "repo_yok"}
    _dispatch(engine, run_id)  # kendi işlemlerinde: aşağıdaki arama hatası dispatch'i geri almaz
    pr_no: int | None = None
    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = _kilitle(session, run_id)
        if run is None:
            return {"durum": "atlandi"}
        if run.sonuc in BITMIS:
            # Alım yapılmış; PR yorumu kesin hatayla kaldıysa işin yeniden denemesi onu tamamlar.
            alindi: dict[str, Any] = {"durum": "atlandi", "sonuc": run.sonuc}
            pr_no = run.pr_no if run.kaynak == "github" else None
        else:
            gh = kosu_github(run)
            if not run.commit and (run.ortam or {}).get("ref") and run.tetik in ("pr", "push"):
                run.commit = kosu_forge(run).head_sha((run.ortam or {}).get("ref"))
            wr: dict[str, Any] | None = None
            if run.github_run_id:
                wr = gh.workflow_run(run.github_run_id)
            else:
                adaylar: list[dict[str, Any]] = []
                for olay in _olaylar(run):
                    adaylar += gh.workflow_runs(
                        head_sha=run.commit if run.tetik in ("pr", "push") else None,
                        event=olay,
                        **gh_is_akisi(run),
                    )
                wr = _aday_sec(session, run, adaylar)
                if wr is not None:
                    run.github_run_id = str(wr["id"])
                    run.artefaktlar = {**(run.artefaktlar or {}), "ci_url": wr.get("html_url")}
            if wr is not None and wr.get("status") == "completed":
                sonuc = github_ingest(session, run, wr)
                alindi = {"durum": sonuc, "github_run_id": run.github_run_id}
                pr_no = run.pr_no
            else:
                alindi = _bekle(session, run, wr, tur, aralik)
    # PR yorumu koşu kaydı commit edildikten SONRA, ayrı işlemlerde: yorum hatası alımı geri almaz.
    if pr_no is not None:
        _pr_yorumu_yaz(engine, run_id, alindi)
    return alindi


def _pr_yorumu_yaz(engine: Engine, run_id: uuid.UUID, alindi: dict[str, Any]) -> None:
    alindi["pr_yorumu"] = post_pr_comment(engine, run_id)
    if alindi["pr_yorumu"] == "hata":
        # Koşu kaydı commit edildi; iş yeniden denenince yalnızca yorum tekrar denenir.
        raise GitHubCiError("PR yorumu yazılamadı (koşu sonucu kaydedildi; yeniden denenecek)")


def _bekle(
    session: Session, run: Run, wr: Mapping[str, Any] | None, tur: int, aralik: int
) -> dict[str, Any]:
    """GitHub koşusu sürüyor: `running` yap, süre sınırını denetle, sonraki yoklamayı planla."""
    if wr is not None and run.sonuc != "running":
        run.sonuc = "running"
        run.baslama = parse_gh_time(wr.get("run_started_at")) or services.now()
        _etkinlik(session.connection(), run, github_run_id=run.github_run_id)
    # Gece koşusu da dispatch edilir (GitHub cron'u beklenmez): tüm tetiklerde aynı süre sınırı.
    # Dispatch'ten sonra koşu GitHub'da `TP_CI_GITHUB_BULMA_S` (varsayılan 1 saat) içinde
    # görünmezse beklemek anlamsızdır (iş akışı yok / dispatch kayboldu): koşu erken kapanır.
    sinir = _int_ayar("TP_CI_GITHUB_TIMEOUT_S", 5400)
    bulma = _int_env("TP_CI_GITHUB_BULMA_S", 3600)
    gecen = services.now() - _zaman_capasi(run)
    if wr is None and (run.ortam or {}).get("dispatch") and gecen > timedelta(seconds=bulma):
        _bitir(
            session,
            run,
            "error",
            hata=(
                f"GitHub koşusu dispatch'ten sonra {bulma} sn içinde bulunamadı "
                f"(istek_id={run.id}); iş akışını ve GitHub Actions kuyruğunu kontrol edin."
            ),
        )
        return {"durum": "error"}
    if gecen > timedelta(seconds=sinir):
        neden = "GitHub koşusu bitmedi" if wr is not None else "GitHub koşusu bulunamadı"
        _bitir(session, run, "error", hata=f"{neden} ({sinir} sn süre sınırı aşıldı).")
        return {"durum": "error"}
    jobq.enqueue(
        session.connection(),
        JOB_GITHUB_POLL,
        {"run_id": str(run.id), "tur": tur + 1},
        idempotency_key=f"ci.github_poll:{run.id}:{tur + 1}",
        run_after=services.now() + timedelta(seconds=aralik),
    )
    return {"durum": "bekleniyor", "tur": tur + 1, "github_run_id": run.github_run_id}


# ------------------------------------------------------------------------------ PR yorumu

PR_YORUM_ISARETI = "<!-- testing-probe:ci-sonucu -->"
_SONUC_ETIKETI = {"passed": "geçti", "failed": "kaldı", "error": "hata (sonuç alınamadı)"}


def pr_comment_body(run: Run) -> str:
    """GitHub PR koşusunun sonucu (§8.5): dil/check başlığı (OPS-L3), koşunun check'inin
    (`gh_check_adi`) sonucu, sayılar, GitHub ve Sauce bağlantıları.

    Yalnızca doğrulanmış bağlantılar yazılır (Sauce: `SAUCE_URL_RE`; GitHub: koşunun `html_url`'i).
    Sauce job sayfası video ve log'u barındırır.
    """
    a = run.artefaktlar or {}
    gh = a.get("github") if isinstance(a.get("github"), dict) else {}
    sayac = a.get("sayilar") if isinstance(a.get("sayilar"), dict) else {}
    sauce = a.get("sauce") if isinstance(a.get("sauce"), dict) else None
    isler = {
        str(j.get("ad") or "").lower(): j for j in gh.get("isler") or [] if isinstance(j, dict)
    }
    check = gh_check_adi(run)
    platform, dil = kosu_platformu(run), kosu_dili(run)
    yerel = isler.get(check) or {}
    satirlar = [
        PR_YORUM_ISARETI,
        f"### Testing Probe — CI sonucu: {_SONUC_ETIKETI.get(run.sonuc, run.sonuc)}",
        # OPS-L3: aynı PR'da kardeş koşuların (TS / Java) yorumları ayırt edilsin.
        f"**{platform} · {platformlar.DIL_ETIKETI.get(dil, dil)} "
        f"({platformlar.cati(platform, dil)}) · check `{check}`**",
        "",
        f"- Commit: `{(run.commit or '')[:12]}` · tetik: `{run.tetik}`",
        f"- {check}: "
        + str(yerel.get("sonuc") or "—")
        + (
            f" — {sayac.get('toplam', 0)} test: {sayac.get('gecen', 0)} geçti, "
            f"{sayac.get('basarisiz', 0)} kaldı, {sayac.get('flaky', 0)} flaky, "
            f"{sayac.get('atlanan', 0)} atlandı"
            if sayac
            else ""
        ),
    ]
    if a.get("ci_url"):
        satirlar.append(f"- GitHub Actions koşusu: {a['ci_url']}")
    if sauce:
        satirlar.append(f"- Sauce Labs job'u: {sauce.get('is_sonucu') or '—'}")
        urls = [
            u for u in sauce.get("urls") or [] if isinstance(u, str) and SAUCE_URL_RE.fullmatch(u)
        ]
        for u in urls[:5]:
            satirlar.append(f"  - Sauce oturumu (video + log): {u}")
        if not urls:
            satirlar.append("  - Sauce oturum bağlantısı raporda yok (video/log okunamadı).")
    else:
        satirlar.append("- Sauce Labs: bu koşuda Sauce job'u yok ya da sonucu okunamadı.")
    satirlar += ["", "_AI'sız CI; sonuç çekirdek tarafından GitHub API'den alındı._"]
    return "\n".join(satirlar)


def post_pr_comment(engine: Engine, run_id: uuid.UUID) -> str:
    """PR koşusunun sonucunu PR'a bir kez yorum olarak yazar (`external_ref`, idempotent).

    Akış `_dispatch` ile aynı: (1) `intent` commit; (2) `forge.comment_pr` (işlem dışında);
    (3) `created` + denetim. Kesin hatada `hata` yazılır ve `ci.github_poll` yeniden denenir (koşu
    zaten bitmiş olduğundan yalnızca yorum tekrar denenir);
    yanıt belirsizse (istek ulaşmış olabilir) kör tekrar yapılmaz. Yorum hatası koşuyu etkilemez.
    """
    key = f"github:pr_comment:{run_id}"
    with Session(engine, expire_on_commit=False) as session, session.begin():
        run = session.get(Run, run_id)
        if run is None or run.pr_no is None or run.kaynak != "github" or run.sonuc not in BITMIS:
            return "yok"
        ref = session.scalar(
            select(ExternalRef).where(ExternalRef.idempotency_key == key).with_for_update()
        )
        if ref is not None and (ref.durum == "created" or ref.hata is None):
            return "zaten"
        if ref is None:
            ref = ExternalRef(
                entity_turu="run",
                entity_id=run.id,
                sistem="github",
                idempotency_key=key,
                durum="intent",
            )
            session.add(ref)
        ref.hata = None
        pr_no = run.pr_no
        govde = pr_comment_body(run)
        # 0046: yorum koşunun deposundaki PR'a (numara depolar arasında çakışır).
        yorum_depo, yorum_platform = kosu_deposu(run), kosu_platformu(run)
    try:
        services.forge(yorum_depo, yorum_platform).comment_pr(pr_no, govde)
    except Exception as exc:
        log.warning("PR #%s yorumu yazılamadı (koşu %s): %s", pr_no, run_id, exc)
        if not _belirsiz_hata(exc):
            with Session(engine, expire_on_commit=False) as session, session.begin():
                ref = session.scalar(select(ExternalRef).where(ExternalRef.idempotency_key == key))
                if ref is not None and ref.durum == "intent":
                    ref.hata = temiz(exc, 500) or type(exc).__name__
        return "hata"
    with Session(engine, expire_on_commit=False) as session, session.begin():
        ref = session.scalar(
            select(ExternalRef).where(ExternalRef.idempotency_key == key).with_for_update()
        )
        if ref is not None:
            ref.durum = "created"
            ref.external_key = f"pr:{pr_no}"
        audit_on_commit(session, "system", "ci.pr_comment", f"run:{run_id}", {"pr_no": pr_no})
    return "yazildi"


# =============================================================================== gece


def nightly_saati() -> time | None:
    ham = (ayar("TP_CI_NIGHTLY_SAAT") or "02:00").strip().lower()
    if ham in ("", "0", "kapali", "off", "none"):
        return None
    m = re.match(r"^(\d{1,2}):(\d{2})$", ham)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        log.warning("geçersiz TP_CI_NIGHTLY_SAAT=%r; 02:00 kullanılıyor", ham)
        return time(2, 0)
    return time(int(m.group(1)), int(m.group(2)))


def next_nightly(simdi: datetime, saat: time) -> tuple[str, datetime]:
    """`simdi`'den sonraki ilk gece koşusu: (Istanbul tarihi, UTC zamanı)."""
    tz = _istanbul()
    yerel = simdi.astimezone(tz)
    aday = datetime.combine(yerel.date(), saat, tzinfo=tz)
    if aday <= yerel:
        aday = datetime.combine(yerel.date() + timedelta(days=1), saat, tzinfo=tz)
    return aday.date().isoformat(), aday.astimezone(UTC)


def plan_nightly(conn: Connection, simdi: datetime | None = None) -> uuid.UUID | None:
    """Sonraki gece işini planlar (idempotent: `ci.nightly:<tarih>`)."""
    saat = nightly_saati()
    if saat is None:
        return None
    tarih, zaman = next_nightly(simdi or services.now(), saat)
    return jobq.enqueue(
        conn,
        JOB_NIGHTLY,
        {"tarih": tarih},
        idempotency_key=f"{JOB_NIGHTLY}:{tarih}",
        run_after=zaman,
    )


def nightly_gecikme_siniri() -> timedelta:
    """Gece işi planlanan saatten bu kadar geç koşarsa koşu açılmaz (`TP_CI_NIGHTLY_GEC_S`)."""
    return timedelta(seconds=_int_ayar("TP_CI_NIGHTLY_GEC_S", 3 * 3600))


def _gece_plan_zamani(tarih: str) -> datetime | None:
    saat = nightly_saati()
    try:
        gun = datetime.strptime(tarih, "%Y-%m-%d").date()
    except ValueError:
        return None
    if saat is None:
        return None
    return datetime.combine(gun, saat, tzinfo=_istanbul()).astimezone(UTC)


def nightly_job(engine: Engine, tarih: str) -> dict[str, Any]:
    # Zincir önce ve AYRI işlemde planlanır: koşu açılamasa (DB/CiError, tüm denemeler) da ertesi
    # günün işi kalıcıdır (idempotent anahtar `ci.nightly:<tarih>`; tekrar planlama çift açmaz).
    with engine.begin() as conn:
        plan_nightly(conn, services.now() + timedelta(minutes=1))
    # B21: GitHub kipinde varsayılan deposu bağlı olmayan projede koşu açılmaz (her gece
    # "GITHUB_REPO gerekli" ile `error` koşu üretiyordu). Zincir yukarıda planlandı: depo
    # bağlanınca ertesi gece koşar. Ayrı depolu platform koşuları kendi depolarıyla sürer.
    # Gecikme denetiminden önce: deposuz projede her gece `ci.nightly_skipped` gürültüsü olmasın.
    if not services.repo_bagli():
        log.info("gece koşusu atlandı: %s — projede GitHub deposu bağlı değil", tarih)
        platformlar_ = _platform_gece_kosulari(
            engine, isteyen="system:gece", anahtar_koku=f"nightly:{tarih}"
        )
        return {
            "run_id": None,
            "yeni": False,
            "atlandi": "repo_yok",
            **({"platform_kosulari": platformlar_} if platformlar_ else {}),
        }
    # Worker uzun süre kapalı kaldıysa kaçırılmış günün işi saatler sonra koşar (canlı: 13 Kas işi
    # 22:54'te). Gecenin koşusu gündüz başlamasın: geç kalan gün atlanır (ertesi gün planlı).
    plan = _gece_plan_zamani(tarih)
    gecikme = services.now() - plan if plan is not None else None
    if gecikme is not None and gecikme > nightly_gecikme_siniri():
        # B19: atlama sessiz kalmasın — uyarı logu + denetim kaydı (Denetim ekranında görünür).
        log.warning(
            "gece koşusu atlandı: %s işi planlanan saatten %d dk geç koştu (sınır %d dk; "
            "worker o saatte işi almadı — worker logunu inceleyin)",
            tarih,
            int(gecikme.total_seconds() // 60),
            int(nightly_gecikme_siniri().total_seconds() // 60),
        )
        _gece_atlandi_kaydi(engine, tarih, "gec_kaldi", gecikme_s=int(gecikme.total_seconds()))
        return {
            "run_id": None,
            "yeni": False,
            "atlandi": "gec_kaldi",
            "gecikme_s": int(gecikme.total_seconds()),
        }
    with Session(engine, expire_on_commit=False) as session, session.begin():
        # GitHub kipinde koşu `workflow_dispatch` (`tetik=nightly`, `istek_id=<run_id>`) ile
        # başlatılır (`_dispatch`, ilk yoklama turunda); local kipte `dispatch` yok sayılır.
        sonuc = _enqueue(
            session,
            None,
            "nightly",
            isteyen="system:gece",
            anahtar=f"nightly:{tarih}",
            dispatch=True,
        )
    # Platform depoları (0046, kullanıcı kararı 2): ayrı depoya bağlı her etkin platformun gece
    # koşusu kendi deposunda, kendi iş akışıyla ayrı tetiklenir; sonuçlar platform bazlı görünür
    # (`run.ortam.platform` + `run.ortam.depo`). Biri açılamazsa diğerleri etkilenmez.
    platformlar_ = _platform_gece_kosulari(
        engine, isteyen="system:gece", anahtar_koku=f"nightly:{tarih}"
    )
    return {
        "run_id": str(sonuc["run_id"]) if sonuc["run_id"] else None,
        "yeni": sonuc["yeni"],
        **({"platform_kosulari": platformlar_} if platformlar_ else {}),
    }


def _gece_atlandi_kaydi(engine: Engine, tarih: str, neden: str, **ozet: Any) -> None:
    """Atlanan gece koşusunun denetim kaydı (`ci.nightly_skipped`); yazılamazsa iş düşmez."""
    try:
        with Session(engine) as session, session.begin():
            audit_on_commit(
                session,
                "system:gece",
                "ci.nightly_skipped",
                f"nightly:{tarih}",
                {"tarih": tarih, "neden": neden, **ozet},
            )
    except Exception:
        log.exception("gece koşusu atlama kaydı yazılamadı (%s)", tarih)


def _platform_gece_kosulari(
    engine: Engine, *, isteyen: str, anahtar_koku: str | None, tetik: str = "nightly"
) -> list[dict[str, Any]]:
    """Ayrı depoya bağlı her etkin uygulama platformu için script'siz paket koşusu (her biri kendi
    işleminde). `anahtar_koku` verilirse tetik anahtarı `<kök>:<platform>@<depo>` (idempotent)."""
    try:
        hedefler = depolar.ayri_depolu_platformlar()
    except Exception as exc:  # config okunamadı: varsayılan deponun koşusu yine açıldı
        log.warning("platform depoları okunamadı; platform gece koşuları atlandı: %s", exc)
        return []
    out: list[dict[str, Any]] = []
    for platform, depo in hedefler:
        try:
            with Session(engine, expire_on_commit=False) as session, session.begin():
                s = _enqueue(
                    session,
                    None,
                    tetik,
                    isteyen=isteyen,
                    anahtar=f"{anahtar_koku}:{platform}" if anahtar_koku else None,
                    dispatch=True,
                    platform=platform,
                    depo=depo,
                )
            out.append(
                {
                    "platform": platform,
                    "depo": depo,
                    "run_id": str(s["run_id"]) if s["run_id"] else None,
                    "job_id": str(s["job_id"]) if s.get("job_id") else None,
                    "yeni": s["yeni"],
                }
            )
        except Exception as exc:  # tek deponun hatası diğer depoları durdurmaz
            log.warning("%s gece koşusu (%s, %s) açılamadı: %s", tetik, platform, depo, exc)
            out.append({"platform": platform, "depo": depo, "run_id": None, "hata": str(exc)[:300]})
    return out


# =============================================================================== okuma


def _url(run_id: uuid.UUID, rel: str | None, dizin: str | None) -> str | None:
    if not rel or not dizin:
        return None
    return f"/api/artifacts/runs/{run_id}/{rel}"


def _html_index(rel: str | None) -> str | None:
    return f"{rel.rstrip('/')}/index.html" if rel else None


def _imzali_url(run_id: uuid.UUID, rel: str | None, dizin: str | None) -> str | None:
    """Sandbox'lı HTML raporu için imzalı, süreli bağlantı (bkz. `artifacts`); oturum sırrı
    yoksa oturumlu yol."""
    if not rel or not dizin:
        return None
    from tp_core.features.ci import artifacts

    onek = artifacts.imzali_onek(run_id, _time.time())
    return f"{onek}{rel}" if onek else _url(run_id, rel, dizin)


# Maskeli görünüm (specs/012-rol-yetki §2): `run.artifacts` izni olmayan roller (auditor, viewer).
# Artefakt bağlantıları (imzalı rapor dahil), ham çıktı ve dış sistem bağlantıları çıkarılır.
_MASKE_SILINEN: Final = frozenset({"stdout", "stderr"})


def _url_alani(anahtar: str) -> bool:
    k = anahtar.lower()
    return k == "url" or k.endswith("_url") or k.endswith("url") or k == "urls"


def _maskele_deger(deger: Any) -> Any:
    if isinstance(deger, Mapping):
        out: dict[str, Any] = {}
        for k, v in deger.items():
            if k in _MASKE_SILINEN:
                continue
            if _url_alani(str(k)):
                out[k] = None
            elif k == "ekler" and isinstance(v, list):
                out[k] = []
            else:
                out[k] = _maskele_deger(v)
        return out
    if isinstance(deger, list):
        return [_maskele_deger(v) for v in deger]
    return deger


def maskele_kosu(kosu: Mapping[str, Any]) -> dict[str, Any]:
    """Koşu yanıtının maskeli kopyası: her düzeydeki `*url` alanı boşalır, ekler boş liste,
    `stdout`/`stderr` çıkarılır, `artefakt_kok` boşalır; `maskeli: true` işaretlenir."""
    out = _maskele_deger(kosu)
    out["artefakt_kok"] = None
    out["maskeli"] = True
    return out


def _depo_alanlari(depo: str, onbellek: dict[str, str]) -> dict[str, str]:
    """`depo` + `depo_adi` (gösterim; config okunamazsa kimlik). Liste başına depo adı bir kez."""
    if depo not in onbellek:
        try:
            onbellek[depo] = depolar.depo_adi(depo)
        except Exception:  # yalnız gösterim
            onbellek[depo] = depo
    return {"depo": depo, "depo_adi": onbellek[depo]}


def serialize_runs(
    session: Session, runs: Sequence[Run], *, artefakt: bool
) -> list[dict[str, Any]]:
    """Koşu özetleri. `artefakt=False` → maskeli görünüm (çağıran rolün `run.artifacts`'ı yok)."""
    if not artefakt:
        return [maskele_kosu(k) for k in serialize_runs(session, runs, artefakt=True)]
    ids = [r.id for r in runs]
    depo_adlari: dict[str, str] = {}
    sayac: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    if ids:
        for run_id, sonuc, n in session.execute(
            select(TestResult.run_id, TestResult.sonuc, func.count())
            .where(TestResult.run_id.in_(ids))
            .group_by(TestResult.run_id, TestResult.sonuc)
        ):
            sayac[run_id][sonuc] += int(n)
    # 009: koşunun platformu `ortam.platform`; eski kayıtlarda script'in platformu.
    sids = {r.script_id for r in runs if r.script_id and not (r.ortam or {}).get("platform")}
    script_platform = (
        dict(session.execute(select(Script.id, Script.platform).where(Script.id.in_(sids))).all())
        if sids
        else {}
    )
    basarisizlar = _basarisiz_ozetleri(
        session,
        [
            r.id
            for r in runs
            if sayac.get(r.id, {}).get("failed") or sayac.get(r.id, {}).get("timedout")
        ],
    )
    out = []
    for r in runs:
        s = sayac.get(r.id, {})
        a = r.artefaktlar or {}
        o = r.ortam or {}
        saglik = o.get("saglik") if isinstance(o.get("saglik"), dict) else None
        dizin = a.get("dizin")
        if saglik is not None and saglik.get("ok") is False:
            # Sağlık kontrolü başarısız: Playwright başlatılmadı, rapor dosyaları yok
            # (toolchain yolları yine bildirir; kırık bağlantı gösterilmez).
            a = {
                k: v
                for k, v in a.items()
                if k not in ("html", "allure", "allure_html", "extent_html", "junit")
            }
        sauce = a.get("sauce") if isinstance(a.get("sauce"), dict) else {}
        gy = _github_yerel_ozeti(a)
        if gy["kullanilir"]:
            # GitHub koşusu: core'un yerel kopyası yerel koşu düzeninde sunulur (önce yerel
            # bağlantı; GitHub bağlantıları `ci_url` ve yerel kopya yoksa yedek olarak kalır).
            dizin = gy["dizin"]
            a = {**a, **gy["yollar"]}
        out.append(
            {
                "id": str(r.id),
                "tetik": r.tetik,
                "kaynak": r.kaynak,
                # 0048: koşunun test ortamı `{eid, ad, tur, canli}` (ortamsız → null).
                "test_ortami": r.test_ortami(),
                "commit": r.commit or "",
                "pr_no": r.pr_no,
                "durum": r.sonuc,
                "baslangic": (r.baslama or r.olusturma).isoformat(),
                "bitis": r.bitis.isoformat() if r.bitis else None,
                "olusturma": r.olusturma.isoformat(),
                "sure_ms": r.sure_ms,
                "toplam": sum(s.values()),
                "gecen": s.get("passed", 0),
                "basarisiz": s.get("failed", 0) + s.get("timedout", 0),
                "flaky": s.get("flaky", 0),
                "atlanan": s.get("skipped", 0),
                # Önce okunur Allure raporu; yoksa ham allure-results (ikincil bağlantı).
                "allure_url": _url(r.id, a.get("allure_html"), dizin)
                or _url(r.id, a.get("allure"), dizin)
                or a.get("allure_url"),
                "allure_rapor": bool(a.get("allure_html")),
                "allure_sonuclari_url": _url(r.id, a.get("allure"), dizin),
                # Extent (Spark) raporu: yalnızca Java koşusu üretir; yoksa null (bağlantı yok).
                "extent_url": _url(r.id, a.get("extent_html"), dizin),
                # Playwright HTML raporu imzalı yoldan: rapor içi ekran görüntüsü/ekler çerezsiz
                # yüklenir. JUnit bağlantısı ayrıca verilir (portal rapor yolundan türetmesin).
                "rapor_url": _imzali_url(r.id, _html_index(a.get("html")), dizin)
                or a.get("rapor_url"),
                "junit_url": _url(r.id, a.get("junit"), dizin),
                "sauce_url": sauce.get("url"),
                "sauce_durum": sauce.get("durum"),
                "sauce_neden": sauce.get("neden"),
                "ci_url": a.get("ci_url"),
                "log_url": _url(r.id, a.get("log"), dizin),
                "break_campaign": bool(o.get("break_campaign")),
                # 012 §4.6 (V6): ekilmiş hata koşusunun adımıysa hata kodu ve bağlı koşu.
                "hata_kodu": o.get("hata_kodu"),
                "hata_kosusu_id": o.get("hata_kosusu_id"),
                "script_id": str(r.script_id) if r.script_id else None,
                "platform": o.get("platform")
                or script_platform.get(r.script_id)
                or platformlar.WEB,
                # 0046: koşunun deposu (`''` = varsayılan) ve gösterim adı (platform bazlı özet).
                **_depo_alanlari(kosu_deposu(r), depo_adlari),
                # 011: koşunun dili (`ortam.dil`; eski kayıtta platformun varsayılanı).
                "dil": dilmod.ortam_dili(o)
                or platformlar.varsayilan_dil(
                    o.get("platform") or script_platform.get(r.script_id)
                ),
                "saglik_hatasi": (saglik or {}).get("hata")
                if saglik and not saglik.get("ok")
                else None,
                "github_run_id": r.github_run_id,
                "hata": a.get("hata") or a.get("runner_hata"),
                # Sırada/sürüyor kalıp zaman aşımıyla kapatıldı (`timeout_stale_runs`).
                "zaman_asimi": bool(a.get("zaman_asimi")),
                "ozet": a.get("ozet"),
                "isteyen": o.get("isteyen"),
                # Koşu dizini saklama nedeniyle silindi (test-runner `prune_runs`): bağlantı yok.
                "artefakt_budandi": a.get("artefakt_budandi"),
                # GitHub koşusunun yerel kopyası: {durum: indirildi|mevcut|yok|hata|budandi, hata}.
                "github_artefakt": {"durum": gy["durum"], "hata": gy["hata"]}
                if r.kaynak == "github" and gy["durum"]
                else None,
                # UX IA-15: listede "ne kırıldı" — ilk BASARISIZ_OZET_UST başarısız testin adı,
                # case kısaltması, triage kaydı ve sınıfı (sınıf yoksa null: triage henüz yok).
                "basarisiz_ozet": basarisizlar.get(r.id, []),
            }
        )
    return out


BASARISIZ_OZET_UST: Final = 3


def _basarisiz_ozetleri(
    session: Session, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Koşu başına ilk `BASARISIZ_OZET_UST` başarısız (failed/timedout) test: ad, case kısaltması
    ("TPD-1·C10"), triage kaydı ve sınıfı. Yalnız SELECT; tek sorgu."""
    if not ids:
        return {}
    satirlar = session.execute(
        select(
            TestResult.run_id,
            TestResult.test_adi,
            Failure.id,
            Failure.sinif,
            TestCase.sira_no,
            Requirement.jira_key,
        )
        .outerjoin(Failure, Failure.test_result_id == TestResult.id)
        .outerjoin(TestCase, TestCase.id == TestResult.test_case_id)
        .outerjoin(Requirement, Requirement.id == TestCase.requirement_id)
        .where(TestResult.run_id.in_(list(ids)), TestResult.sonuc.in_(("failed", "timedout")))
        .order_by(TestResult.run_id, TestResult.test_adi, TestResult.id)
    ).all()
    out: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    for run_id, ad, fid, sinif, sira_no, jira_key in satirlar:
        if len(out[run_id]) >= BASARISIZ_OZET_UST:
            continue
        out[run_id].append(
            {
                "test_adi": temiz(ad, 160),
                "case_ref": f"{jira_key or 'SERBEST'}·C{sira_no}" if sira_no is not None else None,
                "failure_id": str(fid) if fid else None,
                "sinif": sinif,
            }
        )
    return dict(out)


def _github_yerel_ozeti(a: Mapping[str, Any]) -> dict[str, Any]:
    gy = a.get("github_yerel") if isinstance(a.get("github_yerel"), Mapping) else {}
    durum = gy.get("durum") if isinstance(gy.get("durum"), str) else None
    dizin = gy.get("dizin") if github_artifacts.yol(gy.get("dizin")) is not None else None
    yollar = gy.get("yollar") if isinstance(gy.get("yollar"), Mapping) else {}
    temiz_yollar = {
        k: v
        for k, v in yollar.items()
        if k in ("junit", "json", "html", "allure", "allure_html", "log")
        and isinstance(v, str)
        and not v.startswith("/")
        and ".." not in PurePosixPath(v).parts
    }
    return {
        "kullanilir": bool(dizin and durum in ("indirildi", "mevcut")),
        "dizin": dizin,
        "durum": durum,
        "hata": temiz(gy.get("hata"), 300) if gy.get("hata") else None,
        "yollar": temiz_yollar,
    }


def ortam_kosulu(ortam: str) -> Any:
    """`Run` süzgeci: `-` → ortamsız koşular, aksi hâlde o ortamın koşuları."""
    return Run.ortam_eid.is_(None) if ortam == ortamlar.ORTAMSIZ else Run.ortam_eid == ortam


def list_runs(
    session: Session,
    *,
    tetik: str | None = None,
    kaynak: str | None = None,
    sonuc: str | None = None,
    pr_no: int | None = None,
    script_id: uuid.UUID | None = None,
    limit: int = 50,
    artefakt: bool,
    depo: str | None = None,
    ortam: str | None = None,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """`depo` (0046): verilirse yalnız o deponun koşuları (`''` = varsayılan depo); PR numarası
    depolar arasında çakıştığından `pr_no` süzgeci `depo` ile birlikte anlamlıdır. `ortam`
    (0048): test ortamı kimliği; `-` = ortamsız koşular."""
    q = select(Run)
    if ortam is not None:
        q = q.where(ortam_kosulu(ortam))
    if depo is not None:
        q = q.where(func.coalesce(Run.ortam["depo"].astext, "") == depolar.normalize(depo))
    if tetik:
        q = q.where(Run.tetik == tetik)
    if kaynak:
        q = q.where(Run.kaynak == kaynak)
    if sonuc:
        q = q.where(Run.sonuc == sonuc)
    if pr_no is not None:
        q = q.where(Run.pr_no == pr_no)
    if script_id is not None:
        q = q.where(Run.script_id == script_id)
    runs = list(
        session.scalars(
            q.order_by(Run.olusturma.desc(), Run.id)
            .offset(max(0, offset))
            .limit(max(1, min(limit, 200)))
        )
    )
    sabit: set[uuid.UUID] = set()
    # UX IA-15 sayfalama: sabitlenen defect adayı kanıtı yalnız ilk sayfaya eklenir.
    if offset <= 0 and all(
        x is None for x in (tetik, kaynak, sonuc, pr_no, script_id, depo, ortam)
    ):
        # Açık defect adayının kırmızı kanıtı (son yerel kontrolü) pencereden düşmez: yeni
        # tetikler listeyi doldursa da filtresiz listede kalır (`sabit=true`).
        gorulen = {r.id for r in runs}
        for r in _defect_adayi_kosulari(session):
            sabit.add(r.id)
            if r.id not in gorulen:
                runs.append(r)
        runs.sort(key=lambda r: (r.olusturma, str(r.id)), reverse=True)
    out = serialize_runs(session, runs, artefakt=artefakt)
    for o in out:
        o["sabit"] = uuid.UUID(o["id"]) in sabit
    return out


def _defect_adayi_kosulari(session: Session, en_cok: int = 20) -> list[Run]:
    """Son durumu `blocked` + `defect_candidate` olan script'lerin en son yerel kontrol koşusu."""
    from tp_core.models.codegen_feature import ScriptCodegen

    scriptler = session.scalars(
        select(Script.id)
        .join(ScriptCodegen, ScriptCodegen.script_id == Script.id)
        .where(Script.durum == "blocked", ScriptCodegen.engel_turu == "defect_candidate")
        .order_by(Script.olusturma.desc())
        .limit(en_cok)
    ).all()
    out: list[Run] = []
    for sid in scriptler:
        run = session.scalars(
            select(Run)
            .where(Run.script_id == sid, Run.tetik == "local_check", Run.sonuc.in_(BITMIS))
            .order_by(Run.olusturma.desc(), Run.id)
            .limit(1)
        ).first()
        if run is not None:
            out.append(run)
    return out


def run_detail(session: Session, run_id: uuid.UUID, *, artefakt: bool) -> dict[str, Any] | None:
    """Koşu detayı. `artefakt=False` → maskeli görünüm (`maskele_kosu`)."""
    if not artefakt:
        detay = run_detail(session, run_id, artefakt=True)
        return maskele_kosu(detay) if detay is not None else None
    run = session.get(Run, run_id)
    if run is None:
        return None
    temel = serialize_runs(session, [run], artefakt=True)[0]
    rows = session.execute(
        select(TestResult, TestResultEk)
        .outerjoin(TestResultEk, TestResultEk.test_result_id == TestResult.id)
        .where(TestResult.run_id == run.id)
        .order_by(TestResult.dosya, TestResult.test_adi)
    ).all()
    f_rows = session.execute(
        select(Failure.test_result_id, Failure.id, Failure.test_adi, Failure.sinif, Failure.alt_tur)
        .where(Failure.run_id == run.id)
        .order_by(Failure.test_adi)
    ).all()
    failures = {r.test_result_id: r.id for r in f_rows if r.test_result_id is not None}
    triage = {r.test_result_id: r for r in f_rows if r.test_result_id is not None}
    a = run.artefaktlar or {}
    dizin = a.get("dizin")
    gy = _github_yerel_ozeti(a)
    if not dizin and gy["kullanilir"]:
        dizin = gy["dizin"]
    sonuclar = []
    for tr, ek in rows:
        ekler = []
        for e in (ek.ekler if ek else []) or []:
            if isinstance(e, dict) and e.get("yol") and dizin:
                ekler.append({**e, "url": _url(run.id, e["yol"], dizin)})
        sonuclar.append(
            {
                "id": str(tr.id),
                "test_adi": tr.test_adi,
                "dosya": tr.dosya,
                # Portal birliği: passed | failed | flaky | skipped (timedout → failed, ham ayrı).
                "durum": "failed" if tr.sonuc == "timedout" else tr.sonuc,
                "ham_durum": tr.sonuc,
                "sure_ms": tr.sure_ms or 0,
                "retry": tr.retry,
                "hata_mesaji": tr.hata_mesaji,
                "failure_id": str(failures[tr.id]) if tr.id in failures else None,
                # Faz 4 triage sınıfı (sınıflandırılmadıysa null).
                "triage_sinifi": triage[tr.id].sinif if tr.id in triage else None,
                "triage_alt_tur": triage[tr.id].alt_tur if tr.id in triage else None,
                "case_id": str(tr.test_case_id) if tr.test_case_id else None,
                "a11y": {"ihlal": ek.a11y_ihlal, "kritik": ek.a11y_kritik, "sayfalar": ek.a11y}
                if ek and ek.a11y
                else None,
                "ekler": ekler,
                "denemeler": (ek.denemeler if ek else []) or [],
            }
        )
    return {
        **temel,
        "sonuclar": sonuclar,
        # Koşunun triage sonuçları (test sonucu olmayan ortam hataları dahil).
        "hatalar": [
            {
                "id": str(r.id),
                "test_adi": r.test_adi,
                "sinif": r.sinif,
                "alt_tur": r.alt_tur,
                "test_result_id": str(r.test_result_id) if r.test_result_id else None,
            }
            for r in f_rows
        ],
        "adimlar": a.get("adimlar"),
        "uyarilar": a.get("uyarilar") or [],
        "raporlar": a.get("raporlar"),
        "checks": a.get("checks"),
        "sauce": a.get("sauce"),
        "github": _github_gorunumu(a),
        "artefakt_kok": f"/api/artifacts/runs/{run.id}/" if dizin else None,
        "ortam": {k: v for k, v in (run.ortam or {}).items() if k != "saglik"},
        "saglik": (run.ortam or {}).get("saglik"),
    }


def _github_gorunumu(a: Mapping[str, Any]) -> dict[str, Any] | None:
    """`artefaktlar.github`; `sauce` işine Sauce özeti eklenir. Canlı: başlık "Sauce koşmadı"
    derken CI adımlarında sauce işi "geçti" görünüyordu — altyapı hatasında iş bilerek yeşil biter
    (`_sauce_bilgisi`); asıl Sauce sonucu `sauce.json` özetidir. `sauce_durum` (passed | failed |
    error | atlandi) ve `sauce_celiski` (iş yeşil, özet başarısız) aynı kaynaktan gelir."""
    gh = a.get("github")
    if not isinstance(gh, Mapping):
        return None
    sauce = a.get("sauce") if isinstance(a.get("sauce"), Mapping) else {}
    durum = sauce.get("durum")
    isler = []
    for j in gh.get("isler") or []:
        if isinstance(j, Mapping) and str(j.get("ad") or "").strip().lower() == "sauce" and durum:
            j = {
                **j,
                "sauce_durum": durum,
                "sauce_celiski": j.get("sonuc") == "success" and durum in ("failed", "error"),
            }
        isler.append(j)
    return {**gh, "isler": isler}


def kosu_projesi(session: Session, run_id: uuid.UUID) -> str | None:
    """Koşunun projesi (oturumsuz imzalı artefakt bağlantısı için: imza tek koşuyu yetkilendirir,
    bağlam koşunun projesinden kurulur). Koşu yoksa None."""
    deger = session.execute(
        text("SELECT project_id FROM run WHERE id = :id"), {"id": run_id}
    ).scalar()
    return str(deger) if deger is not None else None


def artifact_dir(session: Session, run_id: uuid.UUID) -> Path | None:
    run = session.get(Run, run_id)
    if run is None:
        return None
    a = run.artefaktlar or {}
    dizin = a.get("dizin")
    if isinstance(dizin, str) and RUN_DIR_RE.fullmatch(dizin):
        return services.artifacts_root() / dizin
    gy = _github_yerel_ozeti(a)
    if run.kaynak == "github" and gy["kullanilir"]:
        return github_artifacts.yol(gy["dizin"])
    return None


# ------------------------------------------------------------------- artefakt saklama


def mark_pruned_runs(session: Session, *, en_cok: int = 500) -> int:
    """Koşu dizini artık volume'de olmayan bitmiş koşuları `artefakt_budandi` olarak işaretler.

    Dizinleri silen çekirdek değildir: core-worker artefakt volume'ünü salt okur; saklama
    test-runner'dadır (`prune_runs`: en yeni `TP_RUNS_KEEP` işaretsiz koşu, `.keep` kanıtları
    `TP_RUNS_KEEP_EVIDENCE_DAYS`/`_MAX`). Bu geçiş koşu kaydını buna uydurur: `dizin` boşaltılır
    (eski değer `budanan_dizin`), böylece portal/triage/bug bağlamı silinmiş dosyaya bağlantı
    üretmez. Volume bağlı değilse (`<kök>/runs` yok) hiçbir şey işaretlenmez. Dönen: işaretlenen.
    """
    kok = services.artifacts_root()
    try:
        if not (kok / "runs").is_dir():
            return 0
    except OSError:
        return 0
    adaylar = session.execute(
        select(Run.id, Run.artefaktlar["dizin"].astext)
        .where(Run.sonuc.in_(BITMIS), Run.artefaktlar["dizin"].astext.isnot(None))
        .order_by(Run.olusturma)
        .limit(max(1, en_cok))
    ).all()
    zaman = services.now().isoformat()
    n = 0
    for run_id, dizin in adaylar:
        if not dizin or not RUN_DIR_RE.fullmatch(dizin):
            continue
        try:
            if (kok / dizin).is_dir():
                continue
        except OSError:
            continue
        n += (
            session.execute(
                text(
                    "UPDATE run SET artefaktlar = artefaktlar || jsonb_build_object("
                    "'dizin', NULL, 'budanan_dizin', CAST(:d AS text), "
                    "'artefakt_budandi', CAST(:z AS text)) "
                    "WHERE project_id = :pid AND id = :id AND artefaktlar->>'dizin' = :d"
                ),
                pid_param(id=run_id, d=dizin, z=zaman),
            ).rowcount
            or 0
        )
    return n


# ------------------------------------------------------------------- asistan: koşu logu


def log_yolu(run: Run) -> tuple[Path, str] | None:
    """Koşunun runner logu: `(koşu kökü, köke göre yol)`; yoksa None (AI-ASISTAN-PLANI §5.7).

    Yerel koşu: `artifact_dir` kökü + `artefaktlar["log"]`. GitHub koşusu: core'un yerel kopyası
    (`_github_yerel_ozeti`; durum `indirildi|mevcut`) + `github_yerel.yollar.log`. Yol burada
    doğrulanmaz: okuyan taraf `artifacts.coz(kok, yol)` ve güvenli açma ile okur (artefaktı
    test-runner yazar, güvenilmez).
    """
    a = run.artefaktlar or {}
    dizin = a.get("dizin")
    log = a.get("log")
    if isinstance(dizin, str) and RUN_DIR_RE.fullmatch(dizin) and isinstance(log, str) and log:
        return services.artifacts_root() / dizin, log
    gy = _github_yerel_ozeti(a)
    gy_log = gy["yollar"].get("log")
    if run.kaynak == "github" and gy["kullanilir"] and gy_log:
        kok = github_artifacts.yol(gy["dizin"])
        if kok is not None:
            return kok, gy_log
    return None
