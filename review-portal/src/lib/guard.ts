// AP Guard gereksinim kararının portal türetmeleri (AP-ÜRÜNLEŞTİRME v4.1 §5.4 "TP kullanıcısı ne görür").
// "Güvenlik kontrolünde durdu" bir DB durumu değildir: core `guard` alanından burada türetilir.
import type { GuardBilgisi, GuardBulgusu, Rol } from "../api/types";

export const GUARD_METNI = {
  durduSanal: "Güvenlik kontrolünde durdu",
  bannerBaslik: "Bu gereksinim güvenlik kontrolünde durdu.",
  bannerAciklama:
    "Agent Probe, story açıklamasında yapay zekâya yönelik talimat gibi görünen bir bölüm buldu. Bu bölüm çoğu zaman başka bir kaynaktan kopyalanan metinle ya da görünmez karakterlerle gelir. Bu, sizin bir hatanız olduğu anlamına gelmez.",
  denetlenmedi: "Denetlenmedi: Agent Probe'a ulaşılamadı, otomatik yeniden denenecek",
  bekleniyor: "AP bekleniyor",
  // Duman E-1: AP projeye eklenmiş ama veri işleme onayı verilmemiş. TP AP'ye hiç veri göndermez (KVKK).
  onayBekleniyor: "Agent Probe onayı bekleniyor",
  onayBekleniyorAciklama:
    "Projede Agent Probe veri işleme onayı verilmediği için Testing Probe, Agent Probe'a veri göndermiyor. Gözlem ve skorlama, onay AI Probe'da verilince başlar.",
  duzelt: "Metni Jira'da düzeltin. Değişiklik algılanınca otomatik yeniden kontrol edilir; isterseniz",
  incele: "Metin doğru ve zararsızsa",
  inceleSonrasi: "Politika onaylayıcıya iletilir, sonuç size bildirilir.",
  yenidenKontrol: "Şimdi yeniden kontrol et",
  incelemeIste: "İnceleme iste",
  // v4.1 §2.5 / §9-12: AP'siz projede Temel güvenlik paketinin (yerel T0a) girdi uyarısı.
  temel: "Temel güvenlik",
  temelBaslik: "Temel güvenlik: içerikte şüpheli bir bölüm bulundu.",
  temelAciklama:
    "Testing Probe'un yerleşik güvenlik kontrolü, story metninde yapay zekâya yönelik talimat gibi görünen bir bölüm buldu. İnceleme durmadı; metni Jira'da gözden geçirmeniz önerilir.",
  temelEk: "Projeye özel denetim için Agent Probe AI Probe'da etkinleştirilebilir.",
} as const;

/** Varsayılan sıradaki adım (core `sonraki_adim` yoksa). */
export const GUARD_SIRADAKI = { etiket: "İçeriği gözden geçir", rol: "analyst" as Rol };

/** Gözlem bilgi satırını görebilen roller (analistler hiçbir şey görmez). */
export const GOZLEM_ROLLERI: ReadonlySet<string> = new Set(["admin", "auditor"]);

/** Olay numarasının kısa biçimi: son 8 karakter (`APG-01JF…8Q2K` → `…XXXXXXXX`). */
export function kisaOlayNo(g: Pick<GuardBilgisi, "olay_no" | "check_id">): string | null {
  const no = g.olay_no || g.check_id;
  if (!no) return null;
  return no.length > 8 ? no.slice(-8) : no;
}

const GORUNMEZ = /[­؜ᅟᅠ឴឵᠎​-‏‪-‮⁠-⁯ㅤ︀-️﻿ﾠ￹-￻]|\udb40[\udc00-\udcff]/g;

/** Görünmez karakterleri `⟦U+200B⟧` biçiminde görünür kılar (bulunan bölüm düz metin olarak gösterilir). */
export function gorunmezleriGoster(metin: string): string {
  return metin.replace(GORUNMEZ, (c) => `⟦U+${(c.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, "0")}⟧`);
}

const SEGMENT_ADI: Record<string, string> = {
  summary: "Başlık",
  description: "Açıklama",
  comment: "Yorum",
  po_answer: "PO cevabı",
};

/** `jira:TPD-12:description` → "Açıklama"; `jira:TPD-12:ac[2]` → "Kabul kriteri 3". */
export function segmentAdi(segment: string | null): string {
  if (!segment) return "İçerik";
  const parca = segment.split(":").pop() ?? segment;
  const ac = /^ac\[(\d+)\]$/.exec(parca);
  if (ac) return `Kabul kriteri ${Number(ac[1]) + 1}`;
  return SEGMENT_ADI[parca] ?? parca;
}

/** "Açıklama, karakter 120–188". */
export function bulguKonumu(b: GuardBulgusu): string {
  const ad = segmentAdi(b.segment);
  return b.span ? `${ad}, karakter ${b.span[0]}–${b.span[1]}` : ad;
}

/** Sanal durum etiketi (liste rozeti ve özet); gösterilmeyecekse null. */
export function guardSanalDurum(g: GuardBilgisi | null | undefined): { etiket: string; ton: "uyari" | "notr" | "bilgi" } | null {
  if (!g) return null;
  if (g.durum === "durdu") return { etiket: GUARD_METNI.durduSanal, ton: "uyari" };
  if (g.durum === "bekleniyor") return { etiket: GUARD_METNI.bekleniyor, ton: "bilgi" };
  if (g.durum === "denetlenmedi") return { etiket: "Denetlenmedi", ton: "notr" };
  if (g.durum === "temel") return { etiket: GUARD_METNI.temel, ton: "uyari" };
  return null;
}
