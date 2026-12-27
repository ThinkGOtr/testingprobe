// Üst çubukta (sağ üst) etkin rol + atanmış rollerin listesi ve doğrudan geçiş.
//
// Kişinin AI Probe'da atanmış her Testing Probe rolü için ayrı bir rol hesabı vardır (JIT,
// `kimlik_bagi`); geçiş `POST /auth/aiprobe/rol-degistir` ile parola sormadan yapılır ve sonraki
// kararlar seçilen rol hesabı adına kaydedilir. Tek rollü oturumda ya da `local` kipte yalnız etkin
// rol etiketi gösterilir. Liste açılırken taze okunur (rol AI Probe'dan kaldırıldıysa görünmez).

import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { hataMesaji, oturumGecisiIle } from "../api/http";
import type { AiprobeHesabi, Kullanici } from "../api/types";
import { projeRolleri, useOturum } from "../auth";
import { useKimlikKipi } from "../lib/kimlikKipi";
import { izinVar, oturumIzinleri, rolEtiketi, rotaIzinleri } from "../lib/yetki";
import { useBildirim } from "./Bildirim";

/** `/auth/me` yarışında (yeni oturum çerezi yazılmadan 401) bir kez yeniden denemeden önce beklenen süre. */
export const ME_YENIDEN_DENEME_MS = 400;

/**
 * Rol değişiminden sonra kurulacak oturum: `/auth/me` tam oturumu verirse o; vermezse (401 — yeni
 * çerez henüz yazılmamış) rol değiştir yanıtındaki `k`. `k` kişiye ait `roles`/`product`/`products`/
 * `kisiler` alanlarını taşımaz: seçici kaybolmasın diye önceki oturumdan (aynı kişi) alınır. Rol
 * izinleri (`izinler`) önceki rolden asla taşınmaz.
 */
export function rolDegisimOturumu(k: Kullanici, onceki: Kullanici | null): Kullanici {
  if (!onceki) return k;
  return {
    ...k,
    roles: k.roles ?? onceki.roles,
    product: k.product ?? onceki.product,
    products: k.products ?? onceki.products,
    kisiler: k.kisiler ?? onceki.kisiler,
    ad_soyad: k.ad_soyad ?? onceki.ad_soyad,
    ad_kaynak: k.ad_kaynak ?? onceki.ad_kaynak,
    // Rol değişimi projeyi değiştirmez: seçili proje ve o projedeki roller korunur.
    proje: k.proje ?? onceki.proje,
    organizasyon: k.organizasyon ?? onceki.organizasyon,
    roller: k.roller ?? onceki.roller,
    projeler_sayisi: k.projeler_sayisi ?? onceki.projeler_sayisi,
  };
}

/** B35: rol değişiminden sonra yeni rolle görülemeyen ekranda verilen ek bildirim (açılış ekranına geçilir). */
export function rolEkranYokMetni(hedef: string): string {
  return `Bu rol önceki ekranı göremiyor; ${hedef === "/islerim" ? "İşlerim'e" : "rolün açılış ekranına"} geçildi.`;
}

/**
 * B35: yeni oturum `yol`daki ekranı görebilir mi — sayfa korumasıyla (`Korumali` → `ROTA_IZINLERI`) aynı tablo.
 * Tabloda olmayan (korumasız) yol her rolde açıktır.
 */
export function rolEkraniGorebilir(yol: string, k: Kullanici): boolean {
  const istenen = rotaIzinleri(yol);
  return istenen.length === 0 || izinVar(oturumIzinleri(k), ...istenen);
}

/** `/auth/me`; 401 ise kısa beklemeyle bir kez daha; yine olmazsa null. */
async function tamOturum(): Promise<Kullanici | null> {
  try {
    return await api.me();
  } catch {
    await new Promise((r) => setTimeout(r, ME_YENIDEN_DENEME_MS));
    return api.me().catch(() => null);
  }
}

/**
 * Rol hesaplarından seçili projede geçerli olanlar (`roller` yoksa hepsi; etkin hesap her zaman kalır).
 * Sunucu da süzer; bu, eski yanıtta başka projenin rolünün listelenmemesi içindir.
 */
export function projedekiHesaplar(hesaplar: AiprobeHesabi[], k: Kullanici | null): AiprobeHesabi[] {
  if (!k?.roller) return hesaplar;
  const izinli = new Set<string>(k.roller);
  return hesaplar.filter((h) => h.id === k.id || izinli.has(h.rol));
}

/**
 * `katmanli` (üst çubuk): menü `document.body`'ye çizilir (sabit konum, z-index 48). B29 (tur 3): üst
 * çubuk `.kabuk` yığın bağlamının içindedir; asistan paneli (kök bağlamda, 40) açıkken çubuğun içindeki
 * menü panelin arkasında kalıyordu. Çekmecedeki (dar ekran) seçici satır içi kalır.
 */
export function RolSecici({ katmanli = false }: { katmanli?: boolean } = {}) {
  const { kullanici, oturumKur } = useOturum();
  const kip = useKimlikKipi();
  const git = useNavigate();
  const adres = useLocation();
  const bildir = useBildirim();
  const kap = useRef<HTMLDivElement>(null);
  const dugme = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [acik, setAcik] = useState(false);
  const [konum, setKonum] = useState<CSSProperties | null>(null);
  const [hesaplar, setHesaplar] = useState<AiprobeHesabi[] | null>(null);
  const [hata, setHata] = useState<string | null>(null);
  const [gonderilen, setGonderilen] = useState<string | null>(null);

  // Çok proje: yalnız seçili projedeki roller (`/auth/me` → `roller`) sunulur.
  const cokRollu = kip.kip !== "local" && !!kullanici?.product && projeRolleri(kullanici).length > 1;

  useEffect(() => {
    if (!acik) return;
    let iptal = false;
    setHata(null);
    api
      .aiprobeHesaplar()
      .then((v) => !iptal && setHesaplar(projedekiHesaplar(v.hesaplar, kullanici)))
      .catch((e: unknown) => !iptal && setHata(hataMesaji(e)));
    const disTik = (e: MouseEvent) => {
      const hedef = e.target as Node;
      if (kap.current && !kap.current.contains(hedef) && !menuRef.current?.contains(hedef)) setAcik(false);
    };
    // Escape yalnız rol listesini kapatır: yakalama (capture) evresinde tüketilir ki mobil çekmecenin
    // (Kabuk) document dinleyicisi çekmeceyi de kapatmasın (defaultPrevented + yayılım durur). Odak rol
    // düğmesine döner.
    const tus = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      setAcik(false);
      dugme.current?.focus();
    };
    document.addEventListener("mousedown", disTik);
    document.addEventListener("keydown", tus, true);
    return () => {
      iptal = true;
      document.removeEventListener("mousedown", disTik);
      document.removeEventListener("keydown", tus, true);
    };
  }, [acik]);

  // Katmanlı menü düğmenin hemen altında, sağ kenarı düğmeyle hizalı (pencere boyutu değişince yeniden).
  useLayoutEffect(() => {
    if (!acik || !katmanli) return;
    const yerlestir = () => {
      const r = dugme.current?.getBoundingClientRect();
      if (r) setKonum({ top: r.bottom + 6, right: Math.max(8, document.documentElement.clientWidth - r.right) });
    };
    yerlestir();
    window.addEventListener("resize", yerlestir);
    // Menü gövdenin sonundadır: açılınca odak menüye taşınır (Tab sırası düğmeden menüye geçer), Esc düğmeye döndürür.
    menuRef.current?.focus();
    return () => window.removeEventListener("resize", yerlestir);
  }, [acik, katmanli]);

  if (!kullanici) return null;
  if (!cokRollu) return <span className="kullanici-rol">{rolEtiketi(kullanici.rol)}</span>;

  async function sec(h: AiprobeHesabi) {
    if (!kullanici || h.id === kullanici.id) {
      setAcik(false);
      return;
    }
    setGonderilen(h.id);
    setHata(null);
    try {
      // B37/B38: geçiş boyunca (ve öncesinde başlamış isteklerde) eski oturumun 401'i / akışın
      // `session.ended`'i yeniden girişe ya da tam sayfa yenilemeye götürmez.
      const yeni = await oturumGecisiIle(async () => {
        const k = await api.aiprobeRolDegistir(h.id);
        // Yanıtta `roles`/`product` yok: seçicinin kaybolmaması için tam oturum /auth/me'den. me 401
        // dönerse (yeni çerez yazılmadan yarış) oturum yanıttaki `k` ile kurulur ve akış sürer.
        const t = (await tamOturum()) ?? rolDegisimOturumu(k, kullanici);
        oturumKur(t);
        return t;
      });
      setAcik(false);
      // B35: yeni rol açık ekranı görebiliyorsa aynı ekranda kalınır (Kabuk sayfayı yeni kimlikle yeniden kurar,
      // veri yeni rolle okunur); göremiyorsa rolün açılış ekranına geçilir ve bildirimde söylenir.
      if (rolEkraniGorebilir(adres.pathname, yeni)) {
        bildir(`Rol değiştirildi: ${rolEtiketi(yeni.rol)}.`);
      } else {
        // İşlerim'i göremeyen rolde (ör. `dashboard.read` yok) rolün açılış ekranı (`/` → varsayilanSayfa).
        const hedef = rolEkraniGorebilir("/islerim", yeni) ? "/islerim" : "/";
        bildir(`Rol değiştirildi: ${rolEtiketi(yeni.rol)}. ${rolEkranYokMetni(hedef)}`);
        git(hedef, { replace: true });
      }
    } catch (e) {
      setHata(hataMesaji(e));
    } finally {
      setGonderilen(null);
    }
  }

  const menuCiz = (menu: JSX.Element) => (katmanli ? createPortal(menu, document.body) : menu);

  return (
    <div className="rol-secici" ref={kap}>
      <button
        ref={dugme}
        type="button"
        className="kullanici-rol rol-secici-dugme"
        aria-haspopup="menu"
        aria-expanded={acik}
        aria-label={`Etkin rol: ${rolEtiketi(kullanici.rol)} (rol değiştir)`}
        onClick={() => setAcik((a) => !a)}
      >
        {rolEtiketi(kullanici.rol)} <span aria-hidden="true">▾</span>
      </button>
      {acik && menuCiz(
        <div
          ref={menuRef}
          className={`rol-secici-menu${katmanli ? " rol-secici-menu-katmanli" : ""}`}
          role="menu"
          aria-label="Atanmış roller"
          tabIndex={katmanli ? -1 : undefined}
          style={katmanli ? (konum ?? { visibility: "hidden" }) : undefined}
          data-testid="rol-secici-menu"
          onBlur={(e) => {
            // Odak menüden ve düğmeden çıkınca (Tab ile sayfaya) menü kapanır.
            const sonraki = e.relatedTarget as Node | null;
            if (katmanli && sonraki && !menuRef.current?.contains(sonraki) && !kap.current?.contains(sonraki)) setAcik(false);
          }}
        >
          <p className="rol-secici-baslik">Rolleriniz</p>
          {!hesaplar && !hata && <p className="soluk" role="status">Yükleniyor…</p>}
          {hata && (
            <p className="alan-hata" role="alert">
              {hata}
            </p>
          )}
          {hesaplar?.map((h) => {
            const aktif = h.id === kullanici.id;
            return (
              <button
                key={h.id}
                type="button"
                role="menuitemradio"
                aria-checked={aktif}
                className={`rol-secici-oge${aktif ? " aktif" : ""}`}
                disabled={gonderilen !== null}
                onClick={() => void sec(h)}
              >
                <span>{rolEtiketi(h.rol)}</span>
                {aktif && <span className="rol-secici-isaret">etkin</span>}
                {gonderilen === h.id && <span className="soluk">geçiliyor…</span>}
              </button>
            );
          })}
        </div>,
      )}
    </div>
  );
}
