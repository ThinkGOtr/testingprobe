// Ayarlar ekranının istemcisi (AP-ÜRÜNLEŞTİRME G7, L3; core `features/ayarlar/api.py`).
//
// `GET /settings`: TP'ye özgü (`tp.*`) gruplar düzenlenebilir; projenin ortak ayarları salt okunur
// kartta ("AI Probe'da düzenle →"). `PUT /settings`: core isteği AI Probe'a kullanıcı adına iletir
// (`PATCH /v1/config` + kullanıcı token'ı). Sır değeri hiçbir yanıtta yoktur; yalnız `sir_tanimli`.
import { ApiError, istek } from "./http";

export interface AyarAlani {
  anahtar: string;
  etiket: string;
  tur: string;
  duzenlenebilir: boolean;
  gelismis?: boolean;
  yardim?: string;
  secenekler?: string[];
  /** Çoklu seçim listesi (Home `items_enum`): onay kutuları; değer dizi. */
  coklu_secenekler?: string[];
  /** Seçenek değeri → Türkçe etiket (Home `enum_labels`). */
  secenek_etiketleri?: Record<string, string>;
  deger?: unknown;
  sir?: boolean;
  sir_tanimli?: boolean;
  /** Jira kişi alanı (ör. PO onaycıları): accountId → görünen ad; çözülemezse `ad: null`. */
  kisiler?: { id: string; ad: string | null }[];
  /** B26: değer Otomasyon ayarından (`/automation-settings`) gelir; AI Probe kaydı etkisiz. */
  kaynak?: "otomasyon";
  /** Alanın düzenlendiği portal ekranı (ör. `/otomasyon`); varsa alan burada salt okunurdur. */
  yonetim_yolu?: string;
}

export interface AyarGrubu {
  grup: string;
  etiket: string;
  alanlar: AyarAlani[];
}

export interface OrtakAyarKarti {
  bolum: string;
  etiket: string;
  /** AI Probe'daki bölümün adresi (`home_links[bolum]`); yoksa null. */
  baglanti: string | null;
  alanlar: AyarAlani[];
}

export interface AyarlarYaniti {
  kaynak: "home" | "env";
  proje: { pid: string | null; ad: string | null };
  duzenlenebilir: boolean;
  yetkili?: boolean;
  yeniden_giris_gerekli: boolean;
  mesaj?: string;
  gruplar: AyarGrubu[];
  ortak: OrtakAyarKarti[];
  home_links: Record<string, string>;
  /** Yeniden başlatmada uygulanacak değişiklikler (durum.py `bekleyen`). */
  bekleyen: string[];
  /** "AI Probe bekleniyor" bakım kipi nedeni (varsa yazma kapalı). */
  bakim: string | null;
}

export interface AyarYazimSonucu {
  degisen: string[];
  uyarilar: Record<string, unknown>[];
  ayarlar: AyarlarYaniti;
}

export const ayarlarApi = {
  oku: (): Promise<AyarlarYaniti> => istek<AyarlarYaniti>("GET", "/settings"),
  yaz: (values: Record<string, unknown>, secrets: Record<string, string | null> = {}): Promise<AyarYazimSonucu> =>
    istek<AyarYazimSonucu>("PUT", "/settings", { govde: { values, secrets }, kaynak: ["GET", "/settings"] }),
};

/** `invalid_values` hatasındaki alan → açıklama eşlemesi (core `alan_aciklamalari`). */
export function alanHatalari(e: unknown): Record<string, string> {
  if (!(e instanceof ApiError) || !e.govde || typeof e.govde !== "object") return {};
  const g = e.govde as { alan_aciklamalari?: unknown; alanlar?: unknown };
  const kaynak = (g.alan_aciklamalari ?? g.alanlar) as unknown;
  if (!kaynak || typeof kaynak !== "object") return {};
  return Object.fromEntries(Object.entries(kaynak as Record<string, unknown>).map(([k, v]) => [k, String(v)]));
}
