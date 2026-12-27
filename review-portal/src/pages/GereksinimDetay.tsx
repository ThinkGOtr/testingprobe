import { BaskaProjedeKayit } from "../components/BaskaProjedeKayit";
import { OtomatikAkisRozeti } from "../components/OtomatikAkisRozeti";
import { GuardDurumu, GuardRozeti } from "../components/GuardDurumu";
import { GUARD_SIRADAKI } from "../lib/guard";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import { ApiError } from "../api/http";
import { useOlay } from "../api/events";
import type { Bulgu, GereksinimDetay as Detay, OnIncelemeSorusu } from "../api/types";
import { useIzin, useIzinler, useKisiAdi, useKisiler, useOturum, useOzellik } from "../auth";
import { ROL_ETIKETLERI, rolKisileri } from "../lib/yetki";
import { AjanUrunuPaneli, useAjanTesti } from "../components/AjanUrunuPaneli";
import { AkisAdimlari } from "../components/AkisAdimlari";
import { BazDegerKarti } from "../components/BazDegerKarti";
import { useBildirim } from "../components/Bildirim";
import { BulguKarti, SON_HAL_SONRASI } from "../components/BulguKarti";
import { UretimFormu } from "../components/UretimFormu";
import { BosDurum, Cip, DisBaglanti, HataKutusu, IslemDugmesi, Kart, ReplayRozeti, SayfaBasligi, SayfaIciOnay, Uyari, Yukleniyor } from "../components/ui";
import { DetaySayfasi, OzetKarti, type DetaySekmesi } from "../components/DetaySayfasi";
import { GEREKSINIM_SEKME_ADI, GEREKSINIM_SEKMESI, gereksinimSiradakiAdim } from "../lib/gereksinimSekmeleri";
import { GherkinIndir } from "../components/GherkinIndir";
import { useGeciktirilmis, useIslem, useVeri, type IslemDurumu } from "../hooks";
import { akisAdimi, DENETIM_ISLERI, hataAdimi, URETIM_ISI } from "../lib/akis";
import { akisKanitlari, guncelAdim } from "../lib/yolHaritasi";
import { AC_EKSIK, gereksinimDurumu, SORU_TURU } from "../lib/etiketler";
import { AJAN_URUNU_NEDENI } from "../lib/ajanProbe";
import { poOnaylayanGoster, tarih } from "../lib/format";
import { siradakiAdim, tasarimModeliBayat, tumCaseSayisi, varsayilanSekme } from "../lib/durumModeli";
import { dokumanBloklari } from "../lib/dokuman";
import type { UretimKipi } from "../api/tasarimModeliTipleri";
import { MODEL_ASAMASI, TASARIM_MODELI_BOLUMU, TasarimModeliPaneli } from "../components/TasarimModeliPaneli";
import { UretimKipiSecici, VARSAYILAN_KIP } from "../components/UretimKipiSecici";
import { baslangicKipi, kipDugmeMetni, uretimCakismaMesaji } from "../lib/uretimSecenekleri";

/**
 * Onaylı düzeltmeleri uygular. Düzeltme aynı döngüdeki 'bilinçli fark' kararıyla çelişirse core 409
 * döner; analist çelişkiyi görüp onaylarsa `cakismayi_onayla` ile yeniden gönderilir (denetlenir).
 */
async function duzeltmeleriUygula(id: string) {
  try {
    return await api.duzeltmeleriUygula(id);
  } catch (e) {
    if (e instanceof ApiError && e.status === 409 && e.detail.includes("bilinçli fark")) {
      if (window.confirm(`${e.detail}\n\nDüzeltme yine de uygulansın mı? (Karar denetim kaydına yazılır.)`)) {
        return api.duzeltmeleriUygula(id, true);
      }
    }
    throw e;
  }
}

/** "sha256:abcdef…" → kısa gösterim (ilk 12 hane). */
function kisaHash(h: string): string {
  const [on, govde] = h.includes(":") ? h.split(":", 2) : ["", h];
  return `${on ? `${on}:` : ""}${govde.slice(0, 12)}${govde.length > 12 ? "…" : ""}`;
}

export function GereksinimDetay() {
  // Denetçi `requirement.read` almaz (içerik maskeli, 012); `guard.observe` ile yalnız salt okunur
  // Guard görünümünü görür (v4.1 §5.4: gözlem bilgi satırı admin/auditor).
  const okur = useIzin("requirement.read");
  const gozlemci = useIzin("guard.observe");
  if (!okur && gozlemci) return <GuardGozlemGorunumu />;
  return <GereksinimDetayTam />;
}

/** Denetçinin salt okunur gereksinim görünümü: kimlik + AP Guard durumu; içerik ve eylem yok. */
function GuardGozlemGorunumu() {
  const { id = "" } = useParams();
  const v = useVeri(() => api.gereksinimGuard(id), [id]);
  if (v.yukleniyor && !v.veri) return <Yukleniyor />;
  if (v.hata && !v.veri) return <HataKutusu hata={v.hata} kaynak={v.hataNesnesi} yenile={() => void v.yenile()} />;
  const g = v.veri;
  if (!g) return null;
  return (
    <div className="sayfa" data-testid="guard-gozlem-gorunumu">
      <SayfaBasligi
        baslik={`Gereksinim ${g.jira_key ?? kisaKimlik(g.id)}`}
        aciklama="Denetçi görünümü: yalnız Agent Probe güvenlik kontrolü sonucu gösterilir; gereksinim içeriği bu rolde görünmez."
        ust={<Link to="/denetim">← Denetim kaydı</Link>}
      />
      <Kart>
        {g.guard || g.ap_durumu === "onay_bekleniyor" ? (
          <GuardDurumu requirementId={g.id} guard={g.guard} jiraUrl={null} saltOkunur apDurumu={g.ap_durumu} />
        ) : (
          <p className="soluk">Bu gereksinimin güncel içeriği için Agent Probe kararı yok.</p>
        )}
      </Kart>
    </div>
  );
}

function kisaKimlik(id: string): string {
  return id.slice(0, 8);
}

function GereksinimDetayTam() {
  const { id = "" } = useParams();
  const detay = useVeri(() => api.gereksinim(id), [id]);
  const bulgular = useVeri(() => api.bulgular(id), [id]);
  // 011 F6: ajan ürününe bağlı gereksinimde test Agent Probe'da koşar (case akışı kapalı).
  // Projede Agent Probe kapalıysa (`ozellikler.ai_agent`) ajan ucu okunmaz; bölüm ve gezgin girdisi çizilmez.
  const ajanAcik = useOzellik("ai_agent");
  const ajan = useAjanTesti(id, ajanAcik);
  // Gereksinim makinesi `done` ile biter; kod → bug adımları (5–14) yol haritasıyla aynı kanıtlardan.
  const tamamMi = detay.veri?.durum === "done";
  const izinler = useIzinler();
  const kanit = useVeri(() => (tamamMi ? akisKanitlari(id, izinler) : Promise.resolve(null)), [id, tamamMi, izinler]);
  // Ön inceleme ve üretim ayrı işlemler: birinin bekleme göstergesi ötekinin düğmesinde dönmez.
  const inceleme = useIslem();
  const uretim = useIslem();
  const bildir = useBildirim();
  // 011 K1: üretim kipi; üst düğme seçili kipi adıyla söyler ve kipi açıkça gönderir. İlk değer
  // gereksinimde kayıtlı tercihten (D1, generation-options `kip`), yoksa iki tur.
  const [kip, setKipHam] = useState<UretimKipi>(VARSAYILAN_KIP);
  const kipSecildi = useRef(false);
  const setKip = useCallback((k: UretimKipi) => {
    kipSecildi.current = true;
    setKipHam(k);
  }, []);
  // generation-options `case.analysis_read` ister (developer hariç); izinsiz rolde istek atılmaz.
  const analiz = useIzin("case.analysis_read");
  const secenekYaniti = useVeri(() => (analiz ? api.uretimSecenekleri(id).catch(() => null) : Promise.resolve(null)), [id, analiz]);
  useEffect(() => {
    if (!kipSecildi.current && secenekYaniti.veri !== undefined) setKipHam(baslangicKipi(secenekYaniti.veri));
  }, [secenekYaniti.veri]);
  // 011 K5: seçenekli üretim formu (üst düğme gövdesiz eski davranışı korur).
  const [uretimFormu, setUretimFormu] = useState(false);
  // cases_ready'de yeniden üretim sayfa içi onay ister (mevcut case'ler ve onaylar geçersiz olur).
  const [yenidenOnay, setYenidenOnay] = useState(false);
  // Tasarım modeli paneli kendi verisine göre çizilir; çizilmezse sekme boş durumu söyler.
  const [modelGorunur, setModelGorunur] = useState(false);
  // Case'ler: Gherkin indir ve yeniden üretim onayındaki sayılar için (yalnız case varsa okunur).
  const caseVarHam = detay.veri ? tumCaseSayisi(detay.veri) > 0 : false;
  const caseler = useVeri(() => (caseVarHam ? api.caseler(id) : Promise.resolve([])), [id, caseVarHam, detay.veri?.durum]);
  // IA-06/07: varsayılan sekme rol ve model bayatlığına göre; model yalnız model aşamasında okunur (bayatlık
  // yalnız orada varsayılan sekmeyi değiştirir). `GET …/design-model` `case.analysis_read` ister.
  const rol = useOturum().kullanici?.rol ?? null;
  const kisiler = useKisiler();
  // YD-05: "Analist bekleniyor: Ayşe Kaya, Mehmet Demir." — kişi listesi tekil (görünen ad); oturumun rolü bu adımın
  // rolüyse "Sıra sizde".
  const siradakiBekleyen = (siraRol: NonNullable<Detay["siradaki"]>["rol"], etiket: string): string => {
    if (siraRol && siraRol === rol) return `Sıra sizde (${etiket}).`;
    const adlar = siraRol ? rolKisileri(kisiler, siraRol) : [];
    const kim = adlar.length === 0 ? "" : adlar.length <= 3 ? `: ${adlar.join(", ")}` : `: ${adlar.slice(0, 3).join(", ")} ve ${adlar.length - 3} kişi daha`;
    return `${etiket} bekleniyor${kim}.`;
  };
  const modelOkunur = useIzin("case.analysis_read");
  const modelOkunacak = !!detay.veri && MODEL_ASAMASI.has(detay.veri.durum);
  const modelVeri = useVeri(
    () => (modelOkunur && modelOkunacak ? api.tasarimModeli(id) : Promise.resolve(null)),
    [id, modelOkunur, modelOkunacak, detay.veri?.durum],
  );

  const tumunuYenile = useCallback(() => {
    void detay.yenile(true);
    void bulgular.yenile(true);
  }, [detay, bulgular]);
  const sessiz = useGeciktirilmis(tumunuYenile);
  useOlay(sessiz, ["requirement.updated", "finding.updated", "case.generated"], id);

  if (detay.yukleniyor && !detay.veri) return <Yukleniyor />;
  if (detay.hata && !detay.veri) return <BaskaProjedeKayit tur="requirement" id={id} hata={detay.hataNesnesi} ad="Gereksinim" liste={["/gereksinimler", "Gereksinimler"]} yedek={<HataKutusu hata={detay.hata} kaynak={detay.hataNesnesi} yenile={() => void detay.yenile()} />} />;
  const g = detay.veri;
  if (!g) return null;
  const d = g.ac_missing && g.durum === "new" ? AC_EKSIK : gereksinimDurumu(g.durum);
  const liste = bulgular.veri ?? [];
  const yazilacak = liste.filter((b) => b.karar === "fix_doc" && b.durum === "decided").length;
  const acikEngelleyici = liste.filter((b) => b.severity === "blocking" && b.durum === "open").length;
  // Constitution XI: kanıtı deterministik olarak doğrulanmamış bulgu gösterilmez. `unverified`
  // (doğrulama sürüyor) ve `discarded` (doğrulanamadı, elendi) yalnızca sayı olarak görünür.
  const turdakiBulgular = liste.filter((b) => b.kontrol_turu >= 1 && b.durum !== "discarded" && b.durum !== "unverified");
  // Güncelliğini yitirmiş (doküman değişti, `stale`) bulgular ayrı ve soluk listelenir; başlıklar ve
  // "engelleyici kalmadı" notu yalnız güncel bulgulara bakar.
  const guncelBulgular = turdakiBulgular.filter((b) => b.durum !== "stale");
  const eskimisBulgular = turdakiBulgular.filter((b) => b.durum === "stale");
  const guncelEngelleyici = guncelBulgular.filter((b) => b.severity === "blocking" && (b.durum === "open" || b.durum === "decided")).length;
  const dogrulaniyor = liste.filter((b) => b.durum === "unverified").length;
  const elenen = Math.max(g.elenen_bulgu ?? 0, liste.filter((b) => b.durum === "discarded").length);
  const turSiniri = g.kontrol_turu >= g.kontrol_turu_ust_sinir;
  // Yazılacak düzeltme ve açık engelleyici yokken analist belgeyi açıkça son hâl yapar (ör.
  // güvenilmez denetim sonrası otomatik son hâl olmaz; core apply-doc-fixes'i düzeltmesiz kabul eder).
  const sonHalAcik = g.durum === "findings_open" && yazilacak === 0 && acikEngelleyici === 0;
  // Belge son hâle geçtiyse düzeltme düğmesi artık işlevsiz: soluk düğme "takıldı" sanılmasın,
  // yerine gereksinimin güncel durumu yazılır.
  const sonHalSonrasi = SON_HAL_SONRASI.has(g.durum);
  const bosBulgu = bosBulguMetni(g, elenen, dogrulaniyor);
  const poCevaplari = g.po_cevaplari ?? [];

  async function eylem<T>(islem: IslemDurumu, fn: () => Promise<T>, basari: string | ((sonuc: T) => string)) {
    const s = await islem.calistir(fn);
    if (s !== undefined) {
      bildir(typeof basari === "function" ? basari(s as T) : basari);
      tumunuYenile();
    }
  }

  const bulguGuncelle = (b: Bulgu) => {
    bulgular.setVeri(liste.map((x) => (x.id === b.id ? b : x)));
    void detay.yenile(true);
  };

  // Kabul kriteri eksik story de ön incelemeye girer (TPD-2): ön inceleme eksik kriterleri PO'ya
  // soru olarak sorar (TEKNIK-TASARIM §8.2). Yalnızca case üretimi kapalıdır (core 422).
  const incelemeBaslatilabilir = ["new", "findings_open", "failed"].includes(g.durum);
  // Case üretimi hata ile bittiyse (REPLAY-MISS, model zaman aşımı, düşen worker) core yeniden
  // denemeye izin verir (failed → generating; PO onayının güncelliği sunucuda yeniden doğrulanır).
  // Ön incelemeyi baştan başlatmak gerekmez — o yol Jira story'sinde yeni PO teyidi ister.
  const uretimHatasi = uretimHatasiMi(g);
  const poGuncel = poOnayiGuncel(g);
  const ajanBagli = !!ajan.veri?.urun_kodu;
  const caseUretilebilir =
    !ajanBagli &&
    !g.ac_missing &&
    ((poGuncel && ["po_approved", "cases_ready"].includes(g.durum)) || (uretimHatasi && poYenidenDenemedeGecerli(g)));
  const modelAsamasi = MODEL_ASAMASI.has(g.durum);
  const caseUretNedeni = modelAsamasi
    ? "İki tur sürüyor: tasarım modeli panelinden ilerleyin (onaydan sonra case'ler otomatik üretilir)"
    : caseUretilebilir
    ? uretimHatasi
      ? "Case üretimi hata ile bitti; yeniden dener. PO onayının güncelliği sunucuda yeniden doğrulanır."
      : undefined
    : ajanBagli
      ? AJAN_URUNU_NEDENI
      : g.ac_missing
      ? AC_YOK_CASE_URETILEMEZ
      : uretimHatasi
        ? "İçerik PO onayından sonra değişti; yeniden PO teyidi gerekir"
        : "Case üretimi için PO teyidi gerekir";
  const caseVar = tumCaseSayisi(g) > 0; // IA-03: önceki sürüm case'leri de Case review'da okunur
  const caseReviewYolu = `/gereksinimler/${encodeURIComponent(g.id)}/caseler`;
  // cases_ready: sıradaki adım case review (birincil); yeniden üretim ikincil ve onaylı (UX-4).
  const reviewAsamasi = g.durum === "cases_ready" && caseVar && !ajanBagli;
  const guncelCaseler = (caseler.veri ?? []).filter((c) => c.durum !== "superseded");
  const mevcutCase = caseler.veri ? guncelCaseler.length : g.sayaclar.case_toplam;
  const onayliCase = caseler.veri ? guncelCaseler.filter((c) => c.durum === "approved" || c.durum === "published").length : g.sayaclar.case_onayli;
  const yenidenUretimSonucu = `Mevcut ${mevcutCase} case (${onayliCase} onaylı) yerini yenilerine bırakır; onaylar geçersiz olur.`;
  const uretimBasladiMetni = kip === "iki_tur" ? "Tasarım modeli üretimi başlatıldı (iki tur)." : "Case üretimi başlatıldı.";
  const uretimiBaslat = () =>
    eylem(uretim, () => api.caseUret(g.id, kip).catch(caseUretHatasi), uretimBasladiMetni).then(() => setYenidenOnay(false));
  const gherkin = caseVar && !ajanBagli && caseler.veri && (
    <GherkinIndir requirementId={g.id} anahtar={g.jira_key ?? g.id} caseler={caseler.veri} />
  );

  const siradaki = gereksinimSiradakiAdim(g, { uretimHatasi, ajanBagli });
  // AP Guard (v4.1 §5.4): "Güvenlik kontrolünde durdu" portalda türetilen sanal durumdur.
  const guardDurdu = g.guard?.durum === "durdu";
  const guardGorunur =
    !!g.guard &&
    (g.guard.durum === "durdu" ||
      g.guard.durum === "denetlenmedi" ||
      g.guard.durum === "bekleniyor" ||
      g.guard.durum === "temel" ||
      (g.guard.gozlem_olay_sayisi != null && (rol === "admin" || rol === "auditor"))) ||
    // Duman E-1: AP onayı yokken guard verisi oluşmaz; gözlem rolleri nedenini görür.
    (g.ap_durumu === "onay_bekleniyor" && (rol === "admin" || rol === "auditor"));
  // Kimi bekliyoruz (core `siradaki`, yoksa aynı tablo portalda: `siradakiAdim`).
  // Başarısız case üretimini Test Uzmanı yeniden dener (core `failed` → Analist yalnız denetim hatasında doğru).
  const siradakiRol = uretimHatasi ? { rol: "tester" as const, rol_etiketi: ROL_ETIKETLERI.tester } : siradakiAdim(g);
  const S = GEREKSINIM_SEKMESI;
  const soruSayisi = g.on_inceleme?.questions.length ?? 0;
  const sekmeler: DetaySekmesi[] = [
    {
      id: S.dokuman,
      ad: GEREKSINIM_SEKME_ADI[S.dokuman],
      capalar: [BOLUM_ID.dokuman],
      icerik: () => (
        <Kart baslik="Doküman" id={BOLUM_ID.dokuman}>
          <Dokuman g={g} />
        </Kart>
      ),
    },
    {
      id: S.model,
      ad: GEREKSINIM_SEKME_ADI[S.model],
      capalar: [BOLUM_ID.model],
      icerik: () => (
        <>
          <TasarimModeliPaneli g={g} yenile={tumunuYenile} gorunurDegisti={setModelGorunur} />
          {!modelGorunur && (
            <BosDurum kip="sekme" baslik="Bu gereksinimde tasarım modeli yok.">
              Tasarım modeli iki turlu üretimde (üretim kipi “İki tur”) PO teyidinden sonra üretilir; onaylanan model case üretiminin tek
              girdisidir.
            </BosDurum>
          )}
        </>
      ),
    },
    {
      id: S.caseler,
      ad: GEREKSINIM_SEKME_ADI[S.caseler],
      sayi: tumCaseSayisi(g),
      capalar: [BOLUM_ID.caseler, BOLUM_ID.ajan, BOLUM_ID.baz],
      icerik: () => (
        <>
          <Kart
            baslik="Case'ler"
            id={BOLUM_ID.caseler}
            eylemler={
              caseVar &&
              !ajanBagli && (
                <>
                  <Link className="dugme dugme-ikincil" to={caseReviewYolu}>
                    Case review'a git
                  </Link>
                </>
              )
            }
          >
            {caseVar ? (
              <p className="satir-ogeler" data-testid="case-ozet">
                <span>
                  Toplam <strong>{mevcutCase}</strong>
                </span>
                <span>
                  Onaylı <strong>{onayliCase}</strong>
                </span>
                {ajanBagli && <span className="soluk">{AJAN_URUNU_NEDENI}</span>}
              </p>
            ) : (
              <BosDurum baslik="Henüz case yok.">{caseUretNedeni ?? "Üretim kipini seçip üretimi başlatın."}</BosDurum>
            )}
            {caseUretilebilir && !uretimFormu && <UretimKipiSecici kip={kip} degistir={setKip} />}
          </Kart>
          {ajanAcik && <AjanUrunuPaneli id={g.id} bolumId={BOLUM_ID.ajan} ajan={ajan} caseVar={caseVar} degisti={tumunuYenile} />}
          <BazDegerKarti
            id={BOLUM_ID.baz}
            g={g}
            guncellendi={(b) => {
              if (b !== undefined) detay.setVeri({ ...g, manuel_baz: b });
              void detay.yenile(true);
            }}
          />
        </>
      ),
    },
    {
      id: S.po,
      ad: GEREKSINIM_SEKME_ADI[S.po],
      sayi: g.on_inceleme ? soruSayisi : null,
      capalar: [BOLUM_ID.po, BOLUM_ID.sorular],
      icerik: () => (
        <>
          <PoKarti g={g} yenile={tumunuYenile} />
          <Kart
            id={BOLUM_ID.sorular}
            baslik="Ön inceleme soruları"
            eylemler={g.on_inceleme && <ReplayRozeti mode={g.on_inceleme.mode} />}
          >
                  {!g.on_inceleme ? (
                    <BosDurum baslik="Ön inceleme henüz yapılmadı." />
                  ) : (
                    <>
                      <p className="soluk">
                        Karar: {g.on_inceleme.verdict === "ready" ? "Hazır (yine de PO teyidi istenir)" : "PO'ya sorular var"} ·{" "}
                        {tarih(g.on_inceleme.zaman)}
                        {g.on_inceleme.jira_comment_id && ` · Jira yorumu #${g.on_inceleme.jira_comment_id}`}
                      </p>
                      {g.on_inceleme.ozet && (
                        <p className="kucuk" data-testid="on-inceleme-ozet">
                          {/* Model çıktısı (güvenilmeyen içerikten türedi): düz metin, karar dayanağı değil. */}
                          <strong>AI özeti</strong> <span className="soluk">(model çıktısı, karar dayanağı değildir)</span>: {g.on_inceleme.ozet}
                          {(g.on_inceleme.ozet_sonra_degisen?.length ?? 0) > 0 && (
                            <span className="soluk" data-testid="on-inceleme-ozet-bayat">
                              {" "}
                              (özgün metne göre yazıldı; {g.on_inceleme.ozet_sonra_degisen?.join(", ")} sonradan doküman düzeltmesiyle değişti, güncel metin dokümandadır)
                            </span>
                          )}
                        </p>
                      )}
                      <ol className="soru-liste">
                        {g.on_inceleme.questions.map((s) => (
                          <li key={s.id}>
                            <div className="satir-ogeler">
                              <strong className="mono" title="PO cevabında kullanılan kimlik (ör. 'Q3: …')">{s.id}</strong>
                              <Cip ton="bilgi">{SORU_TURU[s.type] ?? s.type}</Cip>
                              {s.ac_ref && <span className="mono">{s.ac_ref}</span>}
                              {s.duzeltmeyle_degisti && (
                                <Cip ton="uyari" title="Sorunun ilgilendiği madde doküman düzeltmesiyle değişti; PO güncel metne göre cevaplar.">
                                  Düzeltmeyle metni değişti
                                </Cip>
                              )}
                            </div>
                            <p>{s.text}</p>
                            {s.kararla_cozuldu && !s.cevap ? (
                              <p className="kucuk" data-testid={`soru-cozuldu-${s.id}`}>
                                <Cip ton="basari" title="Bu soru analistin bulgu kararıyla kapandı; PO'ya sorulmaz (bilgi için).">
                                  Çözüldü
                                </Cip>{" "}
                                {s.kararla_cozuldu}
                              </p>
                            ) : s.cevap ? (
                              <p className="cevap" style={{ whiteSpace: "pre-line" }}>
                                ↳ {s.cevap}
                              </p>
                            ) : (
                              <p className="soluk kucuk">
                                {g.po.durum !== "approved"
                                  ? "Cevap bekleniyor"
                                  : poCevaplari.length > 0 && g.kaynak === "jira"
                                    ? "PO Jira'da yanıtladı (aşağıda)"
                                    : "Ayrı cevap yazılmadı; PO içeriği onayladı."}
                              </p>
                            )}
                          </li>
                        ))}
                      </ol>
                    </>
                  )}
                  {/* Serbest metinde cevaplar portalda soru başına yazılır ve yukarıda soruyla gösterilir. */}
                  {poCevaplari.length > 0 && g.kaynak === "jira" && (
                    <section className="po-cevaplari" aria-labelledby="po-cevaplari-baslik" data-testid="po-cevaplari">
                      <h3 id="po-cevaplari-baslik" className="alt-baslik">
                        PO cevapları {g.kaynak === "jira" && "(Jira yorumu)"}
                      </h3>
                      <ul className="po-cevap-liste">
                        {poCevaplari.map((c, i) => (
                          <li key={c.id || i} className="po-cevap">
                            <div className="satir-ogeler soluk kucuk">
                              <strong>{c.yazar ?? "PO"}</strong>
                              {c.zaman && <span>{tarih(c.zaman)}</span>}
                              {c.url && <DisBaglanti href={c.url}>{c.id ? `Jira yorumu #${c.id}` : "Jira'da aç"}</DisBaglanti>}
                            </div>
                            {/* Güvenilmeyen içerik (§5): düz metin olarak gösterilir. */}
                            <p className="po-cevap-metin">{c.metin}</p>
                          </li>
                        ))}
                      </ul>
                    </section>
                  )}
          </Kart>
        </>
      ),
    },
    {
      id: S.tutarlilik,
      ad: GEREKSINIM_SEKME_ADI[S.tutarlilik],
      sayi: g.kontrol_turu > 0 || turdakiBulgular.length > 0 ? guncelBulgular.length : null,
      dikkat: acikEngelleyici > 0,
      capalar: [BOLUM_ID.bulgular],
      icerik: () => (
            <Kart
              id={BOLUM_ID.bulgular}
              baslik={`Tutarlılık bulguları${g.kontrol_turu ? ` · kontrol turu ${g.kontrol_turu}/${g.kontrol_turu_ust_sinir}` : ""}`}
              eylemler={
                <>
                  {g.son_kontrol && <ReplayRozeti mode={g.son_kontrol.mode} />}
                  {sonHalSonrasi ? (
                    <span data-testid="son-hal-durumu">
                      {/* Bu çip dokümanın durumunu söyler: son hâl tamam (✓). PO teyidi beklemesi bir uyarı
                          değil, sıradaki adımdır; bu yüzden uyarı tonu yerine bilgi tonu. */}
                      <Cip ton={g.durum === "pending_po" ? "bilgi" : d.ton}>{g.durum === "doc_final" ? "✓ Doküman son hâl" : `✓ Doküman son hâl · ${d.etiket}`}</Cip>
                    </span>
                  ) : (
                    <IslemDugmesi
                      izin="requirement.review"
                      disabled={sonHalAcik ? false : yazilacak === 0 || turSiniri}
                      calisiyor={inceleme.calisiyor && g.durum === "in_review"}
                      // Tur sınırı nedeni aşağıdaki uyarı kutusunda (yalnız yazılacak düzeltme varken) görünür
                      // yazılı; düğmeye bağlanır. Kutu yoksa neden düğmenin altında yazılır.
                      nedenGizli={turSiniri && yazilacak > 0}
                      aria-describedby={turSiniri && yazilacak > 0 ? "tur-siniri-neden" : undefined}
                      title={
                        sonHalAcik
                          ? g.denetim_guvenilmez
                            ? `Denetim güvenilmez (${g.denetim_guvenilmez}); belge yalnızca açık kararınızla son hâl olur ve PO'ya gider`
                            : "Yazılacak düzeltme yok; belge son hâl olur ve PO'ya gider"
                          : turSiniri
                          ? `Kontrol turu sınırına ulaşıldı (${g.kontrol_turu_ust_sinir}); insan kararı gerekiyor`
                          : yazilacak === 0
                            ? "Yazılmayı bekleyen 'dokümanı düzelt' kararı yok"
                            : `Yazılır ve yeniden kontrol turu ${g.kontrol_turu + 1}/${g.kontrol_turu_ust_sinir} başlar`
                      }
                      onClick={() =>
                        eylem(
                          inceleme,
                          () => duzeltmeleriUygula(g.id),
                          sonHalAcik
                            ? (r) =>
                                r?.kabul_edilen_uyarilar && r.kabul_edilen_uyarilar.length > 0
                                  ? `Belge son hâl yapıldı; kararsız uyarılar bilinçli fark olarak kaydedildi (${r.kabul_edilen_uyarilar.join(", ")}). PO teyidi bekleniyor.`
                                  : "Belge son hâl yapıldı; PO teyidi bekleniyor."
                            : g.kaynak === "jira"
                              ? "Düzeltmeler Jira'ya yazılıyor; ardından yeniden kontrol."
                              : "Düzeltmeler uygulanıyor; ardından yeniden kontrol.",
                        )
                      }
                    >
                      {sonHalAcik ? "Son hâl olarak onayla" : g.kaynak === "jira" ? "Düzeltmeleri Jira'ya yaz" : "Düzeltmeleri uygula"}
                      {yazilacak > 0 && ` (${yazilacak})`}
                      {g.kontrol_turu > 0 && " · "}
                      {g.kontrol_turu > 0 && (
                        <span className="dugme-ek">
                          tur {g.kontrol_turu}/{g.kontrol_turu_ust_sinir}
                        </span>
                      )}
                    </IslemDugmesi>
                  )}
                </>
              }
            >
              <p className="soluk">
                Doküman kodla (salt okuma repo) ve veriyle (salt okuma sorgu) karşılaştırılır. Yalnızca kanıtı deterministik olarak yeniden
                doğrulanan bulgular gösterilir.
              </p>
              {sonHalSonrasi && (
                <p className="kucuk" data-testid="son-hal-notu">
                  {/* Serbest metinde Jira yok: düzeltmeler dokümana uygulanır. */}
                  {g.kaynak === "jira" ? "Düzeltmeler Jira'ya yazıldı" : "Düzeltmeler dokümana uygulandı"}
                  {guncelEngelleyici === 0
                    ? " ve son kontrol turunda güncel engelleyici bulgu kalmadı. Aşağıdaki kartlar bu turun kaydıdır; karar gerekmez."
                    : ". Aşağıdaki kartlar bu turun kaydıdır; karar gerekmez."}
                  {eskimisBulgular.length > 0 && " Güncelliğini yitirmiş bulgular ayrıca listelenir."}
                </p>
              )}
              {g.kontrol_turu > 0 && (
                <p className="satir-ogeler kucuk" data-testid="bulgu-sayaclari">
                  <span>
                    Kontrol turu{" "}
                    <strong className="mono">
                      {g.kontrol_turu}/{g.kontrol_turu_ust_sinir}
                    </strong>
                  </span>
                  <span>
                    Gösterilen <strong>{guncelBulgular.length}</strong>
                  </span>
                  {eskimisBulgular.length > 0 && (
                    <span title="Doküman değiştiği için güncelliğini yitirmiş bulgular (ayrı listelenir)">
                      Güncelliğini yitiren <strong>{eskimisBulgular.length}</strong>
                    </span>
                  )}
                  {dogrulaniyor > 0 && (
                    <span>
                      Kanıt doğrulanıyor <strong>{dogrulaniyor}</strong>
                    </span>
                  )}
                  <span title="Kanıtı (kod satırı veya sorgu sonucu) yeniden çekilip eşleşmediği için gösterilmeyen bulgular">
                    Kanıtı doğrulanamadığı için elenen <strong>{elenen}</strong>
                  </span>
                </p>
              )}
              {turSiniri && yazilacak > 0 && (
                <Uyari id="tur-siniri-neden">
                  Kontrol turu sınırına ulaşıldı ({g.kontrol_turu_ust_sinir}). Kalan düzeltmeler otomatik yazılmaz; insan kararı gerekiyor.
                </Uyari>
              )}
              {acikEngelleyici > 0 && (
                <Uyari>
                  {acikEngelleyici} engelleyici bulgu karar bekliyor. Engelleyici bulgu kalmadan doküman "son hâl" olmaz ve PO teyidine geçilmez.
                </Uyari>
              )}
              {bulgular.yukleniyor && !bulgular.veri ? (
                <Yukleniyor />
              ) : bulgular.hata && !bulgular.veri ? (
                <HataKutusu hata={bulgular.hata} kaynak={bulgular.hataNesnesi} yenile={() => void bulgular.yenile()} />
              ) : turdakiBulgular.length === 0 ? (
                <div data-testid="bulgu-bos">
                  {g.durum === "in_review" ? <Yukleniyor metin={bosBulgu} /> : <BosDurum baslik={bosBulgu} />}
                </div>
              ) : (
                <>
                  {guncelBulgular.length > 0 && (
                    <div className="bulgu-liste">
                      {guncelBulgular.map((b) => (
                        <BulguKarti
                          key={`${b.id}-${b.durum}`}
                          bulgu={b}
                          gereksinimDurumu={g.durum}
                          kaynak={g.kaynak}
                          guncellendi={bulguGuncelle}
                          yenile={tumunuYenile}
                        />
                      ))}
                    </div>
                  )}
                  {eskimisBulgular.length > 0 && (
                    <details className="bulgu-eskimis" data-testid="eskimis-bulgular" open={guncelBulgular.length === 0}>
                      <summary>Güncelliğini yitirmiş bulgular ({eskimisBulgular.length})</summary>
                      <p className="soluk kucuk">Doküman bu bulgulardan sonra değişti; karar gerekmez, yalnız kayıt olarak gösterilir.</p>
                      <div className="bulgu-liste">
                        {eskimisBulgular.map((b) => (
                          <BulguKarti
                            key={`${b.id}-${b.durum}`}
                            bulgu={b}
                            gereksinimDurumu={g.durum}
                            kaynak={g.kaynak}
                            guncellendi={bulguGuncelle}
                            yenile={tumunuYenile}
                          />
                        ))}
                      </div>
                    </details>
                  )}
                </>
              )}
            </Kart>
      ),
    },
  ];

  return (
    <DetaySayfasi
      sekmeEtiketi="Gereksinim bölümleri"
      key={g.id}
      // Varsayılan sekme sıradaki adımın sekmesi (rol ve bayat modele göre, IA-06/07); kullanıcı sekme alanında
      // işlem yapınca sabitlenir (DetaySayfasi).
      // `failed`: hangi işin düştüğünü (üretim / denetim) yalnız sıradaki adım bilir; onun sekmesi açılır.
      varsayilanSekme={g.durum === "failed" ? siradaki.sekme : varsayilanSekme(g, rol, tasarimModeliBayat(g, modelVeri.veri?.model).bayat)}
      ozet={
        <OzetKarti
          kirinti={[{ ad: "Gereksinimler", yol: "/gereksinimler" }, { ad: g.jira_key ?? "Gereksinim" }]}
          ust={<Link to={`/gereksinimler/${encodeURIComponent(g.id)}/karar-tablolari`}>Karar tabloları</Link>}
          kimlik={g.jira_key}
          baslik={g.baslik}
          rozetler={
            <>
              <Cip ton={d.ton}>{d.etiket}</Cip>
              <GuardRozeti guard={g.guard} />
              <OtomatikAkisRozeti akis={g.otomatik_akis} />
            </>
          }
          meta={
            <>
              <span>{g.kaynak === "jira" ? "Jira story'si" : "Serbest metin gereksinim"}</span>
              {g.jira_url && <DisBaglanti href={g.jira_url}>Jira'da aç</DisBaglanti>}
              <span>Çekim: {tarih(g.cekim_zamani)}</span>
            </>
          }
          siradaki={
            guardDurdu ? (
              // v4.1 §5.4: engel durumdan bağımsızdır; sıradaki adım guard kaydından türetilir (DB durumu yok).
              <span data-testid="guard-siradaki">
                {g.guard?.sonraki_adim?.etiket ?? GUARD_SIRADAKI.etiket}{" "}
                <span className="soluk" data-testid="siradaki-rol">
                  {siradakiBekleyen(
                    (g.guard?.sonraki_adim?.rol ?? GUARD_SIRADAKI.rol) as NonNullable<Detay["siradaki"]>["rol"],
                    ROL_ETIKETLERI[(g.guard?.sonraki_adim?.rol ?? GUARD_SIRADAKI.rol) as keyof typeof ROL_ETIKETLERI] ?? "Analist",
                  )}
                </span>
              </span>
            ) : (
            <>
              {siradaki.metin}{" "}
              {siradakiRol.rol && (
                <span className="soluk" data-testid="siradaki-rol">
                  {siradakiBekleyen(siradakiRol.rol, siradakiRol.rol_etiketi)}{" "}
                </span>
              )}
              <Link to={`?sekme=${siradaki.sekme}`} className="ds-siradaki-git">
                {GEREKSINIM_SEKME_ADI[siradaki.sekme]} →
              </Link>
            </>
            )
          }
          // YD-05: kimi beklediğimiz yalnız Sıradaki adım satırında (rol + kişiler, tek ad); eylem alanında yalnız düğmeler.
          rolNotlari={false}
          eylemler={
            <>
              <IslemDugmesi
                izin="requirement.review"
                tur={incelemeBaslatilabilir && !(uretimHatasi && caseUretilebilir) ? "birincil" : "ikincil"}
                disabled={!incelemeBaslatilabilir}
                calisiyor={inceleme.calisiyor || g.durum === "in_review"}
                title={
                  incelemeBaslatilabilir
                    ? uretimHatasi
                      ? `Denetimi baştan başlatır; Jira story'sinde yeni PO teyidi gerekir. Yalnızca case üretimini yeniden denemek için 'Case üretimini yeniden dene'yi kullanın.`
                      : g.ac_missing
                      ? "Kabul kriteri yok: ön inceleme eksik kriterleri PO'ya sorar"
                      : undefined
                    : "Bu durumda ön inceleme başlatılamaz"
                }
                onClick={() => eylem(inceleme, () => api.incelemeBaslat(g.id), "Ön inceleme başlatıldı.")}
              >
                {g.durum === "in_review" ? "Kontrol sürüyor…" : g.kontrol_turu > 0 ? "Yeniden kontrol et" : "Ön incelemeyi başlat"}
              </IslemDugmesi>
              {reviewAsamasi && (
                <Link className="dugme dugme-birincil" to={caseReviewYolu}>
                  Case review
                </Link>
              )}
              {reviewAsamasi && gherkin}
              {reviewAsamasi ? (
                <IslemDugmesi
                  id="case-uret"
                  izin="case.generate"
                  tur="ikincil"
                  disabled={!caseUretilebilir || yenidenOnay}
                  calisiyor={uretim.calisiyor}
                  nedenGizli={yenidenOnay}
                  aria-expanded={yenidenOnay}
                  title={caseUretilebilir ? `${kipDugmeMetni(kip)}: ${yenidenUretimSonucu}` : caseUretNedeni}
                  onClick={() => setYenidenOnay(true)}
                >
                  Yeniden üret…
                </IslemDugmesi>
              ) : (
                <IslemDugmesi
                  id="case-uret"
                  izin="case.generate"
                  tur={uretimHatasi && caseUretilebilir ? "birincil" : undefined}
                  disabled={!caseUretilebilir}
                  calisiyor={uretim.calisiyor}
                  title={caseUretNedeni}
                  onClick={() => void uretimiBaslat()}
                >
                  {uretimHatasi ? "Case üretimini yeniden dene" : kipDugmeMetni(kip)}
                </IslemDugmesi>
              )}
              <IslemDugmesi
                id="uretim-formu-ac"
                izin="case.generate"
                tur="ikincil"
                disabled={!caseUretilebilir}
                title={caseUretilebilir ? "Kip, platform, test seviyesi, standartlar ve kapsam dışı seçerek üretimi başlatır" : caseUretNedeni}
                nedenGizli
                aria-expanded={uretimFormu}
                onClick={() => setUretimFormu((x) => !x)}
              >
                Seçeneklerle üret…
              </IslemDugmesi>
              {caseVar && ajanBagli && (
                <span className="dugme dugme-ikincil" aria-disabled="true" title={AJAN_URUNU_NEDENI}>
                  Case review
                </span>
              )}
              {caseVar && !ajanBagli && !reviewAsamasi && (
                <Link className="dugme dugme-ikincil" to={caseReviewYolu}>
                  Case review
                </Link>
              )}
              {!reviewAsamasi && gherkin}
            </>
          }
        />
      }
      serit={<AkisAdimlari kompakt adim={guncelAdim(g, kanit.veri ?? null, akisAdimi(g.durum, g.adim ?? hataAdimi(g.son_hata?.job_tur)))} kaynak={g.kaynak} />}
      ust={
        (guardGorunur || inceleme.hata || uretim.hata || (yenidenOnay && reviewAsamasi && caseUretilebilir) || (uretimFormu && caseUretilebilir) || g.son_hata || g.uyarilar.length > 0) && (
          <>
          <GuardDurumu requirementId={g.id} guard={g.guard} jiraUrl={g.jira_url} degisti={tumunuYenile} apDurumu={g.ap_durumu} />
          {inceleme.hata && <HataKutusu hata={inceleme.hata} kaynak={inceleme.hataNesnesi} />}
          {uretim.hata && <HataKutusu hata={uretim.hata} kaynak={uretim.hataNesnesi} />}
          {yenidenOnay && reviewAsamasi && caseUretilebilir && (
            <SayfaIciOnay
              testId="yeniden-uret-onayi"
              baslik="Case'ler yeniden üretilsin mi?"
              onayMetni="Evet, yeniden üret"
              tehlikeli
              calisiyor={uretim.calisiyor}
              onayla={() => void uretimiBaslat()}
              vazgec={() => {
                setYenidenOnay(false);
                requestAnimationFrame(() => document.getElementById("case-uret")?.focus());
              }}
            >
              <p>{yenidenUretimSonucu}</p>
              <p className="kucuk soluk">
                Seçili kip: <strong>{kipDugmeMetni(kip)}</strong>
                {kip === "iki_tur" && " — önce tasarım modeli üretilir; onayınızdan sonra case'ler otomatik üretilir."}
              </p>
            </SayfaIciOnay>
          )}
          {uretimFormu && caseUretilebilir && (
            <UretimFormu
              gereksinimId={g.id}
              kip={kip}
              kipDegistir={setKip}
              uyari={
                reviewAsamasi && (
                  <Uyari baslik="Mevcut case'ler değişir">{yenidenUretimSonucu}</Uyari>
                )
              }
              gonder={(govde) => api.caseUret(g.id, kip, govde).catch(caseUretHatasi)}
              basladi={() => {
                setUretimFormu(false);
                bildir(uretimBasladiMetni);
                tumunuYenile();
              }}
              kapat={() => setUretimFormu(false)}
            />
          )}
          {g.son_hata && (
            <div data-testid="son-hata">
              <Uyari ton="hata" baslik="Son işlem başarısız">
                {g.son_hata.neden && <p>{g.son_hata.neden}</p>}
                {g.son_hata.is_hatasi && g.son_hata.is_hatasi !== g.son_hata.neden && <p className="kucuk mono">{g.son_hata.is_hatasi}</p>}
                {g.son_hata.oneri && <p className="kucuk">{g.son_hata.oneri}</p>}
                <p className="soluk kucuk">
                  {g.son_hata.job_tur && <span className="mono">{g.son_hata.job_tur}</span>}
                  {g.son_hata.zaman && <> · {tarih(g.son_hata.zaman)}</>}
                </p>
              </Uyari>
            </div>
          )}
          {/* son_hata ayrıntılı kutuda gösterilir; core'un aynı içerikli özet uyarısı tekrarlanmaz. */}
          {g.uyarilar.filter((u) => !(g.son_hata && u.startsWith("Son işlem başarısız:"))).map((u) => (
            <Uyari key={u} baslik="Dikkat">
              {u}
            </Uyari>
          ))}
          </>
        )
      }
      sekmeler={sekmeler}
    />
  );
}

/**
 * Bölüm kimlikleri: bölüm gezgini (F4) ile asistan öneri çapalarının (`rules/assistant/oneriler.yaml`
 * `capa:`, AI-ASISTAN-PLANI §17.4) ortak sözleşmesi. `bulgular` ve `po-onay` kural dosyasında geçer;
 * değiştirilirse kurallar da değişir (capa.test.tsx denetler). Diğerleri aynı adlandırmayı izler.
 */
export const BOLUM_ID = {
  model: TASARIM_MODELI_BOLUMU,
  dokuman: "dokuman",
  po: "po-onay",
  ajan: "ajan-urunu",
  baz: "baz-deger",
  sorular: "on-inceleme",
  bulgular: "bulgular",
  caseler: "case-ozeti",
} as const;

/**
 * Gösterilecek bulgu yokken ne denir. "Tutarlı" yalnızca son kontrol gerçekten bulgusuz
 * çıktıysa söylenir: REPLAY-MISS ya da kanıtı doğrulanamadığı için elenen bulgu varsa tutarlılık
 * kurulmamıştır (Constitution VIII, XI) ve bu açıkça yazılır.
 */
export function bosBulguMetni(g: Detay, elenenToplam: number, dogrulaniyor: number): string {
  // Denetim sürerken ya da hata ile bittiyse "tutarlı" denmez: tamamlanmamış denetim temiz sonuç değildir.
  if (g.durum === "in_review") return DENETIM_SURUYOR;
  // Yalnızca denetim işi (ön inceleme/tutarlılık) düştüyse "denetim tamamlanmadı" denir. Sonraki bir
  // adım (ör. case üretimi) düştüyse denetim sonucu geçerlidir ve aşağıdaki kurallarla anlatılır.
  // Hangi işin düştüğü bilinmiyorsa temkinli davranılır (tutarlı denmez).
  if (g.durum === "failed") {
    const tur = g.son_hata?.job_tur ?? null;
    if (!tur || DENETIM_ISLERI.has(tur) || hataAdimi(tur) === null) return DENETIM_HATALI;
  }
  if (!g.kontrol_turu && !g.son_kontrol) return "Denetim henüz çalıştırılmadı.";
  if (dogrulaniyor > 0) return "Bulguların kanıtı doğrulanıyor; doğrulanan bulgular burada görünecek.";
  const miss = g.son_kontrol?.mode === "replay_miss";
  const elenen = g.son_kontrol ? g.son_kontrol.elenen : elenenToplam;
  if (miss || elenen > 0) {
    const nedenler = [
      miss ? "REPLAY-MISS" : null,
      elenen > 0 ? `${elenen} bulgu kanıtı doğrulanamadığı için elendi` : null,
    ].filter(Boolean);
    return `Gösterilecek doğrulanmış bulgu yok (${nedenler.join("; ")}) — tutarlılık doğrulanmadı.`;
  }
  // Tamamlanmış bir kontrol koşusu kaydı yoksa (son_kontrol yok) tutarlılık kurulmamıştır.
  if (!g.son_kontrol) return DENETIM_TAMAMLANMADI;
  return "Bulgu yok: doküman kod ve veriyle tutarlı.";
}

export const DENETIM_SURUYOR = "Denetim sürüyor… Sonuç gelince bulgular burada görünecek.";
export const DENETIM_TAMAMLANMADI = "Denetim tamamlanmadı — tutarlılık doğrulanmadı.";
export const DENETIM_HATALI =
  "Denetim tamamlanmadı (iş hata ile bitti) — tutarlılık doğrulanmadı. 'Yeniden kontrol et' ile tekrar başlatın.";

export const AC_YOK_CASE_URETILEMEZ = "Kabul kriteri yok; case üretilemez";

/** Gereksinim, case üretimi işi hata ile bittiği için mi `failed`? */
export function uretimHatasiMi(g: Pick<Detay, "durum" | "son_hata">): boolean {
  // İki turda model üretimi (`model.generate`) de üretim işidir: yeniden denenir (011 F3).
  return g.durum === "failed" && (g.son_hata?.job_tur === URETIM_ISI || g.son_hata?.job_tur === "model.generate");
}

/** PO onayı var ve onaylanan içerik hâlâ ekrandaki içerik mi (hash'ler biliniyorsa)? */
export function poOnayiGuncel(g: Pick<Detay, "po" | "icerik_hash">): boolean {
  if (g.po.durum !== "approved") return false;
  return !g.po.onaylanan_hash || !g.icerik_hash || g.po.onaylanan_hash === g.icerik_hash;
}

/**
 * Case üretimi düşmüş gereksinimde PO onayı yeniden deneme için geçerli sayılır mı. Core onayı
 * `approved` + hash ile bildiriyorsa güncellik burada da kontrol edilir; core `failed` durumunda
 * onayı göstermiyorsa (eski sürüm: `not_requested`) karar sunucuya bırakılır — üretime yalnızca PO
 * onayından sonra girilebildiği için düşen üretimin onayı vardı ve core yeniden denemede PO
 * güncelliğini yeniden doğrular (Constitution I, sunucu tarafı). Bekleyen PO teyidi geçersizdir.
 */
export function poYenidenDenemedeGecerli(g: Pick<Detay, "po" | "icerik_hash">): boolean {
  if (g.po.durum === "approved") return poOnayiGuncel(g);
  return g.po.durum !== "pending";
}

/**
 * core `generate-cases` kabul kriteri eksik story'ye 422 döner; ham mesaj ("requirement: …
 * (ac_missing) …") alan öneki ve iç kod taşır. Kullanıcıya temiz Türkçe metin gösterilir.
 */
export function caseUretHatasi(e: unknown): never {
  if (e instanceof ApiError && e.status === 422 && /ac_missing|kabul kriter/i.test(e.detail)) {
    throw new ApiError(422, "Kabul kriteri olmayan gereksinimden case üretilemez. Önce PO'dan kabul kriterlerini alın.");
  }
  // 409 "… (durum: modeling)": ham durum kodu yerine etiket; üretim sürüyorsa "Üretim zaten başladı (…)".
  if (e instanceof ApiError && e.status === 409) {
    const metin = uretimCakismaMesaji(e.detail);
    if (metin) throw new ApiError(409, metin, { kod: e.kod, method: e.method, yol: e.yol, kayitId: e.kayitId });
  }
  throw e;
}

/** Jira kaynaklı story'de PO onayı yalnız Jira'dan verilir (ANALIZ 012 K6); portalda düğme yoktur. */
export const PO_ONAYI_JIRADA = "PO onayı Jira'da: story'ye tp-po-approved etiketi konur. Portalda PO onay düğmesi yoktur.";

/** PO "Geri çevir" (serbest metin, T04): gerekçe zorunlu, en çok 2000 karakter. */
function PoRetFormu({ gonder, vazgec, calisiyor }: { gonder: (gerekce: string) => void; vazgec: () => void; calisiyor: boolean }) {
  const [gerekce, setGerekce] = useState("");
  const [uyari, setUyari] = useState<string | null>(null);
  const id = useId();
  return (
    <form
      className="ret-formu"
      data-testid="po-ret-formu"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        if (!gerekce.trim()) return setUyari("Geri çevirme gerekçesi zorunludur.");
        setUyari(null);
        gonder(gerekce.trim());
      }}
    >
      <div className="alan">
        <label htmlFor={`${id}-gerekce`}>Geri çevirme gerekçesi</label>
        <textarea
          id={`${id}-gerekce`}
          value={gerekce}
          maxLength={2000}
          rows={3}
          required
          aria-required="true"
          aria-invalid={uyari ? true : undefined}
          aria-describedby={uyari ? `${id}-uyari` : undefined}
          placeholder="Analistin neyi değiştirmesi gerekiyor?"
          onChange={(e) => setGerekce(e.target.value)}
        />
      </div>
      {uyari && (
        <p id={`${id}-uyari`} className="hata-metin kucuk" role="alert">
          {uyari}
        </p>
      )}
      <div className="eylemler">
        <IslemDugmesi izin="requirement.po_reject_free_text" type="submit" tur="tehlike" calisiyor={calisiyor}>
          Geri çevir
        </IslemDugmesi>
        <button type="button" className="dugme dugme-hayalet" onClick={vazgec}>
          Vazgeç
        </button>
      </div>
    </form>
  );
}

/**
 * B2: Jira'sız (serbest metin) gereksinimde PO ön inceleme sorularını teyitle birlikte portalda
 * cevaplar. Cevap Jira yorum cevabının karşılığıdır (core `po_cevaplari`, "Qn: …") ve tasarım
 * modeli / case üretimi girdisine akar. Boş bırakılan soru "ayrı cevap yazılmadı" sayılır.
 */
function PoCevapAlanlari({
  sorular,
  cevaplar,
  degisti,
}: {
  sorular: OnIncelemeSorusu[];
  cevaplar: Record<string, string>;
  degisti: (id: string, metin: string) => void;
}) {
  const id = useId();
  return (
    <fieldset className="po-cevap-alanlari" data-testid="po-cevap-alanlari">
      <legend>Ön inceleme sorularına cevap (isteğe bağlı)</legend>
      <p className="soluk kucuk">Cevaplar onayla birlikte kaydedilir ve case üretimine PO cevabı olarak girer.</p>
      {sorular.map((q) => (
        <div className="alan" key={q.id}>
          <label htmlFor={`${id}-${q.id}`}>
            <strong className="mono">{q.id}</strong> {q.text}
          </label>
          <textarea
            id={`${id}-${q.id}`}
            rows={2}
            maxLength={4000}
            value={cevaplar[q.id] ?? ""}
            onChange={(e) => degisti(q.id, e.target.value)}
            data-testid={`po-cevap-${q.id}`}
          />
        </div>
      ))}
    </fieldset>
  );
}

function PoKarti({ g, yenile }: { g: Detay; yenile: () => void }) {
  const islem = useIslem();
  const [retAcik, setRetAcik] = useState(false);
  // B2: serbest metinde PO soru cevapları (soru kimliği → cevap); onayla birlikte gönderilir.
  const [cevaplar, setCevaplar] = useState<Record<string, string>>({});
  const bildir = useBildirim();
  const kisiAdi = useKisiAdi();
  const po = g.po;
  const onaylayan = poOnaylayanGoster(po, kisiAdi);
  // Serbest metin gereksinimin Jira story'si yok: PO teyidi portalda (`requirement.po_approve_free_text`).
  const serbest = g.kaynak === "free_text";
  // Onay var ve içerik onaydan sonra değişmediyse kapı geçilmiştir; sabit kural metni "henüz
  // geçilmedi" gibi okunmasın.
  const kapiGecildi =
    po.durum === "approved" && !(po.onaylanan_hash && g.icerik_hash && po.onaylanan_hash !== g.icerik_hash);
  // Analist kararıyla kapanmış (PO'ya sorulmayan) sorular cevap alanı almaz.
  const poYetkili = useIzin("requirement.po_approve_free_text");
  const cevaplanacak = poYetkili ? (g.on_inceleme?.questions ?? []).filter((q) => !q.kararla_cozuldu && !q.cevap) : [];
  return (
    <Kart baslik="PO teyidi" id={BOLUM_ID.po} className={`insan-kapisi ${kapiGecildi ? "kapi-gecti" : "kapi-bekliyor"}`}>
      {po.durum === "approved" ? (
        <>
          <p>
            <Cip ton="basari">Onaylı</Cip>{" "}
            <strong className={onaylayan.bilinmiyor ? "soluk" : undefined} title={onaylayan.ipucu} data-testid="po-onaylayan">
              {onaylayan.metin}
            </strong>{" "}
            · {tarih(po.zaman)}
            <span className="soluk"> · {po.kanal === "jira" ? "Jira etiketi (tp-po-approved)" : "Portal"}</span>
          </p>
          {po.onaylanan_hash && (
            <p className="soluk kucuk">
              Onaylanan içerik <span className="mono">{kisaHash(po.onaylanan_hash)}</span>
              {g.icerik_hash && po.onaylanan_hash !== g.icerik_hash && (
                <>
                  {" "}
                  · <strong className="hata-metin">içerik onaydan sonra değişti; yeniden PO teyidi gerekir</strong>
                </>
              )}
            </p>
          )}
        </>
      ) : po.durum === "pending" ? (
        <>
          <p>
            <Cip ton="uyari">Bekliyor</Cip>{" "}
            {serbest
              ? "Serbest metin gereksinim: PO teyidi portalda verilir."
              : "PO soruları Jira'da cevaplayıp tp-po-approved etiketini koyduğunda akış devam eder (15 sn'de bir kontrol edilir)."}
          </p>
          {!serbest && (
            <p className="soluk kucuk" data-testid="po-onay-ipucu">
              {PO_ONAYI_JIRADA}
            </p>
          )}
          {serbest && g.icerik_hash && (
            <p className="soluk kucuk">
              Onay, ekranda gördüğünüz içeriğe bağlanır (<span className="mono">{kisaHash(g.icerik_hash)}</span>); arada değişirse reddedilir.
            </p>
          )}
          {serbest && cevaplanacak.length > 0 && (
            <PoCevapAlanlari sorular={cevaplanacak} cevaplar={cevaplar} degisti={(id, m) => setCevaplar((c) => ({ ...c, [id]: m }))} />
          )}
          {serbest && (
            <div className="eylemler">
            <IslemDugmesi
              izin="requirement.po_approve_free_text"
              calisiyor={islem.calisiyor}
              onClick={async () => {
                // Gösterilen içeriğin hash'i gönderilir; arada değiştiyse 409 → ekran yenilenir.
                const s = await islem.calistir(() => api.poOnayla(g, cevaplar), { cakismada: yenile });
                if (s) {
                  bildir("PO teyidi verildi.");
                  yenile();
                }
              }}
            >
              PO olarak onayla
            </IslemDugmesi>
            {!retAcik && (
              <IslemDugmesi izin="requirement.po_reject_free_text" tur="ikincil" onClick={() => setRetAcik(true)}>
                Geri çevir
              </IslemDugmesi>
            )}
            </div>
          )}
          {serbest && retAcik && (
            <PoRetFormu
              calisiyor={islem.calisiyor}
              vazgec={() => setRetAcik(false)}
              gonder={async (gerekce) => {
                const s = await islem.calistir(() => api.poReddet(g, gerekce), { cakismada: yenile });
                if (s) {
                  setRetAcik(false);
                  bildir("Gereksinim PO tarafından geri çevrildi.");
                  yenile();
                }
              }}
            />
          )}
          {islem.hata && <HataKutusu hata={islem.hata} kaynak={islem.hataNesnesi} />}
        </>
      ) : uretimHatasiMi(g) ? (
        <p className="soluk" data-testid="po-uretim-hatasi">
          PO teyidi verilmişti; case üretimi hata ile bitti. Yeniden denemede onayın güncelliği sunucuda yeniden doğrulanır.
        </p>
      ) : (
        <p className="soluk">Henüz istenmedi. Doküman "son hâl" olunca PO teyidi istenir.</p>
      )}
      {kapiGecildi ? (
        <p className="kucuk" data-testid="po-kapisi">
          ✓ İnsan kapısı geçildi: PO onayı alındı, case üretimine geçilebilir.
        </p>
      ) : (
        <p className="soluk kucuk" data-testid="po-kapisi">
          İnsan kapısı: PO teyidi olmadan case üretimine geçilmez.
        </p>
      )}
    </Kart>
  );
}


const AC_BASLIGI = "🔑 Acceptance Criteria (Kabul Kriterleri)";

/** Doküman içi başlık (ET-13): sekme kartının h2'sinin altında h3; baştaki emoji süstür, ekran okuyucuya okunmaz. */
function DokumanBasligi({ metin }: { metin: string }) {
  const m = /^((?:\p{Extended_Pictographic}|\uFE0F|\u200D)+)\s*/u.exec(metin);
  if (!m) return <h3>{metin}</h3>;
  return (
    <h3>
      <span aria-hidden="true">{m[1]} </span>
      {metin.slice(m[0].length)}
    </h3>
  );
}

/** Story açıklaması Jira'daki gibi: şablon başlıkları, maddeler, numaralı akış; AC'ler şablondaki
 *  yerinde (QA Checklist'ten önce). Şablonsuz açıklamada AC listesi açıklamanın altındadır. */
function Dokuman({ g }: { g: Detay }) {
  const { bloklar, sablon } = dokumanBloklari(g.aciklama);
  const acler =
    g.kabul_kriterleri.length === 0 ? (
      <Uyari>
        Kabul kriteri yok. Story case üretimine gönderilmez; ön inceleme eksik kabul kriterlerini PO'ya soru olarak iletir.
      </Uyari>
    ) : (
      <ol className="ac-liste">
        {g.kabul_kriterleri.map((ac) => (
          <li key={ac.ref}>
            <span className="mono ac-ref">{ac.ref}</span> {ac.metin}
          </li>
        ))}
      </ol>
    );
  return (
    <div className="dokuman">
      {bloklar.map((b, i) => {
        switch (b.tur) {
          case "baslik":
            return <DokumanBasligi key={i} metin={b.metin} />;
          case "liste": {
            const Liste = b.numarali ? "ol" : "ul";
            return (
              <Liste key={i}>
                {b.maddeler.map((m, j) => (
                  <li key={j}>{m}</li>
                ))}
              </Liste>
            );
          }
          case "paragraf":
            return (
              <p key={i}>
                {b.satirlar.map((s, j) => (
                  <span key={j}>
                    {j > 0 && <br />}
                    {s}
                  </span>
                ))}
              </p>
            );
          case "ac":
            return (
              <section key={i}>
                <DokumanBasligi metin={AC_BASLIGI} />
                {acler}
              </section>
            );
        }
      })}
      {!sablon && acler}
    </div>
  );
}
