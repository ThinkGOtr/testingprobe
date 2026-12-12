import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useOlay } from "../api/events";
import { useIzinler } from "../auth";
import type { Gereksinim } from "../api/types";
import { useBildirim } from "../components/Bildirim";
import { OtomatikAkisRozeti } from "../components/OtomatikAkisRozeti";
import { GuardRozeti } from "../components/GuardDurumu";
import { guardSanalDurum } from "../lib/guard";
import { AlanHatasi, BosDurum, Cip, HataKutusu, IslemDugmesi, Kart, SayfaBasligi, SayfaIciOnay, Yukleniyor } from "../components/ui";
import { EylemCubugu, SuzgecCubugu, TabloSarici } from "../components/tasarim";
import { useSorguSuzgeci } from "../lib/sorguDurumu";
import { useGeciktirilmis, useIslem, useVeri } from "../hooks";
import { adimAdi, akisAdimi } from "../lib/akis";
import { akisKanitlari, guncelAdim, type SonrakiGirdi } from "../lib/yolHaritasi";
import { AC_EKSIK, AKIS_ADIMLARI, gereksinimDurumu } from "../lib/etiketler";
import { tarih } from "../lib/format";
import { oncekiTurMetni, siradakiAdim, siradakiMetni, turNo } from "../lib/durumModeli";
import { ORNEK_SERBEST_GEREKSINIM } from "../lib/ornekGereksinim";

const PO_ETIKET = { not_requested: "—", pending: "Bekliyor", approved: "Onaylı" } as const;

export function Gereksinimler() {
  const { veri, hata, hataNesnesi, yukleniyor, yenile } = useVeri(() => api.gereksinimler(), []);
  // `done` story'lerin kod → bug adımları (5–14) yol haritasıyla aynı kanıtlardan okunur.
  const tamamVar = (veri ?? []).some((g) => g.durum === "done");
  const izinler = useIzinler();
  const kanit = useVeri(() => (tamamVar ? akisKanitlari(undefined, izinler) : Promise.resolve(null)), [tamamVar, izinler]);
  const [formAcik, setFormAcik] = useState(false);
  const [cekOnay, setCekOnay] = useState(false);
  // Arama ve sıralama adreste (`?ara=…&sirala=cekim-azalan`).
  const suzgec = useSorguSuzgeci({ ara: "", sirala: "" });
  const filtre = suzgec.deger.ara;
  const cek = useIslem();
  const bildir = useBildirim();
  const sessizYenile = useGeciktirilmis(() => void yenile(true));
  useOlay(sessizYenile, ["requirement.updated", "case.generated"]);

  const siralama = siralamaOku(suzgec.deger.sirala);
  const liste = useMemo(() => {
    const q = filtre.trim().toLocaleLowerCase("tr-TR");
    const suzulmus = !veri || !q ? (veri ?? []) : veri.filter((g) => `${g.jira_key ?? ""} ${g.baslik}`.toLocaleLowerCase("tr-TR").includes(q));
    return siralama ? gereksinimSirala(suzulmus, siralama) : suzulmus;
  }, [veri, filtre, siralama]);
  const sirala = (alan: SiralamaAlani) => {
    const y: Siralama = siralama?.alan === alan ? { alan, yon: siralama.yon === "artan" ? "azalan" : "artan" } : { alan, yon: "artan" };
    suzgec.ayarla("sirala", `${y.alan}-${y.yon}`);
  };
  const baslikOz = (alan: SiralamaAlani) => ({ alan, siralama, sirala });

  return (
    <>
      <SayfaBasligi
        baslik="Gereksinimler"
        aciklama="Jira story'leri ve serbest metin gereksinimler. Her biri 14 adımlı akışta ilerler; insan kapıları atlanamaz."
        eylemler={
          // Liste kalıbı: birincil eylem ilk (story'ler Jira'dan gelir), serbest metin ikincil yol.
          <EylemCubugu hiza="son">
            <IslemDugmesi
              izin="requirement.import"
              calisiyor={cek.calisiyor}
              onClick={() => setCekOnay(true)}
              aria-expanded={cekOnay}
              aria-controls={cekOnay ? "jira-cek-onay" : undefined}
            >
              Jira'dan çek
            </IslemDugmesi>
            <IslemDugmesi izin="requirement.import" tur="ikincil" onClick={() => setFormAcik((a) => !a)} aria-expanded={formAcik} aria-controls="serbest-metin">
              {formAcik ? "Formu kapat" : "Serbest metin gereksinim"}
            </IslemDugmesi>
          </EylemCubugu>
        }
      />
      {cekOnay && (
        <div id="jira-cek-onay">
          <SayfaIciOnay
            baslik="Jira'dan gereksinim çekilsin mi?"
            onayMetni="Çek"
            vazgecMetni="İptal"
            calisiyor={cek.calisiyor}
            testId="jira-cek-onay"
            vazgec={() => setCekOnay(false)}
            onayla={async () => {
              const s = await cek.calistir(() => api.jiradanCek());
              setCekOnay(false);
              if (s) {
                bildir(s.mesaj ?? "Jira'dan çekim başlatıldı.");
                void yenile(true);
              }
            }}
          >
            <p>{jiraCekimMetni(jiraProjeleri(veri))}</p>
          </SayfaIciOnay>
        </div>
      )}
      {cek.hata && <HataKutusu hata={cek.hata} kaynak={cek.hataNesnesi} />}
      {formAcik && <SerbestMetinFormu kapat={() => setFormAcik(false)} />}

      <Kart baslik="Gereksinim listesi">
        {veri && veri.length > 0 && (
          <SuzgecCubugu etiket="Gereksinim süzgeci" sonuc={filtre ? `${liste.length}/${veri.length} gereksinim` : `${veri.length} gereksinim`}>
            <label htmlFor="gereksinim-ara">
              Ara
              <input id="gereksinim-ara" type="search" placeholder="Anahtar veya başlık ara" value={filtre} onChange={(e) => suzgec.ayarla("ara", e.target.value)} />
            </label>
            {suzgec.suzuldu && (
              <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={suzgec.temizle}>
                Süzgeci temizle
              </button>
            )}
          </SuzgecCubugu>
        )}
        {/* Veri gelmeden boş durum gösterilmez (duzen notu: ilk yüklemede "Henüz gereksinim yok" görünüyordu). */}
        {hata && !veri ? (
          <HataKutusu hata={hata} kaynak={hataNesnesi} yenile={() => void yenile()} />
        ) : (yukleniyor && !veri) || veri === undefined ? (
          <Yukleniyor />
        ) : liste.length === 0 ? (
          <BosDurum baslik={filtre ? "Aramaya uyan gereksinim yok." : "Henüz gereksinim yok."}>
            {!filtre && "Jira'dan çekin veya serbest metin gereksinim ekleyin."}
          </BosDurum>
        ) : (
          <TabloSarici etiket="Gereksinimler tablosu" satirBaglanti uzun={liste.length > 15} tabloClassName="gereksinim-tablosu">
              <thead>
                <tr>
                  <SiralanabilirBaslik {...baslikOz("anahtar")}>Anahtar</SiralanabilirBaslik>
                  <SiralanabilirBaslik {...baslikOz("baslik")}>Başlık</SiralanabilirBaslik>
                  <SiralanabilirBaslik {...baslikOz("durum")}>Durum</SiralanabilirBaslik>
                  <SiralanabilirBaslik {...baslikOz("adim")}>Sıradaki</SiralanabilirBaslik>
                  <SiralanabilirBaslik {...baslikOz("po")}>PO</SiralanabilirBaslik>
                  <SiralanabilirBaslik {...baslikOz("bulgu")} className="sayi">
                    Açık bulgu
                  </SiralanabilirBaslik>
                  {/* T-6: başlık tek satır ("Case (onaylı/toplam, güncel)" 3 satıra kırılıyordu); açıklama ipucunda ve
                      ekran okuyucuda tam. */}
                  <SiralanabilirBaslik {...baslikOz("case")} className="sayi" ipucu="Onaylı / toplam case (güncel tur)">
                    Case<span className="gorunmez"> (onaylı/toplam, güncel tur)</span>
                  </SiralanabilirBaslik>
                  <SiralanabilirBaslik {...baslikOz("cekim")} className="sutun-ikincil">
                    Çekim
                  </SiralanabilirBaslik>
                </tr>
              </thead>
              <tbody>
                {liste.map((g) => (
                  <GereksinimSatiri key={g.id} g={g} kanit={kanit.veri ?? null} />
                ))}
              </tbody>
          </TabloSarici>
        )}
      </Kart>
    </>
  );
}

/** Adresteki sıralama (`cekim-azalan`) → Siralama; tanınmazsa null (veri sırası). */
export function siralamaOku(d: string): Siralama | null {
  const m = /^(anahtar|baslik|durum|adim|po|bulgu|case|cekim)-(artan|azalan)$/.exec(d);
  return m ? { alan: m[1] as SiralamaAlani, yon: m[2] as Siralama["yon"] } : null;
}

export type SiralamaAlani = "anahtar" | "baslik" | "durum" | "adim" | "po" | "bulgu" | "case" | "cekim";
export type Siralama = { alan: SiralamaAlani; yon: "artan" | "azalan" };

const PO_SIRASI = { not_requested: 0, pending: 1, approved: 2 } as const;

function siralamaDegeri(g: Gereksinim, alan: SiralamaAlani): string | number {
  switch (alan) {
    case "anahtar":
      return g.jira_key ?? "";
    case "baslik":
      return g.baslik;
    case "durum":
      return (g.ac_missing && g.durum === "new" ? AC_EKSIK : gereksinimDurumu(g.durum)).etiket;
    case "adim":
      return g.durum === "done" ? akisAdimi(g.durum, g.adim) : siradakiAdim(g).adim_no;
    case "po":
      return PO_SIRASI[g.po.durum] ?? -1;
    case "bulgu":
      return g.sayaclar.bulgu_acik ?? 0;
    case "case":
      return g.sayaclar.case_toplam ? g.sayaclar.case_onayli / g.sayaclar.case_toplam : -1;
    case "cekim": {
      const t = g.cekim_zamani ? Date.parse(g.cekim_zamani) : NaN;
      return Number.isNaN(t) ? -Infinity : t;
    }
  }
}

/** Tablo sıralaması (kararlı): metin tr-TR ve sayı farkında ("TPD-2" < "TPD-10"). */
export function gereksinimSirala(liste: readonly Gereksinim[], s: Siralama): Gereksinim[] {
  const carpan = s.yon === "artan" ? 1 : -1;
  return liste
    .map((g, i) => ({ g, i, d: siralamaDegeri(g, s.alan) }))
    .sort((a, b) => {
      const f =
        typeof a.d === "number" && typeof b.d === "number"
          ? a.d === b.d ? 0 : a.d < b.d ? -1 : 1
          : String(a.d).localeCompare(String(b.d), "tr-TR", { numeric: true, sensitivity: "base" });
      return f * carpan || a.i - b.i;
    })
    .map((x) => x.g);
}

function SiralanabilirBaslik({
  alan,
  siralama,
  sirala,
  className,
  ipucu,
  children,
}: {
  alan: SiralamaAlani;
  siralama: Siralama | null;
  sirala: (a: SiralamaAlani) => void;
  className?: string;
  ipucu?: string;
  children: ReactNode;
}) {
  const etkin = siralama?.alan === alan ? siralama.yon : null;
  return (
    <th scope="col" className={className} title={ipucu} aria-sort={etkin === "artan" ? "ascending" : etkin === "azalan" ? "descending" : "none"}>
      <button type="button" className="siralama-dugmesi" onClick={() => sirala(alan)}>
        {children}
        {/* Bölünmez boşluk: ok işareti metinden ayrılıp alt satıra düşmez (T-6). */}
        <span aria-hidden="true" className="siralama-isareti">
          {etkin === "artan" ? "\u00a0▲" : etkin === "azalan" ? "\u00a0▼" : "\u00a0↕"}
        </span>
      </button>
    </th>
  );
}

/** Listedeki Jira anahtarlarından proje anahtarları ("TPD-1" → "TPD"); sıralı, tekrarsız. */
export function jiraProjeleri(liste: readonly Pick<Gereksinim, "jira_key">[] | null | undefined): string[] {
  const k = new Set<string>();
  for (const g of liste ?? []) {
    const m = /^([A-Z][A-Z0-9_]*)-\d+$/.exec(g.jira_key ?? "");
    if (m) k.add(m[1]);
  }
  return [...k].sort();
}

/** "Jira'dan çek" onay metni: ne yapılacağı ve (biliniyorsa) hangi projeden çekileceği. */
export function jiraCekimMetni(projeler: readonly string[]): string {
  const kaynak =
    projeler.length === 1
      ? `Bağlı Jira projesindeki (${projeler[0]})`
      : projeler.length > 1
        ? `Bağlı Jira projelerindeki (${projeler.join(", ")})`
        : "Yapılandırılmış Jira projesindeki";
  return `${kaynak} story'ler çekilir: yeni story'ler gereksinim olarak eklenir, değişen story'lerin içeriği güncellenir ve ön inceleme yeniden başlayabilir. Jira'ya bir şey yazılmaz.`;
}

function GereksinimSatiri({ g, kanit }: { g: Gereksinim; kanit: Omit<SonrakiGirdi, "gereksinim"> | null }) {
  // Kabul kriteri yoksa core durumu `new` kalır; asıl engel AC eksikliği olduğu için o gösterilir.
  const d = g.ac_missing && g.durum === "new" ? AC_EKSIK : gereksinimDurumu(g.durum);
  const adim = guncelAdim(g, kanit, akisAdimi(g.durum, g.adim));
  const akisTamam = adim > AKIS_ADIMLARI.length;
  // IA-03: durum + tur + sıradaki adım (kim) tek modelden; önceki turun ürünleri ayrı, soluk alt satırda.
  const sira = siradakiAdim(g);
  const tur = turNo(g);
  const onceki = oncekiTurMetni(g.onceki_tur);
  return (
    <tr>
      <td className="mono" data-etiket="Anahtar">
        {g.jira_key ?? (
          <Cip ton="notr" title="Serbest metin gereksinim">
            Serbest metin
          </Cip>
        )}
      </td>
      <td className="sutun-metin yigin-baslik" data-etiket="Başlık">
        <Link to={`/gereksinimler/${encodeURIComponent(g.id)}`} className="satir-baglanti">
          {g.baslik}
        </Link>
        {g.ac_missing && <span className="soluk"> · kabul kriteri yok</span>}
      </td>
      <td className="sutun-durum" data-etiket="Durum">
        <Cip ton={d.ton}>{d.etiket}</Cip>
        {g.guard && guardSanalDurum(g.guard) && (
          <div>
            <GuardRozeti guard={g.guard} />
          </div>
        )}
        {tur > 1 && (
          <span className="soluk kucuk" data-testid="gereksinim-tur" title="Akış turu: içerik değişip PO teyidi yenilendikçe artar">
            {" "}
            · Tur {tur}
          </span>
        )}
        {g.otomatik_akis && (
          <div>
            <OtomatikAkisRozeti akis={g.otomatik_akis} />
          </div>
        )}
      </td>
      <td className="sutun-metin gereksinim-siradaki" data-etiket="Sıradaki" data-testid="gereksinim-siradaki">
        {g.durum === "done" ? (
          // `done`: gereksinim makinesi bitti; sonraki adımlar (kod, CI, triage) kanıtlardan okunur.
          <span>{akisTamam ? "Akış tamam" : adimAdi(adim, g.kaynak)}</span>
        ) : (
          <span>{siradakiMetni(sira)}</span>
        )}{" "}
        <span className="soluk kucuk mono" title={`Akış adımı ${Math.min(g.durum === "done" ? adim : sira.adim_no, AKIS_ADIMLARI.length)}/${AKIS_ADIMLARI.length}`}>
          ({Math.min(g.durum === "done" ? adim : sira.adim_no, AKIS_ADIMLARI.length)}/{AKIS_ADIMLARI.length})
        </span>
      </td>
      <td className={g.po.durum === "not_requested" ? "bos-yigin" : undefined} data-etiket="PO">{PO_ETIKET[g.po.durum]}</td>
      <td className={g.sayaclar.bulgu_acik ? "sayi" : "sayi bos-yigin"} data-etiket="Açık bulgu">
        {!g.sayaclar.bulgu_acik ? (
          "—"
        ) : g.durum === "findings_open" || g.durum === "in_review" ? (
          g.sayaclar.bulgu_acik
        ) : (
          <span className="soluk" title="Gereksinim bulgu kararı beklemiyor; kalan uyarılar bilgi amaçlıdır">
            {g.sayaclar.bulgu_acik} uyarı
          </span>
        )}
      </td>
      <td className={g.sayaclar.case_toplam || onceki ? "sayi" : "sayi bos-yigin"} data-etiket="Case (onaylı)">
        {g.sayaclar.case_toplam ? `${g.sayaclar.case_onayli}/${g.sayaclar.case_toplam}` : "—"}
        {onceki && (
          <div className="soluk kucuk" data-testid="gereksinim-onceki-tur">
            {onceki}
          </div>
        )}
      </td>
      <td className="sutun-tarih sutun-ikincil" data-etiket="Çekim">{tarih(g.cekim_zamani)}</td>
    </tr>
  );
}

function SerbestMetinFormu({ kapat }: { kapat: () => void }) {
  const [baslik, setBaslik] = useState("");
  const [aciklama, setAciklama] = useState("");
  const [acler, setAcler] = useState<string[]>([""]);
  const [dogrulama, setDogrulama] = useState<string | null>(null);
  const islem = useIslem();
  const git = useNavigate();
  const bildir = useBildirim();

  async function gonder(e: FormEvent) {
    e.preventDefault();
    if (baslik.trim().length < 3) return setDogrulama("Başlık en az 3 karakter olmalı.");
    if (!aciklama.trim()) return setDogrulama("Açıklama zorunlu.");
    setDogrulama(null);
    const g = await islem.calistir(() =>
      api.serbestMetin({ baslik: baslik.trim(), aciklama: aciklama.trim(), ac: acler.map((a) => a.trim()).filter(Boolean) }),
    );
    if (g) {
      bildir("Serbest metin gereksinim oluşturuldu.");
      kapat();
      git(`/gereksinimler/${encodeURIComponent(g.id)}`);
    }
  }

  return (
    <Kart baslik="Serbest metin gereksinim" id="serbest-metin">
      <p className="soluk">
        Jira dışı gereksinimler için. PO teyidi bu yolda portalda (PO rolüyle) verilir; sonrası aynı akış.
      </p>
      <div className="satir-ogeler">
        <IslemDugmesi
          izin="requirement.import"
          tur="ikincil"
          kucuk
          onClick={() => {
            setBaslik(ORNEK_SERBEST_GEREKSINIM.baslik);
            setAciklama(ORNEK_SERBEST_GEREKSINIM.aciklama);
            setAcler([...ORNEK_SERBEST_GEREKSINIM.ac]);
            setDogrulama(null);
          }}
        >
          Örnek gereksinimi doldur
        </IslemDugmesi>
        <span className="soluk kucuk">
          Demo metni kayıtlı (REPLAY) çıktıyla birebir eşleşir. Metni değiştirirseniz AI adımları dürüstçe REPLAY-MISS olarak
          işaretlenir.
        </span>
      </div>
      <form onSubmit={gonder} className="form" noValidate>
        <div className="alan">
          <label htmlFor="ft-baslik">Başlık</label>
          <input id="ft-baslik" value={baslik} maxLength={200} onChange={(e) => setBaslik(e.target.value)} required />
        </div>
        <div className="alan">
          <label htmlFor="ft-aciklama">Açıklama</label>
          <textarea id="ft-aciklama" rows={3} value={aciklama} onChange={(e) => setAciklama(e.target.value)} required />
        </div>
        <fieldset className="alan">
          <legend>Kabul kriterleri</legend>
          {acler.map((ac, i) => (
            <div key={i} className="ac-satir">
              <label htmlFor={`ft-ac-${i}`} className="mono ac-etiket">
                AC{i + 1}
              </label>
              <input
                id={`ft-ac-${i}`}
                value={ac}
                onChange={(e) => setAcler((l) => l.map((x, j) => (j === i ? e.target.value : x)))}
              />
              <button
                type="button"
                className="dugme dugme-hayalet dugme-kucuk"
                aria-label={`AC${i + 1} kaldır`}
                onClick={() => setAcler((l) => (l.length > 1 ? l.filter((_, j) => j !== i) : [""]))}
              >
                Kaldır
              </button>
            </div>
          ))}
          <button type="button" className="dugme dugme-ikincil dugme-kucuk" onClick={() => setAcler((l) => [...l, ""])}>
            Kabul kriteri ekle
          </button>
          <p className="soluk kucuk">Kabul kriteri girilmezse gereksinim "AC eksik" olarak işaretlenir ve case üretimine gönderilmez.</p>
        </fieldset>
        {(dogrulama || islem.hata) && (
          <AlanHatasi asistan={dogrulama ? null : { hata: islem.hata, kaynak: islem.hataNesnesi }}>{dogrulama ?? islem.hata}</AlanHatasi>
        )}
        <div className="eylemler">
          <IslemDugmesi izin="requirement.import" type="submit" calisiyor={islem.calisiyor}>
            Gereksinimi oluştur
          </IslemDugmesi>
          <button type="button" className="dugme dugme-hayalet" onClick={kapat}>
            Vazgeç
          </button>
        </div>
      </form>
    </Kart>
  );
}
