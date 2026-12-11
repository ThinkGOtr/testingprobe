// UX Ö16: üst çubuk bildirim zili (Home `/v1/inbox` vekili `GET /notifications`). Yalnız AI Probe
// kipinde çizilir; okunmamış sayısı erişilebilir adda, Home'a ulaşılamazsa sayı gizlenir ve kabuk kırılmaz.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { OturumProvider } from "../auth";
import { bildirimHedefi, bildirimKutusuUyarla, bildirimMetni, guvenliBaglanti } from "../api/bildirimler";
import { AIPROBE_KIPI, cagrildi, sahteSunucu, type SahteYol } from "../test/sahteSunucu";
import { BildirimProvider } from "./Bildirim";
import { zilEtiketi } from "./BildirimZili";
import { Kabuk } from "./Kabuk";
import { Rotalar } from "../App";

vi.mock("../lib/degistirici", () => ({
  DEGISTIRICI_SURUMU: "1.2.0",
  degistiriciyiYukle: () => Promise.reject(new Error("testte yüklenmez")),
}));

const ME = { id: "u1", kullanici_adi: "ayse-analyst", rol: "analyst", gorunen_ad: "Ayşe · Analist", ad_soyad: "Ayşe", kisiler: {} };
const IID = "0123456789abcdef01234567";
const IID2 = "89abcdef0123456789abcdef";

const KUTU = {
  kullanilabilir: true,
  okunmamis: 2,
  ogeler: [
    {
      id: IID,
      template_key: "tp.ap_guard.misconfigured",
      params: { durum: 401 },
      deep_link: null,
      severity: "critical",
      mandatory: true,
      created_at: 1_764_500_000,
      read_at: null,
    },
    {
      id: IID2,
      template_key: "ap.protection.auto_enforced",
      params: { channels: "Asistan" },
      deep_link: "/ayarlar",
      severity: "info",
      mandatory: false,
      created_at: 1_764_400_000,
      read_at: null,
    },
  ],
};

function kabuk(yollar: Record<string, SahteYol>, basliklar: Record<string, string> = AIPROBE_KIPI) {
  const f = sahteSunucu({ "GET /auth/me": { govde: ME }, ...yollar }, basliklar);
  render(
    <MemoryRouter initialEntries={["/"]}>
      <OturumProvider>
        <BildirimProvider>
          <Kabuk />
        </BildirimProvider>
      </OturumProvider>
    </MemoryRouter>,
  );
  return f;
}

describe("BildirimZili", () => {
  it("okunmamış sayısı düğmede ve erişilebilir adda; panel bildirimleri Türkçe gösterir", async () => {
    kabuk({ "GET /notifications": { govde: KUTU }, [`POST /notifications/${IID}/read`]: { govde: { ok: true } } });
    const zil = await screen.findByRole("button", { name: "Bildirimler (2 okunmamış)" });
    expect(zil).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByTestId("bildirim-sayisi")).toHaveTextContent("2");
    await userEvent.click(zil);
    expect(zil).toHaveAttribute("aria-expanded", "true");
    const panel = screen.getByRole("region", { name: "Bildirimler" });
    expect(zil).toHaveAttribute("aria-controls", panel.id);
    expect(within(panel).getByText(/Agent Probe korumasına ulaşamıyor/)).toBeInTheDocument();
    expect(within(panel).getByText(/Kritik .* Zorunlu/)).toBeInTheDocument();
    // Göreli deep_link bağlantı olur; bağlantısız öğe düğmedir.
    expect(within(panel).getByRole("link", { name: /otomatik olarak Koruma moduna geçti \(Asistan\)/ })).toHaveAttribute("href", "/ayarlar");
  });

  it("öğeye tıklamak okundu işaretler (Home'a iletilir) ve sayıyı düşürür", async () => {
    const f = kabuk({ "GET /notifications": { govde: KUTU }, [`POST /notifications/${IID}/read`]: { govde: { ok: true } } });
    await userEvent.click(await screen.findByRole("button", { name: "Bildirimler (2 okunmamış)" }));
    const panel = screen.getByRole("region", { name: "Bildirimler" });
    await userEvent.click(within(panel).getByRole("button", { name: /Agent Probe korumasına ulaşamıyor/ }));
    expect(screen.getByRole("button", { name: "Bildirimler (1 okunmamış)" })).toBeInTheDocument();
    await waitFor(() => expect(cagrildi(f, "POST", `/notifications/${IID}/read`)).toHaveLength(1));
  });

  it("Esc paneli kapatır ve odağı zile geri verir", async () => {
    kabuk({ "GET /notifications": { govde: KUTU } });
    const zil = await screen.findByRole("button", { name: "Bildirimler (2 okunmamış)" });
    await userEvent.click(zil);
    await userEvent.click(within(screen.getByRole("region", { name: "Bildirimler" })).getByRole("button", { name: "Kapat" }));
    expect(zil).toHaveAttribute("aria-expanded", "false");
    expect(zil).toHaveFocus();
    await userEvent.click(zil);
    await userEvent.keyboard("{Escape}");
    expect(zil).toHaveAttribute("aria-expanded", "false");
    expect(zil).toHaveFocus();
  });

  it("Home'a ulaşılamıyor (kullanilabilir: false): sayı yok, panel 'alınamadı' der", async () => {
    kabuk({ "GET /notifications": { govde: { kullanilabilir: false, okunmamis: 0, ogeler: [] } } });
    const zil = await screen.findByRole("button", { name: "Bildirimler" });
    expect(screen.queryByTestId("bildirim-sayisi")).toBeNull();
    await userEvent.click(zil);
    expect(await screen.findByText("Bildirimler şu an alınamadı.")).toBeInTheDocument();
  });

  it("uç hata dönerse (eski core 404, 503) kabuk kırılmaz, sayı gizlenir", async () => {
    kabuk({ "GET /notifications": { status: 503, govde: { detail: "yok" } } });
    expect(await screen.findByRole("button", { name: "Bildirimler" })).toBeInTheDocument();
    expect(screen.queryByTestId("bildirim-sayisi")).toBeNull();
    expect(screen.getByRole("button", { name: "Çıkış" })).toBeInTheDocument();
  });

  it("yerel kipte zil yoktur ve uç çağrılmaz", async () => {
    const f = kabuk({ "GET /notifications": { govde: KUTU } }, {});
    expect(await screen.findByRole("button", { name: "Çıkış" })).toBeInTheDocument();
    expect(screen.queryByTestId("bildirim-zili")).toBeNull();
    expect(cagrildi(f, "GET", "/notifications")).toHaveLength(0);
  });
});

describe("bildirim yardımcıları", () => {
  it("zil etiketi", () => {
    expect(zilEtiketi(0)).toBe("Bildirimler");
    expect(zilEtiketi(3)).toBe("Bildirimler (3 okunmamış)");
  });

  it("yanıt savunmacı okunur", () => {
    expect(bildirimKutusuUyarla(null).kullanilabilir).toBe(false);
    expect(bildirimKutusuUyarla({ kullanilabilir: "evet" }).kullanilabilir).toBe(false);
    const k = bildirimKutusuUyarla({ kullanilabilir: true, okunmamis: -1, ogeler: [{ id: "a", severity: "x", params: 1 }, "bozuk", {}] });
    expect(k).toEqual({
      kullanilabilir: true,
      okunmamis: 0,
      ogeler: [{ id: "a", template_key: "", params: {}, deep_link: null, severity: "info", mandatory: false, created_at: null, read_at: null, resolved_at: null }],
    });
  });

  it("metin: bilinen şablon, params.title, anahtar", () => {
    expect(bildirimMetni({ template_key: "ap.install.paused", params: { reason: "bakım" } })).toBe(
      "Agent Probe bu projede duraklatıldı. Gerekçe: bakım",
    );
    expect(bildirimMetni({ template_key: "x.y.z", params: { title: "Başlık" } })).toBe("Başlık");
    expect(bildirimMetni({ template_key: "x.y.z", params: {} })).toBe("x.y.z");
  });

  it("bağlantı: yalnız göreli yol ya da https", () => {
    expect(guvenliBaglanti("/ayarlar")).toBe("/ayarlar");
    expect(guvenliBaglanti("//kotu.test/x")).toBeNull();
    expect(guvenliBaglanti("javascript:alert(1)")).toBeNull();
    expect(guvenliBaglanti("http://home.test/x")).toBeNull();
    expect(guvenliBaglanti("https://home.test/x")).toBe("https://home.test/x");
  });

  it("Ö-6: göreli Home yolu Home kökenine, TP rotası TP'ye gider; Home bilinmiyorsa bağlantısız", () => {
    const home = "https://home.test";
    expect(bildirimHedefi("/projects?oid=o1&pid=p1", home)).toBe("https://home.test/projects?oid=o1&pid=p1");
    expect(bildirimHedefi("/org?oid=o1&s=usage", home)).toBe("https://home.test/org?oid=o1&s=usage");
    expect(bildirimHedefi("/gereksinimler/12", home)).toBe("/gereksinimler/12");
    expect(bildirimHedefi("/ayarlar?x=1", null)).toBe("/ayarlar?x=1");
    expect(bildirimHedefi("/projects?oid=o1", null)).toBeNull();
    expect(bildirimHedefi("https://agent.test/app/setup", home)).toBe("https://agent.test/app/setup");
    expect(bildirimHedefi("//kotu.test/x", home)).toBeNull();
    expect(bildirimHedefi("/projects", "http://kotu.test")).toBeNull();
  });

  it("Ö-6: Home'un ürettiği /projects bağlantısı zilde Home adresine çözülür (TP 404'e gitmez)", async () => {
    const kutu = { ...KUTU, ogeler: [{ ...KUTU.ogeler[0], template_key: "ap.health.unreachable", deep_link: "/projects?oid=o1&pid=p1" }] };
    kabuk({ "GET /notifications": { govde: kutu } });
    await userEvent.click(await screen.findByRole("button", { name: /Bildirimler/ }));
    const panel = screen.getByRole("region", { name: "Bildirimler" });
    const a = within(panel).getByRole("link", { name: /Agent Probe'a ulaşılamıyor/ });
    expect(a.getAttribute("href")).toMatch(/^https:\/\/[^/]+\/projects\?oid=o1&pid=p1$/);
  });

  it("Ö-6: TP'de açılan Home yolu 404 yerine AI Probe'daki sayfayı önerir", async () => {
    sahteSunucu({ "GET /auth/me": { govde: ME }, "GET /notifications": { govde: KUTU } }, AIPROBE_KIPI);
    render(
      <MemoryRouter initialEntries={["/projects?oid=o1&pid=p1"]}>
        <OturumProvider>
          <BildirimProvider>
            <Rotalar />
          </BildirimProvider>
        </OturumProvider>
      </MemoryRouter>,
    );
    const a = await screen.findByTestId("home-yonlendirme");
    expect(a).toHaveAttribute("href", "https://home.test/projects?oid=o1&pid=p1");
  });

  it("Home duman Ö-6: çözülmüş sağlık bildirimi 'Çözüldü' olarak gösterilir", async () => {
    const kutu = { ...KUTU, okunmamis: 0, ogeler: [{ ...KUTU.ogeler[0], template_key: "ap.health.unreachable", read_at: 1_764_600_000, resolved_at: 1_764_600_000 }] };
    kabuk({ "GET /notifications": { govde: kutu } });
    await userEvent.click(await screen.findByRole("button", { name: "Bildirimler" }));
    const panel = screen.getByRole("region", { name: "Bildirimler" });
    expect(within(panel).getByTestId("bildirim-cozuldu")).toHaveTextContent(/^Çözüldü/);
    expect(within(panel).queryByText(/Kritik/)).toBeNull();
  });
});
