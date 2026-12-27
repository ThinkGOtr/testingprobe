"""`/scripts` yanıtları (portal `Script` / `ScriptDetay` tipleri, review-portal/src/api/types.ts).

core-api forge'a erişmez (`tp_forge` yalnızca core-worker'da): PR bilgisi çekirdeğin
`pull_request` kaydından okunur. Check'ler LocalForge kipinde `TP_ARTIFACTS_PATH/checks/<sha>.json`
dosyasından (yerel CI sonucu, core-api'de salt okunur bağlı), GitHub kipinde core-worker PR
senkronunun (`service.sync_prs`) `pull_request.checks` kolonuna yazdığı kopyadan okunur. GitHub
kopyası yoksa ya da güncel head'e ait değilse (bayat) zorunlu check'ler `pending` sayılır.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from tp_core.config import get_settings
from tp_core.features.codegen import depo as depolar
from tp_core.features.codegen import platform as platformlar
from tp_core.features.codegen.browser import AgentConfig, sayfa_adresi
from tp_core.features.codegen.checks import onerilen_imza
from tp_core.features.codegen.classify import GORUNEN_ADIMLAR
from tp_core.features.codegen.ozet import ham_cikti, insan_ozeti
from tp_core.features.codegen.service import (
    AJAN_BAYILERI,
    adim5_butce_s,
    dal_engeli,
    merge_kabul_gerekceleri,
    screenshot_url,
)
from tp_core.features.testveri import service as testveri
from tp_core.integrations.forge import (
    DIL_LISTESI_ENV,
    GITHUB_REQUIRED_CHECKS,
    LOCAL_REQUIRED_CHECKS,
    PLATFORMS_ENV,
    REQUIRED_CHECKS_ENV,
    WEB_DILLERI_ENV,
    ForgeValidationError,
    etkin_dil_ciftleri,
    etkin_platformlar,
    etkin_web_dilleri,
    github_required_checks,
    local_required_checks,
    parse_required_checks,
    validate_required_checks,
)
from tp_core.models import PullRequest, Script, ScriptTestCase, StepMapping
from tp_core.models.codegen_feature import ScriptAdim, ScriptCodegen, ScriptKontrol
from tp_core.ports import CheckRun
from tp_core.proje.ayar import ayar
from tp_core.workflow.service import content_hash_of

_SHA_RE = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
_EKRAN_RE = re.compile(r"codegen/[0-9a-f-]{36}/step-\d{1,4}\.png")


def _gorunum(platform: str | None, depo: str | None) -> Mapping[str, str] | None:
    """Platform deposunun config görünümü (0046); varsayılan depoda None (bugünkü `ayar` yolu)."""
    if not depolar.normalize(depo):
        return None
    return depolar.gorunum(platform, depo)


def _forge_ayarlari(platform: str | None = None, depo: str | None = None) -> dict[str, str]:
    """Bağlamdaki projenin (ayrı platform deposunda o deponun) forge ayarları
    (`etkin_platformlar`/`etkin_web_dilleri` girdisi)."""
    g = _gorunum(platform, depo)
    oku = ayar if g is None else g.get
    adlar = (PLATFORMS_ENV, WEB_DILLERI_ENV, *DIL_LISTESI_ENV.values())
    return {ad: deger for ad in dict.fromkeys(adlar) if (deger := oku(ad)) is not None}


def depo_alanlari(depo: str | None) -> dict[str, str]:
    """API yanıtlarının depo alanları (platform-depo sözleşmesi): `depo` (`''` = varsayılan) ve
    `depo_adi` (gösterim, `sahip/ad`; okunamazsa kimlik)."""
    d = depolar.normalize(depo)
    try:
        adi = depolar.depo_adi(d)
    except Exception:  # gösterim adı yalnız bilgi: config okunamazsa kimlik
        adi = d
    return {"depo": d, "depo_adi": adi}


def required_checks(platform: str | None = None, depo: str | None = None) -> tuple[str, ...]:
    """Merge kapısının yapılandırılmış zorunlu listesi. Platform deposu (0046): kayıtlı depo
    (`depo`, `platform` ipucu) ayrıysa o deponun `TP_REQUIRED_CHECKS` kaplaması (taban liste
    DEVRALINMAZ: web check'leri mobil depoda oluşmaz → merge kilidi) ve o depoya düşen
    platformlar; web dilleri yalnız varsayılan depoda."""
    forge = get_settings().forge
    varsayilan = LOCAL_REQUIRED_CHECKS if forge == "local" else GITHUB_REQUIRED_CHECKS
    g = _gorunum(platform, depo)
    try:
        liste = parse_required_checks(
            ayar(REQUIRED_CHECKS_ENV) if g is None else g.get(REQUIRED_CHECKS_ENV), varsayilan
        )
    except ForgeValidationError:
        liste = tuple(varsayilan)
    if forge != "github":
        # LocalForge: platform kontrolleri PR'a göre eklenir (`yerel_zorunlu_checkler`).
        return liste
    try:
        # GitHub: etkin platformların ve web dillerinin iş akışı check'leri (`TP_PLATFORMS`,
        # `TP_WEB_DILLERI`; GitHubForge ile aynı). Geçersiz değer `pr_checks`'te engel olur.
        env = _forge_ayarlari(platform, depo)
        # 014: açık ve seçili (platform, dil) çiftlerinin iş akışı check'leri.
        ciftler = etkin_dil_ciftleri(env)
        if g is not None:
            # Ayrı depoda web yok: `web-java` eklenmez (TP_WEB_DILLERI kaplamada boş).
            ciftler = tuple(c for c in ciftler if c[0] != "web")
            return github_required_checks(liste, etkin_platformlar(env), (), dil_ciftleri=ciftler)
        return github_required_checks(
            liste, etkin_platformlar(env), etkin_web_dilleri(env), dil_ciftleri=ciftler
        )
    except ForgeValidationError:
        return liste


def read_checks(sha: str | None) -> list[dict[str, Any]]:
    """`checks/<sha>.json` (LocalForge biçimi); yoksa/okunamazsa []."""
    if not sha or not _SHA_RE.fullmatch(sha):
        return []
    yol = Path(get_settings().checks_dir) / f"{sha}.json"
    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return _gecerli_checkler(veri.get("checks", []) if isinstance(veri, dict) else veri)


def _gecerli_checkler(liste: Any) -> list[dict[str, Any]]:
    if not isinstance(liste, list):
        return []
    return [c for c in liste if isinstance(c, dict) and isinstance(c.get("name"), str)]


def github_checks(sha: str | None, kayit: PullRequest | None) -> list[dict[str, Any]] | None:
    """GitHub kipi: core-worker'ın `pull_request.checks` kopyası. Kopya yoksa ya da `checks_sha`
    istenen head değilse (dal güncellendi, senkron henüz koşmadı) None: durum bilinmiyor."""
    if not sha or kayit is None or kayit.checks is None or kayit.checks_sha != sha:
        return None
    return _gecerli_checkler(kayit.checks)


def github_kapi_zorunlu(
    yapilandirilmis: Sequence[str], kayit: PullRequest | None
) -> tuple[str, ...]:
    # Ayrı platform deposunda (0046) web yok: kapalı taraf `web-java` eklemez.
    """GitHub merge kapısının zorunlu listesi (MİM-D3: kapıyla AYNI sonuç). core-worker PR
    senkronu `GitHubForge.zorunlu_checkler(head, base)` sonucunu (K-T13: hedef dal ∪ head
    `web-java.yml`, okunamazsa kapalı taraf) `pull_request.zorunlu_checkler`'e yazar; liste
    `checks_sha` head'ine aittir (`github_checks` ile birlikte okunur). Yapılandırmayla birleşir
    (`github_required_checks`, MİM-D4). Kayıt yoksa (eski kopya) kapalı taraf: `web-java`
    zorunlu."""
    sakli = kayit.zorunlu_checkler if kayit is not None else None
    if isinstance(sakli, list) and all(isinstance(a, str) for a in sakli):
        try:
            return validate_required_checks([*yapilandirilmis, *sakli])
        except ForgeValidationError:
            pass  # bozuk kopya → kapalı taraf
    ayri = kayit is not None and bool(depolar.normalize(kayit.depo))
    return github_required_checks(yapilandirilmis, (), web_java_is_akisi=not ayri)


def script_pr_kaydi(sc: Script) -> PullRequest | None:
    """Script'in PR kaydı (script'in bağlı olduğu oturumdan); oturum yoksa None."""
    if sc.pr_no is None:
        return None
    s = object_session(sc)
    return s.get(PullRequest, PullRequest.anahtar(sc.pr_no, sc.depo)) if s is not None else None


def _check_durumu(c: dict[str, Any]) -> str:
    if c.get("status") != "completed":
        return "pending"
    return {"success": "passed", "skipped": "skipped"}.get(str(c.get("conclusion")), "failed")


def pr_degisen_yollari(sc: Script | None) -> list[str]:
    """Script PR'ının değiştirdiği forge yolları. Üretilen test PR'ı tek dosyalık commit'tir
    (`commit_files({dosya_yolu: …})`); dal güncellemesi main'i birleştirir, merge tabanına göre
    fark yine bu dosyadır. Bilinmiyorsa boş liste (kapı yapılandırılmış listeye düşer)."""
    return [sc.dosya_yolu] if sc is not None and sc.dosya_yolu else []


def _check_run(c: dict[str, Any]) -> CheckRun | None:
    try:
        return CheckRun(
            name=c["name"],
            status=c.get("status") if c.get("status") in ("queued", "in_progress") else "completed",
            conclusion=c.get("conclusion")
            if c.get("conclusion") in ("success", "failure", "cancelled", "skipped")
            else None,
        )
    except (KeyError, ValueError):
        return None


def yerel_zorunlu_checkler(
    ham: Sequence[dict[str, Any]],
    degisen: Sequence[str],
    platform: str | None = None,
    dil: str | None = None,
    repodaki_web_dilleri: Sequence[str] = (platformlar.TS,),
    depo: str | None = None,
) -> tuple[tuple[str, ...], str | None]:
    """LocalForge merge kapısıyla AYNI kural (`forge.local_required_checks`): portal ve
    `merge_pr` aynı zorunlu listeyi görür. Script'in kendi check'i (`platform.check_adi`:
    uygulama `local-ci-<platform>`, web + Java `local-ci-web-java`; K-T1) henüz kaydedilmemişse
    de zorunlu listeye girer ("yok"): kapı da aynısını bekler. Test kökleri dışında değişiklik
    varsa `repodaki_web_dilleri`'nin her birinin check'i zorunludur (K-T11; script PR'ı yalnız
    üretilen test dosyasını değiştirdiğinden portalda bu dal pratikte tetiklenmez)."""
    kosular = [k for k in (_check_run(c) for c in ham) if k is not None]
    kendi = platformlar.check_adi(platform, platformlar.dil(platform, dil))
    beklenen = kendi if kendi != LOCAL_REQUIRED_CHECKS[0] else None
    if beklenen and beklenen not in {k.name for k in kosular}:
        kosular.append(CheckRun(name=beklenen, status="queued"))
    try:
        return local_required_checks(
            required_checks(platform, depo), kosular, list(degisen), repodaki_web_dilleri
        )
    except ForgeValidationError:
        return required_checks(platform, depo), None


def pr_checks(
    sha: str | None,
    kayit: PullRequest | None = None,
    *,
    degisen: Sequence[str] = (),
    platform: str | None = None,
    dil: str | None = None,
    depo: str | None = None,
) -> tuple[list[dict[str, Any]], str | None, list[str]]:
    """(portal check listesi, ci özeti, zorunlu check engelleri).

    LocalForge: `checks/<sha>.json`; zorunlu liste merge kapısının kuralıdır
    (`yerel_zorunlu_checkler`; `degisen` = PR'ın değiştirdiği yollar, `platform` = script'in
    platformu). GitHub: `kayit` (PR kaydı) üzerindeki worker kopyası; kopya yok/bayatsa zorunlu
    check'ler `pending` (asla `passed` değil); platform iş akışları `TP_PLATFORMS` ile zorunlu."""
    # Platform deposu (0046): zorunlu liste PR'ın kayıtlı deposununkidir (`depo`; yoksa kayıttaki).
    if depo is None and kayit is not None:
        depo = kayit.depo
    zorunlu = required_checks(platform, depo)
    ek_engel: str | None = None
    if get_settings().forge == "github":
        try:
            env = _forge_ayarlari(platform, depo)
            etkin_platformlar(env)
            etkin_web_dilleri(env)
        except ForgeValidationError as exc:
            # GitHubForge.from_env aynı hatayla kurulamaz (merge kapalı): portal "merge
            # edilebilir" göstermesin.
            ek_engel = f"Yapılandırma hatası: {exc}"
        ham = github_checks(sha, kayit)
        if ham is not None:
            zorunlu = github_kapi_zorunlu(zorunlu, kayit)
        if ham is None:
            if not sha:
                return (
                    [],
                    None,
                    [
                        *(f"Zorunlu kontrol '{ad}': yok" for ad in zorunlu),
                        *([ek_engel] if ek_engel else []),
                    ],
                )
            bekleyen = [
                {
                    "ad": ad,
                    "durum": "pending",
                    "zorunlu": True,
                    "url": None,
                    "aciklama": "GitHub check durumu henüz alınmadı (PR senkronu bekleniyor)",
                }
                for ad in zorunlu
            ]
            return (
                bekleyen,
                "pending",
                [
                    *(f"Zorunlu kontrol '{ad}': pending" for ad in zorunlu),
                    *([ek_engel] if ek_engel else []),
                ],
            )
    else:
        ham = read_checks(sha)
        zorunlu, ek_engel = yerel_zorunlu_checkler(ham, degisen, platform, dil, depo=depo)
    son: dict[str, dict[str, Any]] = {}
    for c in ham:
        son[c["name"]] = c
    liste = [
        {
            "ad": ad,
            "durum": _check_durumu(c),
            "zorunlu": ad in zorunlu,
            "url": c.get("url"),
            "aciklama": None,
        }
        for ad, c in son.items()
    ]
    engeller = []
    durumlar = []
    for ad in zorunlu:
        c = son.get(ad)
        d = _check_durumu(c) if c else "yok"
        durumlar.append(d)
        if d != "passed":
            engeller.append(f"Zorunlu kontrol '{ad}': {d}")
    if ek_engel:
        engeller.append(ek_engel)
    if not son:
        ci = None
    elif all(d == "passed" for d in durumlar):
        ci = "passed"
    elif any(d == "failed" for d in durumlar):
        ci = "failed"
    else:
        ci = "pending"
    return liste, ci, engeller


def _pr(session: Session, sc: Script, cg: ScriptCodegen) -> dict[str, Any] | None:
    if sc.pr_no is None:
        return None
    kayit = session.get(PullRequest, PullRequest.anahtar(sc.pr_no, sc.depo))
    checks, ci, _ = pr_checks(
        sc.head_sha,
        kayit,
        degisen=pr_degisen_yollari(sc),
        platform=sc.platform,
        dil=sc.dil,
        depo=sc.depo or "",
    )
    return {
        "number": sc.pr_no,
        # 0046: PR'ın deposu (`''` = varsayılan; eylemler `/prs/{n}/…?depo=` ile) ve gösterim adı.
        **depo_alanlari(sc.depo),
        "url": cg.pr_url,
        "baslik": kayit.baslik if kayit else (cg.baslik or ""),
        "branch": sc.branch or (kayit.branch if kayit else ""),
        "durum": kayit.durum if kayit else ("merged" if sc.durum == "merged" else "open"),
        "ci": ci,
        "icerik_hash": content_hash_of(sc),
        "head_sha": sc.head_sha,
        "checks": checks,
        "forge": get_settings().forge,
        # PR açıklaması (prbody: izlenebilirlik, eşleme, yerel kontrol, denetim zinciri başı).
        # LocalForge'un PR sayfası yoktur; portal bunu "PR açıklaması" olarak gösterir.
        "govde": kayit.govde if kayit else None,
        # Dal main'in gerisinde mi (başka PR merge edildi) ve güncelleme durumu.
        "dal": _dal(cg),
        # Merge bilgisi (portal "Birleştirildi — <kim> · merge commit <sha>"); açık PR'da null.
        "merge_sha": kayit.merge_sha if kayit else None,
        "merge_eden": kayit.merge_eden if kayit else None,
        "merge_zamani": (
            kayit.guncelleme.isoformat() if kayit and kayit.durum == "merged" else None
        ),
    }


def _dal(cg: ScriptCodegen) -> dict[str, Any]:
    d = cg.dal or {}
    return {
        "geride": bool(d.get("geride")),
        "guncelleme": d.get("guncelleme"),
        "neden": d.get("neden"),
        "onceki_head": d.get("onceki_head"),
    }


def _break_verify(sc: Script, cg: ScriptCodegen) -> dict[str, Any]:
    kd = sc.kirma_dogrulama or {}
    asamalar = kd.get("asamalar") or [
        {"ad": ad, "sonuc": "pending", "run_id": None, "zaman": None}
        for ad in ("baseline", "broken", "restored")
    ]
    if cg.break_durum == "not_applicable" and not kd.get("mutasyonlar"):
        asamalar = []  # B22: koşu yapılmadı (uygun mutasyon yok)
    return {
        "durum": cg.break_durum,
        "asamalar": asamalar,
        "neden": kd.get("neden"),
        # B22: denenen mutasyonlar `{kod, ad, sonuc: pending|yakalandi|yesil|etkisiz|hata}`;
        # `etkisiz`: yeşil kaldı ama testin verisine uygulanabilirliği belirlenemedi (Ö3).
        "mutasyonlar": list(kd.get("mutasyonlar") or []),
    }


log = logging.getLogger(__name__)

# 014 müşteri CI özeti: (depo, platform, dil, head_sha) → (zaman, özet). Kalıcı kayıt/poll yok:
# script okunurken GitHub check + tp-results okunur; aynı head için kısa süre önbellekte kalır.
_MCI_ONBELLEK: dict[tuple[str, str, str, str], tuple[float, dict[str, Any] | None]] = {}
_MCI_KILIT = threading.Lock()
MCI_ONBELLEK_S = 60.0
_MCI_ONBELLEK_MAX = 256

# GitHub App kipinde (Config R1) kurulum token'ı yalnız core-worker'da alınır: core-api forge/CI
# istemcisi kuramaz. Özet `codegen.musteri_ci_durum` işiyle (anlık şerit) worker'da hesaplanır;
# API işi (dilim başına tekil) kuyruğa alır ve script detayında en çok `MCI_BEKLEME_S` bekler.
MCI_JOB = "codegen.musteri_ci_durum"
MCI_DILIM_S = 60
MCI_BEKLEME_S = 8.0  # portal nginx /api/ zaman aşımı 30 sn
MCI_YOKLAMA_S = 0.2
MCI_OKUNUYOR = "Müşteri CI durumu arka plan servisinde okunuyor; birkaç saniye sonra yenileyin."
_SHA = re.compile(r"^[0-9a-f]{7,64}$")


def _mci_okunamadi(
    p: str, d: str, sha: str, neden: str, *, okunuyor: bool = False
) -> dict[str, Any]:
    """Okuma hatası yutulmaz: portal kartı `okuma_hatasi` ile "durum okunamadı" gösterir."""
    from tp_core.features import musteri_ci as mci

    return {
        "check_adi": mci.is_adi(p, d),
        "durum": "bilinmiyor",
        "hat_durumu": None,
        "head_sha": sha,
        "run_url": None,
        "tamamlanma": None,
        "sonuc": None,
        "artefakt": None,
        "neden": None,
        "okuma_hatasi": neden[:300],
        "okunuyor": okunuyor,
    }


def _musteri_ci_dogrudan(depo: str, p: str, d: str, sha: str) -> dict[str, Any]:
    """Bu süreçte forge + GitHub Actions istemcisiyle özet (token kipi / core-worker).
    Hata yükselir."""
    from tp_core.features import musteri_ci as mci
    from tp_core.features.ci import services as ci_services
    from tp_core.features.codegen.service import _forge_depo

    g = mci.hat_durumu(_forge_depo(depo or None, p), ci_services.github(depo, p), sha, p, d)
    return mci.portal_musteri_ci(g, sha)


def _musteri_ci_worker(depo: str, p: str, d: str, sha: str, bekleme_s: float) -> dict[str, Any]:
    """App kipi (core-api): `codegen.musteri_ci_durum` işinin sonucu; yoksa okunuyor/okunamadı."""
    from tp_core.db import get_engine
    from tp_core.features.publish.service import job_status
    from tp_core.models import session_scope
    from tp_core.workflow.jobs import enqueue

    dilim = int(time.time() // MCI_DILIM_S)
    try:
        with session_scope() as s:
            job_id = enqueue(
                s.connection(),
                MCI_JOB,
                {"depo": depo, "platform": p, "dil": d, "head_sha": sha},
                idempotency_key=f"{MCI_JOB}:{depo}:{p}:{d}:{sha}:{dilim}",
                max_deneme=1,
                zaman_asimi_s=120,
            )
        engine = get_engine()
        bitis = time.monotonic() + bekleme_s
        while True:
            durum, sonuc, hata = job_status(engine, job_id)
            if durum in ("done", "failed", "cancelled") or time.monotonic() >= bitis:
                break
            time.sleep(MCI_YOKLAMA_S)
    except Exception as exc:
        log.warning("müşteri CI durum işi kuyruğa alınamadı", exc_info=True)
        return _mci_okunamadi(p, d, sha, f"Müşteri CI durumu okunamadı (iş kuyruğa alınamadı: "
                              f"{type(exc).__name__})")  # fmt: skip
    if durum == "done" and isinstance(sonuc, Mapping):
        if isinstance(sonuc.get("ozet"), Mapping):
            return dict(sonuc["ozet"])
        neden = sonuc.get("hata") or "sonuç yok"
        return _mci_okunamadi(p, d, sha, f"Müşteri CI durumu okunamadı: {neden}")
    if durum in ("failed", "cancelled"):
        log.warning("müşteri CI durum işi %s: %s", durum, hata)
        return _mci_okunamadi(p, d, sha, f"Müşteri CI durumu okunamadı (arka plan işi: {durum})")
    return _mci_okunamadi(p, d, sha, MCI_OKUNUYOR, okunuyor=True)


def run_musteri_ci_durum(yuk: Mapping[str, Any] | None) -> dict[str, Any]:
    """`codegen.musteri_ci_durum` (core-worker): `{"ozet": …}` ya da `{"hata": …}` (iş düşmez)."""
    yuk = yuk if isinstance(yuk, Mapping) else {}
    p, d = str(yuk.get("platform") or ""), str(yuk.get("dil") or "")
    sha, depo = str(yuk.get("head_sha") or ""), str(yuk.get("depo") or "")
    if not platformlar.musteri_ci_mi(p, d) or not _SHA.match(sha) or len(depo) > 200:
        return {"hata": "geçersiz istek"}
    try:
        return {"ozet": _musteri_ci_dogrudan(depo, p, d, sha)}
    except Exception as exc:
        log.warning("müşteri CI durumu okunamadı (worker)", exc_info=True)
        return {"hata": f"{type(exc).__name__}: {str(exc)[:200]}"}


def _musteri_ci_ozeti(sc: Script, bekleme_s: float = 0.0) -> dict[str, Any] | None:
    """Ş5 `portal_musteri_ci(hat_durumu(...))`: yalnız müşteri CI çiftinde, PR'ı ve head'i olan
    script'te ve GitHub kipinde (yerel forge'da müşteri CI yok). Okuma hatası yutulmaz:
    `okuma_hatasi` dolu özet döner (portal "durum okunamadı"). GitHub App kipinde core-api forge
    kuramaz → `codegen.musteri_ci_durum` işi (`bekleme_s`: liste 0, detay `MCI_BEKLEME_S`)."""
    p = sc.platform or platformlar.WEB
    d = platformlar.dil(p, sc.dil)
    if not platformlar.musteri_ci_mi(p, d) or not sc.head_sha or not sc.pr_no:
        return None
    if get_settings().forge != "github":
        return None
    depo, sha = sc.depo or "", sc.head_sha
    anahtar = (depo, p, d, sha)
    simdi = time.monotonic()
    with _MCI_KILIT:
        kayit = _MCI_ONBELLEK.get(anahtar)
    if kayit is not None and simdi - kayit[0] < MCI_ONBELLEK_S:
        return kayit[1]
    from tp_core.features.codegen.service import _worker_algilamali

    ozet: dict[str, Any] | None
    if _worker_algilamali():
        ozet = _musteri_ci_worker(depo, p, d, sha, bekleme_s)
    else:
        try:
            ozet = _musteri_ci_dogrudan(depo, p, d, sha)
        except Exception as exc:
            log.warning("müşteri CI durumu okunamadı: script %s", sc.id, exc_info=True)
            ozet = _mci_okunamadi(p, d, sha, f"Müşteri CI durumu okunamadı: {type(exc).__name__}")
    if ozet is not None and ozet.get("okunuyor"):
        return ozet  # geçici: önbelleğe yazılmaz, sonraki okuma işin sonucunu alır
    with _MCI_KILIT:
        _MCI_ONBELLEK[anahtar] = (simdi, ozet)
        while len(_MCI_ONBELLEK) > _MCI_ONBELLEK_MAX:
            _MCI_ONBELLEK.pop(next(iter(_MCI_ONBELLEK)))
    return ozet


def serialize(
    session: Session,
    sc: Script,
    cg: ScriptCodegen,
    guncel_ozetler: Mapping[str, tuple[str | None, str]] | None = None,
    *,
    mci_bekleme_s: float = 0.0,
) -> dict[str, Any]:
    """`guncel_ozetler`: liste için tüm script'lerin test verisi özetleri tek sorguda (N+1 yok)."""
    veri_degisen = testveri.degisen_anahtarlar(session, cg.veri_izi, guncel_ozetler)
    case_ids = [
        str(r)
        for r in session.scalars(
            select(ScriptTestCase.test_case_id).where(ScriptTestCase.script_id == sc.id)
        )
    ]
    yk = cg.yerel_kontrol or {}
    return {
        "id": str(sc.id),
        "case_ids": case_ids,
        "requirement_id": str(cg.requirement_id) if cg.requirement_id else None,
        "requirement_key": cg.story_key,
        "case_ref": f"{cg.story_key or 'SERBEST'}-C{cg.sira_no}",
        "test_key": cg.test_key,
        "baslik": cg.baslik,
        "dosya_yolu": sc.dosya_yolu,
        # 009 §2.1: web | android | ios | windows (portal rozeti / Kontrol Kulesi süzgeci).
        "platform": sc.platform,
        # 0046: script'in (PR'ının) deposu ve gösterim adı.
        **depo_alanlari(sc.depo),
        # 011 §2.3: üretim dili, nereden geldiği ve doğrulanmamış (csharp | python) bayrağı.
        "dil": sc.dil,
        "dil_kaynagi": sc.dil_kaynagi,
        "dogrulanmamis": dogrulanmamis(sc),
        # 014 (Ş7): çiftin hattı (eski `unverified` kayıtlar `dogrulanmamis`) ve müşteri CI özeti
        # (Ş5 `portal_musteri_ci`; GitHub check + tp-results okumasından, kısa önbellekli).
        "hat": "dogrulanmamis"
        if dogrulanmamis(sc)
        else platformlar.etkin_hat(sc.platform, platformlar.dil(sc.platform, sc.dil)),
        "musteri_ci": _musteri_ci_ozeti(sc, mci_bekleme_s),
        "branch": sc.branch or "",
        "durum": sc.durum,
        # Faz 4: defect adayı script'in triage sonucu (portal "Triage sonucuna git").
        "failure_id": _triage_failure_id(session, sc),
        # Tur 3 (Kule): defect adayı insan kararıyla kapandı mı (bug yayınlandı/bağlandı ve
        # Jira'da silinmedi ya da "bug değil"). Kule kutusu, platform tablosu ve Dikkat
        # gerekenler aynı kural (`triage.defect_durumu`); aday olmayan script'te false.
        "defect_kapali": _defect_kapali(session, sc, cg, yk),
        "pr": _pr(session, sc, cg),
        "pass_at_1": sc.pass_at_1,
        "zayif_test": sc.zayif_test,
        "break_verify": _break_verify(sc, cg),
        "yerel_sinif": None if yk.get("atlandi") else yk.get("sinif"),
        "mode": cg.uretim_modu,
        # 013 §3.2: elle (kod üretimi ekranı) | otomatik (case onayı sonrası).
        "tetik": cg.tetik,
        "engel": (
            {
                "tur": cg.engel_turu,
                "neden": cg.engel_nedeni,
                # B14: eksik metot bulgularında modelin önerdiği metot imzaları (yoksa boş).
                "onerilen_imzalar": onerilen_imzalar(cg.dogrulama),
            }
            if cg.engel_turu
            else None
        ),
        "olusturma": sc.olusturma.isoformat(),
        "hata": cg.engel_nedeni,
        # 013 §3.3 (K10) / §10: üretimde kullanılan test verisi değer özetleri (tuzlu HMAC,
        # {anahtar: "h1:…"}; eski düz özetler null); değişen / silinen anahtarlar `veri_degisen`.
        "veri_izi": testveri.api_veri_izi(cg.veri_izi),
        "veri_degisen": veri_degisen,
        "veri_degisti": bool(veri_degisen),
    }


def onerilen_imzalar(dogrulama: Any) -> list[str]:
    """B14: `missing_method` bulgularındaki önerilen metot imzaları (sırayla, tekrarsız)."""
    out: list[str] = []
    for b in dogrulama or []:
        if not isinstance(b, Mapping) or b.get("tur") != "missing_method":
            continue
        imza = onerilen_imza(b.get("onerilen_imza"))
        if imza and imza not in out:
            out.append(imza)
    return out


def dogrulanmamis(sc: Script) -> bool:
    """Script doğrulanmamış çıktı mı? Tek tanım (MİM-L3; 011 §2.3): `durum == "unverified"`."""
    return sc.durum == "unverified"


SCRIPT_LISTE_SINIRI = 200
# `GET /scripts` yanıt başlığı (MİM-D5): liste sınırı aştıysa "1", aşmadıysa "0". Yanıt gövdesi
# düz dizi kalır (geriye uyumlu); başlık yoksa (eski core) portal ≥ sınır kuralına düşer.
DAHA_FAZLA_BASLIGI = "X-Daha-Fazla"


def list_scripts_sinirli(
    session: Session, limit: int = SCRIPT_LISTE_SINIRI
) -> tuple[list[dict[str, Any]], bool]:
    """En yeni `limit` script + sınırın ötesinde kayıt var mı (`limit+1` okunur)."""
    rows = session.execute(
        select(Script, ScriptCodegen)
        .join(ScriptCodegen, ScriptCodegen.script_id == Script.id)
        .order_by(Script.olusturma.desc())
        .limit(limit + 1)
    ).all()
    sayfa = rows[:limit]
    ozetler = testveri.guncel_ozetler(session, (a for _, cg in sayfa for a in (cg.veri_izi or {})))
    gizli = testveri.gizli_degerler(session)
    return [
        testveri.maskele(session, serialize(session, sc, cg, ozetler), gizli) for sc, cg in sayfa
    ], len(rows) > limit


def list_scripts(session: Session) -> list[dict[str, Any]]:
    return list_scripts_sinirli(session)[0]


# 011 §2.3: yerel kontrolün dile göre statik adımları (tek kaynak `classify.GORUNEN_ADIMLAR`).
KONTROL_ADIMLARI = GORUNEN_ADIMLAR


def _adim_durumu(v: Any) -> str:
    return "passed" if v is True else ("failed" if v is False else "skipped")


def _yerel_kontrol(cg: ScriptCodegen, dil: str | None = None) -> dict[str, Any] | None:
    yk = cg.yerel_kontrol
    if not yk:
        return None
    adim = yk.get("adimlar") or {}
    run_status = yk.get("run_status")
    adlar = KONTROL_ADIMLARI.get(dil or "ts", KONTROL_ADIMLARI["ts"])
    return {
        # Dile göre adım listesi (Java web'de deps/guard/compile görünür); eski alanlar korunur.
        "adimlar": [{"ad": ad, "durum": _adim_durumu(adim.get(ad))} for ad in adlar],
        "tsc": adim.get("tsc"),
        "eslint": adim.get("eslint"),
        "ast_guard": adim.get("ast_guard"),
        "tekrar": int(yk.get("tekrar") or 3),
        "sonuc": run_status if run_status in ("passed", "failed", "error") else None,
        "sinif": None if yk.get("atlandi") else yk.get("sinif"),
        "aciklama": yk.get("aciklama"),
        "run_id": yk.get("run_id"),
        "duzeltme_turu": cg.duzeltme_turu,
        "basarisiz": [
            {
                "test_adi": h.get("test_adi") or "",
                "hata_mesaji": h.get("hata_mesaji"),
                "beklenen": h.get("beklenen"),
                "gerceklesen": h.get("gerceklesen"),
                # Hangi doğrulama (eşleme satırı) ve onaylı case'in hangi cümlesi; tekrar sayısı.
                "eslesme": h.get("eslesme"),
                "kaynak_metin": h.get("kaynak_metin"),
                "tekrar": int(h.get("tekrar") or 1),
            }
            for h in yk.get("basarisiz") or []
        ],
        "atlandi": bool(yk.get("atlandi")),
    }


def merge_engelleri(sc: Script, cg: ScriptCodegen) -> list[str]:
    """Açık PR'ın merge kapısı engelleri. PR yoksa ya da zaten merge edildiyse kapı yoktur: boş
    liste (portal "Merge kapısı" bloğunu göstermez; PR açılmayan defect adayında çelişkili
    "PR merge edilebilir durumda değil" satırı çıkmaz)."""
    engeller: list[str] = []
    if sc.pr_no is None or sc.durum == "merged":
        return engeller
    if sc.durum != "pr_open":
        engeller.append(f"PR merge edilebilir durumda değil (durum: {sc.durum})")
        return engeller
    if cg.break_durum == "running":
        engeller.append("Kırarak doğrulama sürüyor")
    dal = dal_engeli(cg)
    if dal:
        engeller.append(dal)
    _, _, check_engelleri = pr_checks(
        sc.head_sha,
        script_pr_kaydi(sc),
        degisen=pr_degisen_yollari(sc),
        platform=sc.platform,
        dil=sc.dil,
        depo=sc.depo or "",
    )
    engeller += check_engelleri
    return engeller


def gecikme_uyarisi(sc: Script, adimlar: Sequence[ScriptAdim]) -> str | None:
    """§8.4 adım 5 gecikme bütçesi (120 sn): doğrulama sürerken aşıldıysa REPLAY önerisi."""
    if sc.durum != "verifying" or not adimlar:
        return None
    from datetime import UTC, datetime

    gecen = (datetime.now(UTC) - min(a.zaman for a in adimlar)).total_seconds()
    butce = adim5_butce_s()
    if gecen <= butce:
        return None
    return (
        f"Doğrulama {int(gecen)} sn sürüyor (adım 5 bütçesi {butce} sn aşıldı) — sunum için "
        "REPLAY'e geçmeyi önerin (TP_MODEL_MODE=replay)."
    )


def uyarilar(sc: Script, cg: ScriptCodegen) -> list[str]:
    out: list[str] = []
    if cg.uretim_modu == "replay" and not cg.eslesme:
        out.append(
            "REPLAY kipi: eşleme kayıtlı golden'dan gelecek (hazırlanmış örnek çıktı; canlı model "
            "değil). Tarayıcı adımları çalışan uygulamada koşturuluyor."
        )
    elif cg.uretim_modu in ("replay", "replay_miss"):
        out.append(
            "Eşleme REPLAY kaydından geldi (hazırlanmış örnek çıktı; canlı model değil). Tarayıcı "
            "adımları yine de çalışan uygulamada koşturuldu."
        )
    if sc.durum == "pr_open" and cg.break_durum == "not_started":
        out.append("Kırarak doğrulama henüz yapılmadı (merge öncesi önerilir).")
    if cg.break_durum == "weak":
        out.append("Zayıf test: uygulama kırıldığında test yeşil kaldı.")
    if cg.break_durum == "not_applicable":
        out.append(
            "Mutasyon etkisiz/uygulanamaz: testin verisinin mutasyondan etkilendiği belirlenemedi "
            "(zayıf test değil)."
            if (sc.kirma_dogrulama or {}).get("mutasyonlar")
            else "Kırarak doğrulama uygulanamaz: testin alanı için mutasyon yok (zayıf test değil)."
        )
    return out


def _adim(sid: Any, a: ScriptAdim, gizli: set[str]) -> dict[str, Any]:
    """Ajan adımı: kısa insan özeti + "Ham çıktı". Eski kayıtlarda (`ham` boş, `ozet` ham araç
    çıktısıydı) özet okuma anında yeniden üretilir; ham metin temizlenip maskelenir."""
    if a.ham or not a.ozet:
        # Temizleme idempotenttir: okuma anında yeniden uygulanır (kural sonradan sıkılaştıysa
        # eski satırlar da temiz görünür; ör. kırpılmış `</untrusted …` parçası).
        aciklama, ham = a.ozet, ham_cikti(a.ham, gizli) if a.ham else a.ham
    else:  # şema öncesi kayıt: ozet = ham MCP çıktısı
        ham = ham_cikti(a.ozet, gizli)
        aciklama = insan_ozeti(
            a.arac, a.arguman or {}, izinli=a.izinli, ok=None, url=sayfa_adresi(ham)
        )
    return {
        "sira": a.sira,
        "tur": a.tur,
        "step_id": "",
        "arac": a.arac,
        "aciklama": aciklama,
        "ham_cikti": ham or None,
        "hata": bool(a.hata),
        "arguman": a.arguman,
        "po": None,
        "method": None,
        "args": [],
        "verified": a.izinli and not a.hata,
        "izinli": a.izinli,
        "ekran_goruntusu_url": screenshot_url(sid, a.sira) if a.ekran_goruntusu else None,
        "zaman": a.zaman.isoformat(),
    }


def _dogrulama_notu(m: StepMapping, ajan_bayileri: dict[str, str]) -> str | None:
    """Ajan bayisiyle doğrulanan giriş satırı: tablo bunu açıkça söyler (bayi1 ≠ bayi3)."""
    if m.beklenen or not m.dogrulandi:
        return None
    bayi = next((a for a in m.argumanlar or [] if isinstance(a, str) and a in ajan_bayileri), None)
    if bayi is None:
        return None
    return f"doğrulandı (ajan bayisi {ajan_bayileri[bayi]} ile; test {bayi} ile koşar)"


def detail(session: Session, sc: Script, cg: ScriptCodegen) -> dict[str, Any]:
    out = serialize(session, sc, cg, mci_bekleme_s=MCI_BEKLEME_S)
    gizli = {AgentConfig.from_env().agent_password}
    ajan_bayileri = dict((cg.eslesme or {}).get(AJAN_BAYILERI) or {})
    adimlar = session.scalars(
        select(ScriptAdim).where(ScriptAdim.script_id == sc.id).order_by(ScriptAdim.sira)
    ).all()
    eslemeler = session.scalars(
        select(StepMapping).where(StepMapping.script_id == sc.id).order_by(StepMapping.adim_no)
    ).all()
    kontroller = session.scalars(
        select(ScriptKontrol).where(ScriptKontrol.script_id == sc.id).order_by(ScriptKontrol.zaman)
    ).all()
    out.update(
        # Doğrulanmamış dilde kod forge'a gitmez: gösterilen kaynak `script_codegen.kaynak_kod`
        # (üretim sürerken / engellendiğinde henüz yok; o zaman `icerik` de boştur).
        kod=sc.icerik
        if platformlar.tam_hat_mi(platformlar.dil(sc.platform, sc.dil))
        else cg.kaynak_kod,
        adimlar=[_adim(sc.id, a, gizli) for a in adimlar],
        eslemeler=[
            {
                "adim_no": m.adim_no,
                "step_id": m.adim_kimligi,
                "po": m.po_sinifi,
                "method": m.po_metodu,
                "args": m.argumanlar,
                "beklenen": m.beklenen,
                "verified": m.dogrulandi,
                "kaynak_metin": m.kanit_ref if m.beklenen else None,
                "kanit_ref": None if m.beklenen else m.kanit_ref,
                "dogrulama_notu": _dogrulama_notu(m, ajan_bayileri),
            }
            for m in eslemeler
        ],
        yerel_kontrol=_yerel_kontrol(cg, platformlar.dil(sc.platform, sc.dil)),
        merge_engelleri=merge_engelleri(sc, cg),
        # Kapı değil: merge isteğinde `onay_notu` (açık insan kabulü) zorunlu kılan uyarılar.
        merge_kabul_gerekli=merge_kabul_gerekceleri(sc, cg),
        dogrulama=cg.dogrulama,
        kontroller=[
            {
                "tur": k.tur,
                "sha": k.sha,
                "kirma": k.kirma,
                "run_id": k.run_id,
                "toolchain_run_id": (k.ozet or {}).get("toolchain_run_id"),
                "sonuc": k.sonuc,
                "sinif": k.sinif,
                "aciklama": (k.ozet or {}).get("aciklama"),
                "sure_ms": k.sure_ms,
                "zaman": k.zaman.isoformat(),
            }
            for k in kontroller
        ],
        uyarilar=[
            *([g] if (g := gecikme_uyarisi(sc, adimlar)) else []),
            *uyarilar(sc, cg),
        ],
        gecikme_butcesi_s=adim5_butce_s(),
        case_hash=cg.case_hash,
        symbols_sha=cg.symbols_sha,
        denetim_hash=cg.denetim_hash,
        bundle_hash=cg.bundle_hash,
    )
    # 013 K19: adım argümanları / ham çıktı, eşleme argümanları, engel/kontrol metinleri
    # kullanıcıya bilinen gizli test verisi değerini düz göstermez (eski kayıtlar dahil).
    return testveri.maskele(session, out)


def get_pair(session: Session, sid: uuid.UUID) -> tuple[Script, ScriptCodegen] | None:
    sc = session.get(Script, sid)
    cg = session.get(ScriptCodegen, sid)
    if sc is None or cg is None:
        return None
    return sc, cg


def screenshot_path(session: Session, sid: uuid.UUID, sira: int) -> Path | None:
    """Ekran görüntüsünün diskteki yolu; kayıt yoksa ya da yol doğrulanamazsa None."""
    adim = session.scalars(
        select(ScriptAdim).where(ScriptAdim.script_id == sid, ScriptAdim.sira == sira)
    ).first()
    if adim is None or not adim.ekran_goruntusu:
        return None
    rel = adim.ekran_goruntusu
    if not _EKRAN_RE.fullmatch(rel) or rel.split("/")[1] != str(sid):
        return None
    kok = Path(get_settings().screenshot_root).resolve()
    try:
        yol = (kok / rel).resolve()
    except (OSError, RuntimeError):
        return None
    if kok not in yol.parents or not yol.is_file():
        return None
    return yol


def pr_response(session: Session, number: int, scripts: Sequence[Script]) -> dict[str, Any] | None:
    for sc in scripts:
        cg = session.get(ScriptCodegen, sc.id)
        if cg is not None:
            return _pr(session, sc, cg)
    return None


def _defect_kapali(session: Session, sc: Script, cg: ScriptCodegen, yk: Mapping[str, Any]) -> bool:
    """Defect adayı (engel `defect_candidate` ya da yerel kontrol `defect_adayi`; portal
    `kodDikkat.defectMi` ile aynı) ve son triage kaydı insan kararıyla kapanmış."""
    from tp_core.features.triage import defect_durumu

    aday = cg.engel_turu == "defect_candidate" or (
        not yk.get("atlandi") and yk.get("sinif") == "defect_adayi"
    )
    return aday and defect_durumu.defect_ele_alindi(session, sc.id, sc.failure_id)


def _triage_failure_id(session: Session, sc: Script) -> str | None:
    """Script'e bağlı en yeni triage kaydı (`failure_ek.script_id`), yoksa `script.failure_id`."""
    from tp_core.models.triage_feature import FailureEk

    fid = session.scalars(
        select(FailureEk.failure_id)
        .where(FailureEk.script_id == sc.id)
        .order_by(FailureEk.olusturma.desc())
        .limit(1)
    ).first()
    if fid is None:
        fid = sc.failure_id
    return str(fid) if fid else None
