// 015 elle case ekleme (specs/015-manuel-case/ANALIZ.md §4.1–§4.4): "Yeni case" formunun ve
// "Asistana anlat" yardımının saf kuralları. Form v3 içerikle çalışır; nihai doğrulama sunucudadır
// (`content_errors`, 422 `hatalar: ["alan: mesaj"]`). Asistan formu doldurur, kaydı kullanıcı yapar.
import {
  CASE_TEKNIKLERI,
  type CaseKapsamOzeti,
  type CaseOnceligi,
  type CaseTeknigi,
  type CaseTestVerisi,
  type CaseUretimOzeti,
  type CaseYardimDurumu,
  type GereksinimDurumu,
  type KabulKriteri,
  type KapsamOgesi,
  type TestAdimi,
  type TestCaseIcerik,
} from "../api/types";
import { caseIcerikUyarla } from "../api/uyum";
import { CASE_HAZIRLIK } from "./etiketler";
import { TEKNIK_ONEKI } from "./tasarimModeli";

/** Talimatın üst sınırı (sözleşme: ≤2000 karakter). */
export const TALIMAT_EN_COK = 2000;
/** Başlık üst sınırı (v3 şeması; düzeltme formuyla aynı). */
export const BASLIK_EN_COK = 120;
/** Öncelik gerekçesi ve kapsam öğesi tanımının üst sınırı (v3 şeması). */
export const GEREKCE_EN_COK = 300;
export const TANIM_EN_COK = 300;
/** §4.4 K8: bir kayıtta en çok bu kadar yeni kapsam öğesi. */
export const YENI_OGE_EN_COK = 5;
/** Ö1: kayıt özeti yokken (özetsiz IDE üretimi) yeni kapsam öğesi eklenemez (core 422). */
export const OZETSIZ_YENI_OGE_METNI = "Bu üretimin kapsam özeti yok; yeni kapsam öğesi eklenemez.";

/** "Yeni case" yalnız bu durumlardaki gereksinimde açılır (K6; core aksi hâlde 409). */
export const YENI_CASE_DURUMLARI: readonly GereksinimDurumu[] = ["cases_ready", "done"];
export const yeniCaseAcilirMi = (durum: string | null | undefined): boolean => !!durum && (YENI_CASE_DURUMLARI as readonly string[]).includes(durum);

/**
 * AI çıktısının köken etiketi. Elle yazılmış case bu etiketi taşımaz (core `ai_etiketini_ayikla`:
 * kayıtta ve düzeltmede çıkarılır; Jira'da köken etiketi `tp-mod-manuel`). Asistan taslağı model
 * şeması gereği taşıyabilir; forma alınmaz.
 */
export const AI_ETIKETI = "AI-generated";
export const aiEtiketiMi = (t: unknown): boolean => typeof t === "string" && t.trim().toLowerCase() === AI_ETIKETI.toLowerCase();
export function aiEtiketiniAyikla<T extends { tags?: string[] }>(i: T): T {
  return Array.isArray(i.tags) ? { ...i, tags: i.tags.filter((t) => !aiEtiketiMi(t)) } : i;
}

/** Kullanıcıya asistan panelinde bir kez söylenen not (ANALIZ §4.2 ilkesi). */
export const ASISTAN_NOTU = "Asistanın önerisi; kaydetmeden önce gözden geçirin. Kaydı siz yaparsınız, asistan hiçbir şey kaydetmez.";

/** Öncelik seçimine göre önerilen (düzenlenebilir) gerekçe (Ö2). */
export const ONCELIK_GEREKCE_ONERISI: Record<CaseOnceligi, string> = {
  P1: "Hata para kaybı, güvenlik açığı ya da veri kaybı doğurur veya ana akışı kırar.",
  P2: "Önemli davranış; hata kullanıcıyı etkiler ama geçici bir çözüm yolu var.",
  P3: "Düşük etki: kenar durum ya da görünüm; hata iş akışını durdurmaz.",
};
const ONERILEN_GEREKCELER = new Set(Object.values(ONCELIK_GEREKCE_ONERISI));
/** Gerekçe boş ya da değiştirilmemiş öneri mi (öncelik değişince yenisiyle değiştirilir). */
export const gerekceOneriMi = (g: string | null | undefined): boolean => !g?.trim() || ONERILEN_GEREKCELER.has(g.trim());

/** Formun alanları (422 `hatalar` öneki ve istemci doğrulaması bu anahtarlarla eşleşir). */
export const FORM_ALANLARI = [
  "title",
  "type",
  "acceptance_criteria_refs",
  "covers",
  "yeni_kapsam_ogeleri",
  "priority",
  "priority_rationale",
  "verification_point",
  "test_level",
  "readiness",
  "preconditions",
  "steps",
  "expected_result",
  "test_data",
  "teardown",
  "tags",
] as const;
export type FormAlani = (typeof FORM_ALANLARI)[number];

/** Hata özetinde ve alan altında görünen alan adları. */
export const ALAN_ADI: Record<FormAlani, string> = {
  title: "Başlık",
  type: "Tür",
  acceptance_criteria_refs: "Kabul kriteri atıfları",
  covers: "Kapsadığı öğeler",
  yeni_kapsam_ogeleri: "Yeni kapsam öğeleri",
  priority: "Öncelik",
  priority_rationale: "Öncelik gerekçesi",
  verification_point: "Doğrulama noktası",
  test_level: "Test seviyesi",
  readiness: "Hazır olma durumu",
  preconditions: "Ön koşullar",
  steps: "Adımlar",
  expected_result: "Beklenen sonuç",
  test_data: "Test verisi",
  teardown: "Temizlik adımları",
  tags: "Etiketler",
};

/** "Ek alanlar" (katlanır bölüm) içindeki alanlar: hata varsa bölüm açılır. */
export const EK_ALANLAR: readonly FormAlani[] = ["test_level", "verification_point", "test_data", "teardown", "tags"];

/**
 * Formda karşılığı olmayan sunucu alanları → gösterildiği alan. Teknik kapsam öğelerinden türetilir
 * (Ö5); varsayım / açık soru atıfları hazır olma durumunun altında seçilir.
 */
const ALAN_ESI: Record<string, FormAlani> = {
  technique: "covers",
  assumption_refs: "readiness",
  open_question_refs: "readiness",
  icerik: "title",
};

/** Ham şema alan adları → kullanıcı adları (mesaj içinde geçtiklerinde). */
const HAM_ALAN_ADI: Record<string, string> = {
  ...Object.fromEntries(Object.entries(ALAN_ADI).map(([k, v]) => [k, v.toLocaleLowerCase("tr-TR")])),
  technique: "test tasarım teknikleri",
  assumption_refs: "varsayım atıfları",
  open_question_refs: "açık soru atıfları",
  platform: "platform",
  requires_real_device: "gerçek cihaz gereksinimi",
  standard_refs: "standart atıfları",
  action: "eylem",
  data: "veri",
  expected: "beklenen",
  id: "kimlik",
  name: "ad",
  value: "değer",
  class: "kapsam öğesi",
  synthetic: "sentetik",
  is_attack_payload: "güvenlik testi girdisi",
  definition: "tanım",
  ac_ref: "kabul kriteri",
  valid: "geçerlilik",
};

export interface FormHatasi {
  /** Eşleşen form alanı; null: alana bağlanamayan (genel) hata. */
  alan: FormAlani | null;
  mesaj: string;
  /** Liste alanında öğe sırası (yeni kapsam öğesi, adım, test verisi). */
  indeks?: number;
  /** Öğenin alt alanı (ör. yeni kapsam öğesinde `id`, `definition`). */
  alt?: string;
}

/** Formda düzenlenen yeni kapsam öğesi (`teknik` yalnız formdadır; kimlik önekinden türetilebilir). */
export interface YeniKapsamOgesi extends KapsamOgesi {
  teknik: CaseTeknigi;
}

/** Boş v3 case: tek boş adım, "Hazır", P2 ve P2'nin önerilen gerekçesi. */
export function bosIcerik(): TestCaseIcerik {
  return {
    title: "",
    type: "positive",
    technique: [],
    covers: [],
    priority: "P2",
    priority_rationale: ONCELIK_GEREKCE_ONERISI.P2,
    acceptance_criteria_refs: [],
    platform: null,
    test_level: null,
    verification_point: "UI",
    requires_real_device: false,
    standard_refs: [],
    readiness: "ready",
    assumption_refs: [],
    open_question_refs: [],
    preconditions: [],
    test_data: [],
    steps: [{ id: "S1", action: "", data: null, expected: "" }],
    expected_result: "",
    teardown: [],
    tags: [],
  };
}

const dolu = (x: string | null | undefined) => !!x && x.trim() !== "";

/** Kullanıcı formda bir şey yazdı mı (boş formda asistan taslağı doğrudan uygulanır). Önerilen gerekçe "yazılmış" sayılmaz. */
export function formBosMu(i: TestCaseIcerik, yeniOgeler: readonly KapsamOgesi[] = []): boolean {
  return (
    !dolu(i.title) &&
    i.acceptance_criteria_refs.length === 0 &&
    (i.covers ?? []).filter((c) => c.trim()).length === 0 &&
    gerekceOneriMi(i.priority_rationale) &&
    i.preconditions.every((x) => !dolu(x)) &&
    i.steps.every((s) => !dolu(s.action) && !dolu(s.data) && !dolu(s.expected)) &&
    !dolu(i.expected_result) &&
    (i.test_data ?? []).length === 0 &&
    (i.teardown ?? []).every((x) => !dolu(x)) &&
    i.tags.length === 0 &&
    yeniOgeler.length === 0
  );
}

// ------------------------------------------------------------------ kapsam öğesi ve teknik

/** Şemanın kapsam öğesi kimliği (`coverage_item_id`). */
export const KAPSAM_KIMLIGI = /^(EP-[VI][0-9]+|BV-[0-9]+|DT-R[0-9]+|ST-[TX][0-9]+|PW-[0-9]+|UC-(MF|AF[0-9]+|EF[0-9]+)|EG-[0-9]+|CL-[0-9]+)$/;

/** Kimliğin tekniği (önekten; `TEKNIK_ONEKI` tek kaynak). */
export function kimlikTeknigi(id: string): CaseTeknigi | null {
  const k = id.trim();
  return CASE_TEKNIKLERI.find((t) => k.startsWith((TEKNIK_ONEKI as Record<string, string>)[t])) ?? null;
}

/** Ö5: case'in teknikleri seçilen kapsam öğelerinin öneklerinden türetilir (sıra `CASE_TEKNIKLERI`). */
export function teknikTuret(covers: readonly string[] | undefined): CaseTeknigi[] {
  const set = new Set((covers ?? []).map(kimlikTeknigi).filter((t): t is CaseTeknigi => !!t));
  return CASE_TEKNIKLERI.filter((t) => set.has(t));
}

/** Tekniğe ve geçerliliğe göre kimlik kökü (numara bu kökün ardına gelir). */
function kimlikKoku(teknik: CaseTeknigi, gecerli: boolean): string {
  switch (teknik) {
    case "EP":
      return gecerli ? "EP-V" : "EP-I";
    case "DT":
      return "DT-R";
    case "ST":
      return gecerli ? "ST-T" : "ST-X";
    case "UC":
      return gecerli ? "UC-AF" : "UC-EF";
    default:
      return (TEKNIK_ONEKI as Record<string, string>)[teknik];
  }
}

/** Seçilen tekniğe göre sıradaki boş kimlik önerisi (ör. mevcut EP-V1, EP-V2 → EP-V3). */
export function sonrakiKapsamKimligi(teknik: CaseTeknigi, gecerli: boolean, mevcut: readonly string[]): string {
  const kok = kimlikKoku(teknik, gecerli);
  const desen = new RegExp(`^${kok.replace(/-/g, "\\-")}([0-9]+)$`);
  const en = Math.max(0, ...mevcut.map((x) => desen.exec(x.trim())).filter((m): m is RegExpExecArray => !!m).map((m) => Number(m[1])));
  return `${kok}${en + 1}`;
}

/**
 * Yeni kapsam öğesinin çakışamayacağı kimlikler (core `manuel.mevcut_kapsam_kimlikleri` ile aynı küme):
 * kayıt özetinin öğeleri + güncel setin birleşik özetinin öğeleri (`case-summary` kapsam matrisinin
 * `oge` satırları; diğer üretim özetlerinin kimlikleri buradan gelir).
 */
export function cakisanKapsamKimlikleri(k: Pick<CaseKapsamOzeti, "kapsam_matrisi" | "kayit_ozeti" | "uretimler"> | null | undefined): string[] {
  if (!k) return [];
  const ozet = kayitOzeti(k);
  const l = [...(ozet?.coverage_items ?? []).map((o) => o.id), ...(k.kapsam_matrisi ?? []).filter((s) => s.tur === "oge").map((s) => s.item)];
  return [...new Set(l)];
}

/** Asistana gönderilebilecek form öğeleri: kimliği ve tanımı dolu olanlar (eksik öğe kayıt biçimine uymaz). */
export function gonderilecekOgeler(l: readonly YeniKapsamOgesi[]): KapsamOgesi[] {
  return l.map(yeniOgeTemizle).filter((o) => o.id && o.definition);
}

/**
 * Asistanın önerdiği öğeler formdakilerle birleşir: aynı kimlikte formdaki tanım kalır (öğeyi kullanıcı
 * tanımladı ya da önceki turda gözden geçirip tuttu; asistan formu girdi olarak gördü, aynı kimliği
 * yeniden önermesi tanımı değiştirme yetkisi değildir). En çok `YENI_OGE_EN_COK`.
 */
export function ogeleriBirlestir(form: readonly YeniKapsamOgesi[], onerilen: readonly KapsamOgesi[]): YeniKapsamOgesi[] {
  const var_ = new Set(form.map((o) => o.id.trim()));
  return [...form, ...onerilen.filter((o) => !var_.has(o.id.trim())).map(yeniOgeFormu)].slice(0, YENI_OGE_EN_COK);
}

/** Gönderilecek yeni kapsam öğesi (formun `teknik` alanı çıkarılır, metinler kırpılır). */
export function yeniOgeTemizle(o: YeniKapsamOgesi): KapsamOgesi {
  return { id: o.id.trim(), ac_ref: o.ac_ref?.trim() || null, definition: o.definition.trim(), valid: o.valid };
}

/** Asistanın / sunucunun kapsam öğesi → form öğesi (teknik kimlik önekinden; tanınmazsa EP). */
export function yeniOgeFormu(o: KapsamOgesi): YeniKapsamOgesi {
  return { ...o, teknik: kimlikTeknigi(o.id) ?? "EP" };
}

// ------------------------------------------------------------------ gönderim

/**
 * Gönderilecek içerik: metinler kırpılır, boş satırlar atılır, adımlar S1..Sn yeniden numaralanır;
 * teknik seçilen kapsam öğelerinden türetilir (Ö5; türetilemezse mevcut değer kalır).
 */
export function icerikTemizle(i: TestCaseIcerik): TestCaseIcerik {
  const liste = (l: string[] | undefined) => (l ?? []).map((x) => x.trim()).filter(Boolean);
  const adimlar: TestAdimi[] = i.steps.map((s, j) => ({
    id: `S${j + 1}`,
    action: s.action.trim(),
    data: dolu(s.data) ? s.data!.trim() : null,
    expected: s.expected.trim(),
  }));
  const veriler: CaseTestVerisi[] = (i.test_data ?? []).map((v) => ({ ...v, name: v.name.trim(), class: v.class?.trim() || null }));
  const covers = [...new Set(liste(i.covers))];
  const teknik = teknikTuret(covers);
  return {
    ...i,
    title: i.title.trim(),
    technique: teknik.length ? teknik : (i.technique ?? []),
    priority_rationale: (i.priority_rationale ?? "").trim(),
    acceptance_criteria_refs: [...new Set(i.acceptance_criteria_refs.map((x) => x.trim().toUpperCase()).filter(Boolean))],
    covers,
    preconditions: liste(i.preconditions),
    steps: adimlar,
    expected_result: i.expected_result.trim(),
    test_data: veriler,
    teardown: liste(i.teardown),
    tags: [...new Set(liste(i.tags))].filter((t) => !aiEtiketiMi(t)),
    assumption_refs: liste(i.assumption_refs),
    open_question_refs: liste(i.open_question_refs),
  };
}

type OzetKimlikleri = Pick<CaseUretimOzeti, "coverage_items" | "open_questions" | "assumptions">;

/**
 * Kaydetmeden önceki istemci denetimi (sunucu `content_errors`'ın özeti; asıl karar sunucuda).
 * `acler`: gereksinimin kabul kriterleri (atıf bunlardan biri olmalı, K7). `ozet`: kayıt özeti
 * (§4.4 `kayit_ozeti`); null ise kimliklerin tanımlılığı denetlenmez (sunucu da saymaz).
 */
export function istemciHatalari(
  ham: TestCaseIcerik,
  acler: readonly KabulKriteri[],
  ozet?: OzetKimlikleri | null,
  yeniOgeler: readonly YeniKapsamOgesi[] = [],
  /** Çakışma kümesi (`cakisanKapsamKimlikleri`; core ile aynı). Verilmezse yalnız kayıt özeti. */
  cakisan: readonly string[] = [],
): FormHatasi[] {
  const i = icerikTemizle(ham);
  const h: FormHatasi[] = [];
  const ekle = (alan: FormAlani | null, mesaj: string, ek: Pick<FormHatasi, "indeks" | "alt"> = {}) => h.push({ alan, mesaj, ...ek });
  if (!i.title) ekle("title", "Başlık boş olamaz.");
  else if (i.title.length > BASLIK_EN_COK) ekle("title", `Başlık en fazla ${BASLIK_EN_COK} karakter.`);
  const acRefleri = new Set(acler.map((a) => a.ref.toUpperCase()));
  if (i.acceptance_criteria_refs.length === 0) ekle("acceptance_criteria_refs", "En az bir kabul kriteri seçin.");
  else {
    const bilinmeyen = i.acceptance_criteria_refs.filter((r) => !acRefleri.has(r));
    if (bilinmeyen.length) ekle("acceptance_criteria_refs", `Gereksinimde olmayan kabul kriteri: ${bilinmeyen.join(", ")}.`);
  }

  // Yeni kapsam öğeleri (K8).
  const ozetIdleri = new Set((ozet?.coverage_items ?? []).map((o) => o.id));
  const cakisanIdler = new Set([...ozetIdleri, ...cakisan]);
  const yeniIdler = yeniOgeler.map((o) => o.id.trim());
  // Ö1: kayıt özeti yoksa core yeni öğeyi reddeder (422); kayıt gitmez.
  if (!ozet && yeniOgeler.length) ekle("yeni_kapsam_ogeleri", OZETSIZ_YENI_OGE_METNI);
  if (yeniOgeler.length > YENI_OGE_EN_COK) ekle("yeni_kapsam_ogeleri", `Bir kayıtta en çok ${YENI_OGE_EN_COK} yeni kapsam öğesi eklenir.`);
  yeniOgeler.forEach((o, n) => {
    const id = o.id.trim();
    if (!id) ekle("yeni_kapsam_ogeleri", `Öğe ${n + 1}: kimlik boş olamaz.`, { indeks: n, alt: "id" });
    else if (!KAPSAM_KIMLIGI.test(id)) ekle("yeni_kapsam_ogeleri", `Öğe ${n + 1}: kimlik biçimi geçersiz (${id}; ör. EP-V3, BV-2, DT-R4).`, { indeks: n, alt: "id" });
    else if (cakisanIdler.has(id)) ekle("yeni_kapsam_ogeleri", `Öğe ${n + 1}: ${id} kapsam listesinde zaten var; sıradaki numarayı kullanın.`, { indeks: n, alt: "id" });
    else if (yeniIdler.indexOf(id) !== n) ekle("yeni_kapsam_ogeleri", `Öğe ${n + 1}: ${id} bu formda iki kez eklendi.`, { indeks: n, alt: "id" });
    const tanim = o.definition.trim();
    if (!tanim) ekle("yeni_kapsam_ogeleri", `Öğe ${n + 1}: tanım boş olamaz.`, { indeks: n, alt: "definition" });
    else if (tanim.length > TANIM_EN_COK) ekle("yeni_kapsam_ogeleri", `Öğe ${n + 1}: tanım en fazla ${TANIM_EN_COK} karakter.`, { indeks: n, alt: "definition" });
  });

  const covers = i.covers ?? [];
  if (covers.length === 0) ekle("covers", "En az bir kapsam öğesi seçin.");
  else {
    const tanimsizOnek = covers.filter((c) => !kimlikTeknigi(c));
    if (tanimsizOnek.length) ekle("covers", `Tekniği tanınmayan kapsam öğesi: ${tanimsizOnek.join(", ")}.`);
    const tanimli = new Set([...ozetIdleri, ...yeniIdler]);
    const yok = covers.filter((c) => !tanimli.has(c) && kimlikTeknigi(c));
    // Özet varsa core her kapsam öğesini onda (ya da bu kayıtta eklenen yeni öğelerde) arar.
    if (ozet && yok.length) ekle("covers", `Kapsam listesinde olmayan öğe: ${yok.join(", ")}. Listeden seçin ya da yeni kapsam öğesi olarak ekleyin.`);
  }

  const durum = i.readiness ?? "ready";
  const aRefs = i.assumption_refs ?? [];
  const qRefs = i.open_question_refs ?? [];
  // K10: özet yoksa (özetsiz IDE üretimi) atıfların tanımlılığı denetlenmez.
  if (ozet) {
    const tanimli = new Set([...ozet.assumptions.map((a) => a.id), ...ozet.open_questions.map((q) => q.id)]);
    const atifYok = [...aRefs, ...qRefs].filter((r) => !tanimli.has(r));
    if (atifYok.length) ekle("readiness", `Kayıt özetinde tanımlı olmayan atıf: ${atifYok.join(", ")}.`);
  }
  if (i.steps.length === 0) ekle("steps", "En az bir adım ekleyin.");
  const bosEylem = i.steps.filter((s) => !s.action).map((s) => s.id);
  if (bosEylem.length) ekle("steps", `Her adımın eylemi dolu olmalı (boş: ${bosEylem.join(", ")}).`);
  const hazirAdi = (d: string) => `“${CASE_HAZIRLIK[d]?.etiket ?? d}”`;
  if (durum === "ready" || durum === "assumption_dependent") {
    const bosBeklenen = i.steps.filter((s) => !s.expected).map((s) => s.id);
    if (bosBeklenen.length) ekle("steps", `Her adımın beklenen sonucu dolu olmalı (boş: ${bosBeklenen.join(", ")}).`);
    if (!i.expected_result) ekle("expected_result", "Beklenen sonuç boş olamaz.");
  }
  if (durum === "ready" && (aRefs.length || qRefs.length)) ekle("readiness", `${hazirAdi("ready")} case açık soruya ya da varsayıma atıf yapamaz: atıfları boşaltın.`);
  if (durum === "assumption_dependent" && aRefs.length === 0) ekle("readiness", `${hazirAdi("assumption_dependent")} case en az bir varsayıma atıf yapmalı.`);
  if (durum === "blocked") {
    if (qRefs.length === 0) ekle("readiness", `${hazirAdi("blocked")} case en az bir açık soruya atıf yapmalı.`);
    if (i.expected_result) ekle("expected_result", `${hazirAdi("blocked")} case'te beklenen sonuç boş kalır; soru yanıtlanınca yazılır.`);
  }
  if (!i.priority_rationale) ekle("priority_rationale", "Öncelik gerekçesi boş olamaz.");
  else if (i.priority_rationale.length > GEREKCE_EN_COK) ekle("priority_rationale", `Öncelik gerekçesi en fazla ${GEREKCE_EN_COK} karakter.`);
  const veriler = i.test_data ?? [];
  if (veriler.some((v) => !v.name)) ekle("test_data", "Her test verisinin adı dolu olmalı.");
  const sentetikDegil = veriler.filter((v) => v.name && !v.synthetic).map((v) => v.name);
  if (sentetikDegil.length) ekle("test_data", `Test verisi sentetik olmalı (gerçek veri kullanılmaz): ${sentetikDegil.join(", ")}.`);
  // Asistan taslağında atfa çevrilemeyen gizli değer `•••` gelir; kayıt maskeli değeri reddeder (422).
  // Hata, maskeli değerin bulunduğu alana bağlanır ki kullanıcı onu düzeltsin.
  const MASKE = "•••";
  const maskeMesaji = "Maskeli gizli değer (•••) kaydedilemez; değeri {veri:anahtar} atfıyla değiştirin.";
  const maskeli: [FormAlani, unknown][] = [
    ["title", i.title],
    ["preconditions", i.preconditions],
    ["steps", i.steps],
    ["expected_result", i.expected_result],
    ["test_data", i.test_data],
    ["teardown", i.teardown],
    ["priority_rationale", i.priority_rationale],
  ];
  for (const [alan, deger] of maskeli) if (JSON.stringify(deger ?? "").includes(MASKE)) ekle(alan, maskeMesaji);
  yeniOgeler.forEach((o, n) => o.definition.includes(MASKE) && ekle("yeni_kapsam_ogeleri", `Öğe ${n + 1}: ${maskeMesaji}`, { indeks: n, alt: "definition" }));
  return h;
}

// ------------------------------------------------------------------ sunucu hataları

const HAZIRLIK_ADI = (d: string) => `“${CASE_HAZIRLIK[d]?.etiket ?? d}”`;
const TUR_ADI: Record<string, string> = {
  string: "metin",
  array: "liste",
  object: "nesne",
  boolean: "evet/hayır",
  integer: "tam sayı",
  number: "sayı",
  null: "boş değer",
};
const hamAd = (x: string) => HAM_ALAN_ADI[x] ?? x;

/**
 * Bilinen sunucu mesajlarının Türkçe karşılıkları (jsonschema İngilizce mesajları ve core
 * `consistency_problems` / `content_errors` metinleri). Bilinmeyen mesaj olduğu gibi kalır.
 */
const SEMA_CEVIRI: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^'([^']+)' is a required property$/, (m) => `Zorunlu alan eksik: ${hamAd(m[1])}.`],
  [/^(?:\[\]|'') (?:is too short|should be non-empty)$/, () => "Boş olamaz."],
  [/^\[.*\] is too short$/s, () => "Daha fazla öğe gerekli."],
  [/^'.*' is too short$/s, () => "Çok kısa."],
  [/^\[.*\] is too long$/s, () => "Öğe sayısı sınırı aşıldı."],
  [/^'.*' is too long$/s, () => "Çok uzun."],
  [/^(.*) is not one of \[.*\]$/s, (m) => `Geçersiz değer: ${m[1]}.`],
  [/^(.*) does not match '.*'$/s, (m) => `Biçimi geçersiz: ${m[1]}.`],
  [/^(.*) is not of type '(\w+)'$/s, (m) => `Türü geçersiz (${TUR_ADI[m[2]] ?? m[2]} bekleniyor).`],
  [/^Additional properties are not allowed \((.*) (?:was|were) unexpected\)$/s, (m) => `Tanınmayan alan: ${m[1].replace(/'/g, "")}.`],
  [/^(.*) has non-unique elements$/s, () => "Yinelenen öğe var."],
  [/^(.*) is not valid under any of the given schemas$/s, (m) => `Geçersiz değer: ${m[1]}.`],
  [/^(.*) should not be valid under .*$/s, () => "İzin verilmeyen değer."],
];
/** core tutarlılık (`consistency_problems`) ve kayıt denetimi metinleri. */
const CORE_CEVIRI: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^tanımlı olmayan kapsam öğesi: (.+)$/, (m) => `Kapsam listesinde olmayan öğe: ${m[1]}. Listeden seçin ya da yeni kapsam öğesi olarak ekleyin.`],
  [/^(\w+) tekniği için covers'ta '([^']+)' kapsam öğesi yok$/, (m) => `${m[1]} tekniği için ${m[2]} ile başlayan kapsam öğesi seçilmedi.`],
  [/^technique'te tekniği olmayan kapsam öğesi: (.+)$/, (m) => `Kapsam öğesinin tekniği seçili değil: ${m[1]}.`],
  [/^tanımlı olmayan varsayım: (.+)$/, (m) => `Kayıt özetinde tanımlı olmayan varsayım: ${m[1]}.`],
  [/^tanımlı olmayan açık soru: (.+)$/, (m) => `Kayıt özetinde tanımlı olmayan açık soru: ${m[1]}.`],
  [/^'ready' case varsayıma ya da açık soruya atıf yapamaz.*$/s, () => `${HAZIRLIK_ADI("ready")} case açık soruya ya da varsayıma atıf yapamaz: atıfları boşaltın.`],
  [/^'assumption_dependent' case en az bir varsayıma atıf yapmalı.*$/s, () => `${HAZIRLIK_ADI("assumption_dependent")} case en az bir varsayıma atıf yapmalı.`],
  [/^'blocked' case en az bir açık soruya atıf yapmalı.*$/s, () => `${HAZIRLIK_ADI("blocked")} case en az bir açık soruya atıf yapmalı.`],
  [/^'blocked' case'in beklenen sonucu.*boş olmalı.*$/s, () => `${HAZIRLIK_ADI("blocked")} case'te beklenen sonuç boş kalır; soru yanıtlanınca yazılır.`],
  [/^'(\w+)' case'te beklenen sonuç boş olamaz$/, (m) => `${HAZIRLIK_ADI(m[1])} case'te beklenen sonuç boş olamaz.`],
  [/^'(\w+)' case'te adımın beklenen sonucu boş olamaz: (.+)$/, (m) => `${HAZIRLIK_ADI(m[1])} case'te her adımın beklenen sonucu dolu olmalı (boş: ${m[2]}).`],
  [/^'ready' case 'AÇIK NOKTA' içeremez \((.*?)\).*$/s, (m) => `${HAZIRLIK_ADI("ready")} case 'AÇIK NOKTA' içeremez (${m[1].split(", ").map(hamAd).join(", ")}); bilinmeyen noktayı varsayım ya da açık soruyla işaretleyin.`],
  [/^test verisi sentetik olmalı.*$/, () => "Test verisi sentetik olmalı (gerçek veri kullanılmaz)."],
  [/^saldırı verisi yalnız test_data'da yer alır; şu alanlarda da geçiyor: (.*?) \(.*\)$/s, (m) => `Güvenlik testi girdisi yalnız test verisinde yazılır; şu alanlarda da geçiyor: ${m[1].split(", ").map(hamAd).join(", ")}. Adımlarda verinin adıyla anın.`],
  [/^gereksinimde olmayan kabul kriteri: (.+)$/, (m) => `Gereksinimde olmayan kabul kriteri: ${m[1]}.`],
  [/^katalogda olmayan anahtar: (.+)$/, (m) => `Test verisi kataloğunda olmayan anahtar: ${m[1]}.`],
  [/^mevcut (.+) case'iyle aynı içerik; kaydedilemez$/, (m) => `Mevcut ${m[1]} case'iyle aynı içerik; bu hâliyle kaydedilemez.`],
  [/^mevcut (.+) case'iyle aynı başlık; tekrar olabilir$/, (m) => `Mevcut ${m[1]} case'iyle aynı başlık; tekrar olabilir.`],
  [/^yinelenen kimlik: (.+)$/, (m) => `Yinelenen kimlik: ${m[1]}.`],
  [/^taslakta atfa çevrilemeyen gizli değer maskelendi.*$/s, () => "Taslakta atfa çevrilemeyen gizli değer maskelendi (•••): kaydetmeden önce değeri {veri:anahtar} atfıyla değiştirin."],
];

/** Ham alan adlarının mesaj içi geçişleri (çeviri tablosunda olmayan mesajlar için de). */
const HAM_IFADELER: [RegExp, string][] = [
  [/\bcovers'ta\b/g, "kapsam öğelerinde"],
  [/\btechnique'te\b/g, "tekniklerde"],
  [/\btest_data'da\b/g, "test verisinde"],
  [/\s*\((?:expected_result|assumption_refs|open_question_refs)[^)]*\)/g, ""],
  [/\bexpected_result\b/g, "beklenen sonuç"],
  [/\bassumption_refs\b/g, "varsayım atıfları"],
  [/\bopen_question_refs\b/g, "açık soru atıfları"],
  [/\bacceptance_criteria_refs\b/g, "kabul kriteri atıfları"],
  [/\bpriority_rationale\b/g, "öncelik gerekçesi"],
];

/** Sunucu mesajını Türkçeleştirir: bilinen kalıp → karşılığı; yoksa yalnız ham alan adları değişir. */
export function hataMesajiCevir(mesaj: string): string {
  return ceviri(mesaj).metin;
}

/** `kendiAdiyla`: mesaj alanı kendisi anıyor (core metni); şema mesajında alan adı öne eklenir. */
function ceviri(mesaj: string): { metin: string; kendiAdiyla: boolean } {
  const m = mesaj.trim();
  for (const [desen, cevir] of CORE_CEVIRI) {
    const e = m.match(desen);
    if (e) return { metin: cevir(e), kendiAdiyla: true };
  }
  for (const [desen, cevir] of SEMA_CEVIRI) {
    const e = m.match(desen);
    if (e) return { metin: cevir(e), kendiAdiyla: false };
  }
  const metin = HAM_IFADELER.reduce((s, [d, y]) => s.replace(d, y), m);
  return { metin: metin ? metin[0].toLocaleUpperCase("tr-TR") + metin.slice(1) : metin, kendiAdiyla: false };
}

const YOL = /^(?:\(kök\)|[A-Za-z_]\w*(?:(?:\.|\/)\w+|\[[^\]]*\])*)$/;
const ADIM_ALT: Record<string, string> = { action: "eylem", data: "veri", expected: "beklenen", id: "kimlik" };

/** Yol parçaları → alanın içindeki konumun okunur adı ("S1 beklenen", "Veri 2 ad", "Öğe 1 kimlik"). */
function konumAdi(kok: string, parca: string | undefined, alt: string | undefined): string {
  if (parca === undefined) return "";
  const n = /^\d+$/.test(parca) ? Number(parca) : null;
  const altAd = alt ? ` ${kok === "steps" ? (ADIM_ALT[alt] ?? alt) : hamAd(alt)}` : "";
  if (kok === "steps") return `${n !== null ? `S${n + 1}` : parca}${altAd}`;
  if (kok === "test_data") return `${n !== null ? `Veri ${n + 1}` : `“${parca}”`}${altAd}`;
  if (kok === "yeni_kapsam_ogeleri") return `${n !== null ? `Öğe ${n + 1}` : parca}${altAd}`;
  return `${n !== null ? `${n + 1}. öğe` : parca}${altAd}`;
}

/**
 * Sunucu `hatalar` listesi ("alan: mesaj") → alan bazlı hatalar. Önek `icerik.`, `steps/0/action`
 * (jsonschema yolu), `steps[2].action`, `steps.2.action` ve `yeni_kapsam_ogeleri[0].id` biçimlerinde
 * olabilir; adım sırası S1.. olarak, mesaj Türkçe (bilinen kalıp) ve kullanıcı alan adlarıyla
 * gösterilir. Tanınmayan önekli madde genel hata kalır.
 */
export function sunucuHatalari(hatalar: readonly string[] | null | undefined): FormHatasi[] {
  return (hatalar ?? []).map((m): FormHatasi => {
    const ayrac = m.indexOf(":");
    const genel = (): FormHatasi => ({ alan: null, mesaj: hataMesajiCevir(m) });
    if (ayrac <= 0) return genel();
    const onek = m.slice(0, ayrac).trim();
    if (!YOL.test(onek)) return genel();
    const govde = m.slice(ayrac + 1).trim();
    const parcalar = onek
      .replace(/^icerik[./]/, "")
      .replace(/\[([^\]]*)\]/g, "/$1")
      .split(/[./]/)
      .filter(Boolean);
    let kok = parcalar[0] ?? "";
    const { metin: cevrilmis, kendiAdiyla } = ceviri(govde);
    if (kok === "(kök)") {
      // Kök düzeyinde eksik alan: mesajdaki alan adına bağlanır.
      const eksik = govde.match(/^'([^']+)' is a required property$/)?.[1];
      kok = eksik ?? "";
      if (!kok) return { alan: null, mesaj: cevrilmis };
    }
    const alan: FormAlani | null = (FORM_ALANLARI as readonly string[]).includes(kok) ? (kok as FormAlani) : (ALAN_ESI[kok] ?? null);
    if (!alan) return genel();
    const konum = konumAdi(kok, parcalar[1], parcalar[2]);
    const indeks = parcalar[1] !== undefined && /^\d+$/.test(parcalar[1]) ? Number(parcalar[1]) : undefined;
    // Eşlenen alan başka bir şemanın alanıysa (ör. teknik → kapsam) mesaj o alanı adıyla anar.
    const esAdi = alan !== kok && kok !== "icerik" && !kendiAdiyla ? (HAM_ALAN_ADI[kok] ?? kok) : "";
    const onAd = [esAdi, konum].filter(Boolean).join(" ");
    return {
      alan,
      mesaj: `${onAd ? `${onAd}: ` : ""}${cevrilmis}`,
      ...(alan === "yeni_kapsam_ogeleri" && indeks !== undefined ? { indeks, ...(parcalar[2] ? { alt: parcalar[2] } : {}) } : {}),
    };
  });
}

// ------------------------------------------------------------------ asistan

/**
 * Asistan taslağı → form içeriği. Taslak v3 değilse v3'e tamamlanır; gereksinimde olmayan kabul
 * kriteri atfı forma alınmaz (listesi döner, kullanıcıya söylenir). Boş adım listesi tek boş adım olur.
 */
export function taslagiFormaCevir(taslak: TestCaseIcerik, acler: readonly KabulKriteri[]): { icerik: TestCaseIcerik; atilanAc: string[] } {
  // K18: v3 case'te risk yok (sunucu reddeder); taslak taşısa da forma alınmaz.
  const { risk: _risk, ...v3 } = caseIcerikUyarla({ ...bosIcerik(), ...taslak });
  void _risk;
  const bilinen = new Set(acler.map((a) => a.ref.toUpperCase()));
  const refler = v3.acceptance_criteria_refs.map((r) => r.trim().toUpperCase());
  const icerik: TestCaseIcerik = {
    ...v3,
    // Model şeması `AI-generated` ister; elle case taşımaz (core da ayıklar): forma alınmaz.
    tags: v3.tags.filter((t) => !aiEtiketiMi(t)),
    acceptance_criteria_refs: refler.filter((r) => bilinen.has(r)),
    steps: v3.steps.length ? v3.steps : bosIcerik().steps,
    priority_rationale: dolu(v3.priority_rationale) ? v3.priority_rationale : ONCELIK_GEREKCE_ONERISI[(v3.priority ?? "P2") as CaseOnceligi] ?? "",
  };
  return { icerik, atilanAc: refler.filter((r) => !bilinen.has(r)) };
}

const YARDIM_DURUMLARI = ["running", "done", "failed"] as const;

function kapsamOgeleriUyarla(x: unknown): KapsamOgesi[] {
  if (!Array.isArray(x)) return [];
  return x
    .filter((o): o is Record<string, unknown> => !!o && typeof o === "object")
    .map((o) => ({
      id: typeof o.id === "string" ? o.id : "",
      ac_ref: typeof o.ac_ref === "string" && o.ac_ref ? o.ac_ref : null,
      definition: typeof o.definition === "string" ? o.definition : "",
      valid: o.valid !== false,
    }))
    .filter((o) => o.id || o.definition);
}

/** `GET …/case-draft-assist/{job_id}` yanıt uyarlaması (bilinmeyen durum "running" sayılmaz: hata). */
export function caseYardimDurumuUyarla(ham: unknown): CaseYardimDurumu {
  const h = ham && typeof ham === "object" ? (ham as Record<string, unknown>) : {};
  const durum = (YARDIM_DURUMLARI as readonly string[]).includes(h.durum as string) ? (h.durum as CaseYardimDurumu["durum"]) : "failed";
  const metinYaDaNull = (x: unknown) => (typeof x === "string" && x.trim() ? x : null);
  const taslak = h.taslak && typeof h.taslak === "object" ? caseIcerikUyarla({ readiness: "ready", ...(h.taslak as object) }) : null;
  return {
    durum,
    taslak,
    aciklama: metinYaDaNull(h.aciklama),
    uyarilar: Array.isArray(h.uyarilar) ? h.uyarilar.filter((u): u is string => typeof u === "string") : [],
    ai_call_id: metinYaDaNull(h.ai_call_id),
    hata: metinYaDaNull(h.hata) ?? (durum === "failed" && !(YARDIM_DURUMLARI as readonly string[]).includes(h.durum as string) ? "Asistan yanıtı okunamadı." : null),
    yeni_kapsam_ogeleri: kapsamOgeleriUyarla(h.yeni_kapsam_ogeleri),
  };
}

/**
 * K10: yardım bağı (`yardim_call_id`) ancak form içeriği asistanın taslağından geliyorsa gönderilir.
 * Form boşaltıldıysa ya da başlık ve tüm adım eylemleri taslaktakinden farklıysa (tamamen yeniden
 * yazıldı) bağ düşer.
 */
export function yardimBagiSurerMi(simdi: TestCaseIcerik, taslak: TestCaseIcerik | null, yeniOgeler: readonly KapsamOgesi[] = []): boolean {
  if (!taslak || formBosMu(simdi, yeniOgeler)) return false;
  const norm = (x: string) => x.trim().toLocaleLowerCase("tr-TR");
  const baslikAyni = !!taslak.title.trim() && norm(simdi.title) === norm(taslak.title);
  const eylemler = new Set(taslak.steps.map((s) => norm(s.action)).filter(Boolean));
  const adimKaldi = simdi.steps.some((s) => eylemler.has(norm(s.action)));
  return baslikAyni || adimKaldi;
}

/** Gereksinimin EN SON üretiminin özeti (en büyük `uretim_no`); üretim yoksa null. */
export function sonUretimOzeti(uretimler: readonly CaseUretimOzeti[] | null | undefined): CaseUretimOzeti | null {
  if (!uretimler?.length) return null;
  return uretimler.reduce((a, b) => (b.uretim_no > a.uretim_no ? b : a));
}

/**
 * Formun kimlik seçicileri ve istemci denetiminin kullandığı özet (§4.4): core `kayit_ozeti`
 * (derinleştirme sonrası birleşik özet; null = özet yok). Alan yoksa (eski core) son üretimin özeti.
 */
export function kayitOzeti(k: Pick<CaseKapsamOzeti, "uretimler" | "kayit_ozeti"> | null | undefined): CaseUretimOzeti | null {
  if (!k) return null;
  if (k.kayit_ozeti !== undefined) return k.kayit_ozeti;
  return sonUretimOzeti(k.uretimler);
}
