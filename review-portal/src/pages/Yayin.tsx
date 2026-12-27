import { BaskaProjedeKayit } from "../components/BaskaProjedeKayit";
import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../api/client";
import { useOlay } from "../api/events";
import type { XrayBaglanti, YayinOnizlemeKalemi, YayinSonucu } from "../api/types";
import { jiraKayitAdresi, yayinSonucuUyarla } from "../api/uyum";
import { useIzin } from "../auth";
import { useBildirim } from "../components/Bildirim";
import { DenetimOzeti } from "../components/KalitePanelleri";
import { useXrayBaglanti, xrayHataBasligi, XrayBaglantiHatasi } from "../components/XrayBaglanti";
import { Baglanti, BosDurum, Cip, HataKutusu, IslemDugmesi, Kart, Kirinti, SayfaBasligi, Uyari, Yukleniyor } from "../components/ui";
import { Kimlik, TabloSarici } from "../components/tasarim";
import { useGeciktirilmis, useGuvenlikYoklamasi, useIslem, useVeri } from "../hooks";
import { durumKodunuCevir, type Ton } from "../lib/etiketler";
import { hataMetniniAyikla, yayinlanamazOnekiz } from "../lib/kalite";
import { tarih } from "../lib/format";

const ISLEM: Record<YayinOnizlemeKalemi["islem"], { etiket: string; ton: Ton }> = {
  create: { etiket: "Oluşturulacak", ton: "basari" },
  skip_existing: { etiket: "Zaten yayında", ton: "notr" },
  blocked_hash_mismatch: { etiket: "Yayınlanamaz: onaydan sonra değişmiş", ton: "hata" },
  blocked_not_approved: { etiket: "Yayınlanamaz: onaylı değil", ton: "uyari" },
  blocked_no_story: { etiket: "Yayınlanamaz: Jira story'si yok", ton: "uyari" },
  blocked_requirement_changed: { etiket: "Yayınlanamaz: story değişti, PO onayı yenilenmeli", ton: "hata" },
  blocked_not_ready: { etiket: "Yayınlanamaz: hazır değil", ton: "uyari" },
  blocked_gate: { etiket: "Yayınlanamaz: Agent Probe denetimi", ton: "uyari" },
};

/** Core neden metni göndermediyse gösterilen açıklama (011 §4.7: yalnız hazır case yayınlanır). */
const HAZIR_DEGIL_NEDENI =
  "Case hazır değil (varsayıma bağlı ya da soru bekliyor). Case review ekranında \"Düzelt\" ile hazır yapın ya da reddedin.";

const HEDEF = { jira: "Jira (Test issue)", xray: "Xray Cloud" } as const;

/** Yayın sonucunun özeti: oluşturulan / zaten var / başarısız; ikisi birden varsa kısmi başarı. */
export function yayinOzeti(s: YayinSonucu) {
  const olusan = s.sonuclar.filter((x) => x.durum === "created").length;
  const vardi = s.sonuclar.filter((x) => x.durum === "exists").length;
  const basarisiz = s.sonuclar.filter((x) => x.durum === "failed").length;
  return { olusan, vardi, basarisiz, kismi: basarisiz > 0 && olusan + vardi > 0 };
}

/** Yayın Test Uzmanı rolüne açıktır (`case.publish`); önizleme `publish.preview` rollerine salt okunur. */
export const YAYIN_ROLU_GEREKLI = "Yayın Test Uzmanı rolü gerektirir";
/** Önizlemeyi görebilen roller (`publish.preview`; core `GET /publish/preview` → 403). */
export const ONIZLEME_YETKISI_YOK = "Yayın önizleme bu rolde görünmez";

/**
 * Yayın ekranı. Rota koruması (App.tsx `Korumali`, `publish.preview`) yetkisiz rolde standart
 * "Erişim yok" ekranını çizer; bu bileşen yalnız izinli oturumda çizilir.
 */
export function Yayin() {
  return <YayinEkrani />;
}

function YayinEkrani() {
  const { id = "" } = useParams();
  const onizleme = useVeri(() => api.yayinOnizleme(id), [id]);
  const gereksinim = useVeri(() => api.gereksinim(id), [id]);
  // Kapsam denetimi (core case-metrics `kapsanmayan_ac`): yayında test edilmeyen AC kalmasın.
  const metrik = useVeri(() => api.caseMetrikleri(id).catch(() => null), [id]);
  // Denetim kapısı (011 K3): güncel setin kararı; uç yoksa (eski core) özet gösterilmez.
  const denetim = useVeri(() => api.caseDenetim(id).catch(() => null), [id]);
  const [secili, setSecili] = useState<Set<string>>(new Set());
  const [sonuc, setSonucDurumu] = useState<YayinSonucu | null>(null);
  /** B33: yerel (bu oturumda alınan) sonucun zamanı; kalıcı sonucta `son_yayin.bitis` kullanılır. */
  const [sonucZamani, setSonucZamani] = useState<string | null>(null);
  const setSonuc = (s: YayinSonucu | null) => {
    setSonucDurumu(s);
    setSonucZamani(s ? new Date().toISOString() : null);
  };
  /** POST /publish arka plan işi döndürdüyse: sonuç `publish.*` olaylarıyla gelir. */
  const [bekleyenIs, setBekleyenIs] = useState<string | null>(null);
  const islem = useIslem();
  const bildir = useBildirim();
  const yayinYetkili = useIzin("case.publish");
  const sessiz = useGeciktirilmis(() => {
    void onizleme.yenile(true);
    void metrik.yenile(true);
    void denetim.yenile(true);
  });
  const bekleyenIsRef = useRef<string | null>(null);
  bekleyenIsRef.current = bekleyenIs;
  // Yayın işinin bitişi: core `publish.completed` (`{job_id, requirement_id, hedef, sonuclar}`) yayımlar;
  // portal konusu `publish.updated`dır (olayKonulari: `publish.*` → publish.updated). `publish.failed`
  // case başına, iş sürerken gelir; işin sonu değildir.
  useOlay(
    (o) => {
      if (typeof o.data.requirement_id === "string" && o.data.requirement_id !== id) return;
      sessiz();
      if (!/^publish\.(completed|done)$/.test(o.type)) return;
      const is_ = typeof o.data.job_id === "string" ? o.data.job_id : null;
      const b = bekleyenIsRef.current;
      if (b === null || (is_ !== null && is_ !== b)) return;
      // 202 yolunda sonuç kartı olayın sonuçlarıyla dolar; kırpılmış yükte önizlemenin `son_yayin`ından gelir.
      const s = yayinSonucuUyarla(o.data);
      if (s.sonuclar.length > 0 || s.toplu_hata) setSonuc(s);
      setBekleyenIs(null);
    },
    ["publish.updated", "case.updated", "case.audit"],
  );
  // Son yayın işi (core önizleme `son_yayin`): yenilemeye ve kaçan olaya dayanıklı tek kaynak.
  const sonYayin = onizleme.veri?.son_yayin ?? null;
  const sonYayinSuruyor = sonYayin !== null && ["queued", "retry", "running"].includes(sonYayin.durum);
  const suren = bekleyenIs ?? (sonYayinSuruyor ? sonYayin.job_id : null);
  useEffect(() => {
    // Yerel bekleyiş, önizleme aynı işin bittiğini gösterince biter (olay gelmemiş olsa da).
    if (bekleyenIs !== null && sonYayin?.job_id === bekleyenIs && !sonYayinSuruyor) setBekleyenIs(null);
  }, [bekleyenIs, sonYayin, sonYayinSuruyor]);
  // Olay kaçarsa iş sürerken önizleme seyrek yoklanır.
  useGuvenlikYoklamasi(suren !== null, sessiz);
  const gosterilenSonuc: YayinSonucu | null =
    sonuc ??
    (sonYayin && sonYayin.durum === "done" && (sonYayin.sonuclar.length > 0 || sonYayin.toplu_hata)
      ? { hedef: sonYayin.hedef ?? onizleme.veri?.hedef ?? "jira", sonuclar: sonYayin.sonuclar, toplu_hata: sonYayin.toplu_hata ?? null }
      : null);
  const sonYayinHatasi = !sonuc && sonYayin && (sonYayin.durum === "failed" || sonYayin.durum === "cancelled") ? sonYayin : null;
  // B33: sonuç kartında denemenin tarihi (ön kontrol başarısızken de "Son deneme: …" görünür).
  const sonucTarihi = sonuc ? sonucZamani : (sonYayin?.bitis ?? null);

  const kalemler = onizleme.veri?.kalemler ?? [];
  const olusturulabilir = kalemler.filter((k) => k.islem === "create");

  useEffect(() => {
    setSecili(new Set(olusturulabilir.map((k) => k.case_id)));
  }, [onizleme.veri]);

  const degistir = (cid: string) =>
    setSecili((s) => {
      const y = new Set(s);
      if (y.has(cid)) y.delete(cid);
      else y.add(cid);
      return y;
    });

  async function yayinla() {
    const s = await islem.calistir(() => api.yayinla([...secili]));
    if (!s) return;
    if (s.toplu_hata) {
      // B16: kimlik doğrulama (Xray lisansı vb.) yayını durdurdu: case başına satır yok, tek hata.
      setSonuc(s);
      bildir(`Yayın yapılamadı: ${s.toplu_hata.mesaj}`, "hata");
    } else if (s.sonuclar.length === 0 && s.job_id) {
      setSonuc(null);
      setBekleyenIs(s.job_id);
      bildir("Yayın başlatıldı; sonuçlar geldikçe tablo güncellenir.");
    } else {
      setSonuc(s);
      const oz = yayinOzeti(s);
      bildir(
        oz.basarisiz
          ? `${oz.olusan} test yayınlandı, ${oz.basarisiz} başarısız.`
          : `${oz.olusan} test ${HEDEF[s.hedef]} hedefine yayınlandı.`,
        oz.basarisiz ? "hata" : undefined,
      );
    }
    void onizleme.yenile(true);
  }

  const o = onizleme.veri;
  // B16: Xray hedefinde bağlantı ön kontrolü; başarısızsa yayın düğmesi yerine tek hata.
  const xray = useXrayBaglanti(o?.hedef === "xray", o?.baglanti);
  const xrayBasarisiz = o?.hedef === "xray" && xray.baglanti && !xray.baglanti.ok ? xray.baglanti : null;
  // N7: sınıflanamayan (beklenmeyen) kontrol hatası yayını gizlemez; açık uyarıyla gösterilir.
  const xrayEngeli = xrayBasarisiz && xrayBasarisiz.sinif !== "bilinmeyen" ? xrayBasarisiz : null;
  const xrayBelirsiz = xrayBasarisiz && xrayBasarisiz.sinif === "bilinmeyen" ? xrayBasarisiz : null;
  const xrayDenetleniyor = o?.hedef === "xray" && !xray.baglanti && xray.calisiyor;
  const kapsanmayan = metrik.veri?.kapsanmayan_ac ?? [];
  // B31 (tur 3): kalıcı son yayın sonucu başarısız satır taşıyorsa ve ondan SONRA bağlantı ön kontrolü başarılıysa
  // (ör. 26 Ara'daki "7 başarısız" Xray lisansı yüzündendi, lisans yenilendi) sonuç eski denemedir: katlı gösterilir.
  const eskiDenemeZamani =
    !sonuc && gosterilenSonuc && sonYayin?.bitis && (gosterilenSonuc.toplu_hata || yayinOzeti(gosterilenSonuc).basarisiz > 0)
      ? eskiDenemeMi(sonYayin.bitis, xray.baglanti ?? o?.baglanti ?? null)
        ? sonYayin.bitis
        : null
      : null;
  const adres = (anahtar: string | null, url?: string | null) =>
    jiraKayitAdresi(anahtar, { url, browseKoku: o?.jira_browse_url, storyAdresi: gereksinim.veri?.jira_url });

  return (
    <>
      <SayfaBasligi
        ust={
          <Kirinti
            ogeler={[
              { ad: "Gereksinimler", to: "/gereksinimler" },
              { ad: gereksinim.veri?.jira_key ?? gereksinim.veri?.baslik ?? "Gereksinim", to: `/gereksinimler/${encodeURIComponent(id)}` },
              { ad: "Case review", to: `/gereksinimler/${encodeURIComponent(id)}/caseler` },
              { ad: "Yayın önizleme" },
            ]}
          />
        }
        sekme={`${gereksinim.veri?.jira_key ? `${gereksinim.veri.jira_key} ` : ""}Yayın önizleme`}
        baslik="Yayın önizleme"
        aciklama="Önizleme: bu ekranda hiçbir kayıt oluşturulmaz. Yalnızca onaylı ve onaydan sonra değişmemiş case'ler yayınlanır; yayın tekrarlansa da aynı içerik ikinci kez oluşturulmaz."
      />
      {!yayinYetkili && (
        <Uyari ton="bilgi" baslik="Salt okunur önizleme">
          {YAYIN_ROLU_GEREKLI}: bu ekranda yayınlanacak kayıtları görebilirsiniz, yayını Test Uzmanı başlatır.
        </Uyari>
      )}
      {onizleme.yukleniyor && !o ? (
        <Yukleniyor />
      ) : onizleme.hata && !o && onizleme.hataKodu === 403 ? (
        <Uyari ton="bilgi" baslik={ONIZLEME_YETKISI_YOK}>
          {onizleme.hata}
        </Uyari>
      ) : onizleme.hata && !o ? (
        <BaskaProjedeKayit tur="requirement" id={id} hata={onizleme.hataNesnesi} ad="Gereksinim" liste={["/gereksinimler", "Gereksinimler"]} yedek={<HataKutusu hata={onizleme.hata} kaynak={onizleme.hataNesnesi} yenile={() => void onizleme.yenile()} />} />
      ) : o ? (
        <>
          <DenetimOzeti gorunum={denetim.veri} reviewYolu={`/gereksinimler/${encodeURIComponent(id)}/caseler`} />
          <Kart
            baslik="Hedef"
            eylemler={
              xrayEngeli ? undefined : (
                <IslemDugmesi
                  izin="case.publish"
                  disabled={secili.size === 0 || suren !== null || xrayDenetleniyor}
                  calisiyor={islem.calisiyor || suren !== null}
                  title={xrayDenetleniyor ? "Xray bağlantısı denetleniyor…" : undefined}
                  onClick={yayinla}
                >
                  Seçilenleri yayınla ({secili.size})
                </IslemDugmesi>
              )
            }
          >
            <p data-testid="yayin-hedefi">
              <strong>{HEDEF[o.hedef]}</strong> · proje <span className="mono">{o.proje || "—"}</span>
              {o.jira_browse_url && (
                <>
                  {" "}
                  · <span className="mono kucuk">{o.jira_browse_url}</span>
                </>
              )}
              <span className="soluk"> · hedef sunucu yönetici ayarından gelir</span>
            </p>
            {xrayEngeli && <XrayBaglantiHatasi baglanti={xrayEngeli} calisiyor={xray.calisiyor} yeniden={() => void xray.kontrolEt(true)} />}
            {xrayBelirsiz && (
              <div data-testid="xray-baglanti-belirsiz">
                <Uyari ton="uyari" baslik={xrayHataBasligi(xrayBelirsiz.sinif)}>
                  {xrayBelirsiz.mesaj}
                </Uyari>
              </div>
            )}
            {o.uyarilar.map((u) => (
              <Uyari key={u}>{durumKodunuCevir(u)}</Uyari>
            ))}
            {kapsanmayan.length > 0 && (
              <div data-testid="yayin-kapsam-uyarisi">
                <Uyari baslik="Kapsanmayan kabul kriteri">
                  Hiçbir güncel case şu kabul kriterlerine atıf yapmıyor: <strong className="mono">{kapsanmayan.join(", ")}</strong>.
                  Yayınlanırsa bu kriterler test edilmemiş kalır. Case review ekranında kapsamı tamamlayın ya da bilinçli olarak devam
                  edin.
                </Uyari>
              </div>
            )}
            {suren && (
              <p role="status" className="soluk">
                Yayın işi sürüyor (<span className="mono">{suren}</span>)…
              </p>
            )}
            {sonYayinHatasi && (
              <HataKutusu
                hata={`Son yayın işi tamamlanamadı${sonYayinHatasi.bitis ? ` (son deneme: ${tarih(sonYayinHatasi.bitis)})` : ""}${sonYayinHatasi.hata ? `: ${sonYayinHatasi.hata}` : "."}`}
              />
            )}
            {islem.hata && <HataKutusu hata={islem.hata} kaynak={islem.hataNesnesi} />}
          </Kart>

          {gosterilenSonuc && <YayinSonucKarti sonuc={gosterilenSonuc} adres={adres} eskiDenemeZamani={eskiDenemeZamani} zaman={sonucTarihi} />}

          <Kart baslik="Oluşturulacak kayıtlar">
            {kalemler.length === 0 ? (
              <BosDurum baslik="Yayınlanacak case yok." />
            ) : (
              <TabloSarici etiket="Oluşturulacak kayıtlar tablosu">
                  <thead>
                    <tr>
                      {/* ET-04: seçim kutusu özetin etiketidir (satır başına tek denetim; 390'da 44 px dokunma alanı). */}
                      <th scope="col">Özet</th>
                      <th scope="col">Tür · bağlantı</th>
                      <th scope="col">Etiketler</th>
                      <th scope="col" className="sayi">
                        Adım
                      </th>
                      <th scope="col">İşlem</th>
                    </tr>
                  </thead>
                  <tbody>
                    {kalemler.map((k) => {
                      const i = ISLEM[k.islem];
                      return (
                        <tr key={k.case_id}>
                          <td className="sutun-metin yigin-baslik" data-etiket="Özet">
                            <label className="yayin-secim">
                              <input
                                type="checkbox"
                                aria-label={`${k.title} yayınla`}
                                checked={secili.has(k.case_id)}
                                disabled={k.islem !== "create"}
                                onChange={() => degistir(k.case_id)}
                              />
                              <span>{k.summary}</span>
                            </label>
                          </td>
                          <td className="kucuk" data-etiket="Tür · bağlantı">
                            {k.issue_type}
                            {k.link.story_key && (
                              <div className="soluk">
                                {k.link.type} <span className="mono">{k.link.story_key}</span>
                              </div>
                            )}
                          </td>
                          <td data-etiket="Etiketler">
                            {k.labels.length === 0 ? (
                              "—"
                            ) : (
                              <ul className="cip-listesi" aria-label="Etiketler">
                                {k.labels.map((e) => (
                                  <li key={e}>
                                    <Cip bicim="etiket" boyut="kucuk" className="mono">
                                      {/* Uzun (uuid'li) etiket kısaltılır; tam değer ipucunda (DZ-05). */}
                                      {e.length > 24 ? <Kimlik deger={e} tur="uuid" kisaltUzunluk={16} /> : e}
                                    </Cip>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </td>
                          <td className="sutun-sayi" data-etiket="Adım">{k.adim_sayisi}</td>
                          <td data-etiket="İşlem">
                            <Cip ton={i.ton}>{i.etiket}</Cip>
                            {(k.neden || k.islem === "blocked_not_ready") && (
                              <span className="yayin-neden soluk kucuk" data-testid="yayin-engel-nedeni">
                                {/* Çip "Yayınlanamaz: …" der; core nedeni aynı önekle gelirse ikinci kez yazılmaz. */}
                                {k.neden ? durumKodunuCevir(hataMetniniAyikla(yayinlanamazOnekiz(k.neden))) : HAZIR_DEGIL_NEDENI}
                              </span>
                            )}
                            {k.external_key && (
                              <>
                                {" "}
                                <Baglanti href={adres(k.external_key)}>
                                  <span className="mono">{k.external_key}</span>
                                </Baglanti>
                              </>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
              </TabloSarici>
            )}
          </Kart>
        </>
      ) : null}
    </>
  );
}

/** B31: başarısız son yayın, ondan sonraki başarılı bağlantı ön kontrolüyle eskimiş mi (zamanlar ISO). */
export function eskiDenemeMi(bitis: string, baglanti: XrayBaglanti | null): boolean {
  if (!baglanti?.ok || !baglanti.zaman) return false;
  const b = Date.parse(bitis);
  const k = Date.parse(baglanti.zaman);
  return !Number.isNaN(b) && !Number.isNaN(k) && k > b;
}

function YayinSonucKarti({
  sonuc,
  adres,
  eskiDenemeZamani,
  zaman,
}: {
  sonuc: YayinSonucu;
  adres: (anahtar: string | null, url?: string | null) => string | null;
  /** B31: doluysa sonuç eski (sonraki ön kontrol başarılı) bir denemedir; katlı "eski sonuç" olarak çizilir. */
  eskiDenemeZamani?: string | null;
  /** B33: sonucun (denemenin) zamanı (ISO); yoksa satır çizilmez. */
  zaman?: string | null;
}) {
  const oz = yayinOzeti(sonuc);
  const sonDeneme = zaman ? (
    <p className="kucuk soluk" data-testid="yayin-son-deneme">
      Son deneme: {tarih(zaman)}
    </p>
  ) : null;
  if (eskiDenemeZamani) {
    const ozet = sonuc.toplu_hata ? "yayın yapılamadı" : `${oz.olusan} oluşturuldu, ${oz.vardi} zaten vardı, ${oz.basarisiz} başarısız`;
    return (
      <Kart baslik="Önceki yayın denemesi">
        <details data-testid="yayin-eski-sonuc">
          <summary>
            Eski sonuç ({tarih(eskiDenemeZamani)}): {ozet}
          </summary>
          <p className="kucuk soluk">Bu denemeden sonra bağlantı ön kontrolü başarılı oldu; başarısız case'ler yeniden yayınlanabilir.</p>
          {sonuc.toplu_hata && <p className="kucuk">{sonuc.toplu_hata.mesaj}</p>}
          {sonuc.sonuclar.length > 0 && <SonucListesi sonuc={sonuc} adres={adres} />}
        </details>
      </Kart>
    );
  }
  if (sonuc.toplu_hata) {
    return (
      <Kart baslik="Yayın sonucu">
        <div data-testid="yayin-toplu-hata">
          <Uyari
            ton="hata"
            baslik={`${sonuc.sonuclar.length ? "Yayın yarıda kaldı" : "Yayın yapılamadı"}: ${xrayHataBasligi(sonuc.toplu_hata.sinif)}`}
          >
            {sonuc.toplu_hata.mesaj}{" "}
            {/* N3: hatayı alan case ve öncekiler aşağıda; mesaj kalanların yayınlanmadığını söyler. */}
            {sonuc.sonuclar.length ? "Denenen case'lerin sonucu aşağıda" : "Hiçbir case yayınlanmadı"}; sorun giderilince yeniden
            yayınlayın.
          </Uyari>
        </div>
        {sonDeneme}
        {sonuc.sonuclar.length > 0 && <SonucListesi sonuc={sonuc} adres={adres} />}
      </Kart>
    );
  }
  return (
    <Kart baslik="Yayın sonucu">
      {sonDeneme}
      <p className="satir-ogeler" data-testid="yayin-ozeti">
        <Cip ton="basari">{oz.olusan} oluşturuldu</Cip>
        <Cip ton="notr">{oz.vardi} zaten vardı</Cip>
        <Cip ton={oz.basarisiz ? "hata" : "notr"}>{oz.basarisiz} başarısız</Cip>
        <span className="soluk">{HEDEF[sonuc.hedef]}</span>
      </p>
      {oz.kismi && (
        <Uyari baslik="Kısmi başarı">
          Bazı case'ler yayınlandı, bazıları yayınlanamadı. Yayınlananlar yeniden denemede tekrar oluşturulmaz; başarısızları
          düzeltip yeniden yayınlayabilirsiniz.
        </Uyari>
      )}
      <SonucListesi sonuc={sonuc} adres={adres} />
    </Kart>
  );
}

function SonucListesi({
  sonuc,
  adres,
}: {
  sonuc: YayinSonucu;
  adres: (anahtar: string | null, url?: string | null) => string | null;
}) {
  return (
      <ul className="duz-liste">
        {sonuc.sonuclar.map((s) => (
          <li key={s.case_id}>
            <Cip ton={s.durum === "created" ? "basari" : s.durum === "exists" ? "notr" : "hata"}>
              {s.durum === "created" ? "Oluşturuldu" : s.durum === "exists" ? "Zaten vardı" : "Başarısız"}
            </Cip>{" "}
            {s.external_key ? (
              <Baglanti href={adres(s.external_key, s.url)}>
                <span className="mono">{s.external_key}</span>
              </Baglanti>
            ) : (
              <span className="mono">{s.case_id}</span>
            )}
            {s.hata && <span className="soluk"> · {s.hata}</span>}
          </li>
        ))}
      </ul>
  );
}
