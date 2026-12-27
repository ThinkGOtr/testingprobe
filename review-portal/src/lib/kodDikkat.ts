// IA-13 (UX denetimi, iş akışı): Kod üretimi listesinde dikkat gereken script'lerin tek satırlık nedeni
// ve nedene uygun eylem. Neden core liste yanıtında zaten var (`engel: {tur, neden}`, `yerel_sinif`,
// `mode`, `failure_id`); burada yalnız kullanıcı diline çevrilir ve gruplanır.
import type { Script } from "../api/types";
import { ENGEL_TURU } from "./kapi";
import { tekrarsizAyrinti } from "./etiketler";

export type ScriptGrubu = "dikkat" | "suren" | "eski" | "birlesen";

export interface DikkatNedeni {
  /** Kısa başlık: "İnsana düştü: Page object'te eksik metot". */
  metin: string;
  /** Çekirdeğin ayrıntılı nedeninin ilk cümlesi (yoksa null). */
  ayrinti: string | null;
  /** Önerilen eylem: bağlantı (rota) ya da satırdaki "Yeniden üret" düğmesi. */
  eylem: { tur: "baglanti"; etiket: string; yol: string } | { tur: "yeniden_uret"; etiket: string } | null;
  /** B14: eksik metotta TP'nin önerdiği page object metot imzaları (bağlantının yanında; yoksa boş). */
  onerilenImzalar: string[];
}

/** Script defect adayı mı (engel ya da yerel kontrol sınıfı); triage kararından bağımsız. */
export const defectMi = (s: Pick<Script, "yerel_sinif" | "engel">) => s.yerel_sinif === "defect_adayi" || s.engel?.tur === "defect_candidate";

/**
 * Tur 3 (Kule): açık (insan kararı bekleyen) defect adayı. Kapanış kuralı core'dadır (`defect_kapali`:
 * son triage kaydının bug taslağı yayınlandı/bağlandı ya da "bug değil"); Kontrol Kulesi'nin "Açık defect
 * adayı" kutusu, platform tablosu ve Kod üretimi › Dikkat gerekenler bu tek yardımcıyı kullanır.
 */
export const acikDefectMi = (s: Pick<Script, "yerel_sinif" | "engel" | "defect_kapali">) => defectMi(s) && !s.defect_kapali;

/** Ayrıntılı nedenin ilk cümlesi (en çok 140 karakter). */
export function ilkCumle(metin: string | null | undefined): string | null {
  const m = (metin ?? "").trim();
  if (!m) return null;
  const nokta = m.search(/[.!?](\s|$)/);
  const ilk = nokta > 0 ? m.slice(0, nokta + 1) : m;
  return ilk.length > 140 ? `${ilk.slice(0, 139)}…` : ilk;
}

/** Script dikkat ister mi: insana düştü, başarısız, defect adayı, REPLAY-MISS, doğrulanmamış ya da veri değişti. */
export function dikkatNedeni(s: Script, veriDegisti = false): DikkatNedeni | null {
  const scriptYolu = `/kod/${encodeURIComponent(s.id)}`;
  // Tur 3: triage'ı kapanmış defect adayı dikkat istemez; satır "Eski" grubunda bu nedenle durur (scriptGrubu).
  if (defectMi(s) && s.defect_kapali) {
    return {
      metin: "Defect adayı: triage kararı verildi (bug Jira'da ya da \"bug değil\")",
      ayrinti: null,
      eylem: s.failure_id ? { tur: "baglanti", etiket: "Triage sonucunu aç", yol: `/hatalar/${encodeURIComponent(s.failure_id)}` } : null,
      onerilenImzalar: [],
    };
  }
  if (defectMi(s)) {
    const metin = "Defect adayı: test, onaylı case'in beklenen değerinde kırmızı (hata büyük olasılıkla üründe)";
    return {
      metin,
      // CL-07: ayrıntı başlığı tekrar ediyorsa ("Defect adayı: …") ve iç kod (S4:, REPLAY-MISS:) taşıyorsa ayıklanır.
      ayrinti: tekrarsizAyrinti(metin, ilkCumle(s.engel?.neden)),
      eylem: s.failure_id
        ? { tur: "baglanti", etiket: "Triage sonucunu aç", yol: `/hatalar/${encodeURIComponent(s.failure_id)}` }
        : { tur: "baglanti", etiket: "Script'i aç", yol: scriptYolu },
      onerilenImzalar: [],
    };
  }
  if (s.durum === "blocked" || s.durum === "failed") {
    const tur = s.engel?.tur ?? (s.mode === "replay_miss" ? "replay_miss" : null);
    const ad = tur ? (ENGEL_TURU[tur] ?? "Neden sınıflandırılmadı") : "Neden kaydedilmedi";
    const onEk = s.durum === "blocked" ? "İnsana düştü" : "Üretim başarısız";
    // Ortam ve REPLAY-MISS: kod tarafında düzeltilecek bir şey yok, yeniden üretim doğru eylemdir.
    const yenidenUret = tur === "environment" || tur === "replay_miss" || tur === "agent_error" || tur === "flaky";
    const metin = `${onEk}: ${tur === "replay_miss" ? "kayıtlı model çıktısı yok, canlı model gerekir" : ad.charAt(0).toLocaleLowerCase("tr-TR") + ad.slice(1)}`;
    return {
      metin,
      ayrinti: tekrarsizAyrinti(metin, ilkCumle(s.engel?.neden ?? s.hata)),
      eylem: yenidenUret
        ? { tur: "yeniden_uret", etiket: "Yeniden üret" }
        : tur === "missing_method" || tur === "unknown_method"
          ? { tur: "baglanti", etiket: "Page object'e metot ekle (script'i aç)", yol: scriptYolu }
          : { tur: "baglanti", etiket: "Nedeni incele (script'i aç)", yol: scriptYolu },
      onerilenImzalar: tur === "missing_method" ? (s.engel?.onerilen_imzalar ?? []) : [],
    };
  }
  if (s.mode === "replay_miss" && s.durum !== "merged" && s.durum !== "closed") {
    return { metin: "Kayıtlı model çıktısı yok: canlı model gerekir", ayrinti: null, eylem: { tur: "yeniden_uret", etiket: "Yeniden üret" }, onerilenImzalar: [] };
  }
  if (s.durum === "unverified") {
    return { metin: "Doğrulanmamış dil: kod derlenmedi ve koşulmadı, PR açılmaz", ayrinti: null, eylem: { tur: "baglanti", etiket: "Kodu indir (script'i aç)", yol: scriptYolu }, onerilenImzalar: [] };
  }
  if (veriDegisti) {
    return { metin: "Test verisi değişti: kod eski değerle üretildi", ayrinti: null, eylem: { tur: "yeniden_uret", etiket: "Yeniden üret" }, onerilenImzalar: [] };
  }
  return null;
}

/** B6: geçici (ortam/bağlantı/ajan) üretim hatası bu kadar gün sonra "Dikkat gerekenler"den düşer. */
export const ESKI_HATA_GUN = 3;
/**
 * Ortam/bağlantı kaynaklı, kod tarafında düzeltilecek bir şey olmayan engel türleri (yeniden üretim doğru
 * eylemdir). `flaky` bilerek yok: test kodunda düzeltme isteyebilir, dikkatte kalır.
 */
const GECICI_ENGEL = new Set(["environment", "agent_error", "replay_miss"]);
const GUN_MS = 86_400_000;

/**
 * B6: başarısız/insana düşmüş script eski mi: (a) aynı platformda case'lerinin hepsi için daha yeni, kapatılmamış
 * üretim var (yerine yenisi geçti), ya da (b) hata ortam/bağlantı türünde (ör. "app-mcp'ye bağlanılamadı") ve
 * {@link ESKI_HATA_GUN} günden eski. Eski kayıt silinmez, kapatılmaz: listede ayrı, katlı "Eski üretim hataları"
 * grubunda durur ve oradan yeniden üretilebilir. Defect adayı ve page object eksikliği gibi kod tarafında
 * eylem isteyen nedenler yaşlanmaz (dikkatte kalır).
 */
export function eskiHataMi(s: Script, tumu: readonly Script[], simdi: number = Date.now()): boolean {
  // Tur 3: triage'ı kapanmış defect adayı (bug Jira'da ya da "bug değil") eski kayıttır; açık aday yaşlanmaz.
  if (defectMi(s)) return !!s.defect_kapali && (s.durum === "blocked" || s.durum === "failed");
  if (s.durum !== "blocked" && s.durum !== "failed") return false;
  const olusturma = Date.parse(s.olusturma);
  if (Number.isNaN(olusturma)) return false;
  const platform = s.platform ?? "web";
  // Yerine yenisi geçti: eski kaydın her case'i aynı platformda daha yeni ve kapatılmamış bir kayıtla kapsanıyor.
  const yeniler = tumu.filter((d) => d.id !== s.id && d.durum !== "closed" && (d.platform ?? "web") === platform && Date.parse(d.olusturma) > olusturma);
  if (s.case_ids.length > 0 && s.case_ids.every((c) => yeniler.some((d) => d.case_ids.includes(c)))) return true;
  const tur = s.engel?.tur ?? (s.mode === "replay_miss" ? "replay_miss" : null);
  return tur !== null && GECICI_ENGEL.has(tur) && simdi - olusturma > ESKI_HATA_GUN * GUN_MS;
}

/**
 * Listedeki grup: dikkat gerekenler önce, süren/PR açık sonra, eski üretim hataları (B6) ve birleşen/kapatılanlar
 * en sonda.
 */
export function scriptGrubu(s: Script, veriDegisti = false, eski = false): ScriptGrubu {
  // Tur 3: triage'ı kapanmış defect adayı dikkat gerekenlerde durmaz (Kule "Açık defect adayı" ile aynı kural).
  if (defectMi(s) && s.defect_kapali) return s.durum === "merged" || s.durum === "closed" ? "birlesen" : "eski";
  if (eski) return "eski";
  if (dikkatNedeni(s, veriDegisti)) return "dikkat";
  if (s.durum === "merged" || s.durum === "closed") return "birlesen";
  return "suren";
}

export const GRUP_BASLIGI: Record<ScriptGrubu, string> = {
  dikkat: "Dikkat gerekenler",
  suren: "Süren üretim ve açık PR'lar",
  eski: "Eski üretim hataları",
  birlesen: "Birleşenler",
};
