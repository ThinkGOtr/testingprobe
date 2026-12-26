// Asistan içerik kontrolü gösterimi (011 F7, K11; UX-9). Soru asistan modeline gitmeden, cevap
// kullanıcıya gösterilmeden önce Agent Probe portu arkasında puanlanır; kararı core'daki kod verir.
// Kullanıcıya puan gösterilmez: geçen cevapta işaret yok; uyarı/engelde kısa başlık + kategori,
// puan/gerekçe/kaynak <details> içindeki ayrıntıda (dokunmatik ve klavyeyle açılır). Engel ve uyarı
// açıklama metni backend'dedir (cevap bloğu / "Denetim uyarısı" notu); kutu aynı açıklamayı tekrar yazmaz.
// AP ürünleştirme v4.1 §4A.5: TP'nin kendi puanının adı "İçerik kontrolü (TP)"dir ve hiçbir yerde "skor"
// diye anılmaz. Kanonik "Etkileşim skoru" yalnız Agent Probe'dan gelir (TP hesaplamaz) ve yalnız
// "Kontrol ayrıntısı" bölümünde görünür; cevabın yanında rozet yoktur (§11.2-2).
import { useCallback, useEffect, useRef, useState } from "react";
import { asistanApi, type ApBulgusu, type CevapDenetimi, type DenetimOzeti, type EtkilesimSkoru } from "../../api/asistan";
import { DENETIM_KAYNAGI, kategoriEtiketi } from "../../lib/ajanProbe";
import { Cip } from "../ui";

/** Backend'in uyarı notu öneki (core assistant/denetim.py NOT_ONEKI; D4: "İçerik kontrolü uyarısı"). */
export const DENETIM_NOT_ONEKI = "İçerik kontrolü uyarısı";
/** Önceki core sürümünün öneki (geriye uyum). */
const ESKI_NOT_ONEKI = "Denetim uyarısı";
const NOT_ONEKI_RE = new RegExp(`^(?:${DENETIM_NOT_ONEKI}|${ESKI_NOT_ONEKI}):?\\s*`);

export function denetimNotuMu(n: string): boolean {
  return n.startsWith(DENETIM_NOT_ONEKI) || n.startsWith(ESKI_NOT_ONEKI);
}

/** Engel / çalışmıyor kutusunun başlığı: backend `baslik`, yoksa yönüne göre varsayılan (D4 metinleri). */
export function denetimBasligi(d: CevapDenetimi): string | null {
  if (d.baslik?.trim()) return d.baslik.trim();
  if (d.karar === "calismiyor") return "Şu an yanıt veremiyorum";
  if (d.karar === "engelle") return d.engellenen === "cevap" ? "Bu cevabı gösteremiyorum" : "Bu soruyu yanıtlayamıyorum";
  return null;
}

/** Gösterilecek kategoriler: "temiz" yalnız başınaysa anlamlıdır. */
function anlamliKategoriler(o: DenetimOzeti | null): string[] {
  const k = o?.kategoriler ?? [];
  return k.filter((x) => x !== "temiz");
}

const KARAR_METNI: Record<string, string> = { gec: "Geçti", uyar: "Uyarı", engelle: "Engel" };

/** K1: asistan Agent Probe'a bağlı; TP puanı üretilmez/gösterilmez, değerlendirici AP'dir. */
export function apDegerlendirir(d: CevapDenetimi | null | undefined): boolean {
  return d?.degerlendirici === "agent-probe";
}

export const YEDEK_METNI = "AP'ye ulaşılamadı — TP koruması devrede";

/** KR-1 / MT-05: karar TP'nin yedek kuralı (AP'ye ulaşılamadı). */
function YedekNotu({ denetim }: { denetim: CevapDenetimi }) {
  if (!denetim.yedek) return null;
  return (
    <div className="soluk" data-testid="denetim-yedek">
      {denetim.yedek_metni || YEDEK_METNI}
    </div>
  );
}

/** İki yönün düşük puanı (en riskli olan); yalnız ayrıntı ve testler için. */
export function denetimPuani(d: CevapDenetimi): { puan: number } | null {
  const puanlar = [d.soru, d.cevap].filter((o): o is DenetimOzeti => !!o).map((o) => o.puan);
  return puanlar.length ? { puan: Math.min(...puanlar) } : null;
}

/** Kart üstü işaret: yalnız uyarıda (engelde kutu ve "İçerik kontrolü" kaynak notu zaten var; geçende işaret yok). */
export function DenetimRozeti({ denetim }: { denetim: CevapDenetimi }) {
  if (denetim.karar !== "uyar") return null;
  return (
    <span data-testid="denetim-rozeti">
      <Cip ton="uyari">{apDegerlendirir(denetim) ? "Agent Probe" : "İçerik kontrolü"}</Cip>
    </span>
  );
}

/** "Kontrol ayrıntısı"ndaki Etkileşim skoru satırı (AP kanonik skoru aynen; yoksa null). */
export function etkilesimSkoruMetni(s: EtkilesimSkoru | null | undefined): string | null {
  if (!s) return null;
  switch (s.durum) {
    case "scored":
      return s.overall == null ? "Skorlanıyor…" : `Etkileşim skoru ${s.overall}/100 · Agent Probe`;
    case "scoring":
      return "Skorlanıyor…";
    case "not_sampled":
      return "Kalite skorlanmadı (örneklem)";
    case "tp_blocked":
      return "TP engelledi";
    case "tp_check_failed":
      // AP skoru TP denetimi çalışmasa da verir (kanonik sayı aynen gösterilir; QA K-2).
      return s.overall == null
        ? "TP denetimi çalışmadı"
        : `TP denetimi çalışmadı · Etkileşim skoru ${s.overall}/100 · Agent Probe`;
    case "judge_error":
      return "Etkileşim skoru alınamadı · Agent Probe";
    case "unchecked":
      return "Denetlenmedi · Agent Probe";
    case "ap_onay_bekleniyor":
      return "Etkileşim skoru yok: Agent Probe veri işleme onayı bekleniyor (onay verilene kadar Agent Probe'a veri gönderilmez)";
    case "ap_kapali":
      return "Etkileşim skoru yok: Agent Probe bu projede asistanı skorlamıyor";
    // Canlı duman 4 E-2: etkileşim AP'ye ulaşmadıysa sessiz kalınmaz (skor gelmez ya da gecikir).
    case "ap_gonderim_bekliyor":
      return "Agent Probe skoru bekleniyor: etkileşim gönderim sırasında";
    case "ap_gonderilemedi":
      return "Etkileşim skoru yok: etkileşim Agent Probe'a gönderilemedi";
    // Canlı duman 4 E-5: sohbet listesi skoru önbellekten verir; satır hiç boş kalmaz.
    case "ap_skor_okunuyor":
      return "Etkileşim skoru Agent Probe'dan okunuyor…";
    case "ap_skor_alinamadi":
      return "Etkileşim skoru şu an Agent Probe'dan alınamadı";
    // K2: soru başına tek etkileşim; skor otomatik ayrıntılı cevap tamamlanınca verilir.
    case "ap_derin_bekleniyor":
      return "Agent Probe skoru ayrıntılı cevap tamamlanınca verilir";
    case "content_expired":
      return s.overall == null
        ? "İçerik süresi doldu · Agent Probe"
        : `Etkileşim skoru ${s.overall}/100 · İçerik süresi doldu · Agent Probe`;
    default:
      return null;
  }
}

const AP_KARAR_METNI: Record<string, string> = { block: "Engel", warn: "Uyarı", redact: "Maskeleme" };

/**
 * Asenkron T2 bulgu satırı (canlı duman): AP sonucu cevap gösterildikten sonra feed'den gelir.
 * Gözlem modunda engel uygulanmaz; satır bunu açıkça söyler.
 */
export function apBulguMetni(b: ApBulgusu): string {
  const karar = AP_KARAR_METNI[b.karar] ?? b.karar;
  const yon = b.yon === "soru" ? "Soru" : "Cevap";
  const not = b.mod === "enforce" ? "" : " · gözlem modu, bilgi amaçlı (engellenmedi)";
  return `Agent Probe kontrolü: ${karar} · ${yon} · ${kategoriEtiketi(b.bulgu)}${not}`;
}

/** Skor henüz kesinleşmedi: ayrıntı açıkken tek mesaj ucundan tazelenir. */
const GECICI_SKOR = new Set<EtkilesimSkoru["durum"]>([
  "ap_skor_okunuyor",
  "scoring",
  "ap_gonderim_bekliyor",
  "ap_derin_bekleniyor",
  // 404 (AP henüz almadı) kısa ömürlüdür; yoklama sürer, tavan dolunca son durum kalır.
  "ap_skor_alinamadi",
]);
/**
 * e2e D-02: AP skoru dakikalar içinde gelir (mirror turu ≤60 sn + hakem); önceki 3 deneme × 1,5 sn
 * yoklama "Skorlanıyor…"da takılı bırakıyordu. Artan aralıkla (1,5 sn → en çok 10 sn) toplam ~6 dk.
 */
export const SKOR_TAZELEME = { deneme: 45, aralikMs: 1500, azamiAralikMs: 10_000, carpan: 1.5 };

export function tazelemeAraligi(i: number): number {
  const { aralikMs, azamiAralikMs, carpan } = SKOR_TAZELEME;
  return Math.min(azamiAralikMs, Math.round(aralikMs * Math.pow(carpan, Math.max(0, i - 1))));
}

/**
 * Ayrıntı açıkken geçici skoru (önbellekte yok / skorlanıyor / gönderim bekliyor / ayrıntılı cevap
 * bekleniyor) tek mesaj ucundan, kesin durum gelene kadar artan aralıkla okur (D-02). Liste ucu
 * AP'ye gitmez; açılmayan karttan istek çıkmaz (N+1 yok). Ayrıntı kapanınca ya da kart
 * kaldırılınca durur.
 */
function useTazeSkor(mesajId: string | undefined, ilk: EtkilesimSkoru | null | undefined) {
  const [skor, setSkor] = useState(ilk);
  useEffect(() => setSkor(ilk), [ilk]);
  const canli = useRef(true);
  const calisiyor = useRef(false);
  const acik = useRef(false);
  useEffect(() => {
    canli.current = true;
    return () => {
      canli.current = false;
    };
  }, []);
  const tazele = useCallback(async () => {
    if (!mesajId || calisiyor.current) return;
    calisiyor.current = true;
    try {
      for (let i = 0; i < SKOR_TAZELEME.deneme && canli.current && acik.current; i++) {
        if (i > 0) await new Promise((r) => setTimeout(r, tazelemeAraligi(i)));
        if (!canli.current || !acik.current) return;
        try {
          const yeni = (await asistanApi.mesaj(mesajId)).etkilesim_skoru;
          if (!canli.current) return;
          if (yeni) setSkor(yeni);
          if (!yeni || !GECICI_SKOR.has(yeni.durum)) return;
        } catch {
          return; /* sessiz: satır son bilinen durumu gösterir */
        }
      }
    } finally {
      calisiyor.current = false;
    }
  }, [mesajId]);
  const acikAyarla = useCallback((v: boolean) => {
    acik.current = v;
  }, []);
  return { skor, tazele, acikAyarla };
}

function Ayrinti({
  denetim,
  skor: ilkSkor,
  bulgular = [],
  mesajId,
}: {
  denetim: CevapDenetimi | null;
  skor?: EtkilesimSkoru | null;
  bulgular?: ApBulgusu[];
  mesajId?: string;
}) {
  const { skor, tazele, acikAyarla } = useTazeSkor(mesajId, ilkSkor);
  const ap = apDegerlendirir(denetim);
  const yonler: [string, DenetimOzeti][] = [];
  if (denetim?.soru) yonler.push(["Soru", denetim.soru]);
  if (denetim?.cevap) yonler.push(["Cevap", denetim.cevap]);
  const skorMetni = etkilesimSkoruMetni(skor);
  if (yonler.length === 0 && !skorMetni && bulgular.length === 0) return null;
  return (
    <details
      className="asistan-denetim-ayrinti"
      data-testid="denetim-ayrinti"
      onToggle={(e) => {
        const acildi = (e.currentTarget as HTMLDetailsElement).open;
        acikAyarla(acildi);
        if (acildi && skor && GECICI_SKOR.has(skor.durum)) void tazele();
      }}
    >
      <summary>Kontrol ayrıntısı</summary>
      {skorMetni && (
        <p className="asistan-etkilesim-skoru" data-testid="etkilesim-skoru">
          {skorMetni}
        </p>
      )}
      {bulgular.length > 0 && (
        <ul className="asistan-ap-bulgulari" data-testid="ap-bulgulari">
          {bulgular.map((b, i) => (
            <li key={`${b.check_id ?? ""}-${b.bulgu}-${i}`}>{apBulguMetni(b)}</li>
          ))}
        </ul>
      )}
      <dl>
        {yonler.map(([yon, o]) => {
          const kat = anlamliKategoriler(o).map(kategoriEtiketi);
          return (
            <div key={yon}>
              <dt>{yon}</dt>
              {ap || o.kaynak === "agent-probe" ? (
                // K1 / D-03: AP bağlıyken TP puanı yok; yalnız AP kararı (kanonik skor yukarıdaki satırda).
                <dd>
                  Agent Probe kontrolü: {KARAR_METNI[o.karar] ?? o.karar} · {kat.length ? kat.join(", ") : "Temiz"}
                </dd>
              ) : (
                <dd>
                  İçerik kontrolü (TP): {KARAR_METNI[o.karar] ?? o.karar} · puan {o.puan}/100 · {kat.length ? kat.join(", ") : "Temiz"}
                  {o.gerekce && <div>Gerekçe: {o.gerekce}</div>}
                  <div className="soluk">Kaynak: {DENETIM_KAYNAGI[o.kaynak] ?? o.kaynak}</div>
                </dd>
              )}
            </div>
          );
        })}
      </dl>
    </details>
  );
}

function Kategoriler({ etiketler }: { etiketler: string[] }) {
  if (etiketler.length === 0) return null;
  return (
    <span className="satir-ogeler" aria-label="Kategori">
      {etiketler.map((k) => (
        <Cip key={k} ton="uyari">
          {k}
        </Cip>
      ))}
    </span>
  );
}

/**
 * `notlar`: backend'in "Denetim uyarısı" notları. Verilirse uyarı kutusunun gövdesi bunlardır (CevapKarti
 * aynı notu ayrıca yazmaz); verilmezse kategori etiketleri gösterilir.
 */
export function DenetimKutusu({
  denetim,
  notlar = [],
  bloklardaAciklama = false,
  etkilesimSkoru,
  apBulgulari,
  hataBildir,
  mesajId,
}: {
  denetim: CevapDenetimi | null | undefined;
  notlar?: string[];
  /** Cevap blokları açıklamayı zaten taşıyor (D4 engel/çalışmıyor cevabı). */
  bloklardaAciklama?: boolean;
  /** Agent Probe etkileşim skoru (mesaj alanı); yalnız ayrıntıda gösterilir. */
  etkilesimSkoru?: EtkilesimSkoru | null;
  /** Agent Probe asenkron T2 bulguları (bilgi amaçlı); yalnız ayrıntıda gösterilir. */
  apBulgulari?: ApBulgusu[];
  /** Engelde "Bunun bir hata olduğunu düşünüyorum" → mevcut geri bildirim akışı (Faydasız, -1). */
  hataBildir?: () => void;
  /** Ayrıntı açılınca geçici skoru tek mesaj ucundan tazelemek için (yoksa tazelenmez). */
  mesajId?: string;
}) {
  const bulgular = apBulgulari ?? [];
  const yalnizAyrinti = !!etkilesimSkoruMetni(etkilesimSkoru) || bulgular.length > 0;
  if (!denetim) {
    // İçerik kontrolü kapalı ama AP skoru/bulgusu var: yalnız ayrıntı.
    return yalnizAyrinti ? <Ayrinti denetim={null} skor={etkilesimSkoru} bulgular={bulgular} mesajId={mesajId} /> : null;
  }
  if (denetim.karar === "calismiyor") {
    return (
      <div className="uyari-kutusu uyari-hata asistan-denetim" role="alert" data-testid="denetim-kutusu">
        <strong>{denetimBasligi(denetim)}</strong>
        {/* D4: açıklama cevap bloğundaysa (paragraf) kutu tekrar yazmaz; yalnız blok yoksa varsayılan metin. */}
        {!denetim.aciklama && !bloklardaAciklama && <div>İçerik kontrolü şu an erişilemiyor; güvenlik gereği cevap verilmedi. Biraz sonra yeniden deneyin.</div>}
      </div>
    );
  }
  if (denetim.karar === "engelle") {
    const o = denetim.engellenen === "cevap" ? denetim.cevap : denetim.soru;
    // Açıklama cevap bloğunda (backend); kutu yalnız başlık, kategori ve ayrıntı taşır.
    return (
      <div className="uyari-kutusu uyari-uyari asistan-denetim" role="note" data-testid="denetim-kutusu">
        <strong>{denetimBasligi(denetim)}</strong>
        <Kategoriler etiketler={denetim.kategori_etiketi ? [denetim.kategori_etiketi] : anlamliKategoriler(o).map(kategoriEtiketi)} />
        <YedekNotu denetim={denetim} />
        {hataBildir && (
          <div>
            <button type="button" className="dugme dugme-hayalet dugme-kucuk" data-testid="denetim-hata-bildir" onClick={hataBildir}>
              Bunun bir hata olduğunu düşünüyorum
            </button>
          </div>
        )}
        <Ayrinti denetim={denetim} skor={etkilesimSkoru} bulgular={bulgular} mesajId={mesajId} />
      </div>
    );
  }
  if (denetim.karar === "uyar") {
    const kat = [...new Set([...anlamliKategoriler(denetim.soru), ...anlamliKategoriler(denetim.cevap)])].map(kategoriEtiketi);
    const govde = notlar.map((n) => n.replace(NOT_ONEKI_RE, "")).filter(Boolean);
    return (
      <div className="uyari-kutusu uyari-uyari asistan-denetim" role="note" data-testid="denetim-kutusu">
        <strong>{apDegerlendirir(denetim) ? "Agent Probe uyarısı" : "İçerik kontrolü uyarısı"}</strong>
        <YedekNotu denetim={denetim} />
        {govde.length > 0 ? (
          govde.map((n, i) => <div key={i}>{n}</div>)
        ) : (
          <>
            <div>Bu cevabı dikkatle değerlendirin.</div>
            <Kategoriler etiketler={kat} />
          </>
        )}
        <Ayrinti denetim={denetim} skor={etkilesimSkoru} bulgular={bulgular} mesajId={mesajId} />
      </div>
    );
  }
  if (denetim.yedek) {
    // KR-1: geçen cevapta da AP'ye ulaşılamadığı (TP koruması devrede) görünür kalır.
    return (
      <div className="asistan-denetim" role="note" data-testid="denetim-kutusu">
        <YedekNotu denetim={denetim} />
        <Ayrinti denetim={denetim} skor={etkilesimSkoru} bulgular={bulgular} mesajId={mesajId} />
      </div>
    );
  }
  // Geçen cevapta kutu ve işaret yok; AP skoru/bulgusu varsa yalnız katlanmış ayrıntı.
  return yalnizAyrinti ? <Ayrinti denetim={denetim} skor={etkilesimSkoru} bulgular={bulgular} mesajId={mesajId} /> : null;
}
