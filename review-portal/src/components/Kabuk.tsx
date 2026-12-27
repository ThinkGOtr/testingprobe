import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { canliDerleme, cekirdekYetenekleri, mockDegisikligineAbone, mockUclari, mockZorunlu, ucVar, type Yetenekler } from "../api/http";
import { useBaglantiDurumu, useOlay, type BaglantiDurumu } from "../api/events";
import { islerimApi } from "../api/islerim";
import { ISLERIM_OLAYLARI } from "../pages/Islerim";
import { useGeciktirilmis } from "../hooks";
import type { ProjeOzelligi } from "../api/types";
import { DEMO_ROTALARI, useDemoModu, useIzin, useIzinler, useOturum, useOzellikler, useProjeBaglami } from "../auth";
import { izinVar, rolEtiketi, ROTA_IZINLERI } from "../lib/yetki";
import { useCapayaKaydir } from "../lib/capa";
import { TEMA_ETIKETI, useTema } from "../lib/tema";
import { OneriDugmesi } from "./asistan/OneriDugmesi";
import { paneliAc, sekmeSec, useAsistanHazir } from "./asistan/kontrol";
import { Ikon, type IkonAdi } from "./Ikon";
import { KabukDurumuSaglayici, useKabukDurumu } from "./KabukDurumu";
import { AiprobeDegistirici, useCikis } from "./AiprobeDegistirici";
import { BildirimZili } from "./BildirimZili";
import { useBildirim } from "./Bildirim";
import { sayfaAcildi } from "./ui";
import { RolSecici } from "./RolSecici";
import { ProjeRolYok, ProjeSaglayici, ProjeSecici, useProjeDurumu } from "./ProjeSecici";
import { useKimlikKipi, useKimlikServisiErisilemez } from "../lib/kimlikKipi";
import { formlariGeriYukle } from "../lib/formYedegi";

interface NavOgesi {
  yol: string;
  ad: string;
  /** Menü öğesinin dekoratif ikonu (aria-hidden; erişilebilir ad `ad`dır). */
  ikon: IkonAdi;
  /** Ekranın core'daki veri ucu. Canlı derlemede core bu ucu sunmuyorsa öğe pasiftir ("bu fazda yok"). */
  uc: readonly [string, string];
  /** Öğe bu proje özelliğine bağlı (`/auth/me` → `ozellikler`); özellik kapalıysa çizilmez. */
  ozellik?: ProjeOzelligi;
}

/** Menü öğeleri; görünürlük `ROTA_IZINLERI`'nden (ANALIZ 012 §4.2): izni olmayan öğe çizilmez. */
const NAV: { grup: string; ogeler: NavOgesi[] }[] = [
  {
    grup: "İş akışı",
    ogeler: [
      // TP UX IA-01/IA-02: rolün kuyruğu ilk öğe; rozet yalnız gerçek bekleyen iş sayısı (`GET /work-queue` `menu`).
      { yol: "/islerim", ad: "İşlerim", ikon: "yaptim", uc: ["GET", "/work-queue"] },
      { yol: "/gereksinimler", ad: "Gereksinimler", ikon: "gereksinim", uc: ["GET", "/requirements"] },
      { yol: "/caseler", ad: "Test case'leri", ikon: "caseler", uc: ["GET", "/cases"] },
      { yol: "/kod", ad: "Kod üretimi", ikon: "kod", uc: ["GET", "/scripts"] },
      { yol: "/kosular", ad: "Koşular", ikon: "kosu", uc: ["GET", "/runs"] },
      // TP UX IA-16: hata (triage) kuyruğu — sınıflandırılmamış hata sessizce kaybolmaz.
      { yol: "/hatalar", ad: "Hatalar", ikon: "soru", uc: ["GET", "/failures"] },
      { yol: "/bug-taslaklari", ad: "Bug taslakları", ikon: "bug", uc: ["GET", "/bug-drafts"] },
      // 013 (012'ye uyarlandı): katalogu Analist, Test Uzmanı ve Mühendis düzenler (`testdata.manage`);
      // otomasyon ayarlarını Analist ve Mühendis (`automation.manage`).
      { yol: "/test-verisi", ad: "Test verisi", ikon: "veri", uc: ["GET", "/test-data"] },
      { yol: "/otomasyon", ad: "Otomasyon", ikon: "otomasyon", uc: ["GET", "/automation-settings"] },
      // AP-ÜRÜNLEŞTİRME G7: TP'ye özgü ayarlar (AI Probe'a kullanıcı adına yazılır) + ortak ayarlar salt okunur.
      { yol: "/ayarlar", ad: "Ayarlar", ikon: "ayar", uc: ["GET", "/settings"] },
    ],
  },
  {
    grup: "İzleme",
    ogeler: [
      { yol: "/yol-haritasi", ad: "Demo yol haritası", ikon: "harita", uc: ["GET", "/requirements"] },
      { yol: "/kontrol-kulesi", ad: "Kontrol Kulesi", ikon: "kule", uc: ["GET", "/control-tower"] },
      { yol: "/demo", ad: "Demo kontrolleri", ikon: "demo", uc: ["POST", "/demo/break-locator"] },
      { yol: "/ajan-urunleri", ad: "Ajan ürünleri", ikon: "asistan", uc: ["GET", "/agent-probe/products"], ozellik: "ai_agent" },
      { yol: "/denetim", ad: "Denetim kaydı", ikon: "denetim", uc: ["GET", "/audit"] },
    ],
  },
];

const BAGLANTI: Record<BaglantiDurumu, { etiket: string; sinif: string }> = {
  bagli: { etiket: "Canlı olaylar", sinif: "bagli" },
  baglaniyor: { etiket: "Bağlanıyor…", sinif: "bekliyor" },
  yeniden: { etiket: "Yeniden bağlanıyor…", sinif: "uyari" },
  mock: { etiket: "Olaylar: örnek veri", sinif: "mock" },
  kapali: { etiket: "Olay akışı kapalı", sinif: "kapali" },
};

function useMockUclari(): string[] {
  const anlik = useSyncExternalStore(mockDegisikligineAbone, () => mockUclari().join("|"));
  return anlik ? anlik.split("|") : [];
}

/**
 * Canlı derlemede (VITE_MOCK=0) core'un uç listesi: menüde core'un henüz sunmadığı ekranlar
 * pasif gösterilir. Örnek veri derlemesinde ya da liste okunamazsa `null` (hepsi etkin).
 */
export function useCanliYetenekler(): Yetenekler | null {
  const [y, setY] = useState<Yetenekler | null>(null);
  useEffect(() => {
    if (!canliDerleme()) return;
    let iptal = false;
    void cekirdekYetenekleri().then((v) => {
      if (!iptal) setY(v);
    });
    return () => {
      iptal = true;
    };
  }, []);
  return y;
}

/**
 * TP UX IA-02: menü rozetleri — rota → çağıranın bekleyen iş sayısı (`GET /work-queue` `menu`). Rol
 * değişince ve kuyruğu etkileyen olaylarda tazelenir; okunamazsa rozet yok (uydurma sayı gösterilmez).
 */
function useMenuIsSayilari(etkin: boolean): Record<string, number> | null {
  const { kullanici } = useOturum();
  const [sayilar, setSayilar] = useState<Record<string, number> | null>(null);
  const [surum, setSurum] = useState(0);
  const tazele = useGeciktirilmis(() => setSurum((n) => n + 1));
  useOlay(tazele, ISLERIM_OLAYLARI);
  const rol = kullanici?.rol;
  useEffect(() => {
    if (!etkin) {
      setSayilar(null);
      return;
    }
    let iptal = false;
    islerimApi
      .isKuyrugu()
      .then((k) => !iptal && setSayilar(k.menu))
      .catch(() => !iptal && setSayilar(null));
    return () => {
      iptal = true;
    };
  }, [etkin, rol, surum]);
  return sayilar;
}

/** Üst çubuktaki proje bağlamı metni: "Organizasyon · Proje" (biri yoksa yalnız diğeri). */
export function projeMetni(b: { organizasyon: string | null; proje: string | null }): string {
  return [b.organizasyon, b.proje].filter(Boolean).join(" · ");
}

/** Avatar için baş harfler (en çok iki): "Cengizhan Gunaydin" → "CG", "sunucu" → "S". */
export function basHarfler(ad: string): string {
  const parcalar = ad.trim().split(/[\s._-]+/).filter(Boolean);
  return parcalar
    .slice(0, 2)
    .map((p) => p[0]!.toLocaleUpperCase("tr-TR"))
    .join("");
}

/**
 * Panel çizilince soru alanına (yoksa panel başlığına, o da yoksa panele) odak verir; birkaç kare
 * bekler. İlk düğme başlıktaki "Asistanı kapat" olduğu için belge sırasıyla ilk öğe seçilmez.
 */
function paneleOdaklan(kalan = 10): void {
  const panel = document.querySelector<HTMLElement>('[data-testid="asistan-paneli"]');
  if (!panel) {
    if (kalan > 0) setTimeout(() => paneleOdaklan(kalan - 1), 16);
    return;
  }
  const hedef = panel.querySelector<HTMLElement>("#asistan-soru:not([disabled])") ?? panel.querySelector<HTMLElement>("h2[tabindex]");
  if (hedef) hedef.focus();
  else {
    panel.tabIndex = -1;
    panel.focus();
  }
}

/** `.atla` yanında "Asistanı aç" atlama düğmesi: yalnız asistan kullanılabilirken. */
function AsistanaAtla() {
  const hazir = useAsistanHazir();
  if (!hazir) return null;
  return (
    <button
      type="button"
      className="atla atla-asistan"
      aria-label="Asistanı aç (panele atla)"
      onClick={() => {
        sekmeSec("sohbet");
        paneliAc();
        paneleOdaklan();
      }}
    >
      Asistanı aç
    </button>
  );
}

/** Kabuk; App düzeyinde `KabukDurumuSaglayici` yoksa kendi sağlayıcısını kurar. */
export function Kabuk() {
  const durum = useKabukDurumu();
  // Proje seçici durumu (liste, ortak değiştirici, 409/403 proje olayları) Kabuk boyunca tek kaynaktır.
  if (durum)
    return (
      <ProjeSaglayici>
        <KabukIcerik />
      </ProjeSaglayici>
    );
  return (
    <KabukDurumuSaglayici>
      <ProjeSaglayici>
        <KabukIcerik />
      </ProjeSaglayici>
    </KabukDurumuSaglayici>
  );
}

function KabukIcerik() {
  const { kullanici } = useOturum();
  const izinler = useIzinler();
  // Demo menü öğeleri (Demo yol haritası, Demo kontrolleri) demo kipi kapalıyken gizlenir.
  const demoModu = useDemoModu(izinVar(izinler, "demo.read", "demo.manage"));
  const olaylarAcik = useIzin("events.read");
  const ozellikler = useOzellikler();
  const projeBaglami = useProjeBaglami();
  const projeDurumu = useProjeDurumu();
  // Seçili proje biliniyorsa "Organizasyon · Proje" satırı seçiciyle birleşir (ortak değiştirici varsa onun menüsünde).
  const projeSecici = !!projeDurumu?.liste;
  const cikis = useCikis();
  const kip = useKimlikKipi();
  const kimlikServisiYok = useKimlikServisiErisilemez();
  const bildir = useBildirim();
  const baglanti = useBaglantiDurumu();
  const mockUclar = useMockUclari();
  const yetenekler = useCanliYetenekler();
  const [tema, temaDegistir] = useTema();
  const { menuAcik, menuAyarla: setMenuAcik } = useKabukDurumu()!;
  const konum = useLocation();
  const isSayilari = useMenuIsSayilari(!!kullanici && (!yetenekler || ucVar(yetenekler, "GET", "/work-queue")));

  const menuDugmesi = useRef<HTMLButtonElement>(null);
  const kabukRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLElement>(null);

  // Rota değişince menü kapanır. Açık mobil menüden gezinildiyse odak yeni sayfanın içeriğine (#ana-icerik,
  // "İçeriğe atla" hedefi, tabIndex=-1) taşınır: kapanan menüdeki bağlantı gizlenir, odak body'ye düşmez
  // (WCAG 2.4.3). Geniş ekranda (menü hep görünür) odak tıklanan bağlantıda kalır.
  const menuAcikRef = useRef(menuAcik);
  menuAcikRef.current = menuAcik;
  useEffect(() => {
    if (!menuAcikRef.current) return;
    setMenuAcik(false);
    // İçerik açık menüde inert; inert kaldırma efekti yeniden çizimde çalışır, odak ondan önce taşınır.
    const ana = document.getElementById("ana-icerik");
    if (ana) {
      ana.inert = false;
      ana.focus({ preventScroll: true });
    }
  }, [konum.pathname]);

  // Açık mobil menü geniş ekrana geçişte kapanır (geri daraltınca perdeyle yeniden açılmaz).
  useEffect(() => {
    if (!menuAcik || typeof window.matchMedia !== "function") return;
    const genis = window.matchMedia("(min-width: 861px)");
    const kapat = () => {
      if (genis.matches) setMenuAcik(false);
    };
    kapat();
    genis.addEventListener("change", kapat);
    return () => genis.removeEventListener("change", kapat);
  }, [menuAcik]);

  // Açık mobil menü Escape ile kapanır; odak menü düğmesine döner (kapanan menüde kalmaz).
  useEffect(() => {
    if (!menuAcik) return;
    const kapat = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      setMenuAcik(false);
      menuDugmesi.current?.focus();
    };
    document.addEventListener("keydown", kapat);
    return () => document.removeEventListener("keydown", kapat);
  }, [menuAcik]);

  // Açık mobil menü kipsel davranır (WCAG 2.4.11 / 2.4.3): menü düğmesi ve menü dışındaki her şey (İçeriğe atla ve
  // "Asistanı aç" atlamaları, marka, üst çubuğun sağı — öneri düğmesi dahil —, içerik ve Kabuk'un kardeşi olan yüzen
  // asistan başlatıcısı) inert olur; başlatıcının kabı perdenin altında gizlenir (asistan.css), menüyle yarışan ikinci
  // bir giriş kalmaz. Asistan paneli ile çekmece birbirini dışlar (KabukDurumu): menü açılınca açık panel kapanır,
  // panel açılınca menü kapanır. Tab yalnız menü düğmesi ile menü bağlantıları arasında döngüyle dolaşır, odak
  // menünün altında kalan içeriğe geçemez. Açılışta odak ilk menü bağlantısına taşınır. Kapanış: Escape, menü
  // düğmesi, perdeye dokunma ya da bir bağlantıyla gezinme (yukarıdaki efektler).
  useEffect(() => {
    if (!menuAcik) return;
    const kok = kabukRef.current;
    if (!kok) return;
    const arka = [
      ...kok.querySelectorAll<HTMLElement>(":scope > .atla, .ust-cubuk > .marka, .ust-cubuk > .ust-sag, #ana-icerik"),
      ...document.querySelectorAll<HTMLElement>(".asistan-baslatici"),
    ];
    for (const e of arka) e.inert = true;
    menuRef.current?.querySelector<HTMLElement>("a[href]")?.focus();
    // Döngü: son bağlantıdan Tab menü düğmesine, menü düğmesinden Shift+Tab son bağlantıya (sayfa dışına çıkmaz).
    const dongu = (e: KeyboardEvent) => {
      if (e.key !== "Tab" || e.altKey || e.ctrlKey || e.metaKey) return;
      const dugme = menuDugmesi.current;
      const baglantilar = [...(menuRef.current?.querySelectorAll<HTMLElement>("a[href], button:not(:disabled)") ?? [])];
      if (!dugme || baglantilar.length === 0) return;
      const sira = [dugme, ...baglantilar];
      const i = sira.indexOf(document.activeElement as HTMLElement);
      const hedef = e.shiftKey ? (i <= 0 ? sira[sira.length - 1] : null) : i === -1 || i === sira.length - 1 ? sira[0] : null;
      if (!hedef) return;
      e.preventDefault();
      hedef.focus();
    };
    document.addEventListener("keydown", dongu);
    return () => {
      document.removeEventListener("keydown", dongu);
      for (const e of arka) e.inert = false;
    };
  }, [menuAcik]);

  // AI Probe kipinde 401 → yeniden giriş öncesi yedeklenen form verisi aynı adrese dönünce geri konur
  // (lib/formYedegi.ts; yalnız aynı kullanıcı). `local` kipte yedek hiç yazılmaz.
  const kullaniciId = kullanici?.id;
  useEffect(() => {
    if (!kullaniciId || kip.kip === "local") return;
    return formlariGeriYukle(konum.pathname + konum.search, kullaniciId, (sayi) => {
      if (sayi > 0) bildir("Oturum yenilendi; kaydedilmemiş form verileriniz geri yüklendi.", "bilgi");
    });
  }, [konum.pathname, konum.search, kullaniciId, kip.kip, bildir]);

  // ET-16: rota değişimi = sayfa açılışı; açılışta var olan hata kutuları duyurulmaz (ui.tsx `Uyari`).
  // Çizim sırasında işaretlenir: sayfa bileşenleri Kabuk'tan sonra çizilir, efektten önce.
  const acilanYol = useRef<string | null>(null);
  if (acilanYol.current !== konum.pathname) {
    acilanYol.current = konum.pathname;
    sayfaAcildi();
  }

  // Öneri kartındaki "Git" çapası (`#bulgular` vb.): hedef bölüme kaydırır.
  useCapayaKaydir();

  const mockAktif = mockZorunlu() || mockUclar.length > 0;
  const b = BAGLANTI[baglanti];

  return (
    <div className="kabuk" ref={kabukRef}>
      <a className="atla" href="#ana-icerik">
        İçeriğe atla
      </a>
      <AsistanaAtla />
      <header className="ust-cubuk">
        <button
          ref={menuDugmesi}
          type="button"
          className="menu-dugmesi"
          aria-expanded={menuAcik}
          aria-controls="yan-menu"
          onClick={() => setMenuAcik((m) => !m)}
        >
          <Ikon ad="menu" />
          <span className="gorunmez">Menü</span>
        </button>
        <NavLink to="/" className="marka">
          <span className="marka-isaret" aria-hidden="true" />
          <span>
            {/* Dar ekranda (styles.css sonu): ≤440 px "Testing Probe", ≤360 px "TP"; erişilebilir ad hep tam. */}
            <span className="marka-tam">
              <span className="marka-on">
                <span className="marka-ai">AI</span> Testing
              </span>{" "}
              <strong>Probe</strong>
            </span>
            <span className="marka-kisa" aria-hidden="true">
              T<strong>P</strong>
            </span>{" "}
            <span className="marka-alt">İnceleme portalı</span>
          </span>
        </NavLink>
        <div className="ust-sag">
          {/* Öneri düğmesi grubun en solunda: yalnız kuralı olan ekranlarda çizildiği için sağa yaslı grupta
              görünüp kaybolması diğer öğeleri (ÖRNEK VERİ, bağlantı göstergesi) kaydırmaz. */}
          <OneriDugmesi />
          {mockAktif && (
            <span
              className="rozet rozet-mock"
              title={
                mockZorunlu()
                  ? "Portal örnek veri modunda (VITE_MOCK=1) derlendi. Gösterilen veriler gerçek değildir."
                  : `Şu uçlar henüz core-api'de yok; örnek veriyle cevaplandı:\n${mockUclar.join("\n")}`
              }
            >
              {/* Dar üst çubukta (≤360 px) görsel olarak "ÖRNEK"e kısalır: tam metin görsel gizlenir ama okunur,
                  kısa kopya yalnız görseldir (styles.css). */}
              <span className="rozet-mock-tam">ÖRNEK VERİ</span>
              <span className="rozet-mock-kisa" aria-hidden="true">
                ÖRNEK
              </span>
            </span>
          )}
          {/* Canlı olaylar rolün izniyle (events.read); Denetçi ve Görüntüleyici'de akış yok, gösterge de yok. */}
          {olaylarAcik && (
            <span className={`baglanti baglanti-${b.sinif}`} role="status" title={b.etiket}>
              <span className="nokta" aria-hidden="true" />
              <span className="baglanti-metin">{b.etiket}</span>
            </span>
          )}
          {/* Merkezi yapılandırma kipinde oturumun organizasyonu ve projesi ("Örnek Org · Örnek Proje"); yoksa hiç çizilmez. */}
          {projeSecici ? (
            <ProjeSecici />
          ) : (
            projeBaglami && (
              <span className="proje-baglami" role="group" aria-label="Organizasyon ve proje" data-testid="proje-baglami" title={projeMetni(projeBaglami)}>
                {projeMetni(projeBaglami)}
              </span>
            )
          )}
          {/* UX Ö16 + duman Ö-4: AP ve Home üst çubuğuyla aynı sıra — proje seçici → ürün değiştirici → zil;
              bildirim merkezi Home'dadır (yalnız AI Probe kipi). */}
          {kip.kip !== "local" && <AiprobeDegistirici />}
          {kip.kip !== "local" && kullanici && <BildirimZili />}
          <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={temaDegistir} aria-label={`${TEMA_ETIKETI[tema]} (değiştir)`}>
            <Ikon ad={tema === "koyu" ? "ay" : tema === "acik" ? "gunes" : "sistem"} />
          </button>
          {kullanici && (
            <div className="kullanici">
              <span className="kullanici-avatar" aria-hidden="true">
                {basHarfler(kullanici.ad_soyad || kullanici.kullanici_adi)}
              </span>
              <span className="kullanici-ad" title={`${kullanici.gorunen_ad ?? rolEtiketi(kullanici.rol)} (${kullanici.kullanici_adi})`}>
                {kullanici.ad_soyad || kullanici.kullanici_adi}
                {kullanici.ad_soyad && kullanici.ad_kaynak === "aiprobe" && (
                  <span className="kullanici-ad-kaynak" data-testid="ad-kaynak" title="Ad, AI Probe hesabından alındı">
                    {" "}
                    (AI Probe)
                  </span>
                )}
              </span>
              <RolSecici katmanli />
            </div>
          )}
          {/* ≤640 px'te Çıkış menü çekmecesindedir (T2-1): üst çubukta marka ve kare kontroller sığsın. */}
          <button
            type="button"
            className="dugme dugme-ikincil dugme-kucuk ust-cikis"
            onClick={() => void cikis()}
          >
            Çıkış
          </button>
        </div>
      </header>
      <div className="govde">
        <nav ref={menuRef} id="yan-menu" className={`yan-menu${menuAcik ? " acik" : ""}`} aria-label="Ana menü">
          {/* Dar ekranda (≤860 px) üst çubuktaki ad + rol seçici gizlidir: aynı seçici açık çekmecenin başında
              (çekmece yalnız dar ekranda açılır; geniş ekranda DOM'da ikinci bir seçici olmaz). */}
          {menuAcik && kullanici && (
            <div className="menu-kullanici" data-testid="menu-kullanici">
              <span className="menu-kullanici-ad">{kullanici.ad_soyad || kullanici.kullanici_adi}</span>
              <span className="menu-kullanici-rol">
                Rol: <RolSecici />
              </span>
              {projeSecici ? (
                <ProjeSecici yer="menu" />
              ) : (
                projeBaglami && (
                  <span className="menu-kullanici-rol" role="group" aria-label="Organizasyon ve proje">
                    {projeMetni(projeBaglami)}
                  </span>
                )
              )}
              {/* Yalnız ≤640 px'te görünür (üst çubuktaki Çıkış orada gizli; styles.css T2-1). */}
              <button type="button" className="dugme dugme-ikincil dugme-kucuk menu-cikis" onClick={() => void cikis()}>
                Çıkış
              </button>
            </div>
          )}
          {NAV.map((g) => {
            const ogeler = g.ogeler.filter(
              (o) =>
                izinVar(izinler, ...(ROTA_IZINLERI[o.yol] ?? [])) &&
                !(demoModu === false && DEMO_ROTALARI.includes(o.yol)) &&
                (!o.ozellik || ozellikler.acik(o.ozellik)),
            );
            if (ogeler.length === 0) return null;
            return (
              <div key={g.grup} className="menu-grup">
                <div className="menu-grup-baslik">{g.grup}</div>
                <ul>
                  {ogeler.map((o) => (
                    <li key={o.yol}>
                      {yetenekler && !ucVar(yetenekler, ...o.uc) ? (
                        <span
                          className="menu-oge menu-oge-pasif"
                          aria-disabled="true"
                          title="Bu fazda yok: çekirdek bu ekranın verisini henüz sunmuyor (örnek veri gösterilmez)."
                        >
                          <Ikon ad={o.ikon} />
                          <span>{o.ad}</span>
                          <span className="menu-oge-not">bu fazda yok</span>
                        </span>
                      ) : (
                      <NavLink to={o.yol} className={({ isActive }) => `menu-oge${isActive ? " aktif" : ""}`}>
                        <Ikon ad={o.ikon} />
                        <span>{o.ad}</span>
                        {(isSayilari?.[o.yol] ?? 0) > 0 && (
                          <span className="cip cip-bilgi menu-sayac" data-testid={`menu-sayac-${o.yol.slice(1)}`}>
                            <span aria-hidden="true">{isSayilari![o.yol]}</span>
                            <span className="gorunmez">({isSayilari![o.yol]} iş bekliyor)</span>
                          </span>
                        )}
                      </NavLink>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </nav>
        {/* Açık mobil menünün perdesi (yalnız ≤860 px görünür): dokununca/tıklayınca menü kapanır, odak menü
            düğmesine döner. Yalnız işaretçi kolaylığı; klavyede Escape ve menü düğmesi zaten kapatır. */}
        {menuAcik && (
          <div
            className="menu-perde"
            aria-hidden="true"
            onClick={() => {
              setMenuAcik(false);
              menuDugmesi.current?.focus();
            }}
          />
        )}
        <main id="ana-icerik" className="icerik" tabIndex={-1}>
          {kimlikServisiYok && (
            <div className="uyari-kutusu uyari-uyari kimlik-servisi-bandi" role="status" data-testid="kimlik-servisi-bandi">
              <strong>AI Probe kimlik servisine şu anda ulaşılamıyor.</strong> Oturumunuz süre sınırları içinde açık kalır; yeni
              giriş ve rol değiştirme bağlantı düzelene kadar yapılamaz.
            </div>
          )}
          {mockAktif && (
            <div className={`uyari-kutusu uyari-uyari ornek-veri-bandi${mockZorunlu() ? " ornek-veri-tam" : ""}`} role="note" data-testid="ornek-veri-bandi">
              <strong>ÖRNEK VERİ — gerçek değil.</strong>{" "}
              {mockZorunlu()
                ? "Bu portal örnek veriyle derlendi; sayılar ve oranlar ölçüm değildir."
                : "Bu ekrandaki verinin bir kısmı core'da henüz olmadığı için örnek veriden geliyor; sayılar ve oranlar ölçüm değildir."}
            </div>
          )}
          {/* B35: rol değişince (yeni rol hesabı → yeni kullanıcı kimliği) aynı ekran kalırsa sayfa yeniden kurulur ve
              verisini yeni rolle okur. */}
          {projeDurumu?.rolYok ? <ProjeRolYok /> : <Outlet key={kullaniciId ?? ""} />}
        </main>
      </div>
    </div>
  );
}
