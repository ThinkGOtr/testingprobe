"""Demo kontrolleri (admin, engineer; `TP_DEMO_MODE=1`): locator kırılması ve demo sıfırlaması.

- `POST /demo/break-locator` → iş `demo.break_locator`: `demo/break-locator` dalı `demo-admin`
  kural bypass'ıyla merge edilir (`integrations.forge_demo.break_locator`; denetim "demo
  kırılması"), çalışan demo uygulamasının main'den yeniden derlenmesi istenir (`web`), ardından
  `demo.await_web` uygulama main'i yansıttığında main için `push` CI'ını kuyruğa alır → CI
  kırmızı → triage `test_maintenance/locator` → `POST /failures/{id}/fix`.
- `POST /demo/reset` → iş `demo.reset`: main → `demo-baseline` (`restore_baseline`, yalnızca
  yerel forge; denetim "demo sıfırlaması"), açık `tp/*` ve kırılma PR'ları yorumlanıp kapatılır
  (bağlı script'ler `closed`), uygulama baseline'a yeniden derletilir + baseline için push CI.
  Jira (yalnızca jira-sim): SIFIRLANMAZ — veritabanı korunduğu için `external_ref` satırlarının
  gösterdiği Story/Test anahtarları (TPD-1 onayı, TPD-8.. Test issue'ları) geçerli kalmalı;
  `/sim/reset` anahtar sayacını geri sardığından yeni Bug'lar eski anahtarları yeniden alır ve
  çakışırdı. Bunun yerine yalnızca bu sistemin açtığı Faz 4 Bug'ları (`AI-generated` + `tp-<uuid>`
  etiketli) silinir; sayaç ilerlemeye devam eder, mükerrer aramasında TPD-5 yine ilk adaydır.
  Çekirdek veritabanı silinmez (denetim append-only); tam sıfırlama (jira-sim dahil) `make reset`.

GitHub kipi (TP_FORGE=github): kırılma ve sıfırlama bot ile DEĞİL, insan kimliğiyle
(`GITHUB_MERGE_TOKEN`, `demo-admin` takımındaki mühendis) yapılır:
`forge_demo.break_locator_github` (dal + commit + PR + bypass merge) ve
`restore_baseline_github` (main üstüne demo-baseline ağacı, PR, bypass merge; force-push yok).
Merge token'ı yoksa iş `GITHUB_INSAN_KIMLIGI_YOK` ile düşer ve denetime yazılır. CI, GitHub
Actions'ın `push` koşusudur (doğrudan izlenir). Ayrıca çalışan demo-app-web için yenileme isteği
yazılır: `/locator-probe` ve onarımın `/check`'i compose'da ÇALIŞAN uygulamayı ölçer;
`scripts/demo-web-sync.sh` GitHub kipinde web arşivini toolchain-worker aynasından
(`TP_FORGE_REMOTE_URL`) alır. Onarım PR'ını bot açar, insan merge eder (portal merge token'ı ya
da GitHub arayüzü).

Ön koşul (locator onarımı): kırılmadan ÖNCE en az bir yeşil koşu (push/deploy/baseline…) olmalı;
onarım rol + adı "son yeşil" kanıtla doğrular. Yoksa `POST /demo/break-locator` 409 ile yönerge
verir (`make demo-reset` baseline push CI'ı kuyruğa alır); `?zorla=true` bilerek atlar (onarım
sonra "son yeşil yok" diye engellenir). `GET /demo/status` → `onarim_on_kosulu`.

İstek koruması: kırılma/sıfırlama isteği işlem ömürlü advisory kilit (`demo:forge`) altında
"süren iş var mı" denetler; iki eşzamanlı tıklama iki iş açamaz.

Kırılma/sıfırlamayı isteyen sunucu (portal kullanıcısı) ayrı denetim olayına (`demo.break`,
`demo.reset`) yazılır; bypass'ı kullanan kimlik her zaman insan `demo-admin` hesabıdır (bot merge
etmez — Constitution, Güvenlik: "ruleset bypass yalnızca insan demo-admin hesabındadır").
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from tp_core.audit import PgAuditLog, append_audit, audit_on_commit
from tp_core.config import get_settings
from tp_core.events.bus import publish_tx
from tp_core.features.demo import web
from tp_core.integrations import forge_demo
from tp_core.integrations.forge import BYPASS_ACTOR, ForgeError
from tp_core.models import PullRequest, Script, session_scope
from tp_core.ports import ForgePort
from tp_core.proje import KURULUM, baglamla, pid_param
from tp_core.workflow.jobs import JobContext, PermanentJobError, enqueue
from tp_core.workflow.service import SYSTEM, Principal, WorkflowError, transition

log = logging.getLogger(__name__)

BREAK_JOB = "demo.break_locator"
RESET_JOB = "demo.reset"
AWAIT_JOB = "demo.await_web"
# GitHub App kipinde core-api forge'u kuramaz (kurulum token'ı yalnız core-worker'da): durum
# ekranının forge bölümü (main sha, testid, locator evresi, uygulama eşleşmesi) bu işle
# worker'da okunur.
DURUM_JOB = "demo.durum_oku"
DURUM_DILIM_S = 20  # aynı dilimde tek iş (sayfa yenilemeleri işi çoğaltmaz)
DURUM_BEKLEME_S = 12.0  # portal nginx /api/ zaman aşımı 30 sn; GitHub okumaları 3-8 sn
DURUM_YOKLAMA_S = 0.25
DURUM_SURUYOR = "Kod deposu arka plan servisinde okunuyor; birkaç saniye sonra yenilenir."
POLL_ENV = "TP_DEMO_WEB_POLL_S"
WAIT_ENV = "TP_DEMO_WEB_WAIT_S"
# Uygulama hedef commit'i zaten yansıtsa da bu süre boyunca uygulanmamış yenileme isteği beklenir
# (demo-web-sync konteyneri yeniden oluştururken CI sağlıkta düşmesin); süre dolunca CI açılır.
ISTEK_GRACE_ENV = "TP_DEMO_WEB_ISTEK_BEKLEME_S"
KAPATILACAK_ONEKLER = ("tp/", "demo/")
# Altyapı (demo deposu kurulum/CI) dalları sıfırlamada kapatılmaz.
KORUNAN_ONEKLER = ("tp/bootstrap-", "altyapi/")
KAPANIS_YORUMU = (
    "Demo sıfırlaması: main demo-baseline'a döndü; bu PR kapatıldı (sunucu isteği, denetimli)."
)


class DemoRejected(WorkflowError):
    pass


GITHUB_INSAN_KIMLIGI_YOK = (
    "GitHub kipinde demo kırılması/sıfırlaması insan kimliğiyle yapılır: core-worker'da "
    "GITHUB_MERGE_TOKEN (demo-admin takımındaki mühendisin token'ı; Contents + Pull requests "
    "yazma) tanımlı olmalı. Bot (App) bu işlemleri yapmaz. Ayrıca demo-app-web'in GitHub "
    "main'inden derlenmesi için toolchain-worker'da TP_FORGE_REMOTE_URL (+ salt okunur "
    "TP_FORGE_REMOTE_TOKEN) gerekir (docs/GERCEK-SISTEMLER.md §5)."
)
GITHUB_LOCATOR_NOTU = (
    "GitHub kipi: kırılma/sıfırlama insan kimliğiyle (GITHUB_MERGE_TOKEN, demo-admin bypass) PR "
    "olarak yapılır; demo-app-web GitHub main'inden scripts/demo-web-sync.sh ile derlenir "
    "(TP_FORGE_REMOTE_URL aynası)."
)


# ---------------------------------------------------------------------- fabrikalar

_factories: dict[str, Callable[..., Any]] = {}


def set_factories(
    *,
    forge: Callable[[], ForgePort] | None = None,
    yenileyici: Callable[[], web.WebYenileyici] | None = None,
    calisan: Callable[[], web.CalisanUygulama] | None = None,
    jira_reset: Callable[[], dict[str, Any]] | None = None,
    simdi: Callable[[], datetime] | None = None,
    sha_dosyasi: Callable[[], str | None] | None = None,
) -> None:
    _factories.update(
        forge=forge,
        yenileyici=yenileyici,
        calisan=calisan,
        jira_reset=jira_reset,
        simdi=simdi,
        sha_dosyasi=sha_dosyasi,
    )


def reset_factories() -> None:
    _factories.clear()
    durum_onbellegini_temizle()


def _forge() -> ForgePort:
    f = _factories.get("forge")
    if f is not None:
        return f()
    from tp_core.integrations.forge import get_forge

    return get_forge()


class _ForgeYok:
    """Forge kurulamadı (ör. GitHub kimliği yok): her okuma `ForgeError` verir."""

    def __init__(self, neden: str) -> None:
        self.neden = neden

    def __getattr__(self, name: str) -> Any:
        def _hata(*_a: Any, **_k: Any) -> Any:
            raise ForgeError(f"forge kullanılamıyor: {self.neden}")

        return _hata


def _yenileyici() -> web.WebYenileyici:
    f = _factories.get("yenileyici")
    return f() if f is not None else web.varsayilan_yenileyici()


def _calisan() -> web.CalisanUygulama:
    f = _factories.get("calisan")
    return f() if f is not None else web.calisan_uygulama()


def _uygulanmamis_istek(sha: str, en_erken: datetime) -> dict[str, Any] | None:
    f = _factories.get("uygulanmamis_istek")
    return f(sha, en_erken) if f is not None else web.uygulanmamis_istek(sha, en_erken)


def _sha_dosyasi() -> str | None:
    f = _factories.get("sha_dosyasi")
    return f() if f is not None else web.sha_dosyasindaki()


def _simdi() -> datetime:
    f = _factories.get("simdi")
    return f() if f is not None else datetime.now(UTC)


def _yerel_forge_mu(forge: Any) -> bool:
    return callable(getattr(forge, "reset_branch", None))


def _yerel_forge_kipi() -> bool:
    """İstek yolunda forge kurmadan kip denetimi (fabrika varsa onun forge'u belirler)."""
    f = _factories.get("forge")
    if f is not None:
        return _yerel_forge_mu(f())
    from tp_core.config import get_settings

    return get_settings().forge == "local"


def _ortam_int(ad: str, varsayilan: int) -> int:
    try:
        return max(int((os.environ.get(ad) or "").strip() or varsayilan), 1)
    except ValueError:
        return varsayilan


def _olay(conn: Any, ad: str, veri: Mapping[str, Any]) -> None:
    publish_tx(conn, ad, veri)


# ------------------------------------------------------------------------ istekler


def _is_iste(session: Session, tur: str, user: Principal, eylem: str) -> dict[str, Any]:
    from tp_core.workflow.jobs import idempotency_lock

    # Denetle-sonra-kuyruğa-al yarışı: eşzamanlı istekler kilitte sıralanır (işlem sonuna dek).
    idempotency_lock(session.connection(), "demo:forge")
    suren = session.execute(
        text(
            "SELECT id FROM job WHERE tur IN (:a, :b) AND durum IN ('queued', 'retry', 'running') "
            "ORDER BY olusturma LIMIT 1"
        ),
        {"a": BREAK_JOB, "b": RESET_JOB},
    ).first()
    if suren is None:
        # Home "Sıfırla" (demo.tam_sifirla, kurulum işi: NULL projeli) sürerken de açılmaz.
        suren = session.execute(
            text(
                "SELECT id FROM job WHERE project_id IS NULL AND tur = :c "
                "AND durum IN ('queued', 'retry', 'running') LIMIT 1"
            ),
            {"c": "demo.tam_sifirla"},
        ).first()
    if suren is not None:
        raise DemoRejected("Başka bir demo kırılması/sıfırlaması sürüyor; bitince yeniden deneyin.")
    job_id = enqueue(
        session.connection(),
        tur,
        {"isteyen": user.kullanici_adi},
        max_deneme=1,
    )
    audit_on_commit(
        session,
        user.kullanici_adi,
        f"demo.{eylem}_requested",
        "forge:main",
        {"job_id": str(job_id)},
    )
    return {"job_id": str(job_id), "durum": "queued", "eylem": eylem}


ON_KOSUL_YONERGE = (
    "Önce yeşil bir temel koşu gerekir: `make demo-reset` (main → demo-baseline + baseline push "
    "CI) çalıştırın ya da Kontrol Kulesi'nden main için push CI koşturun; koşu yeşile dönünce "
    "kırın. (Bilerek atlamak için: zorla=true — onarım sonra 'son yeşil yok' diye engellenir.)"
)


def onarim_on_kosulu(session: Session) -> dict[str, Any]:
    """Locator onarımının ön koşulu: kırılmadan önce yeşil bir koşu (son yeşil kanıt)."""
    from tp_core.features.repair.service import SON_YESIL_TETIKLER

    row = session.execute(
        text(
            "SELECT id, commit, tetik, olusturma FROM run WHERE project_id = :pid "
            "AND sonuc = 'passed' AND tetik = ANY(:t) ORDER BY olusturma DESC LIMIT 1"
        ),
        pid_param(t=list(SON_YESIL_TETIKLER)),
    ).first()
    if row is None:
        return {"hazir": False, "son_yesil_kosu": None, "yonerge": ON_KOSUL_YONERGE}
    return {
        "hazir": True,
        "son_yesil_kosu": {"run_id": str(row.id), "commit": row.commit, "tetik": row.tetik,
                           "zaman": row.olusturma.isoformat() if row.olusturma else None},
        "yonerge": None,
    }  # fmt: skip


def request_break(session: Session, user: Principal, *, zorla: bool = False) -> dict[str, Any]:
    # GitHub kipinde insan kimliği (GITHUB_MERGE_TOKEN) yalnızca core-worker'dadır: core-api
    # denetleyemez; eksikse iş açık Türkçe nedenle düşer ve denetime yazılır (run_break).
    on = onarim_on_kosulu(session)
    if not on["hazir"] and not zorla:
        audit_on_commit(
            session, user.kullanici_adi, "demo.break_refused", "forge:main",
            {"neden": "son yeşil koşu yok", "yonerge": ON_KOSUL_YONERGE},
        )  # fmt: skip
        session.commit()
        raise DemoRejected(f"Kırılma yapılmadı: kırılmadan önce yeşil koşu yok. {ON_KOSUL_YONERGE}")
    out = _is_iste(session, BREAK_JOB, user, "break")
    durum_onbellegini_temizle()
    return {
        **out,
        "mesaj": "Demo locator kırılması kuyruğa alındı (demo-admin bypass'ı"
        + (")." if _yerel_forge_kipi() else "; GitHub: insan kimliğiyle PR).")
        + ("" if on["hazir"] else " UYARI: yeşil temel koşu yok; onarım engellenecek."),
        "onarim_on_kosulu": on,
    }


def request_reset(session: Session, user: Principal) -> dict[str, Any]:
    out = _is_iste(session, RESET_JOB, user, "reset")
    durum_onbellegini_temizle()
    return {**out, "mesaj": "Demo sıfırlaması kuyruğa alındı."}


# ------------------------------------------------------------------ CI kapısı (web)


def ci_after_web(
    conn: Any, sha: str, eylem: str, isteyen: str, *, baslangic: datetime | None = None
) -> uuid.UUID:
    """`sha` için push CI'ını çalışan uygulama onu yansıtınca kuyruğa alacak işi planlar.

    Diğer yollar da kullanabilir (ör. `forge_demo` CLI: `make break` CI yarışını önlemek için).
    """
    bas = (baslangic or _simdi()).isoformat()
    return enqueue(
        conn,
        AWAIT_JOB,
        {"sha": sha, "eylem": eylem, "isteyen": isteyen, "baslangic": bas, "deneme": 0},
        idempotency_key=f"{AWAIT_JOB}:{sha}:{eylem}:{bas}",
        max_deneme=1,
    )


def run_await_web(ctx: JobContext, engine: Engine) -> dict[str, Any]:
    yuk = dict(ctx.yuk or {})
    sha = str(yuk["sha"])
    eylem = str(yuk.get("eylem") or "break")
    isteyen = str(yuk.get("isteyen") or BYPASS_ACTOR)
    deneme = int(yuk.get("deneme") or 0)
    baslangic = datetime.fromisoformat(str(yuk.get("baslangic") or _simdi().isoformat()))
    forge = _forge()
    try:
        main = forge.head_sha("main")
    except ForgeError as exc:
        raise PermanentJobError(f"forge okunamadı: {exc}") from exc
    if main != sha:
        with engine.begin() as conn:
            append_audit(
                conn,
                "system",
                "demo.ci_skipped",
                "forge:main",
                {"sha": sha, "main": main, "neden": "main bu arada değişti"},
            )
        return {"durum": "atlandi", "neden": "main değişti", "main": main}
    calisan = _calisan()
    eslesiyor, neden = web.uygulama_eslesiyor(forge, sha, calisan.sha)
    if eslesiyor and calisan.kaynak == "build_json":
        # Konteyner `/build.json` ile yeni commit'i beyan etse de toolchain `/check` `app` adımı
        # `/forge/demo-app-web.sha`'yı okur (demo-web-sync.sh onu servis sağlıklı olunca yazar).
        # Dosya geride kalırsa CI `app=farkli` ile ortam koşusu olurdu: dosya da eşleşene dek
        # beklenir. (Dosya hiç yoksa toolchain `DEMO_APP_BUILD_SHA`'ya düşer; engel değil.)
        dosya_sha = _sha_dosyasi()
        if dosya_sha is not None:
            dosya_ok, dosya_neden = web.uygulama_eslesiyor(forge, sha, dosya_sha)
            if not dosya_ok:
                eslesiyor = False
                neden = f"/forge/demo-app-web.sha henüz güncel değil ({dosya_neden})"
    if eslesiyor:
        gecen_s = (_simdi() - baslangic).total_seconds()
        if gecen_s < _ortam_int(ISTEK_GRACE_ENV, 180):
            istek = _uygulanmamis_istek(sha, baslangic - timedelta(seconds=60))
            if istek is not None:
                eslesiyor = False
                neden = (
                    "demo-app-web yenileme isteği henüz uygulanmadı (demo-web-sync konteyneri "
                    "yeniden oluşturuyor olabilir); CI uygulama hazır olunca açılır"
                )
    if eslesiyor:
        from tp_core.features.ci import enqueue_ci

        with session_scope() as s:
            mevcut = _push_ci_zaten(s, sha)
            if mevcut is not None:
                # Aynı forge değişikliği için ikinci bekleme işi (ör. tekrar basılan "kır"
                # düğmesi): ikinci CI koşusu açılmaz.
                return {"durum": "zaten_kuyrukta", "run_id": mevcut,
                        "uygulama": calisan.as_dict()}  # fmt: skip
            run_id = enqueue_ci(
                s,
                sha,
                "push",
                None,
                isteyen=isteyen,
                anahtar=f"demo:{eylem}:{sha}:{baslangic.isoformat()}",
            )
            audit_on_commit(
                s,
                isteyen,
                "demo.ci_enqueued",
                "forge:main",
                {"sha": sha, "eylem": eylem, "run_id": str(run_id), "uygulama": calisan.as_dict(),
                 "eslesme": neden, "bekleme_turu": deneme},
            )  # fmt: skip
            _olay(
                s.connection(),
                "demo.web_ready",
                {"sha": sha, "eylem": eylem, "run_id": run_id, "uygulama_sha": calisan.sha},
            )
        return {"durum": "ci_kuyrukta", "run_id": str(run_id), "uygulama": calisan.as_dict()}
    gecen = (_simdi() - baslangic).total_seconds()
    if gecen >= _ortam_int(WAIT_ENV, 900):
        with engine.begin() as conn:
            append_audit(
                conn,
                "system",
                "demo.web_timeout",
                "forge:main",
                {"sha": sha, "eylem": eylem, "uygulama": calisan.as_dict(), "neden": neden,
                 "yonerge": web.YONERGE},
            )  # fmt: skip
            _olay(
                conn,
                "demo.web_timeout",
                {"sha": sha, "eylem": eylem, "neden": neden, "yonerge": web.YONERGE},
            )
        raise PermanentJobError(
            "Çalışan demo uygulaması main'i yansıtmadı; CI kuyruğa alınmadı (ortam koşusu "
            f"üretilmez). Neden: {neden}. {web.YONERGE}"
        )
    with engine.begin() as conn:
        enqueue(
            conn,
            AWAIT_JOB,
            {**yuk, "deneme": deneme + 1},
            idempotency_key=f"{AWAIT_JOB}:{sha}:{eylem}:{baslangic.isoformat()}:{deneme + 1}",
            run_after=_simdi() + timedelta(seconds=_ortam_int(POLL_ENV, 5)),
            max_deneme=1,
        )
        if deneme == 0:
            _olay(
                conn,
                "demo.web_waiting",
                {"sha": sha, "eylem": eylem, "neden": neden, "yonerge": web.YONERGE},
            )
    return {"durum": "bekleniyor", "neden": neden, "deneme": deneme}


def _push_ci_zaten(s: Session, sha: str) -> str | None:
    """Son forge değişikliğinden (demo kırılması/sıfırlaması) sonra `sha` için açılmış push CI."""
    row = s.execute(
        text(
            "SELECT r.id FROM run r WHERE r.project_id = :pid AND r.commit = :sha "
            "AND r.tetik = 'push' AND r.olusturma >= COALESCE((SELECT max(zaman) FROM audit_event "
            "WHERE project_id = :pid AND eylem IN (:b, :z)), '-infinity'::timestamptz) "
            "ORDER BY r.olusturma DESC LIMIT 1"
        ),
        pid_param(sha=sha, b=forge_demo.AUDIT_BREAK, z=forge_demo.AUDIT_BASELINE),
    ).first()
    return str(row.id) if row else None


def github_ci_ve_web(engine: Engine, sha: str, eylem: str, isteyen: str) -> dict[str, Any]:
    """GitHub kipi: main'in Actions `push` koşusu doğrudan izlenir (runner uygulamayı checkout'tan
    başlatır; çalışan uygulamayı beklemez) + demo-app-web yenileme isteği (onarım ölçümü için)."""
    from tp_core.features.ci import enqueue_ci

    with session_scope() as s:
        run_id = enqueue_ci(
            s, sha, "push", None, isteyen=isteyen,
            anahtar=f"demo:{eylem}:{sha}:{_simdi().isoformat()}",
        )  # fmt: skip
    try:
        istek = _yenileyici().iste(sha, eylem, isteyen)
    except Exception as exc:  # yenileme isteği yazılamadı: CI yine izlenir
        istek = {"durum": "hata", "hata": f"{type(exc).__name__}: {exc}"[:300]}
    return {"web": istek, "ci_run_id": str(run_id)}


def _web_ve_ci(engine: Engine, forge: Any, sha: str, eylem: str, isteyen: str) -> dict[str, Any]:
    """Uygulama yenileme isteği + CI kapısı işi. GitHub kipinde CI doğrudan (Actions)."""
    if not _yerel_forge_mu(forge):
        return github_ci_ve_web(engine, sha, eylem, isteyen)
    try:
        istek = _yenileyici().iste(sha, eylem, isteyen)
    except Exception as exc:  # yenileme isteği yazılamadı: CI yine beklemeye alınır
        istek = {"durum": "hata", "hata": f"{type(exc).__name__}: {exc}"[:300]}
    with engine.begin() as conn:
        job = ci_after_web(conn, sha, eylem, isteyen)
    return {"web": istek, "ci_bekleme_isi": str(job)}


# ------------------------------------------------------------------------ kırılma


DEMO_KAPALI = "Demo kipi kapalı (TP_DEMO_MODE=0)"


def demo_kipi_gerekli() -> None:
    """Demo kontrolleri (kırma/sıfırlama) yalnız `TP_DEMO_MODE=1` iken (specs/012-rol-yetki §6).

    API kapısını atlayan yollar (kuyrukta kalmış iş, host CLI) için ikinci denetim."""
    if not get_settings().demo_mode:
        raise PermanentJobError(DEMO_KAPALI)


def _canli_degil(islem: str) -> None:
    """Derinlemesine savunma (işçi): varsayılan test ortamı Canlı ise iş kalıcı hatayla durur."""
    from tp_core.api.errors import CanliOrtamEngeli
    from tp_core.proje.ortam import canli_engelle

    try:
        canli_engelle(islem)
    except CanliOrtamEngeli as exc:
        raise PermanentJobError(str(exc)) from exc


def run_break(ctx: JobContext, engine: Engine) -> dict[str, Any]:
    demo_kipi_gerekli()
    _canli_degil("demo locator kırma")
    isteyen = str((ctx.yuk or {}).get("isteyen") or "system")
    forge = _forge()
    if not callable(getattr(forge, "merge_pr_detailed", None)):
        raise PermanentJobError("forge demo kırılmasını desteklemiyor (merge_pr_detailed yok)")
    yerel = _yerel_forge_mu(forge)
    try:
        sonuc = forge_demo.demo_break(
            forge,
            PgAuditLog(engine),
            actor=BYPASS_ACTOR,
            ci=lambda _sha, _actor: None,  # CI: yerelde demo.await_web, GitHub'da _web_ve_ci
        )
    except ForgeError as exc:
        yonerge = (
            "demo-admin yetkisini ve forge'u denetleyin" if yerel else GITHUB_INSAN_KIMLIGI_YOK
        )
        with engine.begin() as conn:
            append_audit(
                conn,
                isteyen,
                "demo.break_failed",
                "forge:main",
                {"hata": str(exc)[:500], "kip": "local" if yerel else "github",
                 "yonerge": yonerge},
            )  # fmt: skip
        raise PermanentJobError(f"Demo kırılması başarısız: {exc}") from exc
    ek = _web_ve_ci(engine, forge, sonuc.main_after, "break", isteyen)
    ozet = {
        "isteyen": isteyen,
        "bypass_aktoru": BYPASS_ACTOR,
        "kip": "local" if yerel else "github",
        "degisti": sonuc.changed,
        "pr": sonuc.pr_number,
        "main_once": sonuc.main_before,
        "main_sonra": sonuc.main_after,
        "testid": sonuc.testid,
        "forge_denetim_id": sonuc.audit_id,
        **ek,
    }
    with engine.begin() as conn:
        append_audit(conn, isteyen, "demo.break", "forge:main", ozet)
        _olay(conn, "demo.break", ozet)
    return ozet


# ----------------------------------------------------------------------- sıfırlama


_TP_ETIKETI = re.compile(r"tp-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
AI_ETIKETI = "AI-generated"
SILME_SINIRI = 200


def _jira_sil(jira: Any, key: str) -> None:
    sil = getattr(jira, "delete_issue", None)
    if callable(sil):
        sil(key)
        return
    # RestJira'da genel silme yöntemi yok; aynı kimlik/yeniden deneme yolu (yazma kimliği).
    jira._call("DELETE", f"/issue/{quote(key, safe='')}", write=True)


def ai_buglarini_sil(jira: Any, proje: str) -> dict[str, Any]:
    """Sistemin açtığı Bug'ları (`AI-generated` + `tp-<uuid>`) siler; başka kayda dokunmaz.

    jira-sim'i `/sim/reset` ile sıfırlamak yerine: anahtar sayacı ilerlemeye devam eder (silinen
    anahtar yeniden verilmez), Story/Test issue'ları ve PO onayı yerinde kalır; veritabanındaki
    `external_ref` satırları geçerli kalır. Tohum Bug'ları (TPD-5…) etiketsizdir, silinmez.
    """
    from tp_core.features.bugs.jql import label_jql

    silinen: list[str] = []
    hatalar: list[dict[str, str]] = []
    goruldu: set[str] = set()
    for _ in range(10):
        bulunan = jira.search(label_jql(proje, AI_ETIKETI), max_results=100)
        adaylar = [
            i for i in bulunan
            if i.key not in goruldu and i.issue_type == "Bug"
            and any(_TP_ETIKETI.fullmatch(str(e)) for e in i.labels or [])
        ]  # fmt: skip
        if not adaylar:
            break
        for i in adaylar:
            goruldu.add(i.key)
            if len(silinen) >= SILME_SINIRI:
                break
            try:
                _jira_sil(jira, i.key)
            except Exception as exc:  # tek kayıt hatası diğerlerini durdurmaz
                hatalar.append({"key": i.key, "hata": f"{type(exc).__name__}: {exc}"[:200]})
                continue
            silinen.append(i.key)
    durum = "tamam" if not hatalar else "kismi"
    return {
        "durum": durum,
        "yontem": "ai_bug_temizligi",
        "silinen": silinen,
        "hatalar": hatalar,
        "not": "jira-sim sıfırlanmadı: anahtar sayacı ve Story/Test issue'ları korunur",
    }


def _jira_temizle() -> dict[str, Any]:
    f = _factories.get("jira_reset")
    if f is not None:
        return f()
    try:
        from tp_core.integrations.jira import get_jira, get_jira_settings

        ayar = get_jira_settings()
        if not ayar.is_simulator:
            return {"durum": "atlandi",
                    "neden": "gerçek Jira: demo sıfırlaması dokunmaz (make jira-seed)"}  # fmt: skip
        return ai_buglarini_sil(get_jira(), ayar.jira_project)
    except Exception as exc:  # Jira erişilemedi: forge sıfırlaması yine tamamlanır
        return {"durum": "hata", "neden": f"{type(exc).__name__}: {exc}"[:300]}


def _silinen_buglari_isaretle(silinen: list[str], isteyen: str) -> list[str]:
    """Silinen Jira Bug'larını açan taslaklar portalda ölü bağlantı göstermesin (bugs şeridi)."""
    if not silinen:
        return []
    try:
        from tp_core.features.bugs.service import mark_jira_deleted
    except ImportError:
        return []
    try:
        with session_scope() as s:
            return mark_jira_deleted(s, list(silinen), neden="demo sıfırlaması", aktor=isteyen)
    except Exception as exc:  # işaret sıfırlamayı düşürmesin; denetimde görünür
        log.warning("silinen Bug taslakları işaretlenemedi: %s", exc)
        return []


def _prlari_kapat(engine: Engine, forge: Any, isteyen: str) -> list[dict[str, Any]]:
    listele = getattr(forge, "list_prs", None)
    kapat = getattr(forge, "close_pr", None)
    if listele is None or kapat is None:
        return []
    kapanan: list[dict[str, Any]] = []
    for pr in listele("open"):
        if not pr.branch.startswith(KAPATILACAK_ONEKLER) or pr.branch.startswith(KORUNAN_ONEKLER):
            continue
        with contextlib.suppress(ForgeError):
            forge.comment_pr(pr.number, KAPANIS_YORUMU)
        try:
            kapat(pr.number)
        except ForgeError as exc:
            kapanan.append({"pr": pr.number, "dal": pr.branch, "hata": str(exc)[:200]})
            continue
        kapanan.append({"pr": pr.number, "dal": pr.branch, "hata": None})
    numaralar = [k["pr"] for k in kapanan if k["hata"] is None]
    if numaralar:
        with session_scope() as s:
            for sc in s.scalars(
                # Demo forge'u varsayılan depodur (0046: platform depolarının PR'ları değil).
                select(Script).where(
                    Script.pr_no.in_(numaralar), Script.depo == "", Script.durum == "pr_open"
                )
            ).all():
                transition(s, sc, "closed", SYSTEM, "pr_open", sebep="demo sıfırlaması",
                           ozet={"pr": sc.pr_no, "isteyen": isteyen})  # fmt: skip
            for satir in s.scalars(
                select(PullRequest).where(PullRequest.number.in_(numaralar), PullRequest.depo == "")
            ).all():
                if satir.durum == "open":
                    satir.durum = "closed"
    return kapanan


def _otomasyon_demo_ayarlari() -> dict[str, Any]:
    """013 K20/K23: demo sıfırlaması onay sonrası otomatik kodu kapatır (Demo-B "Kod üret"
    düğmesiyle yürür) — yalnız demo ortamında (Jira sim'i ya da REPLAY; gerçek kurulumda
    `gercek_ortam`, dokunulmaz). Denetimli (`otomasyon.ayar`, aktör `demo`; isteyen
    `demo.reset` kaydında); hata sıfırlamayı durdurmaz, özete yazılır."""
    from tp_core.features.otomasyon import ayarlar

    try:
        with session_scope() as s:
            return ayarlar.demo_ayarlarini_yaz(s, "demo")
    except Exception:
        log.exception("demo sıfırlaması: otomasyon ayarları yazılamadı")
        return {"hata": "otomasyon ayarları yazılamadı; Otomasyon sayfasından kapatın"}


def run_reset(ctx: JobContext, engine: Engine) -> dict[str, Any]:
    demo_kipi_gerekli()
    _canli_degil("demo sıfırlama")
    isteyen = str((ctx.yuk or {}).get("isteyen") or "system")
    forge = _forge()
    yerel = _yerel_forge_mu(forge)
    try:
        sonuc = forge_demo.demo_baseline(
            forge, PgAuditLog(engine), actor=BYPASS_ACTOR, ci=lambda _s, _a: None
        )
    except ForgeError as exc:
        if not yerel:
            with engine.begin() as conn:
                append_audit(
                    conn, isteyen, "demo.reset_failed", "forge:main",
                    {"hata": str(exc)[:500], "kip": "github", "yonerge": GITHUB_INSAN_KIMLIGI_YOK},
                )  # fmt: skip
        raise PermanentJobError(f"main demo-baseline'a döndürülemedi: {exc}") from exc
    kapanan = _prlari_kapat(engine, forge, isteyen)
    ek = _web_ve_ci(engine, forge, sonuc.main_after, "baseline", isteyen)
    jira = _jira_temizle()
    isaretlenen = _silinen_buglari_isaretle(jira.get("silinen") or [], isteyen)
    otomasyon = _otomasyon_demo_ayarlari()
    ozet = {
        "isteyen": isteyen,
        "bypass_aktoru": BYPASS_ACTOR,
        "kip": "local" if yerel else "github",
        "forge": {
            "pr": sonuc.pr_number,
            "degisti": sonuc.changed,
            "main_once": sonuc.main_before,
            "main_sonra": sonuc.main_after,
            "testid": sonuc.testid,
            "denetim_id": sonuc.audit_id,
        },
        "kapanan_prlar": kapanan,
        "jira": jira,
        "otomasyon": otomasyon,
        "veritabani": {
            "durum": "dokunulmadi",
            "neden": "denetim ve geçmiş append-only; tam sıfırlama için `make reset` (denetim "
            "dışa aktarılır, sonra silinir)",
            # Silinen Bug'ları açan taslaklar: yalnızca `bug_draft_ek.yayin.jira_silindi` işareti
            # (bağlantı kaldırılır; durum/onay geçmişi değişmez).
            "jira_silindi_isaretlenen_taslaklar": isaretlenen,
        },
        **ek,
    }
    with engine.begin() as conn:
        append_audit(conn, isteyen, "demo.reset", "forge:main", ozet)
        _olay(conn, "demo.reset", ozet)
    return ozet


# ------------------------------------------------------------------------- durum


MODEL_DURUMU_EYLEM = "worker.model_mode"


def model_durumu_hesapla() -> dict[str, Any]:
    """core-worker'ın etkin model kipi; anahtarın yalnızca VARLIĞI (değer asla) yazılır."""
    from tp_core.gateway.config import GatewaySettings, resolve_mode

    gs = GatewaySettings()
    key = gs.anthropic_api_key.get_secret_value() if gs.anthropic_api_key else ""
    ws = gs.anthropic_workspace_id.get_secret_value() if gs.anthropic_workspace_id else ""
    return {
        "ayar": gs.model_mode,
        "mod": resolve_mode(gs),
        "replay_strict": bool(gs.replay_strict),
        "anahtar_var": bool(key),
        "calisma_alani_var": bool(ws),
        "saglayici": gs.model_provider,
    }


def _model_durumu_kapsami() -> str:
    """Bildirimin zinciri: bağlamdaki proje (açılış kancası her etkin projede koşar), yoksa
    `_kurulum`. Proje başına yazılır: kip projenin anahtarına göre çözülür (B1 tur 2 — tek
    `_kurulum` kaydına yazılınca son koşan proje tüm kurulumun kipini belirliyordu)."""
    from tp_core.audit.chain import zincir_projesi

    return zincir_projesi()


def model_durumunu_kaydet(conn: Any) -> None:
    """Worker açılışında model kipini bu projenin zincirine yazar (son kayıtla aynıysa yazmaz)."""
    yeni = model_durumu_hesapla()
    kapsam = _model_durumu_kapsami()
    son = conn.execute(
        text(
            "SELECT ozet FROM audit_event WHERE project_id = :pid AND eylem = :e "
            "ORDER BY id DESC LIMIT 1"
        ),
        {"pid": kapsam, "e": MODEL_DURUMU_EYLEM},
    ).scalar()
    if isinstance(son, dict) and {k: son.get(k) for k in yeni} == yeni:
        return
    append_audit(conn, "system", MODEL_DURUMU_EYLEM, "core-worker", yeni, project_id=kapsam)


def model_durumlarini_yenile() -> int:
    """Her etkin projenin kip bildirimini yeniden doğrular (core-worker periyodik turu).

    Varsayılan dışı projelerin anahtarı Home'dan çalışma anında değişebilir (Secret Manager,
    yeniden başlatma yok) ve çalışma anında yeni proje eklenebilir; açılış bildirimi tek başına
    bayat kalırdı (B1 tur 3). Kayıt değişmediyse yazılmaz (`model_durumunu_kaydet` tekilleştirir).
    Bir projenin hatası diğerlerini durdurmaz. Yeniden doğrulanan proje sayısı."""
    from tp_core.db import get_engine
    from tp_core.proje.baglam import kurulu_projeler, proje_icinde

    engine = get_engine()
    with engine.connect() as conn:
        projeler = kurulu_projeler(conn)
    n = 0
    for pid in projeler:
        try:
            with proje_icinde(pid, kaynak="sistem"), engine.begin() as conn:
                model_durumunu_kaydet(conn)
            n += 1
        except Exception as exc:
            log.warning("Model kipi bildirimi yenilenemedi (%s): %s", pid, type(exc).__name__)
    return n


def model_durumu_oku(session: Session) -> dict[str, Any] | None:
    """`/demo/status` → `model`: core-worker'ın bu proje için son açılış bildirimi; projenin kaydı
    yoksa kurulum geneli (eski sürüm) kayıt; o da yoksa null (bilinmiyor)."""
    kapsam = _model_durumu_kapsami()
    row = None
    for pid in dict.fromkeys((kapsam, KURULUM)):
        row = session.execute(
            text(
                "SELECT ozet, zaman FROM audit_event WHERE project_id = :pid AND eylem = :e "
                "ORDER BY id DESC LIMIT 1"
            ),
            {"pid": pid, "e": MODEL_DURUMU_EYLEM},
        ).first()
        if row is not None:
            break
    if row is None or not isinstance(row[0], dict):
        return None
    ozet = dict(row[0])
    ozet["aciklama"] = f"core-worker açılışında bildirdi ({row[1].isoformat()})"
    ozet["zaman"] = row[1].isoformat()
    return ozet


def degerlendirme_durumu() -> list[dict[str, Any]] | dict[str, Any]:
    """Prompt paketlerinin değerlendirme durumu (rules/evaluations.yaml; "canlı değerlendirme
    bekliyor" dürüst etiketiyle). Okunamazsa `{hata}` (portal "bilinmiyor" gösterir)."""
    from tp_core.gateway.config import find_rules_dir
    from tp_core.gateway.evaluation import evaluation_statuses

    try:
        st = evaluation_statuses(find_rules_dir())
    except Exception as exc:
        return {"hata": str(exc)[:200]}
    return [
        {"paket": s.bundle_id, "surum": s.prompt_version, "durum": s.status, "etiket": s.label}
        for s in sorted(st.values(), key=lambda s: s.bundle_id)
    ]


# Canlı: `/demo/status` her sayfada 3-8 sn sürüyordu (GitHub kipinde forge okumaları: main/tag
# head'i, testid durumu, uygulama karşılaştırması — her biri GitHub API çağrısı). Forge bölümü
# süreç içinde kısa süre önbelleğe alınır; süresi dolunca bayat değer hemen döner ve arka planda
# yenilenir (yanıt beklemez). Demo eylemi (kır/sıfırla) önbelleği siler. Süre:
# `TP_DEMO_DURUM_ONBELLEK_S` (varsayılan 30; 0 → önbellek yok).
_FORGE_ONBELLEK: dict[str, Any] = {"zaman": None, "deger": None, "yenileniyor": False}
_FORGE_KILIT = threading.Lock()


def durum_onbellek_s() -> int:
    try:
        return max(0, int((os.environ.get("TP_DEMO_DURUM_ONBELLEK_S") or "").strip() or 30))
    except ValueError:
        return 30


def durum_onbellegini_temizle() -> None:
    with _FORGE_KILIT:
        _FORGE_ONBELLEK.update(zaman=None, deger=None)


def _forge_bolumu(forge: Any) -> dict[str, Any]:
    """Forge'a bağlı alanlar: `forge`, `locator_durumu`, `uygulama` (eşleşme dahil)."""
    out: dict[str, Any] = {}
    try:
        main = forge.head_sha("main")
        web_testid = forge_demo.testid_state(forge, "main")
        e2e_testid = forge_demo.e2e_testid_state(forge, "main")
        out["forge"] = {"main": main, "testid": web_testid, "e2e_testid": e2e_testid}
        out["locator_durumu"] = forge_demo.locator_durumu(web_testid, e2e_testid)
        try:
            baseline = forge.head_sha(forge_demo.BASELINE_TAG)
        except ForgeError:
            baseline = None
        out["forge"].update(
            baseline=baseline, main_baseline_mi=forge_demo.main_is_baseline(forge, main, baseline)
        )
    except ForgeError as exc:
        out["forge"] = {"hata": str(exc)[:300]}
        main = None
    calisan = _calisan()
    out["uygulama"] = calisan.as_dict()
    if main:
        eslesiyor, neden = web.uygulama_eslesiyor(forge, main, calisan.sha)
        out["uygulama"].update(main_ile_eslesiyor=eslesiyor, neden=neden)
        if not eslesiyor:
            out["uygulama"]["yonerge"] = web.YONERGE
    return out


class _WorkerForge:
    """İşaret: forge bölümü bu süreçte değil `demo.durum_oku` işiyle core-worker'da okunur."""


_WORKER_FORGE = _WorkerForge()
# Worker sonucu henüz yoksa dönen geçici bölüm bu anahtarı taşır: önbelleğe yazılmaz.
_GECICI = "_gecici"


def _worker_durumlu() -> bool:
    """Bu süreç forge'u kendisi kuramıyor mu: GitHub App kipi + bağlantı token'ı alamayan süreç
    (core-api). Test fabrikası verilmişse her zaman doğrudan yol (codegen `_worker_algilamali`)."""
    if _factories.get("forge") is not None:
        return False
    from tp_core.home_config import baglanti
    from tp_core.integrations import proje_ortami

    if baglanti.yetkili_surec():
        return False
    try:
        return proje_ortami.baglanti_kipi("github") == "app"
    except Exception:  # config okunamadı: doğrudan yol kendi hatasını raporlar
        log.warning("demo durumu: bağlantı kipi okunamadı", exc_info=True)
        return False


def _worker_forge_bolumu() -> dict[str, Any]:
    """`demo.durum_oku` işini (dilim başına tekil) kuyruğa alır, en çok `DURUM_BEKLEME_S` bekler.
    Sonuç yoksa forge bölümü `bekliyor` (geçici; önbelleğe yazılmaz), uygulama yerelden okunur."""
    from tp_core.db import get_engine
    from tp_core.features.publish.service import job_status

    dilim = int(time.time() // DURUM_DILIM_S)
    durum_, sonuc, hata = "queued", None, None
    try:
        with session_scope() as s:
            job_id = enqueue(
                s.connection(),
                DURUM_JOB,
                {},
                idempotency_key=f"{DURUM_JOB}:{dilim}",
                max_deneme=1,
                zaman_asimi_s=120,
            )
        engine = get_engine()
        bitis = time.monotonic() + DURUM_BEKLEME_S
        while True:
            durum_, sonuc, hata = job_status(engine, job_id)
            if durum_ in ("done", "failed", "cancelled") or time.monotonic() >= bitis:
                break
            time.sleep(DURUM_YOKLAMA_S)
    except Exception as exc:
        log.warning("demo durum işi kuyruğa alınamadı: %s", exc)
        return _gecici_bolum(f"Kod deposu okuma işi kuyruğa alınamadı ({type(exc).__name__})")
    if durum_ == "done" and isinstance(sonuc, Mapping) and isinstance(sonuc.get("forge"), Mapping):
        return dict(sonuc)
    if durum_ in ("failed", "cancelled"):
        log.warning("demo durum işi %s: %s", durum_, hata)
        return _gecici_bolum(f"Kod deposu okunamadı (arka plan işi: {durum_})")
    return _gecici_bolum(DURUM_SURUYOR, bekliyor=True)


def _gecici_bolum(neden: str, *, bekliyor: bool = False) -> dict[str, Any]:
    forge: dict[str, Any] = {"hata": neden}
    if bekliyor:
        forge["bekliyor"] = True
    return {"forge": forge, "uygulama": _calisan().as_dict(), _GECICI: True}


def run_durum_oku(ctx: JobContext) -> dict[str, Any]:
    """`demo.durum_oku` (core-worker): durum ekranının forge bölümü. Hata işi düşürmez: forge
    okunamazsa `forge.hata` dolu döner."""
    try:
        forge: Any = _forge()
    except ForgeError as exc:
        forge = _ForgeYok(str(exc))
    return _forge_bolumu(forge)


def _bolum_hesapla(forge: Any) -> dict[str, Any]:
    return _worker_forge_bolumu() if forge is _WORKER_FORGE else _forge_bolumu(forge)


def _forge_bolumu_onbellekli(forge: Any) -> dict[str, Any]:
    ttl = durum_onbellek_s()
    if ttl <= 0:
        out = _bolum_hesapla(forge)
        out.pop(_GECICI, None)
        return out
    simdi = time.monotonic()
    with _FORGE_KILIT:
        zaman, deger = _FORGE_ONBELLEK["zaman"], _FORGE_ONBELLEK["deger"]
        taze = deger is not None and zaman is not None and simdi - zaman < ttl
        arka_plan = deger is not None and not taze and not _FORGE_ONBELLEK["yenileniyor"]
        if arka_plan:
            _FORGE_ONBELLEK["yenileniyor"] = True
    if taze:
        return dict(deger)
    if deger is not None:
        if arka_plan:
            threading.Thread(
                target=baglamla(_arka_planda_yenile), args=(forge,), daemon=True
            ).start()
        return dict(deger)
    yeni = _bolum_hesapla(forge)
    if yeni.pop(_GECICI, False):
        return yeni
    with _FORGE_KILIT:
        _FORGE_ONBELLEK.update(zaman=time.monotonic(), deger=yeni)
    return dict(yeni)


def _arka_planda_yenile(forge: Any) -> None:
    try:
        yeni = _bolum_hesapla(forge)
        if yeni.pop(_GECICI, False):
            return  # worker sonucu yok: bayat değer kalır, sonraki istek yeniden dener
        with _FORGE_KILIT:
            _FORGE_ONBELLEK.update(zaman=time.monotonic(), deger=yeni)
    except Exception:
        log.exception("demo durumu arka planda yenilenemedi")
    finally:
        with _FORGE_KILIT:
            _FORGE_ONBELLEK["yenileniyor"] = False


# Kod üretimindeki REPLAY ön kontrolü (codegen `replay_temel_durum_kontrolu`) GitHub App kipinde
# testid durumunu bu önbellekten okur; bundan eski bilgi kullanılmaz, taze okuma denenir.
REPLAY_DURUM_MAX_YAS_S = 120.0


def worker_testid_durumu() -> tuple[str | None, str | None]:
    """(main'deki web testid'i, okunamadı nedeni) — core-api'de forge kurulmadan.

    GitHub App kipinde forge yalnız core-worker'da kurulabilir: `demo.durum_oku` işinin bu süreçte
    önbelleğe alınan sonucu (`/demo/status` ile aynı) kullanılır. Önbellek `REPLAY_DURUM_MAX_YAS_S`
    sn'den eskiyse ya da yoksa iş kuyruğa alınıp en çok `DURUM_BEKLEME_S` sn beklenir. Sonuç
    alınamazsa ya da testid belirsizse ikinci eleman Türkçe neden taşır (sessiz atlama yok).
    """
    simdi = time.monotonic()
    with _FORGE_KILIT:
        zaman, deger = _FORGE_ONBELLEK["zaman"], _FORGE_ONBELLEK["deger"]
    taze = deger is not None and zaman is not None and simdi - zaman < REPLAY_DURUM_MAX_YAS_S
    if taze:
        bolum: Mapping[str, Any] = deger
    else:
        bolum = _worker_forge_bolumu()
        if not bolum.get(_GECICI):
            yeni = dict(bolum)
            with _FORGE_KILIT:
                _FORGE_ONBELLEK.update(zaman=time.monotonic(), deger=yeni)
    forge_ = bolum.get("forge") if isinstance(bolum.get("forge"), Mapping) else {}
    testid = forge_.get("testid")
    if bolum.get(_GECICI) or forge_.get("hata"):
        return None, str(forge_.get("hata") or "kod deposu okunamadı")[:300]
    if testid not in (forge_demo.OLD_TESTID, forge_demo.NEW_TESTID):
        return None, f"main'deki Sepete ekle düğmesinin kimliği belirsiz ({testid or 'yok'})"
    return str(testid), None


def durum(forge: Any | None = None, session: Session | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"forge": {}, "uygulama": {}, "web_yenileme_istegi": None}
    # Önbellek yalnız varsayılan forge'da (API ucu); verilen forge (test, iş) her zaman taze okur.
    onbellekli = forge is None and _factories.get("forge") is None
    if forge is None and _worker_durumlu():
        # GitHub App kipi (Config R1): kurulum token'ı yalnız core-worker'da → forge bölümü
        # `demo.durum_oku` işiyle okunur (core-api forge kuramaz; eskiden "okunamıyor" dönerdi).
        forge = _WORKER_FORGE
    elif forge is None:
        try:
            forge = _forge()
        except ForgeError as exc:
            # GitHub kipinde core-api yalnız salt okuma token'ıyla (GITHUB_READ_TOKEN) okur;
            # tanımlı değilse durum ucu 500 vermez, forge bilgisi hata olarak döner.
            forge = _ForgeYok(str(exc))
            onbellekli = False
    out["degerlendirme"] = degerlendirme_durumu()
    yerel = forge is not _WORKER_FORGE and _yerel_forge_mu(forge)
    out["locator_demo"] = (
        {"destekleniyor": True, "neden": None}
        if yerel
        else {"destekleniyor": True, "neden": None, "kip": "github", "not": GITHUB_LOCATOR_NOTU}
    )
    if session is not None:
        try:
            out["model"] = model_durumu_oku(session)
        except Exception:  # durum ucu yine yanıt verir; model bilinmiyor
            out["model"] = None
        try:
            out["onarim_on_kosulu"] = onarim_on_kosulu(session)
        except Exception as exc:  # durum ucu yine yanıt verir
            out["onarim_on_kosulu"] = {"hazir": None, "hata": str(exc)[:200]}
    if onbellekli:
        out.update(_forge_bolumu_onbellekli(forge))
    else:
        bolum = _bolum_hesapla(forge)
        bolum.pop(_GECICI, None)
        out.update(bolum)
    out["web_yenileme_istegi"] = web.bekleyen_istek()
    # Host izleyicisinin kalp atışı (dosya okuması; önbelleksiz): portal normal yeniden kurulumu
    # (izleyici canlı) nötr, kalp atışı yokken uyarı olarak gösterir.
    iz = web.izleyici_durumu()
    out["web_izleyici"] = {"calisiyor": bool(iz.get("calisiyor")), "yas_s": iz.get("yas_s")}
    return out


# ------------------------------------------------------------- Jira durum (yalnız jira-sim)

_JIRA_KEY = re.compile(r"^[A-Z][A-Z0-9_]{0,19}-[1-9][0-9]{0,8}$")


class DemoJiraYok(WorkflowError):
    """Demo Jira kontrolü yalnız jira-sim'e karşı çalışır (gerçek Jira'ya demo yazımı yok)."""

    status_code = 409


class DemoJiraGecisYok(WorkflowError):
    status_code = 409


class DemoJiraIssueYok(WorkflowError):
    status_code = 404


def _jira_sim_mi() -> bool:
    """Demo Jira kontrolü yalnız jira-sim'e: yapılandırma simülatörü göstermeli VE uç kendini
    jira-sim olarak tanıtmalı (`RestJira.simulator_mu`, sim'e özgü `/health`). Host adına tek
    başına güvenilmez (localhost tüneli/proxy gerçek Jira'ya çıkabilir)."""
    f = _factories.get("jira_sim_mi")
    if f is not None:
        return bool(f())
    from tp_core.features.requirements import services as req_services
    from tp_core.integrations.jira import get_jira_settings, oauth_kipi

    ayar = get_jira_settings()
    if not ayar.is_simulator or oauth_kipi(ayar.pid):  # gerçek Jira: istemci kurulmaz
        return False
    dogrula = getattr(req_services.jira(), "simulator_mu", None)
    return bool(dogrula()) if callable(dogrula) else False


def jira_durum_tasi(user: Principal, jira_key: str, durum: str) -> dict[str, Any]:
    """`POST /demo/jira-status`: jira-sim'deki story'yi verilen duruma taşır (gerçek Jira
    biçimindeki geçiş uçlarıyla). Sprint otomasyonu provası: story "QA To Do"ya gelince Jira
    durum tetiği onu çeker (specs/013 §3.4). Gerçek Jira'da 409; hiçbir istek gönderilmez.
    """
    from tp_core.features.requirements import services as req_services
    from tp_core.integrations.jira import JiraNotFound

    if not _jira_sim_mi():
        raise DemoJiraYok("Demo Jira kontrolü yalnız jira-sim ile çalışır (gerçek Jira bağlı)")
    key = jira_key.strip().upper()
    if not _JIRA_KEY.fullmatch(key):
        raise DemoJiraIssueYok(f"Geçersiz Jira anahtarı: {jira_key!r}")
    hedef = " ".join(durum.split())
    jira = req_services.jira()
    try:
        onceki = jira.get_issue(key).status
        if " ".join(onceki.split()).casefold() == hedef.casefold():
            return {"jira_key": key, "onceki": onceki, "durum": onceki, "degisti": False}
        gecis = next(
            (
                t for t in jira.transitions(key)
                if " ".join(str((t.get("to") or {}).get("name") or "").split()).casefold()
                == hedef.casefold()
            ),
            None,
        )  # fmt: skip
        if gecis is None:
            raise DemoJiraGecisYok(f"{key} için '{hedef}' durumuna geçiş yok")
        jira.transition(key, str(gecis["id"]))
    except JiraNotFound as exc:
        raise DemoJiraIssueYok(f"Jira kaydı bulunamadı: {key}") from exc
    yeni = str((gecis.get("to") or {}).get("name") or hedef)
    with session_scope() as s:
        audit_on_commit(
            s, user.kullanici_adi, "demo.jira_status", f"jira:{key}",
            {"onceki": onceki, "durum": yeni},
        )  # fmt: skip
    return {"jira_key": key, "onceki": onceki, "durum": yeni, "degisti": True}
