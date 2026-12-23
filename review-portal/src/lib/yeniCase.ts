// 015 elle case ekleme (specs/015-manuel-case/ANALIZ.md §4.1–§4.3): "Yeni case" formunun ve
// "Asistana anlat" yardımının saf kuralları. Form v3 içerikle çalışır; nihai doğrulama sunucudadır
// (`content_errors`, 422 `hatalar: ["alan: mesaj"]`). Asistan formu doldurur, kaydı kullanıcı yapar.
import type { CaseUretimOzeti, CaseYardimDurumu, CaseTestVerisi, GereksinimDurumu, KabulKriteri, TestAdimi, TestCaseIcerik } from "../api/types";
import { caseIcerikUyarla } from "../api/uyum";
import { TEKNIK_ONEKI } from "./tasarimModeli";

/** Talimatın üst sınırı (sözleşme: ≤2000 karakter). */
export const TALIMAT_EN_COK = 2000;
/** Başlık üst sınırı (v3 şeması; düzeltme formuyla aynı). */
export const BASLIK_EN_COK = 120;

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

/** Kullanıcıya her taslakta söylenen not (ANALIZ §4.2 ilkesi). */
export const ASISTAN_NOTU = "Asistanın önerisi; kaydetmeden önce gözden geçirin. Kaydı siz yaparsınız, asistan hiçbir şey kaydetmez.";

/** Formun alanları (422 `hatalar` öneki ve istemci doğrulaması bu anahtarlarla eşleşir). */
export const FORM_ALANLARI = [
  "title",
  "type",
  "acceptance_criteria_refs",
  "technique",
  "covers",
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
  technique: "Test tasarım teknikleri",
  covers: "Kapsadığı öğeler",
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

export interface FormHatasi {
  /** Eşleşen form alanı; null: alana bağlanamayan (genel) hata. */
  alan: FormAlani | null;
  mesaj: string;
}

/** Boş v3 case: tek boş adım, "Hazır", P2. */
export function bosIcerik(): TestCaseIcerik {
  return {
    title: "",
    type: "positive",
    technique: [],
    covers: [],
    priority: "P2",
    priority_rationale: "",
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

/** Kullanıcı formda bir şey yazdı mı (boş formda asistan taslağı doğrudan uygulanır). */
export function formBosMu(i: TestCaseIcerik): boolean {
  return (
    !dolu(i.title) &&
    i.acceptance_criteria_refs.length === 0 &&
    (i.technique ?? []).length === 0 &&
    (i.covers ?? []).length === 0 &&
    !dolu(i.priority_rationale) &&
    i.preconditions.every((x) => !dolu(x)) &&
    i.steps.every((s) => !dolu(s.action) && !dolu(s.data) && !dolu(s.expected)) &&
    !dolu(i.expected_result) &&
    (i.test_data ?? []).length === 0 &&
    (i.teardown ?? []).every((x) => !dolu(x)) &&
    i.tags.length === 0
  );
}

/** Gönderilecek içerik: metinler kırpılır, boş satırlar atılır, adımlar S1..Sn yeniden numaralanır. */
export function icerikTemizle(i: TestCaseIcerik): TestCaseIcerik {
  const liste = (l: string[] | undefined) => (l ?? []).map((x) => x.trim()).filter(Boolean);
  const adimlar: TestAdimi[] = i.steps.map((s, j) => ({
    id: `S${j + 1}`,
    action: s.action.trim(),
    data: dolu(s.data) ? s.data!.trim() : null,
    expected: s.expected.trim(),
  }));
  const veriler: CaseTestVerisi[] = (i.test_data ?? []).map((v) => ({ ...v, name: v.name.trim(), class: v.class?.trim() || null }));
  return {
    ...i,
    title: i.title.trim(),
    priority_rationale: (i.priority_rationale ?? "").trim(),
    acceptance_criteria_refs: [...new Set(i.acceptance_criteria_refs.map((x) => x.trim().toUpperCase()).filter(Boolean))],
    covers: [...new Set(liste(i.covers))],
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

/**
 * Kaydetmeden önceki istemci denetimi (sunucu `content_errors`'ın özeti; asıl karar sunucuda).
 * `acler`: gereksinimin kabul kriterleri (atıf bunlardan biri olmalı, K7).
 */
export function istemciHatalari(
  ham: TestCaseIcerik,
  acler: readonly KabulKriteri[],
  /** Gereksinimin EN SON üretiminin özeti: kapsam öğesi ve atıflar yalnız bunun kimlikleri olabilir (eskisi 422). */
  ozet?: Pick<CaseUretimOzeti, "coverage_items" | "open_questions" | "assumptions"> | null,
): FormHatasi[] {
  const i = icerikTemizle(ham);
  const h: FormHatasi[] = [];
  const ekle = (alan: FormAlani | null, mesaj: string) => h.push({ alan, mesaj });
  if (!i.title) ekle("title", "Başlık boş olamaz.");
  else if (i.title.length > BASLIK_EN_COK) ekle("title", `Başlık en fazla ${BASLIK_EN_COK} karakter.`);
  const acRefleri = new Set(acler.map((a) => a.ref.toUpperCase()));
  if (i.acceptance_criteria_refs.length === 0) ekle("acceptance_criteria_refs", "En az bir kabul kriteri seçin.");
  else {
    const bilinmeyen = i.acceptance_criteria_refs.filter((r) => !acRefleri.has(r));
    if (bilinmeyen.length) ekle("acceptance_criteria_refs", `Gereksinimde olmayan kabul kriteri: ${bilinmeyen.join(", ")}.`);
  }
  if ((i.technique ?? []).length === 0) ekle("technique", "En az bir test tasarım tekniği seçin.");
  const covers = i.covers ?? [];
  if (covers.length === 0) ekle("covers", "En az bir kapsam öğesi yazın (ör. EP-V1).");
  else {
    const eksikOnek = (i.technique ?? []).filter((t) => {
      const onek = (TEKNIK_ONEKI as Record<string, string>)[t];
      return onek && !covers.some((c) => c.startsWith(onek));
    });
    if (eksikOnek.length) ekle("covers", `Seçili teknik için kapsam öğesi yok: ${eksikOnek.map((t) => `${t} → ${(TEKNIK_ONEKI as Record<string, string>)[t]}…`).join(", ")}.`);
  }
  if (ozet) {
    const ogeler = new Set(ozet.coverage_items.map((o) => o.id));
    const yok = covers.filter((c) => !ogeler.has(c));
    if (ogeler.size && yok.length) ekle("covers", `Son üretimde tanımlı olmayan kapsam öğesi: ${yok.join(", ")}.`);
    const tanimli = new Set([...ozet.assumptions.map((a) => a.id), ...ozet.open_questions.map((q) => q.id)]);
    const atifYok = [...(i.assumption_refs ?? []), ...(i.open_question_refs ?? [])].filter((r) => !tanimli.has(r));
    if (atifYok.length) ekle("readiness", `Son üretimde tanımlı olmayan atıf: ${atifYok.join(", ")}.`);
  }
  if (i.steps.length === 0) ekle("steps", "En az bir adım ekleyin.");
  const bosEylem = i.steps.filter((s) => !s.action).map((s) => s.id);
  if (bosEylem.length) ekle("steps", `Her adımın eylemi dolu olmalı (boş: ${bosEylem.join(", ")}).`);
  const hazir = (i.readiness ?? "ready") === "ready";
  if (hazir || i.readiness === "assumption_dependent") {
    const bosBeklenen = i.steps.filter((s) => !s.expected).map((s) => s.id);
    if (bosBeklenen.length) ekle("steps", `Her adımın beklenen sonucu dolu olmalı (boş: ${bosBeklenen.join(", ")}).`);
    if (!i.expected_result) ekle("expected_result", "Beklenen sonuç boş olamaz.");
  }
  if (hazir && ((i.assumption_refs ?? []).length || (i.open_question_refs ?? []).length)) {
    ekle("readiness", '"Hazır" case açık soruya ya da varsayıma atıf yapamaz: atıfları boşaltın.');
  }
  const veriler = i.test_data ?? [];
  if (veriler.some((v) => !v.name)) ekle("test_data", "Her test verisinin adı dolu olmalı.");
  const sentetikDegil = veriler.filter((v) => v.name && !v.synthetic).map((v) => v.name);
  if (sentetikDegil.length) ekle("test_data", `Test verisi sentetik olmalı (gerçek veri kullanılmaz): ${sentetikDegil.join(", ")}.`);
  if (JSON.stringify(i).includes("•••")) ekle(null, "Formda maskeli gizli değer (•••) var; gizli değeri {veri:anahtar} atfı olarak yazın.");
  return h;
}

/**
 * Sunucu `hatalar` listesi ("alan: mesaj") → alan bazlı hatalar. Önek `icerik.`/`steps[2].action`/
 * `steps.2.action` biçiminde olabilir; tanınmayan önekli madde genel hata kalır (metni aynen).
 */
export function sunucuHatalari(hatalar: readonly string[] | null | undefined): FormHatasi[] {
  return (hatalar ?? []).map((m) => {
    const ayrac = m.indexOf(":");
    if (ayrac <= 0) return { alan: null, mesaj: m };
    const onek = m.slice(0, ayrac).trim().replace(/^icerik\./, "");
    const kok = onek.split(/[.[]/)[0] as FormAlani;
    if (!(FORM_ALANLARI as readonly string[]).includes(kok)) return { alan: null, mesaj: m };
    const ayrinti = onek !== kok ? `${onek.slice(kok.length).replace(/^\./, "")} ` : "";
    return { alan: kok, mesaj: `${ayrinti}${m.slice(ayrac + 1).trim()}`.trim() };
  });
}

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
  };
  return { icerik, atilanAc: refler.filter((r) => !bilinen.has(r)) };
}

const YARDIM_DURUMLARI = ["running", "done", "failed"] as const;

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
  };
}

/** Gereksinimin EN SON üretiminin özeti (en büyük `uretim_no`); üretim yoksa null. */
export function sonUretimOzeti(uretimler: readonly CaseUretimOzeti[] | null | undefined): CaseUretimOzeti | null {
  if (!uretimler?.length) return null;
  return uretimler.reduce((a, b) => (b.uretim_no > a.uretim_no ? b : a));
}
