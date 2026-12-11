// Üst çubuk bildirim zili (UX Ö16): Home bildirim merkezinin TP vekili.
//
// Sözleşme (core `features/bildirimler/api.py`; Home CONTRACT v1.7 `/v1/inbox`):
//   GET  /notifications → {kullanilabilir, okunmamis, ogeler: [Bildirim]}
//   POST /notifications/{id}/read → {ok}
// Home'un ürün ucu ürün SA kimliği ister: tarayıcı Home'a gitmez, core TP kimliğiyle çağırır.
// `kullanilabilir: false` (yerel kip, Home'a ulaşılamadı): zil sayı göstermez, hata da vermez.
import { istek } from "./http";
import { nesneMi } from "./uyum";

export type BildirimOnemi = "info" | "warning" | "critical";

export interface Bildirim {
  id: string;
  template_key: string;
  params: Record<string, unknown>;
  deep_link: string | null;
  severity: BildirimOnemi;
  mandatory: boolean;
  /** Unix saniye. */
  created_at: number | null;
  read_at: number | null;
  /** Unix saniye; sağlık bildirimi düzeldiyse (Home duman Ö-6). Eski Home göndermez → null. */
  resolved_at: number | null;
}

export interface BildirimKutusu {
  kullanilabilir: boolean;
  okunmamis: number;
  ogeler: Bildirim[];
}

export const BOS_KUTU: BildirimKutusu = { kullanilabilir: false, okunmamis: 0, ogeler: [] };

const ONEMLER: readonly string[] = ["info", "warning", "critical"];

function bildirimUyarla(ham: unknown): Bildirim | null {
  if (!nesneMi(ham) || typeof ham.id !== "string" || !ham.id) return null;
  const sayi = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  return {
    id: ham.id,
    template_key: typeof ham.template_key === "string" ? ham.template_key : "",
    params: nesneMi(ham.params) ? ham.params : {},
    deep_link: typeof ham.deep_link === "string" && ham.deep_link ? ham.deep_link : null,
    severity: ONEMLER.includes(ham.severity as string) ? (ham.severity as BildirimOnemi) : "info",
    mandatory: ham.mandatory === true,
    created_at: sayi(ham.created_at),
    read_at: sayi(ham.read_at),
    resolved_at: sayi(ham.resolved_at),
  };
}

/** Yanıtı savunmacı okur: beklenmeyen biçim "kullanılamaz" sayılır (zil kırılmaz). */
export function bildirimKutusuUyarla(ham: unknown): BildirimKutusu {
  if (!nesneMi(ham) || ham.kullanilabilir !== true) return BOS_KUTU;
  const ogeler = (Array.isArray(ham.ogeler) ? ham.ogeler : []).map(bildirimUyarla).filter((o): o is Bildirim => o !== null);
  const okunmamis = typeof ham.okunmamis === "number" && ham.okunmamis >= 0 ? Math.floor(ham.okunmamis) : 0;
  return { kullanilabilir: true, okunmamis, ogeler };
}

/** Bilinen şablonların Türkçe metni (Home `inbox.<anahtar>` çevirileriyle aynı). */
const SABLON_METNI: Record<string, string> = {
  "tp.ap_guard.misconfigured":
    "Testing Probe, Agent Probe korumasına ulaşamıyor (Guard kimlik ya da kurulum hatası). Koruma şu an devrede değil; Agent Probe kurulumunu hemen denetleyin.",
  "tp.ap_guard.circuit_open": "Agent Probe korumasına art arda ulaşılamadı; çağrılar {sure_s} sn bekletiliyor.",
  "tp.health.unreachable": "Testing Probe'a ulaşılamıyor.",
  "ap.health.unreachable": "Agent Probe'a ulaşılamıyor; korunan akışlar bekletiliyor.",
  "ap.protection.auto_enforced": "Agent Probe otomatik olarak Koruma moduna geçti ({channels}).",
  "ap.protection.auto_reverted": "Agent Probe Gözlem moduna geri döndü ({channels}).",
  "ap.protection.auto_scheduled": "Agent Probe yakında engellemeye başlayacak ({channels}).",
  "ap.protection.lowered": "Agent Probe Koruma modundan düşürüldü ({channels}). Gerekçe: {justification}",
  "ap.install.paused": "Agent Probe bu projede duraklatıldı. Gerekçe: {reason}",
  "ap.consent.revoked": "Agent Probe veri işleme onayı geri alındı; canlı denetim durdu.",
  "usage.org_quota_exceeded": "Organizasyonun aylık kullanım tavanı aşıldı ({product}: {total}/{cap}).",
};

/** Bildirim metni: bilinen şablon (parametreler yerleştirilir), yoksa `params.title`, yoksa anahtar. */
export function bildirimMetni(b: Pick<Bildirim, "template_key" | "params">): string {
  const sablon = SABLON_METNI[b.template_key];
  if (sablon) {
    return sablon.replace(/\{(\w+)\}/g, (_t, ad: string) => {
      const v = b.params[ad];
      return typeof v === "string" || typeof v === "number" ? String(v) : "";
    });
  }
  const baslik = b.params.title;
  return typeof baslik === "string" && baslik ? baslik : b.template_key || "Bildirim";
}

/** Yalnız göreli yol ya da https bağlantısı (Home `safeHref` ile aynı kural); diğerleri bağlantısız. */
export function guvenliBaglanti(link: string | null): string | null {
  if (!link) return null;
  if (link.startsWith("/") && !link.startsWith("//")) return link;
  try {
    const u = new URL(link);
    return u.protocol === "https:" ? u.href : null;
  } catch {
    return null;
  }
}

/** Portalın üst düzey rotaları (App.tsx): göreli bağlantı bunlardan biriyle başlıyorsa TP içi yoldur. */
const TP_ROTALARI: ReadonlySet<string> = new Set([
  "islerim", "hatalar", "gereksinimler", "caseler", "kod", "kosular", "bug-taslaklari", "kontrol-kulesi",
  "yol-haritasi", "denetim", "ajan-urunleri", "test-verisi", "otomasyon", "ayarlar", "demo",
]);

/**
 * Bildirimin tıklanınca gideceği adres (duman Ö-6). Home sözleşmesinde göreli `deep_link` **Home**
 * yoludur (`/projects?oid=…`, `/org?…`; Home zili kendi kökenine göre açar); TP'de olduğu gibi
 * açılınca "Sayfa bulunamadı" çıkıyordu. Kural:
 * - https mutlak adres (Home yalnız kayıtlı ürün/Home kökenlerine izin verir) → olduğu gibi (AP, Home).
 * - Göreli yol TP rotasıyla başlıyorsa → TP içi yol.
 * - Diğer göreli yol → Home kökenine bağlanır; Home kökeni bilinmiyorsa bağlantısız kalır
 *   (öğe bildirim listesinde yalnız "okundu" düğmesidir, 404'e gidilmez).
 */
export function bildirimHedefi(link: string | null, home: string | null): string | null {
  const guvenli = guvenliBaglanti(link);
  if (!guvenli || !guvenli.startsWith("/")) return guvenli;
  const ilk = guvenli.slice(1).split(/[/?#]/, 1)[0] ?? "";
  if (TP_ROTALARI.has(ilk)) return guvenli;
  if (!home) return null;
  try {
    const kok = new URL(home);
    if (kok.protocol !== "https:" && kok.hostname !== "localhost" && kok.hostname !== "127.0.0.1") return null;
    return new URL(guvenli, kok.origin).href;
  } catch {
    return null;
  }
}

export const bildirimApi = {
  kutu: () => istek<unknown>("GET", "/notifications").then(bildirimKutusuUyarla),
  okundu: (id: string) => istek<{ ok: boolean }>("POST", `/notifications/${encodeURIComponent(id)}/read`),
};
