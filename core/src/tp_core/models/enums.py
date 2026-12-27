"""Kolon değer kümeleri (CHECK kısıtları). `durum` kümeleri workflow.states'ten gelir."""

from tp_core.workflow.states import KARARLAR, MACHINES, TUM_RET_NEDENLERI

# TP rolleri (specs/012-rol-yetki §3). Tek kaynak `tp_core.auth.yetki.ROLLER`'dır; burada içe
# aktarma döngüsü olmasın diye aynen tekrarlanır (eşitliği test_yetki doğrular). 0021.
ROLLER = frozenset(
    {"admin", "auditor", "analyst", "po", "tester", "engineer", "developer", "viewer"}
)
REQUIREMENT_KAYNAK = frozenset({"jira", "free_text"})
URETIM_MODU = frozenset({"live", "replay", "replay_miss"})
# manuel: Test Uzmanının portalda elle yazdığı case (specs/015, 0062).
CASE_KANAL = frozenset({"portal", "ide", "manuel"})
CASE_TUR = frozenset({"positive", "negative", "boundary"})
RISK = frozenset({"high", "medium", "low"})
REVIEW_NESNE = frozenset(KARARLAR)
REVIEW_KARAR = frozenset().union(*KARARLAR.values())
# github: GitHub arayüzünde insanın yaptığı merge (GitHub kipi; çekirdeğe senkronla işlenir, 0010).
REVIEW_KANAL = frozenset({"portal", "jira", "github"})
RET_NEDENI = TUM_RET_NEDENLERI
TOKEN_KAPSAM = frozenset({"publish", "submit"})
PO_ONAY_KAYNAGI = frozenset({"jira_label", "portal"})
VERDICT = frozenset({"ready", "needs_po"})
FINDING_TUR = frozenset(
    {
        "internal_contradiction",
        "doc_vs_code",
        "doc_vs_data",
        "missing_in_doc",
        "missing_in_code",
        "ambiguous",
    }
)
SEVERITY = frozenset({"blocking", "warning"})
FINDING_KARAR = KARARLAR["consistency_finding"]
SCRIPT_TUR = frozenset({"test", "locator_fix"})
# 009 §2.1: üretilen testin hedef platformu (web = Playwright/TS; diğerleri Appium/Java). 0018.
PLATFORM = frozenset({"web", "android", "ios", "windows"})
# 011 §2.1–2.2: üretim dili (platformdan bağımsız boyut) ve dilin nereden geldiği. 0021.
# 014: kotlin (Espresso) ve swift (XCUITest) müşteri CI hattı dilleri. 0047.
DIL = frozenset({"ts", "java", "csharp", "python", "kotlin", "swift"})
# 014: (platform, dil) çiftinin hattı (codegen/platform.py `CATILAR`; şemada kolon değil).
HAT = frozenset({"tam", "musteri_ci", "dogrulanmamis"})
DIL_KAYNAGI = frozenset({"algilandi", "secildi", "varsayilan"})
RUN_KAYNAK = frozenset({"local", "github", "sauce"})
# Home proje ortamı türü (`prod` = Canlı); 0048 `run.ortam_turu`.
ORTAM_TURU = frozenset({"dev", "test", "staging", "prod"})
# CI ile ortak liste: .github/workflows/ci.yml `trigger` girdisi (workflow_dispatch → manual).
# `sauce`: Koşular › "Sauce Labs turunu başlat" (demo deposu `sauce-demo.yml`; 0051).
RUN_TETIK = frozenset(
    {"pr", "push", "nightly", "deploy", "break_verify", "local_check", "manual", "sauce"}
)
RUN_SONUC = frozenset({"queued", "running", "passed", "failed", "error"})
TEST_SONUC = frozenset({"passed", "failed", "flaky", "skipped", "timedout"})
FAILURE_SINIF = frozenset(
    {"environment", "flaky", "test_maintenance", "product_defect", "test_data", "unknown"}
)
# 0050: `human` — Test Uzmanı / Otomasyon Mühendisi sınıflandırması (IA-16).
KARAR_KAYNAGI = frozenset({"rule", "llm", "human"})
ONERI_TURU = frozenset({"locator_fix", "bug_draft", "none"})
ONERI_DURUMU = frozenset({"none", "proposed", "pr_open", "merged", "rejected"})
BUG_KARAR = frozenset({"new", "link"})
EXTERNAL_SISTEM = frozenset({"jira", "xray", "github", "local_forge"})
EXTERNAL_DURUM = frozenset({"intent", "created", "failed"})
PR_DURUM = frozenset({"open", "merged", "closed"})
JOB_DURUM = frozenset({"queued", "running", "retry", "done", "failed", "cancelled"})
AI_MOD = URETIM_MODU
# asistan (0017): portal içi sohbet asistanının araç çağrıları.
TOOL_KANAL = frozenset({"agent", "ide", "asistan"})

# AI Asistan (0017, AI-ASISTAN-PLANI §8). `asistan_mesaj.durum` workflow.MACHINES'e konmaz.
ASISTAN_ROL = frozenset({"user", "assistant"})
ASISTAN_MESAJ_DURUM = frozenset({"pending", "running", "done", "error", "iptal"})
ASISTAN_BEKLEYEN_DURUM = frozenset({"pending", "running"})
# denetim (0025, 011 F7): denetimin engellediği soru/cevap ya da denetim çalışmıyor (fail-closed).
ASISTAN_KAYNAK = frozenset({"model", "sozluk", "sablon", "kapali", "denetim"})
ASISTAN_AMAC = frozenset({"assistant", "assistant_deep"})
ASISTAN_KIP = frozenset({"soru", "oneri"})
# `ap`: Agent Probe'nin sabit `ap_test` rolüyle çağırdığı mesaj (0054, §5.4a).
ASISTAN_TETIK = frozenset({"ap", "kullanici", "otomatik"})
ASISTAN_MOD = frozenset({"live", "off"})
ASISTAN_GERI_BILDIRIM = frozenset({-1, 1})
# Öneri geri bildirimi: -1 gizle, 1 faydalı, 2 yaptım (§17).
ASISTAN_ONERI_DEGER = frozenset({-1, 1, 2})
# Asistan güvenlik olayı (0021, specs/013 §6.1). Dondurma sayacı yalnız ciddi türleri sayar (K11).
ASISTAN_OLAY_TUR = frozenset(
    {"sir_icerik", "kisisel_veri", "kanarya", "istem_sizintisi", "sinyal", "donduruldu"}
)
ASISTAN_CIDDI_OLAY = frozenset({"sir_icerik", "kanarya", "istem_sizintisi"})

# 012 test kalite doğrulama (0022; specs/012-test-kalite-dogrulama/ANALIZ.md §4–§5).
# Karar tablosu kolon türleri (`icerik.girdiler[].tur`, `icerik.ciktilar[].tur`).
KARAR_TABLOSU_TUR = frozenset({"sayi", "metin", "mantiksal"})
ORACLE_SONUC = frozenset({"uyumlu", "uyumsuz", "kismen", "kapsam_disi", "kontrol_edilemedi"})
# `oracle_istisna.tur` (review 1 K10/V10): uyuşmazlığa ya da kontrol edilemeyen yüksek riskli
# case'e verilen gerekçeli onay.
ORACLE_ISTISNA_TUR = frozenset({"uyumsuz", "kontrolsuz"})
TURETME_SONUC = frozenset(
    {"turetildi", "iliski_gecersiz", "belirsiz_alinti", "olgu_yok", "tutarsiz_kalan_deger"}
)
# `hata_kosusu.durum` workflow.MACHINES'e konmaz (insan kapısı yok; iş kendi yazar).
HATA_KOSUSU_DURUM = frozenset({"queued", "running", "done", "failed", "cancelled"})
HATA_KOSUSU_SUREN = frozenset({"queued", "running"})
HATA_KOSUSU_ASAMA = frozenset({"temel", "hata", "kapanis"})
HATA_KOSUSU_ADIM_SONUC = frozenset(
    {"bekliyor", "yakalandi", "kacti", "gecersiz", "yesil", "kirmizi"}
)
# Ekilmiş hata türü (`rules/hata-katalogu.yaml` `tur`).
HATA_TURU = frozenset({"kod", "veri"})


def durumlar(entity: str) -> frozenset[str]:
    return MACHINES[entity].states
