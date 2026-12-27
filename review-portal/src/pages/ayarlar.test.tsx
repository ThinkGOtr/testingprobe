// AP-ÜRÜNLEŞTİRME G7: Ayarlar ekranı — yalnız tp.* düzenlenir; ortak ayarlar salt okunur kart
// ("AI Probe'da düzenle →"); yeniden başlatma bandı; Home hataları anlaşılır gösterilir.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { Rotalar } from "../App";
import { ApiError, yapilandir } from "../api/http";
import { mockIstek } from "../api/mock/handlers";
import { OturumProvider } from "../auth";
import { BildirimProvider } from "../components/Bildirim";
import { oturumAc } from "../test/yardimci";
import { BEKLEYEN_METNI, BILINMEYEN_JIRA_KULLANICISI, ORTAK_BASLIK, OTOMASYON_BAGLANTISI, gonderilecekDeger, okunurDeger } from "./Ayarlar";

function uygulama() {
  return render(
    <MemoryRouter initialEntries={["/ayarlar"]}>
      <OturumProvider>
        <BildirimProvider>
          <Rotalar />
        </BildirimProvider>
      </OturumProvider>
    </MemoryRouter>,
  );
}

type Cagri = { method: string; path: string; govde: unknown };
function izle(ozel?: (c: Cagri) => unknown) {
  const cagrilar: Cagri[] = [];
  yapilandir({
    mock: async (method, path, q, govde) => {
      const c = { method, path, govde };
      cagrilar.push(c);
      const o = ozel?.(c);
      if (o !== undefined) return o;
      return mockIstek(method, path, q, govde);
    },
  });
  return cagrilar;
}

describe("Ayarlar", () => {
  it("tp.* grupları düzenlenir; ortak ayarlar salt okunur kartta ve AI Probe bağlantısıyla", async () => {
    izle();
    await oturumAc("muhendis");
    uygulama();
    const ortak = await screen.findByRole("region", { name: ORTAK_BASLIK });
    const kaynaklar = within(ortak).getByTestId("ortak-resources");
    expect(kaynaklar).toHaveTextContent("Jira proje anahtarı");
    expect(kaynaklar).toHaveTextContent("BAYI");
    const link = within(kaynaklar).getByRole("link", { name: "AI Probe'da düzenle →" });
    expect(link).toHaveAttribute("href", expect.stringContaining("s=resources"));
    // Ortak kartta düzenlenebilir denetim yok; sır değeri gösterilmez.
    expect(within(ortak).queryAllByRole("textbox")).toHaveLength(0);
    expect(within(ortak).getByTestId("ortak-environments")).toHaveTextContent("Tanımlı (değer gösterilmez)");
    // TP grubu düzenlenebilir.
    const gece = screen.getByLabelText("Gece koşusu saati");
    expect(gece).not.toBeDisabled();
    // Yeniden başlatma bandı.
    expect(screen.getByTestId("ayarlar-bekleyen")).toHaveTextContent(BEKLEYEN_METNI);
  });

  it("değişen tp.* anahtarını PUT /settings ile gönderir", async () => {
    const cagrilar = izle();
    await oturumAc("muhendis");
    uygulama();
    const gece = await screen.findByLabelText("Gece koşusu saati");
    await userEvent.clear(gece);
    await userEvent.type(gece, "4");
    const grup = screen.getByTestId("grup-automation");
    await userEvent.click(within(grup).getByRole("button", { name: "Kaydet" }));
    await waitFor(() => expect(cagrilar.some((c) => c.method === "PUT" && c.path === "/settings")).toBe(true));
    const put = cagrilar.find((c) => c.method === "PUT" && c.path === "/settings")!;
    expect(put.govde).toEqual({ values: { "tp.ci.nightly_hour": 4 }, secrets: {} });
  });

  it("B26: otomasyon ayarı etkili değerle salt okunur, Otomasyon ekranına yönlendirir ve gönderilmez", async () => {
    const cagrilar = izle();
    await oturumAc("muhendis");
    uygulama();
    const tetik = await screen.findByRole("switch", { name: "Jira durum tetiği" });
    expect(tetik).not.toBeChecked();
    expect(tetik).toBeDisabled();
    const grup = screen.getByTestId("grup-automation");
    expect(within(grup).getByRole("link", { name: OTOMASYON_BAGLANTISI })).toHaveAttribute("href", "/otomasyon");
    const gece = screen.getByLabelText("Gece koşusu saati");
    await userEvent.clear(gece);
    await userEvent.type(gece, "4");
    await userEvent.click(within(grup).getByRole("button", { name: "Kaydet" }));
    await waitFor(() => expect(cagrilar.some((c) => c.method === "PUT" && c.path === "/settings")).toBe(true));
    const put = cagrilar.find((c) => c.method === "PUT" && c.path === "/settings")!;
    expect(put.govde).toEqual({ values: { "tp.ci.nightly_hour": 4 }, secrets: {} });
  });

  it("Home hatasını (forbidden_key) anlaşılır gösterir", async () => {
    izle((c) => {
      if (c.method === "PUT" && c.path === "/settings") {
        throw new ApiError(403, "Bu ayarı değiştirme yetkiniz yok (AI Probe'daki rolünüz yetmiyor).", { kod: "forbidden_key" });
      }
      return undefined;
    });
    await oturumAc("muhendis");
    uygulama();
    const gece = await screen.findByLabelText("Gece koşusu saati");
    await userEvent.clear(gece);
    await userEvent.type(gece, "5");
    await userEvent.click(within(screen.getByTestId("grup-automation")).getByRole("button", { name: "Kaydet" }));
    expect(await screen.findByText(/AI Probe'daki rolünüz yetmiyor/)).toBeInTheDocument();
  });

  it("invalid_values alan hatasını alanın yanında gösterir", async () => {
    izle((c) => {
      if (c.method === "PUT" && c.path === "/settings") {
        throw new ApiError(400, "Bazı ayarlar kaydedilemedi; işaretli alanları düzeltin.", {
          kod: "invalid_values",
          govde: { kod: "invalid_values", alanlar: { "tp.ci.nightly_hour": "readonly" }, alan_aciklamalari: { "tp.ci.nightly_hour": "Salt okunur" } },
        });
      }
      return undefined;
    });
    await oturumAc("muhendis");
    uygulama();
    const gece = await screen.findByLabelText("Gece koşusu saati");
    await userEvent.clear(gece);
    await userEvent.type(gece, "6");
    await userEvent.click(within(screen.getByTestId("grup-automation")).getByRole("button", { name: "Kaydet" }));
    expect(await screen.findByText("Gece koşusu saati: Salt okunur")).toBeInTheDocument();
  });

  it("Denetçi salt okur: Kaydet düğmesi yok; Test Uzmanı ekranı görmez", async () => {
    izle();
    await oturumAc("denetci");
    const ilk = uygulama();
    await screen.findByRole("region", { name: ORTAK_BASLIK });
    expect(screen.queryByRole("button", { name: "Kaydet" })).toBeNull();
    ilk.unmount();
    await oturumAc("testci");
    uygulama();
    expect(await screen.findByText("Bu ekran için yetkiniz yok.")).toBeInTheDocument();
  });

  it("form değerini türüne çevirir", () => {
    expect(gonderilecekDeger({ anahtar: "a", etiket: "a", tur: "int", duzenlenebilir: true }, "12")).toEqual({ deger: 12 });
    expect(gonderilecekDeger({ anahtar: "a", etiket: "a", tur: "int", duzenlenebilir: true }, "x").hata).toBeTruthy();
    expect(gonderilecekDeger({ anahtar: "a", etiket: "a", tur: "list", duzenlenebilir: true }, "a, b")).toEqual({ deger: ["a", "b"] });
    expect(gonderilecekDeger({ anahtar: "a", etiket: "a", tur: "string", duzenlenebilir: true }, " ")).toEqual({ deger: null });
    expect(gonderilecekDeger({ anahtar: "a", etiket: "a", tur: "bool", duzenlenebilir: true }, true)).toEqual({ deger: true });
  });

  it("E-4: ortak alanın nesne/dizi değeri okunur ad listesi olarak gösterilir ([object Object] yok)", async () => {
    izle((c) => {
      if (c.method !== "GET" || c.path !== "/settings") return undefined;
      return {
        kaynak: "home",
        proje: { pid: "p1", ad: "Bayi Portalı" },
        duzenlenebilir: true,
        yeniden_giris_gerekli: false,
        gruplar: [],
        ortak: [
          {
            bolum: "ai_systems",
            etiket: "AI sistemleri",
            baglanti: null,
            alanlar: [
              {
                anahtar: "project.ai_systems",
                etiket: "AI sistemleri",
                tur: "json",
                duzenlenebilir: false,
                deger: [{ id: "tp-asistan", name: "Testing Probe Asistanı" }, { id: "hr", ad: "My HR Agent" }],
              },
            ],
          },
        ],
        home_links: {},
        bekleyen: [],
        bakim: null,
      };
    });
    await oturumAc("muhendis");
    uygulama();
    const grup = await screen.findByTestId("ortak-ai_systems");
    expect(grup).toHaveTextContent("Testing Probe Asistanı, My HR Agent");
    expect(grup).not.toHaveTextContent("[object Object]");
  });

  it("K-10: PO onaycıları Jira görünen adıyla; çözülemeyen kimlik ham gösterilmez (ipucunda)", async () => {
    izle();
    await oturumAc("muhendis");
    uygulama();
    const kaynaklar = await screen.findByTestId("ortak-resources");
    expect(kaynaklar).toHaveTextContent("PO onaycıları");
    expect(kaynaklar).toHaveTextContent(`Ürün Sahibi Örnek, ${BILINMEYEN_JIRA_KULLANICISI}`);
    expect(kaynaklar).not.toHaveTextContent("712020:");
    expect(within(kaynaklar).getByText("Ürün Sahibi Örnek")).toHaveAttribute("title", "Jira hesabı: 712020:po-ornek");
    expect(within(kaynaklar).getByText(BILINMEYEN_JIRA_KULLANICISI)).toHaveAttribute("title", "Jira hesabı: 712020:bilinmeyen");
    expect(within(kaynaklar).queryAllByRole("textbox")).toHaveLength(0); // salt okunur
  });

  it("okunurDeger: dizi, nesne ve çok dilli etiketler", () => {
    expect(okunurDeger([{ id: "a" }, { name: { tr: "Bot", en: "Bot EN" } }])).toBe("a, Bot");
    expect(okunurDeger([{ x: 1 }, { name: "N" }])).toBe("N (+1 kayıt)");
    expect(okunurDeger([{ x: 1 }])).toBe("1 kayıt");
    expect(okunurDeger([])).toBe("—");
    expect(okunurDeger({ url: "https://x", tablolar: ["t1", "t2"], acik: true })).toBe("url: https://x · tablolar: t1, t2 · acik: Açık");
    expect(okunurDeger({ name: "Postgres" })).toBe("Postgres");
    expect(okunurDeger(["a", 2])).toBe("a, 2");
  });

  it("tek düzenleme yeri: items_enum listesi onay kutularıyla düzenlenir, hepsi kaldırılınca boş liste yazılır", async () => {
    const cagrilar = izle((c) => {
      if (c.method === "PUT") return { ayarlar: null, degisen: ["tp.ci.sauce_triggers"] };
      if (c.method !== "GET" || c.path !== "/settings") return undefined;
      return {
        kaynak: "home",
        proje: { pid: "p1", ad: "Bayi Portalı" },
        duzenlenebilir: true,
        yeniden_giris_gerekli: false,
        gruplar: [
          {
            grup: "ci",
            etiket: "CI",
            alanlar: [
              {
                anahtar: "tp.ci.sauce_triggers",
                etiket: "Cihaz bulutu tetikleri",
                tur: "list",
                duzenlenebilir: true,
                coklu_secenekler: ["pr", "push"],
                secenek_etiketleri: { pr: "Çekme isteği (PR)", push: "Dala gönderim (push)" },
                deger: ["push"],
              },
            ],
          },
        ],
        ortak: [],
        home_links: {},
        bekleyen: [],
        bakim: null,
      };
    });
    await oturumAc("muhendis");
    uygulama();
    const kutular = await screen.findByTestId("coklu-tp.ci.sauce_triggers");
    expect(within(kutular).getByLabelText("Dala gönderim (push)")).toBeChecked();
    await userEvent.click(within(kutular).getByLabelText("Çekme isteği (PR)"));
    await userEvent.click(within(kutular).getByLabelText("Dala gönderim (push)"));
    await userEvent.click(within(screen.getByTestId("grup-ci")).getByRole("button", { name: "Kaydet" }));
    await waitFor(() => expect(cagrilar.some((c) => c.method === "PUT")).toBe(true));
    expect(cagrilar.find((c) => c.method === "PUT")!.govde).toEqual({ values: { "tp.ci.sauce_triggers": ["pr"] }, secrets: {} });
    expect(gonderilecekDeger({ anahtar: "a", etiket: "a", tur: "list", duzenlenebilir: true, coklu_secenekler: ["x"] }, "")).toEqual({ deger: [] });
  });
});
