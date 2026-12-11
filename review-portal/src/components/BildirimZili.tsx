// Üst çubuk bildirim zili (UX Ö16): AP ve Home üst çubuğundaki zille aynı davranış.
//
// Veri: `GET /notifications` (core, Home `/v1/inbox` vekili; api/bildirimler.ts). 60 sn'de bir tazelenir,
// sekme gizliyken atlanır; panel açılınca hemen tazelenir. Home'a ulaşılamazsa (`kullanilabilir: false`
// ya da istek hatası) sayı gizlenir, panel "alınamadı" der; portal kırılmaz. Yalnız AI Probe kipinde
// (Kabuk) çizilir: yerel kipte bildirim merkezi yoktur. Metin her zaman React metni (kaçışlı).
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { BOS_KUTU, bildirimApi, bildirimHedefi, bildirimMetni, type Bildirim, type BildirimKutusu } from "../api/bildirimler";
import { useKimlikKipi } from "../lib/kimlikKipi";
import { tarih } from "../lib/format";
import { Ikon } from "./Ikon";

export const BILDIRIM_YOKLAMA_MS = 60_000;

const ONEM_ETIKETI: Record<Bildirim["severity"], string> = {
  info: "Bilgi",
  warning: "Uyarı",
  critical: "Kritik",
};

/** Zil düğmesinin erişilebilir adı (Home `inbox.open`/`inbox.openNone`). */
export function zilEtiketi(okunmamis: number): string {
  return okunmamis > 0 ? `Bildirimler (${okunmamis} okunmamış)` : "Bildirimler";
}

function zaman(s: number | null): string {
  return s == null ? "" : tarih(new Date(s * 1000).toISOString());
}

export function BildirimZili() {
  const { home } = useKimlikKipi();
  const [kutu, setKutu] = useState<BildirimKutusu>(BOS_KUTU);
  const [hata, setHata] = useState(false);
  const [acik, setAcik] = useState(false);
  const sarmal = useRef<HTMLDivElement>(null);
  const dugme = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const canli = useRef(true);

  const tazele = useCallback(async () => {
    try {
      const k = await bildirimApi.kutu();
      if (!canli.current) return;
      setKutu(k);
      setHata(!k.kullanilabilir);
    } catch {
      if (canli.current) setHata(true); // Home/core ulaşılamaz: son liste kalır, sayı gizlenir
    }
  }, []);

  useEffect(() => {
    canli.current = true;
    void tazele();
    const t = window.setInterval(() => {
      if (document.visibilityState === "visible") void tazele();
    }, BILDIRIM_YOKLAMA_MS);
    return () => {
      canli.current = false;
      window.clearInterval(t);
    };
  }, [tazele]);

  useEffect(() => {
    if (!acik) return;
    const disTik = (e: MouseEvent) => {
      if (sarmal.current && !sarmal.current.contains(e.target as Node)) setAcik(false);
    };
    document.addEventListener("mousedown", disTik);
    return () => document.removeEventListener("mousedown", disTik);
  }, [acik]);

  const ac = () => {
    const yeni = !acik;
    setAcik(yeni);
    if (yeni) void tazele();
  };

  const kapat = () => {
    setAcik(false);
    dugme.current?.focus();
  };

  const okundu = (b: Bildirim) => {
    if (b.read_at != null) return;
    const simdi = Date.now() / 1000;
    setKutu((k) => ({
      ...k,
      okunmamis: Math.max(0, k.okunmamis - 1),
      ogeler: k.ogeler.map((o) => (o.id === b.id ? { ...o, read_at: simdi } : o)),
    }));
    bildirimApi.okundu(b.id).catch(() => {
      /* işaretlenemedi: bir sonraki tazelemede Home'un durumu geçerli olur */
    });
  };

  const sayiGoster = !hata && kutu.kullanilabilir && kutu.okunmamis > 0;
  const okunmamis = sayiGoster ? kutu.okunmamis : 0;

  return (
    // Esc zilde ya da panelde: panel kapanır, odak zile döner.
    <div
      className="bildirim-zili"
      ref={sarmal}
      data-testid="bildirim-zili"
      onKeyDown={(e) => {
        if (e.key === "Escape" && acik) {
          e.stopPropagation();
          kapat();
        }
      }}
    >
      <button
        ref={dugme}
        type="button"
        className="dugme dugme-hayalet dugme-kucuk bildirim-zili-dugme"
        aria-label={zilEtiketi(okunmamis)}
        aria-haspopup="true"
        aria-expanded={acik}
        aria-controls={panelId}
        onClick={ac}
      >
        <Ikon ad="zil" />
        {sayiGoster && (
          <span className="bildirim-zili-sayi" aria-hidden="true" data-testid="bildirim-sayisi">
            {okunmamis > 99 ? "99+" : okunmamis}
          </span>
        )}
      </button>
      <div
        id={panelId}
        className="bildirim-zili-panel"
        role="region"
        aria-label="Bildirimler"
        hidden={!acik}
      >
        <div className="bildirim-zili-baslik">
          <strong>Bildirimler</strong>
          <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={kapat}>
            Kapat
          </button>
        </div>
        {hata && kutu.ogeler.length === 0 ? (
          <p className="soluk kucuk" role="status">
            Bildirimler şu an alınamadı.
          </p>
        ) : kutu.ogeler.length === 0 ? (
          <p className="soluk kucuk">Bildirim yok.</p>
        ) : (
          <ul className="bildirim-zili-liste">
            {kutu.ogeler.map((b) => {
              const href = bildirimHedefi(b.deep_link, home);
              const cozuldu = b.resolved_at != null;
              const sinif = `bildirim-zili-oge onem-${cozuldu ? "info" : b.severity}${b.read_at == null ? " okunmamis" : ""}${cozuldu ? " cozuldu" : ""}`;
              const govde = (
                <>
                  <span className="bildirim-zili-metin">{bildirimMetni(b)}</span>
                  <span className="bildirim-zili-meta soluk kucuk">
                    {cozuldu ? (
                      <span data-testid="bildirim-cozuldu">Çözüldü{b.resolved_at != null && <> ({zaman(b.resolved_at)})</>}</span>
                    ) : (
                      ONEM_ETIKETI[b.severity]
                    )}
                    {b.created_at != null && <> · {zaman(b.created_at)}</>}
                    {b.mandatory && <> · Zorunlu</>}
                    {b.read_at == null && <span className="gorunmez"> · okunmadı</span>}
                  </span>
                </>
              );
              return (
                <li key={b.id}>
                  {href ? (
                    <a className={sinif} href={href} onClick={() => okundu(b)}>
                      {govde}
                    </a>
                  ) : (
                    <button type="button" className={sinif} onClick={() => okundu(b)}>
                      {govde}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}
