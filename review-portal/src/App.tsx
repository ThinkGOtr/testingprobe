import { useEffect, useState, type ReactNode } from "react";
import { canliDerleme, cekirdekYetenekleri, ucVar, type Yetenekler } from "./api/http";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { OlayProvider } from "./api/events";
import { bildirimHedefi } from "./api/bildirimler";
import { OturumProvider, useDemoModu, useIzin, useIzinler, useOturum, varsayilanSayfa } from "./auth";
import { BildirimProvider } from "./components/Bildirim";
import { Kabuk } from "./components/Kabuk";
import { AsistanPaneli } from "./components/asistan/AsistanPaneli";
import { BosDurum, Kart, SayfaBasligi, Yukleniyor } from "./components/ui";
import { BugTaslakDetay, BugTaslaklari } from "./pages/BugTaslaklari";
import { CaseReview } from "./pages/CaseReview";
import { AjanUrunleri } from "./pages/AjanUrunleri";
import { Denetim } from "./pages/Denetim";
import { DemoKontrolleri } from "./pages/DemoKontrolleri";
import { GereksinimDetay } from "./pages/GereksinimDetay";
import { Gereksinimler } from "./pages/Gereksinimler";
import { Giris } from "./pages/Giris";
import { HataDetay } from "./pages/HataDetay";
import { Hatalar } from "./pages/Hatalar";
import { Islerim } from "./pages/Islerim";
import { Kod } from "./pages/Kod";
import { KontrolKulesi } from "./pages/KontrolKulesi";
import { KosuDetay, Kosular } from "./pages/Kosular";
import { ScriptDetay } from "./pages/ScriptDetay";
import { Otomasyon } from "./pages/Otomasyon";
import { Ayarlar } from "./pages/Ayarlar";
import { TestCaseleri } from "./pages/TestCaseleri";
import { TestVerisiSayfasi } from "./pages/TestVerisi";
import { Yayin } from "./pages/Yayin";
import { YolHaritasi } from "./pages/YolHaritasi";
import { ROTA_IZINLERI } from "./lib/yetki";
import { IzinGerekli, OzellikGerekli } from "./components/IzinGerekli";
import { useKimlikKipi } from "./lib/kimlikKipi";
import { AiprobeGirisineYonlendir } from "./pages/AiprobeGiris";
import { RolSec } from "./pages/RolSec";
import { AsistanOturumu } from "./pages/AsistanOturumu";
import { KararTablolari } from "./pages/kalite/KararTablolari";

function OturumGerekli({ children }: { children: ReactNode }) {
  const { kullanici, yukleniyor } = useOturum();
  const { kip } = useKimlikKipi();
  const konum = useLocation();
  const olaylar = useIzin("events.read");
  if (yukleniyor) return <Yukleniyor metin="Oturum kontrol ediliyor…" />;
  // Yalnız AI Probe kipinde (yerel giriş kapalı) oturum yoksa doğrudan AI Probe girişine gidilir;
  // `local` ve `both` kipte giriş ekranı (both: yerel form + AI Probe düğmesi).
  if (!kullanici && kip === "aiprobe") return <AiprobeGirisineYonlendir devam={konum.pathname + konum.search} />;
  if (!kullanici) return <Navigate to="/giris" replace state={{ from: konum.pathname + konum.search }} />;
  // Canlı olaylar (SSE) `events.read` ister: Denetçi ve Görüntüleyici için akış açılmaz (ANALIZ 012 §6).
  // B37: rol değişiminde eski oturumun akışı kapanır, yenisi yeni çerezle açılır.
  return (
    <OlayProvider etkin={olaylar} oturumAnahtari={kullanici.id}>
      {children}
    </OlayProvider>
  );
}

function AnaSayfa() {
  const { kullanici } = useOturum();
  const izinler = useIzinler();
  const canli = canliDerleme();
  // Sistem Yöneticisi açılışı: demo kipinde Demo yol haritası, değilse Kontrol Kulesi.
  const demo = useDemoModu(izinler.has("demo.read"));
  const [yetenekler, setYetenekler] = useState<Yetenekler | null | undefined>(canli ? undefined : null);
  useEffect(() => {
    if (!canli) return;
    let iptal = false;
    void cekirdekYetenekleri().then((y) => !iptal && setYetenekler(y));
    return () => {
      iptal = true;
    };
  }, [canli]);
  if (!kullanici) return <Navigate to="/giris" replace />;
  // Canlı derlemede core'un uç listesi okunana kadar bekle (henüz olmayan ekrana yönlendirme yok).
  if (yetenekler === undefined || demo === undefined) return <Yukleniyor />;
  const y = yetenekler;
  return <Navigate to={varsayilanSayfa(kullanici.rol, y ? (m, yol) => ucVar(y, m, yol) : undefined, izinler, demo)} replace />;
}

/** AI Probe (Home) sayfalarının üst düzey yolları: TP'de açılırsa (eski bildirim bağlantısı) Home'a yönlendirilir. */
const HOME_YOLLARI = new Set(["projects", "org", "account", "apps", "admin"]);

function Bulunamadi() {
  const { home } = useKimlikKipi();
  const konum = useLocation();
  const ilk = konum.pathname.slice(1).split("/", 1)[0] ?? "";
  // Duman Ö-6: Home'un göreli bağlantısı (`/projects?oid=…`) TP'de açıldıysa 404 yerine AI Probe'daki sayfa önerilir.
  const homeAdresi = home && HOME_YOLLARI.has(ilk) ? bildirimHedefi(konum.pathname + konum.search, home) : null;
  return (
    <>
      <SayfaBasligi baslik="Sayfa bulunamadı" />
      <Kart>
        <BosDurum baslik={homeAdresi ? "Bu sayfa AI Probe'dadır." : "Aradığınız adres bu portalda yok."}>
          {homeAdresi && (
            <>
              <a href={homeAdresi} data-testid="home-yonlendirme">
                AI Probe'da aç
              </a>
              {" · "}
            </>
          )}
          <Link to="/">Ana sayfaya dön</Link>
        </BosDurum>
      </Kart>
    </>
  );
}

/** Sayfa koruması: rotanın izni `ROTA_IZINLERI`'nden (ANALIZ 012 §4.2; menü ve açılış ekranı aynı tablo). */
function Korumali({ yol, children }: { yol: string; children: ReactNode }) {
  return <IzinGerekli izin={ROTA_IZINLERI[yol]}>{children}</IzinGerekli>;
}

export function Rotalar() {
  return (
    <Routes>
      <Route path="/giris" element={<Giris />} />
      <Route path="/rol-sec" element={<RolSec />} />
      <Route
        element={
          <OturumGerekli>
            <Kabuk />
            {/* Portal asistanı (AI-ASISTAN-PLANI §11): Kabuk'un kardeşi, olay akışı içinde; /giris'te yok. */}
            <AsistanPaneli />
          </OturumGerekli>
        }
      >
        <Route index element={<AnaSayfa />} />
        <Route path="islerim" element={<Korumali yol="/islerim"><Islerim /></Korumali>} />
        <Route path="hatalar" element={<Korumali yol="/hatalar"><Hatalar /></Korumali>} />
        <Route path="gereksinimler" element={<Korumali yol="/gereksinimler"><Gereksinimler /></Korumali>} />
        <Route path="gereksinimler/:id" element={<Korumali yol="/gereksinimler/:id"><GereksinimDetay /></Korumali>} />
        <Route path="gereksinimler/:id/caseler" element={<Korumali yol="/gereksinimler/:id/caseler"><CaseReview /></Korumali>} />
        {/* 015 elle case: aynı sayfa, "Yeni case" formu açık (asistanın "case ekle" bağlantısı; yalnız `case.create`). */}
        <Route path="gereksinimler/:id/caseler/yeni" element={<Korumali yol="/gereksinimler/:id/caseler/yeni"><CaseReview yeniRotasi /></Korumali>} />
        {/* Yayın önizleme `publish.preview` (salt okunur); yayın düğmesi ayrıca `case.publish` ister. */}
        <Route path="gereksinimler/:id/yayin" element={<Korumali yol="/gereksinimler/:id/yayin"><Yayin /></Korumali>} />
        <Route path="gereksinimler/:id/karar-tablolari" element={<Korumali yol="/gereksinimler/:id/karar-tablolari"><KararTablolari /></Korumali>} />
        <Route path="caseler" element={<Korumali yol="/caseler"><TestCaseleri /></Korumali>} />
        <Route path="kod" element={<Korumali yol="/kod"><Kod /></Korumali>} />
        <Route path="kod/:id" element={<Korumali yol="/kod/:id"><ScriptDetay /></Korumali>} />
        <Route path="kosular" element={<Korumali yol="/kosular"><Kosular /></Korumali>} />
        <Route path="kosular/:id" element={<Korumali yol="/kosular/:id"><KosuDetay /></Korumali>} />
        <Route path="hatalar/:id" element={<Korumali yol="/hatalar/:id"><HataDetay /></Korumali>} />
        <Route path="bug-taslaklari" element={<Korumali yol="/bug-taslaklari"><BugTaslaklari /></Korumali>} />
        <Route path="bug-taslaklari/:id" element={<Korumali yol="/bug-taslaklari/:id"><BugTaslakDetay /></Korumali>} />
        <Route path="kontrol-kulesi" element={<Korumali yol="/kontrol-kulesi"><KontrolKulesi /></Korumali>} />
        <Route path="yol-haritasi" element={<Korumali yol="/yol-haritasi"><YolHaritasi /></Korumali>} />
        <Route path="denetim" element={<Korumali yol="/denetim"><Denetim /></Korumali>} />
        {/* Agent Probe (ürün AI ajanı) projede kapalıysa (`ozellikler.ai_agent`) ekran yerine "özellik kapalı". */}
        <Route path="ajan-urunleri" element={<Korumali yol="/ajan-urunleri"><OzellikGerekli ozellik="ai_agent"><AjanUrunleri /></OzellikGerekli></Korumali>} />
        <Route path="test-verisi" element={<Korumali yol="/test-verisi"><TestVerisiSayfasi /></Korumali>} />
        <Route path="otomasyon" element={<Korumali yol="/otomasyon"><Otomasyon /></Korumali>} />
        {/* AP-ÜRÜNLEŞTİRME G7: yalnız tp.* düzenlenir; ortak ayarlar salt okunur ("AI Probe'da düzenle →"). */}
        <Route path="ayarlar" element={<Korumali yol="/ayarlar"><Ayarlar /></Korumali>} />
        <Route path="demo" element={<Korumali yol="/demo"><DemoKontrolleri /></Korumali>} />
        {/* AP "TP kaydı" bağlantısı (e2e A-05): asistan oturumunu panelde açar. */}
        <Route path="asistan/oturum/:id" element={<IzinGerekli izin="assistant.use"><AsistanOturumu /></IzinGerekli>} />
        <Route path="*" element={<Bulunamadi />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <OturumProvider>
        <BildirimProvider>
          <Rotalar />
        </BildirimProvider>
      </OturumProvider>
    </BrowserRouter>
  );
}
