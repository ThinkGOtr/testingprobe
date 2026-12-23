// Örnek veri: 015 elle case ekleme ve asistan yardımı (specs/015-manuel-case/ANALIZ.md §4.3).
//   POST /requirements/{id}/cases                       → elle case (taslak, kanal=manuel, ai_generated=false)
//   POST /requirements/{id}/case-draft-assist           → 202 {job_id, durum: "started"}; hiçbir şey kaydetmez
//   GET  /requirements/{id}/case-draft-assist/{job_id}  → running | done | failed (yalnız işi başlatan kullanıcı)
// Kimlik denetimi (kapsam öğesi, varsayım, açık soru) yalnız EN SON üretimin özetine göredir (core: eskisi 422).
// Model çağrısı yoktur: taslak talimattan ve gereksinimin kabul kriterlerinden deterministik kurulur;
// birkaç adım (`arkaPlan`) `running` kalır. `case-yardim-hata` senaryosunda iş `failed` biter.
import { ApiError } from "../http";
import type { CaseUretimOzeti, CaseYardimDurumu, GereksinimDetay, Kullanici, TestCase, TestCaseIcerik } from "../types";
import type { Izin } from "../../lib/yetki";
import { tutarlilikSorunlari } from "../../lib/caseV3";
import { aiEtiketiMi, sonUretimOzeti, TALIMAT_EN_COK, yeniCaseAcilirMi } from "../../lib/yeniCase";
import { TEKNIK_ONEKI } from "../../lib/tasarimModeli";
import { icerikHash, type MockVeri } from "./fixtures";
import { mockOlayYayinla } from "./olaylar";

type Rota = [string, RegExp, (m: RegExpMatchArray, q: URLSearchParams, govde: unknown) => unknown];

export const MANUEL_DURUM_HATASI = 'Elle case yalnız "Case review aşamasında" ya da tamamlanmış gereksinime eklenir.';
export const MANUEL_PO_HATASI = "Gereksinimin PO onayı güncel değil; elle case eklenemez.";
export const MANUEL_SUREN_IS_HATASI = "Bu gereksinimde süren bir üretim ya da derinleştirme var; bitmesini bekleyin.";
export const MANUEL_AYNI_ICERIK = "Güncel sette aynı içerikte bir case zaten var.";
export const MANUEL_422 = "Case içeriği geçersiz; alanları düzeltin.";
export const YARDIM_HATA_METNI = "Asistan bu talimatla taslak hazırlayamadı. Talimatı kısaltıp yeniden deneyin.";

export interface ManuelCaseBaglami {
  veri: () => MockVeri;
  izinGerekli: (...izinler: [Izin, ...Izin[]]) => Kullanici;
  gereksinim: (id: string) => GereksinimDetay;
  arkaPlan: (adimlar: (() => void)[]) => void;
  yeniId: (onek: string) => string;
  kaydet: () => void;
  denetimEkle: (eylem: string, nesne: string, ozet: string, aktor?: string) => void;
  gereksinimOlayi: (g: GereksinimDetay) => void;
  /** Karar uçlarıyla aynı serileştirme (core `serialize_cases` öğesi). */
  caseCikti: (c: TestCase, k: Kullanici) => Record<string, unknown>;
  /** `case-yardim-hata` senaryosu açık mı. */
  yardimHatasi: () => boolean;
}

interface YardimIsi extends CaseYardimDurumu {
  sahip: string;
  requirement_id: string;
}

/** Asistan işleri (oturum boyunca bellekte; core'da iş kaydı). */
const yardimIsleri = new Map<string, YardimIsi>();

/** Testler için: bellekteki yardım işlerini temizler. */
export function manuelCaseSifirla(): void {
  yardimIsleri.clear();
}

const dolu = (x: unknown): x is string => typeof x === "string" && x.trim() !== "";

/** core `content_errors` karşılığı (mock): "alan: mesaj" listesi. */
function icerikHatalari(i: TestCaseIcerik, g: GereksinimDetay, ozet: CaseUretimOzeti | null): string[] {
  const h: string[] = [];
  if (!dolu(i.title)) h.push("title: Başlık boş olamaz.");
  else if (i.title.length > 120) h.push("title: Başlık en fazla 120 karakter.");
  if (i.readiness === undefined) h.push("readiness: v3 case alanı zorunlu (readiness).");
  const acler = new Set(g.kabul_kriterleri.map((a) => a.ref.toUpperCase()));
  const refler = Array.isArray(i.acceptance_criteria_refs) ? i.acceptance_criteria_refs : [];
  if (refler.length === 0) h.push("acceptance_criteria_refs: En az bir kabul kriterine atıf gerekir.");
  const bilinmeyen = refler.filter((r) => !acler.has(String(r).toUpperCase()));
  if (bilinmeyen.length) h.push(`acceptance_criteria_refs: Gereksinimde olmayan kabul kriteri: ${bilinmeyen.join(", ")}`);
  if (!Array.isArray(i.steps) || i.steps.length === 0) h.push("steps: En az bir adım gerekir.");
  else i.steps.forEach((s, j) => !dolu(s.action) && h.push(`steps[${j}].action: Eylem boş olamaz.`));
  if ((i.technique ?? []).length === 0) h.push("technique: En az bir test tasarım tekniği gerekir.");
  if (JSON.stringify(i).includes("•••")) h.push("Gizli değer maskeli görünüyor; {veri:…} atfını kullanın");
  if (i.readiness !== undefined) {
    for (const m of tutarlilikSorunlari(i, ozet)) {
      const alan = /kapsam öğesi/i.test(m)
        ? "covers"
        : /test verisi|güvenlik testi girdisi/i.test(m)
          ? "test_data"
          : /adımın beklenen/i.test(m)
            ? "steps"
            : /beklenen sonucu/i.test(m)
              ? "expected_result"
              : "readiness";
      h.push(`${alan}: ${m}`);
    }
  }
  return h;
}

function elleCaseOlustur(b: ManuelCaseBaglami, rid: string, govde: unknown): Record<string, unknown> {
  const k = b.izinGerekli("case.create");
  const g = b.gereksinim(rid);
  if (!yeniCaseAcilirMi(g.durum)) throw new ApiError(409, MANUEL_DURUM_HATASI, { kod: "kapi_kapali" });
  if (g.po?.durum !== "approved") throw new ApiError(409, MANUEL_PO_HATASI, { kod: "kapi_kapali" });
  const v = b.veri();
  if (v.derinlestirmeler?.[rid]?.durum === "calisiyor") throw new ApiError(409, MANUEL_SUREN_IS_HATASI, { kod: "uretim_suruyor" });
  const ham = (govde && typeof govde === "object" ? govde : {}) as { icerik?: unknown; yardim_call_id?: unknown };
  if (!ham.icerik || typeof ham.icerik !== "object") throw new ApiError(422, "icerik zorunludur.", { hatalar: ["icerik: zorunlu alan."], kod: "case_gecersiz" });
  // `case_id` istemciden gelmez; gelirse yok sayılır (sunucu atar).
  const { case_id: _cid, ...icerik } = ham.icerik as TestCaseIcerik & { case_id?: unknown };
  void _cid;
  // core ile aynı: elle case `AI-generated` taşımaz; gelirse sessizce çıkarılır.
  const tam: TestCaseIcerik = { ...icerik, tags: Array.isArray(icerik.tags) ? icerik.tags.filter((t) => !aiEtiketiMi(t)) : [], preconditions: icerik.preconditions ?? [] };
  const hatalar = icerikHatalari(tam, g, sonUretimOzeti(v.caseUretimleri?.[rid]));
  if (hatalar.length) throw new ApiError(422, MANUEL_422, { hatalar, kod: "case_gecersiz" });
  const hash = icerikHash(tam);
  const set = v.caseler.filter((c) => c.requirement_id === rid && c.durum !== "superseded" && !c.onceki_icerik);
  if (set.some((c) => c.icerik_hash === hash)) throw new ApiError(409, MANUEL_AYNI_ICERIK, { kod: "ayni_icerik" });
  const uretimNo = Math.max(1, ...set.map((c) => c.uretim_no ?? 1));
  const siraNo = Math.max(0, ...v.caseler.filter((c) => c.requirement_id === rid).map((c) => c.sira_no)) + 1;
  const tc: TestCase = {
    id: b.yeniId("case"),
    requirement_id: rid,
    jira_key: g.jira_key,
    sira_no: siraNo,
    kanal: "manuel",
    surum: 1,
    icerik: tam,
    durum: "draft",
    karar: null,
    ret_nedeni: null,
    karar_veren: null,
    karar_zamani: null,
    duzeltme_olcusu: null,
    icerik_hash: hash,
    onaylanan_hash: null,
    ai_generated: false,
    ai_sure_ms: 0,
    review_sure_ms: null,
    maliyet_usd: 0,
    jira_test_key: null,
    mode: null,
    uretim_no: uretimNo,
  };
  v.caseler.push(tc);
  const yardim = dolu(ham.yardim_call_id) ? ham.yardim_call_id : null;
  b.denetimEkle("case.manual_created", tc.id, `Elle case eklendi: ${tam.title}${yardim ? ` (asistan yardımı ${yardim})` : ""} · ${hash.slice(0, 16)}`, k.kullanici_adi);
  mockOlayYayinla({ type: "case.generated", id: tc.id, data: { requirement_id: rid, title: tam.title } });
  b.gereksinimOlayi(g);
  return b.caseCikti(tc, k);
}

/** Talimattan kısa başlık: ilk cümle, en çok 80 karakter, baş harf büyük. */
function baslikTuret(talimat: string): string {
  const ilk = talimat.trim().split(/[.\n!?]/)[0].trim().replace(/\s+/g, " ");
  const kisa = ilk.length > 80 ? `${ilk.slice(0, 77).trimEnd()}…` : ilk;
  return kisa ? kisa[0].toLocaleUpperCase("tr-TR") + kisa.slice(1) : "Elle eklenen case";
}

/** Talimatla en çok kelime paylaşan kabul kriteri (yoksa ilki). */
function enYakinAc(talimat: string, g: GereksinimDetay): string[] {
  const kelimeler = new Set(talimat.toLocaleLowerCase("tr-TR").split(/[^\p{L}\p{N}]+/u).filter((x) => x.length > 3));
  let en: { ref: string; puan: number } | null = null;
  for (const a of g.kabul_kriterleri) {
    const puan = a.metin
      .toLocaleLowerCase("tr-TR")
      .split(/[^\p{L}\p{N}]+/u)
      .filter((x) => kelimeler.has(x)).length;
    if (!en || puan > en.puan) en = { ref: a.ref, puan };
  }
  return en ? [en.ref] : [];
}

/**
 * Deterministik taslak: talimattaki ipuçlarına göre tür/teknik seçilir; kapsam öğesi üretim özetinde
 * varsa oradan (sunucu tanımsız öğeyi reddeder), yoksa teknik önekiyle. Takip talimatında mevcut içerik
 * korunur ve yalnız istenen yönde değiştirilir.
 */
function taslakKur(talimat: string, mevcut: TestCaseIcerik | null, g: GereksinimDetay, ozet: CaseUretimOzeti | null): { taslak: TestCaseIcerik; aciklama: string } {
  const t = talimat.toLocaleLowerCase("tr-TR");
  const sinir = /sınır|limit|en az|en çok|üst|alt/.test(t);
  const negatif = /negatif|yanlış|hatalı|geçersiz|kilitlen|reddedil|başarısız/.test(t);
  const teknik = sinir ? "BVA" : "EP";
  const onek = TEKNIK_ONEKI[teknik];
  const ozetOgesi = ozet?.coverage_items.find((o) => o.id.startsWith(onek))?.id;
  const kapsam = ozetOgesi ?? `${onek}${negatif ? "I1" : "V1"}`;
  if (mevcut) {
    const adimlar = [...mevcut.steps];
    const notlar: string[] = [];
    let tur = mevcut.type;
    if (negatif && tur !== "negative") {
      tur = "negative";
      notlar.push("türü negatif yaptım");
    }
    if (/adım|ekle|böl/.test(t)) {
      adimlar.push({ id: `S${adimlar.length + 1}`, action: baslikTuret(talimat), data: null, expected: "İşlem beklenen sonucu verir." });
      notlar.push(`S${adimlar.length} adımını ekledim`);
    }
    let gerekce = mevcut.priority_rationale;
    if (!notlar.length) {
      gerekce = `${gerekce ?? ""} ${talimat.trim()}`.trim().slice(0, 300);
      notlar.push("talimatı öncelik gerekçesine not olarak ekledim");
    }
    return {
      taslak: { ...mevcut, type: tur, steps: adimlar.map((s, i) => ({ ...s, id: `S${i + 1}` })), priority_rationale: gerekce },
      aciklama: `Formdaki case'i talimatınıza göre düzelttim: ${notlar.join(", ")}. Diğer alanlara dokunmadım.`,
    };
  }
  const acler = enYakinAc(talimat, g);
  const taslak: TestCaseIcerik = {
    title: baslikTuret(talimat),
    type: negatif ? "negative" : sinir ? "boundary" : "positive",
    technique: [teknik],
    covers: [kapsam],
    priority: negatif || sinir ? "P1" : "P2",
    priority_rationale: negatif ? "Hata yolu kullanıcıyı doğrudan etkiler; kaçarsa veri ya da erişim riski doğar." : "Ana akışın doğrulanması; kabul kriterinin temel beklentisi.",
    acceptance_criteria_refs: acler,
    platform: null,
    test_level: "SYSTEM",
    verification_point: "UI",
    requires_real_device: false,
    standard_refs: [],
    readiness: "ready",
    assumption_refs: [],
    open_question_refs: [],
    preconditions: ["Test kullanıcısı sistemde kayıtlı ve oturum kapalı."],
    test_data: [{ name: "kullanici", value: "test.kullanici@example.com", class: kapsam, synthetic: true, is_attack_payload: false }],
    steps: [
      { id: "S1", action: "İlgili ekranı açın.", data: null, expected: "Ekran hatasız yüklenir." },
      { id: "S2", action: `Talimattaki koşulu oluşturun: ${talimat.trim().slice(0, 140)}`, data: "kullanici", expected: negatif ? "Sistem işlemi reddeder ve açıklayıcı mesaj gösterir." : "Sistem işlemi kabul eder." },
      { id: "S3", action: "Sonucu doğrulayın.", data: null, expected: negatif ? "Kayıt değişmez; denetim kaydı yazılır." : "Sonuç ekranda ve kayıtta görünür." },
    ],
    expected_result: negatif ? "İşlem reddedilir, kullanıcı bilgilendirilir ve veri değişmez." : "İşlem başarıyla tamamlanır ve sonuç doğrulanır.",
    teardown: ["Test verisini temizleyin."],
    tags: ["elle"],
  };
  return {
    taslak,
    aciklama: `Talimatınızdan tek bir ${negatif ? "negatif" : sinir ? "sınır değer" : "pozitif"} case taslağı hazırladım; ${acler.join(", ") || "kabul kriteri"} ile ilişkilendirdim ve ${teknik} tekniğini (${kapsam}) varsaydım. Adımları ekranınıza göre düzeltin.`,
  };
}

function yardimBaslat(b: ManuelCaseBaglami, rid: string, govde: unknown): { job_id: string; durum: "started" } {
  const k = b.izinGerekli("case.create");
  const g = b.gereksinim(rid);
  const ham = (govde && typeof govde === "object" ? govde : {}) as { talimat?: unknown; mevcut_icerik?: unknown };
  if (!dolu(ham.talimat)) throw new ApiError(422, "Talimat boş olamaz.", { hatalar: ["talimat: boş olamaz."] });
  if (ham.talimat.length > TALIMAT_EN_COK) throw new ApiError(422, `Talimat en çok ${TALIMAT_EN_COK} karakter.`, { hatalar: [`talimat: en çok ${TALIMAT_EN_COK} karakter.`] });
  const talimat = ham.talimat;
  const mevcut = ham.mevcut_icerik && typeof ham.mevcut_icerik === "object" ? (JSON.parse(JSON.stringify(ham.mevcut_icerik)) as TestCaseIcerik) : null;
  const jobId = b.yeniId("assist");
  const is_: YardimIsi = { sahip: k.kullanici_adi, requirement_id: rid, durum: "running", taslak: null, aciklama: null, uyarilar: [], ai_call_id: null, hata: null };
  yardimIsleri.set(jobId, is_);
  const hata = b.yardimHatasi();
  // Birkaç adım "running" (örnek veride ~3 sn), sonra taslak ya da hata.
  b.arkaPlan([
    () => undefined,
    () => undefined,
    () => {
      if (hata) {
        Object.assign(is_, { durum: "failed", hata: YARDIM_HATA_METNI });
        b.denetimEkle("ai_call", rid, "Elle case yardımı başarısız (örnek veri)", "core-worker");
        return;
      }
      const ozet = sonUretimOzeti(b.veri().caseUretimleri?.[rid]);
      const { taslak, aciklama } = taslakKur(talimat, mevcut, g, ozet);
      Object.assign(is_, {
        durum: "done",
        taslak,
        aciklama,
        uyarilar: tutarlilikSorunlari(taslak, ozet),
        ai_call_id: b.yeniId("aicall"),
      });
      b.denetimEkle("ai_call", rid, "Elle case yardımı: tek case taslağı (replay, case_manual_assist)", "core-worker");
    },
  ]);
  return { job_id: jobId, durum: "started" };
}

function yardimDurumu(b: ManuelCaseBaglami, rid: string, jobId: string): CaseYardimDurumu {
  const k = b.izinGerekli("case.create");
  const is_ = yardimIsleri.get(jobId);
  // Yalnız işi başlatan kullanıcı görür; başkasınınki yok sayılır (core 404).
  if (!is_ || is_.sahip !== k.kullanici_adi || is_.requirement_id !== rid) throw new ApiError(404, "Asistan işi bulunamadı.");
  const { sahip: _s, requirement_id: _r, ...d } = is_;
  void _s;
  void _r;
  return JSON.parse(JSON.stringify(d)) as CaseYardimDurumu;
}

export function manuelCaseRotalari(b: ManuelCaseBaglami): Rota[] {
  const kimlik = (x: string) => decodeURIComponent(x);
  return [
    ["POST", /^\/requirements\/([^/]+)\/cases$/, (m, _q, g) => elleCaseOlustur(b, kimlik(m[1]), g)],
    ["POST", /^\/requirements\/([^/]+)\/case-draft-assist$/, (m, _q, g) => yardimBaslat(b, kimlik(m[1]), g)],
    ["GET", /^\/requirements\/([^/]+)\/case-draft-assist\/([^/]+)$/, (m) => yardimDurumu(b, kimlik(m[1]), kimlik(m[2]))],
  ];
}
