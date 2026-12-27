// Ayarlar (AP-ÜRÜNLEŞTİRME §8.0.4 G7, L3): yalnız Testing Probe'a özgü (`tp.*`) ayarlar burada
// düzenlenir; core isteği AI Probe'a kullanıcı adına iletir (`PATCH /v1/config` + kullanıcı token'ı).
// Projenin ortak ayarları (Jira projesi, repolar, ortamlar, uygulamalar, bağlantılar, veri politikası)
// salt okunur "Projenin ortak ayarları" kartında; her grubun yanında "AI Probe'da düzenle →".
// "Yeniden başlatma bekleyen değişiklik" bandı core'un `bekleyen` listesinden.
// B26: otomasyon ayarları (`yonetim_yolu` olan alanlar) etkili değerle salt okunur; düzenleme /otomasyon.
import { useEffect, useId, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { alanHatalari, ayarlarApi, type AyarAlani, type AyarGrubu, type AyarlarYaniti, type OrtakAyarKarti } from "../api/ayarlar";
import { ApiError } from "../api/http";
import { useBildirim } from "../components/Bildirim";
import { XrayBaglantiTesti } from "../components/XrayBaglanti";
import { EylemCubugu } from "../components/tasarim";
import { AlanHatasi, BosDurum, Cip, HataKutusu, IslemDugmesi, Kart, SayfaBasligi, Uyari, Yukleniyor } from "../components/ui";
import { useIslem, useVeri } from "../hooks";
import { BILINMEYEN_JIRA_KULLANICISI } from "../lib/format";
import type { Izin } from "../lib/yetki";

export const AYAR_IZNI = "settings.manage" satisfies Izin;
export const ORTAK_BASLIK = "Projenin ortak ayarları";
export const ORTAK_ACIKLAMA = "Bu ayarlar projeyi kullanan tüm AI Probe ürünleri için ortaktır; yalnız AI Probe'da düzenlenir.";
export const BEKLEYEN_METNI = "Yeniden başlatma bekleyen değişiklik var: bu ayarlar Testing Probe yeniden başlatılınca uygulanır.";
export const YENIDEN_GIRIS_METNI = "Ayar değiştirmek için AI Probe ile yeniden giriş yapın (oturumunuz bu özellikten önce açılmış).";
export { BILINMEYEN_JIRA_KULLANICISI };
/** B26: otomasyon ayarları (onay sonrası kod, Jira tetiği) Otomasyon ekranında düzenlenir. */
export const OTOMASYON_BAGLANTISI = "Otomasyon ekranında değiştir →";
export const BAKIM_METNI = "AI Probe bekleniyor: AI Probe'a ulaşılamadığı için ayarlar şu an değiştirilemez.";

type Form = Record<string, string | boolean>;

function formDegeri(a: AyarAlani): string | boolean {
  if (a.tur === "bool") return a.deger === true;
  if (a.deger === null || a.deger === undefined) return "";
  if (Array.isArray(a.deger)) return a.deger.join(", ");
  if (typeof a.deger === "object") return JSON.stringify(a.deger);
  return String(a.deger);
}

/** Form metnini Home'un beklediği türe çevirir; boş metin → null (varsayılana dön). */
export function gonderilecekDeger(a: AyarAlani, v: string | boolean): { deger?: unknown; hata?: string } {
  if (a.tur === "bool") return { deger: v === true };
  const metin = String(v).trim();
  // Çoklu seçimde hiçbir kutu işaretli değilse boş liste yazılır (varsayılana dönüş değil).
  if (a.tur === "list" && a.coklu_secenekler?.length) return { deger: metin ? metin.split(",").map((x) => x.trim()).filter(Boolean) : [] };
  if (metin === "") return { deger: null };
  if (a.tur === "int") return /^-?\d+$/.test(metin) ? { deger: Number(metin) } : { hata: "Tam sayı olmalı." };
  if (a.tur === "float") return Number.isFinite(Number(metin)) ? { deger: Number(metin) } : { hata: "Sayı olmalı." };
  if (a.tur === "list") return { deger: metin.split(",").map((x) => x.trim()).filter(Boolean) };
  if (a.tur === "json") {
    try {
      return { deger: JSON.parse(metin) };
    } catch {
      return { hata: "Geçerli JSON olmalı." };
    }
  }
  return { deger: metin };
}

const AD_ALANLARI = ["name", "ad", "display_name", "label", "title", "baslik", "key", "id"] as const;

/** Tek öğenin okunur adı: dizgi/sayı olduğu gibi; nesnede ad alanı (çok dilli etiket `tr` önce); yoksa `null`. */
function ogeAdi(x: unknown): string | null {
  if (x === null || x === undefined) return null;
  if (typeof x === "string") return x.trim() || null;
  if (typeof x === "number" || typeof x === "boolean") return String(x);
  if (typeof x !== "object" || Array.isArray(x)) return null;
  const o = x as Record<string, unknown>;
  for (const k of AD_ALANLARI) {
    const v = o[k];
    if (typeof v === "string" && v.trim()) return v.trim();
    if (typeof v === "number") return String(v);
    if (v && typeof v === "object" && !Array.isArray(v)) {
      const d = v as Record<string, unknown>;
      const t = d.tr ?? d.en;
      if (typeof t === "string" && t.trim()) return t.trim();
    }
  }
  return null;
}

/**
 * Salt okunur gösterim için nesne/dizi değerini okunur metne çevirir (E-4: "[object Object]" sızmaz).
 * Dizi → öğe adlarının listesi ("A, B"); adsız öğeler sayılır ("+2 kayıt"). Nesne → adı ya da
 * "anahtar: değer" özeti (iç içe değerler sayıyla özetlenir). Ham JSON gösterilmez.
 */
export function okunurDeger(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Açık" : "Kapalı";
  if (Array.isArray(v)) {
    if (v.length === 0) return "—";
    const adlar = v.map(ogeAdi).filter((x): x is string => !!x);
    const adsiz = v.length - adlar.length;
    if (adlar.length === 0) return `${v.length} kayıt`;
    return adsiz > 0 ? `${adlar.join(", ")} (+${adsiz} kayıt)` : adlar.join(", ");
  }
  if (typeof v === "object") {
    const ad = ogeAdi(v);
    if (ad) return ad;
    const parcalar = Object.entries(v as Record<string, unknown>)
      .filter(([, d]) => d !== null && d !== undefined && d !== "")
      .map(([k, d]) => {
        if (Array.isArray(d)) return `${k}: ${d.length ? (d.map(ogeAdi).filter(Boolean).join(", ") || `${d.length} kayıt`) : "—"}`;
        if (typeof d === "object") return `${k}: ${ogeAdi(d) ?? "…"}`;
        if (typeof d === "boolean") return `${k}: ${d ? "Açık" : "Kapalı"}`;
        return `${k}: ${String(d)}`;
      });
    return parcalar.length ? parcalar.join(" · ") : "—";
  }
  return String(v);
}

function degerMetni(a: AyarAlani): string {
  if (a.sir) return a.sir_tanimli ? "Tanımlı (değer gösterilmez)" : "Tanımlı değil";
  if (a.deger !== null && typeof a.deger === "object") return okunurDeger(a.deger);
  const v = formDegeri(a);
  if (typeof v === "boolean") return v ? "Açık" : "Kapalı";
  return v === "" ? "—" : v;
}

/** Jira kişi alanı: görünen adlar; çözülemeyen kimlik ham gösterilmez (kimlik yalnız ipucunda). */
function KisiListesi({ kisiler }: { kisiler: NonNullable<AyarAlani["kisiler"]> }) {
  if (kisiler.length === 0) return <>—</>;
  return (
    <>
      {kisiler.map((k, i) => (
        <span key={k.id}>
          {i > 0 && ", "}
          {k.ad ? (
            <span title={`Jira hesabı: ${k.id}`}>{k.ad}</span>
          ) : (
            <span className="soluk" title={`Jira hesabı: ${k.id}`}>
              {BILINMEYEN_JIRA_KULLANICISI}
            </span>
          )}
        </span>
      ))}
    </>
  );
}

function OrtakKart({ kartlar }: { kartlar: OrtakAyarKarti[] }) {
  if (kartlar.length === 0) return null;
  return (
    <Kart baslik={ORTAK_BASLIK} className="ayarlar-ortak">
      <p className="soluk kucuk">{ORTAK_ACIKLAMA}</p>
      {kartlar.map((k) => (
        <section key={k.bolum} className="ayarlar-ortak-grup" aria-label={k.etiket} data-testid={`ortak-${k.bolum}`}>
          <div className="kart-baslik">
            <h3>{k.etiket}</h3>
            {k.baglanti && (
              <a href={k.baglanti} target="_blank" rel="noopener noreferrer" className="kucuk">
                AI Probe'da düzenle →
              </a>
            )}
          </div>
          <dl className="meta-izgara meta-izgara-yan">
            {k.alanlar.map((a) => (
              <div key={a.anahtar} className="meta-oge">
                <dt>{a.etiket}</dt>
                <dd>{a.kisiler && !a.sir ? <KisiListesi kisiler={a.kisiler} /> : degerMetni(a)}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </Kart>
  );
}

/** `items_enum` listesi: onay kutuları; form değeri virgülle ayrılmış metindir (seçenek sırasıyla). */
function CokluSecim({ a, deger, degistir, pasif }: { a: AyarAlani; deger: string; degistir: (v: string) => void; pasif: boolean }) {
  const secili = new Set(deger.split(",").map((x) => x.trim()).filter(Boolean));
  const secenekler = a.coklu_secenekler ?? [];
  return (
    <fieldset className="alan-coklu" data-testid={`coklu-${a.anahtar}`}>
      <legend className="etiket">{a.etiket}</legend>
      {secenekler.map((s) => (
        <label key={s} className="alan-satir">
          <input
            type="checkbox"
            checked={secili.has(s)}
            disabled={pasif}
            onChange={(e) => {
              const yeni = new Set(secili);
              if (e.target.checked) yeni.add(s);
              else yeni.delete(s);
              // Seçenek dışı eski değerler korunur (Home doğrular).
              const sirali = [...secenekler.filter((x) => yeni.has(x)), ...[...yeni].filter((x) => !secenekler.includes(x))];
              degistir(sirali.join(", "));
            }}
          />{" "}
          {a.secenek_etiketleri?.[s] ?? s}
        </label>
      ))}
    </fieldset>
  );
}

function AyarAlaniGirdisi({ a, deger, degistir, kapali, hata }: { a: AyarAlani; deger: string | boolean; degistir: (v: string | boolean) => void; kapali: boolean; hata?: string }) {
  const id = useId();
  const pasif = kapali || !a.duzenlenebilir;
  if (a.sir) {
    return (
      <div className="alan">
        <span className="etiket">{a.etiket}</span>
        <p className="soluk kucuk">{degerMetni(a)}. Gizli değerler AI Probe'da girilir.</p>
      </div>
    );
  }
  return (
    <div className={a.tur === "bool" ? "alan alan-satir" : "alan"}>
      {a.tur === "bool" ? (
        <>
          <input id={id} type="checkbox" role="switch" checked={deger === true} disabled={pasif} onChange={(e) => degistir(e.target.checked)} />
          <label htmlFor={id}>{a.etiket}</label>
        </>
      ) : (
        <>
          {a.coklu_secenekler?.length ? (
            <CokluSecim a={a} deger={String(deger)} degistir={degistir} pasif={pasif} />
          ) : (
            <label htmlFor={id}>{a.etiket}</label>
          )}
          {a.coklu_secenekler?.length ? null : a.secenekler ? (
            <select id={id} value={String(deger)} disabled={pasif} onChange={(e) => degistir(e.target.value)}>
              <option value="">(varsayılan)</option>
              {a.secenekler.map((s) => (
                <option key={s} value={s}>
                  {a.secenek_etiketleri?.[s] ?? s}
                </option>
              ))}
            </select>
          ) : (
            <input
              id={id}
              type={a.tur === "int" || a.tur === "float" ? "number" : "text"}
              value={String(deger)}
              disabled={pasif}
              onChange={(e) => degistir(e.target.value)}
              aria-invalid={hata ? true : undefined}
            />
          )}
        </>
      )}
      {a.yardim && <p className="soluk kucuk">{a.yardim}</p>}
      {a.yonetim_yolu ? (
        <p className="soluk kucuk">
          <Link to={a.yonetim_yolu}>{OTOMASYON_BAGLANTISI}</Link>
        </p>
      ) : (
        !a.duzenlenebilir && <p className="soluk kucuk">Salt okunur.</p>
      )}
      {hata && <AlanHatasi>{`${a.etiket}: ${hata}`}</AlanHatasi>}
    </div>
  );
}

function TpGrubu({ g, veri, guncellendi }: { g: AyarGrubu; veri: AyarlarYaniti; guncellendi: (v: AyarlarYaniti) => void }) {
  const islem = useIslem();
  const bildir = useBildirim();
  const ilk = useMemo<Form>(() => Object.fromEntries(g.alanlar.map((a) => [a.anahtar, formDegeri(a)])), [g]);
  const [form, setForm] = useState<Form>(ilk);
  const [alanHata, setAlanHata] = useState<Record<string, string>>({});
  useEffect(() => setForm(ilk), [ilk]);
  const degisen = g.alanlar.filter((a) => a.duzenlenebilir && !a.sir && form[a.anahtar] !== ilk[a.anahtar]);
  const kapali = !veri.duzenlenebilir;

  async function kaydet(e: FormEvent) {
    e.preventDefault();
    const values: Record<string, unknown> = {};
    const yerel: Record<string, string> = {};
    for (const a of degisen) {
      const s = gonderilecekDeger(a, form[a.anahtar]);
      if (s.hata) yerel[a.anahtar] = s.hata;
      else values[a.anahtar] = s.deger;
    }
    setAlanHata(yerel);
    if (Object.keys(yerel).length) return;
    const y = await islem.calistir(async () => {
      try {
        return await ayarlarApi.yaz(values);
      } catch (err) {
        if (err instanceof ApiError && err.kod === "invalid_values") setAlanHata(alanHatalari(err));
        throw err;
      }
    });
    if (y) {
      guncellendi(y.ayarlar);
      bildir(y.degisen.length ? "Ayarlar AI Probe'a kaydedildi." : "Değişiklik yok.");
    }
  }

  return (
    <Kart baslik={g.etiket}>
      <form onSubmit={(e) => void kaydet(e)} noValidate data-testid={`grup-${g.grup}`}>
        <fieldset disabled={kapali} className="otomasyon-alanlar">
          <legend className="gorunmez">{g.etiket}</legend>
          {g.alanlar.map((a) => (
            <AyarAlaniGirdisi
              key={a.anahtar}
              a={a}
              deger={form[a.anahtar] ?? ""}
              kapali={kapali}
              hata={alanHata[a.anahtar]}
              degistir={(v) => setForm((f) => ({ ...f, [a.anahtar]: v }))}
            />
          ))}
        </fieldset>
        {islem.hata && <AlanHatasi asistan={{ hata: islem.hata, kaynak: islem.hataNesnesi }}>{islem.hata}</AlanHatasi>}
        <EylemCubugu>
          <IslemDugmesi izin={AYAR_IZNI} type="submit" kucuk calisiyor={islem.calisiyor} disabled={kapali || degisen.length === 0} title={degisen.length === 0 ? "Değişiklik yok." : undefined}>
            Kaydet
          </IslemDugmesi>
        </EylemCubugu>
      </form>
    </Kart>
  );
}

export function Ayarlar() {
  const { veri, hata, hataNesnesi, yukleniyor, yenile } = useVeri(() => ayarlarApi.oku(), []);
  const [guncel, setGuncel] = useState<AyarlarYaniti | undefined>(undefined);
  useEffect(() => setGuncel(veri), [veri]);
  const v = guncel ?? veri;

  return (
    <div className="sayfa">
      <SayfaBasligi
        baslik="Ayarlar"
        aciklama={v?.proje?.ad ? `${v.proje.ad} projesinde Testing Probe'a özgü ayarlar.` : "Testing Probe'a özgü ayarlar."}
        eylemler={v?.kaynak === "home" ? <Cip ton="bilgi">Kaynak: AI Probe</Cip> : undefined}
      />
      {yukleniyor && !v && <Yukleniyor />}
      {hata && !v && <HataKutusu hata={hata} kaynak={hataNesnesi} yenile={() => void yenile()} />}
      {v && (
        <>
          {v.bakim && (
            <Uyari ton="uyari" baslik="AI Probe bekleniyor">
              <span data-testid="ayarlar-bakim">{BAKIM_METNI}</span>
            </Uyari>
          )}
          {v.bekleyen.length > 0 && (
            <Uyari ton="bilgi" baslik="Yeniden başlatma bekleyen değişiklik">
              <span data-testid="ayarlar-bekleyen">{BEKLEYEN_METNI}</span>
              <span className="soluk kucuk"> ({v.bekleyen.join(", ")})</span>
            </Uyari>
          )}
          {v.yeniden_giris_gerekli && (
            <Uyari ton="bilgi">
              <span data-testid="ayarlar-yeniden-giris">{YENIDEN_GIRIS_METNI}</span>
            </Uyari>
          )}
          {v.kaynak === "env" ? (
            <BosDurum baslik="Geliştirici kipi">{v.mesaj}</BosDurum>
          ) : (
            <>
              {v.gruplar.length === 0 && <BosDurum baslik="Düzenlenebilir ayar yok">Bu projede Testing Probe'a özgü ayar tanımlı değil.</BosDurum>}
              {v.gruplar.map((g) => (
                <TpGrubu key={g.grup} g={g} veri={v} guncellendi={setGuncel} />
              ))}
              <OrtakKart kartlar={v.ortak} />
            </>
          )}
          {/* B16: yayın hedefi Xray ise bağlantı testi (kimlik doğrulama denemesi; yazma yok). */}
          <XrayBaglantiTesti />
        </>
      )}
    </div>
  );
}
