// Örnek veri: 015 elle case ekleme ve asistan yardımı (specs/015-manuel-case/ANALIZ.md §4.3, §4.4).
//   POST /requirements/{id}/cases                       → elle case (taslak, kanal=manuel, ai_generated=false)
//   POST /requirements/{id}/case-draft-assist           → 202 {job_id, durum: "started"}; hiçbir şey kaydetmez
//   GET  /requirements/{id}/case-draft-assist/{job_id}  → running | done | failed (yalnız işi başlatan kullanıcı)
// Kimlik denetimi (kapsam öğesi, varsayım, açık soru) kayıt özetine göredir (`kayit_ozeti`: core
// `AuditSummaries.of(guncel_uretim_no)`; derinleştirme üretiminde önceki birleşik özet + kendi özeti).
// Hata metinleri core biçimindedir: şema hataları jsonschema (İngilizce, `alan/yol: mesaj`), tutarlılık
// `consistency_problems` metinleri; portal bunları Türkçeleştirir (lib/yeniCase `sunucuHatalari`).
// Model çağrısı yoktur: taslak talimattan ve gereksinimin kabul kriterlerinden deterministik kurulur;
// birkaç adım (`arkaPlan`) `running` kalır. `case-yardim-hata` senaryosunda iş `failed` biter.
import { ApiError } from "../http";
import type { CaseUretimOzeti, CaseYardimDurumu, GereksinimDetay, KapsamOgesi, Kullanici, TestCase, TestCaseIcerik } from "../types";
import type { Izin } from "../../lib/yetki";
import { AI_ETIKETI, aiEtiketiMi, aiEtiketiniAyikla, KAPSAM_KIMLIGI, sonrakiKapsamKimligi, TALIMAT_EN_COK, YENI_OGE_EN_COK, yeniCaseAcilirMi } from "../../lib/yeniCase";
import { TEKNIK_ONEKI } from "../../lib/tasarimModeli";
import { icerikHash, type MockVeri } from "./fixtures";
import { mockOlayYayinla } from "./olaylar";

type Rota = [string, RegExp, (m: RegExpMatchArray, q: URLSearchParams, govde: unknown) => unknown];

export const MANUEL_DURUM_HATASI = 'Elle case yalnız "Case review aşamasında" ya da tamamlanmış gereksinime eklenir.';
export const MANUEL_PO_HATASI = "Gereksinimin PO onayı güncel değil; elle case eklenemez.";
export const MANUEL_SUREN_IS_HATASI = "Bu gereksinimde süren bir üretim ya da derinleştirme var; bitmesini bekleyin.";
export const MANUEL_AJAN_URUNU = "Bu gereksinim bir AI ajan ürününe bağlı — test Agent Probe'da koşar; elle case eklenmez.";
export const MANUEL_AYNI_ICERIK = "Gereksinimde aynı içerikte bir case zaten var.";
export const MANUEL_422 = "Case şemaya uymuyor ya da gereksinimle / üretim özetiyle tutarsız; kaydedilmedi";
export const YARDIM_HATA_METNI = "Asistan bu talimatla taslak hazırlayamadı. Talimatı kısaltıp yeniden deneyin.";
export const YARDIM_SIR_METNI = "Talimat ya da form içeriği gizli bilgi (token, parola, anahtar) içeriyor; çıkarıp yeniden deneyin.";
export const YARDIM_KISISEL_METNI =
  "Talimat ya da form içeriği bir kart numarası içeriyor. Numarayı silin ya da maskeleyin (ör. 5105 **** **** 5100) ve yeniden gönderin.";
/** core `MASKELI_TASLAK_UYARISI`: taslakta atfa çevrilemeyen gizli değer `•••` olarak gelir. */
export const MASKELI_TASLAK_UYARISI = "test_data: taslakta atfa çevrilemeyen gizli değer maskelendi (•••); kaydetmeden önce `{veri:<anahtar>}` atfıyla değiştirin";
const FORM_EN_COK = 60_000;
export const YARDIM_HIZ_METNI = "Asistan yardımı çok sık istendi; biraz sonra yeniden deneyin.";
const MASKELI_METNI = "Gizli değer maskeli görünüyor; {veri:…} atfını kullanın";

/** Testler için ayar: kullanıcı başına saatlik asistan yardımı sınırı (core `HIZ_SINIRI`). */
export const manuelCaseAyar = { hizSiniri: 30 };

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
  /** Gereksinim bir AI ajan ürününe bağlı mı (011 F6; 409 `ajan_urunu`). */
  ajanUrunu?: (rid: string) => boolean;
}

interface YardimIsi extends CaseYardimDurumu {
  sahip: string;
  requirement_id: string;
}

/** Asistan işleri (oturum boyunca bellekte; core'da iş kaydı). */
const yardimIsleri = new Map<string, YardimIsi>();
/** Kullanıcı başına yardım başlatma zamanları (hız sınırı). */
const yardimZamanlari = new Map<string, number[]>();

/** Testler için: bellekteki yardım işlerini ve hız sayacını temizler. */
export function manuelCaseSifirla(): void {
  yardimIsleri.clear();
  yardimZamanlari.clear();
  manuelCaseAyar.hizSiniri = 30;
}

const dolu = (x: unknown): x is string => typeof x === "string" && x.trim() !== "";

// ------------------------------------------------------------------ kayıt özeti (§4.4)

/** Gereksinimin güncel üretim numarası (core `guncel_uretim_no`: case ya da üretim özeti olan en büyük numara; yoksa 1). */
export function guncelUretimNo(v: MockVeri, rid: string): number {
  return Math.max(1, ...(v.caseUretimleri?.[rid] ?? []).map((u) => u.uretim_no), ...v.caseler.filter((c) => c.requirement_id === rid).map((c) => c.uretim_no ?? 1));
}

const EK_TURLER = new Set(["negatif", "teknik"]);
type Kimlikli = { id: string };

/** core `ozet.overlay`: aynı kimlikte yeni geçerli, yenisi sona eklenir. */
function ust<T extends Kimlikli>(taban: T[], yeni: T[]): T[] {
  const l = [...taban];
  for (const x of yeni) {
    const i = l.findIndex((y) => y.id === x.id);
    if (i >= 0) l[i] = x;
    else l.push(x);
  }
  return l;
}

/**
 * `kayit_ozeti`: güncel üretimin denetim özeti (core `AuditSummaries.of`). Üretimin özeti yoksa null;
 * derinleştirme (`negatif` / `teknik`) üretiminde önceki üretimlerin birleşik özeti + kendi özeti.
 */
export function kayitOzetiHesapla(v: MockVeri, rid: string): CaseUretimOzeti | null {
  const no = guncelUretimNo(v, rid);
  const uretimler = [...(v.caseUretimleri?.[rid] ?? [])].sort((a, b) => a.uretim_no - b.uretim_no);
  const kendi = uretimler.find((u) => u.uretim_no === no);
  if (!kendi) return null;
  if (!EK_TURLER.has(kendi.tur)) return JSON.parse(JSON.stringify(kendi)) as CaseUretimOzeti;
  const once = uretimler.filter((u) => u.uretim_no < no);
  const birlesik = [...once, kendi].reduce<CaseUretimOzeti>(
    (a, u) => ({
      ...a,
      coverage_items: ust(a.coverage_items, u.coverage_items),
      assumptions: ust(a.assumptions, u.assumptions),
      open_questions: ust(a.open_questions, u.open_questions),
      negative_coverage: [...a.negative_coverage, ...u.negative_coverage],
      not_covered: [...a.not_covered, ...u.not_covered],
    }),
    { ...kendi, coverage_items: [], assumptions: [], open_questions: [], negative_coverage: [], not_covered: [] },
  );
  return JSON.parse(JSON.stringify(birlesik)) as CaseUretimOzeti;
}

// ------------------------------------------------------------------ içerik denetimi (core biçimi)

/** core `consistency_problems` (mock): "alan: mesaj" listesi, core metinleriyle. */
export function coreTutarlilik(i: TestCaseIcerik, ozet: Pick<CaseUretimOzeti, "coverage_items" | "assumptions" | "open_questions"> | null): string[] {
  const s: string[] = [];
  const covers = i.covers ?? [];
  const teknikler = i.technique ?? [];
  const aRefs = i.assumption_refs ?? [];
  const qRefs = i.open_question_refs ?? [];
  if (ozet) {
    const tanimli = new Set(ozet.coverage_items.map((o) => o.id));
    const eksik = covers.filter((c) => !tanimli.has(c));
    if (eksik.length) s.push(`covers: tanımlı olmayan kapsam öğesi: ${eksik.join(", ")}`);
  }
  const onekler = teknikler.map((t) => (TEKNIK_ONEKI as Record<string, string>)[t]).filter(Boolean);
  for (const t of teknikler) {
    const onek = (TEKNIK_ONEKI as Record<string, string>)[t];
    if (onek && !covers.some((c) => c.startsWith(onek))) s.push(`technique: ${t} tekniği için covers'ta '${onek}…' kapsam öğesi yok`);
  }
  const sahipsiz = covers.filter((c) => !onekler.some((o) => c.startsWith(o)));
  if (sahipsiz.length) s.push(`covers: technique'te tekniği olmayan kapsam öğesi: ${sahipsiz.join(", ")}`);
  // K10 (§4.4 hizası): özet yoksa atıfların tanımlılığı sayılmaz.
  if (ozet) {
    const a = new Set(ozet.assumptions.map((x) => x.id));
    const eksikA = aRefs.filter((r) => !a.has(r));
    if (eksikA.length) s.push(`assumption_refs: tanımlı olmayan varsayım: ${eksikA.join(", ")}`);
    const q = new Set(ozet.open_questions.map((x) => x.id));
    const eksikQ = qRefs.filter((r) => !q.has(r));
    if (eksikQ.length) s.push(`open_question_refs: tanımlı olmayan açık soru: ${eksikQ.join(", ")}`);
  }
  const durum = i.readiness ?? "ready";
  const bosAdimlar = (i.steps ?? []).filter((a) => !dolu(a.expected)).map((a) => a.id);
  const beklenenDolu = dolu(i.expected_result);
  if (durum === "ready" && (aRefs.length || qRefs.length)) {
    s.push("readiness: 'ready' case varsayıma ya da açık soruya atıf yapamaz (assumption_refs ve open_question_refs boş olmalı)");
  } else if (durum === "assumption_dependent" && !aRefs.length) {
    s.push("readiness: 'assumption_dependent' case en az bir varsayıma atıf yapmalı (assumption_refs boş)");
  } else if (durum === "blocked") {
    if (!qRefs.length) s.push("readiness: 'blocked' case en az bir açık soruya atıf yapmalı (open_question_refs boş)");
    if (beklenenDolu) s.push("readiness: 'blocked' case'in beklenen sonucu (expected_result) boş olmalı; soru yanıtlanmadan beklenen sonuç yazılmaz");
  }
  if (durum === "ready" || durum === "assumption_dependent") {
    if (!beklenenDolu) s.push(`expected_result: '${durum}' case'te beklenen sonuç boş olamaz`);
    if (bosAdimlar.length) s.push(`steps: '${durum}' case'te adımın beklenen sonucu boş olamaz: ${bosAdimlar.join(", ")}`);
  }
  for (const v of i.test_data ?? []) if (v.synthetic !== true) s.push(`test_data[${v.name}]: test verisi sentetik olmalı (synthetic: true)`);
  return s;
}

/** core `content_errors(manuel=True)` karşılığı (mock): şema (jsonschema metinleri) + AC + tutarlılık. */
function icerikHatalari(i: TestCaseIcerik, g: GereksinimDetay, ozet: CaseUretimOzeti | null): string[] {
  const h: string[] = [];
  if (i.readiness === undefined) h.push("(kök): 'readiness' is a required property");
  if (typeof i.title !== "string" || !i.title) h.push("title: '' is too short");
  else if (i.title.length > 120) h.push(`title: '${i.title}' is too long`);
  if (!dolu(i.priority_rationale)) h.push("priority_rationale: '' is too short");
  const refler = Array.isArray(i.acceptance_criteria_refs) ? i.acceptance_criteria_refs : [];
  if (refler.length === 0) h.push("acceptance_criteria_refs: [] should be non-empty");
  if (!Array.isArray(i.steps) || i.steps.length === 0) h.push("steps: [] should be non-empty");
  else i.steps.forEach((s, j) => !dolu(s.action) && h.push(`steps/${j}/action: '' is too short`));
  if ((i.technique ?? []).length === 0) h.push("technique: [] should be non-empty");
  if ((i.covers ?? []).length === 0) h.push("covers: [] should be non-empty");
  for (const [j, c] of (i.covers ?? []).entries()) if (!KAPSAM_KIMLIGI.test(c)) h.push(`covers/${j}: '${c}' does not match '^(EP-[VI][0-9]+|…)$'`);
  // Şema hatası varsa core diğer denetimlere geçmez.
  if (h.length) return h;
  const acler = new Set(g.kabul_kriterleri.map((a) => a.ref.toUpperCase()));
  const bilinmeyen = refler.filter((r) => !acler.has(String(r).toUpperCase()));
  if (bilinmeyen.length) h.push(`acceptance_criteria_refs: gereksinimde olmayan kabul kriteri: ${bilinmeyen.join(", ")}`);
  h.push(...coreTutarlilik(i, ozet));
  return h;
}

/** core `manuel.YENI_KAPSAM_ALANI` özetsiz üretim reddi (kayıt ucu metni). */
export const OZETSIZ_YENI_OGE_HATASI = "yeni_kapsam_ogeleri: güncel üretimin kayıtlı özeti yok (özetsiz IDE üretimi); öğe eklenemez, case kapsam öğesi denetimi olmadan kaydedilebilir";
/** core `manuel_yardim` özetsiz üretim uyarısı / 422 satırı. */
export const OZETSIZ_YARDIM_HATASI = "yeni_kapsam_ogeleri: güncel üretimin kayıtlı özeti yok; yeni kapsam öğesi eklenemez";

/** core `manuel.mevcut_kapsam_kimlikleri`: kayıt özeti + güncel setin birleşik özetinin öğeleri (mock: gereksinimin tüm üretim özetleri). */
function cakisanKimlikler(v: MockVeri, rid: string, ozet: CaseUretimOzeti | null): Set<string> {
  return new Set([...(ozet?.coverage_items ?? []), ...(v.caseUretimleri?.[rid] ?? []).flatMap((u) => u.coverage_items)].map((o) => o.id));
}

/** §4.4 `yeni_kapsam_ogeleri`: biçim, en çok 5, kimlik çakışması (422 `yeni_kapsam_ogeleri[i].alan`). */
function yeniOgeHatalari(ham: unknown, cakisan: ReadonlySet<string>): { ogeler: KapsamOgesi[]; hatalar: string[] } {
  if (ham === undefined || ham === null) return { ogeler: [], hatalar: [] };
  if (!Array.isArray(ham)) return { ogeler: [], hatalar: ["yeni_kapsam_ogeleri: liste olmalı"] };
  const hatalar: string[] = [];
  if (ham.length > YENI_OGE_EN_COK) hatalar.push(`yeni_kapsam_ogeleri: en çok ${YENI_OGE_EN_COK} öğe`);
  const mevcut = cakisan;
  const gorulen = new Set<string>();
  const ogeler: KapsamOgesi[] = [];
  ham.forEach((x: unknown, n) => {
    const o = (x && typeof x === "object" ? x : {}) as Record<string, unknown>;
    const id = typeof o.id === "string" ? o.id.trim() : "";
    const tanim = typeof o.definition === "string" ? o.definition.trim() : "";
    if (!KAPSAM_KIMLIGI.test(id)) hatalar.push(`yeni_kapsam_ogeleri[${n}].id: '${id}' does not match '^(EP-[VI][0-9]+|…)$'`);
    else if (mevcut.has(id)) hatalar.push(`yeni_kapsam_ogeleri[${n}].id: kimlik özette zaten var: ${id}`);
    else if (gorulen.has(id)) hatalar.push(`yeni_kapsam_ogeleri[${n}].id: yinelenen kimlik: ${id}`);
    gorulen.add(id);
    if (!tanim) hatalar.push(`yeni_kapsam_ogeleri[${n}].definition: '' is too short`);
    else if (tanim.length > 300) hatalar.push(`yeni_kapsam_ogeleri[${n}].definition: '${tanim}' is too long`);
    const ac = typeof o.ac_ref === "string" && o.ac_ref.trim() ? o.ac_ref.trim().toUpperCase() : null;
    ogeler.push({ id, ac_ref: ac, definition: tanim, valid: o.valid !== false });
  });
  return { ogeler, hatalar };
}

/** Tekrar kümesi (core `_mevcut_hashler`): güncel case hash'leri, `AI-generated` ayıklanmış hâlleri ve düzeltilmiş case'lerin AI özgün içerikleri. */
function mevcutHashler(v: MockVeri, rid: string): Set<string> {
  const set = v.caseler.filter((c) => c.requirement_id === rid && c.durum !== "superseded" && !c.onceki_icerik);
  const h = new Set<string>();
  for (const c of set) {
    h.add(c.icerik_hash);
    h.add(icerikHash(aiEtiketiniAyikla(c.icerik)));
    if (c.ai_icerik) {
      h.add(icerikHash(c.ai_icerik));
      h.add(icerikHash(aiEtiketiniAyikla(c.ai_icerik)));
    }
  }
  return h;
}

/** core `_tekrar_hashleri`: içeriğin kendisi ve `AI-generated` başa eklenmiş hâli. */
const tekrarHashleri = (i: TestCaseIcerik) => [icerikHash(i), icerikHash({ ...i, tags: [AI_ETIKETI, ...i.tags] })];

/** Kayıt ve yardım başlatmanın ortak ön koşulları (§4.4 409 kodları). */
function onKosullar(b: ManuelCaseBaglami, g: GereksinimDetay): void {
  const v = b.veri();
  if (b.ajanUrunu?.(g.id)) throw new ApiError(409, MANUEL_AJAN_URUNU, { kod: "ajan_urunu" });
  if (g.durum === "generating" || g.durum === "modeling" || v.derinlestirmeler?.[g.id]?.durum === "calisiyor") {
    throw new ApiError(409, MANUEL_SUREN_IS_HATASI, { kod: "uretim_suruyor" });
  }
  if (!yeniCaseAcilirMi(g.durum)) throw new ApiError(409, MANUEL_DURUM_HATASI, { kod: "cakisma" });
  if (g.po?.durum !== "approved") throw new ApiError(409, MANUEL_PO_HATASI, { kod: "cakisma" });
}

/** Yardım bağı yalnız bu kullanıcının bu gereksinimde başlattığı yardımın çağrısıysa yazılır (core `yardim_cagrisi_engeli`). */
function yardimBagi(callId: string | null, k: Kullanici, rid: string): string | null {
  if (!callId) return null;
  for (const is_ of yardimIsleri.values()) if (is_.ai_call_id === callId && is_.sahip === k.kullanici_adi && is_.requirement_id === rid) return callId;
  return null;
}

function elleCaseOlustur(b: ManuelCaseBaglami, rid: string, govde: unknown): Record<string, unknown> {
  const k = b.izinGerekli("case.create");
  const g = b.gereksinim(rid);
  onKosullar(b, g);
  const v = b.veri();
  const ham = (govde && typeof govde === "object" ? govde : {}) as { icerik?: unknown; yardim_call_id?: unknown; yeni_kapsam_ogeleri?: unknown };
  if (!ham.icerik || typeof ham.icerik !== "object") throw new ApiError(422, "Case içeriği bir nesne olmalı", { hatalar: ["icerik: nesne değil"], kod: "case_gecersiz" });
  // `case_id` / `id` istemciden gelmez; gelirse yok sayılır (sunucu atar).
  const { case_id: _cid, id: _id, ...icerik } = ham.icerik as TestCaseIcerik & { case_id?: unknown; id?: unknown };
  void _cid;
  void _id;
  // core ile aynı: elle case `AI-generated` taşımaz; gelirse sessizce çıkarılır.
  const tam: TestCaseIcerik = { ...icerik, tags: Array.isArray(icerik.tags) ? icerik.tags.filter((t) => !aiEtiketiMi(t)) : [], preconditions: icerik.preconditions ?? [] };
  const ozet = kayitOzetiHesapla(v, rid);
  // core ile aynı: özetsiz üretime (ör. özetsiz IDE taslağı) yeni kapsam öğesi eklenemez; özet kurulmaz.
  if (ozet === null && Array.isArray(ham.yeni_kapsam_ogeleri) && ham.yeni_kapsam_ogeleri.length) {
    throw new ApiError(422, "Güncel üretimin kayıtlı özeti yok; yeni kapsam öğesi eklenemez", { hatalar: [OZETSIZ_YENI_OGE_HATASI], kod: "case_gecersiz" });
  }
  const yeni = yeniOgeHatalari(ham.yeni_kapsam_ogeleri, cakisanKimlikler(v, rid, ozet));
  if (yeni.hatalar.length) throw new ApiError(422, MANUEL_422, { hatalar: yeni.hatalar, kod: "case_gecersiz" });
  // Yeni öğeler kayıtla aynı işlemde özete eklenir: case onlara atıf yapabilir.
  const denetimOzeti: CaseUretimOzeti | null = ozet && yeni.ogeler.length ? { ...ozet, coverage_items: [...ozet.coverage_items, ...yeni.ogeler] } : ozet;
  const hatalar = icerikHatalari(tam, g, denetimOzeti);
  if (JSON.stringify(tam).includes("•••")) hatalar.push(MASKELI_METNI);
  if (hatalar.length) throw new ApiError(422, MANUEL_422, { hatalar, kod: "case_gecersiz" });
  const hash = icerikHash(tam);
  const mevcut = mevcutHashler(v, rid);
  if (tekrarHashleri(tam).some((x) => mevcut.has(x))) throw new ApiError(409, MANUEL_AYNI_ICERIK, { kod: "ayni_icerik" });
  const uretimNo = guncelUretimNo(v, rid);
  // `sira_no` güncel üretimdeki sıradaki boş numara (core `_sonraki_sira`).
  const siraNo = Math.max(0, ...v.caseler.filter((c) => c.requirement_id === rid && (c.uretim_no ?? 1) === uretimNo).map((c) => c.sira_no)) + 1;
  const yardim = yardimBagi(dolu(ham.yardim_call_id) ? ham.yardim_call_id : null, k, rid);
  const tc: TestCase = {
    id: b.yeniId("case"),
    requirement_id: rid,
    jira_key: g.jira_key,
    sira_no: siraNo,
    kanal: "manuel",
    yardim_ile: !!yardim,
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
  if (yeni.ogeler.length) {
    // Özet var (yukarıda denetlendi): güncel üretimin kendi özetine eklenir.
    const u = v.caseUretimleri?.[rid]?.find((x) => x.uretim_no === uretimNo);
    u?.coverage_items.push(...yeni.ogeler.map((o) => ({ ...o, kaynak: "manuel" })));
  }
  const ret = dolu(ham.yardim_call_id) && !yardim ? ` (yardım bağı reddedildi: ${ham.yardim_call_id})` : "";
  b.denetimEkle(
    "case.manual_created",
    tc.id,
    `Elle case eklendi: ${tam.title}${yardim ? ` (asistan yardımı ${yardim})` : ""}${ret}${yeni.ogeler.length ? ` · yeni kapsam öğesi: ${yeni.ogeler.map((o) => o.id).join(", ")}` : ""} · ${hash.slice(0, 16)}`,
    k.kullanici_adi,
  );
  mockOlayYayinla({ type: "case.generated", id: tc.id, data: { requirement_id: rid, title: tam.title, kanal: "manuel" } });
  b.gereksinimOlayi(g);
  b.kaydet();
  return b.caseCikti(tc, k);
}

// ------------------------------------------------------------------ asistan yardımı

/** Talimattan kısa başlık: ilk cümle, en çok 80 karakter, baş harf büyük. */
function baslikTuret(talimat: string): string {
  const ilk = talimat.trim().split(/[.\n!?]/)[0].trim().replace(/\s+/g, " ");
  const kisa = ilk.length > 80 ? `${ilk.slice(0, 77).trimEnd()}…` : ilk;
  return kisa ? kisa[0].toLocaleUpperCase("tr-TR") + kisa.slice(1) : "Elle eklenen case";
}

/** Talimatla en çok kelime paylaşan kabul kriteri (yoksa ilki). Talimatta "AC3" geçiyorsa o. */
function enYakinAc(talimat: string, g: GereksinimDetay): string[] {
  const acik = talimat.toUpperCase().match(/\bAC\d+\b/)?.[0];
  if (acik && g.kabul_kriterleri.some((a) => a.ref.toUpperCase() === acik)) return [acik];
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
 * Deterministik taslak: talimattaki ipuçlarına göre tür/teknik seçilir; kapsam öğesi kayıt özetinde
 * uygun öğe varsa oradan, yoksa yeni kapsam öğesi önerilir (§4.4). Takip talimatında mevcut içerik
 * korunur ve yalnız istenen yönde değiştirilir.
 */
function taslakKur(
  talimat: string,
  mevcut: TestCaseIcerik | null,
  g: GereksinimDetay,
  ozet: CaseUretimOzeti | null,
  formOgeleri: readonly KapsamOgesi[] = [],
): { taslak: TestCaseIcerik; aciklama: string; yeniOgeler: KapsamOgesi[] } {
  const t = talimat.toLocaleLowerCase("tr-TR");
  const sinir = /sınır|limit|en az|en çok|üst|alt/.test(t);
  const negatif = /negatif|yanlış|hatalı|geçersiz|kilitlen|reddedil|başarısız/.test(t);
  const teknik = sinir ? "BVA" : "EP";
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
      yeniOgeler: [],
    };
  }
  const acler = enYakinAc(talimat, g);
  const kok = teknik === "EP" ? (negatif ? "EP-I" : "EP-V") : TEKNIK_ONEKI[teknik];
  // Formdaki yeni öğeler mevcut öğe sayılır (core: form bloğu); yeniden önerilmez.
  const bilinen = [...(ozet?.coverage_items ?? []), ...formOgeleri];
  const ozetOgesi = bilinen.find((o) => o.id.startsWith(kok))?.id;
  // Ö1: kayıt özeti yoksa yeni öğe önerilmez (kayıt reddeder); kapsam kimliği yine önerilir.
  const yeniOgeler: KapsamOgesi[] =
    ozetOgesi || !ozet
      ? []
      : [
          {
            id: sonrakiKapsamKimligi(teknik, !negatif, bilinen.map((o) => o.id)),
            ac_ref: acler[0] ?? null,
            definition: `${baslikTuret(talimat)} (${negatif ? "geçersiz durum" : sinir ? "sınır değer" : "geçerli durum"})`.slice(0, 300),
            valid: !negatif,
          },
        ];
  const kapsam = ozetOgesi ?? yeniOgeler[0]?.id ?? sonrakiKapsamKimligi(teknik, !negatif, []);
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
    // Model şeması gereği taslak `AI-generated` taşır; portal forma almaz (kayıt ucu da çıkarır).
    tags: [AI_ETIKETI, "elle"],
  };
  return {
    taslak,
    aciklama: `Talimatınızdan tek bir ${negatif ? "negatif" : sinir ? "sınır değer" : "pozitif"} case taslağı hazırladım; ${acler.join(", ") || "kabul kriteri"} ile ilişkilendirdim ve ${teknik} tekniğini (${kapsam}) varsaydım.${yeniOgeler.length ? ` Kapsam listesinde uygun öğe olmadığı için ${kapsam} yeni kapsam öğesi olarak önerildi.` : ""} Adımları ekranınıza göre düzeltin.`,
    yeniOgeler,
  };
}

const SIR_DESENI = /(sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._-]{20,}|(?:password|parola|şifre)\s*[:=]\s*\S+)/i;
/** Kart numarası → 422 `kisisel_veri`. TCKN / IBAN reddedilmez: iş yüküne kalıcı etiketle maskeli gider. */
const KART_DESENI = /\b(?:\d{4}[ -]?){3}\d{4}\b/;
const zorunluMaskele = (m: string) => m.replace(/\bTR\d{2}(?:\s?\d{4}){5}\s?\d{2}\b/gi, "[IBAN maskelendi]").replace(/\b[1-9]\d{10}\b/g, "[TCKN maskelendi]");

function yardimBaslat(b: ManuelCaseBaglami, rid: string, govde: unknown): { job_id: string; durum: "started" } {
  const k = b.izinGerekli("case.create");
  const ham = (govde && typeof govde === "object" ? govde : {}) as { talimat?: unknown; mevcut_icerik?: unknown; yeni_kapsam_ogeleri?: unknown };
  if (!dolu(ham.talimat)) throw new ApiError(422, "Talimat boş olamaz", { hatalar: ["talimat: boş"], kod: "yardim_gecersiz" });
  if (ham.talimat.trim().length > TALIMAT_EN_COK) throw new ApiError(422, "Talimat çok uzun", { hatalar: [`talimat: en çok ${TALIMAT_EN_COK} karakter`], kod: "yardim_gecersiz" });
  const mevcut = ham.mevcut_icerik && typeof ham.mevcut_icerik === "object" ? (JSON.parse(JSON.stringify(ham.mevcut_icerik)) as TestCaseIcerik) : null;
  const formMetni = mevcut ? JSON.stringify(mevcut) : "";
  const formOgeHam = Array.isArray(ham.yeni_kapsam_ogeleri) && ham.yeni_kapsam_ogeleri.length ? ham.yeni_kapsam_ogeleri : ham.yeni_kapsam_ogeleri === undefined || ham.yeni_kapsam_ogeleri === null ? null : ham.yeni_kapsam_ogeleri;
  // Öğe tanımları da modele gider: sır / kart taraması form içeriğiyle birlikte (core).
  const tarama = formMetni + (formOgeHam !== null ? JSON.stringify(formOgeHam) : "");
  if (formMetni.length > FORM_EN_COK) throw new ApiError(422, "Form içeriği çok büyük", { hatalar: [`mevcut_icerik: en çok ${FORM_EN_COK} karakter`], kod: "yardim_gecersiz" });
  const talimat = zorunluMaskele(ham.talimat.trim());
  // core sıra: sır taraması → hız sınırı → gereksinim ön koşulları.
  if (SIR_DESENI.test(ham.talimat) || SIR_DESENI.test(tarama)) throw new ApiError(422, YARDIM_SIR_METNI, { kod: "sir_icerik" });
  if (KART_DESENI.test(ham.talimat) || KART_DESENI.test(tarama)) throw new ApiError(422, YARDIM_KISISEL_METNI, { kod: "kisisel_veri" });
  const simdi = Date.now();
  const zamanlar = (yardimZamanlari.get(k.kullanici_adi) ?? []).filter((z) => simdi - z < 3_600_000);
  if (zamanlar.length >= manuelCaseAyar.hizSiniri) throw new ApiError(429, YARDIM_HIZ_METNI, { kod: "hiz_siniri" });
  yardimZamanlari.set(k.kullanici_adi, [...zamanlar, simdi]);
  const g = b.gereksinim(rid);
  onKosullar(b, g);
  // Ö2: formdaki yeni kapsam öğeleri kayıt ucuyla aynı denetimden geçer (core `_form_ogeleri_denetle`).
  let formOgeleri: KapsamOgesi[] = [];
  if (formOgeHam !== null) {
    const ozet = kayitOzetiHesapla(b.veri(), rid);
    if (ozet === null) throw new ApiError(422, "Güncel üretimin kayıtlı özeti yok; yeni kapsam öğesi eklenemez", { hatalar: [OZETSIZ_YARDIM_HATASI], kod: "yardim_gecersiz" });
    const f = yeniOgeHatalari(formOgeHam, cakisanKimlikler(b.veri(), rid, ozet));
    if (f.hatalar.length) throw new ApiError(422, "Yeni kapsam öğeleri geçersiz", { hatalar: f.hatalar, kod: "yardim_gecersiz" });
    formOgeleri = f.ogeler;
  }
  const jobId = b.yeniId("assist");
  const is_: YardimIsi = {
    sahip: k.kullanici_adi,
    requirement_id: rid,
    durum: "running",
    taslak: null,
    aciklama: null,
    uyarilar: [],
    ai_call_id: null,
    hata: null,
    yeni_kapsam_ogeleri: [],
  };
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
      const ozet = kayitOzetiHesapla(b.veri(), rid);
      const kurulan = taslakKur(talimat, mevcut, g, ozet, formOgeleri);
      // Formda zaten tanımlı kimlik yeniden önerilmez (core `_form_disi`).
      const formIdleri = new Set(formOgeleri.map((o) => o.id));
      const yeniOgeler = kurulan.yeniOgeler.filter((o) => !formIdleri.has(o.id));
      const { aciklama } = kurulan;
      // "gizli" geçen talimatta taslak gizli test verisi taşır: atfa dönemeyen değer `•••` (core `testveri.gizle`) + uyarı.
      const gizli = /gizli/i.test(talimat) && !mevcut;
      const taslak = gizli
        ? { ...kurulan.taslak, test_data: [...(kurulan.taslak.test_data ?? []), { name: "gizli_anahtar", value: "•••", class: null, synthetic: true, is_attack_payload: false }] }
        : kurulan.taslak;
      // Uyarılar core biçiminde (alan önekli); formdaki ve önerilen yeni öğeler tanımlı sayılır.
      const denetim = ozet ? { ...ozet, coverage_items: [...ozet.coverage_items, ...formOgeleri, ...yeniOgeler] } : null;
      Object.assign(is_, {
        durum: "done",
        // core: model şemasının istediği `AI-generated` forma dönmeden ayıklanır.
        taslak: aiEtiketiniAyikla(taslak),
        aciklama,
        uyarilar: [...icerikHatalari(aiEtiketiniAyikla(taslak), g, denetim), ...(gizli ? [MASKELI_TASLAK_UYARISI] : [])],
        ai_call_id: b.yeniId("aicall"),
        yeni_kapsam_ogeleri: yeniOgeler,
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
  if (!is_ || is_.sahip !== k.kullanici_adi || is_.requirement_id !== rid) throw new ApiError(404, "Asistan yardımı işi bulunamadı");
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
