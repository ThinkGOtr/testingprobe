// MIMARI-SOZLESME §5'teki her uç için türlü istemci.
import type { AcikSorularYaniti } from "./acikSoruTipleri";
import { ApiError, istek } from "./http";
import { oturumDegisinceTemizle } from "../lib/oturumTemizligi";
import {
  bulguUyarla,
  caseKapsamOzetiUyarla,
  caseUyarla,
  denetimiUyarla,
  gereksinimDetayUyarla,
  gereksinimUyarla,
  listeUyarla,
  xrayBaglantiUyarla,
  yayinOnizlemeUyarla,
  yayinSonucuUyarla,
} from "./uyum";
import { bugIcerikCoreBicimi, bugTaslagiUyarla, hataAnaliziUyarla } from "./uyumTriage";
import { nesneMi } from "./uyum";

/** B16: `GET/POST /publish/xray-baglanti` yanıtı. */
export interface XrayBaglantiYaniti {
  hedef: "jira" | "xray";
  baglanti: XrayBaglanti | null;
}

function xrayBaglantiYanitiUyarla(govde: unknown): XrayBaglantiYaniti {
  const g = nesneMi(govde) ? govde : {};
  return { hedef: g.hedef === "xray" ? "xray" : "jira", baglanti: xrayBaglantiUyarla(g.baglanti) };
}
import { dahaFazlaBasligiOku, kodDilleriUyarla, kodUretYanitiUyarla, kurulumPrSonucuUyarla, kontrolKulesiUyarla, kosuDetayUyarla, kosuUyarla, scriptDetayUyarla, scriptListesiUyarla, scriptUyarla } from "./uyumDemoB";
import { bazYanitiUyarla, demoDurumuUyarla, gereksinimBazi } from "./uyumFaz5";
import { caseKalitesiUyarla } from "./uyumCaseKalitesi";
import { projeListesiUyarla } from "./uyumProje";
import { ortamlarUyarla, testOrtamiUyarla } from "./uyumOrtam";
import type { Ortamlar, XrayBaglanti } from "./types";
import type { KurulumParametreleri, KurulumPrSonucu, ProjeListesi } from "./types";
import type { CaseKalitesi } from "./types";
import type { GereksinimGuardGorunumu } from "./types";
import {
  jiraTetikDurumuUyarla,
  kodUretimIsiUyarla,
  otomasyonAyarlariUyarla,
  surumlerUyarla,
  kaynakIsiUyarla,
  testVerileriUyarla,
  testVerisiKaynagiUyarla,
  testVerisiKaynaklariUyarla,
  testVerisiUyarla,
  topluKararUyarla,
} from "./uyumOtomasyon";
import type { VarsayimDogrulamaGirdisi } from "./types";
import type {
  AjanTestiGorunumu,
  AjanUrunleriYaniti,
  BazDegerGirdisi,
  Bulgu,
  BulguKararGirdisi,
  BugKararGirdisi,
  BugTaslagi,
  CaseDenetimGorunumu,
  CaseKapsamOzeti,
  CaseKararGirdisi,
  CaseMetrikleri,
  CaseReviewGorunumu,
  DemoDurumu,
  DenetimYaniti,
  Dil,
  Gereksinim,
  GereksinimDetay,
  ManuelBaz,
  MergeGirdisi,
  RetNedeni,
  HataAnalizi,
  IsYaniti,
  KodDilleri,
  KodUretYaniti,
  ScriptListesi,
  KontrolKulesi,
  Kosu,
  KosuDetay,
  Kullanici,
  CikisYaniti,
  AiprobeHesaplari,
  Platform,
  PullRequest,
  Script,
  ScriptDetay,
  SerbestMetinGirdisi,
  TestCase,
  YayinOnizleme,
  YayinSonucu,
  DerinlestirmeDurumu,
  DerinlestirmeGirdisi,
  DerinlestirmeYaniti,
  UretimGovdesi,
  UretimSecenekleriYaniti,
  JiraTetikDurumu,
  KodUretimIsi,
  OtomasyonAyarAnahtari,
  OtomasyonAyarlari,
  TestVerisi,
  TestVerisiGirdisi,
  TestVerisiGuncelleme,
  TestVerisiKaynagi,
  TestVerisiKaynakGirdisi,
  TestVerisiKaynakGuncelleme,
  KaynakIsi,
  TestVerisiSurumu,
  TopluKararYaniti,
} from "./types";
import { uretimSecenekleriYanitiUyarla } from "../lib/uretimSecenekleri";
import { tur2Uyarla, type Tur2Bilgisi } from "../lib/tasarimModeli";
import { derinlestirmeDurumuUyarla } from "../lib/derinlestirme";
import { caseYardimDurumuUyarla } from "../lib/yeniCase";

import type {
  TasarimModeliKaydi,
  TasarimModeliKararGirdisi,
  TasarimModeliYaniti,
  UretimBaslatGirdisi,
  UretimKipi,
} from "./tasarimModeliTipleri";
import { tasarimModeliKaydiUyarla, tasarimModeliYanitiUyarla } from "./uyumTasarimModeli";
// 012 Ş7 (test kalite doğrulama): tipler ve uyarlayıcılar.
import type {
  CaseOracle,
  IliskiGuncelleme,
  IliskiOlusturma,
  KaliteTaslakYaniti,
  KararTablosuIcerik,
  MetamorfikTuretme,
  KaliteGecisGirdisi,
  KaliteGecisi,
  KararTablolariYaniti,
  KararTablosu,
  KararTablosuGuncelleme,
  MetamorfikIliski,
  OracleKontrolYaniti,
  TabloDegerlendirmesi,
  TabloOrnekleri,
  TestCaseIcerik,
  CaseOlusturGirdisi,
  CaseYardimBaslatYaniti,
  CaseYardimDurumu,
  CaseYardimGirdisi,
  TuretmeGirdisi,
  TuretmeYaniti,
} from "./types";
import {
  degerlendirmeUyarla,
  tabloOrnekleriUyarla,
  iliskiUyarla,
  kaliteTaslakUyarla,
  kararTablolariUyarla,
  kararTablosuUyarla,
  caseOracleYanitiUyarla,
  oracleKontrolUyarla,
  turetmelerUyarla,
  turetmeUyarla,
} from "./uyumKalite";

const yol = (s: string) => encodeURIComponent(s);
/** Gereksinim detayı + Faz 5 baz değeri (alan yoksa eklenmez: "çekirdek sunmuyor"). */
function detayUyarla(ham: Record<string, unknown>): GereksinimDetay {
  const baz = gereksinimBazi(ham);
  return { ...gereksinimDetayUyarla(ham), ...(baz !== undefined ? { manuel_baz: baz } : {}) };
}
/** Baz değer işlemleri gereksinime bağlıdır: gereksinim çekirdekten geliyorsa uç yokken örnek veriye düşülmez. */
const GEREKSINIM_KAYNAGI = ["GET", "/requirements"] as const;
export const HATA_BULUNAMADI = "Hata kaydı bulunamadı: bağlantı geçersiz ya da kayıt silinmiş.";
const nesne = (x: unknown) => (x && typeof x === "object" ? (x as Record<string, unknown>) : {});
/** 202 iş yanıtının kimliği (`job_id`). */
const kimlikAl = (x: unknown): string => {
  const j = nesne(x).job_id ?? nesne(x).id;
  if (typeof j !== "string" || !j) throw new ApiError(500, "Sunucudan beklenmeyen yanıt (iş kimliği yok).");
  return j;
};
/** Case işlemleri case listesine bağlıdır: liste çekirdekten geliyorsa işlem örnek veriye düşmez. */
const CASE_KAYNAGI = ["GET", "/cases"] as const;
/** Script işlemleri (kırarak doğrula, merge) script listesine bağlıdır (gerçek script örnek veriye düşmez). */
const SCRIPT_KAYNAGI = ["GET", "/scripts"] as const;

/** `/prs/{n}/…?depo=`: yalnız varsayılan dışı depoda sorgu eklenir (`''`/yok = varsayılan depo). */
export function prDepoSorgusu(depo: string | null | undefined): { depo?: string } | undefined {
  const d = (depo ?? "").trim();
  return d ? { depo: d } : undefined;
}
/** Onarım işlemi triage sonucuna bağlıdır ("1": herhangi bir kimlik; yol kalıbı ve mock anahtarı ":id" ile eşleşir). */
const HATA_KAYNAGI = ["GET", "/failures/1"] as const;
/** Test verisi işlemleri katalog listesine bağlıdır. */
const TESTVERI_KAYNAGI = ["GET", "/test-data"] as const;
/** Test verisi kaynağı işlemleri kaynak listesine bağlıdır. */
const TESTVERI_KAYNAK_LISTESI = ["GET", "/test-data-sources"] as const;
/** Bug kararı taslak listesine bağlıdır. */
const BUG_KAYNAGI = ["GET", "/bug-drafts"] as const;

export const api = {
  // Oturum
  login: (kullanici_adi: string, parola: string) =>
    istek<Kullanici>("POST", "/auth/login", { govde: { kullanici_adi, parola } }),
  /** AI Probe oturumunda yanıt `redirect` taşır (tüm ürünlerden çıkış sayfası; TEKNIK-TASARIM §8.14). */
  logout: () => istek<CikisYaniti | undefined>("POST", "/auth/logout"),
  me: () => istek<Kullanici>("GET", "/auth/me"),
  // AI Probe ortak girişi (yalnız TP_AUTH_MODE=aiprobe|both; specs/010-aiprobe-sso)
  aiprobeHesaplar: () => istek<AiprobeHesaplari>("GET", "/auth/aiprobe/hesaplar"),
  aiprobeRolSec: (app_user_id: string) =>
    istek<Kullanici & { continue?: string }>("POST", "/auth/aiprobe/rol-sec", { govde: { app_user_id } }),
  aiprobeRolDegistir: (app_user_id: string) =>
    istek<Kullanici>("POST", "/auth/aiprobe/rol-degistir", { govde: { app_user_id } }),
  /** Çok proje (§6.2): kullanıcının projeleri ve seçili proje; `enabled:false` → null. */
  projeler: async (): Promise<ProjeListesi | null> => projeListesiUyarla(await istek<unknown>("GET", "/projeler")),
  /** Seçili projeyi değiştirir (oturum + kullanıcı kaydı); yanıt yeni `/auth/me`. */
  projeDegistir: (pid: string) => istek<Kullanici>("PUT", "/proje", { govde: { pid } }),

  // Gereksinimler
  gereksinimler: async (): Promise<Gereksinim[]> => listeUyarla(await istek<unknown>("GET", "/requirements"), gereksinimUyarla),
  jiradanCek: () => istek<IsYaniti>("POST", "/requirements/sync"),
  serbestMetin: async (g: SerbestMetinGirdisi): Promise<Gereksinim> =>
    gereksinimUyarla(nesne(await istek<unknown>("POST", "/requirements/free-text", { govde: g }))),
  /** Denetçinin salt okunur Guard görünümü (v4.1 §5.4; içerik yok). */
  gereksinimGuard: (id: string) => istek<GereksinimGuardGorunumu>("GET", `/requirements/${yol(id)}/guard`),
  gereksinim: async (id: string): Promise<GereksinimDetay> => detayUyarla(nesne(await istek<unknown>("GET", `/requirements/${yol(id)}`))),
  incelemeBaslat: (id: string) => istek<IsYaniti>("POST", `/requirements/${yol(id)}/review`),
  /** v4.1 §5.4: Guard engelinde içerik değişmeden "Şimdi yeniden kontrol et". */
  guardYenidenKontrol: (id: string) => istek<IsYaniti>("POST", `/requirements/${yol(id)}/guard/yeniden-kontrol`),
  /** v4.1 §5.4, §8.3-8: "İnceleme iste" (yalnız geri bildirim; istisna Agent Probe'da verilir). */
  guardIncelemeIste: (id: string, not?: string) =>
    istek<{ ok?: boolean; feedback_id?: string | null }>("POST", `/requirements/${yol(id)}/guard/inceleme-iste`, { govde: not ? { not } : {} }),
  bulgular: async (id: string): Promise<Bulgu[]> =>
    listeUyarla(await istek<unknown>("GET", `/requirements/${yol(id)}/findings`), bulguUyarla),
  bulguKarari: async (id: string, g: BulguKararGirdisi): Promise<Bulgu> =>
    bulguUyarla(nesne(await istek<unknown>("POST", `/findings/${yol(id)}/decision`, { govde: g }))),
  /** `cakismayiOnayla`: düzeltme bir 'bilinçli fark' kararıyla çelişiyorsa (409) yine de uygula (denetlenir). */
  duzeltmeleriUygula: (id: string, cakismayiOnayla = false) =>
    istek<IsYaniti>("POST", `/requirements/${yol(id)}/apply-doc-fixes`, cakismayiOnayla ? { govde: { cakismayi_onayla: true } } : {}),
  /**
   * Serbest metin gereksinimde PO teyidi (`requirement.po_approve_free_text`). Jira kaynaklı story'de
   * core 410 (`po_onayi_jira`) döner: onay Jira etiketiyle. `icerik_hash` aynen gönderilir (TOCTOU bağı).
   * `cevaplar` (B2): ön inceleme sorularının PO cevapları (soru kimliği → cevap); boş olanlar gitmez.
   */
  poOnayla: async (g: Pick<GereksinimDetay, "id" | "icerik_hash">, cevaplar?: Record<string, string>): Promise<GereksinimDetay> => {
    const dolu = Object.fromEntries(Object.entries(cevaplar ?? {}).filter(([, v]) => v.trim()).map(([k, v]) => [k, v.trim()]));
    const govde = Object.keys(dolu).length > 0 ? { icerik_hash: g.icerik_hash, cevaplar: dolu } : { icerik_hash: g.icerik_hash };
    return detayUyarla(nesne(await istek<unknown>("POST", `/requirements/${yol(g.id)}/po-approve`, { govde })));
  },
  /**
   * Serbest metin gereksinimde PO reddi (`requirement.po_reject_free_text`; pending_po → new).
   * Gerekçe zorunlu; Jira kaynaklı story'de core 410 (`po_onayi_jira`).
   */
  poReddet: async (g: Pick<GereksinimDetay, "id" | "icerik_hash">, gerekce: string): Promise<GereksinimDetay> =>
    detayUyarla(
      nesne(
        await istek<unknown>("POST", `/requirements/${yol(g.id)}/po-reject`, { govde: { gerekce, icerik_hash: g.icerik_hash } }),
      ),
    ),
  /**
   * Üretimi başlatır. `kip` (011 K1) ve `secenekler` (011 K5) gövdede gider (`UretimBaslatGirdisi`);
   * portal kipi her zaman açıkça gönderir. Gövdesiz çağrı core'da tek tur, kayıtlı seçeneklerle.
   */
  caseUret: (id: string, kip?: UretimKipi, secenekler?: UretimGovdesi) => {
    const govde = { ...(secenekler ?? {}), ...(kip ? { kip } : {}) } satisfies Partial<UretimBaslatGirdisi> & UretimGovdesi;
    return istek<IsYaniti>("POST", `/requirements/${yol(id)}/generate-cases`, Object.keys(govde).length ? { govde } : {});
  },
  /** Test tasarım modeli (iki tur, 011 F3): son model + geçmiş özeti. */
  tasarimModeli: async (id: string): Promise<TasarimModeliYaniti> =>
    tasarimModeliYanitiUyarla(await istek<unknown>("GET", `/requirements/${yol(id)}/design-model`, { kaynak: GEREKSINIM_KAYNAGI })),
  /** Modeli yeniden üret (reddedilmiş/onaysız model; 202, asama "model"). */
  tasarimModeliUret: (id: string) => istek<IsYaniti>("POST", `/requirements/${yol(id)}/design-model`, { kaynak: GEREKSINIM_KAYNAGI }),
  /** approve | edit | reject; gövde ekranda görülen içeriğin hash'ini taşır. */
  /** D1/K20: yanıt `tur2` (ya da `tur2_basladi`) taşıyorsa onay tur 2'yi otomatik başlatmıştır; yoksa `tur2: null`. */
  tasarimModeliKarari: async (modelId: string, g: TasarimModeliKararGirdisi): Promise<TasarimModeliKaydi & { tur2: Tur2Bilgisi | null }> => {
    const ham = nesne(await istek<unknown>("POST", `/design-models/${yol(modelId)}/decision`, { govde: g, kaynak: GEREKSINIM_KAYNAGI }));
    return { ...tasarimModeliKaydiUyarla(ham), tur2: tur2Uyarla(ham) };
  },
  /** Üretim formu: kayıtlı son seçenekler, varsayılan ve ek bilgi alanı kataloğu (011 §4.4). */
  uretimSecenekleri: async (id: string): Promise<UretimSecenekleriYaniti> =>
    uretimSecenekleriYanitiUyarla(
      await istek<unknown>("GET", `/requirements/${yol(id)}/generation-options`, { kaynak: GEREKSINIM_KAYNAGI }),
    ),
  /** Derinleştirme (P5 negatif / P6 teknik; K7): mevcut sete ek taslaklar (202). */
  derinlestir: (id: string, g: DerinlestirmeGirdisi) =>
    istek<DerinlestirmeYaniti>("POST", `/requirements/${yol(id)}/deepen`, { govde: g, kaynak: GEREKSINIM_KAYNAGI }),
  derinlestirmeDurumu: async (id: string): Promise<DerinlestirmeDurumu> =>
    derinlestirmeDurumuUyarla(await istek<unknown>("GET", `/requirements/${yol(id)}/deepen`, { kaynak: GEREKSINIM_KAYNAGI })),
  /**
   * Story başına manuel baz değer (Faz 5; analyst | po). Yanıt baz değer ya da gereksinim
   * detayıdır; ikisi de yoksa `undefined` (çağıran detayı yeniden okur).
   */
  bazDegerKaydet: async (id: string, g: BazDegerGirdisi): Promise<ManuelBaz | undefined> =>
    bazYanitiUyarla(await istek<unknown>("PUT", `/requirements/${yol(id)}/baseline`, { govde: g, kaynak: GEREKSINIM_KAYNAGI })),
  bazDegerSil: async (id: string): Promise<ManuelBaz | undefined> =>
    bazYanitiUyarla(await istek<unknown>("DELETE", `/requirements/${yol(id)}/baseline`, { kaynak: GEREKSINIM_KAYNAGI })),

  // Case'ler
  caseler: async (requirementId?: string): Promise<TestCase[]> =>
    listeUyarla(await istek<unknown>("GET", "/cases", { sorgu: { requirement_id: requirementId } }), caseUyarla).sort(
      (a, b) => a.sira_no - b.sira_no,
    ),
  caseKarari: async (id: string, g: CaseKararGirdisi): Promise<TestCase> =>
    caseUyarla(nesne(await istek<unknown>("POST", `/cases/${yol(id)}/decision`, { govde: g, kaynak: CASE_KAYNAGI }))),
  /**
   * "Taslağa al": onaylı/reddedilmiş case'i yeniden taslağa alır (test_case: approved|rejected →
   * draft; core karar ucunda `karar: "reopen"`). Gövde ekranda görülen içeriğin hash'ini taşır.
   */
  caseYenidenAc: async (tc: Pick<TestCase, "id" | "icerik_hash">): Promise<TestCase> =>
    caseUyarla(
      nesne(
        await istek<unknown>("POST", `/cases/${yol(tc.id)}/decision`, {
          govde: { karar: "reopen", icerik_hash: tc.icerik_hash },
          kaynak: CASE_KAYNAGI,
        }),
      ),
    ),
  /**
   * 013 §3.2 toplu karar (012 iki adım): Test Uzmanı `accept` (taslak → ready, "Toplu kabul"), Analist
   * `approve` (ready → approved, "Toplu onayla"). Her öğe ekranda görülen kendi hash'iyle; sunucu
   * görülmeyeni atlar. 1..200 öğe (çağıran böler).
   */
  topluKarar: async (karar: "accept" | "approve", ogeler: Pick<TestCase, "id" | "icerik_hash">[]): Promise<TopluKararYaniti> =>
    topluKararUyarla(
      await istek<unknown>("POST", "/cases/bulk-decision", {
        govde: { karar, ogeler: ogeler.map((c) => ({ case_id: c.id, icerik_hash: c.icerik_hash })) },
        kaynak: CASE_KAYNAGI,
      }),
    ),
  /** Test Uzmanı (taslak) ya da Analist (onaya hazır) case'i ilk kez gördü: review süresi (`review_sure_ms`) sunucuda bu andan ölçülür. */
  caseGoruntulendi: (id: string) => istek<unknown>("POST", `/cases/${yol(id)}/viewed`, { kaynak: CASE_KAYNAGI }),
  /**
   * K20 "Varsayım doğrulandı" (`case.decide`, Test Uzmanı): varsayım doğrulandı; case görülen içeriğiyle
   * (hash) hazır yapılıp `edit` kararıyla kabul edilir (taslak → onaya hazır; Analist son onayı
   * gerekir). Başka atıf kalırsa 422, içerik değiştiyse 409.
   */
  varsayimDogrulandi: async (caseId: string, g: VarsayimDogrulamaGirdisi): Promise<TestCase> =>
    caseUyarla(nesne(await istek<unknown>("POST", `/cases/${yol(caseId)}/assumption-verified`, { govde: g, kaynak: CASE_KAYNAGI }))),
  /**
   * 015 elle case (`case.create`, Test Uzmanı): v3 içerik taslak olarak yazılır (`kanal="manuel"`,
   * `ai_generated=false`). 422 → `ApiError.hatalar` ("alan: mesaj"), 409 → gereksinim uygun değil /
   * süren üretim / aynı içerikte case var. Yanıt `GET /cases/{id}` biçimindedir.
   */
  caseOlustur: async (reqId: string, g: CaseOlusturGirdisi): Promise<TestCase> =>
    caseUyarla(
      nesne(
        await istek<unknown>("POST", `/requirements/${yol(reqId)}/cases`, {
          // §4.4 K8: yeni kapsam öğeleri yalnız varsa gönderilir (eski core alanı tanımaz).
          govde: { icerik: g.icerik, yardim_call_id: g.yardim_call_id ?? null, ...(g.yeni_kapsam_ogeleri?.length ? { yeni_kapsam_ogeleri: g.yeni_kapsam_ogeleri } : {}) },
          kaynak: CASE_KAYNAGI,
        }),
      ),
    ),
  /** 015 asistan yardımı (`case.create`): tek case taslağı üreten iş başlatır (202); hiçbir şey kaydetmez. */
  caseYardimBaslat: async (reqId: string, g: CaseYardimGirdisi): Promise<CaseYardimBaslatYaniti> => ({
    job_id: kimlikAl(
      await istek<unknown>("POST", `/requirements/${yol(reqId)}/case-draft-assist`, {
        govde: {
          talimat: g.talimat,
          ...(g.mevcut_icerik ? { mevcut_icerik: g.mevcut_icerik } : {}),
          ...(g.yeni_kapsam_ogeleri?.length ? { yeni_kapsam_ogeleri: g.yeni_kapsam_ogeleri } : {}),
        },
        kaynak: CASE_KAYNAGI,
      }),
    ),
    durum: "started",
  }),
  /** 015 asistan yardımının durumu; yalnız işi başlatan kullanıcı okur (değilse 404). */
  caseYardimDurumu: async (reqId: string, jobId: string): Promise<CaseYardimDurumu> =>
    caseYardimDurumuUyarla(
      await istek<unknown>("GET", `/requirements/${yol(reqId)}/case-draft-assist/${yol(jobId)}`, { kaynak: CASE_KAYNAGI }),
    ),
  /** §12 ölçümleri (kabul oranı ilk karara göre, AI + review süresi, maliyet). */
  caseMetrikleri: (requirementId: string) =>
    istek<CaseMetrikleri>("GET", `/requirements/${yol(requirementId)}/case-metrics`, { kaynak: CASE_KAYNAGI }),
  /**
   * Kapsam ve açık noktalar özeti (011 §4.4): üretim başına üst listeler + hesaplanan kapsam
   * matrisi + teknik/readiness dağılımı. Yalnız eski şemalı case'i olan gereksinimde `uretimler` boştur.
   */
  caseSummary: async (requirementId: string): Promise<CaseKapsamOzeti | null> =>
    caseKapsamOzetiUyarla(await istek<unknown>("GET", `/requirements/${yol(requirementId)}/case-summary`, { kaynak: CASE_KAYNAGI })),

  /**
   * Onaylı ve hazır case'lerin Türkçe Gherkin'i (011 F8; `text/plain`). Uygun case yoksa 404.
   * Dönüşüm yalnız çekirdektedir; örnek veri katmanı sabit bir örnek döner.
   */
  gherkin: (requirementId: string, yalnizYayinlanan = false) =>
    istek<string>("GET", `/requirements/${yol(requirementId)}/cases.feature`, {
      sorgu: yalnizYayinlanan ? { yalniz_yayinlanan: 1 } : undefined,
      kaynak: CASE_KAYNAGI,
      metin: true,
    }),
  /** P8 review (011 F2): son review + güncel set hash'i + bayat mı. */
  caseReview: (requirementId: string) =>
    istek<CaseReviewGorunumu>("GET", `/requirements/${yol(requirementId)}/case-review`, { kaynak: CASE_KAYNAGI }),
  /** Review'u yeniden çalıştır (`case.generate`, Test Uzmanı; tavsiye niteliğinde). */
  caseReviewCalistir: (requirementId: string) =>
    istek<CaseReviewGorunumu>("POST", `/requirements/${yol(requirementId)}/case-review`, { kaynak: CASE_KAYNAGI }),
  /** Açık sorular (011 K16): güncel setin soruları/varsayımları, PO'ya gönderim durumu ve yanıtı. */
  acikSorular: (requirementId: string) =>
    istek<AcikSorularYaniti>("GET", `/requirements/${yol(requirementId)}/open-questions`, { kaynak: CASE_KAYNAGI }),
  /** "Açık soruları PO'ya gönder" (`case.ask_po`, Analist): gönderilmemiş sorular story'ye tek Jira yorumu olarak gider. */
  acikSorulariGonder: (requirementId: string, varsayimlar = false) =>
    istek<AcikSorularYaniti>("POST", `/requirements/${yol(requirementId)}/open-questions/send`, {
      govde: { varsayimlar },
      kaynak: CASE_KAYNAGI,
    }),
  /** PO yanıtlarını şimdi oku (`case.ask_po` ya da `case.decide`; periyodik sorguyu beklemeden). */
  acikSoruYanitlariniOku: (requirementId: string) =>
    istek<AcikSorularYaniti>("POST", `/requirements/${yol(requirementId)}/open-questions/refresh`, { kaynak: CASE_KAYNAGI }),
  /** P9 denetim (011 F5): son karar, güncel set, yayın kapısı durumu. */
  caseDenetim: (requirementId: string) =>
    istek<CaseDenetimGorunumu>("GET", `/requirements/${yol(requirementId)}/case-audit`, { kaynak: CASE_KAYNAGI }),
  /** "Agent Probe'a gönder" (`case.approve`, Analist). */
  caseDenetimGonder: (requirementId: string) =>
    istek<CaseDenetimGorunumu>("POST", `/requirements/${yol(requirementId)}/case-audit`, { kaynak: CASE_KAYNAGI }),

  // Yayın
  yayinOnizleme: async (requirementId: string): Promise<YayinOnizleme> =>
    yayinOnizlemeUyarla(await istek<unknown>("GET", "/publish/preview", { sorgu: { requirement_id: requirementId } })),
  yayinla: async (caseIds: string[]): Promise<YayinSonucu & { job_id?: string | null }> =>
    yayinSonucuUyarla(await istek<unknown>("POST", "/publish", { govde: { case_ids: caseIds }, kaynak: CASE_KAYNAGI })),
  /** B16: son Xray bağlantı kontrolü (önbellek; yoksa `baglanti: null`). Jira hedefinde `hedef: "jira"`. */
  xrayBaglanti: async (): Promise<XrayBaglantiYaniti> => xrayBaglantiYanitiUyarla(await istek<unknown>("GET", "/publish/xray-baglanti")),
  /** B16: Xray kimlik doğrulama denemesi (worker işi). `yenile` yoksa son 60 sn'lik sonuç döner. */
  xrayBaglantiTest: async (yenile = false): Promise<XrayBaglantiYaniti> =>
    xrayBaglantiYanitiUyarla(await istek<unknown>("POST", "/publish/xray-baglanti", { sorgu: yenile ? { yenile: "true" } : undefined })),

  // Kod üretimi
  /**
   * 009 §2.9: `platform` (web | android | ios | windows; varsayılan web). Aynı case için platform başına ayrı script/PR.
   * 011 §2.3: `dil` yalnız kullanıcı elle seçtiyse gönderilir (core `dil_kaynagi="secildi"` yazar);
   * gönderilmezse core repodan algılanan dili kullanır. Alan yokken gövde 011 öncesiyle aynıdır.
   */
  kodUret: async (caseIds: string[], platform: Platform = "web", dil?: Dil | null): Promise<KodUretYaniti> =>
    kodUretYanitiUyarla(await istek<unknown>("POST", "/code/generate", { govde: { case_ids: caseIds, platform, ...(dil ? { dil } : {}) } })),
  /**
   * 011 §2.3: platformun dil seçenekleri ve repodan algılanan dil. Uç yoksa (011 öncesi core) `null`:
   * dil seçici çizilmez, üretim bugünkü gibi sürer. Script'ler çekirdekten geliyorsa örnek veriye düşülmez.
   */
  kodDilleri: async (platform: Platform): Promise<KodDilleri | null> => {
    try {
      return kodDilleriUyarla(await istek<unknown>("GET", "/code/languages", { sorgu: { platform }, kaynak: SCRIPT_KAYNAGI }), platform);
    } catch (e) {
      // 501: uç yok (011 öncesi core). 403: uç yalnız `code.generate` iznine açık (011 K-T8, 012); üretim
      // yetkisi olmayan rol seçiciyi zaten kullanamaz — seçici sessizce gizlenir.
      if (e instanceof ApiError && (e.status === 501 || e.status === 403)) return null;
      throw e;
    }
  },
  /**
   * 014 müşteri CI kurulum PR'ı (`code.ci_setup`: Sistem Yöneticisi, Otomasyon Mühendisi). `onizle`: forge'a
   * yazmadan plan. core işi worker'da yapar; 202 → `durum: "suruyor"`. Kurulum dalında açık PR varsa yenisi
   * açılmaz (`mevcut`). Boş parametreler gönderilmez (core varsayılanı).
   */
  kurulumPrAc: async (platform: "android" | "ios", dil: "kotlin" | "swift", parametreler: KurulumParametreleri, onizle = false): Promise<KurulumPrSonucu> => {
    const dolu = Object.fromEntries(Object.entries(parametreler).filter(([, v]) => v !== undefined && v !== null && !(typeof v === "string" && v.trim() === "")));
    return kurulumPrSonucuUyarla(await istek<unknown>("POST", "/code/ci-setup", { govde: { platform, dil, onizle, parametreler: dolu }, kaynak: SCRIPT_KAYNAGI }));
  },
  scriptler: async (): Promise<Script[]> => listeUyarla(await istek<unknown>("GET", "/scripts"), scriptUyarla),
  /** `GET /scripts` + liste sınırına ulaşıldı mı (core en yeni 200 kayıt; QA-Y4). */
  scriptListesi: async (): Promise<ScriptListesi> => {
    let dahaFazla: boolean | null = null;
    const govde = await istek<unknown>("GET", "/scripts", { basliklar: (h) => (dahaFazla = dahaFazlaBasligiOku(h)) });
    return scriptListesiUyarla(govde, dahaFazla);
  },
  script: async (id: string): Promise<ScriptDetay> => scriptDetayUyarla(nesne(await istek<unknown>("GET", `/scripts/${yol(id)}`))),
  kirarakDogrula: (id: string) => istek<IsYaniti>("POST", `/scripts/${yol(id)}/break-verify`, { kaynak: SCRIPT_KAYNAGI }),
  /** `pr`: incelenen PR; içerik hash'i ve head sha'sı merge'e bağlanır. */
  /**
   * İnsan onaylı merge. core merge'i iş olarak yapar (`codegen.merge`; 202 `{job_id, durum, mesaj}`)
   * ya da PR'ı döner; ikisi de `{number, birlesti, mesaj}`'a indirgenir. "Birleştirildi" yalnızca
   * yanıt PR'ın merged olduğunu söylüyorsa denir; iş kuyruğa alındıysa SSE `pr.merged` beklenir.
   */
  /** Geride kalan bot PR dalını main'e taşır (`codegen.update_branch`; 202). */
  /**
   * Platform başına depo: PR numarası yalnız depo içinde tekil olduğundan PR eylemleri `?depo=` taşır
   * (`depo` = PR'ın `depo` alanı; `''`/yok = varsayılan depo, sorgu hiç eklenmez — eski core ile birebir).
   */
  prDaliGuncelle: (number: number, depo?: string | null) =>
    istek<IsYaniti>("POST", `/prs/${number}/update-branch`, { sorgu: prDepoSorgusu(depo), kaynak: SCRIPT_KAYNAGI }),
  /** Script review reddi: değişiklik iste / reddet (ret nedeni sabit taksonomiden). */
  prReview: (
    number: number,
    g: { karar: "degisiklik_iste" | "reddet"; ret_nedeni: RetNedeni; icerik_hash: string; head_sha: string; not?: string | null },
    depo?: string | null,
  ) => istek<unknown>("POST", `/prs/${number}/review`, { govde: g, sorgu: prDepoSorgusu(depo), kaynak: SCRIPT_KAYNAGI }),
  prBirlestir: async (pr: Pick<PullRequest, "number" | "depo"> & MergeGirdisi): Promise<{ number: number; birlesti: boolean; mesaj: string }> => {
    const g = nesne(
      await istek<unknown>("POST", `/prs/${pr.number}/merge`, {
        govde: { icerik_hash: pr.icerik_hash, head_sha: pr.head_sha, ...(pr.onay_notu ? { onay_notu: pr.onay_notu } : {}) },
        sorgu: prDepoSorgusu(pr.depo),
        kaynak: SCRIPT_KAYNAGI,
      }),
    );
    const ham = nesne(g.pr).number !== undefined ? nesne(g.pr) : g;
    const birlesti = ham.durum === "merged" || ham.state === "merged" || g.durum === "merged";
    const mesaj = typeof g.mesaj === "string" && g.mesaj
      ? g.mesaj
      : birlesti
        ? `PR #${pr.number} birleştirildi.`
        : `PR #${pr.number} için merge isteği alındı; forge birleştirince ekran güncellenir.`;
    return { number: pr.number, birlesti, mesaj };
  },

  // CI ve koşular
  /** deploy | nightly: Otomasyon Mühendisi; manual: Otomasyon Mühendisi + Geliştirici (prod'da developer 403). */
  /**
   * `ortam`: test ortamı kimliği (`GET /environments`). Verilmezse gövdeye hiç yazılmaz ve core projenin
   * varsayılan ortamını kullanır (ortamı olmayan projede istek eskisiyle birebir).
   */
  ciTetikle: async (
    tetik: "deploy" | "nightly" | "manual" | "sauce",
    ortam?: string | null,
    /** iOS duman koşusu: `{platform: "ios", kapsam: "duman"}` (yalnız `manual`). */
    secenek?: { platform: "ios"; kapsam: "duman" },
  ): Promise<IsYaniti> => {
    const govde = { tetik, ...(ortam === undefined ? {} : { ortam }), ...(secenek ?? {}) };
    const y = await istek<IsYaniti>("POST", "/ci/trigger", { govde });
    if (y && typeof y === "object" && "test_ortami" in y) return { ...y, test_ortami: testOrtamiUyarla((y as { test_ortami?: unknown }).test_ortami) };
    return y;
  },
  /** `ortam`: ortam kimliği ya da `-` (ortamsız koşular); verilmezse tümü. */
  kosular: async (ortam?: string | null): Promise<Kosu[]> =>
    listeUyarla(await istek<unknown>("GET", "/runs", ortam ? { sorgu: { ortam } } : undefined), kosuUyarla),
  /** UX IA-15: koşu listesinin sayfası (en yeniden eskiye; `offset` > 0 sabitlenen kanıtı içermez). */
  kosuSayfasi: async (sayfa: { ortam?: string | null; offset: number; limit: number }): Promise<Kosu[]> =>
    listeUyarla(
      await istek<unknown>("GET", "/runs", {
        sorgu: { ...(sayfa.ortam ? { ortam: sayfa.ortam } : {}), offset: sayfa.offset, limit: sayfa.limit },
        kaynak: ["GET", "/runs"],
      }),
      kosuUyarla,
    ),
  /** Projenin test ortamları (`run.read`). */
  ortamlar: async (): Promise<Ortamlar> => ortamlarUyarla(await istek<unknown>("GET", "/environments")),
  kosu: async (id: string): Promise<KosuDetay> => kosuDetayUyarla(nesne(await istek<unknown>("GET", `/runs/${yol(id)}`))),

  /** Triage sonuçları listesi (`GET /failures`, limit ≤200; core her satırı tekil görünümle döner). */
  hatalar: async (sorgu: { script_id?: string; sinif?: string; kaynak?: string; limit?: number } = {}): Promise<HataAnalizi[]> =>
    listeUyarla(await istek<unknown>("GET", "/failures", { sorgu: { limit: 200, ...sorgu } }), hataAnaliziUyarla),

  // Triage
  /**
   * Triage sonucu. Locator önerisinde onarım başladıysa repair şeridinin kaydı (`GET /failures/{id}/fix`:
   * AST koruması, etkilenen testler, PR) öneriyle birleştirilir; uç yoksa/onarım yoksa triage önerisi kalır.
   */
  hata: async (id: string): Promise<HataAnalizi> => {
    let ham: Record<string, unknown>;
    try {
      ham = nesne(await istek<unknown>("GET", `/failures/${yol(id)}`));
    } catch (e) {
      // Geçersiz kimlik (core 422: pydantic UUID metni) ya da yok (404): "bulunamadı" (ham doğrulama metni gösterilmez).
      // Dönüşen hata son hata kaydının kimliğini taşır (asistan bağlamı aynı kayda bağlanır).
      if (e instanceof ApiError && (e.status === 422 || e.status === 404)) {
        throw new ApiError(404, HATA_BULUNAMADI, { kod: e.kod, method: e.method, yol: e.yol, kayitId: e.kayitId });
      }
      throw e;
    }
    const oneri = nesne(ham.oneri);
    // Core triage yanıtı onarım kaydını zaten `oneri`ye katar (`script_durumu`) ve `oneri_durumu` taşır:
    // o zaman ayrı `GET /fix` gereksizdir (onarım yokken 404 → konsol hatası). Yalnızca eski biçimde çağrılır.
    const birlesik = "script_durumu" in oneri || typeof ham.oneri_durumu === "string";
    if (oneri.tur === "locator_fix" && !nesneMi(oneri.pr) && !birlesik) {
      try {
        const fix = nesne(await istek<unknown>("GET", `/failures/${yol(id)}/fix`, { kaynak: HATA_KAYNAGI }));
        const dolu = Object.fromEntries(Object.entries(fix).filter(([, v]) => v !== null && v !== undefined && !(Array.isArray(v) && v.length === 0)));
        ham.oneri = { ...oneri, ...dolu };
      } catch {
        /* onarım başlamadı (404) ya da uç yok: triage önerisi gösterilir */
      }
    }
    return hataAnaliziUyarla(ham);
  },
  /**
   * Locator onarım PR'ı (engineer): core `FailureToFix` işi → AST koruması → etkilenen tüm testlerde
   * yerel kontrol → bot PR (202). Kaynağı (triage sonucu) çekirdekteyse uç yokken örnek veriye düşülmez.
   */
  onarimPrAc: (id: string) => istek<IsYaniti>("POST", `/failures/${yol(id)}/fix`, { kaynak: HATA_KAYNAGI }),

  // Bug taslakları
  bugTaslaklari: async (): Promise<BugTaslagi[]> => listeUyarla(await istek<unknown>("GET", "/bug-drafts"), bugTaslagiUyarla),
  bugTaslagi: async (id: string): Promise<BugTaslagi> => bugTaslagiUyarla(nesne(await istek<unknown>("GET", `/bug-drafts/${yol(id)}`))),
  /** Test Uzmanı kararı → `publish_bug` (yeni kayıt / mevcut kayda bağla) ya da ret; içerik hash'ine bağlı. */
  /** Mükerrer aramasını ve AI taslağını yeniden hazırla (tester; 202). */
  bugHazirla: (id: string) => istek<IsYaniti>("POST", `/bug-drafts/${yol(id)}/prepare`, { kaynak: BUG_KAYNAGI }),
  /** Onaylı taslağın Jira yayınını yeniden dene (tester). */
  bugYayiniYinele: async (id: string): Promise<BugTaslagi> =>
    bugTaslagiUyarla(nesne(await istek<unknown>("POST", `/bug-drafts/${yol(id)}/publish`, { kaynak: BUG_KAYNAGI }))),
  bugKarari: async (id: string, g: BugKararGirdisi): Promise<BugTaslagi> => {
    const govde = g.icerik ? { ...g, icerik: bugIcerikCoreBicimi(g.icerik) } : g;
    const y = await istek<unknown>("POST", `/bug-drafts/${yol(id)}/decision`, { govde, kaynak: BUG_KAYNAGI });
    const n = nesne(y);
    // Core taslağı ya da 202 `{job_id, durum, taslak?}` döndürebilir: taslak yoksa yeniden okunur.
    if (n.id !== undefined && n.icerik !== undefined) return bugTaslagiUyarla(n);
    if (nesneMi(n.taslak)) return bugTaslagiUyarla(n.taslak);
    return bugTaslagiUyarla(nesne(await istek<unknown>("GET", `/bug-drafts/${yol(id)}`)));
  },

  // Kontrol Kulesi ve denetim
  /** `ortam`: koşu tabanlı ölçüleri (geçme oranı, günlük eğilim, flaky, son koşular) o ortama süzer. */
  kontrolKulesi: async (ortam?: string | null): Promise<KontrolKulesi> =>
    kontrolKulesiUyarla(await istek<unknown>("GET", "/control-tower", ortam ? { sorgu: { ortam } } : undefined)),
  /** K21 Case kalitesi; `requirementId` verilirse yalnız o gereksinim. Eski core'da 404 (bölüm gizlenir). */
  caseKalitesi: async (requirementId?: string): Promise<CaseKalitesi> =>
    caseKalitesiUyarla(
      await istek<unknown>("GET", "/control-tower/case-quality", { sorgu: requirementId ? { requirement_id: requirementId } : undefined }),
    ),
  /**
   * Denetim olayları (yeniden eskiye, core sayfası 100). `oncesi`: önceki sayfanın `sonraki` imleci
   * (core `before_id`); sonraki sayfalarda zincir yeniden doğrulanmaz.
   */
  denetim: async (dogrula = true, oncesi?: string | null): Promise<DenetimYaniti> =>
    denetimiUyarla(await istek<unknown>("GET", "/audit", { sorgu: { verify: dogrula, before_id: oncesi ?? undefined } })),

  // Agent Probe: AI ajan ürünleri ve ajan testi talepleri (011 F6; bu sürümde simülasyon)
  ajanUrunleri: () => istek<AjanUrunleriYaniti>("GET", "/agent-probe/products"),
  ajanTesti: (id: string) => istek<AjanTestiGorunumu>("GET", `/requirements/${yol(id)}/agent-test`),
  /**
   * D4: talebin sonucunu işletip görünümü döndürür (`POST …/agent-test/refresh`). Uç yoksa (eski
   * core: 404/405, uç listesinde yok: 501) eski `GET …/agent-test` ile devam edilir.
   */
  ajanTestiYenile: async (id: string): Promise<AjanTestiGorunumu> => {
    try {
      return await istek<AjanTestiGorunumu>("POST", `/requirements/${yol(id)}/agent-test/refresh`, {
        kaynak: ["GET", `/requirements/${yol(id)}/agent-test`],
      });
    } catch (e) {
      if (e instanceof ApiError && [404, 405, 501].includes(e.status)) return api.ajanTesti(id);
      throw e;
    }
  },
  ajanUrunuBagla: (id: string, urunKodu: string | null) =>
    istek<AjanTestiGorunumu>("PUT", `/requirements/${yol(id)}/agent-product`, { govde: { urun_kodu: urunKodu } }),
  ajanTestiBaslat: (id: string) => istek<AjanTestiGorunumu>("POST", `/requirements/${yol(id)}/agent-test`),

  // Test verisi kataloğu (013 §3.3)
  testVerileri: async (): Promise<TestVerisi[]> => testVerileriUyarla(await istek<unknown>("GET", "/test-data")),
  testVerisiEkle: async (g: TestVerisiGirdisi): Promise<TestVerisi> =>
    testVerisiUyarla(nesne(await istek<unknown>("POST", "/test-data", { govde: g, kaynak: TESTVERI_KAYNAGI }))),
  testVerisiGuncelle: async (id: string, g: TestVerisiGuncelleme): Promise<TestVerisi> =>
    testVerisiUyarla(nesne(await istek<unknown>("PUT", `/test-data/${yol(id)}`, { govde: g, kaynak: TESTVERI_KAYNAGI }))),
  /** 409: sürüm uyuşmazlığı ya da atıf yapan etkin case var (`ApiError.govde` listeyi taşır). */
  testVerisiSil: (id: string, beklenen_surum: number) =>
    istek<unknown>("DELETE", `/test-data/${yol(id)}`, { sorgu: { beklenen_surum }, kaynak: TESTVERI_KAYNAGI }),
  testVerisiGecmisi: async (id: string): Promise<TestVerisiSurumu[]> =>
    surumlerUyarla(await istek<unknown>("GET", `/test-data/${yol(id)}/history`, { kaynak: TESTVERI_KAYNAGI })),
  /** Veritabanı kaynakları (SELECT → katalog kayıtları); okuma `case.read`, gerisi `testdata.manage`. */
  testVerisiKaynaklari: async (): Promise<TestVerisiKaynagi[]> =>
    testVerisiKaynaklariUyarla(await istek<unknown>("GET", "/test-data-sources")),
  /** 409: grup zaten var; 422: tanım/sorgu muhafızı reddi (`detail` Türkçe). */
  testVerisiKaynagiEkle: async (g: TestVerisiKaynakGirdisi): Promise<TestVerisiKaynagi> =>
    testVerisiKaynagiUyarla(nesne(await istek<unknown>("POST", "/test-data-sources", { govde: g, kaynak: TESTVERI_KAYNAK_LISTESI }))),
  /** Grup değişmez; 409 sürüm uyuşmazlığı, 422 "Değişiklik yok". */
  testVerisiKaynagiGuncelle: async (id: string, g: TestVerisiKaynakGuncelleme): Promise<TestVerisiKaynagi> =>
    testVerisiKaynagiUyarla(
      nesne(await istek<unknown>("PUT", `/test-data-sources/${yol(id)}`, { govde: g, kaynak: TESTVERI_KAYNAK_LISTESI })),
    ),
  /** Kaynağın katalog kayıtları silinmez (elle girilmiş kayıt olur). */
  testVerisiKaynagiSil: (id: string, beklenen_surum: number) =>
    istek<unknown>("DELETE", `/test-data-sources/${yol(id)}`, { sorgu: { beklenen_surum }, kaynak: TESTVERI_KAYNAK_LISTESI }),
  /** Kaydedilmemiş tanımı worker'da çalıştırır (202); sonuç `testVerisiKaynakIsi` ile izlenir. */
  testVerisiKaynagiOnizle: async (g: TestVerisiKaynakGirdisi): Promise<string> =>
    kimlikAl(await istek<unknown>("POST", "/test-data-sources/preview", { govde: g, kaynak: TESTVERI_KAYNAK_LISTESI })),
  /** `kaynak_id` yoksa tüm kaynaklar yenilenir (202). */
  testVerisiKaynaklariniYenile: async (kaynak_id?: string): Promise<string> =>
    kimlikAl(
      await istek<unknown>("POST", "/test-data-sources/refresh", { govde: kaynak_id ? { kaynak_id } : {}, kaynak: TESTVERI_KAYNAK_LISTESI }),
    ),
  testVerisiKaynakIsi: async (jobId: string): Promise<KaynakIsi> =>
    kaynakIsiUyarla(nesne(await istek<unknown>("GET", `/test-data-sources/jobs/${yol(jobId)}`, { kaynak: TESTVERI_KAYNAK_LISTESI }))),

  // Otomasyon ayarları ve Jira tetiği (013 §3.1, §3.4)
  otomasyonAyarlari: async (): Promise<OtomasyonAyarlari> => otomasyonAyarlariUyarla(await istek<unknown>("GET", "/automation-settings")),
  /** Kısmi nesne; yanıt güncel tüm ayarlardır. */
  otomasyonAyariKaydet: async <K extends OtomasyonAyarAnahtari>(
    anahtar: K,
    deger: Partial<Omit<OtomasyonAyarlari[K], "guncelleyen" | "guncelleme">>,
  ): Promise<OtomasyonAyarlari> =>
    otomasyonAyarlariUyarla(
      await istek<unknown>("PUT", `/automation-settings/${yol(anahtar)}`, { govde: deger, kaynak: ["GET", "/automation-settings"] }),
    ),
  /** Toplu onayın kod üretimi işi (`otomatik_kod.job_id`); case başına sonuç. */
  kodUretimIsi: async (jobId: string): Promise<KodUretimIsi> =>
    kodUretimIsiUyarla(await istek<unknown>("GET", `/automation/codegen-jobs/${yol(jobId)}`), jobId),
  jiraTetikDurumu: async (): Promise<JiraTetikDurumu> => jiraTetikDurumuUyarla(await istek<unknown>("GET", "/automation/jira-trigger")),

  // Sunum
  /** jira-sim'de story durumunu değiştirir (yalnız demo/sim; gerçek Jira'da 409). */
  demoJiraDurumu: (jira_key: string, durum: string) =>
    demoOnbellegiDegisti(istek<{ mesaj?: string; jira_key?: string; durum?: string; degisti?: boolean } | undefined>("POST", "/demo/jira-status", { govde: { jira_key, durum } })),
  demoKir: () => demoOnbellegiDegisti(istek<IsYaniti>("POST", "/demo/break-locator")),
  demoSifirla: () => demoOnbellegiDegisti(istek<IsYaniti>("POST", "/demo/reset")),
  /**
   * Forge main / çalışan demo uygulaması eşleşmesi (salt okuma). Uç yavaştır (forge + uygulama
   * yoklaması, 3–8 sn) ve kabuk, akış kanıtları, sayfalar aynı anda ister: yanıt
   * `DEMO_DURUMU_TTL_MS` boyunca paylaşılır (eş zamanlı istekler tek isteğe iner; sayfa yenilense de
   * oturum deposundan okunur). `taze`: önbelleği atlar (Demo kontrolleri, demo olayından sonra).
   */
  demoDurumu: (taze = false): Promise<DemoDurumu> => demoDurumuOku(taze),

  // ---- 012 Ş7: karar tabloları, ilişkiler, beklenen sonuç kontrolü (specs/012 ANALIZ §6)
  /** Tablolar + ilişkiler + son taslak işi. `tumu`: yerini yenisi alanlar da gelir. */
  kararTablolari: async (requirementId: string, tumu = false): Promise<KararTablolariYaniti> =>
    kararTablolariUyarla(await istek<unknown>("GET", `/requirements/${yol(requirementId)}/decision-tables`, { sorgu: { tumu: tumu ? "true" : "false" }, kaynak: KALITE_KAYNAGI })),
  /** AI taslağı işi (analyst; 202). Bir taslak işi sürerken aynı iş döner. */
  kararTablosuTaslagiUret: async (requirementId: string): Promise<KaliteTaslakYaniti> =>
    kaliteTaslakUyarla(await istek<unknown>("POST", `/requirements/${yol(requirementId)}/decision-tables/draft`, { kaynak: KALITE_KAYNAGI })),
  /** Elle tablo (analyst; 201). İçerik verilmezse boş varsayılan. */
  kararTablosuEkle: async (requirementId: string, icerik?: KararTablosuIcerik): Promise<KararTablosu> =>
    kararTablosuUyarla(await istek<unknown>("POST", `/requirements/${yol(requirementId)}/decision-tables`, { govde: icerik ? { icerik } : {}, kaynak: KALITE_KAYNAGI })),
  /** İçerik güncelle (yalnız `draft`); 409 `onay_hash_uyusmuyor` / `cakisma`, 422 `karar_tablosu_gecersiz` (`ApiError.hatalar`). */
  kararTablosuKaydet: async (id: string, g: KararTablosuGuncelleme): Promise<KararTablosu> =>
    kararTablosuUyarla(await istek<unknown>("PUT", `/decision-tables/${yol(id)}`, { govde: g, kaynak: KALITE_KAYNAGI })),
  /** submit `{icerik_hash?}` · withdraw / reopen gövdesiz (analyst) · approve `{icerik_hash, gerekce?}` · request-changes `{icerik_hash, gerekce}` (po). */
  kararTablosuGecis: async (id: string, gecis: KaliteGecisi, g: KaliteGecisGirdisi = {}): Promise<KararTablosu> =>
    kararTablosuUyarla(await istek<unknown>("POST", `/decision-tables/${yol(id)}/${gecis}`, { ...gecisGovdesi(gecis, g), kaynak: KALITE_KAYNAGI })),
  /** "Örnekle dene" (herkes; kayıt yok). `icerik` verilirse kaydedilmemiş içerik değerlendirilir. */
  kararTablosuDene: async (id: string, girdiler: Record<string, string | number | boolean>, icerik?: KararTablosuIcerik): Promise<TabloDegerlendirmesi> =>
    degerlendirmeUyarla(await istek<unknown>("POST", `/decision-tables/${yol(id)}/evaluate`, { govde: { girdiler, ...(icerik ? { icerik } : {}) }, kaynak: KALITE_KAYNAGI })),
  /** Sınır değerlerinden örnek ızgarası (R2 `GET /decision-tables/{id}/ornekler`; kayıt yok). */
  kararTablosuOrnekleri: async (id: string): Promise<TabloOrnekleri> =>
    tabloOrnekleriUyarla(await istek<unknown>("GET", `/decision-tables/${yol(id)}/ornekler`, { kaynak: KALITE_KAYNAGI })),
  /** Elle ilişki (analyst; 201). */
  iliskiEkle: async (requirementId: string, g: IliskiOlusturma): Promise<MetamorfikIliski> =>
    iliskiUyarla(await istek<unknown>("POST", `/requirements/${yol(requirementId)}/relations`, { govde: g, kaynak: KALITE_KAYNAGI })),
  iliskiKaydet: async (id: string, g: IliskiGuncelleme): Promise<MetamorfikIliski> =>
    iliskiUyarla(await istek<unknown>("PUT", `/relations/${yol(id)}`, { govde: g, kaynak: KALITE_KAYNAGI })),
  iliskiGecis: async (id: string, gecis: KaliteGecisi, g: KaliteGecisGirdisi = {}): Promise<MetamorfikIliski> =>
    iliskiUyarla(await istek<unknown>("POST", `/relations/${yol(id)}/${gecis}`, { ...gecisGovdesi(gecis, g), kaynak: KALITE_KAYNAGI })),
  /** Gereksinimin ilişki türetme kayıtları (başarılı ve atlanan). */
  metamorfikTuretmeler: async (requirementId: string): Promise<MetamorfikTuretme[]> =>
    turetmelerUyarla(await istek<unknown>("GET", `/requirements/${yol(requirementId)}/metamorphic-derivations`, { kaynak: KALITE_KAYNAGI })),
  /** Onaylı ilişkiden deterministik ek case (analyst): türetilen / atlanan liste. */
  ekCaseTuret: async (requirementId: string, g: TuretmeGirdisi): Promise<TuretmeYaniti> =>
    turetmeUyarla(await istek<unknown>("POST", `/requirements/${yol(requirementId)}/metamorphic-cases`, { govde: g, kaynak: KALITE_KAYNAGI })),
  /** Kontrol sonucu: güncel içerik ya da (`icerikHash` verilirse) önerilen içerik; kayıt yoksa null. */
  caseOracle: async (id: string, icerikHash?: string): Promise<CaseOracle | null> =>
    caseOracleYanitiUyarla(await istek<unknown>("GET", `/cases/${yol(id)}/oracle`, { sorgu: { icerik_hash: icerikHash }, kaynak: CASE_KAYNAGI })),
  /** Önerilen (düzeltme formundaki) içerik için kontrol ister (analyst; 202). Sonuç `oracle.checked` ile gelir. */
  caseOracleKontrol: async (id: string, icerik?: TestCaseIcerik): Promise<OracleKontrolYaniti> =>
    oracleKontrolUyarla(await istek<unknown>("POST", `/cases/${yol(id)}/oracle-check`, { govde: icerik ? { icerik } : {}, kaynak: CASE_KAYNAGI })),
};
/** withdraw / reopen gövdesizdir; diğer geçişler görülen hash'i (ve gerekçeyi) taşır. */
/** withdraw gövdesiz; reopen yalnız "Tablo yanlış" yolunda `{icerik_hash, gerekce, case_id}` taşır (u2 N5), yoksa gövdesiz. */
const gecisGovdesi = (gecis: KaliteGecisi, g: KaliteGecisGirdisi) =>
  gecis === "withdraw" || (gecis === "reopen" && !g.gerekce) ? {} : { govde: g };
/** Karar tablosu / ilişki işlemleri tablo listesine bağlıdır (liste çekirdekten geliyorsa işlem örnek veriye düşmez). */
const KALITE_KAYNAGI = ["GET", "/requirements/1/decision-tables"] as const;

export type Api = typeof api;

// ---------------------------------------------------------------- 012/Ş8: ekilmiş hata koşusu (ANALIZ §4.6)
// Ayrı nesne (`api`'ye dokunmadan): Ş7 ile aynı dosyaya ekleme yapılırken çakışmasın.
// ---- /demo/status önbelleği (görev: her sayfada 3–8 sn'lik çağrı)
/** `/demo/status` yanıtının paylaşıldığı süre. */
export const DEMO_DURUMU_TTL_MS = 60_000;
const DEMO_DURUMU_ANAHTARI = "tp.demoDurumu";
let demoDurumuKaydi: { zaman: number; soz: Promise<DemoDurumu> } | null = null;

function demoDurumuDeposu(): { zaman: number; veri: unknown } | null {
  try {
    const ham = sessionStorage.getItem(DEMO_DURUMU_ANAHTARI);
    if (!ham) return null;
    const k = JSON.parse(ham) as { zaman?: unknown; veri?: unknown };
    return typeof k.zaman === "number" ? { zaman: k.zaman, veri: k.veri } : null;
  } catch {
    return null;
  }
}

function demoDurumuOku(taze: boolean): Promise<DemoDurumu> {
  const simdi = Date.now();
  if (!taze) {
    if (demoDurumuKaydi && simdi - demoDurumuKaydi.zaman < DEMO_DURUMU_TTL_MS) return demoDurumuKaydi.soz;
    const d = demoDurumuDeposu();
    if (d && simdi - d.zaman >= 0 && simdi - d.zaman < DEMO_DURUMU_TTL_MS) {
      const soz = Promise.resolve(demoDurumuUyarla(d.veri));
      demoDurumuKaydi = { zaman: d.zaman, soz };
      return soz;
    }
  }
  const soz = istek<unknown>("GET", "/demo/status").then((ham) => {
    try {
      sessionStorage.setItem(DEMO_DURUMU_ANAHTARI, JSON.stringify({ zaman: simdi, veri: ham }));
    } catch {
      /* depo yoksa yalnız bellekte */
    }
    return demoDurumuUyarla(ham);
  });
  const kayit = { zaman: simdi, soz };
  demoDurumuKaydi = kayit;
  // Hata önbellekte tutulmaz: sonraki çağrı yeniden dener.
  soz.catch(() => {
    if (demoDurumuKaydi === kayit) demoDurumuKaydi = null;
  });
  return soz;
}

/** `/demo/status` önbelleğini siler (oturum değişimi, demo yazımı, testler). */
export function demoDurumuOnbeleginiTemizle(): void {
  demoDurumuKaydi = null;
  try {
    sessionStorage.removeItem(DEMO_DURUMU_ANAHTARI);
  } catch {
    /* yoksay */
  }
}
oturumDegisinceTemizle(demoDurumuOnbeleginiTemizle);

function demoOnbellegiDegisti<T>(p: Promise<T>): Promise<T> {
  demoDurumuOnbeleginiTemizle();
  return p.finally(demoDurumuOnbeleginiTemizle);
}

import { hataKataloguUyarla, hataKosusuDetayUyarla, hataKosusuKimligi, hataKosusuUyarla } from "./uyumKule";
import type { HataKatalogOgesi, HataKosusu, HataKosusuDetay, HataKosusuGirdisi } from "./types";

/** Koşu işlemleri koşu listesine bağlıdır: liste çekirdekten geliyorsa işlem örnek veriye düşmez. */
const HATA_KOSUSU_KAYNAGI = ["GET", "/fault-runs"] as const;
/** core 409 kodu: süren bir ekilmiş hata koşusu varken yenisi başlatılamaz. */
export const HATA_KOSUSU_SURUYOR = "hata_kosusu_suruyor";

export const hataKosusuApi = {
  /** `GET /fault-runs/catalog` → hata kataloğu (kod, ad, tür, açıklama). */
  katalog: async (): Promise<HataKatalogOgesi[]> =>
    hataKataloguUyarla(await istek<unknown>("GET", "/fault-runs/catalog", { kaynak: HATA_KOSUSU_KAYNAGI })),
  /** `GET /fault-runs?limit=` → son koşular (yeniden eskiye). */
  liste: async (limit = 5): Promise<HataKosusu[]> =>
    listeUyarla(await istek<unknown>("GET", "/fault-runs", { sorgu: { limit } }), hataKosusuUyarla),
  /** `GET /fault-runs/{id}` → koşu + adımlar. */
  detay: async (id: string): Promise<HataKosusuDetay> =>
    hataKosusuDetayUyarla(nesne(await istek<unknown>("GET", `/fault-runs/${yol(id)}`, { kaynak: HATA_KOSUSU_KAYNAGI }))),
  /** `POST /fault-runs` (engineer, presenter) → 202; süren koşu varsa 409 `hata_kosusu_suruyor`. */
  baslat: async (g: HataKosusuGirdisi): Promise<{ id: string | null }> => ({
    id: hataKosusuKimligi(await istek<unknown>("POST", "/fault-runs", { govde: g, kaynak: HATA_KOSUSU_KAYNAGI })),
  }),
  /** `POST /fault-runs/{id}/cancel` (engineer, presenter). */
  iptal: (id: string) => istek<unknown>("POST", `/fault-runs/${yol(id)}/cancel`, { kaynak: HATA_KOSUSU_KAYNAGI }),
};
