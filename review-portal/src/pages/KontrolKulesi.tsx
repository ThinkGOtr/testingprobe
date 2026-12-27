import { type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useOlay } from "../api/events";
import type { KontrolKulesi as Kule, KpiAnahtari } from "../api/types";
import { HedefOlcer, OranSutunlari } from "../components/Grafikler";
import { BosDurum, Cip, HataKutusu, Ilerleme, Kart, Metrik, Olculmedi, SayfaBasligi, Uyari, Yukleniyor, IzinliLink } from "../components/ui";
import { useGeciktirilmis, useVeri } from "../hooks";
import { useDemoModu, useIzin, useIzinler, usePlatformlar } from "../auth";
import { kazancOzeti, type KazancOzeti } from "../api/uyumFaz5";
import { BAZ_KAYNAGI } from "../components/BazDegerKarti";
import { dolar, sure, tarih, yuzde } from "../lib/format";
import { KosuTablosu } from "./Kosular";
import { OnerilerOlcumKarti } from "../components/asistan/OnerilerOlcumKarti";
import { tumuReplayMi } from "../lib/aiMaliyet";
import { KaynakIpucu } from "../components/KaynakIpucu";
import { CaseKalitesiBolumu } from "../components/CaseKalitesi";
import { PlatformSuzgeci } from "../components/Platform";
import type { Script } from "../api/types";
import { PLATFORMLAR, PLATFORM_ETIKETI, platformaGoreSuz, platformSecimiOku, type Platform, type PlatformSecimi } from "../lib/platform";
import { BeklentiDogruluguKarosu, CEKIRDEK_BILDIRMIYOR, HataYakalamaKarosu, OnayliUyumsuzKarti } from "../components/kule/KaliteKpilari";
import { izinVar } from "../lib/yetki";
import { OrtamSuzgeci, suzgecOrtamlari, useOrtamlar } from "../components/Ortam";
import { ortamMetni } from "../lib/ortam";
import { TabloSarici } from "../components/tasarim";
import { testAdiGoster } from "../lib/etiketler";
import { acikDefectMi } from "../lib/kodDikkat";
import { Sekmeler, useSekmeSecimi, type DetaySekmesi } from "../components/DetaySayfasi";

/** IA-19: Kule bölüm sekmeleri (`?bolum=`); eski çapalar ilgili sekmeyi açar. */
export const KULE_BOLUMLERI = [
  { id: "ozet", capalar: ["gecme-orani", "karne", "son-kosular", "platform-dagilimi"] },
  { id: "hatalar", capalar: ["flaky"] },
  { id: "kalite", capalar: ["case-kalitesi", "erisilebilirlik"] },
  { id: "hiz-maliyet", capalar: ["ai-katkisi", "hazirlik", "oneriler"] },
] as const;

/** Platform başına üretilen test sayıları (Kule "Platform dağılımı"; kapatılan kayıtlar sayılmaz). */
export function platformDagilimi(scriptler: Script[]): { platform: Platform; toplam: number; pr_acik: number; birlesti: number; defect: number }[] {
  return PLATFORMLAR.map((platform) => {
    const ps = scriptler.filter((s) => (s.platform === undefined ? "web" : s.platform) === platform && s.durum !== "closed");
    return {
      platform,
      toplam: ps.length,
      pr_acik: ps.filter((s) => s.pr?.durum === "open").length,
      birlesti: ps.filter((s) => s.pr?.durum === "merged" || s.durum === "merged").length,
      // Tur 3: yalnız açık (triage kararı bekleyen) defect adayları; "Açık defect adayı" kutusuyla aynı kural.
      defect: ps.filter(acikDefectMi).length,
    };
  });
}

function PlatformDagilimiKarti({ scriptler, secim, acik }: { scriptler: Script[] | null; secim: PlatformSecimi; acik: readonly Platform[] }) {
  if (!scriptler) return null;
  // Projede kapalı platformun satırı yalnız kayıtlı testi varsa çizilir (mevcut veri gizlenmez).
  const satirlar = platformDagilimi(scriptler).filter((r) => (secim === "tumu" || r.platform === secim) && (acik.includes(r.platform) || r.toplam > 0));
  return (
    <Kart baslik="Üretilen testler (platform bazında)">
      {/* Matris (platform × sayı): dar ekranda kendi içinde kayar, ilk sütun yapışkan. */}
      <TabloSarici etiket="Platform dağılımı tablosu" darEkran="kaydir" yogunluk="sik">
          <thead>
            <tr>
              <th scope="col">Platform</th>
              <th scope="col" className="sayi">
                Üretilen test
              </th>
              <th scope="col" className="sayi">
                PR açık
              </th>
              <th scope="col" className="sayi">
                Birleşti
              </th>
              <th scope="col" className="sayi">
                Açık defect adayı
              </th>
            </tr>
          </thead>
          <tbody>
            {satirlar.map((r) => (
              <tr key={r.platform} data-testid={`platform-dagilimi-${r.platform}`}>
                <td data-etiket="Platform">{PLATFORM_ETIKETI[r.platform]}</td>
                <td className="sayi" data-etiket="Üretilen test">{r.toplam}</td>
                <td className="sayi" data-etiket="PR açık">{r.pr_acik}</td>
                <td className="sayi" data-etiket="Birleşti">{r.birlesti}</td>
                <td className="sayi" data-etiket="Açık defect adayı">{r.defect}</td>
              </tr>
            ))}
          </tbody>
      </TabloSarici>
      <p className="kucuk soluk">Kaynak: üretilen testler (script tablosu, platform alanı); kapatılan kayıtlar sayılmaz.</p>
    </Kart>
  );
}

function KpiBaslik({ ad, k, anahtar }: { ad: string; k: Kule; anahtar: KpiAnahtari }): ReactNode {
  return (
    <span className="kpi-baslik">
      {ad} <KaynakIpucu kaynak={k.kaynaklar[anahtar]} />
    </span>
  );
}

/** UX IA-19: KPI şeridinde değeri olmayan ölçü (kutu yerine tek bilgi satırında toplanır). */
export type OlculmeyenKpi = { ad: string; neden: string; kaynak?: string };

/** Projede henüz hiç veri yok mu (story, koşu, hazırlık satırı yok): Kule tek bir "ilk adım" kartı gösterir. */
export function kuleBosMu(k: Pick<Kule, "karne" | "son_kosular" | "hazirlik" | "gecme_orani">): boolean {
  return k.karne.length === 0 && k.son_kosular.length === 0 && k.hazirlik.length === 0 && (k.gecme_orani.toplam ?? 0) === 0;
}

/** Ölçülmeyenler satırı ("Ölçülmeyenler (4): Geçme oranı, …") ve açılırda her birinin nedeni. */
function OlculmeyenlerSatiri({ liste }: { liste: OlculmeyenKpi[] }) {
  if (liste.length === 0) return null;
  return (
    <details className="olculmeyenler kucuk" data-testid="kule-olculmeyenler">
      <summary>
        Ölçülmeyenler ({liste.length}): {liste.map((o) => o.ad).join(", ")} — neden?
      </summary>
      <ul className="duz-liste">
        {liste.map((o) => (
          <li key={o.ad} data-testid={`olculmeyen-${o.ad}`}>
            <strong>{o.ad}:</strong> {o.neden} {o.kaynak && <KaynakIpucu kaynak={o.kaynak} />}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Son koşular kartında gösterilen satır sayısı (tümü Koşular ekranında). */
export const KULE_SON_KOSU = 5;

export function KontrolKulesi() {
  const [sorgu, setSorgu] = useSearchParams();
  // Ortam süzgeci sunucudadır (`GET /control-tower?ortam=<eid>`): koşu tabanlı ölçüler süzülür.
  const ortamSecimi = sorgu.get("ortam") ?? "";
  const v = useVeri(() => api.kontrolKulesi(ortamSecimi || undefined), [ortamSecimi]);
  const ortam = useOrtamlar();
  // 009: platform süzgeci (adres çubuğunda ?platform=). Platform taşıyan veriler: son koşular ve üretilen testler.
  // `GET /scripts` `code.read` ister (Geliştirici, PO, Denetçi, Görüntüleyici'de yok): izinsiz rolde istenmez.
  const kodOkur = useIzin("code.read");
  // Kule verisi (`dashboard.read`) her rolde aynı toplu sayılardır; core rol süzgeci uygulamaz. Gereksinim
  // ayrıntısını (`requirement.read`) göremeyen salt-okur rollerde (Denetçi, Görüntüleyici) bu ayrıca
  // söylenir; boş karne ise "veri yok" olarak kalır (yetkisizlikle karıştırılmaz).
  const gereksinimOkur = useIzin("requirement.read");
  const scriptler = useVeri(() => (kodOkur ? api.scriptler().catch(() => null) : Promise.resolve(null)), [kodOkur]);
  const ortamDegistir = (d: string) => {
    const y = new URLSearchParams(sorgu);
    if (d) y.set("ortam", d);
    else y.delete("ortam");
    setSorgu(y, { replace: true });
  };
  // Süzgeç projede açık platformları sunar (`/auth/me` → `ozellikler`); adresteki kapalı platform "Tümü" sayılır.
  const acikPlatformlar = usePlatformlar();
  const adrestekiSecim = platformSecimiOku(sorgu.get("platform"));
  const secim: PlatformSecimi = adrestekiSecim === "tumu" || acikPlatformlar.includes(adrestekiSecim) ? adrestekiSecim : "tumu";
  const secimDegistir = (p: PlatformSecimi) => {
    const y = new URLSearchParams(sorgu);
    if (p === "tumu") y.delete("platform");
    else y.set("platform", p);
    setSorgu(y, { replace: true });
  };
  const sessiz = useGeciktirilmis(() => {
    void v.yenile(true);
    void scriptler.yenile(true);
  }, 500);
  useOlay(sessiz, ["ci.status", "failure.classified", "case.generated", "bug.published", "script.updated"]);

  // IA-19: ekilmiş hata koşusu bir eylemdir; Kule'de yalnız Demo kontrolleri'ne bağlantı (demo kipi + yetki).
  const izinler = useIzinler();
  const demoModu = useDemoModu(izinVar(izinler, "demo.read", "demo.manage"));
  const hataKosusuYetkili = useIzin("fault_run.manage");
  const bolum = useSekmeSecimi(KULE_BOLUMLERI, { param: "bolum" });
  if (v.yukleniyor && !v.veri) return <Yukleniyor />;
  if (v.hata && !v.veri) return <HataKutusu hata={v.hata} kaynak={v.hataNesnesi} yenile={() => void v.yenile()} />;
  const k = v.veri;
  if (!k) return null;
  const ai = k.ai_katkisi;
  // Tüm AI çağrıları REPLAY'den karşılandıysa ücret ölçülmez (§4.12, K5); "Öneriler ve asistan" kartı da aynı kuralı kullanır.
  const tumuReplay = tumuReplayMi(ai);
  const toplamSure = ai.ort_ai_sure_ms !== null && ai.ort_review_sure_ms !== null ? ai.ort_ai_sure_ms + ai.ort_review_sure_ms : null;
  // Kazanç yalnızca baz değeri story için ölçülmüş satırlardan (varsayılan baz değer kazanca girmez).
  const kazanc = kazancOzeti(k.hazirlik);
  // Üstteki core uyarısıyla aynı tanım: hazırlık listesi dışındaki story'lerde de ölçülmüş baz sayılır
  // ("Manuel baz değer n story'de ölçüldü … kazanç oranı hesaplanamadı" iken kart "baz yok" demez).
  const hazirlikDisiOlcum = ai.hazirlik_disi_olcum ?? [];
  const bazOlculdu = kazanc.olculmus_baz > 0 || hazirlikDisiOlcum.length > 0;
  const kazancKapsami =
    kazanc.oran === null && hazirlikDisiOlcum.length > 0
      ? `${kazanc.kapsam} Manuel baz değer ${hazirlikDisiOlcum.length} story'de ölçüldü (${hazirlikDisiOlcum.slice(0, 5).join(", ")}) ama bu story'lerde AI ile üretilmiş case ve hazırlık süresi yok.`
      : kazanc.kapsam;
  const defectAdayi = k.karne.reduce((a, s) => a + s.acik_defect_adayi, 0);
  const sonKosular = platformaGoreSuz(k.son_kosular, secim, (x) => x.platform);
  const platformsuzKosu = secim === "tumu" ? 0 : k.son_kosular.filter((x) => !x.platform).length;
  const ortamSuzgecVar = ortam.ortamlar.length > 0 || k.son_kosular.some((x) => x.test_ortami) || !!ortamSecimi;
  // IA-19: değeri olmayan KPI kutusu çizilmez; adı ve nedeni tek "Ölçülmeyenler" satırında.
  const b = k.beklenti_dogrulugu;
  const h = k.hata_yakalama;
  const olculmeyenler: OlculmeyenKpi[] = [];
  if (k.gecme_orani.oran === null)
    olculmeyenler.push({ ad: "Geçme oranı", neden: k.gecme_orani.metin ?? "henüz sayılan CI koşusu yok (kasıtlı kırma koşuları sayılmaz)", kaynak: k.kaynaklar.gecme_orani });
  if (ai.kabul_orani === null) olculmeyenler.push({ ad: "Case kabul oranı", neden: "henüz case kararı yok", kaynak: k.kaynaklar.kabul_orani });
  if (ai.script_ilk_review === null)
    olculmeyenler.push({ ad: "Script ilk review başarısı", neden: "henüz birleşen ya da review edilen test kodu yok", kaynak: k.kaynaklar.script_ilk_review });
  if (kazanc.oran === null)
    olculmeyenler.push({
      ad: "Hazırlık kazancı",
      neden: `${kazanc.replay_haric > 0 ? "REPLAY çıktılarında AI süresi ölçülmez" : bazOlculdu ? "ölçülmüş baz değeri olan story'de hazırlık süresi yok" : "hiçbir story'de manuel baz değer ölçülmedi"}. ${kazancKapsami}`.trim(),
      kaynak: k.kaynaklar.kazanc_orani,
    });
  if (!b || b.oran === null)
    olculmeyenler.push({ ad: "Beklenti doğruluğu", neden: b ? "onaylı karar tablosuyla karşılaştırılan case yok" : CEKIRDEK_BILDIRMIYOR, kaynak: k.kaynaklar.beklenti_dogrulugu });
  if (!h || h.oran === null)
    olculmeyenler.push({
      ad: "Hata yakalama oranı",
      neden: h === undefined ? CEKIRDEK_BILDIRMIYOR : h === null ? "henüz ekilmiş hata koşusu yok" : (h.kapsam?.not ?? "geçerli hata adımı yetersiz"),
      kaynak: k.kaynaklar.hata_yakalama,
    });
  const olculmedi = (ad: string) => olculmeyenler.some((o) => o.ad === ad);

  if (kuleBosMu(k) && !ortamSecimi) {
    return (
      <>
        <SayfaBasligi baslik="Kontrol Kulesi" aciklama="Kalite, flaky testler, karne ve AI katkısı tek ekranda." />
        <Kart>
          <BosDurum baslik="Proje henüz veri üretmedi.">
            <span data-testid="kule-bos">
              Ölçüler ilk story'nin case'leri ve koşuları oluşunca burada görünür. İlk adım: Analist Jira'dan story çeker.{" "}
              <IzinliLink to="/gereksinimler">Gereksinimlere git</IzinliLink>
            </span>
          </BosDurum>
        </Kart>
      </>
    );
  }

  // IA-19: bölüm içerikleri (sekme panelleri aşağıda). Kartlar aynı; yalnız yerleşim değişti.
  const gecmeKarti = (
        <Kart baslik="Geçme oranı" className="kule-oran">
          <p className="soluk">
            {k.gecme_orani.metin
              ? k.gecme_orani.metin
              : k.gecme_orani.toplam === 0
              ? `Henüz sayılan ${k.gecme_orani.birim === "kosu" ? "CI koşusu" : "test sonucu"} yok (kasıtlı kırma koşuları sayılmaz).`
              : k.gecme_orani.birim === "kosu"
                ? `Son ${k.gecme_orani.son_n ?? k.gecme_orani.toplam} CI koşusundan ${k.gecme_orani.gecen}/${k.gecme_orani.toplam} geçti (kasıtlı kırma koşuları hariç)`
                : `${k.gecme_orani.donem_gun ? `Son ${k.gecme_orani.donem_gun} gün · ` : ""}${k.gecme_orani.gecen}/${k.gecme_orani.toplam} test sonucu (kasıtlı kırma koşuları hariç)`}
          </p>
          {k.gecme_orani.test && k.gecme_orani.test.toplam > 0 && (
            <p className="kucuk">
              Test bazında: {k.gecme_orani.test.oran === null ? "—" : yuzde(k.gecme_orani.test.oran)} ({k.gecme_orani.test.gecen}/{k.gecme_orani.test.toplam})
              {/* CL-09: iki oran neden farklı — koşu bazı testleri hiç koşmayan (hata/zaman aşımı) koşuları da sayar. */}
              {k.gecme_orani.birim === "kosu" && k.gecme_orani.test.oran !== k.gecme_orani.oran && (
                <span className="soluk"> · yalnız koşan testler; testleri hiç koşmayan (hata, zaman aşımı) koşular koşu bazında başarısız sayılır</span>
              )}
            </p>
          )}
          {k.gunluk_gecme.length > 0 && (
            <OranSutunlari
              baslik="Günlük geçme oranı"
              hedef={k.gecme_hedefi ?? undefined}
              noktalar={k.gunluk_gecme.map((g) => ({
                etiket: new Date(g.tarih).toLocaleDateString("tr-TR", { day: "2-digit", month: "2-digit" }),
                oran: g.oran,
                ek: `${g.kosu} koşu`,
              }))}
            />
          )}
          {k.gecme_hedefi !== null && <p className="kucuk soluk">Kesikli çizgi: {yuzde(k.gecme_hedefi)} hedef.</p>}
        </Kart>
  );
  const aiKarti = (
        <Kart baslik="AI katkısı" className="kule-ai">
          {(ai.pass_at_1 !== null || ai.duzeltme_sonrasi !== null) && (
            <p className="kucuk">
              pass@1 {ai.pass_at_1 === null ? "—" : yuzde(ai.pass_at_1)} · düzeltme sonrası {ai.duzeltme_sonrasi === null ? "—" : yuzde(ai.duzeltme_sonrasi)}
            </p>
          )}
          {/* 011 MİM-Y2: doğrulanmamış (C# / Python) script'ler review başarısına girmez; ayrı sayılır. Core vermezse yok. */}
          {typeof ai.script_dogrulanmamis === "number" && (
            <p className="kucuk" data-testid="script-dogrulanmamis">
              {ai.script_dogrulanmamis} doğrulanmamış script (C# / Python: derlenmedi, koşulmadı) ·{" "}
              <span className="soluk">review başarısına ve pass@1'e girmez</span>
            </p>
          )}
          <div className="metrik-izgara">
            <Metrik
              etiket={<KpiBaslik ad="Case başına AI + review" k={k} anahtar="hazirlik_suresi" />}
              deger={toplamSure === null ? <Olculmedi /> : sure(toplamSure)}
              alt={toplamSure === null ? undefined : `AI ${sure(ai.ort_ai_sure_ms)} · review ${sure(ai.ort_review_sure_ms)}`}
            />
            <Metrik
              etiket={<KpiBaslik ad="Maliyet (toplam)" k={k} anahtar="maliyet" />}
              deger={tumuReplay ? <Olculmedi metin="REPLAY — ölçülmedi" /> : ai.maliyet_usd_toplam === null ? <Olculmedi /> : dolar(ai.maliyet_usd_toplam)}
              alt={ai.cagri_sayisi === null ? undefined : `${ai.cagri_sayisi} model çağrısı`}
            />
            <Metrik
              etiket="Bugün"
              deger={tumuReplay ? <Olculmedi metin="REPLAY — ölçülmedi" /> : ai.maliyet_usd_bugun === null ? <Olculmedi /> : dolar(ai.maliyet_usd_bugun)}
              alt={
                ai.gunluk_butce_usd === null ? undefined : (
                  <>
                    Günlük tavan {dolar(ai.gunluk_butce_usd)}
                    {/* Bütçe çubuğu tavanın altında; maliyet ölçülmediyse (REPLAY) boş ray çizilmez. */}
                    {!tumuReplay && ai.maliyet_usd_bugun !== null && ai.gunluk_butce_usd ? (
                      <Ilerleme oran={ai.maliyet_usd_bugun / ai.gunluk_butce_usd} etiket="Günlük bütçe kullanımı" />
                    ) : null}
                  </>
                )
              }
            />
          </div>
          {ai.replay_cagri !== null && ai.replay_cagri > 0 && (
            <p className="kucuk">
              <span className="rozet rozet-replay">REPLAY</span> {ai.replay_cagri} çağrı girdisi doğrulanmış hazır (golden) çıktıdan karşılandı (süre ve maliyet ölçülmez).
            </p>
          )}
        </Kart>
  );
  const a11yKarti = (
        <Kart baslik="Erişilebilirlik" eylemler={<KaynakIpucu kaynak={k.kaynaklar.a11y} />} className="kule-a11y">
          {k.a11y === null ? (
            <BosDurum baslik="Erişilebilirlik taraması yapılmadı.">
              <span className="soluk kucuk">İhlal sayısı ölçülmedi; sayı gösterilmez.</span>
            </BosDurum>
          ) : (
            <>
              <div className="metrik-izgara">
                <Metrik etiket="İhlal" deger={<span data-testid="a11y-ihlal">{k.a11y.ihlal}</span>} />
                <Metrik etiket="Kritik" deger={k.a11y.kritik > 0 ? <span className="hata-metin">{k.a11y.kritik}</span> : 0} />
              </div>
              {k.a11y.sayfalar.length > 0 && (
                <TabloSarici etiket="Sayfa bazında erişilebilirlik ihlalleri" yogunluk="sik">
                  <thead>
                    <tr>
                      <th scope="col">Sayfa</th>
                      <th scope="col" className="sayi">
                        İhlal
                      </th>
                      <th scope="col" className="sayi">
                        Kritik
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {k.a11y.sayfalar.map((s) => (
                      <tr key={s.yol}>
                        <td className="mono" data-etiket="Sayfa">{s.yol}</td>
                        <td className="sayi" data-etiket="İhlal">{s.ihlal}</td>
                        <td className="sayi" data-etiket="Kritik">{s.kritik}</td>
                      </tr>
                    ))}
                  </tbody>
                </TabloSarici>
              )}
              <p className="kucuk soluk">axe-core · WCAG 2.2 AA · son tarama {k.a11y.son_tarama ? tarih(k.a11y.son_tarama) : "—"}</p>
            </>
          )}
        </Kart>
  );
  const flakyKarti = (
        <Kart baslik="Flaky testler" eylemler={<KaynakIpucu kaynak={k.kaynaklar.flaky} />} className="kule-flaky">
          {k.flaky.length === 0 ? (
            <BosDurum baslik="Flaky test yok." />
          ) : (
            <ul className="duz-liste">
              {k.flaky.map((f) => (
                <li key={f.test_adi}>
                  <div>{testAdiGoster(f.test_adi)}</div>
                  <div className="kucuk soluk">
                    {f.neden === "retry" ? "Yeniden denemeyle geçti" : "Aynı commit'te sonuç değişti"} · {f.sayi} kez
                    {f.son_gorulme && ` · son ${tarih(f.son_gorulme)}`}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Kart>
  );
  const karneKarti = (
      <Kart baslik="Karne (story ve uygulama alanı)" eylemler={<KaynakIpucu kaynak={k.kaynaklar.karne} />}>
        {!gereksinimOkur && (
          <p className="kucuk soluk" data-testid="karne-rol-notu">
            Bu rol gereksinim ayrıntılarını göremez: karne yalnız story başına toplu sayıları gösterir (story ve case
            içeriği, gereksinim ekranları bu rolde kapalı).
          </p>
        )}
        {k.karne.length === 0 ? (
          <BosDurum baslik="Karne için story yok.">
            <span className="soluk kucuk" data-testid="karne-bos-neden">
              Henüz case üretilmiş story yok. Bu bir yetki kısıtı değildir: karne her rol için aynı kayıtlardan hesaplanır.
            </span>
          </BosDurum>
        ) : (
          <TabloSarici etiket="Karne tablosu">
              <thead>
                <tr>
                  <th scope="col">Story</th>
                  <th scope="col">Alan</th>
                  <th scope="col" className="sayi">
                    Case
                  </th>
                  <th scope="col">Otomasyon kapsamı</th>
                  <th scope="col">Son sonuç (main)</th>
                  <th scope="col" className="sayi">
                    Açık bug
                  </th>
                </tr>
              </thead>
              <tbody>
                {k.karne.map((s) => (
                  <tr key={s.story_key}>
                    <td data-etiket="Story">
                      <span className="mono">{s.story_key}</span> {s.baslik}
                    </td>
                    <td data-etiket="Alan">{s.alan ?? "—"}</td>
                    <td className="sayi" data-etiket="Case">{s.case_sayisi}</td>
                    <td data-etiket="Otomasyon kapsamı">
                      {s.otomasyon_kapsami === null ? (
                        <Olculmedi metin="case yok" />
                      ) : (
                        <div className="kapsam">
                          <Ilerleme oran={s.otomasyon_kapsami} etiket={`${s.story_key} otomasyon kapsamı`} />
                          <span className="mono kucuk">{yuzde(s.otomasyon_kapsami)}</span>
                        </div>
                      )}
                    </td>
                    <td data-etiket="Son sonuç (main)">
                      {s.son_sonuc === "none" ? (
                        "—"
                      ) : (
                        <Cip ton={s.son_sonuc === "passed" ? "basari" : "hata"}>{s.son_sonuc === "passed" ? "Geçti" : "Başarısız"}</Cip>
                      )}
                      {s.acik_defect_adayi > 0 && (
                        <>
                          {" "}
                          <Cip ton="uyari" title="Yerel kontrolde assertion kırmızı: uygulama onaylı case'in beklenen değerini vermiyor. PR açılmadı; main sonucuna girmez.">
                            {s.acik_defect_adayi} defect adayı
                          </Cip>
                        </>
                      )}
                    </td>
                    <td className="sayi" data-etiket="Açık bug" data-testid={`karne-bug-${s.story_key}`}>
                      {s.acik_bug || "—"}
                      {s.bug_taslagi > 0 && (
                        <>
                          {" "}
                          <span className="kucuk" title="Henüz Jira'da açılmamış (taslak/onaylı) bug taslağı; kasıtlı kırma koşusu taslakları hariç.">
                            · taslak {s.bug_taslagi}
                          </span>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
          </TabloSarici>
        )}
      </Kart>
  );
  const sonKosuKarti = (
      <Kart
        baslik="Son koşular"
        eylemler={
          <>
            <KaynakIpucu kaynak={k.kaynaklar.son_kosular} />
            {sonKosular.length > KULE_SON_KOSU && <IzinliLink to="/kosular">Tümü ({sonKosular.length}) →</IzinliLink>}
          </>
        }
      >
        {k.son_kosular.length === 0 ? (
          <BosDurum baslik="Henüz koşu yok." />
        ) : sonKosular.length === 0 ? (
          <BosDurum baslik={`${secim === "tumu" ? "" : `${PLATFORM_ETIKETI[secim]} için `}koşu yok.`} />
        ) : (
          <KosuTablosu kosular={sonKosular.slice(0, KULE_SON_KOSU)} kompakt />
        )}
        {platformsuzKosu > 0 && (
          <p className="kucuk soluk" data-testid="platformsuz-kosu">
            {platformsuzKosu} koşunun platformu bilinmiyor (çekirdek bildirmedi); süzgeçte yalnız “Tümü”nde görünür.
          </p>
        )}
      </Kart>
  );
  const hatalarSayisi = k.flaky.length + defectAdayi;
  const bolumler: DetaySekmesi[] = [
    {
      id: "ozet",
      ad: "Özet",
      icerik: (
        <>
          {gecmeKarti}
          {karneKarti}
          {sonKosuKarti}
          {/* Platform süzgeci son koşuları ve bu tabloyu daraltır: ikisi aynı sekmede. */}
          <PlatformDagilimiKarti scriptler={scriptler.veri ?? null} secim={secim} acik={acikPlatformlar} />
        </>
      ),
    },
    {
      id: "hatalar",
      ad: "Hatalar",
      sayi: hatalarSayisi,
      dikkat: hatalarSayisi > 0,
      icerik: (
        <>
          {defectAdayi > 0 && (
            <Uyari ton="uyari" baslik={`${defectAdayi} açık defect adayı`}>
              Yerel kontrolde assertion kırmızı: uygulama onaylı case'in beklenen değerini vermiyor. PR açılmadı; main koşularına girmez.{" "}
              <IzinliLink to="/kod">Kod üretiminde incele</IzinliLink>
            </Uyari>
          )}
          {flakyKarti}
          {/* 012 §13.2: onaylı ama güncel tabloyla uyuşmayan case'ler (çekirdek anahtarı sunmuyorsa çizilmez). */}
          <OnayliUyumsuzKarti k={k} />
          {/* IA-19: ekilmiş hata koşusu (eylem + demo hata kataloğu) Demo kontrolleri ekranında. */}
        </>
      ),
    },
    {
      id: "kalite",
      ad: "Kalite",
      icerik: (
        <>
          {/* 011 K21: case kalitesi (uç yoksa bölüm çizilmez). */}
          <CaseKalitesiBolumu />
          {a11yKarti}
        </>
      ),
    },
    {
      id: "hiz-maliyet",
      ad: "Hız ve maliyet",
      icerik: (
        <>
          {aiKarti}
          {k.hazirlik.length > 0 && <HazirlikKarti k={k} kazanc={kazanc} kazancKapsami={kazancKapsami} />}
          <OnerilerOlcumKarti kule={k} />
        </>
      ),
    },
  ];

  return (
    <>
      <SayfaBasligi
        baslik="Kontrol Kulesi"
        aciklama="Kalite, flaky testler, karne ve AI katkısı tek ekranda. Her ölçünün kaynağı yanındaki (i) ipucunda; ölçülmemiş değer “ölçülmedi” yazılır."
      />
      {/*
        "Buton kimliğini değiştir" / "Demoyu sıfırla" (POST /demo/break-locator, /demo/reset) core'da henüz yok
        (Faz 4/5). Sahnede 404 göstermemek için düğmeler bu sayfada çizilmez; sıfırlama `make reset`.
      */}
      <div className="kule-platform" data-testid="kule-platform">
        <PlatformSuzgeci
          etiket="Platform"
          deger={secim}
          degistir={secimDegistir}
          ipucu={
            secim === "tumu"
              ? "Süzgeç son koşuları ve platform bazında üretilen test ölçülerini daraltır."
              : `${PLATFORM_ETIKETI[secim]}: son koşular ve üretilen testler süzüldü. Geçme oranı, karne, AI katkısı ve erişilebilirlik çekirdekte platform ayrımı taşımaz; tüm platformlar içindir.`
          }
        />
        {ortamSuzgecVar && (
          <div className="filtre-cubugu" role="group" aria-label={ortamMetni("ortam")} data-testid="kule-ortam">
            <OrtamSuzgeci ortamlar={suzgecOrtamlari(ortam.ortamlar, k.son_kosular)} deger={ortamSecimi} degistir={ortamDegistir} ortamsiz={false} />
            {ortamSecimi && <span className="kucuk soluk">{ortamMetni("kuleIpucu")}</span>}
          </div>
        )}
      </div>
      {k.uyarilar.length > 0 && (
        <Uyari ton="bilgi">
          <ul className="duz-liste kucuk">
            {k.uyarilar.map((u) => (
              <li key={u}>{u}</li>
            ))}
          </ul>
        </Uyari>
      )}

      {/*
        KPI şeridi (§5 F4, §4.12 stat şeridi): öğeler kartlardan taşındı (kopya değil); testid ve (i) ipucu
        öğeyle birlikte. Maliyet şeride girmez (AI katkısı kartında kalır). "Geçme oranı" h2 kartta tek.
      */}
      <div className="metrik-izgara kule-kpi" data-testid="kule-kpi">
        {!olculmedi("Geçme oranı") && (
          <Metrik
            etiket={<KpiBaslik ad="Geçme oranı" k={k} anahtar="gecme_orani" />}
            deger={<span data-testid="gecme-orani">{k.gecme_orani.oran === null ? <Olculmedi metin="veri yok" /> : yuzde(k.gecme_orani.oran)}</span>}
          />
        )}
        {/* DOM sırası "⚠ n açık defect adayı" okunur; etiket görsel olarak üstte (CSS order). */}
        <div className="metrik kule-kpi-defect" data-testid="defect-adayi-ozet">
          <div className={`metrik-deger${defectAdayi > 0 ? " kule-kpi-uyari" : ""}`}>
            {k.karne.length === 0 ? "—" : defectAdayi > 0 ? `⚠ ${defectAdayi}` : defectAdayi}
          </div>{" "}
          <div className="metrik-etiket">açık defect adayı</div>
          {defectAdayi > 0 && (
            <div className="metrik-alt">
              Assertion kırmızı; PR açılmadı, main koşularına ve bu orana girmez. <IzinliLink to="/kod">Kod üretiminde incele</IzinliLink>
            </div>
          )}
        </div>
        {!olculmedi("Case kabul oranı") && (
          <HedefOlcer
            etiket="Case kabul oranı"
            deger={ai.kabul_orani}
            hedef={ai.kabul_hedefi}
            bosMetin="henüz karar yok"
            ek={<KaynakIpucu kaynak={k.kaynaklar.kabul_orani} />}
          />
        )}
        {!olculmedi("Script ilk review başarısı") && (
          <HedefOlcer
            etiket="Script ilk review başarısı"
            deger={ai.script_ilk_review}
            hedef={ai.script_hedefi}
            bosMetin="henüz merge/review yok"
            ek={<KaynakIpucu kaynak={k.kaynaklar.script_ilk_review} />}
          />
        )}
        {/* 012 §4.7: kalite KPI'ları (components/kule). Değer yoksa kutu yok; "Ölçülmeyenler" satırında. */}
        {!olculmedi("Beklenti doğruluğu") && <BeklentiDogruluguKarosu k={k} />}
        {!olculmedi("Hata yakalama oranı") && <HataYakalamaKarosu k={k} />}
      </div>
      <OlculmeyenlerSatiri liste={olculmeyenler} />
      {demoModu === true && hataKosusuYetkili && (
        <p className="kucuk soluk" data-testid="kule-hata-kosusu-baglanti">
          Ekilmiş hata koşusu (hata yakalama ölçümü) Demo kontrolleri ekranından başlatılır ve izlenir. <Link to="/demo">Demo kontrolleri →</Link>
        </p>
      )}

      <div className="kule-bolumler">
        <Sekmeler etiket="Kontrol Kulesi bölümleri" sekmeler={bolumler} aktif={bolum.aktif} sec={bolum.sec} tembel={false} testId="kule-bolumler" />
      </div>
    </>
  );
}

/** Story bazında hazırlık süresi ve baz değer; kazanç yalnızca ölçülmüş baz değerli satırlarda. */
function HazirlikKarti({ k, kazanc, kazancKapsami }: { k: Kule; kazanc: KazancOzeti; kazancKapsami: string }) {
  return (
    <Kart baslik="Hazırlık süresi (story bazında)" eylemler={<KaynakIpucu kaynak={k.kaynaklar.hazirlik_suresi} />}>
      {/* IA-19: kazanç oranı üst şeritten buraya taşındı (şerit en çok 6 karar göstergesi); ölçülmediyse "Ölçülmeyenler" satırında. */}
      {kazanc.oran !== null && (
        <div className="metrik-izgara">
          <Metrik
            etiket={<KpiBaslik ad="Hazırlık kazancı" k={k} anahtar="kazanc_orani" />}
            deger={<span data-testid="hazirlik-kazanci">{yuzde(kazanc.oran)}</span>}
            alt={<span data-testid="kazanc-kapsam">{kazancKapsami}</span>}
          />
        </div>
      )}
      <p className="soluk kucuk">
        AI + review süresi story'nin ölçülmüş manuel baz değeriyle karşılaştırılır. Baz değer story ekranından (Gereksinim detayı →
        Manuel baz değer) girilir; varsayılan ya da ölçülmemiş baz değerle kazanç hesaplanmaz.
      </p>
      <TabloSarici etiket="Story bazında hazırlık tablosu" tabloClassName="hazirlik-tablo">
          <thead>
            <tr>
              <th scope="col">Story</th>
              <th scope="col">AI + review</th>
              <th scope="col">
                Manuel baz <KaynakIpucu kaynak={k.kaynaklar.manuel_baz} />
              </th>
              <th scope="col" className="sayi">
                Kazanç
              </th>
            </tr>
          </thead>
          <tbody>
            {kazanc.storyler.map(({ satir: h, sure_ms, yalniz_review, kazanc: oran }) => {
              const bk = BAZ_KAYNAGI[h.baz_kaynagi];
              return (
                <tr key={h.requirement_id || h.story_key || ""} data-testid={`hazirlik-${h.story_key ?? h.requirement_id}`}>
                  <td data-etiket="Story">
                    {h.requirement_id ? (
                      <IzinliLink to={`/gereksinimler/${encodeURIComponent(h.requirement_id)}`} className="mono">
                        {h.story_key ?? "serbest metin"}
                      </IzinliLink>
                    ) : (
                      <span className="mono">{h.story_key ?? "—"}</span>
                    )}
                  </td>
                  <td data-etiket="AI + review">
                    {sure_ms === null ? <Olculmedi /> : sure(sure_ms)}
                    {yalniz_review && sure_ms !== null && (
                      <span className="kucuk soluk" title="REPLAY: AI süresi ölçülmez; süre yalnız insan review süresidir.">
                        {" "}
                        (REPLAY: yalnız review)
                      </span>
                    )}
                  </td>
                  <td data-etiket="Manuel baz">
                    {/* Ölçülmemiş baz yalnız "Ölçülmedi" çipiyle (aynı hücrede iki kez "ölçülmedi" yazılmaz). */}
                    {h.manuel_baz_ms !== null ? sure(h.manuel_baz_ms) : h.baz_kaynagi === "olculmedi" ? null : <Olculmedi />}
                    <Cip ton={bk.ton} title={bk.aciklama}>
                      {bk.etiket}
                    </Cip>
                  </td>
                  <td className="sayi" data-etiket="Kazanç">{oran === null ? "—" : yuzde(oran)}</td>
                </tr>
              );
            })}
          </tbody>
      </TabloSarici>
      <p className="kucuk">{kazanc.kapsam}</p>
    </Kart>
  );
}
