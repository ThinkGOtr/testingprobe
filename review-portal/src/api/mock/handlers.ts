// Mock arka uç: §5 uçlarının süreç içi uygulaması. Durum makinesi kuralları ve rol kontrolleri
// gerçek API'yi taklit eder (insan kapıları atlanamaz), böylece ekranlar arka uç olmadan
// demo edilebilir ve ekran testine girebilir. Tüm üretilen çıktılar mode alanıyla işaretlidir.
import { mockCaseKalitesi } from "./caseKalitesi";
import { islerimRotalari } from "./islerim";
import { bildirimRotalari } from "./bildirimler";
import { ApiError, DEMO_KAPALI, mockOturumu, mockOturumuAyarla } from "../http";
import type {
  AjanAdimi,
  Bulgu,
  BulguKararGirdisi,
  BugKararGirdisi,
  BugTaslagi,
  CaseKararGirdisi,
  CaseMetrikleri,
  CiktiModu,
  DenetimOlayi,
  DenetimYaniti,
  GereksinimDetay,
  IsYaniti,
  KodUretYaniti,
  UretimSonucu,
  KontrolKulesi,
  Kosu,
  KosuDetay,
  Kullanici,
  ManuelBaz,
  PullRequest,
  McpToken,
  McpTokenKaydi,
  ScriptDetay,
  SerbestMetinGirdisi,
  TestCase,
  TestCaseIcerik,
  Varsayim,
  YayinOnizleme,
  YayinSonucu,
} from "../types";
import type { Ortam, TestOrtami } from "../types";
import { CASE_KARAR_HEDEFI, caseKarariVerilebilir, GECIS_YOK, type MakineAdi, yolGecerli } from "../sozlesme/durumMakinesi";
import { duzeltmeOlcusu } from "../../lib/diff";
import { caseHazirlik, eskiIcerik, tutarlilikSorunlari } from "../../lib/caseV3";
import { CASE_HAZIRLIK } from "../../lib/etiketler";
import { aiEtiketiniAyikla } from "../../lib/yeniCase";
import { birlesikOzet, caseKapsamOzeti, caseV3Alanlari } from "./caseV3";
import { acikSoruRotalari, caseAcikSoruAlanlari, duzeltmeKaynagi, type AcikSoruBaglami } from "./acikSorular";
import { kanonikJson, sha256Hex } from "../../lib/sha256";
import {
  bulguCiktisi,
  caseSayilari,
  goldenBulgular,
  goldenCaseKaydi,
  goldenCaseler,
  goldenUretimOzeti,
  turGoldenAdi,
  goldenInceleme,
  goldenKoku,
  goldenSorular,
  hashleriTazele,
  icerikHash,
  ilkVeri,
  KAMPANYA_KOD,
  kampanyaAdimlari,
  KAMPANYA_TEST_KODU,
  C2_KAYNAK_METINLERI,
  eslemeler,
  MIN_SIPARIS_KAYNAK,
  MIN_SIPARIS_TEST_KODU,
  MIN_SIPARIS_VERI,
  minSiparisAdimlari,
  SINIR_TEST_KODU,
  sinirAdimlari,
  TEST_C1,
  yerelGecti,
  type MockVeri,
} from "./fixtures";
import { mockOlayYayinla } from "./olaylar";
import { denetimBaslat, denetimGorunumu, denetimTamamla, gonderEngeli, reviewCalistir, reviewGorunumu, setImzasi, yayinEngeli } from "./kaliteSeti";
import { javaDosyaYolu, javaTestKodu, uygulamayaCevir } from "./platformlar";
import { PLATFORMLAR, PLATFORM_ETIKETI, platformUyarla, type Platform } from "../../lib/platform";
import { DIL_ETIKETI, DILLER, dilUyarla, ESKI_DOGRULANMAMIS_DILLER, gecerliCift, gecerliDiller, varsayilanDil, YAKINDA_NEDENI, type Dil } from "../../lib/dil";
import { musteriCiScriptleri } from "./musteriCi";
import { algilananDil, csharpCiktisi, JAVA_KONTROL_ACIKLAMASI, javaAdimlari, javaWebCiktisi, javaYerelGecti, kodDilleriYaniti, kurulumPrSifirla, kurulumPrYaniti, mockDilDurumu, pythonCiktisi } from "./diller";
import { asistanMockSifirla, asistanRotalari } from "./asistan";
import { modelUretimiBaslat, onayliModel, tasarimModeliRotalari, type ModelBaglami } from "./tasarimModeli";
import { kayitOzetiHesapla, manuelCaseRotalari, manuelCaseSifirla } from "./manuelCase";
import { derinlestirmeRotalari, PLATFORM_REPLAY_MISS, platformGoldenAdi, platformGoldeni, uretimGovdesiniDogrula } from "./derinlestirme";
import { AJAN_URUNU_CASE_YOK, ajanMockSifirla, ajanProbeRotalari, ajanUrunuBagli } from "./ajanProbe";
import { guardGorunumu, guardMockSifirla, guardRotalari, mockApDurumu } from "./guard";
import { KISITLI_CASE_ROLLERI, normalizeRol, rolIzinleri, type Izin } from "../../lib/yetki";
import { bilinmeyenAtiflar, caseVerisi, otomasyonMockSifirla, otomasyonRotalari, otomatikKodAcik } from "./otomasyon";
import { ayarlarMockSifirla, ayarlarRotalari } from "./ayarlar";
import { oneriKuleOlcumu, oneriMockSifirla, oneriRotalari } from "./oneri";
import { kuleKaliteKaynaklariMock, kuleKaliteOlcumu, kuleMockSifirla, kuleRotalari } from "./kule";
import { KULE_KALITE_KAYNAKLARI } from "./kuleVerisi";
import { kaliteKapisi, kaliteRotalari } from "./kalite";
import { mockProjeSifirla, projeBaglamiDenetle, projeDegistir, projeListesi, projeliKullanici } from "./projeler";
import type { AsistanliKule } from "../../components/asistan/OnerilerOlcumKarti";
import { kirmaTaslagiMi } from "../../lib/yolHaritasi";
import { BAZ_NOT_EN_AZ, BAZ_NOT_EN_COK, BAZ_UST_SINIR_S, kazancOzeti } from "../uyumFaz5";

// core `auth/display.py` + `seed.GORUNEN_ADLAR` demo varsayılanlarıyla aynı (yalnızca gösterim).
const KISILER: Record<string, string> = {
  analist: "Cengizhan Gunaydin · Analist",
  muhendis: "Gokhan Sipahi · Otomasyon Mühendisi",
  sunucu: "Sistem Yöneticisi",
  po: "Cengizhan Gunaydin · PO",
  testci: "Fatih Arslan · Test Uzmanı",
  denetci: "Denetçi",
  gelistirici: "Geliştirici",
  izleyici: "Görüntüleyici",
};

function mockKullanici(kullanici_adi: string, rol: Kullanici["rol"], ad_soyad: string | null): Kullanici {
  // core `GET /auth/me` → `izinler` (rol_izinleri): portal menü/düğmeleri bununla çizer.
  return { id: `u-${kullanici_adi}`, kullanici_adi, rol, izinler: rolIzinleri(rol), gorunen_ad: KISILER[kullanici_adi], ad_soyad, kisiler: KISILER };
}

/**
 * Örnek veri hesapları: her rol için bir hesap (ANALIZ 012 §3). `sunucu` hesabı göçle `admin`
 * (Sistem Yöneticisi) oldu; kullanıcı adı korunur.
 */
const KULLANICILAR: Record<string, Kullanici> = {
  sunucu: mockKullanici("sunucu", "admin", null),
  denetci: mockKullanici("denetci", "auditor", null),
  analist: mockKullanici("analist", "analyst", "Cengizhan Gunaydin"),
  po: mockKullanici("po", "po", "Cengizhan Gunaydin"),
  testci: mockKullanici("testci", "tester", "Fatih Arslan"),
  muhendis: mockKullanici("muhendis", "engineer", "Gokhan Sipahi"),
  gelistirici: mockKullanici("gelistirici", "developer", null),
  izleyici: mockKullanici("izleyici", "viewer", null),
};

const OTURUM_ANAHTARI = "tp-mock-oturum";
// v3: örnek veri simülatör seed'i ve golden çıktılarla hizalandı (eski oturum verisi okunmaz).
const VERI_ANAHTARI = "tp-mock-veri-v6";

const testModu = import.meta.env.MODE === "test";
const GECIKME_MS = testModu ? 0 : 120;
/** Arka plan işlerinin (ajan adımları, koşular) adım aralığı. */
export const ayar = { isAdimiMs: testModu ? 0 : 900, senaryolar: new Set<string>() };

/** Ekran denetimi için mock senaryoları: `sessionStorage["tp-mock-senaryo"]` (virgüllü) ya da `ayar.senaryolar`. */
const SENARYO_ANAHTARI = "tp-mock-senaryo";
export type MockSenaryosu =
  /** MİM-B1: core forge'u kuramıyor/okuyamıyor; `/code/languages` algılama yapamaz (üst düzey `neden`). */
  | "depo-okunamadi"
  /**
   * QA-Y4 + K-T12: uzun geçmişli depo. `GET /scripts` core gibi en yeni 200 kaydı döner ve bunlar başka
   * story'lerin kapatılmış kayıtlarıdır (örnek veri listenin dışında kalır). Liste dışındaki eski merge
   * edilmiş kayıtlar üretimde çakışır: TPD-13 web testi Java ile, TPD-10 web testi TypeScript ile merge edilmiş.
   */
  | "uzun-gecmis"
  /** Çok proje (TP-COK-PROJE-PLANI §6): `/projeler`, `PUT /proje`, `/auth/me` proje alanları (api/mock/projeler.ts). */
  | "cok-proje"
  /** Ekran denetimi (canlı E2E T-8): Agent Probe özelliği projede kapalı (`/auth/me` → `ozellikler.ai_agent=false`). */
  | "ajan-kapali"
  /**
   * 014 öncesi core (011): web C#/Python doğrulanmamış hatta üretilir (yalnız kaynak), `durum` alanı yok,
   * Kotlin/Swift yok. Eski doğrulanmamış akışın ekran denetimi için.
   */
  | "eski-dogrulanmamis"
  /** 014: tüm (platform, dil) çiftleri değerlendirmeden geçmiş gibi açık (müşteri CI rozeti, kurulum PR'ı). */
  | "diller-acik"
  /** AP-ÜRÜNLEŞTİRME v4.1 §5.4: TPD-1'e Guard örneği (api/mock/guard.ts `guard-<durum>`; temel = AP'siz Temel güvenlik). */
  | "guard-gozlem"
  | "guard-durdu"
  | "guard-temel"
  /** v4.1 §4A.5: AP kurulu, asistan cevabı "Etkileşim skoru 72/100" taşır (api/mock/asistan.ts). */
  | "ap-skor"
  /** AP-S: ajan testi AP `inconclusive` döner → "Sonuçsuz" (api/mock/ajanProbe.ts). */
  | "ajan-sonucsuz"
  /** 015: elle case asistan yardımı `failed` biter (api/mock/manuelCase.ts). */
  | "case-yardim-hata";

/** `diller-acik`: müşteri CI örnek script'leri (scr-kt, scr-sw) ilk okumada veriye bir kez eklenir. */
function musteriCiOrnekleriniEkle(): void {
  if (mockSenaryosu("diller-acik") && !veri.scriptler.some((s) => s.id === "scr-kt")) veri.scriptler.push(...musteriCiScriptleri());
}

/** 011 doğrulanmamış hat yalnız `eski-dogrulanmamis` senaryosunda (014: değerlendirilmemiş = seçilemez). */
function mockDogrulanmamis(platform: Platform, dil: Dil): boolean {
  return mockSenaryosu("eski-dogrulanmamis") && platform === "web" && ESKI_DOGRULANMAMIS_DILLER.includes(dil);
}

export function mockSenaryosu(ad: MockSenaryosu): boolean {
  if (ayar.senaryolar.has(ad)) return true;
  try {
    return (sessionStorage.getItem(SENARYO_ANAHTARI) ?? "").split(",").map((x) => x.trim()).includes(ad);
  } catch {
    return false;
  }
}

/** `uzun-gecmis`: liste dışında kalan eski merge edilmiş kayıtlar (case, platform, dil). */
const LISTE_DISI_MERGED: { case_id: string; platform: Platform; dil: Dil }[] = [
  { case_id: "case-1-9", platform: "web", dil: "java" },
  { case_id: "case-1-2", platform: "web", dil: "ts" },
];

/** `uzun-gecmis`: başka story'lerin en yeni 200 (kapatılmış) kaydı; örnek veriden daha yeni. */
function uzunGecmisListesi(): ScriptDetay[] {
  const ornek = veri.scriptler[0];
  return Array.from({ length: 200 }, (_, i) => ({
    ...ornek,
    id: `scr-eski-${i + 1}`,
    case_ids: [`case-eski-${i + 1}`],
    requirement_key: `TPD-${100 + Math.floor(i / 4)}`,
    baslik: `Eski story testi ${i + 1}`,
    durum: "closed" as const,
    pr: null,
    olusturma: `2026-11-0${1 + (i % 9)}T10:00:00+03:00`,
  }));
}

let veri: MockVeri = yukle();

function yukle(): MockVeri {
  try {
    const ham = sessionStorage.getItem(VERI_ANAHTARI);
    if (ham) return JSON.parse(ham) as MockVeri;
  } catch {
    /* depolama yok/erişilemez: ilk veriyle devam */
  }
  return ilkVeri();
}

function kaydet(): void {
  try {
    sessionStorage.setItem(VERI_ANAHTARI, JSON.stringify(veri));
  } catch {
    /* yoksay */
  }
}

/** Testler için: mock durumunu ilk haline getirir. */
export function mockSifirla(): void {
  veri = ilkVeri();
  demoKirik = false;
  mockOrtam.ortam = "dev";
  mockOrtam.demoModu = true;
  mockOrtam.demoProjesi = true;
  mockTestOrtamlari.ortamlar = [];
  mockTestOrtamlari.varsayilan_eid = null;
  ayar.senaryolar.clear();
  asistanMockSifirla();
  kurulumPrSifirla();
  ajanMockSifirla();
  guardMockSifirla();
  oneriMockSifirla();
  kuleMockSifirla();
  otomasyonMockSifirla();
  manuelCaseSifirla();
  ayarlarMockSifirla();
  mockProjeSifirla();
  goruntulemeKayitlari.clear();
  onayVeriIzleri.clear();
  kodIsleri.clear();
  mockOturumuAyarla(null);
  try {
    sessionStorage.removeItem(VERI_ANAHTARI);
    sessionStorage.removeItem(OTURUM_ANAHTARI);
  } catch {
    /* yoksay */
  }
}

export function mockVerisi(): MockVeri {
  return veri;
}

// Oturum: gerçek giriş yapılmışsa http modülündeki kullanıcı; değilse mock oturumu.
function oturum(): Kullanici | null {
  const k = mockOturumu();
  if (k) return k;
  try {
    const ham = sessionStorage.getItem(OTURUM_ANAHTARI);
    if (ham) {
      const kullanici = JSON.parse(ham) as Kullanici;
      mockOturumuAyarla(kullanici);
      return kullanici;
    }
  } catch {
    /* yoksay */
  }
  return null;
}

function girisGerekli(): Kullanici {
  const k = oturum();
  if (!k) throw new ApiError(401, "Oturum açmanız gerekiyor.");
  return k;
}

/**
 * core `izin(...)` bağımlılığı: rol izinlerden hiçbirine sahip değilse 403 `yetki_yok`
 * (+ `authz.denied` denetimi). Birden çok izin "herhangi biri" demektir.
 */
function izinGerekli(...izinler: [Izin, ...Izin[]]): Kullanici {
  const k = girisGerekli();
  const roller = rolIzinleri(k.rol);
  if (!izinler.some((i) => roller.includes(i))) {
    denetimEkle("authz.denied", izinler.join("|"), `Yetkisiz istek (${k.rol})`, k.kullanici_adi);
    kaydet();
    throw new ApiError(403, "Bu işlem için yetkiniz yok", { kod: "yetki_yok" });
  }
  return k;
}

/** Örnek veride kurulum ayarları (core `TP_ORTAM`, `TP_DEMO_MODE`); testler değiştirebilir. */
export const mockOrtam = { ortam: "dev", demoModu: true, demoProjesi: true };

/** Projenin test ortamları (`GET /environments`); varsayılan boş = ortamsız proje. Testler değiştirebilir. */
export const mockTestOrtamlari: { ortamlar: Ortam[]; varsayilan_eid: string | null } = { ortamlar: [], varsayilan_eid: null };

function mockVarsayilanOrtam(): Ortam | null {
  const o = mockTestOrtamlari;
  return o.ortamlar.find((x) => x.eid === o.varsayilan_eid) ?? o.ortamlar.find((x) => x.varsayilan) ?? null;
}

function testOrtamiOzeti(o: Ortam): TestOrtami {
  return { eid: o.eid, ad: o.ad, tur: o.tur, canli: o.canli };
}

/** core: varsayılan ortam canlıysa veriyi değiştiren işlem 409 `engel: canli_ortam`. */
function canliOrtamEngeli(islem: string): void {
  const v = mockVarsayilanOrtam();
  if (!v?.canli) return;
  const govde = { detail: `Canlı ortamda ${islem} kapalı`, kod: "cakisma", engel: "canli_ortam", ortam: { eid: v.eid, ad: v.ad, tur: v.tur } };
  throw new ApiError(409, govde.detail, { kod: "cakisma", govde });
}

function demoGerekli(): Kullanici {
  const k = izinGerekli("demo.manage");
  if (!mockOrtam.demoModu) throw new ApiError(403, DEMO_KAPALI, { kod: "demo_kapali" });
  return k;
}

function bul<T extends { id: string }>(liste: T[], id: string, ad: string): T {
  const x = liste.find((e) => e.id === id);
  if (!x) throw new ApiError(404, `${ad} bulunamadı: ${id}`);
  return x;
}

function yeniId(onek: string): string {
  veri.sayac += 1;
  return `${onek}-${veri.sayac}`;
}

const simdi = () => new Date().toISOString();
const kopya = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;

/** Yanıt: içerik değişmiş olabilir, hash'ler güncel içerikten yeniden hesaplanıp kopya döner. */
/**
 * core `merge_kabul_gerekceleri` ile aynı metinler: merge'i engellemeyen ama açık insan kabulü
 * (`onay_notu`) isteyen gerekçeler. Yalnızca `pr_open` script'te; durum değişince yeniden hesaplanır.
 */
export function mergeKabulGerekli(s: Pick<ScriptDetay, "durum" | "zayif_test" | "break_verify" | "hat">): string[] {
  if (s.durum !== "pr_open") return [];
  // 014: müşteri CI hattında kırarak doğrulama yok; yeşil müşteri CI merge için yeterli (kullanıcı kararı 2).
  if (s.hat === "musteri_ci") return [];
  const bv = s.break_verify.durum;
  if (bv === "weak" || s.zayif_test) return ["Zayıf test: testin alanına uygun kural bilerek bozulan uygulamada da yeşil kaldı (açık kabul gerekir)."];
  if (bv === "not_applicable") return ["Kırarak doğrulama uygulanamaz (testin alanı için mutasyon yok): zayıf test değil, ama hata yakalama kanıtı da yok (açık kabul gerekir)."];
  if (bv === "failed") return ["Kırarak doğrulama tamamlanamadı: testin hata yakaladığına dair kanıt yok."];
  if (bv === "not_started") return ["Kırarak doğrulama yapılmadı (yeşil → kırmızı → yeşil kanıtı yok)."];
  return [];
}

function cikti<T>(x: T): T {
  hashleriTazele(veri);
  return kopya(x);
}

/** core `record_approval` ile aynı sözleşme: portal kararında hash zorunlu (422), eskiyse 409. */
export const ICERIK_DEGISMIS = "İçerik siz görüntüledikten sonra değişmiş; yenileyip tekrar karar verin.";

function hashGerekli(govde: unknown, guncel: string): void {
  const verilen = (govde as { icerik_hash?: unknown } | null | undefined)?.icerik_hash;
  if (typeof verilen !== "string" || !verilen) {
    throw new ApiError(422, "Karar, görüntülenen içeriğin hash'ini (icerik_hash) taşımalı.");
  }
  if (verilen !== guncel) throw new ApiError(409, ICERIK_DEGISMIS);
}
/**
 * core `transition` ile aynı kural: `nesne.durum`'u `yol` boyunca ilerletir; yoldaki her adım
 * `durum-makineleri.json`'da izinli olmalı, değilse hiçbir şey değişmez ve 409 döner.
 * Mock, core'un reddedeceği bir geçişi asla göstermez.
 */
function gecir<D extends string>(makine: MakineAdi, nesne: { durum: D }, ...yol: D[]): void {
  if (!yolGecerli(makine, nesne.durum, yol)) throw new ApiError(409, GECIS_YOK);
  nesne.durum = yol[yol.length - 1];
}

const bekle = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * core `triage.defect_durumu.defect_ele_alindi` aynası (tur 3): defect adayının en son triage kaydının
 * (kırma koşusu dışı) bug taslağı yayınlandı (yeni ya da bağlandı) veya reddedildiyse aday kapalıdır.
 */
function defectKapaliMi(s: { id: string; failure_id?: string | null; yerel_sinif: string | null; engel: { tur: string } | null }): boolean {
  if (s.yerel_sinif !== "defect_adayi" && s.engel?.tur !== "defect_candidate") return false;
  const kirma = new Set(veri.kosular.filter((k) => k.tetik === "break_verify" || k.break_campaign === true).map((k) => k.id));
  const son = veri.hatalar
    .filter((h) => (h.script_id === s.id || h.id === s.failure_id) && !kirma.has(h.run_id))
    .sort((a, b) => b.zaman.localeCompare(a.zaman))[0];
  if (!son || son.oneri?.tur !== "bug_draft") return false;
  const taslakId = son.oneri.bug_draft_id;
  return veri.bugTaslaklari.some((b) => b.id === taslakId && (b.durum === "published" || b.durum === "dismissed"));
}

function denetimEkle(eylem: string, nesne: string, ozet: string, aktor?: string): void {
  veri.denetim.push({ aktor: aktor ?? oturum()?.kullanici_adi ?? "sistem", eylem, nesne, ozet, zaman: simdi() });
}

function sayaclariGuncelle(g: GereksinimDetay): void {
  const cs = caseSayilari(veri.caseler, g.id);
  g.sayaclar = {
    bulgu_acik: veri.bulgular.filter((b) => b.requirement_id === g.id && (b.durum === "open" || b.durum === "decided")).length,
    case_toplam: cs.toplam,
    case_onayli: cs.onayli,
  };
}

/** jira-sim seed'i TPD-1..TPD-7 ile gelir; ürünün oluşturduğu kayıtlar TPD-8'den başlar. */
export const JIRA_SIM_SON_NO = 7;

/** Sıradaki Jira anahtarı: simülatör seed'i + örnek veride oluşturulmuş kayıtların en büyüğü + 1. */
function yeniJiraAnahtari(): string {
  const nolar = [
    ...veri.caseler.map((c) => c.jira_test_key),
    // Bağlanan kayıtlar ürünün oluşturduğu kayıt değildir; yalnızca "new" ile açılanlar sayılır.
    ...veri.bugTaslaklari.filter((b) => b.durum === "published" && b.karar === "new").map((b) => b.jira_key),
  ]
    .map((k) => /^TPD-(\d+)$/.exec(k ?? "")?.[1])
    .filter((n): n is string => n !== undefined)
    .map(Number);
  return `TPD-${Math.max(JIRA_SIM_SON_NO, ...nolar) + 1}`;
}

/** Sıradaki PR numarası (LocalForge sayacını taklit eder). */
function yeniPrNo(): number {
  const nolar = [
    ...veri.scriptler.map((s) => s.pr?.number ?? 0),
    ...veri.hatalar.map((h) => (h.oneri?.tur === "locator_fix" ? (h.oneri.pr?.number ?? 0) : 0)),
  ];
  return Math.max(10, ...nolar) + 1;
}

function gereksinimOlayi(g: GereksinimDetay): void {
  sayaclariGuncelle(g);
  kaydet();
  mockOlayYayinla({ type: "requirement.updated", id: g.id, data: { durum: g.durum } });
}

/** Zamanlanmış arka plan işi (setTimeout zinciri). Hatalar yutulur ve denetime düşer. */
let suredenIs = 0;
/** Bitmemiş mock arka plan işi sayısı (testler sabit süre yerine bunu bekler). */
export function bekleyenMockIs(): number {
  return suredenIs;
}

function arkaPlan(adimlar: (() => void)[]): void {
  let i = 0;
  suredenIs++;
  const sonraki = () => {
    if (i >= adimlar.length) {
      suredenIs--;
      return;
    }
    try {
      adimlar[i++]();
      kaydet();
    } catch (e) {
      denetimEkle("job.error", "mock", String(e), "core-worker");
    }
    setTimeout(sonraki, ayar.isAdimiMs);
  };
  setTimeout(sonraki, ayar.isAdimiMs);
}

function is(durum: string, mesaj?: string): IsYaniti {
  return { job_id: yeniId("job"), durum, mesaj };
}

// ------------------------------------------------------------------ uçlar

function login(govde: unknown): Kullanici {
  const g = (govde ?? {}) as { kullanici_adi?: string; parola?: string };
  const k = g.kullanici_adi ? KULLANICILAR[g.kullanici_adi.trim().toLowerCase()] : undefined;
  if (!k || !g.parola) throw new ApiError(401, "Kullanıcı adı veya parola hatalı.");
  mockOturumuAyarla(k);
  try {
    sessionStorage.setItem(OTURUM_ANAHTARI, JSON.stringify(k));
  } catch {
    /* yoksay */
  }
  denetimEkle("auth.login", k.kullanici_adi, "Oturum açıldı (örnek veri modu)", k.kullanici_adi);
  return k;
}

function logout(): void {
  mockOturumuAyarla(null);
  try {
    sessionStorage.removeItem(OTURUM_ANAHTARI);
  } catch {
    /* yoksay */
  }
}

function serbestMetin(govde: unknown): GereksinimDetay {
  izinGerekli("requirement.import");
  const g = (govde ?? {}) as Partial<SerbestMetinGirdisi>;
  const baslik = (g.baslik ?? "").trim();
  const aciklama = (g.aciklama ?? "").trim();
  const ac = (g.ac ?? []).map((x) => x.trim()).filter(Boolean);
  if (baslik.length < 3) throw new ApiError(422, "Başlık en az 3 karakter olmalı.");
  if (baslik.length > 200) throw new ApiError(422, "Başlık en fazla 200 karakter olabilir.");
  if (!aciklama) throw new ApiError(422, "Açıklama zorunlu.");
  const id = yeniId("req-ft");
  const yeni: GereksinimDetay = {
    id,
    kaynak: "free_text",
    jira_key: null,
    baslik,
    aciklama,
    kabul_kriterleri: ac.map((metin, i) => ({ ref: `AC${i + 1}`, metin })),
    ac_missing: ac.length === 0,
    durum: "new",
    cekim_zamani: simdi(),
    po: { durum: "not_requested", onaylayan: null, zaman: null, kanal: "portal" },
    sayaclar: { bulgu_acik: 0, case_toplam: 0, case_onayli: 0 },
    on_inceleme: null,
    kontrol_turu: 0,
    kontrol_turu_ust_sinir: 3,
    jira_url: null,
    uyarilar: ac.length === 0 ? ["Kabul kriteri yok: case üretimine gönderilmez."] : [],
    icerik_hash: "",
  };
  veri.gereksinimler.unshift(yeni);
  denetimEkle("requirements.free_text", id, baslik);
  kaydet();
  return cikti(yeni);
}

/**
 * Kontrol turunun golden REPLAY bulguları (consistency_check/golden/<kök> ya da 2. ve sonraki
 * turlarda <kök>-r<tur>; kök Jira anahtarı veya serbest metin golden'ı SERBEST). Golden kaydı
 * yoksa null (REPLAY-MISS).
 */
function goldenTurBulgulari(g: GereksinimDetay): Bulgu[] | null {
  // Ana golden'ın girdisi uymazsa girdisi uyan senaryo golden'ı (ör. f2-kod-hatasi/TPD-1-r2).
  const ad = turGoldenAdi(g, g.kontrol_turu);
  if (!ad) return null;
  const kayit = goldenBulgular(ad);
  if (!kayit) return null;
  return kayit.map((f) => {
    const tekAc = g.kabul_kriterleri.find((a) => a.ref === f.doc_ref);
    return {
      ...bulguCiktisi(f, tekAc?.metin ?? null),
      id: yeniId("fnd"),
      requirement_id: g.id,
      kanit_dogrulandi: true,
      karar: null,
      karar_metni: null,
      gerekce: null,
      karar_veren: null,
      karar_zamani: null,
      kontrol_turu: g.kontrol_turu,
      durum: "open" as const,
      bug_draft_id: null,
      icerik_hash: "",
      mode: "replay" as const,
    };
  });
}

/**
 * Tutarlılık "incelemesi": Jira story'lerinde golden REPLAY bulguları; serbest metinde (golden yok)
 * ölçülebilir iddiaları demo uygulamasıyla karşılaştıran deterministik kurallar.
 */
function incelemeBulgulari(g: GereksinimDetay): Bulgu[] {
  const golden = goldenTurBulgulari(g);
  if (golden) return golden;
  const bulgular: Bulgu[] = [];
  const ortak = {
    requirement_id: g.id,
    kanit_dogrulandi: true,
    karar: null,
    karar_metni: null,
    gerekce: null,
    karar_veren: null,
    karar_zamani: null,
    kontrol_turu: g.kontrol_turu,
    durum: "open" as const,
    bug_draft_id: null,
    icerik_hash: "",
    // Golden kayıt yok: kural tabanlı yedek çıktı → REPLAY-MISS (canlı model çıktısı değil).
    mode: "replay_miss" as const,
  };
  for (const ac of g.kabul_kriterleri) {
    if (/7 adet/i.test(ac.metin)) {
      bulgular.push({
        ...ortak,
        id: yeniId("fnd"),
        type: "doc_vs_code",
        doc_ref: ac.ref,
        ozet: "Doküman 7 adette 1 bedava diyor; kod her 6 adette 1 bedava uyguluyor.",
        evidence: [KAMPANYA_KOD],
        severity: "blocking",
        mevcut_doc_text: ac.metin,
        suggested_doc_text: ac.metin.replace(/7 adet/gi, "6 adet"),
      });
    }
    if (/500,00 TL/.test(ac.metin)) {
      bulgular.push({
        ...ortak,
        id: yeniId("fnd"),
        type: "doc_vs_data",
        doc_ref: ac.ref,
        ozet: "Doküman minimum tutarı 500,00 TL diyor; ayar tablosunda 750,00 TL.",
        evidence: [MIN_SIPARIS_VERI],
        severity: "blocking",
        mevcut_doc_text: ac.metin,
        suggested_doc_text: ac.metin.replace(/500,00 TL/g, "750,00 TL"),
      });
    }
  }
  return bulgular;
}

function incelemeBaslat(id: string): IsYaniti {
  izinGerekli("requirement.review");
  const g = bul(veri.gereksinimler, id, "Gereksinim");
  // core flow.start_review kabul kriteri eksik story'yi de kabul eder: ön inceleme eksik AC'leri
  // PO'ya sorar (TPD-2 golden'ı). Yalnızca case üretimi kapalıdır (generate-cases 422).
  if (!["new", "findings_open", "failed"].includes(g.durum)) {
    throw new ApiError(409, "Bu durumda ön inceleme başlatılamaz.");
  }
  gecir("requirement", g, "in_review");
  g.kontrol_turu = Math.max(1, g.kontrol_turu + (g.kontrol_turu === 0 ? 1 : 0));
  denetimEkle("requirement.review", g.jira_key ?? g.id, "Ön inceleme + tutarlılık denetimi başlatıldı");
  gereksinimOlayi(g);
  arkaPlan([
    () => {
      // Golden kaydı (Jira anahtarı ya da eşleşen serbest metin SERBEST) → REPLAY; yoksa REPLAY-MISS.
      const kok = goldenKoku(g);
      const golden = kok ? goldenInceleme(kok) : undefined;
      g.on_inceleme = {
        verdict: golden?.verdict ?? "needs_po",
        mode: golden ? "replay" : "replay_miss",
        zaman: simdi(),
        jira_comment_id: g.kaynak === "jira" ? yeniId("cmt") : null,
        questions: golden
          ? goldenSorular(kok!)
          : [
              {
                id: "Q1",
                type: "ambiguity",
                text: "Kabul kriterlerinde belirtilmeyen hata durumunda kullanıcıya hangi mesaj gösterilmeli?",
                ac_ref: g.kabul_kriterleri[0]?.ref ?? null,
                cevap: null,
              },
            ],
      };
      const yeni = incelemeBulgulari(g);
      veri.bulgular = veri.bulgular.filter((b) => !(b.requirement_id === g.id && b.durum === "open"));
      veri.bulgular.push(...yeni);
      sonKontrolYaz(g, yeni);
      // core: her bulgu unverified → open geçişinde (kanıt deterministik doğrulandı) olay yayımlar.
      for (const b of yeni) mockOlayYayinla({ type: "finding.verified", id: b.id, data: { requirement_id: g.id } });
      if (yeni.some((b) => b.severity === "blocking")) {
        gecir("requirement", g, "findings_open");
      } else {
        poBekle(g);
      }
      denetimEkle("ai_call", g.id, `Ön inceleme: ${yeni.length} bulgu (replay)`, "core-worker");
      gereksinimOlayi(g);
    },
  ]);
  return is("started", "Ön inceleme başlatıldı.");
}

/** core `requirement_kontrol` kaydı: tamamlanan kontrol koşusunun modu ve sayıları (`son_kontrol`). */
function sonKontrolYaz(g: GereksinimDetay, yeni: Bulgu[], mod?: CiktiModu): void {
  const dogrulanan = yeni.filter((b) => b.kanit_dogrulandi).length;
  g.son_kontrol = {
    mode: mod ?? (yeni.some((b) => b.mode === "replay_miss") || !goldenKoku(g) ? "replay_miss" : "replay"),
    bulgu: yeni.length,
    dogrulanan,
    elenen: yeni.length - dogrulanan,
    zaman: simdi(),
  };
}

/** core: in_review → doc_final (bulgu kalmadı, doküman son hâlinde) → pending_po. */
function poBekle(g: GereksinimDetay): void {
  gecir("requirement", g, "doc_final", "pending_po");
  g.po = { durum: "pending", onaylayan: null, zaman: null, kanal: g.kaynak === "jira" ? "jira" : "portal" };
}

function bulguKarari(id: string, govde: unknown): Bulgu {
  const k = izinGerekli("requirement.review");
  const b = bul(veri.bulgular, id, "Bulgu");
  const g = (govde ?? {}) as Partial<BulguKararGirdisi>;
  if (!g.karar || !["fix_doc", "code_defect", "accept_difference"].includes(g.karar)) {
    throw new ApiError(422, "Karar fix_doc, code_defect veya accept_difference olmalı.");
  }
  hashGerekli(govde, b.icerik_hash);
  // core: kapı yalnızca open → decided (decided → open → decided ile karar değiştirilebilir).
  if (b.durum === "unverified") throw new ApiError(409, "Kanıtı doğrulanmamış bulgu için karar verilemez.");
  if (b.durum !== "open" && b.durum !== "decided") throw new ApiError(409, "Bu bulgu için karar zaten uygulanmış.");
  if (g.karar === "accept_difference" && !(g.gerekce ?? "").trim()) {
    throw new ApiError(422, "Bilinçli fark kararı için gerekçe zorunludur.");
  }
  if (g.karar === "fix_doc" && !(g.metin ?? b.suggested_doc_text ?? "").trim()) {
    throw new ApiError(422, "Düzeltilmiş doküman metni boş olamaz.");
  }
  // core: open → decided (kapı); kararı değiştirmek decided → open → decided. fix_doc, düzeltme
  // dokümana yazılana dek decided kalır; code_defect / accept_difference hemen decided → resolved.
  const yol: Bulgu["durum"][] = [...(b.durum === "decided" ? (["open"] as const) : []), "decided"];
  if (g.karar !== "fix_doc") yol.push("resolved");
  gecir("consistency_finding", b, ...yol);
  b.karar = g.karar;
  b.karar_veren = k.kullanici_adi;
  b.karar_zamani = simdi();
  b.gerekce = g.gerekce?.trim() || null;
  b.karar_metni = g.karar === "fix_doc" ? (g.metin ?? b.suggested_doc_text ?? "").trim() : null;
  if (g.karar === "code_defect" && !b.bug_draft_id) {
    const req = bul(veri.gereksinimler, b.requirement_id, "Gereksinim");
    const taslak: BugTaslagi = {
      id: yeniId("bug"),
      kaynak: "consistency",
      failure_id: null,
      finding_id: b.id,
      icerik: {
        summary: `${req.jira_key ?? req.baslik} ${b.doc_ref}: ${b.ozet}`.slice(0, 200),
        steps: ["Bulgudaki kanıtı inceleyin", `${b.doc_ref} için beklenen davranışı uygulamada deneyin`],
        expected: b.mevcut_doc_text ?? "Dokümandaki davranış",
        actual: b.ozet,
        environment: "Tutarlılık denetimi · demo-app main",
        evidence: b.evidence.map((e) =>
          e.kind === "code"
            ? { tur: "code" as const, url: null, etiket: `${e.repo} · ${e.path}:${e.line}` }
            : { tur: "data" as const, url: `#${b.id}`, etiket: e.query },
        ),
        story_key: req.jira_key,
        test_case_key: null,
        severity_suggestion: "major",
        labels: ["AI-generated"],
      },
      mukerrer_adaylari: [],
      karar: null,
      durum: "draft",
      link_key: null,
      icerik_hash: "",
      onaylayan: null,
      onay_zamani: null,
      jira_key: null,
      mode: b.mode ?? "replay",
      olusturma: simdi(),
    };
    veri.bugTaslaklari.unshift(taslak);
    b.bug_draft_id = taslak.id;
  }
  denetimEkle("finding.decision", b.id, `${g.karar}${b.gerekce ? `: ${b.gerekce}` : ""}`);
  const req = bul(veri.gereksinimler, b.requirement_id, "Gereksinim");
  gereksinimOlayi(req);
  mockOlayYayinla({ type: "finding.updated", id: b.id, data: { karar: b.karar } });
  return cikti(b);
}

function duzeltmeleriUygula(id: string): IsYaniti {
  izinGerekli("requirement.review");
  const g = bul(veri.gereksinimler, id, "Gereksinim");
  const uygulanacak = veri.bulgular.filter((b) => b.requirement_id === id && b.karar === "fix_doc" && b.durum === "decided");
  if (uygulanacak.length === 0) throw new ApiError(409, "Uygulanacak onaylı doküman düzeltmesi yok.");
  if (g.kontrol_turu >= g.kontrol_turu_ust_sinir) {
    throw new ApiError(409, "Kontrol turu sınırına ulaşıldı (3); insan kararı gerekiyor.");
  }
  // core: findings_open → in_review (onaylı düzeltmeler yazılır, ardından yeniden kontrol).
  gecir("requirement", g, "in_review");
  gereksinimOlayi(g);
  arkaPlan([
    () => {
      for (const b of uygulanacak) {
        const ac = g.kabul_kriterleri.find((a) => b.doc_ref.split(/\s|↔/).includes(a.ref));
        if (ac && b.karar_metni) ac.metin = b.karar_metni;
        gecir("consistency_finding", b, "resolved"); // core: decided → resolved (düzeltme dokümana yazıldı)
      }
      g.kontrol_turu += 1;
      // Yeni tur önceki turun karar verilmemiş bulgularını geçersiz kılar (core: open → stale).
      for (const b of veri.bulgular) {
        if (b.requirement_id === id && b.durum === "open" && b.kontrol_turu < g.kontrol_turu) gecir("consistency_finding", b, "stale");
      }
      // Yeniden kontrol: bu tur için golden kayıt varsa onun bulguları (ör. TPD-1-r2) eklenir.
      const yeniTur = goldenTurBulgulari(g);
      if (yeniTur) veri.bulgular.push(...yeniTur);
      sonKontrolYaz(g, yeniTur ?? [], yeniTur ? "replay" : "replay_miss");
      const acikEngelleyici = veri.bulgular.some(
        (b) => b.requirement_id === id && b.severity === "blocking" && (b.durum === "open" || b.durum === "decided"),
      );
      if (acikEngelleyici) {
        gecir("requirement", g, "findings_open");
      } else {
        poBekle(g);
      }
      denetimEkle(
        g.kaynak === "jira" ? "jira.update" : "requirement.update",
        g.jira_key ?? g.id,
        `${uygulanacak.length} düzeltme yazıldı; yeniden kontrol turu ${g.kontrol_turu}`,
        "core-worker",
      );
      gereksinimOlayi(g);
    },
  ]);
  return is("started", `${uygulanacak.length} düzeltme yazılıyor.`);
}

/**
 * core `POST /requirements/{id}/po-approve` (ANALIZ 012 K6): yalnız serbest metin gereksinimde ve
 * `requirement.po_approve_free_text` (PO) izniyle; Jira kaynaklı story'de 410 `po_onayi_jira`
 * (onay Jira etiketiyle). İçerik hash'i ekranda görülene bağlıdır.
 */
function poOnayla(id: string, govde: unknown): GereksinimDetay {
  const k = izinGerekli("requirement.po_approve_free_text");
  const g = bul(veri.gereksinimler, id, "Gereksinim");
  if (g.kaynak !== "free_text") {
    throw new ApiError(410, "Jira kaynaklı story'de PO onayı Jira'dan verilir: tp-po-approved etiketi.", { kod: "po_onayi_jira" });
  }
  hashGerekli(govde, g.icerik_hash);
  if (g.durum !== "pending_po") throw new ApiError(409, "Gereksinim PO teyidi beklemiyor.");
  // B2: soru cevapları (core `po_cevaplari`, Jira yorum cevabıyla aynı biçim: "Qn: …").
  const hamCevaplar = (govde as { cevaplar?: unknown } | null)?.cevaplar;
  const sorular = g.on_inceleme?.questions ?? [];
  const cevaplar: Array<[string, string]> = [];
  if (hamCevaplar && typeof hamCevaplar === "object") {
    for (const [ham, deger] of Object.entries(hamCevaplar as Record<string, unknown>)) {
      // core ile aynı sınırlar: soru kimliği ≤ 10, cevap ≤ 4000, kontrol karakteri yok (satır sonu korunur).
      if (ham.length > 10) throw new ApiError(422, "Soru kimliği en fazla 10 karakter olabilir.");
      const ham2 = String(deger ?? "");
      // eslint-disable-next-line no-control-regex
      if (/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(ham2)) throw new ApiError(422, "Cevapta izin verilmeyen kontrol karakteri var.");
      if (ham2.length > 4000) throw new ApiError(422, "Cevap en fazla 4000 karakter olabilir.");
      const soru = sorular.find((q) => q.id.toUpperCase() === ham.trim().toUpperCase());
      if (!soru) throw new ApiError(422, `Ön incelemede böyle bir soru yok: ${ham}`);
      const m = ham2
        .replace(/\r\n/g, "\n")
        .split("\n")
        .map((s) => s.replace(/\s+/g, " ").trim())
        .join("\n")
        .trim();
      if (m) cevaplar.push([soru.id, m]);
    }
  }
  gecir("requirement", g, "po_approved");
  g.po = { durum: "approved", onaylayan: k.kullanici_adi, zaman: simdi(), kanal: "portal" };
  if (cevaplar.length > 0) {
    const zaman = simdi();
    g.po_cevaplari = cevaplar.map(([id, m]) => ({ id: `portal:${id}`, yazar: k.kullanici_adi, metin: `${id}: ${m}`, zaman, url: null }));
    const harita = new Map(cevaplar);
    if (g.on_inceleme) g.on_inceleme.questions = g.on_inceleme.questions.map((q) => (harita.has(q.id) ? { ...q, cevap: harita.get(q.id) ?? null } : q));
  }
  g.po.onaylanan_hash = g.icerik_hash;
  denetimEkle("po.approve", g.id, `PO teyidi (portal, serbest metin) · ${g.icerik_hash}`);
  gereksinimOlayi(g);
  mockOlayYayinla({ type: "po.approved", id: g.id, data: { onaylayan: k.kullanici_adi, kanal: "portal" } });
  return cikti(g);
}

/**
 * core `POST /requirements/{id}/po-reject` (T04): yalnız serbest metin gereksinimde, `pending_po`
 * iken ve `requirement.po_reject_free_text` (PO) izniyle; gerekçe zorunlu (≤2000). Gereksinim
 * `new`'e döner. Jira kaynaklı story'de 410 `po_onayi_jira`.
 */
function poReddet(id: string, govde: unknown): GereksinimDetay {
  izinGerekli("requirement.po_reject_free_text");
  const g = bul(veri.gereksinimler, id, "Gereksinim");
  if (g.kaynak !== "free_text") {
    throw new ApiError(410, "Jira kaynaklı story'de PO kararı Jira'dan verilir: tp-po-approved etiketi.", { kod: "po_onayi_jira" });
  }
  const gerekce = String((govde as { gerekce?: unknown } | null)?.gerekce ?? "").trim();
  if (!gerekce) throw new ApiError(422, "PO reddi için gerekçe zorunludur.");
  if (gerekce.length > 2000) throw new ApiError(422, "Gerekçe en fazla 2000 karakter olabilir.");
  hashGerekli(govde, g.icerik_hash);
  if (g.durum !== "pending_po") throw new ApiError(409, "Gereksinim PO teyidi beklemiyor.");
  gecir("requirement", g, "new");
  g.po = { durum: "not_requested", onaylayan: null, zaman: null, kanal: "portal" };
  denetimEkle("po.reject", g.id, `PO reddi (portal, serbest metin): ${gerekce}`);
  gereksinimOlayi(g);
  return cikti(g);
}

/**
 * Simülatör: PO'nun Jira'da `tp-po-approved` etiketini koyması (ANALIZ 012 K6; portalda PO onay ucu
 * yok → 410). Testler ve örnek veri akışı PO teyidini bununla verir; insan rolü kontrolü Jira'dadır.
 */
export function mockPoEtiketi(id: string, aktor = "po@sim.local"): GereksinimDetay {
  hashleriTazele(veri);
  const g = bul(veri.gereksinimler, id, "Gereksinim");
  if (g.durum !== "pending_po") throw new ApiError(409, "Gereksinim PO teyidi beklemiyor.");
  gecir("requirement", g, "po_approved");
  g.po = { durum: "approved", onaylayan: aktor, zaman: simdi(), kanal: "jira" };
  g.po.onaylanan_hash = g.icerik_hash;
  denetimEkle("po.approve", g.jira_key ?? g.id, `tp-po-approved etiketi okundu · ${g.icerik_hash}`, aktor);
  gereksinimOlayi(g);
  mockOlayYayinla({ type: "po.approved", id: g.id, data: { onaylayan: aktor, kanal: "jira" } });
  return cikti(g);
}

function caseUret(id: string, govde?: unknown): IsYaniti {
  izinGerekli("case.generate");
  const g = bul(veri.gereksinimler, id, "Gereksinim");
  // 011 F6: ajan ürününe bağlı gereksinimde test Agent Probe'da koşar (core 409 `ajan_urunu`).
  if (ajanUrunuBagli(g.id)) throw new ApiError(409, AJAN_URUNU_CASE_YOK, { kod: "ajan_urunu" });
  // 011 K1: gövdesiz çağrı tek tur (geriye uyum); iki turda model onayından önce model üretilir.
  const kip = (govde as { kip?: unknown } | null | undefined)?.kip === "iki_tur" ? "iki_tur" : "tek_tur";
  // 011 K5: gövdedeki üretim seçenekleri (isteğe bağlı) önce doğrulanır (422); gövdesiz çağrı eski davranış.
  const secenekler = uretimGovdesiniDogrula(govde);
  if (kip === "iki_tur" && g.durum !== "model_ready") {
    // core gibi: seçenekler model aşamasında da saklanır; tur 2 aynı seçenekleri kullanır.
    const sonuc = modelUretimiBaslat(modelBaglami, g);
    if (secenekler) (veri.uretimSecenekleri ??= {})[id] = secenekler;
    (veri.uretimKipleri ??= {})[id] = kip;
    return sonuc;
  }
  if (kip === "iki_tur" && !onayliModel(veri, g)) {
    throw new ApiError(409, "Onaylı ve güncel tasarım modeli yok; önce modeli onaylayın ya da yeniden üretin.");
  }
  if (g.po.durum !== "approved") throw new ApiError(409, "PO teyidi olmadan case üretilemez.");
  if (g.ac_missing) throw new ApiError(409, "Kabul kriteri olmayan story case üretimine gönderilmez.");
  // core URETIM_BASLANGIC: düşen case üretimi (failed) yeniden denenebilir; PO güncelliği yukarıda.
  const uretimHatasi = g.durum === "failed" && ["cases.generate", "model.generate"].includes(g.son_hata?.job_tur ?? "");
  if (!["po_approved", "cases_ready", "model_ready"].includes(g.durum) && !uretimHatasi) throw new ApiError(409, `Bu durumda case üretilemez (durum: ${g.durum}).`);
  if (g.po.onaylanan_hash && g.icerik_hash && g.po.onaylanan_hash !== g.icerik_hash) {
    throw new ApiError(409, "İçerik PO onayından sonra değişmiş; yeniden PO teyidi gerekir.");
  }
  // Seçenekler gereksinimde saklanır; sonraki generation-options'ta `secenekler` olarak döner.
  if (secenekler) (veri.uretimSecenekleri ??= {})[id] = secenekler;
  // D1: açıkça gönderilen kip tercihi saklanır (gövdesiz eski çağrı tercihi değiştirmez).
  if ((govde as { kip?: unknown } | null | undefined)?.kip) (veri.uretimKipleri ??= {})[id] = kip;
  gecir("requirement", g, "generating");
  delete g.son_hata;
  gereksinimOlayi(g);
  const mevcut = veri.caseler.filter((c) => c.requirement_id === id).length;
  // Platform seçildiyse golden `platform-<ekler>/<kök>`; kayıt yoksa core gibi REPLAY-MISS: iş
  // başarısız, gereksinim `failed` (case üretimi yeniden denenebilir), case eklenmez.
  const platformAdi = secenekler ? platformGoldenAdi(g, secenekler.platformlar) : null;
  const platformCaseleri = platformAdi ? platformGoldeni(platformAdi, g) : undefined;
  if (platformAdi && !platformCaseleri) {
    arkaPlan([
      () => {
        gecir("requirement", g, "failed");
        const neden = PLATFORM_REPLAY_MISS(platformAdi);
        g.son_hata = { neden, zaman: simdi(), job_tur: "cases.generate", is_hatasi: neden, oneri: "Aynı girdiyle yeniden denemek sonucu değiştirmez.", yeniden_denemek_ise_yarar: false };
        denetimEkle("ai_call", g.id, `Case üretimi: ${neden}`, "core-worker");
        gereksinimOlayi(g);
      },
    ]);
    return is("started", "Case üretimi başlatıldı.");
  }
  // Golden kaydı güncel AC'lerle birebir eşleşirse onun case'leri (REPLAY); değilse kural tabanlı
  // yedek iskelet (REPLAY-MISS: canlı model çıktısı değil, öyle de gösterilmez).
  const golden = platformCaseleri ?? goldenCaseler(g);
  const mod = golden ? ("replay" as const) : ("replay_miss" as const);
  // Golden v3 ise üretimin üst düzey listeleri (core `case_uretim.ozet`) de saklanır: case-summary bunlardan hesaplanır.
  const goldenAdi = platformCaseleri ? platformAdi! : golden ? goldenCaseKaydi(g) : undefined;
  const uretimNo = (veri.caseUretimleri?.[id]?.length ?? 0) + 1;
  const uretimOzeti = goldenAdi ? goldenUretimOzeti(goldenAdi, uretimNo) : undefined;
  const uretilecek: { ref: string; metin: string; golden?: TestCaseIcerik }[] = golden
    ? golden.map((c) => ({ ref: c.acceptance_criteria_refs[0] ?? "", metin: c.title, golden: c }))
    : g.kabul_kriterleri.slice(0, 4);
  arkaPlan([
    ...uretilecek.map((ac, i) => () => {
      const icerik: TestCaseIcerik = ac.golden ?? {
        title: `${ac.ref}: ${ac.metin}`.slice(0, 120),
        type: i % 3 === 0 ? "positive" : i % 3 === 1 ? "negative" : "boundary",
        risk: i === 0 ? "high" : "medium",
        acceptance_criteria_refs: [ac.ref],
        preconditions: ["bayi1 / Demo123! ile giriş yapılmış"],
        steps: [
          { id: "S1", action: "Kataloğa git", data: null, expected: "Ürünler listelenir" },
          { id: "S2", action: `${ac.ref} koşulunu oluştur`, data: null, expected: ac.metin },
        ],
        expected_result: ac.metin,
        tags: ["AI-generated"],
      };
      const tc: TestCase = {
        id: yeniId("case"),
        requirement_id: id,
        jira_key: g.jira_key,
        sira_no: mevcut + i + 1,
        kanal: "portal",
        surum: 1,
        icerik,
        durum: "draft",
        karar: null,
        ret_nedeni: null,
        karar_veren: null,
        karar_zamani: null,
        duzeltme_olcusu: null,
        icerik_hash: icerikHash(icerik),
        onaylanan_hash: null,
        ai_generated: true,
        ai_sure_ms: 5200 + i * 300,
        review_sure_ms: null,
        maliyet_usd: 0,
        jira_test_key: null,
        mode: mod,
      };
      veri.caseler.push(tc);
      mockOlayYayinla({ type: "case.generated", id: tc.id, data: { requirement_id: id, title: icerik.title } });
    }),
    () => {
      if (uretimOzeti) (veri.caseUretimleri ??= {})[id] = [...(veri.caseUretimleri?.[id] ?? []), uretimOzeti];
      gecir("requirement", g, "cases_ready");
      denetimEkle("ai_call", g.id, `Case üretimi: ${uretilecek.length} case (${mod})`, "core-worker");
      // P8 review (011 F2): üretimden sonra otomatik; golden'ı üretim golden'ı adıyla eşlenir.
      (veri.kaliteSeti ??= {})[id] = { golden: goldenAdi, uretimImzasi: setImzasi(veri.caseler, id), denetimler: [] };
      gereksinimOlayi(g);
    },
    () => {
      const k = veri.kaliteSeti?.[id];
      if (!k) return;
      const r = reviewCalistir(k, veri.caseler, id, simdi());
      denetimEkle(r.durum === "tamamlandi" ? "cases.reviewed" : "cases.review_failed", g.id, r.durum === "tamamlandi" ? `Review ${r.skor}/12` : (r.hata ?? ""), "core-worker");
      mockOlayYayinla({ type: "case.review", id, data: { requirement_id: id, durum: r.durum } });
    },
  ]);
  return {
    ...is("started", kip === "iki_tur" ? "Onaylı tasarım modelinden case üretimi başlatıldı." : "Case üretimi başlatıldı."),
    kip,
    asama: "case",
    uretim_no: (veri.caseUretimleri?.[id]?.length ?? 0) + 1,
  };
}

/** Tasarım modeli mock'u (api/mock/tasarimModeli.ts) için iç yardımcılar. */
const modelBaglami: ModelBaglami = {
  veri: () => veri,
  izinGerekli,
  gecir: (g, ...yol) => gecir("requirement", g, ...yol),
  arkaPlan,
  yeniId,
  simdi,
  denetimEkle,
  gereksinimOlayi,
  is,
  // D1/K20: model onayı tur 2'yi (onaylı modelden case üretimi) otomatik başlatır.
  turIkiBaslat: (g) => caseUret(g.id, { kip: "iki_tur" }),
};

/** core `KISITLI_GIZLI_ALANLAR`: developer görünümünde yanıttan çıkarılan alanlar. */
const KISITLI_GIZLI_ALANLAR = [
  "karar",
  "ret_nedeni",
  "karar_veren",
  "karar_zamani",
  "duzeltme_olcusu",
  "kucuk_duzeltme",
  "review_sure_ms",
  "ai_icerik",
  "fark",
  "duzeltme_nedeni",
  "testci_karari",
  "testci",
  "son_onay",
] as const;

/**
 * core `serialize_cases` biçimi: Test Uzmanı kararı (`testci_karari`, `testci`) ve Analist son onayı
 * (`son_onay`) ayrı; `karar`/`karar_veren`/`karar_zamani` son karardır (Analist olabilir). Düz
 * `gerekce`/`onaylayan`/`onay_zamani` core'da yoktur. Geliştirici (kısıtlı görünüm): geçmiş alanları
 * çıkarılır, `kisitli: true`.
 */
function caseYaniti(c: TestCase, kullanici?: Kullanici | null): Record<string, unknown> {
  const { gerekce: _g, onaylayan: _o, onay_zamani: _z, ...ham } = c;
  void _g;
  void _o;
  void _z;
  // 012 öncesi kayıt (örnek veri): Test Uzmanı kararı alanı yoksa son karar Test Uzmanı kararı sayılır (core testci_kararlari).
  const eski = c.testci_karari === undefined && c.karar !== null && c.karar !== "send_back" && c.karar !== "reopen";
  const out: Record<string, unknown> = {
    ...ham,
    testci_karari: c.testci_karari ?? (eski ? c.karar : null),
    testci: c.testci ?? (eski ? c.karar_veren : null),
    son_onay: c.son_onay ?? null,
  };
  const r = normalizeRol(kullanici?.rol);
  if (r && KISITLI_CASE_ROLLERI.includes(r)) {
    for (const a of KISITLI_GIZLI_ALANLAR) delete out[a];
    delete out.goruntulenme;
    out.kisitli = true;
  }
  return out;
}

/** Karar uçlarının yanıtı: güncel hash'li kopya, core biçiminde. */
function caseCikti(c: TestCase, kullanici: Kullanici): Record<string, unknown> {
  return caseGorunumu(cikti(c), kullanici);
}

const TESTCI_KARARLARI = ["accept", "edit", "reject"] as const;
const ANALIST_KARARLARI = ["approve", "send_back"] as const;

/**
 * core `POST /cases/{id}/decision` (ANALIZ 012 §5): Test Uzmanı `accept` | `edit` (draft → ready),
 * `reject` (draft → rejected), `reopen` ("Taslağa al"); Analist `approve` (ready → approved) ve
 * `send_back` (ready → draft, gerekçe zorunlu).
 */
function caseKarari(id: string, govde: unknown): Record<string, unknown> {
  const g = (govde ?? {}) as Partial<CaseKararGirdisi>;
  // core: "Taslağa al" aynı karar ucunda `karar: "reopen"` ile verilir.
  if (g.karar === "reopen") return caseYenidenAc(id, govde);
  const testci = (TESTCI_KARARLARI as readonly string[]).includes(g.karar ?? "");
  const analist = (ANALIST_KARARLARI as readonly string[]).includes(g.karar ?? "");
  if (!g.karar || (!testci && !analist)) {
    throw new ApiError(422, "Karar accept, edit, reject, reopen, approve veya send_back olmalı.");
  }
  const k = izinGerekli(testci ? "case.decide" : "case.approve");
  const c = bul(veri.caseler, id, "Case");
  hashGerekli(govde, c.icerik_hash);
  if (c.durum === "published") throw new ApiError(409, "Yayınlanmış case değiştirilemez.");
  if (c.durum === "superseded") throw new ApiError(409, "Bu case'in yerini yenisi aldı; karar verilemez.");
  const hedef = CASE_KARAR_HEDEFI[g.karar];
  if (!caseKarariVerilebilir(c.durum, g.karar)) throw new ApiError(409, GECIS_YOK);
  const uretimler = veri.caseUretimleri?.[c.requirement_id];
  if (g.karar === "accept" || g.karar === "approve") {
    // K6 (011 §4.2): hazır olmayan ya da tutarlılık uyarısı olan v3 case kabul/onay alamaz (core 422).
    const v3 = caseV3Alanlari(c, uretimler);
    if (v3.onay_engeli) {
      const ayrinti = v3.readiness !== "ready" ? [`readiness: ${v3.readiness}`] : (v3.uyarilar ?? []);
      throw new ApiError(422, `${v3.onay_engeli} — ${JSON.stringify(ayrinti)}`);
    }
  }
  if (g.karar === "approve" || g.karar === "send_back") {
    if (g.karar === "send_back" && !g.gerekce?.trim()) throw new ApiError(422, "Geri gönderme için gerekçe zorunludur.");
    // core ApprovalNotAllowed (görevler ayrılığı, K2): kabul eden/düzenleyen hesap son onayı veremez.
    if (g.karar === "approve" && (c.testci ?? c.karar_veren) === k.kullanici_adi) {
      throw new ApiError(403, "Case'i kabul eden/düzenleyen hesap son onayı veremez (görevler ayrılığı)", { kod: "onay_yetkisi_yok" });
    }
    gecir("test_case", c, hedef);
    const zaman = simdi();
    const gerekce = g.karar === "send_back" ? g.gerekce!.trim() : null;
    c.onaylanan_hash = g.karar === "approve" ? c.icerik_hash : null;
    if (g.karar === "send_back") c.goruntulenme = null;
    // core: karar/karar_veren/karar_zamani son karardır (Analist dahil); son onay ayrı alanda.
    c.karar = g.karar;
    c.karar_veren = k.kullanici_adi;
    c.karar_zamani = zaman;
    c.son_onay = { karar: g.karar, veren: k.kullanici_adi, zaman, gerekce };
    denetimEkle("case.decision", c.id, g.karar === "send_back" ? `send_back: ${gerekce}` : "approve");
  } else {
    if (g.karar === "reject") {
      if (!g.ret_nedeni) throw new ApiError(422, "Ret için neden seçilmelidir.");
      gecir("test_case", c, "rejected");
      c.ret_nedeni = g.ret_nedeni;
    } else if (g.karar === "edit") {
      if (!g.icerik) throw new ApiError(422, "Düzeltme için içerik zorunludur.");
      // core 015: elle case'in düzeltmesinde `AI-generated` istenmez; gelirse çıkarılır.
      if (c.kanal === "manuel") g.icerik = aiEtiketiniAyikla(g.icerik);
      if (!g.icerik.title.trim() || g.icerik.steps.length === 0) throw new ApiError(422, "Başlık ve en az bir adım zorunlu.");
      // 013 §3.3: düzeltmede katalogda olmayan atıf reddedilir.
      const bilinmeyen = bilinmeyenAtiflar(g.icerik);
      if (bilinmeyen.length) throw new ApiError(422, `Katalogda olmayan test verisi anahtarı: ${bilinmeyen.join(", ")}`);
      // K22: maskeli gizli değer (•••) düzeltmede kaydedilmez (core ile aynı metin).
      if (JSON.stringify(g.icerik).includes("•••")) throw new ApiError(422, "Gizli değer maskeli görünüyor; {veri:…} atfını kullanın");
      // K9: eski case eski alan kümesiyle kalır; v3 case'in düzeltmesi tutarlılık kurallarından geçer (422).
      if (eskiIcerik(c.icerik) !== eskiIcerik(g.icerik)) {
        throw new ApiError(422, eskiIcerik(c.icerik) ? "Eski şemalı case'e v3 alanı eklenemez." : "v3 case'in düzeltmesi v3 alanlarını (readiness …) taşımalı.");
      }
      const sorunlar = tutarlilikSorunlari(g.icerik, birlesikOzet(uretimler));
      if (sorunlar.length) {
        throw new ApiError(422, `Düzenlenen case şemaya uymuyor ya da üretim özetiyle tutarsız — ${JSON.stringify(sorunlar)}`);
      }
      // core: düzeltme case'i kabul eder (draft → ready); hazır olmayan içerik kabul edilemez (K6).
      const hazirlik = g.icerik.readiness ?? "ready";
      if (hazirlik !== "ready") {
        throw new ApiError(
          422,
          `Düzeltme case'i kabul eder; içerik hazır değil (${CASE_HAZIRLIK[hazirlik].etiket}). Varsayımı / açık soruyu çözüp beklenen sonucu yazın ve hazır olma durumunu "Hazır" yapın ya da case'i reddedin — ${JSON.stringify([`readiness: ${hazirlik}`])}`,
        );
      }
      const once = kanonikJson(c.icerik);
      // core metrics.edit_metrics: insan beyanı varsa o; yoksa beklenen sonuç metni karşılaştırılır.
      const beklenenDegisti =
        typeof g.beklenen_anlam_degisti === "boolean" ? g.beklenen_anlam_degisti : c.icerik.expected_result !== g.icerik.expected_result;
      const kaynakInsan = typeof g.beklenen_anlam_degisti === "boolean";
      duzeltmeKaynagi(acikSoruBaglami, c, g.icerik);
      // core: AI özgün içeriği ilk düzeltmede saklanır (beklenti doğruluğu AI'ın yazdığını ölçer, insanın düzelttiğini değil).
      if (c.ai_generated && !c.ai_icerik) c.ai_icerik = c.icerik;
      c.icerik = g.icerik;
      c.surum += 1;
      c.icerik_hash = icerikHash(g.icerik);
      c.duzeltme_olcusu = Math.round(duzeltmeOlcusu(once, kanonikJson(g.icerik)) * 100) / 100;
      c.kucuk_duzeltme = c.duzeltme_olcusu <= 0.15 && !beklenenDegisti;
      const olcuMetni = (x: number) => x.toFixed(3).replace(".", ",");
      c.duzeltme_nedeni = c.kucuk_duzeltme
        ? `Küçük düzeltme sayıldı: düzeltme ölçüsü ${olcuMetni(c.duzeltme_olcusu)} ≤ 0,150 ve beklenen sonuç değişmedi (ilk karar kabul sayılır).`
        : `Küçük düzeltme sayılmadı: ${[
            beklenenDegisti ? `beklenen sonuç anlamca değişti (${kaynakInsan ? "testçinin beyanı" : "beklenen sonuç metni değişti"})` : null,
            c.duzeltme_olcusu > 0.15 ? `düzeltme ölçüsü ${olcuMetni(c.duzeltme_olcusu)} > eşik 0,150` : null,
          ]
            .filter(Boolean)
            .join(" ve ")} (ilk karar kabul oranına girmez).`;
      gecir("test_case", c, "ready");
      c.ret_nedeni = null;
    } else {
      gecir("test_case", c, "ready");
      c.duzeltme_olcusu = 0;
      c.ret_nedeni = null;
    }
    if (g.karar !== "edit") {
      c.kucuk_duzeltme = null;
      c.duzeltme_nedeni = null;
    }
    // Son onay (Analist) bu içerik hash'ine bağlanır; Test Uzmanı kararı onayı düşürür.
    c.onaylanan_hash = null;
    c.son_onay = null;
    c.karar = g.karar;
    c.testci_karari = g.karar;
    c.testci = k.kullanici_adi;
    c.karar_veren = k.kullanici_adi;
    c.karar_zamani = simdi();
    // core gibi: review süresi ilk görüntülemeden (POST /cases/{id}/view) karara kadar ölçülür.
    c.review_sure_ms = c.goruntulenme ? Math.max(0, Date.parse(c.karar_zamani) - Date.parse(c.goruntulenme)) : null;
    denetimEkle("case.decision", c.id, g.karar === "reject" ? `reject: ${g.ret_nedeni}` : g.karar);
  }
  goruntulemeleriUnut(c.id);
  // §10 (K10): kabul/son onay anındaki veri izi (mock: anahtar → değer); ret ve geri gönderme düşürür.
  if (g.karar === "approve" || g.karar === "accept" || g.karar === "edit") onayVeriIzleri.set(c.id, veriIzi(c));
  else onayVeriIzleri.delete(c.id);
  const req = veri.gereksinimler.find((r) => r.id === c.requirement_id);
  if (req) gereksinimOlayi(req);
  else kaydet();
  return caseCikti(c, k);
}

/**
 * core `POST /cases/{id}/viewed`: kullanıcının son karardan sonraki ilk görüntülemesi (idempotent).
 * Review süresi bu andan karara kadar ölçülür.
 */
function caseGoruntulendi(id: string): { case_id: string; ilk_goruntuleme: string | null; yeni: boolean } {
  // core: görüntüleme kaydı karar verecek rollere (case.decide | case.approve).
  const k = izinGerekli("case.decide", "case.approve");
  const c = bul(veri.caseler, id, "Case");
  // core (§10; 012): kayıt yalnız kullanıcının bu durumda vereceği karar için açılır (taslak → Test Uzmanı,
  // ready → Analist); diğer case'lerde açılmaz.
  const izin = rolIzinleri(k.rol);
  const bekliyor = (c.durum === "draft" && izin.includes("case.decide")) || (c.durum === "ready" && izin.includes("case.approve"));
  if (!bekliyor) return { case_id: c.id, ilk_goruntuleme: null, yeni: false };
  // 013 K13': kişiye bağlı görüntüleme kaydı (son karardan sonraki ilk görüntüleme; görünürlüğün başında gelir).
  const anahtar = goruntulemeAnahtari(c.id, k.kullanici_adi);
  if (!goruntulemeKayitlari.has(anahtar)) goruntulemeKayitlari.set(anahtar, Date.now());
  const yeni = !c.goruntulenme;
  if (yeni) {
    c.goruntulenme = simdi();
    kaydet();
  }
  return { case_id: c.id, ilk_goruntuleme: c.goruntulenme!, yeni };
}

/**
 * core "Taslağa al" (`karar: "reopen"`): approved | rejected → draft. İçerik değişmez, yeni karar
 * gerekir. core karar kaydı yazmaz: son karar (`karar`) önceki karar olarak kalır; ekran durumdan
 * (`draft`) karar beklediğini anlar.
 */
function caseYenidenAc(id: string, govde: unknown): Record<string, unknown> {
  const k = izinGerekli("case.decide");
  const c = bul(veri.caseler, id, "Case");
  if (c.durum !== "ready" && c.durum !== "approved" && c.durum !== "rejected") {
    throw new ApiError(409, `Yalnızca onaya hazır, onaylı veya reddedilmiş case taslağa alınabilir (durum: ${c.durum})`);
  }
  hashGerekli(govde, c.icerik_hash);
  gecir("test_case", c, "draft");
  const onceki = c.karar;
  c.onaylanan_hash = null;
  // Taslağa alınan case'in son onayı düşer (yeniden Test Uzmanı kararı + Analist onayı gerekir).
  c.son_onay = null;
  c.goruntulenme = null;
  goruntulemeleriUnut(c.id);
  onayVeriIzleri.delete(c.id);
  denetimEkle("case.reopen", c.id, `Taslağa alındı (önceki karar: ${onceki ?? "—"})`);
  const req = veri.gereksinimler.find((r) => r.id === c.requirement_id);
  if (req) gereksinimOlayi(req);
  else kaydet();
  return caseCikti(c, k);
}

/**
 * D5 / K20 core `POST /cases/{id}/assumption-verified` (`case.decide`, Test Uzmanı): case'in varsayım(lar)ı
 * doğrulandı. Görülen içerik (hash) varsayım atıfları boşaltılıp "hazır" yapılır ve `edit` kararıyla
 * kabul edilir (draft → ready; 012: Analist son onayı ayrıca gerekir); review kaydı düzeltmedir
 * (ölçüde `varsayim_dogrulandi`). Başka varsayım/soru atfı kalırsa 422, bayat hash 409.
 */
function varsayimDogrulandi(id: string, govde: unknown): Record<string, unknown> {
  const k = izinGerekli("case.decide");
  const c = bul(veri.caseler, id, "Case");
  hashGerekli(govde, c.icerik_hash);
  if (eskiIcerik(c.icerik)) throw new ApiError(422, "Eski şemalı case'te varsayım yok.");
  if (!caseKarariVerilebilir(c.durum, "edit")) throw new ApiError(409, GECIS_YOK);
  const g = (govde ?? {}) as { varsayim_id?: unknown; gerekce?: unknown };
  const istenen = (Array.isArray(g.varsayim_id) ? g.varsayim_id : [g.varsayim_id]).filter((x): x is string => typeof x === "string" && x.trim() !== "").map((x) => x.trim().toUpperCase());
  if (istenen.length === 0) throw new ApiError(422, "Doğrulanan varsayım (varsayim_id) belirtilmeli.");
  const refler = c.icerik.assumption_refs ?? [];
  const yabanci = istenen.filter((x) => !refler.includes(x));
  if (yabanci.length) throw new ApiError(422, `Case bu varsayıma atıf yapmıyor: ${yabanci.join(", ")}`);
  const kalan = [...refler.filter((x) => !istenen.includes(x)), ...(c.icerik.open_question_refs ?? [])];
  if (kalan.length) throw new ApiError(422, `Case'in başka varsayımı/sorusu var (${kalan.join(", ")}); önce onları çözün ya da 'Düzelt' kullanın`);
  const yeni: TestCaseIcerik = { ...c.icerik, readiness: "ready", assumption_refs: [] };
  const ozet = birlesikOzet(veri.caseUretimleri?.[c.requirement_id]);
  const sorunlar = tutarlilikSorunlari(yeni, ozet);
  if (sorunlar.length) throw new ApiError(422, `Varsayım doğrulansa da case hazır olamıyor — ${JSON.stringify(sorunlar)}`);
  const once = kanonikJson(c.icerik);
  c.icerik = yeni;
  c.surum += 1;
  c.icerik_hash = icerikHash(yeni);
  // Son onay (Analist) bu içerik hash'ine bağlanır; Test Uzmanı kararı onayı düşürür.
  c.onaylanan_hash = null;
  c.son_onay = null;
  c.duzeltme_olcusu = Math.round(duzeltmeOlcusu(once, kanonikJson(yeni)) * 100) / 100;
  // Beklenen sonuç değişmedi: yalnız hazır olma durumu güncellendi (küçük düzeltme sayılır).
  c.kucuk_duzeltme = true;
  const gerekce = typeof g.gerekce === "string" && g.gerekce.trim() ? ` Gerekçe: ${g.gerekce.trim()}` : "";
  c.duzeltme_nedeni = `Varsayım doğrulandı (${istenen.join(", ")}): beklenen sonuç değişmedi, case hazır yapılıp kabul edildi (Analist son onayı bekliyor).${gerekce}`;
  gecir("test_case", c, "ready");
  c.ret_nedeni = null;
  c.karar = "edit";
  c.testci_karari = "edit";
  c.testci = k.kullanici_adi;
  c.karar_veren = k.kullanici_adi;
  c.karar_zamani = simdi();
  c.review_sure_ms = c.goruntulenme ? Math.max(0, Date.parse(c.karar_zamani) - Date.parse(c.goruntulenme)) : null;
  denetimEkle("case.decision", c.id, `edit (varsayim_dogrulandi: ${istenen.join(", ")})`);
  // core `varsayim_dogrulama`: aynı metinli varsayıma dayanan diğer case'lere `dogrulama` yansır.
  (veri.varsayimDogrulamalari ??= {})[c.id] = istenen.flatMap((kimlik) => {
    const a = ozet?.assumptions.find((x) => x.id === kimlik);
    return a ? [{ kimlik, metin: a.statement, kim: k.kullanici_adi, zaman: c.karar_zamani! }] : [];
  });
  goruntulemeleriUnut(c.id);
  onayVeriIzleri.set(c.id, veriIzi(c));
  const req = veri.gereksinimler.find((r) => r.id === c.requirement_id);
  if (req) gereksinimOlayi(req);
  else kaydet();
  return caseCikti(c, k);
}

/** v3 alanları + 011 K16 PO soru durumu (core `serialize_cases` + `acik_sorular.case_fields`). */
function caseZengin(c: TestCase): TestCase {
  // core: case'in `jira_key`'i gereksinimin güncel story anahtarıdır.
  const req = veri.gereksinimler.find((r) => r.id === c.requirement_id);
  const v3 = { ...c, ...(req ? { jira_key: req.jira_key } : {}), ...caseV3Alanlari(c, veri.caseUretimleri?.[c.requirement_id]) };
  return { ...v3, ...caseAcikSoruAlanlari(veri, v3), ...varsayimDogrulamaAlanlari(v3) };
}

/**
 * core `varsayim_dogrulama.case_fields`: güncel setteki kabul edilmiş (012: onaya hazır) ya da onaylı
 * başka case'te doğrulanan varsayım. "Varsayım doğrulandı" case'i `ready` yapar (Analist son onayı
 * ayrıca gerekir); doğrulama Test Uzmanının kararıdır, bu yüzden `ready` de sayılır.
 */
function varsayimDogrulamaAlanlari(c: TestCase): Pick<TestCase, "varsayimlar"> | Record<string, never> {
  if (!c.varsayimlar?.length || !veri.varsayimDogrulamalari) return {};
  const normal = (m: string) => m.split(/\s+/).filter(Boolean).join(" ").toLocaleLowerCase("tr");
  const harita = new Map<string, NonNullable<Varsayim["dogrulama"]>>();
  for (const o of veri.caseler) {
    if (o.requirement_id !== c.requirement_id || o.id === c.id || !["ready", "approved", "published"].includes(o.durum)) continue;
    for (const d of veri.varsayimDogrulamalari[o.id] ?? []) {
      if (!harita.has(normal(d.metin))) harita.set(normal(d.metin), { case_id: o.id, sira_no: o.sira_no, kimlik: d.kimlik, kim: d.kim, zaman: d.zaman });
    }
  }
  if (!harita.size) return {};
  return { varsayimlar: c.varsayimlar.map((a) => (harita.has(normal(a.statement)) ? { ...a, dogrulama: harita.get(normal(a.statement)) } : a)) };
}

const acikSoruBaglami: AcikSoruBaglami = {
  veri: () => veri,
  izinGerekli,
  gereksinim: (id) => bul(veri.gereksinimler, id, "Gereksinim"),
  kaydet,
  denetimEkle,
};

// ------------------------------------------------- 011 D: review (P8) ve denetim (P9)

function caseReviewGor(rid: string) {
  izinGerekli("case.analysis_read");
  const g = bul(veri.gereksinimler, rid, "Gereksinim");
  return cikti(reviewGorunumu(veri.kaliteSeti?.[rid], veri.caseler, rid, g.durum));
}

function caseReviewCalistir(rid: string) {
  const k = izinGerekli("case.generate");
  const g = bul(veri.gereksinimler, rid, "Gereksinim");
  if (!["cases_ready", "done"].includes(g.durum)) throw new ApiError(409, `Review yalnızca case'leri hazır gereksinimde çalıştırılır (durum: ${g.durum})`);
  if (!setImzasi(veri.caseler, rid)) throw new ApiError(409, "Gereksinimin güncel v3 case'i yok; review edilecek set boş");
  const kayit = ((veri.kaliteSeti ??= {})[rid] ??= { denetimler: [] });
  kayit.review = { ...(kayit.review ?? reviewCalistir(kayit, veri.caseler, rid, simdi())), durum: "bekliyor", hata: null };
  denetimEkle("cases.review_requested", rid, "Review yeniden istendi", k.kullanici_adi);
  arkaPlan([
    () => {
      reviewCalistir(kayit, veri.caseler, rid, simdi(), k.kullanici_adi);
      mockOlayYayinla({ type: "case.review", id: rid, data: { requirement_id: rid, durum: kayit.review?.durum } });
    },
  ]);
  kaydet();
  return cikti(reviewGorunumu(kayit, veri.caseler, rid, g.durum));
}

function caseDenetimGor(rid: string) {
  izinGerekli("case.analysis_read");
  const g = bul(veri.gereksinimler, rid, "Gereksinim");
  return cikti(denetimGorunumu(veri.kaliteSeti?.[rid], veri.caseler, rid, g.durum));
}

function caseDenetimGonder(rid: string) {
  const k = izinGerekli("case.approve");
  const g = bul(veri.gereksinimler, rid, "Gereksinim");
  const kayit = ((veri.kaliteSeti ??= {})[rid] ??= { denetimler: [] });
  const gor = denetimGorunumu(kayit, veri.caseler, rid, g.durum);
  if (gor.calisiyor) return cikti(gor);
  const engel = gonderEngeli(kayit, veri.caseler, rid, g.durum);
  if (engel) throw new ApiError(409, engel);
  const d = denetimBaslat(kayit, veri.caseler, rid, simdi(), k.kullanici_adi);
  denetimEkle("cases.audit_requested", rid, `Agent Probe'a gönderildi · ${d.set_hash}`, k.kullanici_adi);
  arkaPlan([
    () => {
      denetimTamamla(kayit, d, veri.caseler, rid, simdi());
      denetimEkle(d.durum === "tamamlandi" ? "cases.audited" : "cases.audit_failed", rid, d.karar ?? d.hata ?? "", "core-worker");
      mockOlayYayinla({ type: "case.audit", id: rid, data: { requirement_id: rid, durum: d.durum, karar: d.karar } });
    },
  ]);
  kaydet();
  return cikti(denetimGorunumu(kayit, veri.caseler, rid, g.durum));
}

/**
 * v3 hazır onaylı case için denetim kapısı (core `gate_check`; eski case'e uygulanmaz). Örnek
 * verinin önceden hazırlanmış gereksinimleri (kalite kaydı yok: D şeridinden önceki durumun
 * anlık görüntüsü, core'da `TP_DENETIM_KAPISI=off` ile hazırlanmış sayılır) kapıya girmez; kapı
 * bu oturumda üretilen setlerde uygulanır.
 */
function denetimKapisi(c: TestCase): string | null {
  if (eskiIcerik(c.icerik) || !veri.kaliteSeti?.[c.requirement_id]) return null;
  return yayinEngeli(veri.kaliteSeti?.[c.requirement_id], veri.caseler, c.requirement_id);
}

/** core `GET /requirements/{id}/case-summary` (011 §4.4). */
function caseSummary(rid: string) {
  izinGerekli("case.analysis_read");
  const g = bul(veri.gereksinimler, rid, "Gereksinim");
  const o = caseKapsamOzeti(g, veri.caseler, veri.caseUretimleri?.[rid]);
  // Yanıt core biçiminde: kapsayan case'ler `covered_by_cases` adıyla (portal `kapsayanlar`a uyarlar).
  return cikti({
    ...o,
    kapsam_matrisi: o.kapsam_matrisi.map(({ kapsayanlar, ...satir }) => ({ ...satir, covered_by_cases: kapsayanlar ?? [] })),
    // 015 §4.4: elle kaydın / asistan yardımının doğrulama özeti (normalize_ozet biçimi; üretim no taşımaz).
    kayit_ozeti: ((k) => (k ? { ...k, uretim_no: undefined, kanal: undefined, tur: undefined } : null))(kayitOzetiHesapla(veri, rid)),
  });
}

/**
 * core `GET /requirements/{id}/cases.feature` (011 F8). Dönüşüm yalnız çekirdektedir; örnek veri
 * katmanı uygun case sayısını denetler ve SABİT küçük bir örnek döner (case içeriğinden üretmez).
 */
function gherkinOrnegi(rid: string, q: URLSearchParams): string {
  izinGerekli("case.read");
  const g = bul(veri.gereksinimler, rid, "Gereksinim");
  const yalnizYayinlanan = q.get("yalniz_yayinlanan") === "1";
  const uygun = veri.caseler.filter(
    (c) =>
      c.requirement_id === rid &&
      (yalnizYayinlanan ? c.durum === "published" : c.durum === "approved" || c.durum === "published") &&
      (c.readiness ?? c.icerik.readiness ?? "ready") === "ready",
  );
  if (!uygun.length) {
    throw new ApiError(404, "Gherkin'e aktarılacak case yok: yalnız onaylı (ya da yayınlanmış) ve hazır olan güncel case'ler dahil edilir.");
  }
  return GHERKIN_ORNEGI(g.jira_key ?? g.id, g.baslik, uygun.length);
}

const GHERKIN_ORNEGI = (anahtar: string, baslik: string, n: number) =>
  [
    "# language: tr",
    "# Örnek veri: dönüşüm çekirdekte yapılır; bu sabit bir örnektir.",
    `# ${n} case`,
    `Özellik: ${anahtar} — ${baslik}`,
    "",
    "  @AC1 @EP @P1 @pozitif @tp-ornek",
    "  Senaryo: Geçerli bilgilerle giriş",
    "    Diyelim ki bayi1 kullanıcısı tanımlı",
    "    Eğer ki giriş sayfasını açarsa",
    "    O zaman giriş formu görüntülenir",
    "",
  ].join("\n");

const acAnahtari = (r: string) => r.replace(/\s/g, "").toUpperCase();

/** core `GET /requirements/{id}/case-metrics` ile aynı alanlar (mock son karara göre sayar). */
function caseMetrikleri(rid: string): CaseMetrikleri {
  girisGerekli();
  const g = bul(veri.gereksinimler, rid, "Gereksinim");
  // core coverage_gaps: güncel (superseded/ret olmayan) case'lerin hiçbirinin atıf yapmadığı AC'ler.
  const atiflar = new Set(
    veri.caseler
      .filter((c) => c.requirement_id === rid && c.durum !== "superseded" && c.durum !== "rejected")
      .flatMap((c) => c.icerik.acceptance_criteria_refs.map(acAnahtari)),
  );
  const kapsanmayan = g.kabul_kriterleri.map((a) => a.ref).filter((r) => !atiflar.has(acAnahtari(r)));
  const cs = veri.caseler.filter((c) => c.requirement_id === rid && c.ai_generated && c.durum !== "superseded");
  // Ölçümler Test Uzmanı kararını sayar (ANALIZ 012 §5); eski kayıtlarda Analist `approve` kabul sayılır.
  const ilkKarar = (c: TestCase) => c.testci_karari ?? (c.karar === "send_back" ? null : c.karar);
  const kararli = cs.filter((c) => ilkKarar(c) !== null);
  const kabul = kararli.filter((c) => {
    const kr = ilkKarar(c);
    return kr === "accept" || kr === "approve" || (kr === "edit" && (c.kucuk_duzeltme ?? (c.duzeltme_olcusu ?? 1) <= 0.15));
  }).length;
  const sureler = cs.map((c) => c.review_sure_ms).filter((x): x is number => x !== null);
  const say = (anahtar: (c: TestCase) => string | null) =>
    kararli.reduce<Record<string, number>>((a, c) => {
      const k = anahtar(c);
      if (k) a[k] = (a[k] ?? 0) + 1;
      return a;
    }, {});
  return {
    requirement_id: rid,
    uretilen: cs.length,
    karar_verilen: kararli.length,
    bekleyen: cs.length - kararli.length,
    kabul,
    kabul_orani: cs.length ? kabul / cs.length : null,
    kabul_hedefi: 0.7,
    ilk_kararlar: say(ilkKarar),
    ret_nedenleri: say((c) => c.ret_nedeni),
    ai_sure_ms: cs.reduce((a, c) => a + c.ai_sure_ms, 0),
    review_sure_ms: sureler.reduce((a, x) => a + x, 0),
    ort_review_sure_ms: sureler.length ? Math.round(sureler.reduce((a, x) => a + x, 0) / sureler.length) : null,
    maliyet_usd: cs.reduce((a, c) => a + c.maliyet_usd, 0),
    // Örnek veride her case üretimi golden kayıttan: yalnızca replay/replay_miss (asla live).
    ai_cagri_modlari: cs.reduce<Record<string, number>>((a, c) => {
      if (c.mode) a[c.mode] = (a[c.mode] ?? 0) + 1;
      return a;
    }, {}),
    kapsanmayan_ac: kapsanmayan,
    // v3 (011 §4.9): case-summary ile aynı hesap.
    ...(() => {
      const o = caseKapsamOzeti(g, veri.caseler, veri.caseUretimleri?.[rid]);
      return { teknik_dagilimi: o.teknik_dagilimi, readiness_dagilimi: o.readiness_dagilimi, kapsam_oranlari: o.oranlar };
    })(),
    // core ile aynı: story ölçümü → (mock'ta varsayılan yok) → ölçülmedi; kaynak her zaman bildirilir.
    ...(() => {
      const b = manuelBaz(rid);
      return {
        manuel_baz_ms: b.deger_s === null ? null : b.deger_s * 1000,
        manuel_baz_kaynagi: b.kaynak === "olculmedi" ? null : b.kaynak,
        manuel_baz: b,
      };
    })(),
  };
}

function yayinOnizleme(q: URLSearchParams): YayinOnizleme {
  // core: önizleme `publish.preview` (salt okunur); yayın `case.publish`.
  izinGerekli("publish.preview");
  const rid = q.get("requirement_id");
  if (!rid) throw new ApiError(422, "requirement_id zorunlu.");
  const g = bul(veri.gereksinimler, rid, "Gereksinim");
  const caseler = veri.caseler.filter((c) => c.requirement_id === rid && c.durum !== "rejected");
  return {
    requirement_id: rid,
    hedef: "jira",
    proje: "TPD",
    jira_browse_url: "http://127.0.0.1:8090",
    // core ile aynı: story'siz (serbest metin) gereksinimin Test issue'ı bağlanamaz; yayın engellenir.
    uyarilar: g.jira_key ? [] : ["Serbest metin gereksinimin Jira story'si yok; Test issue story'ye bağlanamaz; yayın engellenir."],
    kalemler: caseler.map((c) => ({
      case_id: c.id,
      title: c.icerik.title,
      issue_type: "Test",
      summary: `[${g.jira_key ?? "FT"}] ${c.icerik.title}`,
      // core `case_labels`: köken etiketi kanala göre (elle case → `tp-mod-manuel`, mod etiketiyle aynı ad).
      labels: c.kanal === "manuel" ? ["tp-mod-manuel", `tp-${c.id}`] : ["AI-generated", `tp-${c.id}`],
      link: { type: "is tested by", story_key: g.jira_key },
      adim_sayisi: c.icerik.steps.length,
      // core engel sırası (011 §4.7): onaylı → hash → hazır olma → story bağı.
      islem:
        c.durum === "published"
          ? "skip_existing"
          : c.durum !== "approved"
            ? "blocked_not_approved"
            : c.onaylanan_hash !== c.icerik_hash
              ? "blocked_hash_mismatch"
              : caseHazirlik(c) !== "ready"
                ? "blocked_not_ready"
                : denetimKapisi(c)
                  ? "blocked_gate"
                  : !g.jira_key
                    ? "blocked_no_story"
                    : "create",
      external_key: c.jira_test_key,
      neden:
        c.durum === "approved" && c.onaylanan_hash === c.icerik_hash && caseHazirlik(c) !== "ready"
          ? `Case hazır değil (${CASE_HAZIRLIK[caseHazirlik(c)].etiket.toLocaleLowerCase("tr-TR")}); yalnız hazır case yayınlanır.`
          : c.durum === "approved" && c.onaylanan_hash === c.icerik_hash
            ? denetimKapisi(c)
            : null,
    })),
  };
}

function yayinla(govde: unknown): YayinSonucu {
  izinGerekli("case.publish");
  const ids = ((govde ?? {}) as { case_ids?: string[] }).case_ids ?? [];
  if (!Array.isArray(ids) || ids.length === 0) throw new ApiError(422, "En az bir case seçilmeli.");
  const sonuclar = ids.map((id) => {
    const c = veri.caseler.find((x) => x.id === id);
    if (!c) return { case_id: id, durum: "failed" as const, external_key: null, hata: "Case bulunamadı" };
    if (c.durum === "published") return { case_id: id, durum: "exists" as const, external_key: c.jira_test_key, hata: null };
    if (c.durum !== "approved") return { case_id: id, durum: "failed" as const, external_key: null, hata: "Onaylı değil" };
    if (c.onaylanan_hash !== c.icerik_hash) {
      return { case_id: id, durum: "failed" as const, external_key: null, hata: "İçerik onaydan sonra değişmiş" };
    }
    if (caseHazirlik(c) !== "ready") return { case_id: id, durum: "failed" as const, external_key: null, hata: "Case hazır değil" };
    const kapi = denetimKapisi(c);
    if (kapi) return { case_id: id, durum: "failed" as const, external_key: null, hata: kapi };
    if (!veri.gereksinimler.find((r) => r.id === c.requirement_id)?.jira_key) {
      return { case_id: id, durum: "failed" as const, external_key: null, hata: "Serbest metin gereksinimin Jira story'si yok; Test issue story'ye bağlanamaz" };
    }
    gecir("test_case", c, "published");
    c.jira_test_key = yeniJiraAnahtari();
    mockOlayYayinla({ type: "publish.progress", id: c.id, data: { case_id: c.id, external_key: c.jira_test_key } });
    return { case_id: id, durum: "created" as const, external_key: c.jira_test_key, url: `http://127.0.0.1:8090/browse/${c.jira_test_key}`, hata: null };
  });
  const olusan = sonuclar.filter((s) => s.durum === "created");
  for (const r of veri.gereksinimler) {
    // core: cases_ready → done (case'ler yayınlandı; akış koda geçer).
    if (r.durum === "cases_ready" && veri.caseler.some((c) => c.requirement_id === r.id && c.durum === "published")) {
      gecir("requirement", r, "done");
    }
    sayaclariGuncelle(r);
  }
  denetimEkle("publish", "jira", `${olusan.length} Test issue: ${olusan.map((s) => s.external_key).join(", ") || "—"}`);
  kaydet();
  mockOlayYayinla({
    type: "publish.completed",
    data: { olusan: olusan.length, basarisiz: sonuclar.filter((s) => s.durum === "failed").length },
  });
  return { hedef: "jira", sonuclar };
}

/**
 * Örnek veride golden'ı olan case'ler (TPD-1): ajan adımları, eşleme kaynağı, şablon çıktısı ve
 * yerel kontrolün sonucu. C3 (6 adet sınır) bugünkü koda karşı assertion'da kırmızıdır → defect adayı.
 */
const KOD_GOLDEN: Record<string, { adimlar: () => AjanAdimi[]; kaynak: Record<string, string>; kod: string; defect: boolean }> = {
  "case-1-2": { adimlar: kampanyaAdimlari, kaynak: C2_KAYNAK_METINLERI, kod: KAMPANYA_TEST_KODU, defect: false },
  "case-1-3": {
    adimlar: sinirAdimlari,
    kaynak: { "6": "Sepet sayacı 6 olur", "0,00 TL": "indirim 0,00 TL", "150,00 TL": "toplam 150,00 TL" },
    kod: SINIR_TEST_KODU,
    defect: true,
  },
  "case-1-4": { adimlar: minSiparisAdimlari, kaynak: MIN_SIPARIS_KAYNAK, kod: MIN_SIPARIS_TEST_KODU, defect: false },
};

/**
 * core `dil_cakismasi` (K-T4): tam hat isteğinde aynı case+platformun başka dilde merge edilmiş testi
 * varsa Türkçe neden. `uzun-gecmis` senaryosunda liste dışındaki eski kayıtlar da sayılır.
 */
function mockDilCakismasi(caseId: string, platform: Platform, dil: Dil): string | null {
  if (mockDogrulanmamis(platform, dil)) return null;
  const merged = [
    ...veri.scriptler.filter((s) => s.durum === "merged" && s.case_ids.includes(caseId) && (s.platform ?? "web") === platform).map((s) => s.dil ?? "ts"),
    ...(mockSenaryosu("uzun-gecmis") ? LISTE_DISI_MERGED.filter((x) => x.case_id === caseId && x.platform === platform).map((x) => x.dil) : []),
  ];
  const onceki = merged.find((d) => d !== dil);
  if (!onceki) return null;
  const yer = platform === "web" ? "web testi" : `${platform} testi`;
  // core `dil_cakismasi` iletisinin birebir kopyası (MİM-D1).
  return `Bu case'in ${yer} ${DIL_ETIKETI[onceki]} ile merge edildi; dil değiştirmek için önce mevcut testi kaldırın: mevcut test dosyasını silen bir PR'ı merge edin, sonra yeniden üretin`;
}

/** Aynı dilde merge edilmiş (liste dışı) kayıt: core `merge_edildi` (yeniden üretilmez). */
function mockMergeEdilmis(caseId: string, platform: Platform, dil: Dil): boolean {
  return mockSenaryosu("uzun-gecmis") && LISTE_DISI_MERGED.some((x) => x.case_id === caseId && x.platform === platform && x.dil === dil);
}

/** core `start_generation` K-T12: çakışan case sayısı ve ileti eki (birebir core metni). */
function cakismaSayisi(sonuclar: UretimSonucu[]): number {
  return sonuclar.filter((x) => x.durum === "cakisma").length;
}

function cakismaEki(sonuclar: UretimSonucu[]): string {
  const n = cakismaSayisi(sonuclar);
  return n
    ? ` ${n} case başka dilde merge edilmiş testi olduğu için üretilmedi (mevcut test dosyasını silen bir PR'ı merge edin, sonra yeniden üretin).`
    : "";
}

/** core `_hedef_eki`: varsayılan hedefte (web + ts) yalnız nokta; yoksa platform ve/veya dil. */
function hedefEki(platform: Platform, dil: Dil): string {
  const parcalar: string[] = platform === "web" ? [] : [platform];
  if (dil !== varsayilanDil(platform)) parcalar.push(DIL_ETIKETI[dil]);
  let ek = parcalar.length ? ` (${parcalar.join(", ")}).` : ".";
  if (mockDogrulanmamis(platform, dil)) ek += " Doğrulanmamış dil: kod üretilir ama derlenmez/koşulmaz, PR açılmaz.";
  return ek;
}

function kodUret(govde: unknown): KodUretYaniti {
  izinGerekli("code.generate");
  const g = (govde ?? {}) as { case_ids?: string[]; platform?: unknown; dil?: unknown };
  const ids = g.case_ids ?? [];
  if (!Array.isArray(ids) || ids.length === 0) throw new ApiError(422, "En az bir case seçilmeli.");
  // 009 §2.9: platform yoksa web; bilinmeyen değer 422 (core ile aynı).
  const platform: Platform | null = g.platform === undefined || g.platform === null ? "web" : platformUyarla(g.platform);
  if (!platform) throw new ApiError(422, `platform yalnızca ${PLATFORMLAR.join(", ")} olabilir.`);
  // 011 §2.3: `dil` yoksa repodan algılanan (dil_kaynagi=algilandi); varsa elle seçilmiş (secildi).
  // Geçersiz değer ya da geçersiz (platform, dil) çifti 422 (core ile aynı, Türkçe ileti).
  const dilVar = g.dil !== undefined && g.dil !== null;
  const dil: Dil | null = dilVar ? dilUyarla(g.dil) : algilananDil(platform);
  if (!dil) throw new ApiError(422, `dil yalnızca ${DILLER.join(", ")} olabilir.`);
  const eski = mockSenaryosu("eski-dogrulanmamis");
  const gecerli = eski ? (platform === "web" ? !["kotlin", "swift"].includes(dil) : dil === "java") : gecerliCift(platform, dil);
  if (!gecerli) {
    const diller = eski ? (platform === "web" ? ["ts", "java", "csharp", "python"] : ["java"]) : gecerliDiller(platform);
    throw new ApiError(422, `${PLATFORM_ETIKETI[platform]} platformunda yalnız ${diller.map((d) => DIL_ETIKETI[d as Dil]).join(", ")} üretilebilir.`);
  }
  // 014 dil kapısı (TP `rules/diller.yaml`): değerlendirmeden geçmemiş çift 422 (env'de açık olsa bile).
  if (!eski && mockDilDurumu(dil, mockSenaryosu("diller-acik")) === "yakinda") {
    throw new ApiError(422, `${DIL_ETIKETI[dil]} (${PLATFORM_ETIKETI[platform]}) henüz kullanılamıyor: ${YAKINDA_NEDENI}.`);
  }
  // Örnek arka uç 014'ün yeni hatlarında (Python/C# tam, Kotlin/Swift müşteri CI) üretim akışını taklit etmez;
  // müşteri CI ekranı örnek script'lerle denetlenir (scr-kt-1, scr-sw-1).
  if (!eski && dil !== "ts" && dil !== "java") {
    throw new ApiError(422, `Örnek arka uç ${DIL_ETIKETI[dil]} ile kod üretmez; müşteri CI örneği için örnek script'lere bakın.`);
  }
  const dilKaynagi = dilVar ? ("secildi" as const) : ("algilandi" as const);
  const dogrulanmamis = mockDogrulanmamis(platform, dil);
  const javaWeb = platform === "web" && dil === "java";
  const app = platform !== "web";
  const caseler = ids.map((id) => bul(veri.caseler, id, "Case"));
  const onaysiz = caseler.filter((c) => c.durum !== "approved" && c.durum !== "published");
  if (onaysiz.length) throw new ApiError(409, "Yalnızca onaylı case'ler için kod üretilebilir.");
  // core `start_generation` `sonuclar[]` (K-T12): case başına durum; çakışan/atlanan case'e dokunulmaz.
  const sonuclar: UretimSonucu[] = [];
  const baslayan: typeof caseler = [];
  for (const c of caseler) {
    const cakisma = mockDilCakismasi(c.id, platform, dil);
    if (cakisma) sonuclar.push({ case_id: c.id, durum: "cakisma", neden: cakisma, script_id: null });
    else if (mockMergeEdilmis(c.id, platform, dil))
      sonuclar.push({ case_id: c.id, durum: "merge_edildi", neden: "bu onaylı içerik için bu platformda PR zaten var", script_id: null });
    else baslayan.push(c);
  }
  if (baslayan.length === 0) {
    const hatali = sonuclar.filter((x) => x.durum === "cakisma");
    if (hatali.length === sonuclar.length) {
      throw new ApiError(
        409,
        hatali.length === 1 ? hatali[0].neden! : `Kod üretimi başlatılamadı: ${hatali.map((x) => `${x.case_id.slice(0, 8)}: ${x.neden}`).join("; ")}`,
        { kod: "dil_cakismasi" },
      );
    }
    return { job_id: null, durum: "none", mesaj: "Yeni üretim gerekmiyor (süren iş ya da açık PR var)." + cakismaEki(sonuclar), cakisma_sayisi: cakismaSayisi(sonuclar), sonuclar };
  }
  for (const c of baslayan) {
    // 011 §2.2: etkin anahtar (case, platform); doğrulanmamış script başka dilde yeniden üretilince kapanır.
    for (const eski of veri.scriptler) {
      if (eski.durum === "unverified" && eski.case_ids.includes(c.id) && (eski.platform ?? "web") === platform) gecir("script", eski, "closed");
    }
    const id = yeniId("scr");
    const kisa = sha256Hex(c.id).slice(0, 8);
    // Uygulama dalı web dalıyla önek çakışmaz: tp/case-<platform>-<uuid> (aynı case'in platformları ayrı PR).
    const branch = app ? `tp/case-${platform}-${kisa}` : `tp/case-${kisa}`;
    const golden = KOD_GOLDEN[c.id];
    const java = app ? javaDosyaYolu(platform, c.jira_key ?? "SERBEST", c.sira_no, kisa) : null;
    // Web'de TypeScript dışı dilin dosya yolu/kodu ajan adımlarından (eşleme) şablonla üretilir.
    const webDilCiktisi = (adimlar: AjanAdimi[]) => {
      const g = { story: c.jira_key, siraNo: c.sira_no, kisa, caseId: c.id, baslik: c.icerik.title, adimlar, caseAdimlari: c.icerik.steps, testKey: c.jira_test_key };
      return javaWeb ? javaWebCiktisi(g) : dil === "python" ? pythonCiktisi(g) : dil === "csharp" ? csharpCiktisi(g) : null;
    };
    const onizleme = webDilCiktisi([]);
    const s: ScriptDetay = {
      id,
      case_ids: [c.id],
      requirement_key: c.jira_key,
      baslik: c.icerik.title,
      dosya_yolu: java ? java.yol : (onizleme?.dosya_yolu ?? `demo-app/e2e/tests/${(c.jira_key ?? "ft").toLowerCase()}/c${c.sira_no}.spec.ts`),
      // Doğrulanmamış dil forge'a commit edilmez: dal yok.
      branch: dogrulanmamis ? "" : branch,
      platform,
      dil,
      dil_kaynagi: dilKaynagi,
      dogrulanmamis: false,
      durum: "pending",
      pr: null,
      pass_at_1: null,
      zayif_test: false,
      break_verify: {
        durum: "not_started",
        asamalar: (["baseline", "broken", "restored"] as const).map((ad) => ({ ad, sonuc: "pending", run_id: null, zaman: null })),
      },
      yerel_sinif: null,
      // Golden kaydı olmayan case'te replay ıskalar: sessiz geçmez, REPLAY-MISS olarak işaretlenir (§8.8).
      mode: golden ? "replay" : "replay_miss",
      olusturma: simdi(),
      hata: null,
      kod: null,
      adimlar: [],
      eslemeler: [],
      yerel_kontrol: null,
      merge_engelleri: null,
      uyarilar: [],
      engel: null,
    };
    veri.scriptler.unshift(s);
    sonuclar.push({ case_id: c.id, durum: "basladi", neden: null, script_id: id });
    if (!golden) {
      arkaPlan([
        () => {
          gecir("script", s, "failed");
          s.hata =
            "REPLAY-MISS: bu case için kayıtlı doğrulama/eşleme çıktısı yok; kod üretilmedi, PR açılmadı. Canlı model (ANTHROPIC_API_KEY) gerekir.";
          denetimEkle("code.generate", s.id, "REPLAY-MISS: kod üretilmedi", "core-worker");
          mockOlayYayinla({ type: "ci.status", id: s.id, data: { durum: "failed" } });
        },
      ]);
      continue;
    }
    // Web + Java eşlemesi Java page object adlarıyla saklanır (core `java_eslemesi`: `goto` → `goTo`).
    const adimlar = platform !== "web" ? uygulamayaCevir(golden.adimlar(), platform) : javaWeb ? javaAdimlari(golden.adimlar()) : golden.adimlar();
    let kontrolKosusu: KosuDetay | null = null;
    arkaPlan([
      ...adimlar.map((a) => () => {
        if (s.durum !== "verifying") gecir("script", s, "verifying");
        const yeniAdim = { ...a, zaman: simdi() };
        s.adimlar.push(yeniAdim);
        mockOlayYayinla({ type: "agent.step", id: s.id, data: { ...yeniAdim, platform } });
      }),
      () => {
        if (dogrulanmamis) {
          // 011 §2.7: doğrulanmamış dil — render sonrası kaynak saklanır; commit, yerel kontrol ve PR yok.
          s.eslemeler = eslemeler(adimlar, golden.kaynak);
          const cikti = webDilCiktisi(adimlar)!;
          s.kod = cikti.kod;
          s.dosya_yolu = cikti.dosya_yolu;
          s.dogrulanmamis = true;
          gecir("script", s, "unverified");
          denetimEkle("code.render", s.id, `${DIL_ETIKETI[dil]} kaynağı üretildi (doğrulanmamış: derlenmedi, koşulmadı, PR yok)`, "core-worker");
          mockOlayYayinla({ type: "script.updated", id: s.id, data: { durum: "unverified", dil } });
          return;
        }
        // Deterministik kontroller geçti: eşleme kaydı + şablondan kod; yerel kontrol başlar.
        gecir("script", s, "checking");
        s.eslemeler = eslemeler(adimlar, golden.kaynak);
        s.kod = java ? javaTestKodu(platform as Exclude<Platform, "web">, java.sinif, c.icerik.title, adimlar) : javaWeb ? webDilCiktisi(adimlar)!.kod : golden.kod;
        kontrolKosusu = kosuOlustur("local_check", "local", false, null);
        kontrolKosusu.script_id = s.id;
        kontrolKosusu.platform = platform;
        kontrolKosusu.durum = "running";
        s.yerel_kontrol = { ...(javaWeb ? javaYerelGecti(kontrolKosusu.id)! : yerelGecti(kontrolKosusu.id)), sonuc: null, sinif: null };
        mockOlayYayinla({ type: "ci.status", id: s.id, data: { durum: "checking" } });
      },
      () => {
        // Doğrulanmamış dilde yerel kontrol ve PR adımı yoktur (önceki adımda unverified'a geçti).
        if (dogrulanmamis) return;
        const k = kontrolKosusu;
        if (k) kosuBitir(k, !golden.defect, `${c.jira_key ?? "FT"} C${c.sira_no} · ${c.icerik.title}`, golden.defect ? "Beklenen: \"0\" · Gerçekleşen: \"1\" (bedava adet)" : undefined);
        if (golden.defect) {
          s.pass_at_1 = false;
          s.yerel_sinif = "defect_adayi";
          s.yerel_kontrol = {
            ...(javaWeb ? javaYerelGecti(k?.id ?? "")! : yerelGecti(k?.id ?? "")),
            sonuc: "failed",
            sinif: "defect_adayi",
            gecen: 0,
            aciklama:
              "Assertion hatası: uygulama onaylı case'in beklenen değerini vermiyor (3/3 tekrarda aynı). Otomatik düzeltme yapılmaz; insan incelemesine gider.",
            basarisiz: [
              { test_adi: c.icerik.title, hata_mesaji: "toHaveText(\"0\") · bedava adet", beklenen: "bedava adet 0 · indirim 0,00 TL", gerceklesen: "bedava adet 1 · indirim 25,00 TL", adim: "S4", tekrar: 3 },
            ],
          };
          s.engel = { tur: "defect_candidate", neden: "Yerel kontrolde assertion kırmızı: defect adayı (onarım yok)." };
          gecir("script", s, "blocked");
          denetimEkle("code.local_check", s.id, "Assertion kırmızı: defect adayı, insana düştü (PR açılmadı)", "core-worker");
          mockOlayYayinla({ type: "ci.status", id: s.id, data: { durum: "blocked" } });
          return;
        }
        s.yerel_kontrol = javaWeb ? javaYerelGecti(k?.id ?? "") : yerelGecti(k?.id ?? "");
        s.yerel_sinif = "gecti";
        const prNo = yeniPrNo();
        gecir("script", s, "pr_open");
        s.pass_at_1 = true;
        s.pr = {
          number: prNo,
          url: null,
          baslik: app
            ? `[${c.jira_key ?? "SERBEST"}-C${c.sira_no} · ${platform}] ${c.icerik.title} [AI-generated]`
            : `test(${c.jira_key ?? "FT"}): ${c.icerik.title}${javaWeb ? " [Java]" : ""} [AI-generated]`,
          branch,
          durum: "open",
          ci: "passed",
          icerik_hash: "", // hashleriTazele: dosya + kod
          head_sha: "",
          // 009 §2.7: uygulama PR'ında platformun zorunlu check'i `local-ci-<platform>`.
          checks: [
            app
              ? { ad: `local-ci-${platform}`, durum: "passed", zorunlu: true, url: null, aciklama: "javac ✓ · AST koruması ✓ · Appium 3/3 (cihazda)" }
              : // 011 K-T1: web + TS `local-ci`, web + Java `local-ci-web-java`; açıklama dilin adımlarıyla.
                { ad: javaWeb ? "local-ci-web-java" : "local-ci", durum: "passed", zorunlu: true, url: null, aciklama: javaWeb ? JAVA_KONTROL_ACIKLAMASI : "tsc ✓ · eslint ✓ · AST koruması ✓ · Playwright 3/3" },
          ],
          forge: "local",
        };
        denetimEkle("pr.open", `PR #${prNo}`, branch, "core-worker");
        mockOlayYayinla({ type: "pr.opened", id: s.id, data: { number: prNo, platform } });
      },
    ]);
  }
  // Denetim yüküne dil eklenir (§2.3); varsayılan (web+ts, uygulama+java) ileti bugünküyle aynı kalır.
  const dilEki = dilVar || javaWeb || dogrulanmamis ? ` · ${DIL_ETIKETI[dil]}${dogrulanmamis ? ", doğrulanmamış" : ""}` : "";
  denetimEkle("code.generate", ids.join(","), app ? `CasesToCode başlatıldı (${platform}${dilEki})` : `CasesToCode başlatıldı${dilEki ? ` (${dilEki.slice(3)})` : ""}`);
  kaydet();
  // Sonuçlar istek sırasıyla (core gibi).
  sonuclar.sort((a, b) => ids.indexOf(a.case_id) - ids.indexOf(b.case_id));
  return {
    ...is("started", `${baslayan.length} case için kod üretimi başlatıldı${hedefEki(platform, dil)}${cakismaEki(sonuclar)}`),
    cakisma_sayisi: cakismaSayisi(sonuclar),
    sonuclar,
  };
}

function ozetKosu(k: KosuDetay): Kosu {
  const { sonuclar: _s, ...ozet } = k;
  void _s;
  // UX IA-15: core `basarisiz_ozet` (ilk 3 başarısız test; ada göre sıralı).
  const basarisiz_ozet = (k.sonuclar ?? [])
    .filter((t) => t.durum === "failed")
    .sort((a, b) => a.test_adi.localeCompare(b.test_adi))
    .slice(0, 3)
    .map((t) => ({ test_adi: t.test_adi, case_ref: null, failure_id: t.failure_id ?? null, sinif: t.triage_sinifi ?? null }));
  return { ...ozet, basarisiz_ozet };
}

/** core `ci/api.ARTEFAKT_ALANLARI`: `run.artifacts` olmayan rolde null'lanan ham artefakt alanları. */
const ARTEFAKT_ALANLARI = ["allure_url", "allure_sonuclari_url", "rapor_url", "junit_url", "log_url", "sauce_url", "artefakt_kok"] as const;

/** core `ci/api.maskele`: rol `run.artifacts` taşımıyorsa artefakt bağlantıları null, ekler boş, `maskeli: true`. */
function kosuMaskele<T extends Kosu>(k: T, kullanici: Kullanici): T {
  if (rolIzinleri(kullanici.rol).includes("run.artifacts")) return k;
  const out: Record<string, unknown> = { ...(k as unknown as Record<string, unknown>), ...Object.fromEntries(ARTEFAKT_ALANLARI.map((a) => [a, null])), maskeli: true };
  if (Array.isArray(out.sonuclar)) out.sonuclar = (out.sonuclar as Record<string, unknown>[]).map((r) => ({ ...r, ekler: [] }));
  return out as unknown as T;
}

function kosuOlustur(tetik: Kosu["tetik"], kaynak: Kosu["kaynak"], break_campaign: boolean, pr_no: number | null): KosuDetay {
  const k: KosuDetay = {
    id: yeniId("run"),
    tetik,
    kaynak,
    commit: sha256Hex(String(veri.sayac)).slice(0, 7),
    pr_no,
    durum: "queued",
    baslangic: simdi(),
    sure_ms: null,
    toplam: 0,
    gecen: 0,
    basarisiz: 0,
    flaky: 0,
    atlanan: 0,
    allure_url: null,
    rapor_url: null,
    sauce_url: null,
    ci_url: null,
    break_campaign,
    script_id: null,
    saglik_hatasi: null,
    log_url: null,
    hata: null,
    uyarilar: [],
    sonuclar: [],
    // Örnek verideki CI tetikleri web paketini koşar; uygulama kontrol koşusu çağıranda platformu alır.
    platform: "web",
  };
  veri.kosular.unshift(k);
  return k;
}

function kosuBitir(k: KosuDetay, gecti: boolean, testAdi: string, hata?: string): void {
  k.durum = gecti ? "passed" : "failed";
  k.sure_ms = 48000 + Math.round(Math.random() * 20000);
  k.sonuclar = [
    {
      id: `${k.id}-1`,
      test_adi: testAdi,
      durum: gecti ? "passed" : "failed",
      sure_ms: 6000,
      retry: 0,
      hata_mesaji: gecti ? null : (hata ?? "Beklenen: \"25,00 TL\" · Gerçekleşen: \"0,00 TL\" (BREAK_CAMPAIGN=1)"),
      failure_id: null,
      case_id: null,
    },
  ];
  k.toplam = 1;
  k.gecen = gecti ? 1 : 0;
  k.basarisiz = gecti ? 0 : 1;
  mockOlayYayinla({ type: "ci.status", id: k.id, data: { durum: k.durum } });
}

function kirarakDogrula(id: string): IsYaniti {
  izinGerekli("code.break_verify");
  canliOrtamEngeli("kırarak doğrulama");
  const s = bul(veri.scriptler, id, "Script");
  if (!s.pr || s.pr.durum !== "open") throw new ApiError(409, "Kırarak doğrulama için açık PR gerekir.");
  if (s.break_verify.durum === "running") throw new ApiError(409, "Kırarak doğrulama zaten sürüyor.");
  const bv = s.break_verify;
  bv.durum = "running";
  bv.asamalar = (["baseline", "broken", "restored"] as const).map((ad) => ({ ad, sonuc: "pending", run_id: null, zaman: null }));
  denetimEkle("script.break_verify", s.id, "BREAK_CAMPAIGN ile doğrulama başlatıldı");
  kaydet();
  const asama = (i: number, kir: boolean) => [
    () => {
      const k = kosuOlustur("break_verify", "local", kir, s.pr?.number ?? null);
      k.script_id = s.id;
      k.platform = s.platform ?? "web";
      k.durum = "running";
      bv.asamalar[i] = { ...bv.asamalar[i], sonuc: "running", run_id: k.id, zaman: simdi() };
      mockOlayYayinla({ type: "ci.status", id: s.id, data: { asama: bv.asamalar[i].ad, sonuc: "running" } });
    },
    () => {
      const k = veri.kosular.find((x) => x.id === bv.asamalar[i].run_id);
      if (k) kosuBitir(k, !kir, s.baslik);
      bv.asamalar[i] = { ...bv.asamalar[i], sonuc: kir ? "failed" : "passed", zaman: simdi() };
      mockOlayYayinla({ type: "ci.status", id: s.id, data: { asama: bv.asamalar[i].ad, sonuc: bv.asamalar[i].sonuc } });
    },
  ];
  arkaPlan([
    ...asama(0, false),
    ...asama(1, true),
    ...asama(2, false),
    () => {
      bv.durum = "passed";
      // Durum pr_open kalır (core); "merge'e hazır" PR + CI + kırma sonucundan türetilir.
      s.zayif_test = false;
      denetimEkle("script.break_verify", s.id, "yeşil → kırmızı → yeşil: test hata yakalıyor", "core-worker");
      mockOlayYayinla({ type: "ci.status", id: s.id, data: { break_verify: "passed" } });
    },
  ]);
  return is("started", "Kırarak doğrulama başladı.");
}

/** Merge gövdesi: incelenen içerik hash'i ve head sha (core ForgePort.merge_pr expected_head_sha). */
function mergeBagi(govde: unknown, pr: PullRequest): void {
  hashGerekli(govde, pr.icerik_hash);
  const head = (govde as { head_sha?: unknown } | null | undefined)?.head_sha;
  if (typeof head !== "string" || !head) throw new ApiError(422, "Merge, incelenen head sha'yı (head_sha) taşımalı.");
  if (head !== pr.head_sha) throw new ApiError(409, "PR head sha'sı siz incelediğinizden beri değişmiş; yenileyip tekrar inceleyin.");
}

/**
 * Platform başına depo: PR numarası yalnız depo içinde tekil (core PK `(project_id, depo, number)`).
 * `?depo=` yok/boş = varsayılan depo (`pr.depo` yok ya da `''`).
 */
function prDeposu(q: URLSearchParams | undefined): string {
  return (q?.get("depo") ?? "").trim();
}
function prEsit(pr: PullRequest | null | undefined, no: number, depo: string): boolean {
  return !!pr && pr.number === no && (pr.depo ?? "").trim() === depo;
}

function prBirlestir(no: number, govde: unknown, depo = "") {
  izinGerekli("code.merge");
  const s = veri.scriptler.find((x) => prEsit(x.pr, no, depo));
  const h = veri.hatalar.find((x) => x.oneri?.tur === "locator_fix" && prEsit(x.oneri.pr, no, depo));
  if (s?.pr) {
    mergeBagi(govde, s.pr);
    if (s.pr.durum !== "open") throw new ApiError(409, "PR açık değil.");
    // core request_merge ile aynı kapı: zayıf test / kırma yapılmadı kapı değil (insan kabulüyle
    // merge, not denetime yazılır); yalnızca sürmekte olan kırarak doğrulama ve zorunlu check engeller.
    if (s.break_verify.durum === "running") throw new ApiError(409, "Kırarak doğrulama sürüyor; bitince merge edin");
    if (s.pr.ci !== "passed") throw new ApiError(409, "Zorunlu kontrol 'local-ci' yeşil değil.");
    if (!yolGecerli("script", s.durum, ["merged"])) throw new ApiError(409, GECIS_YOK);
    const not = (govde as { onay_notu?: unknown } | null | undefined)?.onay_notu;
    s.pr.durum = "merged";
    s.pr.merge_sha = `m${s.pr.head_sha.slice(0, 6)}`;
    s.pr.merge_eden = oturum()?.kullanici_adi ?? null;
    s.pr.merge_zamani = simdi();
    gecir("script", s, "merged");
    denetimEkle(
      "pr.merge",
      `PR #${no}`,
      `İnsan onaylı merge (LocalForge) · head ${s.pr.head_sha.slice(0, 7)}${typeof not === "string" && not ? ` · ${not.slice(0, 200)}` : ""}`,
    );
    kaydet();
    return cikti(s.pr);
  }
  if (h && h.oneri?.tur === "locator_fix" && h.oneri.pr) {
    mergeBagi(govde, h.oneri.pr);
    if (h.oneri.pr.durum !== "open") throw new ApiError(409, "PR açık değil.");
    h.oneri.pr.durum = "merged";
    h.oneri.durum = "merged";
    denetimEkle("pr.merge", `PR #${no}`, "Locator onarımı birleştirildi");
    kaydet();
    return cikti(h.oneri.pr);
  }
  throw new ApiError(404, `PR bulunamadı: #${no}`);
}

const RET_NEDENLERI = new Set(["hallucinated_step", "missing_ac", "wrong_test_data", "out_of_scope", "duplicate", "wrong_element"]);

/** core POST /prs/{n}/review: değişiklik iste / reddet → script kapanır, PR kapatılır. */
function prReview(no: number, govde: unknown, depo = "") {
  izinGerekli("code.review");
  const s = veri.scriptler.find((x) => prEsit(x.pr, no, depo));
  if (!s?.pr) throw new ApiError(404, `PR bulunamadı: #${no}`);
  const g = (govde ?? {}) as { karar?: unknown; ret_nedeni?: unknown; not?: unknown };
  if (g.karar !== "degisiklik_iste" && g.karar !== "reddet") throw new ApiError(422, "karar degisiklik_iste veya reddet olmalı.");
  if (typeof g.ret_nedeni !== "string" || !RET_NEDENLERI.has(g.ret_nedeni)) throw new ApiError(422, "ret nedeni sabit taksonomiden olmalı.");
  mergeBagi(govde, s.pr);
  if (s.pr.durum !== "open") throw new ApiError(409, `PR #${no} açık değil.`);
  s.pr.durum = "closed";
  const sonuc = g.karar === "reddet" ? "reddedildi" : "degisiklik_istendi";
  s.engel = { tur: "human_rejected", neden: `İnsan review: ${g.karar} (${g.ret_nedeni})` };
  gecir("script", s, "closed");
  denetimEkle("codegen.review_rejected", `PR #${no}`, `${g.karar} · ${g.ret_nedeni}${typeof g.not === "string" && g.not ? ` · ${g.not.slice(0, 200)}` : ""}`);
  kaydet();
  return { ...cikti(s.pr), insan_review_sonucu: sonuc };
}

/** core POST /prs/{n}/update-branch: geride kalan bot dalını main'e taşır (202). */
function prDaliGuncelle(no: number, depo = ""): IsYaniti {
  izinGerekli("code.review");
  const s = veri.scriptler.find((x) => prEsit(x.pr, no, depo));
  if (!s?.pr) throw new ApiError(404, `PR bulunamadı: #${no}`);
  if (s.pr.durum !== "open") throw new ApiError(409, `PR #${no} açık değil.`);
  s.pr.dal = { geride: false, guncelleme: null, neden: null };
  kaydet();
  return { job_id: `job-dal-${no}`, durum: "queued", mesaj: "Dal güncellemesi kuyruğa alındı." };
}

/** Mock elle Sauce turu: dört satır, her biri Sauce iş sayfası bağlantısıyla (core sauce.json biçimi). */
function saucePlatformlariYaz(k: KosuDetay): void {
  const is = (n: number) => `https://app.eu-central-1.saucelabs.com/tests/${String(n).padStart(32, "0")}`;
  k.sauce_platformlari = [
    { platform: "web", etiket: "Windows 11 · Chromium", durum: "passed", neden: null, toplam: 3, gecen: 3, basarisiz: 0, isler: [{ ad: "Windows-11-Chromium", url: is(1), durum: "passed" }] },
    { platform: "web", etiket: "Windows 11 · Edge", durum: "passed", neden: null, toplam: 1, gecen: 1, basarisiz: 0, isler: [{ ad: "Windows-11-Edge", url: is(2), durum: "passed" }] },
    { platform: "android", etiket: "Android · emülatör", durum: "passed", neden: null, toplam: 2, gecen: 2, basarisiz: 0, isler: [{ ad: "GirisTesti.dogruBilgilerleGiris", url: is(3), durum: "passed" }, { ad: "SiparisTesti.siparisOnayVeGecmis", url: is(4), durum: "passed" }] },
    { platform: "ios", etiket: "iOS · simülatör", durum: "passed", neden: null, toplam: 2, gecen: 2, basarisiz: 0, isler: [{ ad: "GirisTesti.dogruBilgilerleGiris", url: is(5), durum: "passed" }, { ad: "SiparisTesti.siparisOnayVeGecmis", url: is(6), durum: "passed" }] },
  ];
  k.sauce_durum = "passed";
  k.sauce_url = is(1);
}

function ciTetikle(govde: unknown): IsYaniti {
  const tetik = ((govde ?? {}) as { tetik?: string }).tetik;
  if (tetik !== "deploy" && tetik !== "nightly" && tetik !== "manual" && tetik !== "sauce")
    throw new ApiError(422, "tetik deploy, nightly, manual veya sauce olmalı.");
  const { platform, kapsam } = (govde ?? {}) as { platform?: string; kapsam?: string };
  if ((platform || kapsam) && !(tetik === "manual" && platform === "ios" && kapsam === "duman"))
    throw new ApiError(422, "duman kapsamı yalnız elle (manual) iOS koşusunda kullanılır");
  const iosDuman = kapsam === "duman";
  // core: deploy/nightly `run.trigger_scheduled` (engineer); manual `run.trigger_manual` (engineer, developer).
  const kullanici = izinGerekli(tetik === "manual" ? "run.trigger_manual" : "run.trigger_scheduled");
  if (tetik === "manual" && kullanici.rol === "developer" && mockOrtam.ortam === "prod") {
    throw new ApiError(403, "Geliştirici prod ortamında koşu başlatamaz (üretim ortamı).", { kod: "yetki_yok" });
  }
  // Test ortamı: `ortam` yoksa/null ise varsayılan; ortamsız projede null.
  const istenen = ((govde ?? {}) as { ortam?: unknown }).ortam;
  let testOrtami: TestOrtami | null = null;
  if (mockTestOrtamlari.ortamlar.length > 0) {
    const o = typeof istenen === "string" && istenen ? mockTestOrtamlari.ortamlar.find((x) => x.eid === istenen) : mockVarsayilanOrtam();
    if (!o) throw new ApiError(422, "Bilinmeyen test ortamı.");
    testOrtami = testOrtamiOzeti(o);
  }
  const k = kosuOlustur(tetik, tetik === "sauce" || iosDuman ? "github" : "local", false, null);
  k.test_ortami = tetik === "sauce" || iosDuman ? null : testOrtami;
  if (iosDuman) k.platform = "ios";
  denetimEkle(
    "ci.trigger",
    k.id,
    tetik === "deploy"
      ? "Deploy tetiklendi (repository_dispatch)"
      : tetik === "manual"
        ? "Manuel koşu başlatıldı"
        : tetik === "sauce"
          ? "Sauce Labs turu başlatıldı"
          : "Gece koşusu tetiklendi",
  );
  kaydet();
  arkaPlan([
    () => {
      k.durum = "running";
      mockOlayYayinla({ type: "ci.status", id: k.id, data: { durum: "running" } });
    },
    () => {
      kosuBitir(k, true, TEST_C1);
      if (tetik === "sauce") saucePlatformlariYaz(k);
    },
  ]);
  return {
    ...is(
      "queued",
      `${iosDuman ? "iOS duman" : tetik === "deploy" ? "Deploy" : tetik === "manual" ? "Manuel" : tetik === "sauce" ? "Sauce Labs" : "Gece"} koşusu sıraya alındı (${k.id}).`,
    ),
    test_ortami: testOrtami,
  };
}

/**
 * core POST /demo/break-locator: demo/break-locator dalı demo-admin bypass'ıyla main'e merge edilir
 * (denetim: "demo kırılması"), çalışan demo uygulaması main'den yeniden kurulur, CI koşar → kırmızı →
 * triage test_maintenance/locator. Mock aynı sırayı olaylarla canlandırır.
 */
let demoKirik = false;

function demoKir(): IsYaniti {
  demoGerekli();
  canliOrtamEngeli("demo kırma");
  if (demoKirik) throw new ApiError(409, "Buton kimliği zaten değişti (main'de cart-add); önce demoyu sıfırlayın.");
  demoKirik = true;
  denetimEkle("demo.break_locator", "demo-app-web", "demo kırılması: demo/break-locator merge (demo-admin bypass) · add-to-cart → cart-add");
  const k = kosuOlustur("push", "local", false, null);
  kaydet();
  const ilerleme = (asama: string, mesaj: string) => mockOlayYayinla({ type: "demo.progress", id: "demo", data: { asama, mesaj, run_id: k.id } });
  arkaPlan([
    () => ilerleme("merge", "demo/break-locator main'e merge edildi (demo-admin bypass, denetlendi)."),
    () => ilerleme("deploy", "Demo uygulaması main'den yeniden kuruldu."),
    () => {
      k.durum = "running";
      mockOlayYayinla({ type: "ci.status", id: k.id, data: { durum: "running" } });
      ilerleme("ci", "CI koşusu başladı.");
    },
    () => {
      kosuBitir(k, false, TEST_C1, "locator.click: Timeout 5000ms exceeded.\nwaiting for getByTestId('product-card-P-001').getByTestId('add-to-cart')");
      const h = veri.hatalar.find((x) => x.id === "fail-2");
      if (h?.oneri?.tur === "locator_fix") {
        k.sonuclar[0].failure_id = h.id;
        k.sonuclar[0].triage_sinifi = "test_maintenance";
        k.sonuclar[0].triage_alt_tur = "locator";
      }
      mockOlayYayinla({ type: "failure.classified", id: "fail-2", data: { failure_id: "fail-2", run_id: k.id, sinif: "test_maintenance" } });
      ilerleme("triage", "Triage: test bakımı / locator; onarım önerisi hazır.");
    },
  ]);
  return is("started", `Buton kimliği değiştiriliyor: merge → yeniden kurulum → CI (${k.id}).`);
}

function onarimPr(id: string): IsYaniti {
  izinGerekli("code.repair");
  const h = bul(veri.hatalar, id, "Hata analizi");
  if (h.sinif === "environment") throw new ApiError(409, "Ortam hatası için onarım yapılmaz.");
  if (h.oneri?.tur !== "locator_fix") throw new ApiError(409, "Bu hata için locator onarım önerisi yok.");
  const o = h.oneri;
  if (o.durum !== "proposed") throw new ApiError(409, "Onarım PR'ı zaten açılmış.");
  // core FailureToFix: yama → AST koruması (onarım modu) → etkilenen tüm testlerde yerel kontrol → bot PR.
  o.durum = "checking";
  o.yerel_kontrol = { sonuc: "pending", run_id: null, gecen: null, toplam: null };
  denetimEkle("failure.fix", h.id, `Onarım işi başladı (yalnızca ${o.dosya} testId)`);
  kaydet();
  const olay = () => mockOlayYayinla({ type: "failure.updated", id: h.id, data: { failure_id: h.id, durum: o.durum } });
  arkaPlan([
    () => {
      o.degisen_dosyalar = [o.dosya];
      o.yama = `--- a/${o.dosya}\n+++ b/${o.dosya}\n@@\n   ${o.anahtar}: {\n-    testId: '${o.eski_test_id}',\n+    testId: '${o.yeni_test_id}',\n     role: '${o.rol}',\n     name: '${o.ad}',`;
      o.ast_guard = { ok: true, ihlaller: [] };
      olay();
    },
    () => {
      const testler = o.etkilenen_testler ?? [];
      o.etkilenen_testler = testler.map((t) => ({ ...t, durum: "passed" as const }));
      o.yerel_kontrol = { sonuc: "passed", run_id: "run-108", gecen: testler.length, toplam: testler.length };
      olay();
    },
    () => {
      const prNo = yeniPrNo();
      o.durum = "pr_open";
      o.pr = {
        number: prNo,
        url: null,
        baslik: `fix(locators): ${o.anahtar} testId ${o.eski_test_id} → ${o.yeni_test_id}`,
        branch: `tp/repair-${o.anahtar}`,
        durum: "open",
        ci: "pending",
        icerik_hash: "", // hashleriTazele: dosya + anahtar + eski/yeni testId
        head_sha: "",
      };
      denetimEkle("pr.open", `PR #${prNo}`, `tp/repair-${o.anahtar} (tp-repair)`, "core-worker");
      olay();
    },
    () => {
      if (o.pr) o.pr.ci = "passed";
      mockOlayYayinla({ type: "ci.status", id: h.id, data: { failure_id: h.id, pr: o.pr?.number, ci: "passed" } });
    },
  ]);
  return is("started", "Onarım işi başladı: AST koruması ve etkilenen testlerde yerel kontrol sonrası bot PR açılır.");
}

function bugKarari(id: string, govde: unknown): BugTaslagi {
  const k = izinGerekli("bug.decide");
  const b = bul(veri.bugTaslaklari, id, "Bug taslağı");
  const g = (govde ?? {}) as Partial<BugKararGirdisi>;
  if (!["new", "link", "dismiss", "edit", "reopen"].includes(g.karar ?? "")) {
    throw new ApiError(422, "Karar new, link, edit, dismiss veya reopen olmalı.");
  }
  hashGerekli(govde, b.icerik_hash);
  if (g.karar === "reopen") {
    if (b.durum !== "dismissed") throw new ApiError(409, `Yalnızca reddedilmiş taslak taslağa alınır (${b.durum})`);
    gecir("bug_draft", b, "draft");
    b.karar = null;
    b.ret_gerekcesi = null;
    denetimEkle("bug.reopen", b.id, "Taslağa alındı");
    kaydet();
    return cikti(b);
  }
  if (b.durum !== "draft") throw new ApiError(409, "Taslak için karar zaten verilmiş.");
  if (g.karar === "edit") {
    if (!g.icerik || !g.icerik.summary.trim()) throw new ApiError(422, "Düzenleme kararı değişmiş içerik ister");
    b.icerik = g.icerik;
    denetimEkle("bug_draft.edited", b.id, "Taslak düzenlendi (onay değil)");
    kaydet();
    mockOlayYayinla({ type: "bug.draft_edited", id: b.id, data: { bug_draft_id: b.id } });
    return cikti(b);
  }
  if (g.karar === "dismiss" && !(g.gerekce ?? "").trim()) throw new ApiError(422, "Taslağı reddetmek için gerekçe zorunludur");
  if (!yolGecerli("bug_draft", b.durum, g.karar === "dismiss" ? ["dismissed"] : ["approved", "published"])) {
    throw new ApiError(409, GECIS_YOK);
  }
  // core: draft → approved (kapı) → published (Jira'ya yazıldı); mock iki geçişi tek adımda yapar.
  if (g.karar === "link") {
    const anahtar = (g.link_key ?? "").trim().toUpperCase();
    if (!/^[A-Z][A-Z0-9]+-\d+$/.test(anahtar)) throw new ApiError(422, "Bağlanacak Jira anahtarı geçersiz.");
    gecir("bug_draft", b, "approved", "published");
    b.link_key = anahtar;
    b.jira_key = anahtar;
    b.jira_url = b.jira_browse_url ? `${b.jira_browse_url}/${anahtar}` : null;
  } else if (g.karar === "new") {
    if (g.icerik) {
      if (!g.icerik.summary.trim()) throw new ApiError(422, "Özet boş olamaz.");
      b.icerik = g.icerik;
    }
    gecir("bug_draft", b, "approved", "published");
    b.jira_key = yeniJiraAnahtari();
    b.jira_url = b.jira_browse_url ? `${b.jira_browse_url}/${b.jira_key}` : null;
  } else {
    gecir("bug_draft", b, "dismissed");
    b.ret_gerekcesi = (g.gerekce ?? "").trim();
  }
  b.karar = g.karar as "new" | "link" | "dismiss";
  b.onaylayan = k.kullanici_adi;
  b.onay_zamani = simdi();
  if (g.karar === "dismiss") {
    denetimEkle("bug.dismiss", b.id, "Taslak reddedildi (Jira'ya yazılmadı)");
  } else {
    denetimEkle("bug.publish", b.id, g.karar === "link" ? `${b.jira_key} kaydına bağlandı` : `Jira'da ${b.jira_key} açıldı`);
  }
  kaydet();
  mockOlayYayinla({ type: "bug.published", id: b.id, data: { jira_key: b.jira_key, durum: b.durum } });
  return cikti(b);
}

/** Kontrol Kulesi KPI kaynakları (core'un `kaynaklar` alanıyla aynı biçim). */
const KULE_KAYNAKLARI: KontrolKulesi["kaynaklar"] = {
  gecme_orani: "test_result (JUnit XML) · son 7 gün · kasıtlı kırma (BREAK_CAMPAIGN) koşuları hariç",
  flaky: "test_result: retry ile geçen ya da aynı commit'te sonucu değişen testler",
  karne: "requirement + test_case + script (merge edilmiş) + son koşu sonucu + yayınlanmış bug",
  kabul_orani: "review: ilk karar approve ya da küçük düzeltmeli edit / üretilen case (§12)",
  script_ilk_review: "script: değişiklik istenmeden kabul edilen ve CI'da geçen / üretilen (pass@1 ayrı)",
  hazirlik_suresi: "ai_call.sure_ms (AI) + case_goruntuleme→karar aralıkları (review)",
  manuel_baz: "story başına requirement_baz_deger (giren, zaman, not) → yoksa TP_MANUAL_BASELINE_S 'varsayılan' etiketiyle → ikisi de yoksa ölçülmedi",
  kazanc_orani: "1 − Σ(AI + review süresi) / Σ(manuel baz), yalnızca story'ye özel ölçülmüş baz değerli (kaynak 'olcum'; varsayılan kazanca girmez) story'ler",
  maliyet: "ai_call.maliyet_usd (REPLAY çağrıları 0)",
  a11y: "@axe-core/playwright · WCAG 2.2 AA · demo story sayfaları",
  asistan: "asistan_mesaj (Neden? Sor) + asistan_oneri_geri_bildirim (Faydalı/Gizle/Yaptım) · ai_call assistant* amaçları",
  son_kosular: "run tablosu (yerel test-runner, GitHub Actions, Sauce Labs)",
  // 012/Ş8 (§4.7)
  ...KULE_KALITE_KAYNAKLARI,
};

function kontrolKulesi(ortam: string | null = null): KontrolKulesi & AsistanliKule {
  const kullanici = izinGerekli("dashboard.read");
  // core gibi: Kontrol Kulesi yalnızca CI koşularını sayar (yerel kontrol ve kırarak doğrula hariç).
  // `?ortam=`: koşu tabanlı ölçüler o ortamın koşularından.
  const ciKosulari = veri.kosular.filter(
    (k) => ["pr", "push", "nightly", "deploy", "manual"].includes(k.tetik) && (!ortam || k.test_ortami?.eid === ortam),
  );
  const sonuclar = ciKosulari.flatMap((k) => k.sonuclar.map((s) => ({ ...s, kosu: k })));
  const sayilan = sonuclar.filter((s) => s.durum !== "skipped" && !s.kosu.break_campaign);
  const gecen = sayilan.filter((s) => s.durum === "passed" || s.durum === "flaky").length;
  const gunler = new Map<string, { g: number; t: number; k: Set<string> }>();
  for (const s of sayilan) {
    const gun = s.kosu.baslangic.slice(0, 10);
    const e = gunler.get(gun) ?? { g: 0, t: 0, k: new Set<string>() };
    e.t += 1;
    if (s.durum === "passed" || s.durum === "flaky") e.g += 1;
    e.k.add(s.kosu.id);
    gunler.set(gun, e);
  }
  const caseler = veri.caseler;
  const karar = caseler.filter((c) => c.karar);
  const kabul = karar.filter((c) => c.karar === "approve" || (c.karar === "edit" && (c.kucuk_duzeltme ?? (c.duzeltme_olcusu ?? 1) <= 0.15))).length;
  const reviewlar = karar.filter((c) => c.review_sure_ms !== null);
  const scriptler = veri.scriptler.filter((s) => s.pass_at_1 !== null);
  const flaky = new Map<string, { sayi: number; son: string }>();
  for (const s of sonuclar.filter((x) => x.durum === "flaky")) {
    const e = flaky.get(s.test_adi) ?? { sayi: 0, son: s.kosu.baslangic };
    e.sayi += 1;
    if (s.kosu.baslangic > e.son) e.son = s.kosu.baslangic;
    flaky.set(s.test_adi, e);
  }
  return {
    son_kosular: ciKosulari.slice(0, 6).map((k) => kosuMaskele(ozetKosu(k), kullanici)),
    ortam_suzgeci: ortam || null,
    gecme_orani: { oran: sayilan.length ? gecen / sayilan.length : null, toplam: sayilan.length, gecen, donem_gun: 7, son_n: null, birim: "test", test: null },
    // Hedef çizgisi yalnızca core bir hedef bildirirse çizilir (tasarımda geçme oranı hedefi yok).
    gecme_hedefi: null,
    gunluk_gecme: [...gunler.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([tarih, e]) => ({ tarih, oran: e.t ? e.g / e.t : 0, kosu: e.k.size }))
      .slice(-7),
    flaky: [...flaky.entries()].map(([test_adi, e]) => ({ test_adi, neden: "retry" as const, sayi: e.sayi, son_gorulme: e.son })),
    karne: veri.gereksinimler
      .filter((g) => g.jira_key)
      .map((g) => {
        // Case sayısı gereksinim listesiyle aynı hesaptan (caseSayilari): reddedilenler hariç.
        const gc = caseler.filter((c) => c.requirement_id === g.id && c.durum !== "rejected");
        const otomatik = gc.filter((c) => veri.scriptler.some((s) => s.case_ids.includes(c.id) && s.durum === "merged")).length;
        const ilgili = sonuclar.filter((s) => s.test_adi.startsWith(`${g.jira_key} `) && !s.kosu.break_campaign);
        const son = ilgili[0];
        return {
          story_key: g.jira_key ?? g.id,
          baslik: g.baslik,
          alan: g.jira_key === "TPD-4" ? "Giriş" : g.jira_key === "TPD-2" ? "Sipariş geçmişi" : g.jira_key === "TPD-3" ? "Katalog" : "Sepet ve sipariş",
          case_sayisi: caseSayilari(caseler, g.id).toplam,
          otomasyon_kapsami: gc.length ? otomatik / gc.length : null,
          son_sonuc: son ? (son.durum === "failed" ? "failed" : "passed") : "none",
          acik_bug: veri.bugTaslaklari.filter((b) => b.icerik.story_key === g.jira_key && b.durum === "published").length,
          // core: yayınlanmamış (taslak/onaylı), kasıtlı kırma koşusundan gelmeyen taslaklar.
          bug_taslagi: veri.bugTaslaklari.filter(
            (b) =>
              b.icerik.story_key === g.jira_key &&
              (b.durum === "draft" || b.durum === "approved") &&
              !kirmaTaslagiMi(b, veri.hatalar, veri.kosular),
          ).length,
          // core `_acik_defect_adayi`: case'in en son script'i defect adayı (blocked) ise sayılır.
          acik_defect_adayi: gc.filter((c) => {
            const son = veri.scriptler
              .filter((s) => s.case_ids.includes(c.id))
              .sort((a, b) => b.olusturma.localeCompare(a.olusturma))[0];
            return son?.durum === "blocked" && son.engel?.tur === "defect_candidate" && !defectKapaliMi(son);
          }).length,
        };
      }),
    ai_katkisi: {
      kabul_orani: caseler.length && karar.length ? kabul / caseler.length : null,
      kabul_hedefi: 0.7,
      script_ilk_review: null,
      script_hedefi: 0.6,
      // core `script_dogrulanmamis`: son script'i doğrulanmamış (unverified) birimler; review paydasına girmez.
      script_dogrulanmamis: new Set(veri.scriptler.filter((s) => s.durum === "unverified").map((s) => s.case_ids.join(","))).size,
      pass_at_1: scriptler.length ? scriptler.filter((s) => s.pass_at_1).length / scriptler.length : null,
      duzeltme_sonrasi: null,
      // core eşi: REPLAY'de model süresi ölçülmez (0/kayıt süresi ölçüm değil) — yalnız canlı case'lerden; hazirlik
      // satırları (ai_olculmedi) ile aynı kural. Hepsi REPLAY ise null → Kule "Case başına AI + review" ölçülmedi.
      ort_ai_sure_ms: (() => {
        const canli = caseler.filter((c) => c.mode === "live");
        return canli.length ? canli.reduce((a, c) => a + c.ai_sure_ms, 0) / canli.length : null;
      })(),
      ort_review_sure_ms: reviewlar.length ? reviewlar.reduce((a, c) => a + (c.review_sure_ms ?? 0), 0) / reviewlar.length : null,
      // Baz değer F0'da ölçülür; ölçülmemiş baz değer ve ondan türeyen "kazanç" uydurulmaz.
      manuel_baz_ms: null,
      maliyet_usd_toplam: caseler.reduce((a, c) => a + c.maliyet_usd, 0),
      maliyet_usd_bugun: 0,
      gunluk_butce_usd: 30,
      cagri_sayisi: 14 + caseler.length,
      replay_cagri: caseler.filter((c) => c.mode !== "live").length + 14,
    },
    hazirlik: hazirlikSatirlari(),
    a11y: {
      ihlal: 3,
      kritik: 1,
      son_tarama: "2026-10-30T02:04:00+03:00",
      sayfalar: [
        { yol: "/katalog", ihlal: 1, kritik: 0 },
        { yol: "/sepet", ihlal: 2, kritik: 1 },
        { yol: "/siparisler", ihlal: 0, kritik: 0 },
      ],
    },
    kaynaklar: { ...KULE_KAYNAKLARI, ...kuleKaliteKaynaklariMock() },
    // Asistan dışı AI işleri: AI katkısı kartındaki toplamlarla aynı (core `amac_gruplari.diger`).
    asistan: oneriKuleOlcumu({ cagri: 14 + caseler.length, maliyet_usd: caseler.reduce((a, c) => a + c.maliyet_usd, 0), maliyet_usd_bugun: 0, amaclar: [] }),
    // 012/Ş8 (§4.7): beklenti doğruluğu ve hata yakalama oranı (api/mock/kule.ts).
    ...kuleKaliteOlcumu(veri),
    uyarilar: [
      kazancOzeti(hazirlikSatirlari()).hesaplanan
        ? "Kazanç yalnızca story için ölçülmüş baz değerden hesaplanır."
        : "Story için ölçülmüş manuel baz değer yok; hazırlık süresi kazancı hesaplanmaz.",
      "AI süresi REPLAY'de ölçülmez; 'AI + review' süresi yalnız review süresidir.",
    ],
  };
}

// ------------------------------------------------------------------ manuel baz değer (Faz 5)

/** Story'nin baz değeri: yalnızca portaldan girilmiş ölçüm; örnek veride varsayılan (ortam) değer yok. */
function manuelBaz(id: string): ManuelBaz {
  return veri.manuelBazlar?.[id] ?? { deger_s: null, kaynak: "olculmedi", giren: null, zaman: null, not: null };
}

function bazDegerKaydet(id: string, govde: unknown): ManuelBaz {
  const k = izinGerekli("baseline.manage");
  const g = bul(veri.gereksinimler, id, "Gereksinim");
  const b = (govde && typeof govde === "object" ? govde : {}) as Record<string, unknown>;
  const deger = b.deger_s;
  if (typeof deger !== "number" || !Number.isInteger(deger) || deger < 1 || deger > BAZ_UST_SINIR_S) {
    throw new ApiError(422, `Baz değer 1 sn ile ${BAZ_UST_SINIR_S / 3600} saat arasında tam saniye olmalı.`);
  }
  const not = typeof b.not === "string" ? b.not.trim() : "";
  if (not.replace(/\s/g, "").length < BAZ_NOT_EN_AZ || not.length > BAZ_NOT_EN_COK) {
    throw new ApiError(422, `Ölçüm notu ${BAZ_NOT_EN_AZ}–${BAZ_NOT_EN_COK} karakter olmalı (kim, nasıl ölçtü).`);
  }
  const kayit: ManuelBaz = { deger_s: deger, kaynak: "olcum", giren: k.kullanici_adi, zaman: simdi(), not };
  veri.manuelBazlar = { ...(veri.manuelBazlar ?? {}), [g.id]: kayit };
  denetimEkle("requirement.baseline_set", g.jira_key ?? g.id, `Manuel baz değer: ${deger} sn (${not})`);
  kaydet();
  mockOlayYayinla({ type: "requirement.updated", id: g.id, data: { requirement_id: g.id } });
  return kayit;
}

function bazDegerSil(id: string): ManuelBaz {
  izinGerekli("baseline.manage");
  const g = bul(veri.gereksinimler, id, "Gereksinim");
  if (!veri.manuelBazlar?.[g.id]) throw new ApiError(404, "Bu story için girilmiş baz değer yok.");
  const { [g.id]: _silinen, ...kalan } = veri.manuelBazlar;
  veri.manuelBazlar = kalan;
  denetimEkle("requirement.baseline_cleared", g.jira_key ?? g.id, "Manuel baz değer silindi");
  kaydet();
  mockOlayYayinla({ type: "requirement.updated", id: g.id, data: { requirement_id: g.id } });
  return manuelBaz(g.id);
}

/** core `hazirlik` eşi: case üretilmiş her story için AI + review süresi ve baz değer. */
function hazirlikSatirlari(): KontrolKulesi["hazirlik"] {
  return veri.gereksinimler
    .filter((g) => veri.caseler.some((c) => c.requirement_id === g.id && c.ai_generated))
    .map((g) => {
      const cs = veri.caseler.filter((c) => c.requirement_id === g.id && c.ai_generated);
      const replay = cs.every((c) => c.mode !== "live");
      const ai = replay ? null : cs.reduce((a, c) => a + c.ai_sure_ms, 0);
      const rv = cs.some((c) => c.review_sure_ms !== null) ? cs.reduce((a, c) => a + (c.review_sure_ms ?? 0), 0) : null;
      const b = manuelBaz(g.id);
      const baz = b.deger_s !== null ? b.deger_s * 1000 : null;
      const toplam = ai !== null && rv !== null ? ai + rv : null;
      return {
        requirement_id: g.id,
        story_key: g.jira_key,
        ai_sure_ms: ai,
        review_sure_ms: rv,
        toplam_ms: toplam,
        ai_olculmedi: ai === null,
        review_olculmedi: rv === null,
        manuel_baz_ms: baz,
        baz_kaynagi: b.kaynak,
        kazanc_orani: baz && toplam !== null ? 1 - toplam / baz : null,
        // Core ile aynı: yalnızca ölçülmüş baz + AI + review başlık kazancına girer (REPLAY girmez).
        kazanca_girer: !!(baz && b.kaynak === "olcum" && toplam !== null && !replay),
      };
    });
}

function denetim(q: URLSearchParams): DenetimYaniti {
  const k = girisGerekli();
  const izinler = rolIzinleri(k.rol);
  const tumu = izinler.includes("audit.read_all");
  if (!tumu && !izinler.includes("audit.read_own")) izinGerekli("audit.read_all");
  if (q.get("verify") === "true") izinGerekli("audit.verify");
  let onceki = "0".repeat(64);
  const olaylar: DenetimOlayi[] = veri.denetim.map((o, i) => {
    const hash = sha256Hex(onceki + kanonikJson(o));
    const olay: DenetimOlayi = { id: `aud-${i + 1}`, sira: i + 1, ...o, prev_hash: onceki, hash };
    onceki = hash;
    return olay;
  });
  const dogrula = q.get("verify") === "true";
  return {
    // core: audit.read_own → yalnız kendi olayları (`aktor` = kullanıcı adı).
    olaylar: olaylar.filter((o) => tumu || o.aktor === k.kullanici_adi).reverse(),
    dogrulama: dogrula
      ? { gecerli: true, kontrol_edilen: olaylar.length, ilk_kirik_id: null, son_hash: onceki, zaman: simdi() }
      : null,
  };
}

function tokenOlustur(govde: unknown): McpToken {
  izinGerekli("token.issue");
  const kapsam = ((govde ?? {}) as { kapsam?: string }).kapsam;
  if (kapsam !== "submit" && kapsam !== "publish") throw new ApiError(422, "Kapsam submit veya publish olmalı.");
  // core ile aynı: `publish` kapsamı `case.publish` ister (Geliştirici yalnız `submit` üretir).
  if (kapsam === "publish") izinGerekli("case.publish");
  const rastgele = new Uint8Array(24);
  crypto.getRandomValues(rastgele);
  const token = `tpk_mock_${Array.from(rastgele, (b) => b.toString(16).padStart(2, "0")).join("")}`;
  const kayit: McpTokenKaydi = {
    id: yeniId("tok"),
    kapsam,
    son_kullanma: new Date(Date.now() + 8 * 3600 * 1000).toISOString(),
    iptal: false,
    son_kullanim: null,
    olusturma: simdi(),
  };
  veri.tokenlar = [kayit, ...(veri.tokenlar ?? [])];
  denetimEkle("token.create", kapsam, "8 saatlik MCP token'ı oluşturuldu");
  kaydet();
  return { id: kayit.id, token, kapsam, son_kullanma: kayit.son_kullanma, mcp_url: "http://127.0.0.1:8000/mcp" };
}

function tokenIptal(id: string): void {
  girisGerekli();
  const t = (veri.tokenlar ?? []).find((x) => x.id === id);
  if (!t) throw new ApiError(404, "Token bulunamadı");
  t.iptal = true;
  denetimEkle("token.revoke", t.kapsam, "MCP token'ı iptal edildi");
  kaydet();
}

// ------------------------------------------------------------------ 013 toplu onay ve otomatik kod

/** K13: görüntüleme ile toplu karar arasında en az bu kadar süre (core ile aynı). */
export const GORULDU_ESIK_MS = 3000;
export const GORULMEDI_NEDENI = "Case en az 3 saniye ekranda kalmadı";
/** K13' (§10): görüntüleme kaydı var ama karar 3 sn penceresinin içinde geldi. */
export const YENI_GORUNTULEME_NEDENI = "Görüntüleme yeni kaydedildi; birkaç saniye sonra yeniden deneyin";

// §10 (K10): onay anındaki case veri izi (anahtar → değer; core'da tuzlu özet). Açıklama/grup değişimi sayılmaz.
const onayVeriIzleri = new Map<string, Record<string, string | null>>();
function veriIzi(c: TestCase): Record<string, string | null> {
  return Object.fromEntries(Object.entries(caseVerisi(c.icerik)).map(([k, v]) => [k, v.deger]));
}
/** core `veri_onaydan_sonra_degisen`: her zaman dizi; yalnız approved/published'ta dolar. */
function onaydanSonraDegisen(c: TestCase): string[] {
  if (c.durum !== "approved" && c.durum !== "published") return [];
  const iz = onayVeriIzleri.get(c.id);
  if (!iz) return [];
  const simdiki = caseVerisi(c.icerik);
  return Object.keys(iz).filter((k) => (simdiki[k]?.deger ?? null) !== iz[k]);
}

// Kişiye bağlı görüntüleme kayıtları (core `case_goruntuleme`): case + kullanıcı → ilk görüntüleme (ms).
// Karar ya da yeniden açma o case'in kayıtlarını siler (sunucuda eşik son karar anıdır).
const goruntulemeKayitlari = new Map<string, number>();
const goruntulemeAnahtari = (caseId: string, kullanici: string) => `${caseId}\u0000${kullanici}`;
function goruntulemeleriUnut(caseId: string): void {
  for (const a of [...goruntulemeKayitlari.keys()]) if (a.startsWith(`${caseId}\u0000`)) goruntulemeKayitlari.delete(a);
}
/** Testler için: bir kullanıcının görüntüleme kaydını ekler (varsayılan: eşikten önce, "görüldü"). */
export function mockGoruntulemeEkle(caseId: string, kullanici: string, zamanMs = Date.now() - GORULDU_ESIK_MS - 1000): void {
  goruntulemeKayitlari.set(goruntulemeAnahtari(caseId, kullanici), zamanMs);
}
/** core `goruldu`: bu kullanıcının son karardan sonraki görüntülemesi en az 3 sn önce. */
function gorulduMu(caseId: string, kullanici: string | null): boolean {
  if (!kullanici) return false;
  const t = goruntulemeKayitlari.get(goruntulemeAnahtari(caseId, kullanici));
  return t !== undefined && Date.now() - t >= GORULDU_ESIK_MS;
}

/** core `onay_engeli` (taklit: karar bekleyen case'te — taslak: Test Uzmanı kabulü, ready: son onay — katalogda olmayan atıf). */
function onayEngeli(c: TestCase): string | null {
  if (c.durum !== "draft" && c.durum !== "ready") return null;
  // 011 K6: hazır olmayan / tutarlılık ihlalli v3 case (caseZengin'in `onay_engeli`) önce gelir.
  if (c.onay_engeli) return c.onay_engeli;
  const b = bilinmeyenAtiflar(c.icerik);
  return b.length ? `Katalogda olmayan test verisi anahtarı: ${b.join(", ")}` : null;
}

/** Case yanıtı (core biçimi, `caseYaniti`) + 013 alanları (`goruldu` istekte bulunan kullanıcıya göre; `onay_engeli`; `veri`). */
function caseGorunumu(ham: TestCase, kullanici?: Kullanici | null): Record<string, unknown> {
  // 011: v3 alanları (readiness, legacy, atıflar, PO soru durumu, varsayım doğrulaması).
  const c = caseZengin(ham);
  return {
    ...caseYaniti(c, kullanici),
    goruldu: gorulduMu(c.id, oturum()?.kullanici_adi ?? null),
    onay_engeli: onayEngeli(c),
    veri: caseVerisi(c.icerik),
    veri_onaydan_sonra_degisen: onaydanSonraDegisen(c),
  };
}

/**
 * core `otokod.kuyruga_al` taklidi (tekli onay): ayar kapalıysa `kapali`; süren ya da açık PR'ı olan
 * script'e dokunulmaz (K16); değilse kuyruğa alındı sayılır. Örnek veri script üretmez.
 */
function otomatikKod(c: TestCase): NonNullable<TestCase["otomatik_kod"]> {
  if (!otomatikKodAcik()) return { durum: "kapali", neden: null, script_id: null };
  const acik = veri.scriptler.find((s) => s.case_ids.includes(c.id) && s.durum !== "closed" && s.durum !== "merged" && s.durum !== "failed");
  if (acik) return { durum: "atlandi", neden: "Açık PR var; yeniden üretim mühendis kararıyla", script_id: acik.id };
  return { durum: "kuyrukta", neden: null, script_id: null };
}

function tekliKarar(id: string, govde: unknown): Record<string, unknown> {
  const yanit = caseKarari(id, govde);
  // 012: otomatik kod yalnız Analist son onayından (case approved) sonra; Test Uzmanı kabulü kod üretmez.
  if ((govde as { karar?: unknown } | null)?.karar !== "approve") return yanit;
  return { ...yanit, otomatik_kod: otomatikKod(bul(veri.caseler, id, "Case")) };
}

/** core `GET /cases`: izin, developer süzgeci ve görünüm (012 kalite mock'u `oracle` ekler). */
function caseListesi(q: URLSearchParams): Record<string, unknown>[] {
  const k = izinGerekli("case.read");
  const rid = q.get("requirement_id");
  const liste = veri.caseler.filter((c) => !rid || c.requirement_id === rid).sort((a, b) => a.sira_no - b.sira_no);
  // core süzgeci (case.read notu): developer yalnız onaylı/yayınlanmış case'i, karar geçmişi olmadan görür.
  const r = normalizeRol(k.rol);
  const gorunen = r && KISITLI_CASE_ROLLERI.includes(r) ? liste.filter((c) => c.durum === "approved" || c.durum === "published") : liste;
  return gorunen.map((c) => caseGorunumu(c, k));
}

/**
 * core `POST /cases/bulk-decision` (013 §3.2, §9; 012 iki adım): Test Uzmanı `accept` (taslak → ready,
 * `case.decide`) ya da Analist `approve` (ready → approved, `case.approve`). Her öğe kendi hash'iyle
 * tekli kararın kurallarından geçer; görülmeyen (K13) atlanır; biri diğerini bozmaz. Öğe
 * `otomatik_kod` null; kod üretimi yalnız son onayda, üst düzeyde tek iş (K16).
 */
function topluKarar(govde: unknown) {
  const g = (govde ?? {}) as { karar?: unknown; ogeler?: unknown };
  if (g.karar !== "accept" && g.karar !== "approve") throw new ApiError(422, "Toplu karar yalnız accept veya approve olabilir.");
  const karar = g.karar;
  const k = izinGerekli(karar === "accept" ? "case.decide" : "case.approve");
  const bekleyen = karar === "accept" ? "draft" : "ready";
  if (!Array.isArray(g.ogeler) || g.ogeler.length < 1 || g.ogeler.length > 200) throw new ApiError(422, "1 ile 200 arasında öğe gönderin.");
  const gorulen = new Set<string>();
  const sonuclar = (g.ogeler as { case_id?: unknown; icerik_hash?: unknown }[]).map((o) => {
    const case_id = String(o.case_id ?? "");
    if (gorulen.has(case_id)) return { case_id, durum: "atlandi", neden: "Case istekte birden çok kez var", kod: null, otomatik_kod: null };
    gorulen.add(case_id);
    const c = veri.caseler.find((x) => x.id === case_id);
    if (!c) return { case_id, durum: "hata", neden: `Case bulunamadı: ${case_id}`, kod: "bulunamadi", otomatik_kod: null };
    if (c.durum === bekleyen && !gorulduMu(c.id, k.kullanici_adi)) {
      const kayitli = goruntulemeKayitlari.has(goruntulemeAnahtari(c.id, k.kullanici_adi));
      return { case_id, durum: "atlandi", neden: kayitli ? YENI_GORUNTULEME_NEDENI : GORULMEDI_NEDENI, kod: null, otomatik_kod: null };
    }
    try {
      // 012 kalite: karar tablosu kapısı öğe başına (istisna gerekçesi toplu kararda verilmez).
      (kaliteKapisi.karar ?? caseKarari)(case_id, { karar, icerik_hash: o.icerik_hash });
      return { case_id, durum: "onaylandi", neden: null, kod: null, otomatik_kod: null };
    } catch (e) {
      const neden = e instanceof ApiError ? e.detail : "Beklenmeyen hata";
      // core: öğe hatası makinece okunur `kod` taşır (ör. `oracle_uyumsuz`, `oracle_bekleniyor`).
      const kod = e instanceof ApiError ? (e.kod ?? null) : null;
      const kapi = kod !== null && kod.startsWith("oracle_");
      return { case_id, durum: e instanceof ApiError && e.status === 409 && !kapi ? "atlandi" : "hata", neden, kod, otomatik_kod: null };
    }
  });
  const say = (d: string) => sonuclar.filter((s) => s.durum === d).length;
  const onaylanan = sonuclar.filter((s) => s.durum === "onaylandi").map((s) => veri.caseler.find((c) => c.id === s.case_id)!);
  // core `toplu_kuyruga_al` (§10): süren/açık PR'lı case'ler önceden süzülür, `atlanan` listesinde döner.
  const kararlar = onaylanan.map((c) => ({ c, o: otomatikKod(c) }));
  const uretilecek = kararlar.filter((x) => x.o.durum === "kuyrukta").map((x) => x.c);
  const atlanan = kararlar.filter((x) => x.o.durum === "atlandi").map((x) => ({ case_id: x.c.id, neden: x.o.neden }));
  let otomatik_kod: { durum: string; job_id: string | null; case_sayisi: number; atlanan?: typeof atlanan } | null;
  if (karar === "accept") {
    otomatik_kod = null;
  } else if (!otomatikKodAcik() || onaylanan.length === 0) {
    otomatik_kod = { durum: otomatikKodAcik() ? "yok" : "kapali", job_id: null, case_sayisi: 0, atlanan: [] };
  } else if (uretilecek.length) {
    const job_id = `job-otokod-${++kodIsiSayaci}`;
    kodIsleri.set(job_id, {
      job_id,
      durum: "done",
      sonuc: {
        case_sayisi: uretilecek.length,
        ozet: { kuyrukta: uretilecek.length },
        sonuclar: uretilecek.map((c) => ({ case_id: c.id, durum: "kuyrukta", neden: null, script_id: null })),
      },
    });
    otomatik_kod = { durum: "kuyrukta", job_id, case_sayisi: uretilecek.length, atlanan };
  } else {
    otomatik_kod = { durum: "yok", job_id: null, case_sayisi: 0, atlanan };
  }
  denetimEkle("cases.bulk_decision", "toplu", `${karar}: istenen ${sonuclar.length}, ${karar === "accept" ? "kabul" : "onaylandı"} ${say("onaylandi")}, atlandı ${say("atlandi")}`);
  kaydet();
  return { karar, sonuclar, ozet: { onaylandi: say("onaylandi"), atlandi: say("atlandi"), hata: say("hata") }, otomatik_kod };
}

// Toplu onayın kod üretimi işleri (core `job`, tür `codegen.otomatik`): mock örnek veri script üretmez.
const kodIsleri = new Map<string, unknown>();
let kodIsiSayaci = 0;
function kodUretimIsi(jobId: string): unknown {
  izinGerekli("code.read");
  const j = kodIsleri.get(jobId);
  if (!j) throw new ApiError(404, `Kod üretimi işi bulunamadı: ${jobId}`);
  return j;
}

// ------------------------------------------------------------------ yönlendirme

type Rota = [string, RegExp, (m: RegExpMatchArray, q: URLSearchParams, govde: unknown) => unknown];

const ROTALAR: Rota[] = [
  // Portal asistanı (AI-ASISTAN-PLANI §9): api/mock/asistan.ts.
  ...asistanRotalari(girisGerekli),
  // Öneri düğmesi (§17, uç 10–11): api/mock/oneri.ts.
  ...oneriRotalari(girisGerekli, () => veri),
  // Agent Probe ajan ürünleri ve testleri (011 F6; simülasyon): api/mock/ajanProbe.ts.
  ...ajanProbeRotalari(izinGerekli, (id) => veri.gereksinimler.find((g) => g.id === id)),
  // AP Guard gereksinim kararı (v4.1 §5.4): api/mock/guard.ts.
  ...guardRotalari(izinGerekli, (id) => veri.gereksinimler.find((g) => g.id === id)?.jira_key ?? null),
  // 012/Ş8 ekilmiş hata koşusu (ANALIZ §4.6): api/mock/kule.ts.
  ...kuleRotalari(girisGerekli, izinGerekli),
  // UX Ö16: üst çubuk bildirim zili (Home `/v1/inbox` vekili) — api/mock/bildirimler.ts.
  ...bildirimRotalari(girisGerekli),
  // TP UX IA-01/05/16: İşlerim, kayıt yeri ve insan sınıflandırması (api/mock/islerim.ts).
  ...islerimRotalari(girisGerekli, izinGerekli, () => veri, (eylem, nesne, ozet) => {
    denetimEkle(eylem, nesne, ozet);
    kaydet();
  }),
  // 012 Ş7 (karar tabloları, ilişkiler, oracle): api/mock/kalite.ts. Aşağıdaki `GET /cases`,
  // `POST /cases/:id/decision` ve `GET …/case-metrics` uçlarını sarar (ilk eşleşen rota geçerlidir).
  ...kaliteRotalari({ veri: () => veri, girisGerekli, izinGerekli, kaydet, arkaPlan, denetimEkle, yeniId, caseKarari: tekliKarar, caseListesi, caseMetrikleri }),
  // 013 sprint otomasyonu: test verisi, otomasyon ayarları, Jira tetiği (api/mock/otomasyon.ts).
  ...otomasyonRotalari(izinGerekli, demoGerekli, () => veri.caseler, (eylem, nesne, ozet) => {
    denetimEkle(eylem, nesne, ozet);
    kaydet();
  }),
  // AP-ÜRÜNLEŞTİRME G7: Ayarlar (yalnız tp.* yazılır; ortak ayarlar salt okunur) — api/mock/ayarlar.ts.
  ...ayarlarRotalari(izinGerekli),
  ["POST", /^\/cases\/bulk-decision$/, (_m, _q, g) => topluKarar(g)],
  ["GET", /^\/automation\/codegen-jobs\/([^/]+)$/, (m) => kodUretimIsi(decodeURIComponent(m[1]))],
  ["POST", /^\/auth\/login$/, (_m, _q, g) => cokProjeyle(login(g))],
  ["POST", /^\/auth\/logout$/, () => logout()],
  ["GET", /^\/auth\/me$/, () => cokProjeyle(girisGerekli())],
  ["GET", /^\/projeler$/, () => cokProjeGerekli(() => projeListesi(girisGerekli()))],
  ["PUT", /^\/proje$/, (_m, _q, g) => cokProjeGerekli(() => projeDegistir(girisGerekli(), g))],
  [
    "GET",
    /^\/requirements$/,
    () => {
      izinGerekli("requirement.read");
      return veri.gereksinimler.map((g) => {
        sayaclariGuncelle(g);
        const { on_inceleme: _o, kontrol_turu: _k, kontrol_turu_ust_sinir: _u, jira_url: _j, uyarilar: _w, ...ozet } = g;
        const guard = guardGorunumu(g.id, mockOturumu());
        return guard ? { ...ozet, guard } : ozet;
      });
    },
  ],
  [
    "POST",
    /^\/requirements\/sync$/,
    () => {
      izinGerekli("requirement.import");
      denetimEkle("requirements.sync", "TPD", "Jira'dan çekim (örnek veri: değişiklik yok)");
      kaydet();
      return is("done", "Jira'dan 4 story çekildi; yeni değişiklik yok.");
    },
  ],
  ["POST", /^\/requirements\/free-text$/, (_m, _q, g) => serbestMetin(g)],
  [
    "GET",
    /^\/requirements\/([^/]+)$/,
    (m) => {
      izinGerekli("requirement.read");
      const g = bul(veri.gereksinimler, decodeURIComponent(m[1]), "Gereksinim");
      sayaclariGuncelle(g);
      // Kanıtı doğrulanamayıp elenen bulgular gösterilmez; yalnızca sayısı (core ile aynı alan).
      return {
        ...g,
        elenen_bulgu: veri.bulgular.filter((b) => b.requirement_id === g.id && b.durum === "discarded").length,
        manuel_baz: manuelBaz(g.id),
        guard: guardGorunumu(g.id, mockOturumu()),
        ...(mockApDurumu() ? { ap_durumu: mockApDurumu() } : {}),
      };
    },
  ],
  ["PUT", /^\/requirements\/([^/]+)\/baseline$/, (m, _q, g) => bazDegerKaydet(decodeURIComponent(m[1]), g)],
  ["DELETE", /^\/requirements\/([^/]+)\/baseline$/, (m) => bazDegerSil(decodeURIComponent(m[1]))],
  ["POST", /^\/requirements\/([^/]+)\/review$/, (m) => incelemeBaslat(decodeURIComponent(m[1]))],
  [
    "GET",
    /^\/requirements\/([^/]+)\/findings$/,
    (m) => {
      izinGerekli("requirement.read");
      const id = decodeURIComponent(m[1]);
      bul(veri.gereksinimler, id, "Gereksinim");
      return veri.bulgular.filter((b) => b.requirement_id === id);
    },
  ],
  ["POST", /^\/findings\/([^/]+)\/decision$/, (m, _q, g) => bulguKarari(decodeURIComponent(m[1]), g)],
  ["POST", /^\/requirements\/([^/]+)\/apply-doc-fixes$/, (m) => duzeltmeleriUygula(decodeURIComponent(m[1]))],
  ["POST", /^\/requirements\/([^/]+)\/po-approve$/, (m, _q, g) => poOnayla(decodeURIComponent(m[1]), g)],
  ["POST", /^\/requirements\/([^/]+)\/po-reject$/, (m, _q, g) => poReddet(decodeURIComponent(m[1]), g)],
  ["POST", /^\/requirements\/([^/]+)\/generate-cases$/, (m, _q, govde) => caseUret(decodeURIComponent(m[1]), govde)],
  // Test tasarım modeli (011 F3, iki tur): api/mock/tasarimModeli.ts.
  ...tasarimModeliRotalari(modelBaglami),
  // Açık soruların PO'ya gönderimi (011 K16): api/mock/acikSorular.ts.
  ...acikSoruRotalari(acikSoruBaglami),
  // Üretim seçenekleri ve derinleştirme (011 K5, P5/P6): api/mock/derinlestirme.ts.
  ...derinlestirmeRotalari({
    veri: () => veri,
    izinGerekli,
    gereksinim: (id) => bul(veri.gereksinimler, id, "Gereksinim"),
    arkaPlan,
    yeniId,
    kaydet,
    denetimEkle,
    gereksinimOlayi,
  }),
  // 015 elle case ve asistan yardımı: api/mock/manuelCase.ts.
  ...manuelCaseRotalari({
    veri: () => veri,
    izinGerekli,
    gereksinim: (id) => bul(veri.gereksinimler, id, "Gereksinim"),
    arkaPlan,
    yeniId,
    kaydet,
    denetimEkle,
    gereksinimOlayi,
    caseCikti,
    yardimHatasi: () => mockSenaryosu("case-yardim-hata"),
    ajanUrunu: ajanUrunuBagli,
  }),
  ["GET", /^\/cases$/, (_m, q) => caseListesi(q)],
  ["POST", /^\/cases\/([^/]+)\/decision$/, (m, _q, g) => tekliKarar(decodeURIComponent(m[1]), g)],
  ["POST", /^\/cases\/([^/]+)\/viewed$/, (m) => caseGoruntulendi(decodeURIComponent(m[1]))],
  ["POST", /^\/cases\/([^/]+)\/assumption-verified$/, (m, _q, g) => varsayimDogrulandi(decodeURIComponent(m[1]), g)],
  ["GET", /^\/requirements\/([^/]+)\/case-metrics$/, (m) => caseMetrikleri(decodeURIComponent(m[1]))],
  ["GET", /^\/requirements\/([^/]+)\/case-summary$/, (m) => caseSummary(decodeURIComponent(m[1]))],
  ["GET", /^\/requirements\/([^/]+)\/cases\.feature$/, (m, q) => gherkinOrnegi(decodeURIComponent(m[1]), q)],
  ["GET", /^\/requirements\/([^/]+)\/case-review$/, (m) => caseReviewGor(decodeURIComponent(m[1]))],
  ["POST", /^\/requirements\/([^/]+)\/case-review$/, (m) => caseReviewCalistir(decodeURIComponent(m[1]))],
  ["GET", /^\/requirements\/([^/]+)\/case-audit$/, (m) => caseDenetimGor(decodeURIComponent(m[1]))],
  ["POST", /^\/requirements\/([^/]+)\/case-audit$/, (m) => caseDenetimGonder(decodeURIComponent(m[1]))],
  ["GET", /^\/publish\/preview$/, (_m, q) => yayinOnizleme(q)],
  ["POST", /^\/publish$/, (_m, _q, g) => yayinla(g)],
  // B16: mock hedef Jira'dır; Xray bağlantı kontrolü uygulanmaz (core da `baglanti: null` döner).
  ["GET", /^\/publish\/xray-baglanti$/, () => (izinGerekli("publish.preview"), { hedef: "jira", baglanti: null })],
  ["POST", /^\/publish\/xray-baglanti$/, () => (izinGerekli("publish.preview"), { hedef: "jira", durum: "done", baglanti: null })],
  ["POST", /^\/code\/generate$/, (_m, _q, g) => kodUret(g)],
  [
    "GET",
    /^\/code\/languages$/,
    (_m, q) => {
      izinGerekli("code.generate");
      const ham = q.get("platform");
      const p = ham === null || ham === "" ? "web" : platformUyarla(ham);
      if (!p) throw new ApiError(422, `platform yalnızca ${PLATFORMLAR.join(", ")} olabilir.`);
      return kodDilleriYaniti(p, {
        depoOkunamadi: mockSenaryosu("depo-okunamadi"),
        eski: mockSenaryosu("eski-dogrulanmamis"),
        hepsiAcik: mockSenaryosu("diller-acik"),
      });
    },
  ],
  [
    "POST",
    /^\/code\/ci-setup$/,
    (_m, _q, g) => {
      const k = izinGerekli("code.ci_setup");
      const y = kurulumPrYaniti(g);
      if (y.durum === "acildi" || y.durum === "mevcut") denetimEkle(`musteri_ci.kurulum_pr_${y.durum}`, `kurulum:${y.dal}`, `Kurulum PR'ı #${y.pr_no}`, k.kullanici_adi);
      return y;
    },
  ],
  [
    "GET",
    /^\/scripts$/,
    () => {
      izinGerekli("code.read");
      musteriCiOrnekleriniEkle();
      // core `views.list_scripts`: en yeni 200 kayıt (sayfalama yok). `uzun-gecmis`te örnek veri sınırın dışında kalır.
      const tum = mockSenaryosu("uzun-gecmis") ? [...uzunGecmisListesi(), ...veri.scriptler] : veri.scriptler;
      return tum.slice(0, 200).map((s) => {
        const { kod: _k, adimlar: _a, yerel_kontrol: _y, ...ozet } = s;
        return { ...ozet, defect_kapali: defectKapaliMi(s) };
      });
    },
  ],
  [
    "GET",
    /^\/scripts\/([^/]+)$/,
    (m) => {
      izinGerekli("code.read");
      musteriCiOrnekleriniEkle();
      const s = bul(veri.scriptler, decodeURIComponent(m[1]), "Script");
      return { ...s, merge_kabul_gerekli: mergeKabulGerekli(s), defect_kapali: defectKapaliMi(s) };
    },
  ],
  ["POST", /^\/scripts\/([^/]+)\/break-verify$/, (m) => kirarakDogrula(decodeURIComponent(m[1]))],
  ["POST", /^\/prs\/(\d+)\/merge$/, (m, q, g) => prBirlestir(Number(m[1]), g, prDeposu(q))],
  ["POST", /^\/prs\/(\d+)\/review$/, (m, q, g) => prReview(Number(m[1]), g, prDeposu(q))],
  ["POST", /^\/prs\/(\d+)\/update-branch$/, (m, q) => prDaliGuncelle(Number(m[1]), prDeposu(q))],
  ["POST", /^\/ci\/trigger$/, (_m, _q, g) => ciTetikle(g)],
  [
    "GET",
    /^\/runs$/,
    (_m, q) => {
      const k = izinGerekli("run.read");
      const ortam = q.get("ortam");
      // UX IA-15: core gibi `offset`/`limit` (varsayılan 50) ile sayfalanır.
      const offset = Math.max(0, Number(q.get("offset") ?? 0) || 0);
      const limit = Math.min(200, Math.max(1, Number(q.get("limit") ?? 50) || 50));
      return veri.kosular
        .filter((x) => !ortam || (ortam === "-" ? !x.test_ortami : x.test_ortami?.eid === ortam))
        .slice(offset, offset + limit)
        .map((x) => kosuMaskele(ozetKosu(x), k));
    },
  ],
  [
    "GET",
    /^\/runs\/([^/]+)$/,
    (m) => {
      const k = izinGerekli("run.read");
      return kosuMaskele(bul(veri.kosular, decodeURIComponent(m[1]), "Koşu"), k);
    },
  ],
  [
    "GET",
    /^\/failures$/,
    (_m, q) => {
      izinGerekli("failure.read");
      const sinif = q.get("sinif");
      const script = q.get("script_id");
      const limit = Math.min(200, Number(q.get("limit") ?? 50) || 50);
      return veri.hatalar
        .filter((h) => (!sinif || h.sinif === sinif) && (!script || h.script_id === script))
        .sort((a, b) => b.zaman.localeCompare(a.zaman))
        .slice(0, limit);
    },
  ],
  [
    "GET",
    /^\/failures\/([^/]+)$/,
    (m) => {
      izinGerekli("failure.read");
      return bul(veri.hatalar, decodeURIComponent(m[1]), "Hata analizi");
    },
  ],
  ["POST", /^\/failures\/([^/]+)\/fix$/, (m) => onarimPr(decodeURIComponent(m[1]))],
  [
    "GET",
    /^\/bug-drafts$/,
    () => {
      izinGerekli("bug.read");
      return veri.bugTaslaklari;
    },
  ],
  [
    "GET",
    /^\/bug-drafts\/([^/]+)$/,
    (m) => {
      izinGerekli("bug.read");
      return bul(veri.bugTaslaklari, decodeURIComponent(m[1]), "Bug taslağı");
    },
  ],
  ["POST", /^\/bug-drafts\/([^/]+)\/decision$/, (m, _q, g) => bugKarari(decodeURIComponent(m[1]), g)],
  [
    "POST",
    /^\/bug-drafts\/([^/]+)\/prepare$/,
    (m) => {
      izinGerekli("bug.decide");
      const b = bul(veri.bugTaslaklari, decodeURIComponent(m[1]), "Bug taslağı");
      if (b.durum !== "draft") throw new ApiError(409, "Taslak karar beklemiyor");
      const onceki = b.mukerrer_arama ?? null;
      b.mukerrer_arama = { durum: "suruyor", jql: onceki?.jql ?? null, oneri: null, oneri_link_key: null, mode: null, hata: null };
      kaydet();
      arkaPlan([
        () => {
          b.mukerrer_arama = onceki ?? { durum: "yapildi", jql: null, oneri: "new", oneri_link_key: null, mode: "replay", hata: null };
          if (b.mukerrer_arama.durum !== "yapildi") b.mukerrer_arama = { ...b.mukerrer_arama, durum: "yapildi" };
          mockOlayYayinla({ type: "bug.draft_ready", id: b.id, data: { bug_draft_id: b.id } });
        },
      ]);
      return is("queued", "Mükerrer araması ve taslak hazırlanıyor");
    },
  ],
  ["GET", /^\/control-tower$/, (_m, q) => kontrolKulesi(q.get("ortam"))],
  [
    "GET",
    /^\/environments$/,
    () => {
      izinGerekli("run.read");
      return { ortamlar: mockTestOrtamlari.ortamlar, varsayilan_eid: mockTestOrtamlari.varsayilan_eid };
    },
  ],
  [
    "GET",
    /^\/control-tower\/case-quality$/,
    (_m, q) => {
      izinGerekli("dashboard.read");
      return mockCaseKalitesi(q.get("requirement_id"));
    },
  ],
  ["GET", /^\/audit$/, (_m, q) => denetim(q)],
  ["POST", /^\/tokens$/, (_m, _q, g) => tokenOlustur(g)],
  [
    "GET",
    /^\/tokens$/,
    () => {
      girisGerekli();
      return veri.tokenlar ?? [];
    },
  ],
  ["DELETE", /^\/tokens\/([^/]+)$/, (m) => tokenIptal(decodeURIComponent(m[1]))],
  [
    "POST",
    /^\/demo\/break-locator$/,
    () => demoKir(),
  ],
  [
    "POST",
    /^\/demo\/reset$/,
    () => {
      const k = demoGerekli();
      canliOrtamEngeli("demo sıfırlama");
      veri = ilkVeri();
      demoKirik = false;
      kuleMockSifirla();
      mockOturumuAyarla(k);
      kaydet();
      mockOlayYayinla({ type: "demo.reset", id: "demo", data: { eylem: "reset" } });
      return is("done", "Demo verisi sıfırlandı.");
    },
  ],
  [
    "GET",
    /^\/demo\/status$/,
    () => {
      girisGerekli();
      // TP3-1: demo projesi olmayan projede core 200 + "demo yok" döner (404 değil).
      if (!mockOrtam.demoProjesi) return { demo_modu: false, demo_projesi: false, ortam: mockOrtam.ortam };
      return {
        demo_modu: mockOrtam.demoModu,
        demo_projesi: true,
        ortam: mockOrtam.ortam,
        forge: { main: demoKirik ? "d3b1c0ffee42" : "9c41e2b07a11", testid: demoKirik ? "cart-add" : "add-to-cart", baseline: "9c41e2b07a11", main_baseline_mi: !demoKirik },
        uygulama: { sha: demoKirik ? "d3b1c0ffee42" : "9c41e2b07a11", kaynak: "build.json", main_ile_eslesiyor: true, neden: null },
        web_yenileme_istegi: null,
        locator_demo: { destekleniyor: true, neden: null },
        onarim_on_kosulu: { hazir: true, son_yesil_kosu: null, yonerge: null },
        // Örnek veri: model çağrısı yok; tüm çıktılar kayıtlı (REPLAY) golden'lardan.
        model: { mod: "replay", replay_strict: false, anahtar_var: false, aciklama: "Örnek veri: model çağrısı yapılmaz." },
        degerlendirme: ["requirement-review", "consistency-check", "case-generation", "verify-and-map", "triage", "bug-draft", "dup-rank"].map((paket) => ({
          paket,
          surum: null,
          durum: "pending",
          etiket: "canlı değerlendirme bekliyor",
        })),
      };
    },
  ],
];

/** `cok-proje` senaryosunda `/auth/me` ve giriş yanıtı proje alanlarını taşır (api/mock/projeler.ts). */
function cokProjeyle(k: Kullanici): Kullanici {
  const p = mockSenaryosu("cok-proje") ? projeliKullanici(k) : k;
  return mockSenaryosu("ajan-kapali")
    ? { ...p, ozellikler: { web: true, android: true, ios: true, windows: true, ...(p.ozellikler ?? {}), ai_agent: false } }
    : p;
}

function cokProjeGerekli<T>(fn: () => T): T {
  if (!mockSenaryosu("cok-proje")) throw new ApiError(404, "Not Found");
  return fn();
}

export async function mockIstek(method: string, path: string, query: URLSearchParams, body: unknown): Promise<unknown> {
  if (GECIKME_MS) await bekle(GECIKME_MS);
  if (mockSenaryosu("cok-proje")) projeBaglamiDenetle(path);
  // Arka plan işleri içeriği değiştirmiş olabilir: her istek güncel içerik hash'iyle başlar.
  hashleriTazele(veri);
  for (const [m, re, fn] of ROTALAR) {
    if (m !== method) continue;
    const eslesme = path.match(re);
    if (eslesme) {
      const yanit = fn(eslesme, query, body);
      hashleriTazele(veri); // uç içeriği değiştirdiyse yanıttaki hash güncel olsun
      return kopya(yanit ?? null);
    }
  }
  throw new ApiError(404, `Uç bulunamadı: ${method} ${path}`);
}
