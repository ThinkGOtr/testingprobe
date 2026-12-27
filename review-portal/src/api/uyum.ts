// core-api yanıtlarını portalın türlerine uyarlayan saf dönüştürücüler.
// core-api'nin gerçek şekli (platform şeridi) ile portalın beklediği şekil farklı olduğunda burada
// eşlenir; mock arka uç zaten portal şeklini döndürdüğü için iki şekil de kabul edilir.

import { caseOtomasyonAlanlari, otomatikAkisUyarla } from "./uyumOtomasyon";
import type {
  ApDurumu,
  Bulgu,
  DenetimOlayi,
  DenetimYaniti,
  BulguDurumu,
  BulguKarari,
  BulguTuru,
  AcikSoru,
  PoSoruDurumu,
  CaseAlanFarki,
  CaseDurumu,
  CaseHazirlik,
  CaseKapsamOzeti,
  CaseTeknigi,
  CaseUretimOzeti,
  DogrulamaNoktasi,
  KapsamOgesi,
  KapsamOrani,
  KapsamSatiri,
  KapsayanCase,
  NegatifKapsamKarari,
  CaseTestVerisi,
  Varsayim,
  CiktiModu,
  Gereksinim,
  GereksinimDetay,
  GereksinimDurumu,
  GuardBilgisi,
  GuardDurumu,
  KabulKriteri,
  Kanit,
  OnInceleme,
  OnIncelemeSorusu,
  PoCevabi,
  PoDurumu,
  PoIstegi,
  RetNedeni,
  SonHata,
  SonKontrol,
  TestAdimi,
  SonOnay,
  TestCase,
  TestCaseIcerik,
  SonYayin,
  YayinOnizleme,
  YayinOnizlemeKalemi,
  YayinSonucKalemi,
  YayinSonucu,
  YayinTopluHata,
  XrayBaglanti,
  ZincirDogrulama,
  OncekiTur,
  Rol,
  SiradakiAdim,
} from "./types";
import { caseOracleAlani } from "./uyumKalite";

/** core-api GET /audit gövdesi (tp_core.api.routers.audit.AuditOut). */
interface CoreDenetimOlayi {
  id: number | string;
  zaman: string;
  aktor: string;
  eylem: string;
  nesne: string | null;
  ozet: unknown;
  prev_hash: string;
  hash: string;
}

interface CoreDenetimYaniti {
  events: CoreDenetimOlayi[];
  tip_hash: string;
  next_before_id: number | null;
  verify?: {
    ok: boolean;
    count: number;
    tip_hash: string;
    broken_at: number | null;
    reason: string | null;
  } | null;
}

export function nesneMi(x: unknown): x is Record<string, unknown> {
  return typeof x === "object" && x !== null && !Array.isArray(x);
}

/** Denetim özeti (jsonb) tabloda tek satır metin olarak gösterilir; boş nesne → "". */
export function ozetMetni(ozet: unknown): string {
  if (ozet === null || ozet === undefined) return "";
  if (typeof ozet === "string") return ozet;
  if (nesneMi(ozet) && Object.keys(ozet).length === 0) return "";
  try {
    return JSON.stringify(ozet);
  } catch {
    return String(ozet);
  }
}

/** GET /audit yanıtını portal şekline çevirir (core-api veya mock şekli). */
export function denetimiUyarla(govde: unknown, simdi: () => Date = () => new Date()): DenetimYaniti {
  if (nesneMi(govde) && Array.isArray(govde.olaylar)) {
    return govde as unknown as DenetimYaniti; // zaten portal şekli (mock)
  }
  if (!nesneMi(govde) || !Array.isArray(govde.events)) {
    throw new Error("Beklenmeyen denetim yanıtı");
  }
  const core = govde as unknown as CoreDenetimYaniti;
  const olaylar: DenetimOlayi[] = core.events.map((e) => ({
    id: String(e.id),
    sira: Number(e.id),
    aktor: e.aktor,
    eylem: e.eylem,
    nesne: e.nesne ?? "",
    ozet: ozetMetni(e.ozet),
    zaman: e.zaman,
    prev_hash: e.prev_hash,
    hash: e.hash,
  }));
  const v = core.verify;
  const dogrulama: ZincirDogrulama | null = v
    ? {
        gecerli: v.ok,
        kontrol_edilen: v.count,
        ilk_kirik_id: v.broken_at === null ? null : String(v.broken_at),
        son_hash: v.tip_hash || null,
        zaman: simdi().toISOString(),
      }
    : null;
  return { olaylar, dogrulama, sonraki: core.next_before_id === null || core.next_before_id === undefined ? null : String(core.next_before_id) };
}

// ---------------------------------------------------------------------------------------------
// Demo-A uçları (gereksinim, bulgu, case, yayın). Özellik şeritleri yanıtı portal şekliyle
// (types.ts) döndürmelidir; şekil henüz kesinleşmediği için veritabanı kolon adları (tur,
// kanitlar, onerilen_metin, analist_karari, uretim_modu, po_onaylayan …) da kabul edilir.
// Çıktı modu bilinmiyorsa `null` kalır: rozet gösterilmez ama "live" da uydurulmaz.


export type Ham = Record<string, unknown>;

export const metin = (x: unknown, varsayilan = ""): string => (typeof x === "string" ? x : varsayilan);
export const metinYaDaNull = (x: unknown): string | null => (typeof x === "string" && x !== "" ? x : null);
export const sayi = (x: unknown, varsayilan = 0): number => (typeof x === "number" && Number.isFinite(x) ? x : varsayilan);
export const sayiYaDaNull = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
export const kimlik = (x: unknown): string => (typeof x === "string" || typeof x === "number" ? String(x) : "");
/** İlk tanımlı (undefined olmayan) alan. */
export const ilk = (o: Ham, ...adlar: string[]): unknown => {
  for (const a of adlar) if (o[a] !== undefined) return o[a];
  return undefined;
};

/** Liste yanıtı: dizi ya da `{items|kayitlar|data: [...]}`. */
export function listeUyarla<T>(govde: unknown, donustur: (x: Ham) => T): T[] {
  const dizi = Array.isArray(govde)
    ? govde
    : nesneMi(govde)
      ? (([govde.items, govde.kayitlar, govde.data].find(Array.isArray) as unknown[] | undefined) ?? null)
      : null;
  if (!dizi) throw new Error("Beklenmeyen liste yanıtı");
  return dizi.filter(nesneMi).map(donustur);
}

/** Model geçidi modu; tanınmayan/eksik değer `null` (rozet yok, "live" uydurulmaz). */
export function modUyarla(x: unknown): CiktiModu | null {
  const m = typeof x === "string" ? x.toLowerCase().replace("-", "_") : "";
  return m === "live" || m === "replay" || m === "replay_miss" ? m : null;
}

export function kabulKriteriUyarla(x: unknown, i: number): KabulKriteri | null {
  if (typeof x === "string") {
    const e = /^\s*(AC\s*\d+)\s*[:.\-–]\s*(.*)$/i.exec(x);
    return e ? { ref: e[1].replace(/\s+/g, "").toUpperCase(), metin: e[2].trim() } : { ref: `AC${i + 1}`, metin: x.trim() };
  }
  if (!nesneMi(x)) return null;
  return {
    ref: metin(ilk(x, "ref", "id", "kod"), `AC${i + 1}`),
    metin: metin(ilk(x, "metin", "text", "aciklama")),
  };
}

const PO_ONAYLI_DURUMLAR = new Set(["po_approved", "modeling", "model_ready", "generating", "cases_ready", "done"]);

export function poUyarla(g: Ham): PoDurumu {
  const kanalVarsayilan: PoDurumu["kanal"] = g.kaynak === "free_text" ? "portal" : "jira";
  if (nesneMi(g.po)) {
    const p = g.po;
    const d = metin(p.durum);
    return {
      durum: d === "approved" || d === "pending" ? d : "not_requested",
      onaylayan: metinYaDaNull(p.onaylayan),
      ...(metinYaDaNull(p.onaylayan_ad) ? { onaylayan_ad: metinYaDaNull(p.onaylayan_ad) } : {}),
      zaman: metinYaDaNull(p.zaman),
      kanal: p.kanal === "portal" || p.kanal === "jira" ? p.kanal : kanalVarsayilan,
      onaylanan_hash: metinYaDaNull(ilk(p, "onaylanan_hash") ?? g.onaylanan_hash),
    };
  }
  const onaylayan = metinYaDaNull(g.po_onaylayan);
  const durum = metin(g.durum);
  const kaynak = metin(g.po_onay_kaynagi);
  return {
    durum: onaylayan && PO_ONAYLI_DURUMLAR.has(durum) ? "approved" : durum === "pending_po" ? "pending" : "not_requested",
    onaylayan,
    zaman: metinYaDaNull(g.po_onay_zamani),
    kanal: kaynak === "portal" ? "portal" : kaynak === "jira_label" ? "jira" : kanalVarsayilan,
    onaylanan_hash: metinYaDaNull(g.onaylanan_hash),
  };
}

function soruUyarla(x: Ham, i: number): OnIncelemeSorusu {
  return {
    id: kimlik(x.id) || `Q${i + 1}`,
    type: metin(ilk(x, "type", "tur"), "ambiguity") as OnIncelemeSorusu["type"],
    text: metin(ilk(x, "text", "metin")),
    ac_ref: metinYaDaNull(x.ac_ref),
    cevap: metinYaDaNull(x.cevap),
    ...("duzeltmeyle_degisti" in x ? { duzeltmeyle_degisti: x.duzeltmeyle_degisti === true } : {}),
    ...("kararla_cozuldu" in x ? { kararla_cozuldu: metinYaDaNull(x.kararla_cozuldu) } : {}),
  };
}

export function onIncelemeUyarla(x: unknown): OnInceleme | null {
  if (!nesneMi(x)) return null;
  const sorular = ilk(x, "questions", "sorular");
  return {
    verdict: x.verdict === "ready" ? "ready" : "needs_po",
    questions: Array.isArray(sorular) ? sorular.filter(nesneMi).map(soruUyarla) : [],
    jira_comment_id: metinYaDaNull(x.jira_comment_id),
    mode: modUyarla(ilk(x, "mode", "uretim_modu")),
    zaman: metin(ilk(x, "zaman", "olusturma")),
    ...("ozet" in x ? { ozet: metinYaDaNull(x.ozet) } : {}),
    ...(Array.isArray(x.ozet_sonra_degisen) ? { ozet_sonra_degisen: x.ozet_sonra_degisen.map((h) => metin(h)).filter(Boolean) } : {}),
  };
}

export function gereksinimUyarla(g: Ham): Gereksinim {
  const acHam = ilk(g, "kabul_kriterleri", "ac");
  const acler = Array.isArray(acHam) ? acHam.map(kabulKriteriUyarla).filter((a): a is KabulKriteri => a !== null) : [];
  const s = nesneMi(g.sayaclar) ? g.sayaclar : g;
  return {
    id: kimlik(g.id),
    kaynak: g.kaynak === "free_text" ? "free_text" : "jira",
    jira_key: metinYaDaNull(g.jira_key),
    baslik: metin(g.baslik),
    aciklama: metin(g.aciklama),
    kabul_kriterleri: acler,
    ac_missing: typeof g.ac_missing === "boolean" ? g.ac_missing : acler.length === 0,
    durum: metin(g.durum, "new") as GereksinimDurumu,
    ...(typeof g.adim === "number" ? { adim: g.adim } : {}),
    cekim_zamani: metin(ilk(g, "cekim_zamani", "olusturma")),
    po: poUyarla(g),
    sayaclar: {
      bulgu_acik: sayi(s.bulgu_acik),
      case_toplam: sayi(s.case_toplam),
      case_onayli: sayi(s.case_onayli),
    },
    ...(g.otomatik_akis !== undefined ? { otomatik_akis: otomatikAkisUyarla(g.otomatik_akis) } : {}),
    ...(typeof g.jira_durumu === "string" && g.jira_durumu ? { jira_durumu: g.jira_durumu } : {}),
    // UX IA-03 durum modeli (core yoksa alanlar yok; portal `lib/durumModeli` durumdan türetir).
    ...(typeof g.tur === "number" && g.tur >= 1 ? { tur: Math.round(g.tur) } : {}),
    ...(nesneMi(g.siradaki) ? { siradaki: siradakiUyarla(g.siradaki) } : {}),
    ...(g.onceki_tur !== undefined ? { onceki_tur: oncekiTurUyarla(g.onceki_tur) } : {}),
    ...(g.guard !== undefined ? { guard: guardUyarla(g.guard) } : {}),
    // Duman E-1: proje düzeyi AP durumu (bilinmeyen değer yok sayılır).
    ...(typeof g.ap_durumu === "string" && AP_DURUMLARI.has(g.ap_durumu) ? { ap_durumu: g.ap_durumu as ApDurumu } : {}),
  };
}

const AP_DURUMLARI: ReadonlySet<string> = new Set(["yok", "onay_bekleniyor", "acik", "kapali"]);

const GUARD_DURUMLARI: ReadonlySet<string> = new Set(["gozlem", "denetlenmedi", "durdu", "bekleniyor", "temel", "temiz"]);
const GUARD_KIPLERI: ReadonlySet<string> = new Set(["shadow", "enforce", "tp", "sim"]);

/** AP Guard gereksinim kararı (v4.1 §5.4); bilinmeyen durum → null (gösterilmez). */
export function guardUyarla(x: unknown): GuardBilgisi | null {
  if (!nesneMi(x) || typeof x.durum !== "string" || !GUARD_DURUMLARI.has(x.durum)) return null;
  const bulgular = Array.isArray(x.bulgular) ? x.bulgular.filter(nesneMi) : [];
  const span = (v: unknown): [number, number] | null =>
    Array.isArray(v) && v.length === 2 && v.every((n) => typeof n === "number") ? [v[0] as number, v[1] as number] : null;
  const sa = nesneMi(x.sonraki_adim) ? x.sonraki_adim : null;
  const sd = nesneMi(x.son_degisiklik) ? x.son_degisiklik : null;
  return {
    durum: x.durum as GuardDurumu,
    olay_no: metinYaDaNull(x.olay_no),
    check_id: metinYaDaNull(x.check_id),
    mode: (typeof x.mode === "string" && GUARD_KIPLERI.has(x.mode) ? x.mode : "shadow") as GuardBilgisi["mode"],
    gozlem_olay_sayisi: typeof x.gozlem_olay_sayisi === "number" ? x.gozlem_olay_sayisi : null,
    bulgular: bulgular.map((b) => ({
      check: metin(b.check),
      segment: metinYaDaNull(b.segment),
      span: span(b.span),
      hidden: typeof b.hidden === "boolean" ? b.hidden : null,
      ...(typeof b.metin === "string" ? { metin: b.metin } : {}),
    })),
    sonraki_adim: sa && typeof sa.etiket === "string" ? { etiket: sa.etiket, rol: metin(sa.rol, "analyst") } : null,
    ...(sd ? { son_degisiklik: { kim: metinYaDaNull(sd.kim), zaman: metinYaDaNull(sd.zaman) } } : {}),
  };
}

function siradakiUyarla(x: Ham): SiradakiAdim {
  return {
    adim_no: sayi(x.adim_no) || 1,
    ad: metin(x.ad),
    rol: typeof x.rol === "string" && x.rol ? (x.rol as Rol) : null,
    rol_etiketi: metin(x.rol_etiketi),
  };
}

function oncekiTurUyarla(x: unknown): OncekiTur | null {
  if (!nesneMi(x)) return null;
  return {
    case_toplam: sayi(x.case_toplam),
    case_onayli: sayi(x.case_onayli),
    case_yayinda: sayi(x.case_yayinda),
    pr_birlesen: sayi(x.pr_birlesen),
  };
}

/** Son tutarlılık kontrolü (`son_kontrol`); yoksa null. Mod tanınmazsa null ("live" uydurulmaz). */
export function sonKontrolUyarla(x: unknown): SonKontrol | null {
  if (!nesneMi(x)) return null;
  return {
    mode: modUyarla(ilk(x, "mode", "uretim_modu")),
    bulgu: sayi(ilk(x, "bulgu", "bulgu_toplam")),
    dogrulanan: sayi(x.dogrulanan),
    elenen: sayi(x.elenen),
    zaman: metinYaDaNull(ilk(x, "zaman", "olusturma")),
  };
}

/** PO'nun Jira cevap yorumu (`po_cevaplari[]`: {id, yazar, metin, zaman}). Metni boş olan atlanır. */
export function poCevabiUyarla(x: unknown, jiraUrl: string | null): PoCevabi | null {
  if (typeof x === "string") return x.trim() ? { id: "", yazar: null, metin: x, zaman: null, url: jiraUrl } : null;
  if (!nesneMi(x)) return null;
  const m = metin(ilk(x, "metin", "body", "text"));
  if (!m.trim()) return null;
  const id = kimlik(x.id);
  const url =
    metinYaDaNull(x.url) ??
    (jiraUrl && id ? `${jiraUrl}?focusedCommentId=${encodeURIComponent(id)}#comment-${encodeURIComponent(id)}` : jiraUrl);
  return { id, yazar: metinYaDaNull(ilk(x, "yazar", "author")), metin: m, zaman: metinYaDaNull(ilk(x, "zaman", "created")), url };
}

export function gereksinimDetayUyarla(g: Ham): GereksinimDetay {
  const s = nesneMi(g.sayaclar) ? g.sayaclar : {};
  const kontrol = [g.son_kontrol, g.kontrol].find(nesneMi) ?? {};
  const jiraUrl = metinYaDaNull(ilk(g, "jira_url", "url"));
  const cevaplarHam = g.po_cevaplari;
  // Elenen (kanıtı doğrulanamayan) bulgu sayısı: üst alan, sayaçlar ya da son kontrol koşusu.
  const elenen = sayiYaDaNull(ilk(g, "elenen_bulgu")) ?? sayiYaDaNull(s.bulgu_elenen) ?? sayiYaDaNull(kontrol.elenen);
  return {
    ...gereksinimUyarla(g),
    icerik_hash: metin(g.icerik_hash),
    on_inceleme: onIncelemeUyarla(ilk(g, "on_inceleme", "review")),
    kontrol_turu: sayi(g.kontrol_turu),
    kontrol_turu_ust_sinir: sayi(g.kontrol_turu_ust_sinir, 3),
    jira_url: jiraUrl,
    uyarilar: Array.isArray(g.uyarilar) ? g.uyarilar.filter((u): u is string => typeof u === "string") : [],
    ...(elenen !== null ? { elenen_bulgu: elenen } : {}),
    ...(g.son_kontrol !== undefined || g.kontrol !== undefined
      ? { son_kontrol: sonKontrolUyarla([g.son_kontrol, g.kontrol].find(nesneMi)) }
      : {}),
    ...(Array.isArray(cevaplarHam)
      ? { po_cevaplari: cevaplarHam.map((c) => poCevabiUyarla(c, jiraUrl)).filter((c): c is PoCevabi => c !== null) }
      : {}),
    ...("denetim_guvenilmez" in g ? { denetim_guvenilmez: metinYaDaNull(g.denetim_guvenilmez) } : {}),
    ...("insan_karari_gerekli" in g ? { insan_karari_gerekli: g.insan_karari_gerekli === true } : {}),
    ...(nesneMi(g.son_hata) ? { son_hata: sonHataUyarla(g.son_hata) } : {}),
    ...(nesneMi(g.po_istegi) ? { po_istegi: poIstegiUyarla(g.po_istegi) } : {}),
  };
}

function sonHataUyarla(h: Ham): SonHata {
  return {
    neden: metinYaDaNull(h.neden),
    zaman: metinYaDaNull(h.zaman),
    job_tur: metinYaDaNull(h.job_tur),
    is_hatasi: metinYaDaNull(h.is_hatasi),
    oneri: metinYaDaNull(h.oneri),
    yeniden_denemek_ise_yarar: typeof h.yeniden_denemek_ise_yarar === "boolean" ? h.yeniden_denemek_ise_yarar : null,
  };
}

function poIstegiUyarla(p: Ham): PoIstegi {
  const d = metin(p.durum);
  return {
    durum: d === "yazildi" || d === "basarisiz" ? d : "bekliyor",
    jira_comment_id: metinYaDaNull(p.jira_comment_id),
    hata: metinYaDaNull(p.hata),
  };
}

export function kanitUyarla(x: unknown): Kanit | null {
  if (!nesneMi(x)) return null;
  if (x.kind === "code") {
    return {
      kind: "code",
      repo: metin(x.repo, "demo-app"),
      path: metin(x.path),
      line: sayi(typeof x.line === "string" ? Number(x.line) : x.line),
      snippet: metin(x.snippet),
    };
  }
  if (x.kind === "data") {
    return {
      kind: "data",
      query: metin(x.query),
      result_digest: metin(x.result_digest),
      result_preview: metinYaDaNull(x.result_preview),
    };
  }
  return null;
}

const BULGU_KARARLARI = new Set<string>(["fix_doc", "code_defect", "accept_difference"]);

export function bulguUyarla(b: Ham): Bulgu {
  const karar = metin(ilk(b, "karar", "analist_karari"));
  const kararGecerli = BULGU_KARARLARI.has(karar) ? (karar as BulguKarari) : null;
  const kanitHam = ilk(b, "evidence", "kanitlar");
  const onerilen = metinYaDaNull(ilk(b, "suggested_doc_text", "onerilen_metin"));
  return {
    id: kimlik(b.id),
    requirement_id: kimlik(b.requirement_id),
    ...(b.bulgu_etiketi !== undefined ? { bulgu_etiketi: metinYaDaNull(b.bulgu_etiketi) } : {}),
    type: metin(ilk(b, "type", "tur"), "ambiguous") as BulguTuru,
    doc_ref: metin(b.doc_ref),
    ozet: metin(ilk(b, "ozet", "observed", "aciklama")),
    evidence: Array.isArray(kanitHam) ? kanitHam.map(kanitUyarla).filter((k): k is Kanit => k !== null) : [],
    kanit_dogrulandi: b.kanit_dogrulandi === true,
    severity: b.severity === "blocking" ? "blocking" : "warning",
    mevcut_doc_text: metinYaDaNull(ilk(b, "mevcut_doc_text", "mevcut_metin")),
    suggested_doc_text: onerilen,
    ...("oneri_geri_tutuldu" in b ? { oneri_geri_tutuldu: metinYaDaNull(b.oneri_geri_tutuldu) } : {}),
    karar: kararGecerli,
    // core fix_doc düzenlemesini `onerilen_metin`'e yazar (DECISION_EDITS); ayrı alan yoksa odur.
    karar_metni: metinYaDaNull(b.karar_metni) ?? (kararGecerli === "fix_doc" && !("suggested_doc_text" in b) ? onerilen : null),
    gerekce: metinYaDaNull(b.gerekce),
    karar_veren: metinYaDaNull(ilk(b, "karar_veren", "karar_veren_adi")),
    karar_zamani: metinYaDaNull(b.karar_zamani),
    kontrol_turu: sayi(b.kontrol_turu, 1),
    durum: metin(b.durum, "unverified") as BulguDurumu,
    bug_draft_id: metinYaDaNull(b.bug_draft_id),
    // Core taslağın durumunu verir: Geliştirici yalnız yayınlanmış taslağın bağlantısını görür.
    ...(b.bug_draft_durum !== undefined ? { bug_draft_durum: metinYaDaNull(b.bug_draft_durum) } : {}),
    icerik_hash: metin(b.icerik_hash),
    mode: modUyarla(ilk(b, "mode", "uretim_modu")),
    onceki_karar: oncekiKararUyarla(b.onceki_karar),
  };
}

function oncekiKararUyarla(x: unknown): Bulgu["onceki_karar"] {
  if (!nesneMi(x)) return null;
  const karar = metin(x.karar);
  return {
    finding_id: kimlik(x.finding_id),
    bulgu_no: typeof x.bulgu_no === "string" || typeof x.bulgu_no === "number" ? x.bulgu_no : null,
    kontrol_turu: sayi(x.kontrol_turu, 1),
    karar: BULGU_KARARLARI.has(karar) ? (karar as BulguKarari) : null,
    gerekce: metinYaDaNull(x.gerekce),
    karar_veren: metinYaDaNull(x.karar_veren),
    karar_zamani: metinYaDaNull(x.karar_zamani),
  };
}

function adimUyarla(x: unknown, i: number): TestAdimi | null {
  if (!nesneMi(x)) return null;
  return { id: metin(x.id, `S${i + 1}`), action: metin(x.action), data: metinYaDaNull(x.data), expected: metin(x.expected) };
}

export const dizgeler = (x: unknown): string[] => (Array.isArray(x) ? x.filter((y): y is string => typeof y === "string") : []);

const HAZIRLIKLAR = new Set(["ready", "assumption_dependent", "blocked"]);
const hazirlikUyarla = (x: unknown): CaseHazirlik | undefined => (typeof x === "string" && HAZIRLIKLAR.has(x) ? (x as CaseHazirlik) : undefined);

function caseTestVerisiUyarla(x: unknown): CaseTestVerisi | null {
  if (!nesneMi(x)) return null;
  return {
    name: metin(x.name),
    // Değer güvenilmeyen metindir; sayı/boolean gelirse metne çevrilir, asla işlenmez.
    value: typeof x.value === "string" ? x.value : x.value === null || x.value === undefined ? "" : String(x.value),
    class: metinYaDaNull(x.class),
    synthetic: x.synthetic !== false,
    is_attack_payload: x.is_attack_payload === true,
  };
}

/**
 * Case içeriği (şema §7 + v3). Eksik dizi alanları boş diziye tamamlanır (ekran çökmesin).
 * v3 alanları yalnız v3 içerikte (`readiness` anahtarı var) eklenir: eski case'in içeriğine anahtar
 * eklenmez (düzeltmede eski alan kümesiyle gönderilir, K9).
 */
export function caseIcerikUyarla(x: unknown): TestCaseIcerik {
  const i = nesneMi(x) ? x : {};
  const v2: TestCaseIcerik = {
    title: metin(i.title),
    type: (metin(i.type, "positive") as TestCaseIcerik["type"]),
    risk: (metin(i.risk, "medium") as TestCaseIcerik["risk"]),
    acceptance_criteria_refs: dizgeler(i.acceptance_criteria_refs),
    preconditions: dizgeler(i.preconditions),
    steps: Array.isArray(i.steps) ? i.steps.map(adimUyarla).filter((a): a is TestAdimi => a !== null) : [],
    expected_result: metin(i.expected_result),
    tags: dizgeler(i.tags),
  };
  if (!("readiness" in i)) return v2;
  return {
    title: v2.title,
    type: v2.type,
    technique: dizgeler(i.technique) as CaseTeknigi[],
    covers: dizgeler(i.covers),
    // 011 K18: v3 şemasında `risk` yok; içerikte olmayan anahtar eklenmez (düzeltme 422 almasın).
    ...("risk" in i ? { risk: v2.risk } : {}),
    priority: (metin(i.priority, "P2") as TestCaseIcerik["priority"]),
    priority_rationale: metin(i.priority_rationale),
    acceptance_criteria_refs: v2.acceptance_criteria_refs,
    platform: metinYaDaNull(i.platform),
    test_level: metinYaDaNull(i.test_level),
    verification_point: (metin(i.verification_point, "other") as DogrulamaNoktasi),
    requires_real_device: i.requires_real_device === true,
    standard_refs: dizgeler(i.standard_refs),
    readiness: hazirlikUyarla(i.readiness) ?? "ready",
    assumption_refs: dizgeler(i.assumption_refs),
    open_question_refs: dizgeler(i.open_question_refs),
    preconditions: v2.preconditions,
    test_data: Array.isArray(i.test_data) ? i.test_data.map(caseTestVerisiUyarla).filter((v): v is CaseTestVerisi => v !== null) : [],
    steps: v2.steps,
    expected_result: v2.expected_result,
    teardown: dizgeler(i.teardown),
    tags: v2.tags,
  };
}

/** 011 K16: PO'ya gönderim durumu alanları (core `case_fields`); yoksa hiç eklenmez. */
function poSoruDurumuUyarla(x: Ham): PoSoruDurumu {
  const d = metin(x.po_durumu);
  const y = nesneMi(x.po_yaniti) ? (x.po_yaniti as Ham) : null;
  return {
    ...(x.po_etiketi !== undefined ? { po_etiketi: metinYaDaNull(x.po_etiketi) } : {}),
    ...(d === "gonderilmedi" || d === "gonderildi" || d === "yanitlandi" ? { po_durumu: d } : {}),
    ...(x.po_yaniti !== undefined
      ? { po_yaniti: y ? { metin: metin(y.metin), yazar: metinYaDaNull(y.yazar), zaman: metinYaDaNull(y.zaman) } : null }
      : {}),
  };
}

/** Core `po_sorulari` (atıf kimliği → PO durumu) atıf kaydına katılır. */
const poDurumu = (po: unknown, id: string): PoSoruDurumu => {
  const k = nesneMi(po) ? (po as Ham)[id] : undefined;
  return nesneMi(k) ? poSoruDurumuUyarla(k as Ham) : {};
};

function acikSoruUyarla(x: Ham, po?: unknown): AcikSoru {
  const id = metin(x.id);
  return { id, question: metin(ilk(x, "question", "soru", "metin")), owner: metin(ilk(x, "owner", "sahip")), ...poDurumu(po, id) };
}

function varsayimUyarla(x: Ham, po?: unknown): Varsayim {
  const id = metin(x.id);
  const d = nesneMi(x.dogrulama) ? (x.dogrulama as Ham) : null;
  return {
    id,
    statement: metin(ilk(x, "statement", "varsayim", "metin")),
    owner: metin(ilk(x, "owner", "sahip")),
    ...poDurumu(po, id),
    ...(d && metin(d.case_id)
      ? {
          dogrulama: {
            case_id: metin(d.case_id),
            sira_no: typeof d.sira_no === "number" ? d.sira_no : Number(d.sira_no) || 0,
            ...(d.kimlik !== undefined ? { kimlik: metin(d.kimlik) } : {}),
            kim: metinYaDaNull(d.kim),
            zaman: metinYaDaNull(d.zaman),
          },
        }
      : {}),
  };
}

function poYanitOnerisiUyarla(x: unknown): TestCase["po_yanit_onerisi"] {
  if (!nesneMi(x)) return null;
  const o = x as Ham;
  return { eylem: "duzelt_veya_yeniden_uret", etiketler: Array.isArray(o.etiketler) ? dizgeler(o.etiketler) : [], mesaj: metin(o.mesaj) };
}

const nesneler = <T>(x: unknown, donustur: (h: Ham) => T): T[] => (Array.isArray(x) ? x.filter(nesneMi).map(donustur) : []);

const CASE_KARARLARI = new Set(["accept", "edit", "reject", "reopen", "approve", "send_back"]);
// `approve`: 012 öncesi kayıtta Test Uzmanı kabulü olmadan verilen onay (core testci_kararlari, eski).
const TESTCI_KARARLARI = new Set(["accept", "edit", "reject", "approve"]);

/** core `son_onay` → `{karar, veren, zaman, gerekce}`; geçersizse null. */
export function sonOnayUyarla(x: unknown): SonOnay | null {
  if (!nesneMi(x)) return null;
  const karar = metin(x.karar);
  if (karar !== "approve" && karar !== "send_back") return null;
  return { karar, veren: metinYaDaNull(x.veren), zaman: metinYaDaNull(x.zaman), gerekce: metinYaDaNull(x.gerekce) };
}

export function caseUyarla(c: Ham): TestCase {
  const karar = metin(ilk(c, "karar", "son_karar"));
  const icerik = caseIcerikUyarla(c.icerik);
  const testciKarari = metin(ilk(c, "testci_karari", "tester_karar"));
  const sonOnay = c.son_onay !== undefined ? sonOnayUyarla(c.son_onay) : undefined;
  // Son onay alanları core `son_onay`'dan; eski/örnek yanıtın düz alanları yalnız `son_onay` yoksa.
  const onay =
    sonOnay !== undefined
      ? {
          son_onay: sonOnay,
          gerekce: sonOnay?.karar === "send_back" ? sonOnay.gerekce : null,
          onaylayan: sonOnay?.karar === "approve" ? sonOnay.veren : null,
          onay_zamani: sonOnay?.karar === "approve" ? sonOnay.zaman : null,
        }
      : {
          ...(c.gerekce !== undefined ? { gerekce: metinYaDaNull(c.gerekce) } : {}),
          ...(c.onaylayan !== undefined ? { onaylayan: metinYaDaNull(c.onaylayan) } : {}),
          ...(c.onay_zamani !== undefined ? { onay_zamani: metinYaDaNull(c.onay_zamani) } : {}),
        };
  return {
    id: kimlik(c.id),
    requirement_id: kimlik(c.requirement_id),
    jira_key: metinYaDaNull(c.jira_key),
    sira_no: sayi(c.sira_no),
    kanal: c.kanal === "ide" || c.kanal === "manuel" ? c.kanal : "portal",
    ...(typeof c.yardim_ile === "boolean" ? { yardim_ile: c.yardim_ile } : {}),
    surum: sayi(c.surum, 1),
    icerik,
    durum: metin(c.durum, "draft") as CaseDurumu,
    karar: CASE_KARARLARI.has(karar) ? (karar as TestCase["karar"]) : null,
    ...onay,
    ...(TESTCI_KARARLARI.has(testciKarari) ? { testci_karari: testciKarari as NonNullable<TestCase["testci_karari"]> } : {}),
    ...(c.testci !== undefined ? { testci: metinYaDaNull(c.testci) } : {}),
    ...(c.kisitli === true ? { kisitli: true } : {}),
    ret_nedeni: (metinYaDaNull(c.ret_nedeni) as RetNedeni | null),
    karar_veren: metinYaDaNull(c.karar_veren),
    karar_zamani: metinYaDaNull(c.karar_zamani),
    duzeltme_olcusu: sayiYaDaNull(c.duzeltme_olcusu),
    icerik_hash: metin(c.icerik_hash),
    onaylanan_hash: metinYaDaNull(c.onaylanan_hash),
    ai_generated: c.ai_generated !== false,
    ai_sure_ms: sayi(c.ai_sure_ms),
    review_sure_ms: sayiYaDaNull(c.review_sure_ms),
    maliyet_usd: sayi(c.maliyet_usd),
    jira_test_key: metinYaDaNull(ilk(c, "jira_test_key", "external_key")),
    goruntulenme: metinYaDaNull(c.goruntulenme),
    ...(c.jira_test_url !== undefined ? { jira_test_url: metinYaDaNull(c.jira_test_url) } : {}),
    ...(typeof c.kucuk_duzeltme === "boolean" ? { kucuk_duzeltme: c.kucuk_duzeltme } : {}),
    ...(Array.isArray(c.uyarilar) ? { uyarilar: dizgeler(c.uyarilar) } : {}),
    mode: modUyarla(ilk(c, "mode", "uretim_modu")),
    ...(nesneMi(c.ai_icerik) ? { ai_icerik: caseIcerikUyarla(c.ai_icerik) } : {}),
    ...(Array.isArray(c.fark) ? { fark: c.fark.filter(nesneMi).map(farkUyarla) } : {}),
    ...(c.duzeltme_nedeni !== undefined ? { duzeltme_nedeni: metinYaDaNull(c.duzeltme_nedeni) } : {}),
    ...(c.onceki_icerik === true ? { onceki_icerik: true } : {}),
    // v3 (011 §4.4): core alanları yoksa içerikten türetilir (eski core / eski case: hazır + legacy).
    readiness: hazirlikUyarla(c.readiness) ?? icerik.readiness ?? "ready",
    legacy: typeof c.legacy === "boolean" ? c.legacy : icerik.readiness === undefined,
    ...(Array.isArray(c.acik_sorular) ? { acik_sorular: nesneler(c.acik_sorular, (x) => acikSoruUyarla(x, c.po_sorulari)) } : {}),
    ...(Array.isArray(c.varsayimlar) ? { varsayimlar: nesneler(c.varsayimlar, (x) => varsayimUyarla(x, c.po_sorulari)) } : {}),
    ...(typeof c.uretim_no === "number" ? { uretim_no: c.uretim_no } : {}),
    ...(c.po_yanit_onerisi !== undefined ? { po_yanit_onerisi: poYanitOnerisiUyarla(c.po_yanit_onerisi) } : {}),
    // D6: atıf kimliği → PO durumu (hazır olmayan case yönlendirmesi metni buna göre değişir).
    ...(nesneMi(c.po_sorulari) ? { po_sorulari: c.po_sorulari as NonNullable<TestCase["po_sorulari"]> } : {}),
    // 012 Ş7: beklenen sonuç kontrolü (alan yoksa eklenmez: çekirdek sunmuyor).
    ...caseOracleAlani(c),
    ...caseOtomasyonAlanlari(c),
  };
}

/** Üretim özeti (`case_uretim` satırı ya da golden çıktısının üst düzey listeleri). */
export function uretimOzetiUyarla(u: Ham): CaseUretimOzeti {
  // Üst listeler doğrudan üretim nesnesinde ya da `ozet` altında gelebilir (case_uretim.ozet JSONB).
  const o = nesneMi(u.ozet) ? { ...u.ozet, ...u } : u;
  const cm = nesneMi(o.config_matrix) ? o.config_matrix : {};
  return {
    uretim_no: sayi(o.uretim_no, 1),
    kanal: metin(o.kanal, "portal"),
    tur: metin(o.tur, "uretim"),
    open_questions: nesneler(o.open_questions, acikSoruUyarla),
    assumptions: nesneler(o.assumptions, varsayimUyarla),
    coverage_items: nesneler(o.coverage_items, (k): KapsamOgesi => ({
      id: metin(k.id),
      ac_ref: metinYaDaNull(k.ac_ref),
      definition: metin(k.definition),
      valid: k.valid !== false,
      ...(typeof k.kaynak === "string" && k.kaynak ? { kaynak: k.kaynak } : {}),
    })),
    negative_coverage: nesneler(o.negative_coverage, (k): NegatifKapsamKarari => {
      const d = metin(k.decision);
      return { item: metin(k.item), decision: d === "tested" || d === "covered_by" ? d : "out_of_scope", rationale: metin(k.rationale) };
    }),
    not_covered: nesneler(o.not_covered, (k) => ({ item: metin(k.item), reason: metin(ilk(k, "reason", "gerekce")) })),
    observations: nesneler(o.observations, (k) => ({ standard_ref: metin(k.standard_ref), note: metin(k.note) })),
    automation_open_points: dizgeler(o.automation_open_points),
    config_matrix: {
      parameters: nesneler(cm.parameters, (k) => ({ name: metin(k.name), values: dizgeler(k.values) })),
      constraints: dizgeler(cm.constraints),
    },
    testability_gaps: nesneler(o.testability_gaps, (k) => ({ control: metin(k.control), missing: metin(k.missing) })),
    ...(typeof o.case_sayisi === "number" ? { case_sayisi: o.case_sayisi } : {}),
    ...(typeof o.guncel_case_sayisi === "number" ? { guncel_case_sayisi: o.guncel_case_sayisi } : {}),
    ...(typeof o.ozet_var === "boolean" ? { ozet_var: o.ozet_var } : {}),
  };
}

const sayiSozlugu = (x: unknown): Record<string, number> =>
  nesneMi(x) ? Object.fromEntries(Object.entries(x).filter((e): e is [string, number] => typeof e[1] === "number" && Number.isFinite(e[1]))) : {};

/**
 * `GET /requirements/{id}/case-summary` (011 §4.4). Eksik alanlar boş değere tamamlanır; nesne
 * olmayan yanıt (eski core, boş gövde) `null` döner — ekran "özet yok" boş durumunu gösterir.
 */
export function caseKapsamOzetiUyarla(govde: unknown): CaseKapsamOzeti | null {
  if (!nesneMi(govde)) return null;
  const oran = nesneMi(govde.oranlar) ? govde.oranlar : {};
  return {
    requirement_id: kimlik(govde.requirement_id),
    uretimler: nesneler(govde.uretimler, uretimOzetiUyarla),
    kapsam_matrisi: nesneler(govde.kapsam_matrisi, (k): KapsamSatiri => ({
      item: metin(k.item),
      tur: k.tur === "ac" ? "ac" : "oge",
      tanim: metin(ilk(k, "tanim", "definition")),
      valid: typeof k.valid === "boolean" ? k.valid : null,
      covered_by: Array.isArray(k.covered_by) ? k.covered_by.filter((n): n is number => typeof n === "number") : [],
      gerekce: metinYaDaNull(ilk(k, "gerekce", "reason")),
      karar: metinYaDaNull(k.karar),
      ac_ref: metinYaDaNull(k.ac_ref),
      // D3: hazır case'lerle kapsam; alan yoksa (eski core) hiç eklenmez, panel gizler.
      ...(Array.isArray(k.covered_by_ready) ? { covered_by_ready: k.covered_by_ready.filter((n): n is number => typeof n === "number") } : {}),
      ...(Array.isArray(k.covered_by_cases)
        ? {
            kapsayanlar: nesneler(k.covered_by_cases, (c): KapsayanCase => ({
              id: kimlik(c.id),
              sira_no: sayi(c.sira_no),
              uretim_no: sayiYaDaNull(c.uretim_no),
              title: metin(c.title),
            })),
          }
        : {}),
    })),
    oranlar: {
      gereksinim_kapsami: kapsamOraniUyarla(oran.gereksinim_kapsami),
      oge_kapsami: kapsamOraniUyarla(oran.oge_kapsami),
      negatif_karar_kapsami: kapsamOraniUyarla(oran.negatif_karar_kapsami),
      // D3: hazır kapsam oranları (anahtarında `hazir` geçen; ör. hazir_oge_kapsami).
      ...Object.fromEntries(Object.entries(oran).filter(([k, v]) => k.includes("hazir") && nesneMi(v)).map(([k, v]) => [k, kapsamOraniUyarla(v)])),
    },
    teknik_dagilimi: sayiSozlugu(govde.teknik_dagilimi),
    readiness_dagilimi: sayiSozlugu(govde.readiness_dagilimi),
    kapsanmayan: nesneler(govde.kapsanmayan, (k) => ({
      item: metin(k.item),
      ...(k.tur === "ac" || k.tur === "oge" ? { tur: k.tur } : {}),
      ...(typeof k.tanim === "string" ? { tanim: k.tanim } : {}),
      ...(k.karar !== undefined ? { karar: metinYaDaNull(k.karar) } : {}),
      gerekce: metin(ilk(k, "gerekce", "reason")),
    })),
    uyarilar: dizgeler(govde.uyarilar),
    ...(govde.jira_key !== undefined ? { jira_key: metinYaDaNull(govde.jira_key) } : {}),
    ...(typeof govde.guncel_case_sayisi === "number" ? { guncel_case_sayisi: govde.guncel_case_sayisi } : {}),
    ...(typeof govde.legacy_case_sayisi === "number" ? { legacy_case_sayisi: govde.legacy_case_sayisi } : {}),
    // 015 §4.4: kayıt özeti (`normalize_ozet` biçimi; üretim numarası taşımayabilir → en son üretiminki).
    ...(govde.kayit_ozeti === null
      ? { kayit_ozeti: null }
      : nesneMi(govde.kayit_ozeti)
        ? {
            kayit_ozeti: uretimOzetiUyarla({
              uretim_no: Math.max(1, ...nesneler(govde.uretimler, uretimOzetiUyarla).map((u) => u.uretim_no)),
              ...govde.kayit_ozeti,
            }),
          }
        : {}),
  };
}

/** Oran: core `{kapsanan, toplam, oran}`; yalın sayı (eski biçim) da kabul edilir. */
export function kapsamOraniUyarla(x: unknown): KapsamOrani {
  if (typeof x === "number" && Number.isFinite(x)) return { kapsanan: null, toplam: null, oran: x };
  if (!nesneMi(x)) return { kapsanan: null, toplam: null, oran: null };
  return { kapsanan: sayiYaDaNull(x.kapsanan), toplam: sayiYaDaNull(x.toplam), oran: sayiYaDaNull(x.oran) };
}

function farkUyarla(f: Ham): CaseAlanFarki {
  return { alan: metin(f.alan), etiket: metin(f.etiket, metin(f.alan)), once: metin(f.once), sonra: metin(f.sonra) };
}

const ONIZLEME_ISLEMLERI = new Set([
  "create",
  "skip_existing",
  "blocked_hash_mismatch",
  "blocked_not_approved",
  "blocked_no_story",
  "blocked_requirement_changed",
  "blocked_not_ready",
  "blocked_gate",
]);

function onizlemeKalemiUyarla(k: Ham): YayinOnizlemeKalemi {
  const link = nesneMi(k.link) ? k.link : {};
  const islem = metin(k.islem);
  return {
    case_id: kimlik(k.case_id),
    title: metin(k.title),
    issue_type: metin(k.issue_type, "Test"),
    summary: metin(k.summary, metin(k.title)),
    labels: dizgeler(k.labels),
    link: { type: metin(link.type), story_key: metinYaDaNull(link.story_key) },
    adim_sayisi: sayi(k.adim_sayisi),
    islem: (ONIZLEME_ISLEMLERI.has(islem) ? islem : "blocked_not_approved") as YayinOnizlemeKalemi["islem"],
    external_key: metinYaDaNull(k.external_key),
    neden: metinYaDaNull(ilk(k, "neden", "islem_nedeni", "gerekce", "reason")),
  };
}

export function yayinOnizlemeUyarla(govde: unknown): YayinOnizleme {
  if (!nesneMi(govde)) throw new Error("Beklenmeyen yayın önizleme yanıtı");
  const kalemler = ilk(govde, "kalemler", "items");
  const uyarilar = ilk(govde, "uyarilar", "warnings");
  return {
    requirement_id: kimlik(govde.requirement_id),
    hedef: ilk(govde, "hedef", "target") === "xray" ? "xray" : "jira",
    proje: metin(ilk(govde, "proje", "project")),
    kalemler: Array.isArray(kalemler) ? kalemler.filter(nesneMi).map(onizlemeKalemiUyarla) : [],
    uyarilar: dizgeler(uyarilar),
    jira_browse_url: metinYaDaNull(govde.jira_browse_url),
    son_yayin: sonYayinUyarla(govde.son_yayin),
    baglanti: xrayBaglantiUyarla(govde.baglanti),
  };
}

/** B16: core `baglanti` (`{ok, sinif, mesaj, zaman}`); yoksa / eski core: null. */
export function xrayBaglantiUyarla(ham: unknown): XrayBaglanti | null {
  if (!nesneMi(ham) || typeof ham.ok !== "boolean") return null;
  return { ok: ham.ok, sinif: metinYaDaNull(ham.sinif), mesaj: metin(ham.mesaj), zaman: metinYaDaNull(ham.zaman) };
}

/** B16: core `toplu_hata` (`{tur, sinif, mesaj}`); yoksa null. */
export function topluHataUyarla(ham: unknown): YayinTopluHata | null {
  if (!nesneMi(ham) || !metin(ham.mesaj)) return null;
  return { tur: metin(ham.tur), sinif: metinYaDaNull(ham.sinif), mesaj: metin(ham.mesaj) };
}

const SON_YAYIN_DURUMLARI = new Set(["queued", "retry", "running", "done", "failed", "cancelled"]);

/** Core `son_yayin` (yoksa / eski core: null). */
export function sonYayinUyarla(ham: unknown): SonYayin | null {
  if (!nesneMi(ham) || ham.job_id == null) return null;
  const durum = metin(ham.durum);
  const sonuclar = ham.sonuclar;
  return {
    job_id: kimlik(ham.job_id),
    durum: (SON_YAYIN_DURUMLARI.has(durum) ? durum : "failed") as SonYayin["durum"],
    hedef: ham.hedef === "xray" ? "xray" : ham.hedef === "jira" ? "jira" : null,
    sonuclar: Array.isArray(sonuclar) ? sonuclar.filter(nesneMi).map(sonucKalemiUyarla) : [],
    hata: metinYaDaNull(ham.hata),
    bitis: metinYaDaNull(ham.bitis),
    ...(topluHataUyarla(ham.toplu_hata) ? { toplu_hata: topluHataUyarla(ham.toplu_hata) } : {}),
  };
}

function sonucKalemiUyarla(s: Ham): YayinSonucKalemi {
  const d = metin(s.durum);
  return {
    case_id: kimlik(s.case_id),
    durum: d === "created" || d === "exists" ? d : "failed",
    external_key: metinYaDaNull(s.external_key),
    url: metinYaDaNull(s.url),
    hata: metinYaDaNull(s.hata),
  };
}

/**
 * `POST /publish` yanıtı: senkron sonuç listesi ya da arka plan işi (`job_id`, sonuçlar `publish.*`
 * olaylarıyla gelir; o zaman `sonuclar` boş ve `job_id` dolu döner).
 */
export function yayinSonucuUyarla(govde: unknown): YayinSonucu & { job_id?: string | null } {
  if (!nesneMi(govde)) throw new Error("Beklenmeyen yayın yanıtı");
  const sonuclar = ilk(govde, "sonuclar", "results");
  return {
    hedef: ilk(govde, "hedef", "target") === "xray" ? "xray" : "jira",
    sonuclar: Array.isArray(sonuclar) ? sonuclar.filter(nesneMi).map(sonucKalemiUyarla) : [],
    ...(topluHataUyarla(govde.toplu_hata) ? { toplu_hata: topluHataUyarla(govde.toplu_hata) } : {}),
    ...(govde.job_id !== undefined ? { job_id: metinYaDaNull(kimlik(govde.job_id)) } : {}),
  };
}

/** Jira kaydının tarayıcı adresi: yanıttaki `url` > browse kökü > story adresinden türetme. */
export function jiraKayitAdresi(
  anahtar: string | null,
  { url, browseKoku, storyAdresi }: { url?: string | null; browseKoku?: string | null; storyAdresi?: string | null },
): string | null {
  if (url && /^https?:\/\//.test(url)) return url;
  if (!anahtar) return null;
  if (browseKoku && /^https?:\/\//.test(browseKoku)) return `${browseKoku.replace(/\/+$/, "").replace(/\/browse$/, "")}/browse/${encodeURIComponent(anahtar)}`;
  const e = storyAdresi ? /^(https?:\/\/.+\/browse\/)[^/]+$/.exec(storyAdresi) : null;
  return e ? `${e[1]}${encodeURIComponent(anahtar)}` : null;
}
