// AI Probe ortak girişi — portal (specs/010-aiprobe-sso T040–T043): kip core'un `X-TP-Kimlik`
// başlığından; local kipte arayüz değişmez.
import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { Rotalar } from "../App";
import { OturumProvider } from "../auth";
import { BildirimProvider } from "../components/Bildirim";
import {
  cikisYonlendirmesi,
  gezinti,
  guvenliDevam,
  kimlikBasligiAyristir,
  kimlikKipi,
  kimlikKipiniAyarla,
  useKimlikServisiErisilemez,
  yanitBasliklariniOku,
} from "../lib/kimlikKipi";
import { AIPROBE_KIPI, BOTH_KIPI, cagrildi, sahteSunucu } from "./sahteSunucu";

const ANALIST = { id: "u-analist", kullanici_adi: "ayse-analyst", rol: "analyst", gorunen_ad: "Ayşe · Analist", ad_soyad: "Ayşe", kisiler: {} };
const AIPROBE_ME = { ...ANALIST, product: "testing-probe", roles: ["analyst", "po"], products: { tp: ["analyst", "po"], ap: ["user"] } };
const YETKISIZ = { status: 401, govde: { detail: "Oturum açmanız gerekiyor" } };

function Konum() {
  const k = useLocation();
  return <output data-testid="konum">{k.pathname + k.search}</output>;
}

function uygulama(yol: string) {
  return render(
    <MemoryRouter initialEntries={[yol]}>
      <OturumProvider>
        <BildirimProvider>
          <Rotalar />
          <Konum />
        </BildirimProvider>
      </OturumProvider>
    </MemoryRouter>,
  );
}

describe("kimlik başlığı", () => {
  it("ayrıştırır; tanınmayan/eksik değer local, güvensiz köken atılır", () => {
    expect(kimlikBasligiAyristir("kip=aiprobe; home=https://home.test; urun=testing-probe")).toEqual({
      kip: "aiprobe",
      home: "https://home.test",
      urun: "testing-probe",
    });
    expect(kimlikBasligiAyristir(null).kip).toBe("local");
    expect(kimlikBasligiAyristir("kip=root").kip).toBe("local");
    expect(kimlikBasligiAyristir("kip=both; home=javascript:alert(1)").home).toBeNull();
    expect(kimlikBasligiAyristir("kip=both; home=http://evil.test").home).toBeNull();
  });

  it("continue yalnız göreli yol; çıkış yönlendirmesi yalnız home ya da aynı köken", () => {
    expect(guvenliDevam("/x?y=1")).toBe("/x?y=1");
    for (const k of ["//evil", "https://evil", "/a\\b", "x", "/a:b"]) expect(guvenliDevam(k)).toBe("/");
    kimlikKipiniAyarla({ kip: "aiprobe", home: "https://home.test" });
    expect(cikisYonlendirmesi("https://home.test/logout?product=testing-probe")).toBe("https://home.test/logout?product=testing-probe");
    expect(cikisYonlendirmesi("https://evil.test/logout")).toBeNull();
    expect(cikisYonlendirmesi(42)).toBeNull();
  });
});

describe("local kip (başlık yok): arayüz bugünküyle aynı", () => {
  it("401 → /giris yerel formu; AI Probe düğmesi, değiştirici, yönlendirme yok", async () => {
    sahteSunucu({ "GET /auth/me": YETKISIZ });
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/kosular");
    expect(await screen.findByLabelText("Kullanıcı adı")).toBeInTheDocument();
    expect(screen.getByTestId("konum")).toHaveTextContent("/giris");
    expect(screen.queryByText("AI Probe hesabıyla giriş yap")).not.toBeInTheDocument();
    expect(git).not.toHaveBeenCalled();
  });

  it("oturumda değiştirici ve uyarı bandı yok; çıkış /giris'e", async () => {
    const f = sahteSunucu({ "GET /auth/me": { govde: ANALIST }, "POST /auth/logout": { govde: { ok: true } } });
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/denetim");
    await screen.findByRole("button", { name: "Çıkış" });
    expect(screen.queryByTestId("aiprobe-degistirici")).not.toBeInTheDocument();
    expect(screen.queryByTestId("kimlik-servisi-bandi")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Çıkış" }));
    await waitFor(() => expect(screen.getByTestId("konum")).toHaveTextContent("/giris"));
    expect(cagrildi(f, "POST", "/auth/logout")).toHaveLength(1);
    expect(git).not.toHaveBeenCalled();
  });

  it("/rol-sec local kipte ana sayfaya döner (uç çağrılmaz)", async () => {
    const f = sahteSunucu({ "GET /auth/me": YETKISIZ });
    uygulama("/rol-sec");
    await waitFor(() => expect(screen.getByTestId("konum")).not.toHaveTextContent("/rol-sec"));
    expect(cagrildi(f, "GET", "/auth/aiprobe/hesaplar")).toHaveLength(0);
  });
});

describe("aiprobe kip", () => {
  it("oturum yoksa AI Probe girişine continue ile tam sayfa yönlendirir", async () => {
    sahteSunucu({ "GET /auth/me": YETKISIZ }, AIPROBE_KIPI);
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/gereksinimler/r1?sekme=bulgular");
    await waitFor(() => expect(git).toHaveBeenCalledWith("/api/auth/aiprobe/login?continue=%2Fgereksinimler%2Fr1%3Fsekme%3Dbulgular"));
    expect(screen.queryByLabelText("Kullanıcı adı")).not.toBeInTheDocument();
  });

  it("dönüşte oturum yine açılamıyorsa sonsuz döngü yerine 'Tekrar dene'", async () => {
    sessionStorage.setItem("tp-aiprobe-yonlendirme", JSON.stringify([Date.now(), Date.now(), Date.now()]));
    sahteSunucu({ "GET /auth/me": YETKISIZ }, AIPROBE_KIPI);
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/kosular");
    expect(await screen.findByRole("heading", { name: "Oturum açılamadı" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Tekrar dene" })).toHaveAttribute("href", "/api/auth/aiprobe/login?continue=%2Fkosular");
    expect(git).not.toHaveBeenCalled();
  });

  it("/giris: yerel form yok, yalnız AI Probe girişi", async () => {
    sahteSunucu({ "GET /auth/me": YETKISIZ }, AIPROBE_KIPI);
    uygulama("/giris");
    expect(await screen.findByRole("link", { name: "AI Probe hesabıyla giriş yap" })).toHaveAttribute("href", "/api/auth/aiprobe/login?continue=%2F");
    expect(screen.queryByLabelText("Kullanıcı adı")).not.toBeInTheDocument();
  });

  it("oturum ortasında 401: form verisi yedeklenir, AI Probe girişine gidilir", async () => {
    let me = 0;
    sahteSunucu(
      {
        "GET /auth/me": () => (me++ === 0 ? { govde: AIPROBE_ME } : YETKISIZ),
        "GET /audit": YETKISIZ,
      },
      AIPROBE_KIPI,
    );
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/denetim");
    await waitFor(() => expect(git).toHaveBeenCalledWith("/api/auth/aiprobe/login?continue=%2Fdenetim"));
  });

  it("uyarı durumu: başlıklı kullanıcı yanıtı açar, başlıksız kapatır; /auth/* (me hariç) dokunmaz", () => {
    const y = (b: Record<string, string>, ok = true) => ({ ok, headers: new Headers(b) });
    const { result } = renderHook(() => useKimlikServisiErisilemez());
    act(() => yanitBasliklariniOku(y({ ...AIPROBE_KIPI, "X-Aiprobe-Degraded": "1" }), "/requirements"));
    expect(kimlikKipi().kip).toBe("aiprobe");
    expect(result.current).toBe(true);
    act(() => yanitBasliklariniOku(y(AIPROBE_KIPI), "/auth/logout"));
    expect(result.current).toBe(true);
    act(() => yanitBasliklariniOku(y(AIPROBE_KIPI), "/requirements?x=1"));
    expect(result.current).toBe(false);
    // Core local'e dönerse (başlık yok) kip de döner.
    act(() => yanitBasliklariniOku(y({}, false), "/auth/me"));
    expect(kimlikKipi().kip).toBe("local");
  });

  it("X-Aiprobe-Degraded: uyarı bandı (role=status)", async () => {
    sahteSunucu({ "GET /auth/me": { govde: AIPROBE_ME, basliklar: { "X-Aiprobe-Degraded": "1" } } }, AIPROBE_KIPI);
    uygulama("/denetim");
    const band = await screen.findByTestId("kimlik-servisi-bandi");
    expect(band).toHaveTextContent("AI Probe kimlik servisine şu anda ulaşılamıyor");
    expect(band).toHaveAttribute("role", "status");
  });

  it("AI Probe kaynaklı ad üst çubukta '(AI Probe)' ile işaretlenir", async () => {
    sahteSunucu({ "GET /auth/me": { govde: { ...AIPROBE_ME, ad_kaynak: "aiprobe" } } }, AIPROBE_KIPI);
    uygulama("/denetim");
    const isaret = await screen.findByTestId("ad-kaynak");
    expect(isaret).toHaveTextContent("(AI Probe)");
    expect(isaret.closest(".kullanici-ad")).toHaveTextContent("Ayşe (AI Probe)");
  });

  it("yerel kaynaklı adda işaret yok", async () => {
    sahteSunucu({ "GET /auth/me": { govde: AIPROBE_ME } }, AIPROBE_KIPI);
    uygulama("/denetim");
    expect(await screen.findByText("Ayşe")).toBeInTheDocument();
    expect(screen.queryByTestId("ad-kaynak")).not.toBeInTheDocument();
  });

  it("çıkış yanıttaki AI Probe çıkış sayfasına gider; yabancı köken yok sayılır", async () => {
    const f = sahteSunucu(
      {
        "GET /auth/me": { govde: AIPROBE_ME },
        "POST /auth/logout": { govde: { ok: true, redirect: "https://home.test/logout?product=testing-probe" } },
      },
      AIPROBE_KIPI,
    );
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/denetim");
    await userEvent.click(await screen.findByRole("button", { name: "Çıkış" }));
    await waitFor(() => expect(git).toHaveBeenCalledWith("https://home.test/logout?product=testing-probe"));
    expect(cagrildi(f, "POST", "/auth/logout")).toHaveLength(1);
  });

  it("çıkış yanıtında yönlendirme yoksa (ya da yabancıysa) AI Probe ana sayfası", async () => {
    sahteSunucu(
      { "GET /auth/me": { govde: AIPROBE_ME }, "POST /auth/logout": { govde: { ok: true, redirect: "https://evil.test/x" } } },
      AIPROBE_KIPI,
    );
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/denetim");
    await userEvent.click(await screen.findByRole("button", { name: "Çıkış" }));
    await waitFor(() => expect(git).toHaveBeenCalledWith("https://home.test/"));
  });
});

describe("çıkış yarışı (canlı: çıkış → /api/auth/aiprobe/login → /rol-sec)", () => {
  const ssoyaGitti = (git: { mock: { calls: unknown[][] } }) => git.mock.calls.some(([u]) => String(u).includes("/auth/aiprobe/login"));

  it("çıkışta AI Probe girişine gidilmez; yalnız yanıttaki çıkış hedefine tam sayfa gidilir", async () => {
    const f = sahteSunucu(
      {
        "GET /auth/me": { govde: AIPROBE_ME },
        "POST /auth/logout": { govde: { ok: true, redirect: "https://home.test/" } },
      },
      AIPROBE_KIPI,
    );
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/denetim");
    await userEvent.click(await screen.findByRole("button", { name: "Çıkış" }));
    await waitFor(() => expect(git).toHaveBeenCalledWith("https://home.test/"));
    // Gezintiden sonra da (React yeniden çizimi, efektler) SSO tetiklenmez.
    await new Promise((r) => setTimeout(r, 20));
    expect(git).toHaveBeenCalledTimes(1);
    expect(ssoyaGitti(git)).toBe(false);
    expect(cagrildi(f, "GET", "/auth/aiprobe/login")).toHaveLength(0);
    expect(screen.getByTestId("konum")).not.toHaveTextContent("/rol-sec");
  });

  it("çıkış 401 dönse de (oturum zaten düşmüş) SSO yerine AI Probe ana sayfası", async () => {
    sahteSunucu({ "GET /auth/me": { govde: AIPROBE_ME }, "POST /auth/logout": YETKISIZ }, AIPROBE_KIPI);
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/denetim");
    await userEvent.click(await screen.findByRole("button", { name: "Çıkış" }));
    await waitFor(() => expect(git).toHaveBeenCalledWith("https://home.test/"));
    await new Promise((r) => setTimeout(r, 20));
    expect(ssoyaGitti(git)).toBe(false);
  });

  it("local kipte çıkış bugünkü gibi: kullanıcı boşalır, /giris", async () => {
    sahteSunucu({ "GET /auth/me": { govde: ANALIST }, "POST /auth/logout": { govde: { ok: true } } });
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/denetim");
    await userEvent.click(await screen.findByRole("button", { name: "Çıkış" }));
    await waitFor(() => expect(screen.getByTestId("konum")).toHaveTextContent("/giris"));
    expect(await screen.findByLabelText("Kullanıcı adı")).toBeInTheDocument();
    expect(git).not.toHaveBeenCalled();
  });
});

describe("both kip", () => {
  it("/giris yerel formu ve AI Probe düğmesini birlikte gösterir; 401 yönlendirmez", async () => {
    sahteSunucu({ "GET /auth/me": YETKISIZ }, BOTH_KIPI);
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/kosular");
    expect(await screen.findByLabelText("Kullanıcı adı")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "AI Probe hesabıyla giriş yap" })).toHaveAttribute("href", "/api/auth/aiprobe/login?continue=%2Fkosular");
    expect(git).not.toHaveBeenCalled();
  });
});

describe("/rol-sec", () => {
  const HESAPLAR = [
    { id: "h-analist", kullanici_adi: "ayse-analyst", rol: "analyst", gorunen_ad: "Ayşe · Analist" },
    { id: "h-po", kullanici_adi: "ayse-po", rol: "po", gorunen_ad: "Ayşe · PO" },
  ];

  it("girişte: hesaplar listelenir, seçim oturumu açar ve continue'ya döner", async () => {
    let oturum = false;
    const f = sahteSunucu(
      {
        "GET /auth/me": () => (oturum ? { govde: { ...AIPROBE_ME, rol: "po" } } : YETKISIZ),
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, continue: "/denetim" } },
        "POST /auth/aiprobe/rol-sec": () => {
          oturum = true;
          return { govde: { ...AIPROBE_ME, id: "h-po", rol: "po", continue: "/denetim" } };
        },
      },
      AIPROBE_KIPI,
    );
    vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/rol-sec?continue=%2Fdenetim");
    expect(await screen.findByRole("heading", { name: "Rol seçin" })).toBeInTheDocument();
    const liste = screen.getByRole("list", { name: "Rol hesapları" });
    expect(within(liste).getAllByRole("button")).toHaveLength(2);
    await userEvent.click(within(liste).getByRole("button", { name: /PO/ }));
    await waitFor(() => expect(screen.getByTestId("konum")).toHaveTextContent("/denetim"));
    const [istek] = cagrildi(f, "POST", "/auth/aiprobe/rol-sec");
    expect(JSON.parse(String(istek!.body))).toEqual({ app_user_id: "h-po" });
  });

  it("seçim süresi dolduysa (401) yeniden giriş bağlantısı", async () => {
    sahteSunucu({ "GET /auth/me": YETKISIZ, "GET /auth/aiprobe/hesaplar": YETKISIZ }, AIPROBE_KIPI);
    uygulama("/rol-sec?continue=%2Fkosular");
    expect(await screen.findByText("Rol seçiminin süresi doldu; yeniden giriş yapın.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Yeniden giriş yap" })).toHaveAttribute("href", "/api/auth/aiprobe/login?continue=%2Fkosular");
  });

  it("açık oturumda 'Rol değiştir': aktif hesap işaretli, rol-degistir çağrılır", async () => {
    const f = sahteSunucu(
      {
        "GET /auth/me": { govde: AIPROBE_ME },
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, aktif_id: "u-analist" } },
        "POST /auth/aiprobe/rol-degistir": { govde: { ...AIPROBE_ME, id: "h-po", rol: "po" } },
      },
      AIPROBE_KIPI,
    );
    uygulama("/rol-sec?continue=%2Fdenetim");
    expect(await screen.findByRole("heading", { name: "Rol değiştir" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /PO/ }));
    await waitFor(() => expect(cagrildi(f, "POST", "/auth/aiprobe/rol-degistir")).toHaveLength(1));
    expect(await screen.findByText("Rol değiştirildi: Ürün Sahibi (PO).")).toBeInTheDocument();
  });

  it("403 (bağlı olmayan hesap) Türkçe hata olarak gösterilir, oturum değişmez", async () => {
    sahteSunucu(
      {
        "GET /auth/me": { govde: AIPROBE_ME },
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, aktif_id: "u-analist" } },
        "POST /auth/aiprobe/rol-degistir": { status: 403, govde: { detail: "Bu rol AI Probe hesabınızda tanımlı değil", kod: "yasak" } },
      },
      AIPROBE_KIPI,
    );
    uygulama("/rol-sec");
    await userEvent.click(await screen.findByRole("button", { name: /PO/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Bu rol AI Probe hesabınızda tanımlı değil");
    expect(screen.getByTestId("konum")).toHaveTextContent("/rol-sec");
  });
});

describe("üst çubuk rol seçici", () => {
  const HESAPLAR = [
    { id: "u-analist", kullanici_adi: "ayse-analyst", rol: "analyst", gorunen_ad: "Ayşe · Analist" },
    { id: "h-po", kullanici_adi: "ayse-po", rol: "po", gorunen_ad: "Ayşe · PO" },
  ];

  it("rol-degistir 200 sonrası /auth/me 401 dönerse oturum yanıttaki rolle kurulur, seçici kaybolmaz", async () => {
    let meSayisi = 0;
    const f = sahteSunucu(
      {
        // İlk me: açık oturum; rol değişiminden sonrakiler 401 (yeni çerez henüz yazılmadı).
        "GET /auth/me": () => (meSayisi++ === 0 ? { govde: AIPROBE_ME } : YETKISIZ),
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, aktif_id: "u-analist" } },
        "POST /auth/aiprobe/rol-degistir": { govde: { id: "h-po", kullanici_adi: "ayse-po", rol: "po" } },
      },
      AIPROBE_KIPI,
    );
    uygulama("/gereksinimler");
    await userEvent.click(await screen.findByRole("button", { name: "Etkin rol: Analist (rol değiştir)" }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: /PO/ }));
    await waitFor(() => expect(cagrildi(f, "POST", "/auth/aiprobe/rol-degistir")).toHaveLength(1));
    expect(await screen.findByText("Rol değiştirildi: Ürün Sahibi (PO).")).toBeInTheDocument();
    // me bir kez yeniden denendi; oturum yanıttaki rolle kuruldu, giriş ekranına düşülmedi.
    expect(cagrildi(f, "GET", "/auth/me").length).toBeGreaterThanOrEqual(3);
    expect(await screen.findByRole("button", { name: "Etkin rol: Ürün Sahibi (PO) (rol değiştir)" })).toBeInTheDocument();
    expect(screen.getByTestId("konum")).not.toHaveTextContent("/giris");
  });

  it("B29 (tur 3): üst çubuk rol menüsü gövdeye katmanlı çizilir (asistan panelinin üstünde); seçim ve Escape çalışır", async () => {
    const f = sahteSunucu(
      {
        "GET /auth/me": { govde: AIPROBE_ME },
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, aktif_id: "u-analist" } },
        "POST /auth/aiprobe/rol-degistir": { govde: { ...AIPROBE_ME, id: "h-po", rol: "po" } },
      },
      AIPROBE_KIPI,
    );
    const u = userEvent.setup();
    uygulama("/gereksinimler");
    await screen.findAllByRole("banner");
    const cubuk = document.querySelector(".ust-cubuk") as HTMLElement;
    const rolDugmesi = await within(cubuk).findByRole("button", { name: "Etkin rol: Analist (rol değiştir)" });
    await u.click(rolDugmesi);
    const menu = await screen.findByRole("menu", { name: "Atanmış roller" });
    // Üst çubuğun (.kabuk yığın bağlamı) dışında, gövdenin çocuğu; sabit konumlu katman sınıfı.
    expect(cubuk.contains(menu)).toBe(false);
    expect(menu.parentElement).toBe(document.body);
    expect(menu).toHaveClass("rol-secici-menu-katmanli");
    expect(menu).toHaveFocus();
    await u.keyboard("{Escape}");
    expect(screen.queryByRole("menu", { name: "Atanmış roller" })).toBeNull();
    expect(rolDugmesi).toHaveFocus();
    // Menüdeki öğeye tıklama dış tık sayılmaz: seçim gönderilir.
    await u.click(rolDugmesi);
    await u.click(await screen.findByRole("menuitemradio", { name: /PO/ }));
    await waitFor(() => expect(cagrildi(f, "POST", "/auth/aiprobe/rol-degistir")).toHaveLength(1));
  });

  it("mobil çekmecede açık rol listesi Escape ile kapanır; çekmece açık kalır, odak rol düğmesine döner", async () => {
    sahteSunucu(
      {
        "GET /auth/me": { govde: AIPROBE_ME },
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, aktif_id: "u-analist" } },
      },
      AIPROBE_KIPI,
    );
    const u = userEvent.setup();
    uygulama("/gereksinimler");
    const menuDugmesi = await screen.findByRole("button", { name: "Menü" });
    await u.click(menuDugmesi);
    expect(menuDugmesi).toHaveAttribute("aria-expanded", "true");
    const cekmece = screen.getByTestId("menu-kullanici");
    const rolDugmesi = within(cekmece).getByRole("button", { name: "Etkin rol: Analist (rol değiştir)" });
    await u.click(rolDugmesi);
    expect(await within(cekmece).findByRole("menu", { name: "Atanmış roller" })).toBeInTheDocument();
    await u.keyboard("{Escape}");
    expect(within(cekmece).queryByRole("menu", { name: "Atanmış roller" })).toBeNull();
    expect(menuDugmesi).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("menu-kullanici")).toBeInTheDocument();
    expect(rolDugmesi).toHaveFocus();
    // Liste kapalıyken ikinci Escape çekmeceyi kapatır (Kabuk davranışı korunur).
    await u.keyboard("{Escape}");
    expect(menuDugmesi).toHaveAttribute("aria-expanded", "false");
  });

  it("B35: yeni rol açık ekranı görebiliyorsa aynı ekranda kalınır ve ekranın verisi yeniden okunur", async () => {
    let rol = "analyst";
    const f = sahteSunucu(
      {
        "GET /auth/me": () => ({ govde: { ...AIPROBE_ME, id: rol === "po" ? "h-po" : "u-analist", rol } }),
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, aktif_id: "u-analist" } },
        "POST /auth/aiprobe/rol-degistir": () => {
          rol = "po";
          return { govde: { ...AIPROBE_ME, id: "h-po", rol: "po" } };
        },
        "GET /requirements": { govde: [] },
      },
      AIPROBE_KIPI,
    );
    uygulama("/gereksinimler?durum=acik");
    await waitFor(() => expect(cagrildi(f, "GET", "/requirements").length).toBeGreaterThan(0));
    const okumaOnce = cagrildi(f, "GET", "/requirements").length;
    await userEvent.click(await screen.findByRole("button", { name: "Etkin rol: Analist (rol değiştir)" }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: /PO/ }));
    expect(await screen.findByText("Rol değiştirildi: Ürün Sahibi (PO).")).toBeInTheDocument();
    expect(screen.getByTestId("konum")).toHaveTextContent("/gereksinimler?durum=acik");
    await waitFor(() => expect(cagrildi(f, "GET", "/requirements").length).toBeGreaterThan(okumaOnce));
  });

  it("B35: yeni rol açık ekranı göremiyorsa İşlerim'e geçilir ve bildirimde söylenir", async () => {
    let rol = "analyst";
    sahteSunucu(
      {
        "GET /auth/me": () => ({ govde: { ...AIPROBE_ME, id: rol === "po" ? "h-po" : "u-analist", rol } }),
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, aktif_id: "u-analist" } },
        "POST /auth/aiprobe/rol-degistir": () => {
          rol = "po";
          return { govde: { ...AIPROBE_ME, id: "h-po", rol: "po" } };
        },
      },
      AIPROBE_KIPI,
    );
    // Script detayı `code.read` ister; Ürün Sahibi bu izni taşımaz (ROTA_IZINLERI).
    uygulama("/kod/s-1");
    await userEvent.click(await screen.findByRole("button", { name: "Etkin rol: Analist (rol değiştir)" }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: /PO/ }));
    expect(await screen.findByText("Rol değiştirildi: Ürün Sahibi (PO). Bu rol önceki ekranı göremiyor; İşlerim'e geçildi.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("konum")).toHaveTextContent("/islerim"));
  });

  it("B37/B38: rol değişiminde olay akışı yeni oturumla kurulur; eski akışın session.ended'i ve eski isteğin 401'i yönlendirmez", async () => {
    let rol = "analyst";
    let eskiIstekBitir: ((r: Response) => void) | null = null;
    const f = sahteSunucu(
      {
        "GET /auth/me": () => ({ govde: { ...AIPROBE_ME, id: rol === "po" ? "h-po" : "u-analist", rol } }),
        "GET /auth/aiprobe/hesaplar": { govde: { hesaplar: HESAPLAR, aktif_id: "u-analist" } },
        "POST /auth/aiprobe/rol-degistir": () => {
          rol = "po";
          return { govde: { ...AIPROBE_ME, id: "h-po", rol: "po" } };
        },
        "GET /requirements": { govde: [] },
      },
      AIPROBE_KIPI,
    );
    // Eski oturumla yolda kalan istek: rol değişiminden sonra 401 döner.
    const temel = f.getMockImplementation()!;
    f.mockImplementation((url: string, init: RequestInit = {}) =>
      url.startsWith("/api/runs") ? new Promise<Response>((r) => (eskiIstekBitir = r)) : temel(url, init),
    );
    const kaynaklar: { kapandi: boolean; dinleyiciler: Map<string, (e: MessageEvent) => void> }[] = [];
    class KayitliEventSource {
      onopen: (() => void) | null = null;
      onerror: (() => void) | null = null;
      onmessage: (() => void) | null = null;
      kapandi = false;
      dinleyiciler = new Map<string, (e: MessageEvent) => void>();
      constructor() {
        kaynaklar.push(this);
      }
      addEventListener(tur: string, fn: (e: MessageEvent) => void) {
        this.dinleyiciler.set(tur, fn);
      }
      removeEventListener(): void {}
      close() {
        this.kapandi = true;
      }
    }
    vi.stubGlobal("EventSource", KayitliEventSource);
    const git = vi.spyOn(gezinti, "git").mockImplementation(() => {});
    uygulama("/gereksinimler");
    await waitFor(() => expect(kaynaklar.length).toBeGreaterThan(0));
    const eski = kaynaklar[kaynaklar.length - 1];
    const { api } = await import("../api/client");
    const yoldaki = api.kosular().catch((e: unknown) => e);
    await waitFor(() => expect(eskiIstekBitir).not.toBeNull());
    await userEvent.click(await screen.findByRole("button", { name: "Etkin rol: Analist (rol değiştir)" }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: /PO/ }));
    expect(await screen.findByText("Rol değiştirildi: Ürün Sahibi (PO).")).toBeInTheDocument();
    // Akış yeni çerezle yeniden kuruldu; eskisi kapandı.
    await waitFor(() => expect(eski.kapandi).toBe(true));
    expect(kaynaklar.length).toBeGreaterThan(1);
    // Eski akışın geç gelen session.ended'i ve eski isteğin 401'i ne SSO'ya ne tam sayfa yenilemeye götürür.
    act(() => eski.dinleyiciler.get("session.ended")?.(new MessageEvent("session.ended", { data: "{}" })));
    eskiIstekBitir!(new Response(JSON.stringify({ detail: "Oturum gerekli" }), { status: 401, headers: { "Content-Type": "application/json" } }));
    expect(await yoldaki).toMatchObject({ status: 401 });
    await new Promise((r) => setTimeout(r, 50));
    expect(git).not.toHaveBeenCalled();
    expect(cagrildi(f, "GET", "/auth/me").length).toBeLessThanOrEqual(3);
    expect(screen.getByTestId("konum")).toHaveTextContent("/gereksinimler");
    expect(document.querySelector(".kullanici-rol")?.textContent).toContain("Ürün Sahibi");
  });

  it("B35: rolEkraniGorebilir sayfa korumasıyla aynı tabloyu kullanır", async () => {
    const { rolEkraniGorebilir } = await import("../components/RolSecici");
    const po = { id: "h-po", kullanici_adi: "ayse-po", rol: "po" } as never;
    const analist = { id: "u", kullanici_adi: "a", rol: "analyst" } as never;
    expect(rolEkraniGorebilir("/kod/s-1", po)).toBe(false);
    expect(rolEkraniGorebilir("/kod/s-1", analist)).toBe(true);
    expect(rolEkraniGorebilir("/gereksinimler/R-1", po)).toBe(true);
    // Tabloda olmayan (korumasız) yol her rolde açık.
    expect(rolEkraniGorebilir("/", po)).toBe(true);
    // core'un verdiği `izinler` rol kataloğuna üstün gelir.
    expect(rolEkraniGorebilir("/kod/s-1", { ...(po as object), izinler: ["code.read"] } as never)).toBe(true);
  });

  it("rolDegisimOturumu: kişi alanları önceki oturumdan, izinler asla", async () => {
    const { rolDegisimOturumu } = await import("../components/RolSecici");
    const onceki = { ...AIPROBE_ME, izinler: ["requirement.review"] } as never;
    const y = rolDegisimOturumu({ id: "h-po", kullanici_adi: "ayse-po", rol: "po" }, onceki);
    expect(y).toMatchObject({ id: "h-po", rol: "po", roles: ["analyst", "po"], product: "testing-probe" });
    expect(y.izinler).toBeUndefined();
  });
});
