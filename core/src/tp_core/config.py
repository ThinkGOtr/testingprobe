"""Çekirdek yapılandırması (ortam değişkenleri, MIMARI-SOZLESME §6).

Yalnızca `TP_DATABASE_URL` zorunludur; diğer alanların demo için güvenli varsayılanları vardır.
Oturum sırrı (`TP_SESSION_SECRET`) yalnızca oturum açan/okuyan uçlarda istenir; yoksa bu uçlar
503 döner (core-worker ve migrate sırra ihtiyaç duymaz).

Çok proje (TP-COK-PROJE-PLANI §3.2): T/A/P sınıfı alanlar (`proje.ayar.PROJE_ANAHTARLARI`'ndaki
legacy env adları) proje bağlamı varken o projenin etkin config'inden okunur (`ProjeAyarKaynagi`,
env'in önünde). Varsayılan dışındaki projede bu alanlar süreç ortamına DÜŞMEZ (Bayi Portalı'nın env
değeri başka projeye sızmasın): projede tanımsızsa alan varsayılanı. D sınıfı alanlar (veritabanı,
oturum, zaman aşımları …) her zaman süreç ortamından. `get_settings()` önbelleği
`(pid, proje.ayar.surum(pid))` anahtarlıdır; config etag'i değişince yeni nesne kurulur.
"""

import threading
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, SecretStr, ValidationError, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)
from sqlalchemy.engine import make_url


def _alan_adi(alan: FieldInfo) -> str | None:
    a = alan.validation_alias
    return a if isinstance(a, str) else None


class ProjeAyarKaynagi(PydanticBaseSettingsSource):
    """Bağlamdaki projenin T/A/P değerleri (`proje.ayar.ayar`); bağlam yoksa boş (env davranışı)."""

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False  # __call__ toplu döner

    def __call__(self) -> dict[str, Any]:
        from tp_core.proje import ayar as proje_ayar
        from tp_core.proje.baglam import varsa

        b = varsa()
        if b is None:
            return {}
        out: dict[str, Any] = {}
        for alan in self.settings_cls.model_fields.values():
            ad = _alan_adi(alan)
            if ad is None or ad not in proje_ayar.PROJE_ANAHTARLARI:
                continue
            deger = proje_ayar.ayar(ad, pid=b.pid)
            if deger is not None:
                out[ad] = deger
        return out


class ProjeSuzgecliEnv(PydanticBaseSettingsSource):
    """Env kaynağı; bağlam varsayılan dışında bir projeyse T/A/P adları süzülür (sızıntı yok)."""

    def __init__(self, settings_cls: type[BaseSettings], ic: PydanticBaseSettingsSource) -> None:
        super().__init__(settings_cls)
        self._ic = ic

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self._ic.get_field_value(field, field_name)

    def __call__(self) -> dict[str, Any]:
        from tp_core.proje import ayar as proje_ayar
        from tp_core.proje.baglam import varsa, varsayilan_pid

        veri = self._ic()
        b = varsa()
        if b is None or b.pid == varsayilan_pid():
            return veri
        return {k: v for k, v in veri.items() if k not in proje_ayar.PROJE_ANAHTARLARI}


def proje_kaynaklari(
    settings_cls: type[BaseSettings],
    init_settings: PydanticBaseSettingsSource,
    env_settings: PydanticBaseSettingsSource,
    dotenv_settings: PydanticBaseSettingsSource,
    file_secret_settings: PydanticBaseSettingsSource,
) -> tuple[PydanticBaseSettingsSource, ...]:
    """`settings_customise_sources` gövdesi: init > proje > (süzgeçli) env > dotenv > secrets."""
    return (
        init_settings,
        ProjeAyarKaynagi(settings_cls),
        ProjeSuzgecliEnv(settings_cls, env_settings),
        dotenv_settings,
        file_secret_settings,
    )


def libpq_auth_zorla(url: str, yontem: str | None) -> str:
    """Postgres URL'sine `require_auth=<yontem>` ekler (URL kendi değerini taşıyorsa dokunmaz).

    `postgres` adı çözülemediğinde (Docker yeniden başlatma yarışı, DB kapalı) Docker DNS'i adı
    LAN/kurumsal çözücüye iletebilir; libpq sunucu ne isterse (cleartext dahil) parolayı verir.
    SCRAM zorunluysa parola ağa hiç çıkmaz ve sahte sunucu kimlik doğrulamayı tamamlayamaz.
    """
    yontem = (yontem or "").strip()
    if not yontem or not url.startswith("postgresql"):
        return url
    u = make_url(url)
    if "require_auth" in u.query:
        return url
    return u.update_query_dict({"require_auth": yontem}).render_as_string(hide_password=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return proje_kaynaklari(
            settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
        )

    database_url: str = Field(validation_alias="TP_DATABASE_URL")
    # libpq `require_auth`: varsayılan SCRAM (pg_hba scram-sha-256). Boş = zorlanmaz (ör. trust
    # kullanan yerel bir geliştirme veritabanı). URL kendi `require_auth`'unu taşıyorsa o geçerli.
    db_require_auth: str = Field(default="scram-sha-256", validation_alias="TP_DB_REQUIRE_AUTH")
    seed_user_password: SecretStr | None = Field(
        default=None, validation_alias="SEED_USER_PASSWORD"
    )

    # --- Ortam ve demo (specs/012-rol-yetki §2). `ortam=prod` iken developer koşu başlatamaz;
    # demo kontrolleri (locator kırma, demo sıfırlama) yalnız `demo_mode` açıkken çalışır.
    # `prod` + demo kipi birlikte verilirse çekirdek başlamaz (`baslangic_denetimi`).
    ortam: Literal["dev", "test", "staging", "prod"] = Field(
        default="dev", validation_alias="TP_ORTAM"
    )
    demo_mode: bool = Field(default=False, validation_alias="TP_DEMO_MODE")

    # --- Oturum ve kimlik
    session_secret: SecretStr | None = Field(default=None, validation_alias="TP_SESSION_SECRET")
    # AP'ye giden etkileşim aktörü takma adının anahtarı (veri-KVKK Y-Ö5): oturum sırrından ayrı
    # ve DÖNDÜRÜLMEZ (döndürme kişi ↔ kayıt eşleşmesini bozar). Yoksa geriye uyumlu olarak oturum
    # sırrı kullanılır; ikisi de varsa kişi çözümleme ucu iki takma adı da döndürür.
    ap_actor_key: SecretStr | None = Field(default=None, validation_alias="TP_AP_ACTOR_KEY")
    session_max_age_s: int = Field(default=12 * 3600, validation_alias="TP_SESSION_MAX_AGE_S")
    # Yerel demo http üzerinden çalışır; TLS arkasında True yapılır.
    session_cookie_secure: bool = Field(default=False, validation_alias="TP_SESSION_COOKIE_SECURE")
    api_token_ttl_s: int = Field(default=8 * 3600, validation_alias="TP_API_TOKEN_TTL_S")

    # --- AI Probe ortak kimliği (ADR-0001, TEKNIK-TASARIM §8.14). `local` (varsayılan, on-prem):
    # bugünkü davranış, hiçbir dış çağrı yok. `aiprobe`: yalnız ortak giriş. `both`: ikisi birden.
    auth_mode: Literal["local", "aiprobe", "both"] = Field(
        default="local", validation_alias="TP_AUTH_MODE"
    )
    # Sunucudan sunucuya aiprobe-home adresi (TP'nin ID token audience'ı da budur).
    aiprobe_home_run_url: str = Field(default="", validation_alias="AIPROBE_HOME_RUN_URL")
    # Giriş/çıkış sayfasının origin'i (`id.`).
    aiprobe_id_origin: str = Field(default="", validation_alias="AIPROBE_ID_ORIGIN")
    aiprobe_product_id: str = Field(default="testing-probe", validation_alias="AIPROBE_PRODUCT_ID")
    # Virgülle izinli org'lar; boş = herkes reddedilir (fail-closed, PLAN §2.4).
    aiprobe_allowed_orgs: str = Field(default="", validation_alias="AIPROBE_ALLOWED_ORGS")
    # /admin/kimlik-bagi'yi çağırabilecek tek servis hesabı (aiprobe-home) ve beklenen `aud`.
    aiprobe_home_sa: str = Field(default="", validation_alias="AIPROBE_HOME_SA")
    aiprobe_tp_audience: str = Field(default="", validation_alias="AIPROBE_TP_AUDIENCE")
    # CONTRACT v1.7: TP'ye gelen ürünler arası çağrılar (AP → `/api/ap/v1/agents/assistant/jobs`)
    # için kabul edilen AP servis hesabı (Home SA `AIPROBE_HOME_SA` ile birlikte SA listesi).
    aiprobe_ap_sa: str = Field(default="", validation_alias="AIPROBE_AP_SA")
    # CONTRACT v1.7 org kaydı kapısı: `env` (geçiş: env listesi VE varsa org kaydı) | `record`
    # (yalnız org kaydı: kaydı/alanı olmayan reddedilir).
    aiprobe_org_gate: str = Field(default="env", validation_alias="AIPROBE_ORG_GATE")
    aiprobe_session_check_s: int = Field(default=60, validation_alias="AIPROBE_SESSION_CHECK_S")
    aiprobe_idle_s: int = Field(default=30 * 60, validation_alias="AIPROBE_IDLE_S")
    aiprobe_absolute_s: int = Field(default=8 * 3600, validation_alias="AIPROBE_ABSOLUTE_S")
    aiprobe_http_timeout_s: float = Field(default=5.0, validation_alias="AIPROBE_HTTP_TIMEOUT_S")
    # Portalda gösterilen kişi adları: `kullanici_adi=Ad Soyad` virgülle (ör.
    # `analist=Ayşe Yılmaz,sunucu=`). Boş = seed.GORUNEN_ADLAR demo varsayılanları. Yalnızca
    # gösterim; yetki kararları rolle verilir.
    gorunen_adlar: str = Field(default="", validation_alias="TP_GORUNEN_ADLAR")
    # Gerçek istemci adresini X-Forwarded-For'dan almaya yetkili ters proxy'ler (virgülle: IP,
    # CIDR veya ad; ad DNS'te çözülür). Yalnızca bağlantı bu adreslerden geliyorsa XFF'nin EN SAĞ
    # öğesi (proxy'nin gördüğü eş) kullanılır; 127.0.0.1:8000'e doğrudan gelen XFF yok sayılır.
    trusted_proxies: str = Field(default="review-portal", validation_alias="TP_TRUSTED_PROXIES")
    # CSRF savunması (api/csrf.py): Sec-Fetch-Site göndermeyen tarayıcıların güvensiz isteklerinde
    # kabul edilen Origin'ler (virgülle). Portal başka bir adresten sunuluyorsa buraya eklenir.
    allowed_origins: str = Field(
        default="http://127.0.0.1:8080,http://localhost:8080",
        validation_alias="TP_ALLOWED_ORIGINS",
    )

    # --- Dış sistem seçimi (port + adaptör + simülatör)
    model_mode: Literal["auto", "live", "replay", "record"] = Field(
        default="auto", validation_alias="TP_MODEL_MODE"
    )
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    jira_base_url: str = Field(default="http://jira-sim:8090", validation_alias="JIRA_BASE_URL")
    jira_project: str = Field(default="TPD", validation_alias="JIRA_PROJECT")
    # Ürünün kendi Jira kimlikleri: PO onayı (etiket) bu kimliklerden gelirse reddedilir.
    jira_read_email: str | None = Field(default=None, validation_alias="JIRA_READ_EMAIL")
    jira_write_email: str | None = Field(default=None, validation_alias="JIRA_WRITE_EMAIL")
    # Virgülle ayrılmış bot accountId'leri (gerçek Jira changelog'u e-posta değil accountId verir).
    jira_bot_account_ids: str = Field(default="", validation_alias="TP_JIRA_BOT_ACCOUNT_IDS")
    # YALNIZ TEST: tek Jira hesabıyla uçtan uca deneme. Açıkken ürünün okuma/yazma hesabının koyduğu
    # PO etiketi de onay sayılır (bot dışlaması kapanır). Varsayılan kapalı; sunumda kapalı olmalı.
    test_tek_hesap: bool = Field(default=False, validation_alias="TP_TEST_TEK_HESAP")
    # Virgülle ayrılmış PO Jira kimlikleri (e-posta/accountId); boş = liste denetimi yok.
    po_jira_users: str = Field(default="", validation_alias="TP_PO_JIRA_USERS")
    test_mgmt: Literal["jira", "xray"] = Field(default="jira", validation_alias="TP_TEST_MGMT")
    forge: Literal["local", "github"] = Field(default="local", validation_alias="TP_FORGE")
    forge_path: str = Field(default="/forge/demo-app.git", validation_alias="TP_FORGE_PATH")
    github_repo: str | None = Field(default=None, validation_alias="GITHUB_REPO")
    toolchain_url: str = Field(
        default="http://toolchain-worker:8100", validation_alias="TOOLCHAIN_URL"
    )
    # toolchain-worker belirteci (`Authorization: Bearer`); test-runner'da TANIMLI DEĞİL: üretilen
    # kod /check ile merge kapısını yazamaz (security-check 4/5). Boş = başlık gönderilmez.
    toolchain_token: str = Field(default="", validation_alias="TP_TOOLCHAIN_TOKEN")
    playwright_mcp_url: str = Field(
        default="http://playwright-mcp:8931/mcp", validation_alias="PLAYWRIGHT_MCP_URL"
    )
    # 009 §2.6: mobil/masaüstü doğrulama ajanının aracı (app-mcp, compose `mobil` profili; yalnızca
    # core-worker). Kapalı yığında bağlantı kurulamaz → script ortam hatasıyla insana düşer.
    app_mcp_url: str = Field(default="http://app-mcp:8932/mcp", validation_alias="APP_MCP_URL")
    artifacts_path: str = Field(default="/artifacts", validation_alias="TP_ARTIFACTS_PATH")
    # Kod üretimi ajan ekran görüntüleri (core-worker rw, core-api ro; ayrı volume `tp_codegen`):
    # core-worker paylaşılan `tp_artifacts`'a (checks/<sha>.json merge kapısı) yazamaz. Boşsa
    # TP_ARTIFACTS_PATH kullanılır (testler/yerel geliştirme).
    codegen_artifacts_path: str = Field(default="", validation_alias="TP_CODEGEN_ARTIFACTS_PATH")
    # GitHub koşu artefaktlarının yerel kopyası (core-worker rw, core-api ro; ayrı volume
    # `tp_gh_artifacts`): core-worker paylaşılan `tp_artifacts`'a yazamaz. Boşsa TP_ARTIFACTS_PATH.
    github_artifacts_path: str = Field(default="", validation_alias="TP_GITHUB_ARTIFACTS_PATH")

    # Merge kapısı dosyaları `checks/<sha>.json` (tek yazar toolchain-worker `/check`; ayrı volume
    # `tp_checks`, core-api/core-worker salt okur, test-runner hiç görmez). Boşsa
    # TP_ARTIFACTS_PATH/checks (testler/yerel geliştirme).
    checks_path: str = Field(default="", validation_alias="TP_CHECKS_PATH")

    @property
    def screenshot_root(self) -> str:
        return self.codegen_artifacts_path or self.artifacts_path

    @property
    def checks_dir(self) -> str:
        return self.checks_path or str(Path(self.artifacts_path) / "checks")

    # IDE (Claude Code) kanalının kullanıcıya gösterilen MCP adresi (tarayıcı/IDE'den erişilebilir).
    mcp_public_url: str = Field(
        default="http://127.0.0.1:8000/mcp", validation_alias="TP_MCP_PUBLIC_URL"
    )

    # --- Maliyet tavanı (TEKNIK-TASARIM §8.8)
    daily_budget_usd: float = Field(default=30.0, validation_alias="TP_DAILY_BUDGET_USD")
    workflow_budget_usd: float = Field(default=2.0, validation_alias="TP_WORKFLOW_BUDGET_USD")

    # --- Worker
    worker_poll_interval_s: float = Field(default=1.0, validation_alias="TP_WORKER_POLL_S")
    # Uzun işler (tam `/check` koşan CI koşusu, onarım yerel kontrolü, kod üretimi/kırma
    # doğrulaması, demo kırılması/sıfırlaması) ayrı bir yürütme yuvasında koşar; genel şerit
    # (PO etiket sorgusu, triage taraması, onay/yayın işleri) onları beklemez. Liste,
    # `serit="uzun"` ile kaydolan işleyicilere eklenir. `TP_WORKER_UZUN_SERIT=0` tek yuvaya döner
    # (tüm işler sırayla; uzun bir CI koşusu süresince PO sorgusu ve triage taraması gecikir).
    worker_uzun_serit: bool = Field(default=True, validation_alias="TP_WORKER_UZUN_SERIT")
    worker_uzun_turler: str = Field(
        default=(
            "ci.run,repair.fix,codegen.generate,codegen.break_verify,demo.break_locator,demo.reset"
        ),
        validation_alias="TP_WORKER_UZUN_TURLER",
    )

    @model_validator(mode="after")
    def _db_auth(self) -> "Settings":
        self.database_url = libpq_auth_zorla(self.database_url, self.db_require_auth)
        return self


class _OrtamAyari(BaseSettings):
    """Yalnız ortam/demo bayrakları (TP_DATABASE_URL tanımsızken de okunabilsin)."""

    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    ortam: Literal["dev", "test", "staging", "prod"] = Field(
        default="dev", validation_alias="TP_ORTAM"
    )
    demo_mode: bool = Field(default=False, validation_alias="TP_DEMO_MODE")


def baslangic_denetimi(ayar: Settings | None = None) -> None:
    """core-api ve core-worker açılışında koşar: üretimde demo kipi açık olamaz; üretimde
    `CONFIG_SOURCE=env` (açık istisna yoksa) olamaz (AP-ÜRÜNLEŞTİRME G10)."""
    bayrak: Settings | _OrtamAyari
    if ayar is not None:
        bayrak = ayar
    else:
        try:
            bayrak = get_settings()
        except ValidationError:
            bayrak = _OrtamAyari()
    if bayrak.ortam == "prod" and bayrak.demo_mode:
        raise RuntimeError(
            "TP_ORTAM=prod iken TP_DEMO_MODE açık olamaz: demo kontrolleri (locator kırma, demo "
            "sıfırlama) üretim ortamında çalıştırılmaz. TP_DEMO_MODE=0 yapın ya da TP_ORTAM'ı "
            "düzeltin."
        )
    from tp_core.home_config import yukleyici as home_yukleyici

    ret = home_yukleyici.env_kipi_reddi()
    if ret is not None:
        raise RuntimeError(ret)


class _AyarOnbellegi:
    """`get_settings()`: `(pid, surum)` anahtarlı önbellek; `cache_clear()` (`lru_cache` uyumu)."""

    UST = 64

    def __init__(self) -> None:
        self._k: dict[tuple[str | None, str], Settings] = {}
        self._kilit = threading.Lock()

    def _anahtar(self) -> tuple[str | None, str]:
        from tp_core.proje import ayar as proje_ayar
        from tp_core.proje.baglam import varsa

        b = varsa()
        if b is None:
            return (None, "")
        return (b.pid, proje_ayar.surum(b.pid))

    def __call__(self) -> Settings:
        anahtar = self._anahtar()
        with self._kilit:
            ayar = self._k.get(anahtar)
        if ayar is not None:
            return ayar
        ayar = Settings()  # type: ignore[call-arg]
        with self._kilit:
            if len(self._k) >= self.UST:
                self._k.clear()
            return self._k.setdefault(anahtar, ayar)

    def cache_clear(self) -> None:
        with self._kilit:
            self._k.clear()


get_settings = _AyarOnbellegi()
