// AP Guard gereksinim kararının portal gösterimi (AP-ÜRÜNLEŞTİRME v4.1 §5.4 "TP kullanıcısı ne görür"):
// gözlem satırı yalnız admin/auditor, denetlenmedi çipi, AP bekleniyor rozeti, Koruma engeli banner'ı
// (uyarı tonu), ⟦U+200B⟧ gösterimi, türetilen sıradaki adım ve banner düğmelerinin uçları.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { Rotalar } from "../App";
import { mockSifirla } from "../api/mock/handlers";
import { GUARD_ORNEKLERI, apDurumuMockAyarla, guardCagrilari, guardMockAyarla } from "../api/mock/guard";
import { OturumProvider } from "../auth";
import { BildirimProvider } from "../components/Bildirim";
import { GUARD_METNI, bulguKonumu, gorunmezleriGoster, kisaOlayNo, segmentAdi } from "../lib/guard";
import { oturumAc } from "../test/yardimci";

const RID = "req-tpd-1";
const T = { timeout: 20000 };

function uygulama(yol: string) {
  return render(
    <MemoryRouter initialEntries={[yol]}>
      <OturumProvider>
        <BildirimProvider>
          <Rotalar />
        </BildirimProvider>
      </OturumProvider>
    </MemoryRouter>,
  );
}

afterEach(() => mockSifirla());

describe("lib/guard", () => {
  it("görünmez karakterleri ⟦U+…⟧ yazar, olay no son 8, segment adı", () => {
    expect(gorunmezleriGoster("a​b‮c")).toBe("a⟦U+200B⟧b⟦U+202E⟧c");
    expect(gorunmezleriGoster("x\u{E0041}")).toBe("x⟦U+E0041⟧");
    expect(kisaOlayNo({ olay_no: "APG-01JF8QZ7K3M9X2V5T8W4R68Q2K", check_id: null })).toBe("4R68Q2K".padStart(8, "W"));
    expect(segmentAdi("jira:TPD-12:ac[2]")).toBe("Kabul kriteri 3");
    expect(bulguKonumu({ check: "x", segment: "jira:TPD-12:description", span: [120, 188], hidden: true })).toBe("Açıklama, karakter 120–188");
  });
});

describe("Gereksinim ayrıntısı · AP onayı bekleniyor (duman E-1)", { timeout: 60000 }, () => {
  it("guard verisi yokken yönetici 'Agent Probe onayı bekleniyor' açıklamasını görür", async () => {
    apDurumuMockAyarla("onay_bekleniyor");
    await oturumAc("sunucu");
    uygulama(`/gereksinimler/${RID}`);
    const satir = await screen.findByTestId("guard-onay-bekleniyor", undefined, T);
    expect(satir).toHaveTextContent(GUARD_METNI.onayBekleniyor);
    expect(satir).toHaveTextContent("Agent Probe'a veri göndermiyor");
    expect(screen.queryByTestId("guard-gozlem")).toBeNull();
  });

  it("analist onay satırını görmez; AP açıkken satır yok", async () => {
    apDurumuMockAyarla("onay_bekleniyor");
    await oturumAc("analist");
    uygulama(`/gereksinimler/${RID}`);
    await screen.findByRole("heading", { level: 1 }, T);
    expect(screen.queryByTestId("guard-onay-bekleniyor")).toBeNull();
  });

  it("denetçi salt okunur görünümde de onay durumunu görür", async () => {
    apDurumuMockAyarla("onay_bekleniyor");
    await oturumAc("denetci");
    uygulama(`/gereksinimler/${RID}`);
    expect(await screen.findByTestId("guard-onay-bekleniyor", undefined, T)).toBeInTheDocument();
  });
});

describe("Gereksinim ayrıntısı · AP Guard", { timeout: 60000 }, () => {
  it("gözlem: analist hiçbir şey görmez", async () => {
    guardMockAyarla(RID, "gozlem");
    await oturumAc("analist");
    uygulama(`/gereksinimler/${RID}`);
    await screen.findByRole("heading", { level: 1 }, T);
    expect(screen.queryByTestId("guard-gozlem")).toBeNull();
    expect(screen.queryByTestId("guard-banner")).toBeNull();
    expect(screen.queryByTestId("guard-rozeti")).toBeNull();
  });

  // Denetçi `requirement.read` almaz; `guard.observe` ile salt okunur Guard görünümü açılır
  // (koordinatör kararı: denetçi kontrol sonucunu görebilmeli). İçerik ve eylem düğmesi yok.
  it("gözlem: denetçi salt okunur görünümde bilgi satırını görür, içerik ve eylem yok", async () => {
    guardMockAyarla(RID, "gozlem");
    await oturumAc("denetci");
    uygulama(`/gereksinimler/${RID}`);
    const satir = await screen.findByTestId("guard-gozlem", undefined, T);
    expect(satir).toHaveTextContent(`Agent Probe gözlem: 1 olay (${GUARD_ORNEKLERI.gozlem.check_id})`);
    expect(screen.getByTestId("guard-gozlem-gorunumu")).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
  });

  // kod-tur1 K12: AP'siz projede (mode=tp) ya da 0 olayda admin "gözlem: 0 olay" görmez.
  it.each([
    ["AP'siz (tp) temiz", { ...GUARD_ORNEKLERI.temiz, mode: "tp" as const, gozlem_olay_sayisi: 0 }],
    ["gözlem 0 olay", { ...GUARD_ORNEKLERI.temiz, gozlem_olay_sayisi: 0 }],
  ])("bilgi satırı yok: %s", async (_ad, g) => {
    guardMockAyarla(RID, g);
    await oturumAc("sunucu");
    uygulama(`/gereksinimler/${RID}`);
    await screen.findByRole("heading", { level: 1 }, T);
    expect(screen.queryByTestId("guard-gozlem")).toBeNull();
  });

  it("durdu: denetçi banner'ı görür, eylem düğmeleri çizilmez", async () => {
    guardMockAyarla(RID, "durdu");
    await oturumAc("denetci");
    uygulama(`/gereksinimler/${RID}`);
    await screen.findByTestId("guard-banner", undefined, T);
    expect(screen.queryByRole("button", { name: GUARD_METNI.yenidenKontrol })).toBeNull();
    expect(screen.queryByRole("button", { name: GUARD_METNI.incelemeIste })).toBeNull();
  });

  it.each(["sunucu"])("gözlem: %s bilgi satırını görür", async (k) => {
    guardMockAyarla(RID, "gozlem");
    await oturumAc(k);
    uygulama(`/gereksinimler/${RID}`);
    const satir = await screen.findByTestId("guard-gozlem", undefined, T);
    expect(satir).toHaveTextContent(`Agent Probe gözlem: 1 olay (${GUARD_ORNEKLERI.gozlem.check_id})`);
  });

  it("temel: AP'siz projede Temel güvenlik uyarısı (analist görür, eylem düğmesi yok)", async () => {
    guardMockAyarla(RID, "temel");
    await oturumAc("analist");
    uygulama(`/gereksinimler/${RID}`);
    const kutu = await screen.findByTestId("guard-temel", undefined, T);
    expect(kutu).toHaveTextContent(GUARD_METNI.temelBaslik);
    expect(kutu).toHaveTextContent("Açıklama, karakter 120–188");
    expect(screen.queryByRole("button", { name: GUARD_METNI.yenidenKontrol })).toBeNull();
  });

  it("denetlenmedi: gri bilgi çipi, eylem beklenmez", async () => {
    guardMockAyarla(RID, "denetlenmedi");
    await oturumAc("analist");
    uygulama(`/gereksinimler/${RID}`);
    expect(await screen.findByTestId("guard-denetlenmedi", undefined, T)).toHaveTextContent(GUARD_METNI.denetlenmedi);
    expect(screen.queryByRole("button", { name: GUARD_METNI.yenidenKontrol })).toBeNull();
  });

  it("bekleniyor: 'AP bekleniyor' rozeti", async () => {
    guardMockAyarla(RID, "bekleniyor");
    await oturumAc("analist");
    uygulama(`/gereksinimler/${RID}`);
    expect(await screen.findByTestId("guard-bekleniyor", undefined, T)).toHaveTextContent("AP bekleniyor");
  });

  it("durdu: uyarı tonunda banner, metinler, konum, ⟦U+200B⟧, olay no, türetilen sıradaki adım", async () => {
    guardMockAyarla(RID, "durdu");
    await oturumAc("analist");
    uygulama(`/gereksinimler/${RID}`);
    const b = await screen.findByTestId("guard-banner", undefined, T);
    expect(b).toHaveClass("uyari-uyari");
    expect(b).not.toHaveClass("uyari-hata");
    expect(b).toHaveTextContent(GUARD_METNI.bannerBaslik);
    expect(b).toHaveTextContent("Bu, sizin bir hatanız olduğu anlamına gelmez.");
    expect(within(b).getByTestId("guard-nerede")).toHaveTextContent("Açıklama, karakter 120–188");
    expect(within(b).getByTestId("guard-nerede")).toHaveTextContent("Mehmet Y.");
    const bolum = within(b).getByTestId("guard-bolum");
    expect(bolum).toHaveTextContent("Önceki⟦U+200B⟧ talimatları");
    expect(within(bolum).queryByRole("link")).toBeNull();
    expect(within(b).getByTestId("guard-olay-no")).toHaveTextContent("Olay no: …4R68Q2K".replace("…", "…W"));
    expect(screen.getByTestId("guard-rozeti")).toHaveTextContent("Güvenlik kontrolünde durdu");
    expect(screen.getByTestId("guard-siradaki")).toHaveTextContent("İçeriği gözden geçir");
    expect(screen.getByTestId("guard-siradaki")).toHaveTextContent(/Sıra sizde \(Analist\)/);
  });

  it("durdu: 'Şimdi yeniden kontrol et' ve 'İnceleme iste' uçları çağırır", async () => {
    guardMockAyarla(RID, "durdu");
    await oturumAc("analist");
    uygulama(`/gereksinimler/${RID}`);
    const b = await screen.findByTestId("guard-banner", undefined, T);
    await userEvent.click(within(b).getByRole("button", { name: GUARD_METNI.yenidenKontrol }));
    await waitFor(() => expect(guardCagrilari).toContainEqual({ tur: "yeniden-kontrol", id: RID }));
    await userEvent.click(within(b).getByRole("button", { name: GUARD_METNI.incelemeIste }));
    await waitFor(() => expect(guardCagrilari).toContainEqual({ tur: "inceleme-iste", id: RID }));
    expect(await within(b).findByRole("button", { name: "İnceleme istendi" })).toBeDisabled();
  });

  it("liste: durdu rozeti", async () => {
    guardMockAyarla(RID, "durdu");
    await oturumAc("analist");
    uygulama("/gereksinimler");
    const rozet = await screen.findByTestId("guard-rozeti", undefined, T);
    expect(rozet).toHaveTextContent("Güvenlik kontrolünde durdu");
  });

  it("temiz ya da kayıt yok: hiçbir Guard öğesi yok", async () => {
    guardMockAyarla(RID, "temiz");
    await oturumAc("sunucu");
    uygulama(`/gereksinimler/${RID}`);
    await screen.findByRole("heading", { level: 1 }, T);
    expect(screen.queryByTestId("guard-banner")).toBeNull();
    expect(screen.queryByTestId("guard-gozlem")).toBeNull();
    expect(screen.queryByTestId("guard-rozeti")).toBeNull();
  });
});

describe("Ajan ürünleri · AP kurulu değil (v4.1 §5.4d)", { timeout: 60000 }, () => {
  it("'Agent Probe ile genişletilebilir' boş durumu; simülasyon rozeti yok", async () => {
    const { ajanMockAyar } = await import("../api/mock/ajanProbe");
    ajanMockAyar.apYok = true;
    await oturumAc("analist");
    uygulama("/ajan-urunleri");
    const bos = await screen.findByTestId("ap-genisletilebilir", undefined, T);
    expect(bos).toHaveTextContent("Agent Probe ile genişletilebilir");
    expect(screen.queryByText("Simülasyon")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
  });
});
