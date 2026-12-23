// 015 elle case ekleme (specs/015-manuel-case/ANALIZ.md §4.1–§4.3): "Yeni case" düğmesinin görünürlüğü
// (rol + gereksinim durumu), form doğrulaması, 422 alan hataları, kayıt akışı (mock), "Asistana anlat"
// taslağının forma uygulanması, takip talimatında `mevcut_icerik`, `yardim_call_id`'nin kayda gitmesi,
// asistan hatası ve yoklamayı bırakma. Saf kurallar (lib/yeniCase) ve mock uçlarının sözleşmesi de burada.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Rotalar } from "../App";
import { api } from "../api/client";
import { ApiError } from "../api/http";
import { V3_GEREKSINIM_ID } from "../api/mock/caseV3";
import { ayar, mockVerisi } from "../api/mock/handlers";
import {
  kayitOzetiHesapla,
  MANUEL_DURUM_HATASI,
  manuelCaseAyar,
  OZETSIZ_YARDIM_HATASI,
  OZETSIZ_YENI_OGE_HATASI,
  YARDIM_KISISEL_METNI,
  YARDIM_SIR_METNI,
} from "../api/mock/manuelCase";
import type { CaseMetrikleri, TestCase, TestCaseIcerik } from "../api/types";
import { OturumProvider } from "../auth";
import {
  aiEtiketiniAyikla,
  bosIcerik,
  cakisanKapsamKimlikleri,
  caseYardimDurumuUyarla,
  formBosMu,
  hataMesajiCevir,
  icerikTemizle,
  istemciHatalari,
  kayitOzeti,
  ogeleriBirlestir,
  ONCELIK_GEREKCE_ONERISI,
  OZETSIZ_YENI_OGE_METNI,
  sonrakiKapsamKimligi,
  sonUretimOzeti,
  sunucuHatalari,
  taslagiFormaCevir,
  teknikTuret,
  yardimBagiSurerMi,
} from "../lib/yeniCase";
import { caseOzeti } from "../pages/CaseReview";
import { oturumAc } from "../test/yardimci";
import { BildirimProvider } from "./Bildirim";
import { caseYardimAyari } from "./YeniCase";

let konum = "";
function KonumIzle() {
  const l = useLocation();
  konum = `${l.pathname}${l.search}${l.hash}`;
  return null;
}

function uygulama(yol: string) {
  return render(
    <MemoryRouter initialEntries={[yol]}>
      <OturumProvider>
        <BildirimProvider>
          <Rotalar />
          <KonumIzle />
        </BildirimProvider>
      </OturumProvider>
    </MemoryRouter>,
  );
}

const TPD1 = "/gereksinimler/req-tpd-1/caseler";
const kararlarBasligi = () => screen.findByRole("heading", { name: "Case kararları", level: 2 });
const yeniDugme = () => screen.queryByRole("button", { name: "Yeni case" });
const form = () => screen.getByRole("form", { name: "Yeni case formu" });

/** İstemci denetiminden geçen asgari içerik (TPD-1 AC1, EP; teknik kapsam öğesinden türetilir). */
async function formuDoldur(u: UserEvent) {
  const f = within(form());
  await u.type(f.getByLabelText(/^Başlık/), "Geçersiz kuponla sipariş reddedilir");
  await u.click(f.getByRole("checkbox", { name: /^AC1\b/ }));
  // Kayıt özeti varsa kapsam öğesi listeden seçilir (§4.4), yoksa yazılır.
  const kapsam = f.getByRole("group", { name: /^Kapsadığı öğeler/ });
  const secenek = within(kapsam).queryAllByRole("checkbox", { name: /^EP-/ });
  if (secenek.length) await u.click(secenek[0]);
  else await u.type(f.getByLabelText("Kapsam öğesi kimlikleri"), "EP-I1");
  await u.type(f.getByLabelText("S1 eylem"), "Geçersiz kupon kodu girin");
  await u.type(f.getByLabelText("S1 beklenen"), "Hata mesajı görünür");
  await u.type(f.getByLabelText(/^Beklenen sonuç/), "Sipariş oluşmaz");
}

beforeEach(() => {
  caseYardimAyari.aralikMs = 0;
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe("Yeni case düğmesi: rol (case.create) ve gereksinim durumu", () => {
  it("Test Uzmanı, tamamlanmış (done) gereksinimde düğmeyi görür; tıklayınca form ?yeni=1 ile açılır", async () => {
    await oturumAc("testci");
    uygulama(TPD1);
    await kararlarBasligi();
    const u = userEvent.setup();
    await u.click(await screen.findByRole("button", { name: "Yeni case" }));
    expect(form()).toBeInTheDocument();
    expect(konum).toContain("yeni=1");
    // Form açıkken düğme gizlenir; Vazgeç formu kapatır, odak düğmeye döner.
    expect(yeniDugme()).toBeNull();
    await u.click(within(form()).getByRole("button", { name: "Vazgeç" }));
    await waitFor(() => expect(yeniDugme()).toHaveFocus());
    expect(konum).not.toContain("yeni=1");
  });

  it("cases_ready gereksinimde de görünür (v3)", async () => {
    await oturumAc("testci");
    uygulama(`/gereksinimler/${V3_GEREKSINIM_ID}/caseler`);
    expect(await screen.findByRole("button", { name: "Yeni case" })).toBeInTheDocument();
  });

  it.each(["analist", "muhendis", "po"])("%s rolünde düğme yok", async (k) => {
    await oturumAc(k);
    uygulama(TPD1);
    await kararlarBasligi();
    await screen.findAllByRole("article");
    expect(yeniDugme()).toBeNull();
  });

  it("uygun olmayan durumda düğme yok; ?yeni=1 bağlantısı nedeni söyler", async () => {
    await oturumAc("testci");
    uygulama("/gereksinimler/req-ft-1/caseler?yeni=1");
    expect(await screen.findByText(/Yeni case yalnız "Case review aşamasında" ya da tamamlanmış gereksinime eklenir/)).toBeInTheDocument();
    expect(yeniDugme()).toBeNull();
    expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull();
  });

  it("?yeni=1 Test Uzmanına formu açık getirir; yetkisiz role rol nedeni gösterilir", async () => {
    await oturumAc("testci");
    const { unmount } = uygulama(`${TPD1}?yeni=1`);
    expect(await screen.findByRole("form", { name: "Yeni case formu" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("heading", { name: "Yeni case" })).toHaveFocus());
    unmount();
    await api.logout();
    await oturumAc("analist");
    uygulama(`${TPD1}?yeni=1`);
    expect(await screen.findByText("Bu işlem için gereken rol: Test Uzmanı")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull();
  });

  it("/caseler/yeni rotası formu açık getirir; Vazgeç case inceleme rotasına döner (sorgu korunur)", async () => {
    await oturumAc("testci");
    uygulama(`${TPD1}/yeni?sekme=kararlar`);
    expect(await screen.findByRole("form", { name: "Yeni case formu" })).toBeInTheDocument();
    const u = userEvent.setup();
    await u.click(within(form()).getByRole("button", { name: "Vazgeç" }));
    await waitFor(() => expect(konum).toBe(`${TPD1}?sekme=kararlar`));
    expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull();
    await waitFor(() => expect(yeniDugme()).toHaveFocus());
  });

  it("/caseler/yeni rotası yalnız Test Uzmanına açık (case.create); diğer rolde form yok", async () => {
    await oturumAc("analist");
    uygulama(`${TPD1}/yeni`);
    expect(await screen.findByText("Bu ekran için yetkiniz yok.")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull();
  });
});

describe("form doğrulaması ve 422 alan hataları", () => {
  beforeEach(async () => {
    await oturumAc("testci");
  });

  it("boş formda istek gitmez; hata özeti odak alır, alanlar aria-invalid ve hata metnine bağlı", async () => {
    const olustur = vi.spyOn(api, "caseOlustur");
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    const ozet = await screen.findByTestId("yeni-case-hata-ozeti");
    await waitFor(() => expect(ozet).toHaveFocus());
    expect(ozet).toHaveTextContent("Başlık boş olamaz.");
    expect(ozet).toHaveTextContent("En az bir kabul kriteri seçin.");
    expect(ozet).toHaveTextContent("En az bir kapsam öğesi seçin.");
    // Öncelik gerekçesi önerilen metinle dolu gelir (Ö2): hata değil.
    expect(ozet).not.toHaveTextContent("Öncelik gerekçesi");
    expect(ozet).toHaveTextContent("Her adımın eylemi dolu olmalı");
    expect(olustur).not.toHaveBeenCalled();
    const baslik = within(form()).getByLabelText(/^Başlık/);
    expect(baslik).toHaveAttribute("aria-invalid", "true");
    expect(baslik).toHaveAccessibleDescription("Başlık boş olamaz.");
    // Özetteki alan bağlantısı alana götürür.
    await u.click(within(ozet).getByRole("button", { name: "Başlık" }));
    expect(baslik).toHaveFocus();
  });

  it("sunucu 422 `hatalar`ı alan bazında gösterilir; alana bağlanamayan madde özette kalır", async () => {
    vi.spyOn(api, "caseOlustur").mockRejectedValue(
      new ApiError(422, "Case içeriği geçersiz; alanları düzeltin.", {
        hatalar: ["title: Başlık bu setteki bir case ile çakışıyor.", "steps[0].expected: Beklenen sonuç ölçülebilir olmalı.", "Gizli değer maskeli görünüyor"],
      }),
    );
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    await formuDoldur(u);
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    const ozet = await screen.findByTestId("yeni-case-hata-ozeti");
    expect(ozet).toHaveTextContent("Sunucu case'i kaydetmedi");
    expect(ozet).toHaveTextContent("Gizli değer maskeli görünüyor");
    const baslik = within(form()).getByLabelText(/^Başlık/);
    expect(baslik).toHaveAttribute("aria-invalid", "true");
    expect(baslik).toHaveAccessibleDescription("Başlık bu setteki bir case ile çakışıyor.");
    expect(within(form()).getByRole("group", { name: /^Adımlar/ })).toHaveAccessibleDescription("S1 beklenen: Beklenen sonuç ölçülebilir olmalı.");
  });

  it("409 (çakışma) genel hata olarak gösterilir", async () => {
    vi.spyOn(api, "caseOlustur").mockRejectedValue(new ApiError(409, "Güncel sette aynı içerikte bir case zaten var."));
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    await formuDoldur(u);
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    expect(await screen.findByText("Güncel sette aynı içerikte bir case zaten var.")).toBeInTheDocument();
    expect(form()).toBeInTheDocument();
  });

  it("adım ekle / taşı / sil: sıra değişir, odak taşınan adımla gider", async () => {
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    const f = within(form());
    await u.type(f.getByLabelText("S1 eylem"), "birinci");
    await u.click(f.getByRole("button", { name: "Adım ekle" }));
    await waitFor(() => expect(f.getByLabelText("S2 eylem")).toHaveFocus());
    await u.type(f.getByLabelText("S2 eylem"), "ikinci");
    await u.click(f.getByRole("button", { name: "S2 adımını yukarı taşı" }));
    expect(f.getByLabelText("S1 eylem")).toHaveValue("ikinci");
    expect(f.getByLabelText("S2 eylem")).toHaveValue("birinci");
    await waitFor(() => expect(f.getByRole("button", { name: "S1 adımını aşağı taşı" })).toHaveFocus());
    await u.click(f.getByRole("button", { name: "S1 adımını sil" }));
    expect(f.getAllByTestId("yeni-case-adim")).toHaveLength(1);
    expect(f.getByLabelText("S1 eylem")).toHaveValue("birinci");
  });
});

describe("kayıt akışı (örnek veri)", () => {
  it("kayıt sonrası liste yenilenir; yeni case 'Elle yazıldı' rozetiyle taslak, kanal manuel", async () => {
    await oturumAc("testci");
    const once = mockVerisi().caseler.filter((c) => c.requirement_id === "req-tpd-1").length;
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    await formuDoldur(u);
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull());
    const yeni = mockVerisi().caseler.filter((c) => c.requirement_id === "req-tpd-1");
    expect(yeni).toHaveLength(once + 1);
    const c = yeni[yeni.length - 1];
    expect(c).toMatchObject({ kanal: "manuel", ai_generated: false, durum: "draft", mode: null });
    expect(c.icerik.title).toBe("Geçersiz kuponla sipariş reddedilir");
    expect(c.icerik.steps).toEqual([{ id: "S1", action: "Geçersiz kupon kodu girin", data: null, expected: "Hata mesajı görünür" }]);
    expect(konum).toContain(`#case-${c.id}`);
    expect(konum).not.toContain("yeni=1");
    const kart = await waitFor(() => {
      const el = document.getElementById(`case-${c.id}`);
      if (!el) throw new Error("kart yok");
      return el;
    });
    expect(within(kart).getByTestId("elle-yazildi-rozeti")).toHaveTextContent("Elle yazıldı");
    // Ö6: yardımsız elle case "Elle yazıldı"; "model çağrısı yok" ifadesi elle case'te kullanılmaz.
    expect(within(kart).queryByText(/model çağrısı yok/)).toBeNull();
    expect(within(kart).getAllByText("Elle yazıldı").length).toBeGreaterThan(0);
    expect(mockVerisi().denetim.some((d) => d.eylem === "case.manual_created" && d.nesne === c.id)).toBe(true);
  });

  it("/caseler/yeni rotasından kayıt: case inceleme rotasına, yeni karta dönülür", async () => {
    await oturumAc("testci");
    uygulama(`${TPD1}/yeni`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    await formuDoldur(u);
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull());
    const yeni = mockVerisi().caseler.filter((c) => c.requirement_id === "req-tpd-1");
    expect(konum).toBe(`${TPD1}#case-${yeni[yeni.length - 1].id}`);
    await waitFor(() => expect(document.getElementById(`case-${yeni[yeni.length - 1].id}`)).not.toBeNull());
  });
});

describe("Asistana anlat", () => {
  beforeEach(async () => {
    await oturumAc("testci");
  });

  it("boş forma taslak doğrudan uygulanır; kayıtta son yardımın ai_call_id'si yardim_call_id olarak gider", async () => {
    const olustur = vi.spyOn(api, "caseOlustur");
    const baslat = vi.spyOn(api, "caseYardimBaslat");
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    const panel = within(await screen.findByTestId("case-asistani"));
    expect(panel.getByText(/Asistanın önerisi; kaydetmeden önce gözden geçirin/)).toBeInTheDocument();
    await u.type(panel.getByLabelText("Talimat"), "Yanlış kupon kodu girilince sipariş reddedilsin");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    // Boş formda mevcut içerik gönderilmez.
    expect(baslat).toHaveBeenCalledWith("req-tpd-1", { talimat: "Yanlış kupon kodu girilince sipariş reddedilsin" });
    const baslik = await waitFor(() => {
      const el = within(form()).getByLabelText(/^Başlık/);
      expect(el).toHaveValue("Yanlış kupon kodu girilince sipariş reddedilsin");
      return el;
    });
    await waitFor(() => expect(baslik).toHaveFocus());
    expect(screen.getByText("Asistanın taslağı forma uygulandı. Kaydetmeden önce gözden geçirin.")).toBeInTheDocument();
    expect(screen.getByTestId("case-asistani-aciklama")).toHaveTextContent(/negatif case taslağı hazırladım/);
    expect(screen.getByTestId("yeni-case-asistan-notu")).toBeInTheDocument();
    expect(within(form()).getByLabelText("Tür")).toHaveValue("negative");

    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    await waitFor(() => expect(olustur).toHaveBeenCalledTimes(1));
    const [, govde] = olustur.mock.calls[0];
    expect(govde.yardim_call_id).toMatch(/^aicall-/);
    const tc = await olustur.mock.results[0].value;
    expect(tc.kanal).toBe("manuel");
    expect(tc.ai_generated).toBe(false);
    // Ö6: kart "asistan yardımıyla" der.
    expect(tc.yardim_ile).toBe(true);
    await waitFor(() => expect(document.getElementById(`case-${tc.id}`)).not.toBeNull());
    expect(within(document.getElementById(`case-${tc.id}`)!).getByTestId("elle-yazildi-rozeti")).toHaveTextContent("Elle yazıldı · asistan yardımıyla");
  });

  it("takip talimatı formun hâlini mevcut_icerik olarak gönderir; dolu forma 'Forma uygula' ile uygulanır", async () => {
    const baslat = vi.spyOn(api, "caseYardimBaslat");
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    await formuDoldur(u);
    const panel = within(screen.getByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Bir adım ekle");
    await u.click(panel.getByRole("button", { name: "Formu asistanla düzelt" }));
    expect(baslat).toHaveBeenCalledTimes(1);
    const g = baslat.mock.calls[0][1];
    expect(g.mevcut_icerik?.title).toBe("Geçersiz kuponla sipariş reddedilir");
    expect(g.mevcut_icerik?.acceptance_criteria_refs).toEqual(["AC1"]);
    expect(g.mevcut_icerik?.steps).toHaveLength(1);
    // Dolu forma üzerine yazılmaz: önce öneri, sonra "Forma uygula".
    const uygula = await screen.findByRole("button", { name: "Forma uygula" });
    expect(within(form()).getAllByTestId("yeni-case-adim")).toHaveLength(1);
    await u.click(uygula);
    await waitFor(() => expect(within(form()).getAllByTestId("yeni-case-adim")).toHaveLength(2));
    expect(within(form()).getByLabelText(/^Başlık/)).toHaveValue("Geçersiz kuponla sipariş reddedilir");
    expect(screen.queryByRole("button", { name: "Forma uygula" })).toBeNull();
  });

  it("Yoksay: öneri forma uygulanmaz", async () => {
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    await formuDoldur(u);
    const panel = within(screen.getByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Negatif hâlini yaz");
    await u.click(panel.getByRole("button", { name: "Formu asistanla düzelt" }));
    await u.click(await screen.findByRole("button", { name: "Yoksay" }));
    expect(within(form()).getByLabelText("Tür")).toHaveValue("positive");
  });

  it("failed: hata metni gösterilir, form değişmez", async () => {
    ayar.senaryolar.add("case-yardim-hata");
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    const panel = within(await screen.findByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Kilitlenme senaryosu");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    expect(await screen.findByText(/Asistan bu talimatla taslak hazırlayamadı/)).toBeInTheDocument();
    expect(within(form()).getByLabelText(/^Başlık/)).toHaveValue("");
  });

  it("Beklemeyi bırak: iş izlenmez, sonuç forma uygulanmaz; bekleme sırasında talimat durum satırında", async () => {
    vi.spyOn(api, "caseYardimDurumu").mockResolvedValue({ durum: "running", taslak: null, aciklama: null, uyarilar: [], ai_call_id: null, hata: null });
    caseYardimAyari.aralikMs = 5;
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    const panel = within(await screen.findByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Sınır değerini test et");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    expect(await screen.findByText(/Asistan taslağı hazırlıyor/)).toBeInTheDocument();
    expect(screen.getByTestId("case-asistani-durum")).toHaveTextContent("Sınır değerini test et");
    await u.click(screen.getByRole("button", { name: "Beklemeyi bırak" }));
    expect(screen.getByText(/Beklemeyi bıraktınız/)).toBeInTheDocument();
    const n = (api.caseYardimDurumu as unknown as { mock: { calls: unknown[] } }).mock.calls.length;
    await new Promise((r) => setTimeout(r, 30));
    expect((api.caseYardimDurumu as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(n);
    expect(within(form()).getByLabelText(/^Başlık/)).toHaveValue("");
  });

  it("ardışık okuma hatasında yoklama durur; 'Tekrar dene' sürdürür", async () => {
    const durum = vi.spyOn(api, "caseYardimDurumu").mockRejectedValue(new ApiError(503, "Sunucu yanıt vermiyor."));
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    const panel = within(await screen.findByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Pozitif akış");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    expect(await screen.findByText(/Asistanın sonucu alınamadı/)).toBeInTheDocument();
    expect(durum).toHaveBeenCalledTimes(3);
    durum.mockRestore();
    await u.click(screen.getByRole("button", { name: /Tekrar dene|Yeniden dene|Yenile/ }));
    await waitFor(() => expect(within(form()).getByLabelText(/^Başlık/)).toHaveValue("Pozitif akış"));
  });
});

describe("son üretimin kimlikleri (çekirdek notu 4)", () => {
  /** v3 gereksinime daha yeni bir üretim (no 2) eklenir: seçiciler yalnız onun kimliklerini sunar. */
  function yeniUretimEkle() {
    const v = mockVerisi();
    const eski = v.caseUretimleri![V3_GEREKSINIM_ID][0];
    v.caseUretimleri![V3_GEREKSINIM_ID].push({
      ...JSON.parse(JSON.stringify(eski)),
      uretim_no: 2,
      coverage_items: [{ id: "EP-V9", ac_ref: "AC1", definition: "Yeni üretimin öğesi", valid: true }],
      assumptions: [{ id: "A9", statement: "Yeni varsayım", owner: "PO" }],
      open_questions: [],
    });
  }

  it("kapsam öğesi ve varsayım seçicileri yalnız en son üretimi sunar", async () => {
    yeniUretimEkle();
    await oturumAc("testci");
    uygulama(`/gereksinimler/${V3_GEREKSINIM_ID}/caseler?yeni=1`);
    const u = userEvent.setup();
    const kapsam = await screen.findByRole("group", { name: /^Kapsadığı öğeler/ });
    expect(within(kapsam).getByRole("checkbox", { name: /EP-V9/ })).toBeInTheDocument();
    expect(within(kapsam).queryByRole("checkbox", { name: /EP-V1/ })).toBeNull();
    await u.selectOptions(within(form()).getByLabelText("Hazır olma durumu"), "assumption_dependent");
    const varsayim = within(form()).getByRole("group", { name: "Varsayım atıfları" });
    expect(within(varsayim).getByRole("checkbox", { name: /A9/ })).toBeInTheDocument();
    expect(within(varsayim).queryByRole("checkbox", { name: /^A1\b/ })).toBeNull();
  });

  it("mock: eski üretimin kapsam öğesi 422 (covers), son üretiminki kabul", async () => {
    yeniUretimEkle();
    await oturumAc("testci");
    const ac = mockVerisi().gereksinimler.find((g) => g.id === V3_GEREKSINIM_ID)!.kabul_kriterleri[0].ref;
    const icerik = (kapsam: string): TestCaseIcerik => ({
      ...bosIcerik(),
      title: `Not ${kapsam}`,
      acceptance_criteria_refs: [ac],
      technique: ["EP"],
      covers: [kapsam],
      steps: [{ id: "S1", action: "x", data: null, expected: "y" }],
      expected_result: "z",
    });
    const e = (await api.caseOlustur(V3_GEREKSINIM_ID, { icerik: icerik("EP-V1") }).catch((x: unknown) => x)) as ApiError;
    expect(e.status).toBe(422);
    expect(e.kod).toBe("case_gecersiz");
    expect(e.hatalar).toEqual(expect.arrayContaining(["covers: tanımlı olmayan kapsam öğesi: EP-V1"]));
    expect(sunucuHatalari(e.hatalar)).toEqual(expect.arrayContaining([{ alan: "covers", mesaj: expect.stringMatching(/^Kapsam listesinde olmayan öğe: EP-V1\./) }]));
    expect(istemciHatalari(icerik("EP-V1"), [{ ref: ac, metin: "" }], sonUretimOzeti(mockVerisi().caseUretimleri![V3_GEREKSINIM_ID]))[0]).toMatchObject({ alan: "covers" });
    await expect(api.caseOlustur(V3_GEREKSINIM_ID, { icerik: icerik("EP-V9") })).resolves.toMatchObject({ kanal: "manuel", ai_generated: false, mode: null });
  });
});

describe("lib/yeniCase kuralları", () => {
  const AC = [
    { ref: "AC1", metin: "a" },
    { ref: "AC2", metin: "b" },
  ];
  const gecerli = (): TestCaseIcerik => ({
    ...bosIcerik(),
    title: "T",
    acceptance_criteria_refs: ["AC1"],
    technique: ["EP"],
    covers: ["EP-V1"],
    steps: [{ id: "S1", action: "x", data: null, expected: "y" }],
    expected_result: "z",
  });

  it("sunucuHatalari: alan öneki eşlenir, `icerik.` ve dizin öneki ayrıntıya girer, bilinmeyen genel kalır", () => {
    expect(sunucuHatalari(["title: kısa", "icerik.covers: tanımsız EP-X", "steps[2].action: boş", "Kapsam öğesi tanımlı değil: X", "yok"])).toEqual([
      { alan: "title", mesaj: "Kısa" },
      { alan: "covers", mesaj: "Tanımsız EP-X" },
      { alan: "steps", mesaj: "S3 eylem: Boş" },
      { alan: null, mesaj: "Kapsam öğesi tanımlı değil: X" },
      { alan: null, mesaj: "Yok" },
    ]);
  });

  it("sunucuHatalari (Ö3): `/` yolu ve `steps/0/action` → S1; kök eksik alan; atıflar hazır olma alanına; teknik kapsama; yeni öğe indeksli", () => {
    expect(
      sunucuHatalari([
        "steps/0/action: '' is too short",
        "(kök): 'readiness' is a required property",
        "assumption_refs: tanımlı olmayan varsayım: A9",
        "open_question_refs/0: 'X1' does not match '^Q[0-9]+$'",
        "technique: [] should be non-empty",
        "technique: EP tekniği için covers'ta 'EP-…' kapsam öğesi yok",
        "yeni_kapsam_ogeleri[1].id: kimlik özette zaten var: EP-V1",
        "test_data[kupon]: test verisi sentetik olmalı (synthetic: true)",
        "Gizli değer maskeli görünüyor; {veri:…} atfını kullanın",
      ]),
    ).toEqual([
      { alan: "steps", mesaj: "S1 eylem: Boş olamaz." },
      { alan: "readiness", mesaj: "Zorunlu alan eksik: hazır olma durumu." },
      { alan: "readiness", mesaj: "Kayıt özetinde tanımlı olmayan varsayım: A9." },
      { alan: "readiness", mesaj: "açık soru atıfları 1. öğe: Biçimi geçersiz: 'X1'." },
      { alan: "covers", mesaj: "test tasarım teknikleri: Boş olamaz." },
      { alan: "covers", mesaj: "EP tekniği için EP-… ile başlayan kapsam öğesi seçilmedi." },
      { alan: "yeni_kapsam_ogeleri", mesaj: "Öğe 2 kimlik: Kimlik özette zaten var: EP-V1", indeks: 1, alt: "id" },
      { alan: "test_data", mesaj: "“kupon”: Test verisi sentetik olmalı (gerçek veri kullanılmaz)." },
      { alan: null, mesaj: "Gizli değer maskeli görünüyor; {veri:…} atfını kullanın" },
    ]);
  });

  it("hataMesajiCevir: bilinen tutarlılık ve şema metinleri Türkçe; ham alan adları kullanıcı adlarıyla; bilinmeyen aynen", () => {
    expect(hataMesajiCevir("'blocked' case en az bir açık soruya atıf yapmalı (open_question_refs boş)")).toBe("“Soru bekliyor” case en az bir açık soruya atıf yapmalı.");
    expect(hataMesajiCevir("'ready' case'te beklenen sonuç boş olamaz")).toBe("“Hazır” case'te beklenen sonuç boş olamaz.");
    expect(hataMesajiCevir("technique'te tekniği olmayan kapsam öğesi: BV-1")).toBe("Kapsam öğesinin tekniği seçili değil: BV-1.");
    expect(hataMesajiCevir("Additional properties are not allowed ('risk' was unexpected)")).toBe("Tanınmayan alan: risk.");
    expect(hataMesajiCevir("'x' is not one of ['P1', 'P2', 'P3']")).toBe("Geçersiz değer: 'x'.");
    expect(hataMesajiCevir("başka bir şey covers'ta var")).toBe("Başka bir şey kapsam öğelerinde var");
  });

  it("istemciHatalari: geçerli içerikte boş; bilinmeyen AC, teknik öneki, sentetik olmayan veri, maske yakalanır", () => {
    expect(istemciHatalari(gecerli(), AC)).toEqual([]);
    const h = istemciHatalari(
      { ...gecerli(), acceptance_criteria_refs: ["AC9"], technique: ["EP", "BVA"], test_data: [{ name: "v", value: "•••", class: null, synthetic: false, is_attack_payload: false }] },
      AC,
    );
    // Ö5: teknik kapsam öğesinden türetilir; seçilen teknikle öneki uyuşmayan öğe hatası sınıfı yok.
    expect(h.map((x) => x.alan)).toEqual(["acceptance_criteria_refs", "test_data", "test_data"]);
  });

  it("Ö5 teknikTuret / K8 sonrakiKapsamKimligi: teknik önekten, kimlik tekniğe ve geçerliliğe göre sıradaki numara", () => {
    expect(teknikTuret(["BV-2", "EP-V1", "EP-I3", "XX"])).toEqual(["EP", "BVA"]);
    expect(icerikTemizle({ ...gecerli(), technique: ["DT"], covers: ["BV-1"] }).technique).toEqual(["BVA"]);
    expect(sonrakiKapsamKimligi("EP", true, ["EP-V1", "EP-V2", "EP-I7"])).toBe("EP-V3");
    expect(sonrakiKapsamKimligi("EP", false, ["EP-V1", "EP-I7"])).toBe("EP-I8");
    expect(sonrakiKapsamKimligi("BVA", true, [])).toBe("BV-1");
    expect(sonrakiKapsamKimligi("DT", true, ["DT-R4"])).toBe("DT-R5");
    expect(sonrakiKapsamKimligi("ST", false, ["ST-T1"])).toBe("ST-X1");
    expect(sonrakiKapsamKimligi("UC", true, ["UC-MF", "UC-AF2"])).toBe("UC-AF3");
  });

  it("istemciHatalari Ö2/Ö4/K8: gerekçe zorunlu; 'Soru bekliyor' açık soru ister ve beklenen sonuç boş; 'Varsayıma bağlı' varsayım ister; yeni öğe kimliği", () => {
    const ozet = { coverage_items: [{ id: "EP-V1", ac_ref: "AC1", definition: "d", valid: true }], assumptions: [{ id: "A1", statement: "s", owner: "PO" }], open_questions: [] };
    expect(istemciHatalari({ ...gecerli(), priority_rationale: " " }, AC)).toEqual([{ alan: "priority_rationale", mesaj: "Öncelik gerekçesi boş olamaz." }]);
    const engelli = istemciHatalari({ ...gecerli(), readiness: "blocked" }, AC, ozet);
    expect(engelli.map((x) => x.mesaj)).toEqual(["“Soru bekliyor” case en az bir açık soruya atıf yapmalı.", "“Soru bekliyor” case'te beklenen sonuç boş kalır; soru yanıtlanınca yazılır."]);
    expect(istemciHatalari({ ...gecerli(), readiness: "assumption_dependent" }, AC, ozet).map((x) => x.mesaj)).toEqual(["“Varsayıma bağlı” case en az bir varsayıma atıf yapmalı."]);
    expect(istemciHatalari({ ...gecerli(), readiness: "assumption_dependent", assumption_refs: ["A1"] }, AC, ozet)).toEqual([]);
    // K10: özet yoksa atıfların tanımlılığı sayılmaz.
    expect(istemciHatalari({ ...gecerli(), readiness: "assumption_dependent", assumption_refs: ["A5"] }, AC, null)).toEqual([]);
    // K8: yeni öğe kimliği özetteki ile çakışamaz; case yeni öğeyi kapsayabilir.
    const yeni = (id: string) => [{ teknik: "EP" as const, id, ac_ref: null, definition: "Yeni senaryo", valid: false }];
    expect(istemciHatalari({ ...gecerli(), covers: ["EP-I1"] }, AC, ozet, yeni("EP-I1"))).toEqual([]);
    expect(istemciHatalari({ ...gecerli(), covers: ["EP-V1"] }, AC, ozet, yeni("EP-V1"))).toEqual([
      { alan: "yeni_kapsam_ogeleri", mesaj: "Öğe 1: EP-V1 kapsam listesinde zaten var; sıradaki numarayı kullanın.", indeks: 0, alt: "id" },
    ]);
    expect(istemciHatalari({ ...gecerli(), covers: ["EP-I2"] }, AC, ozet)[0]).toMatchObject({ alan: "covers" });
  });

  it("K10 yardimBagiSurerMi: taslaktan başlık ya da bir adım kaldıkça bağ sürer; boş ya da tamamen yeniden yazılmış formda düşer", () => {
    const t = { ...gecerli(), title: "Kilit", steps: [{ id: "S1", action: "Üç kez yanlış gir", data: null, expected: "x" }] };
    expect(yardimBagiSurerMi(t, t)).toBe(true);
    expect(yardimBagiSurerMi({ ...t, title: "Başka" }, t)).toBe(true);
    expect(yardimBagiSurerMi({ ...t, title: "Başka", steps: [{ id: "S1", action: "farklı", data: null, expected: "y" }] }, t)).toBe(false);
    expect(yardimBagiSurerMi(bosIcerik(), t)).toBe(false);
    expect(yardimBagiSurerMi(t, null)).toBe(false);
  });

  it("Ö1 kayitOzeti: core `kayit_ozeti` önce; null özet yok demektir; alan yoksa (eski core) son üretimin özeti", () => {
    const u = (n: number) => ({ ...JSON.parse(JSON.stringify(mockVerisi().caseUretimleri![V3_GEREKSINIM_ID][0])), uretim_no: n });
    expect(kayitOzeti({ uretimler: [u(1), u(2)] })?.uretim_no).toBe(2);
    expect(kayitOzeti({ uretimler: [u(1), u(2)], kayit_ozeti: null })).toBeNull();
    expect(kayitOzeti({ uretimler: [u(1)], kayit_ozeti: u(7) })?.uretim_no).toBe(7);
    expect(kayitOzeti(null)).toBeNull();
  });

  it("K15 caseOzeti: 'Üretilen' core ölçümünden (AI case'leri); elle case'ler ayrı sayılır", () => {
    const c = (id: string, ai: boolean, kanal: TestCase["kanal"]) => ({ ...mockVerisi().caseler[0], id, ai_generated: ai, kanal }) as TestCase;
    const liste = [c("a", true, "portal"), c("b", true, "portal"), c("m", false, "manuel")];
    expect(caseOzeti(liste)).toMatchObject({ uretilen: 2, elle: 1 });
    expect(caseOzeti(liste, { uretilen: 9, karar_verilen: 0, kabul_orani: null } as unknown as CaseMetrikleri)).toMatchObject({ uretilen: 9, elle: 1 });
  });

  it("icerikTemizle/formBosMu: boş satırlar atılır, adımlar yeniden numaralanır, boş veri null olur", () => {
    expect(formBosMu(bosIcerik())).toBe(true);
    expect(formBosMu({ ...bosIcerik(), tags: [" "] })).toBe(false);
    const t = icerikTemizle({ ...gecerli(), preconditions: ["a", " ", ""], tags: ["x", " x", ""], steps: [{ id: "S9", action: " a ", data: "", expected: "b" }] });
    expect(t.preconditions).toEqual(["a"]);
    expect(t.tags).toEqual(["x"]);
    expect(t.steps).toEqual([{ id: "S1", action: "a", data: null, expected: "b" }]);
  });

  it("taslagiFormaCevir: bilinmeyen AC atılır ve bildirilir; risk alınmaz; v3'e tamamlanır", () => {
    const { icerik, atilanAc } = taslagiFormaCevir({ ...gecerli(), risk: "high", acceptance_criteria_refs: ["ac1", "AC7"], steps: [] }, AC);
    expect(icerik.acceptance_criteria_refs).toEqual(["AC1"]);
    expect(atilanAc).toEqual(["AC7"]);
    expect("risk" in icerik).toBe(false);
    expect(icerik.readiness).toBe("ready");
    expect(icerik.steps).toHaveLength(1);
  });

  it("AI-generated etiketi elle case'e girmez: icerikTemizle ve taslagiFormaCevir ayıklar", () => {
    expect(bosIcerik().tags).toEqual([]);
    expect(icerikTemizle({ ...gecerli(), tags: ["AI-generated", " ai-generated ", "smoke"] }).tags).toEqual(["smoke"]);
    const { icerik } = taslagiFormaCevir({ ...gecerli(), tags: ["AI-generated", "security"] }, AC);
    expect(icerik.tags).toEqual(["security"]);
    expect(aiEtiketiniAyikla({ tags: ["AI-generated"] }).tags).toEqual([]);
  });

  it("caseYardimDurumuUyarla: bilinmeyen durum failed; taslak v3'e uyarlanır", () => {
    expect(caseYardimDurumuUyarla({ durum: "tuhaf" })).toMatchObject({ durum: "failed", hata: "Asistan yanıtı okunamadı." });
    const d = caseYardimDurumuUyarla({ durum: "done", taslak: { title: "A", steps: [] }, aciklama: "not", uyarilar: ["u", 3], ai_call_id: "c-1" });
    expect(d.taslak?.readiness).toBe("ready");
    expect(d.uyarilar).toEqual(["u"]);
    expect(d.ai_call_id).toBe("c-1");
    expect(d.yeni_kapsam_ogeleri).toEqual([]);
    expect(caseYardimDurumuUyarla({ durum: "done", yeni_kapsam_ogeleri: [{ id: "EP-I4", definition: "x", ac_ref: "AC1", valid: false }, 5] }).yeni_kapsam_ogeleri).toEqual([
      { id: "EP-I4", definition: "x", ac_ref: "AC1", valid: false },
    ]);
  });
});

describe("mock uçları (sözleşme §4.3)", () => {
  it("izin: Analist 403; durum uygun değilse 409; başkasının yardım işi 404", async () => {
    await oturumAc("analist");
    await expect(api.caseOlustur("req-tpd-1", { icerik: bosIcerik() })).rejects.toMatchObject({ status: 403 });
    await api.logout();
    await oturumAc("testci");
    await expect(api.caseOlustur("req-ft-1", { icerik: bosIcerik() })).rejects.toMatchObject({ status: 409, message: MANUEL_DURUM_HATASI, kod: "cakisma" });
    const y = await api.caseYardimBaslat("req-tpd-1", { talimat: "deneme" });
    expect(y.durum).toBe("started");
    await api.logout();
    await oturumAc("analist");
    await expect(api.caseYardimDurumu("req-tpd-1", y.job_id)).rejects.toMatchObject({ status: 403 });
  });

  it("422 `hatalar` alan önekli; aynı içerik ikinci kez 409", async () => {
    await oturumAc("testci");
    const e = await api.caseOlustur("req-tpd-1", { icerik: bosIcerik() }).catch((x: unknown) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect((e as ApiError).status).toBe(422);
    // core biçimi: şema hataları jsonschema metinleri (portal Türkçeleştirir).
    expect((e as ApiError).hatalar).toEqual(expect.arrayContaining(["title: '' is too short", "acceptance_criteria_refs: [] should be non-empty", "steps/0/action: '' is too short"]));
    expect((e as ApiError).kod).toBe("case_gecersiz");
    const icerik: TestCaseIcerik = {
      ...bosIcerik(),
      title: "T",
      acceptance_criteria_refs: ["AC1"],
      technique: ["EP"],
      covers: ["EP-V1"],
      steps: [{ id: "S1", action: "x", data: null, expected: "y" }],
      expected_result: "z",
    };
    const tc = await api.caseOlustur("req-tpd-1", { icerik, yardim_call_id: null });
    expect(tc).toMatchObject({ kanal: "manuel", ai_generated: false, durum: "draft" });
    await expect(api.caseOlustur("req-tpd-1", { icerik })).rejects.toMatchObject({ status: 409, kod: "ayni_icerik" });
    expect(tc.mode).toBeNull();
    // core ile aynı: gelen `AI-generated` sessizce çıkarılır; yayın önizlemesinde köken etiketi tp-mod-manuel.
    const ikinci = await api.caseOlustur("req-tpd-1", { icerik: { ...icerik, title: "T2", tags: ["AI-generated", "smoke"] } });
    expect(ikinci.icerik.tags).toEqual(["smoke"]);
    const kalem = (await api.yayinOnizleme("req-tpd-1")).kalemler.find((k) => k.case_id === ikinci.id);
    expect(kalem?.labels).toContain("tp-mod-manuel");
    expect(kalem?.labels).not.toContain("AI-generated");
  });
});

describe("015 review düzeltmeleri (portal)", () => {
  const V3 = `/gereksinimler/${V3_GEREKSINIM_ID}/caseler`;
  const acRef = () => mockVerisi().gereksinimler.find((g) => g.id === V3_GEREKSINIM_ID)!.kabul_kriterleri[0].ref;
  /** v3 gereksinime negatif derinleştirme üretimi (no 2) eklenir: kayıt özeti birleşik olur. */
  function derinlestirmeEkle() {
    const v = mockVerisi();
    const temel = v.caseUretimleri![V3_GEREKSINIM_ID][0];
    v.caseUretimleri![V3_GEREKSINIM_ID].push({
      ...JSON.parse(JSON.stringify(temel)),
      uretim_no: 2,
      tur: "negatif",
      coverage_items: [{ id: "EP-I9", ac_ref: "AC1", definition: "Derinleştirmenin öğesi", valid: false }],
      assumptions: [],
      open_questions: [],
    });
  }
  async function v3FormuDoldur(u: UserEvent, kapsam: RegExp) {
    const f = within(form());
    await u.type(f.getByLabelText(/^Başlık/), "Elle eklenen v3 case");
    await u.click(f.getAllByRole("checkbox", { name: new RegExp(`^${acRef()}\\b`) })[0]);
    await u.click(within(f.getByRole("group", { name: /^Kapsadığı öğeler/ })).getByRole("checkbox", { name: kapsam }));
    await u.type(f.getByLabelText("S1 eylem"), "Notu girin");
    await u.type(f.getByLabelText("S1 beklenen"), "Not kaydedilir");
    await u.type(f.getByLabelText(/^Beklenen sonuç/), "Not siparişte görünür");
  }

  beforeEach(async () => {
    await oturumAc("testci");
  });

  it("Ö1: derinleştirme sonrası kayıt özeti birleşik; temel üretimin öğesini kapsayan case kaydedilir", async () => {
    derinlestirmeEkle();
    const ozet = kayitOzetiHesapla(mockVerisi(), V3_GEREKSINIM_ID)!;
    expect(ozet.coverage_items.map((o) => o.id)).toEqual(expect.arrayContaining(["EP-V1", "BV-1", "EP-I9"]));
    expect((await api.caseSummary(V3_GEREKSINIM_ID))?.kayit_ozeti?.coverage_items.map((o) => o.id)).toEqual(expect.arrayContaining(["EP-V1", "EP-I9"]));
    uygulama(`${V3}?yeni=1`);
    const u = userEvent.setup();
    const kapsam = await screen.findByRole("group", { name: /^Kapsadığı öğeler/ });
    // Teknik gruplu liste: hem temel üretimin hem derinleştirmenin öğesi.
    expect(within(kapsam).getByRole("group", { name: /^EP · / })).toBeInTheDocument();
    expect(within(kapsam).getByRole("checkbox", { name: /EP-I9/ })).toBeInTheDocument();
    await v3FormuDoldur(u, /^EP-V1\b/);
    // Ö5: teknik kapsam öğesinden türetildi.
    expect(screen.getByTestId("yeni-case-teknik")).toHaveTextContent("EP (eşdeğerlik bölümleme)");
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull());
    const c = mockVerisi().caseler.filter((x) => x.requirement_id === V3_GEREKSINIM_ID).at(-1)!;
    expect(c).toMatchObject({ kanal: "manuel", uretim_no: 2 });
    expect(c.icerik.covers).toEqual(["EP-V1"]);
    expect(c.icerik.technique).toEqual(["EP"]);
  });

  it("K8: formda yeni kapsam öğesi eklenir (sıradaki kimlik önerilir), case onu kapsar; özetin üretimine kaynak=manuel ile girer", async () => {
    const olustur = vi.spyOn(api, "caseOlustur");
    uygulama(`${V3}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    const f = within(form());
    await u.type(f.getByLabelText(/^Başlık/), "Emoji içeren not");
    await u.click(f.getAllByRole("checkbox", { name: new RegExp(`^${acRef()}\\b`) })[0]);
    await u.click(f.getByRole("button", { name: "Yeni kapsam öğesi ekle" }));
    const oge = within(f.getByTestId("yeni-kapsam-ogesi"));
    expect(oge.getByLabelText(/^Kimlik/)).toHaveValue("EP-V2");
    // Geçersiz durum seçilince öneri EP-I sırasına geçer; kimlik case'in kapsamında taşınır.
    await u.click(oge.getByRole("checkbox", { name: /Geçersiz durum/ }));
    expect(oge.getByLabelText(/^Kimlik/)).toHaveValue("EP-I4");
    await waitFor(() => expect(oge.getByLabelText(/^Tanım/)).toBeInTheDocument());
    await u.type(oge.getByLabelText(/^Tanım/), "Emoji ve birleşik karakter içeren not");
    expect(within(f.getByRole("group", { name: /^Kapsadığı öğeler/ })).getByRole("checkbox", { name: /EP-I4/ })).toBeChecked();
    await u.type(f.getByLabelText("S1 eylem"), "Emoji içeren not girin");
    await u.type(f.getByLabelText("S1 beklenen"), "Not bozulmadan kaydedilir");
    await u.type(f.getByLabelText(/^Beklenen sonuç/), "Not siparişte aynen görünür");
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByTestId("yeni-case-hata-ozeti")?.textContent ?? "").toBe("");
    await waitFor(() => expect(olustur).toHaveBeenCalledTimes(1));
    expect(olustur.mock.calls[0][1].yeni_kapsam_ogeleri).toEqual([{ id: "EP-I4", ac_ref: acRef(), definition: "Emoji ve birleşik karakter içeren not", valid: false }]);
    expect(olustur.mock.calls[0][1].icerik).toMatchObject({ covers: ["EP-I4"], technique: ["EP"] });
    await waitFor(() => expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull());
    const u1 = mockVerisi().caseUretimleri![V3_GEREKSINIM_ID].find((x) => x.uretim_no === 1)!;
    expect(u1.coverage_items.find((o) => o.id === "EP-I4")).toMatchObject({ kaynak: "manuel", valid: false });
  });

  it("K8: 422 `yeni_kapsam_ogeleri[i].id` öğenin kimlik alanına bağlanır", async () => {
    vi.spyOn(api, "caseOlustur").mockRejectedValue(new ApiError(422, "x", { hatalar: ["yeni_kapsam_ogeleri[0].id: kimlik özette zaten var: EP-V2"], kod: "case_gecersiz" }));
    uygulama(`${V3}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    const f = within(form());
    await u.type(f.getByLabelText(/^Başlık/), "T");
    await u.click(f.getAllByRole("checkbox", { name: new RegExp(`^${acRef()}\\b`) })[0]);
    await u.click(f.getByRole("button", { name: "Yeni kapsam öğesi ekle" }));
    await u.type(within(f.getByTestId("yeni-kapsam-ogesi")).getByLabelText(/^Tanım/), "Yeni senaryo");
    await u.type(f.getByLabelText("S1 eylem"), "a");
    await u.type(f.getByLabelText("S1 beklenen"), "b");
    await u.type(f.getByLabelText(/^Beklenen sonuç/), "c");
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    const kimlikAlani = within(f.getByTestId("yeni-kapsam-ogesi")).getByLabelText(/^Kimlik/);
    await waitFor(() => expect(kimlikAlani).toHaveAttribute("aria-invalid", "true"));
    expect(kimlikAlani).toHaveAccessibleDescription(/Kimlik özette zaten var: EP-V2/);
    await waitFor(() => expect(screen.getByTestId("yeni-case-hata-ozeti")).toHaveFocus());
    await u.click(within(screen.getByTestId("yeni-case-hata-ozeti")).getByRole("button", { name: "Yeni kapsam öğeleri" }));
    expect(kimlikAlani).toHaveFocus();
  });

  it("asistanın yeni_kapsam_ogeleri forma yeni kapsam öğesi olarak taşınır; uyarılar alan adıyla Türkçe", async () => {
    vi.spyOn(api, "caseYardimDurumu").mockResolvedValue({
      durum: "done",
      taslak: { ...bosIcerik(), title: "Emoji notu", covers: ["EP-I7"], acceptance_criteria_refs: [acRef()], steps: [{ id: "S1", action: "a", data: null, expected: "b" }], expected_result: "c" },
      aciklama: "Bir taslak hazırladım.",
      uyarilar: ["covers: tanımlı olmayan kapsam öğesi: EP-I7"],
      ai_call_id: "aicall-x",
      hata: null,
      yeni_kapsam_ogeleri: [{ id: "EP-I7", ac_ref: acRef(), definition: "Emoji içeren not", valid: false }],
    });
    uygulama(`${V3}?yeni=1`);
    const u = userEvent.setup();
    const panel = within(await screen.findByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Emoji notunu test et");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    const oge = await screen.findByTestId("yeni-kapsam-ogesi");
    expect(within(oge).getByLabelText(/^Kimlik/)).toHaveValue("EP-I7");
    expect(within(oge).getByLabelText(/^Tanım/)).toHaveValue("Emoji içeren not");
    expect(within(form()).getByRole("checkbox", { name: /EP-I7/ })).toBeChecked();
    expect(screen.getByTestId("case-asistani-yeni-ogeler")).toHaveTextContent("EP-I7");
    expect(screen.getByText("Kapsadığı öğeler: Kapsam listesinde olmayan öğe: EP-I7. Listeden seçin ya da yeni kapsam öğesi olarak ekleyin.")).toBeInTheDocument();
    // Asistan notu ekranda bir kez.
    expect(screen.getAllByText(/Asistanın önerisi; kaydetmeden önce gözden geçirin/)).toHaveLength(1);
  });

  it("Ö2: öncelik değişince değiştirilmemiş gerekçe yeni önceliğin önerisi olur; düzenlenmiş gerekçe korunur; boş gerekçe kaydı engeller", async () => {
    uygulama(`${V3}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    const f = within(form());
    const gerekce = f.getByLabelText(/^Öncelik gerekçesi/);
    expect(gerekce).toHaveValue(ONCELIK_GEREKCE_ONERISI.P2);
    await u.selectOptions(f.getByLabelText("Öncelik"), "P1");
    expect(gerekce).toHaveValue(ONCELIK_GEREKCE_ONERISI.P1);
    await u.clear(gerekce);
    await u.type(gerekce, "Kendi gerekçem");
    await u.selectOptions(f.getByLabelText("Öncelik"), "P3");
    expect(gerekce).toHaveValue("Kendi gerekçem");
    await u.clear(gerekce);
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    expect(await screen.findByTestId("yeni-case-hata-ozeti")).toHaveTextContent("Öncelik gerekçesi boş olamaz.");
    expect(gerekce).toHaveAttribute("aria-invalid", "true");
  });

  it("Ö4: 'Soru bekliyor' beklenen sonucu kilitler (değer saklanır, dönünce geri gelir) ve açık soru seçtirir", async () => {
    uygulama(`${V3}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    const f = within(form());
    const beklenen = f.getByLabelText(/^Beklenen sonuç/);
    await u.type(beklenen, "Not görünür");
    await u.selectOptions(f.getByLabelText("Hazır olma durumu"), "blocked");
    expect(beklenen).toHaveValue("");
    expect(beklenen).toHaveAttribute("readonly");
    expect(beklenen).toHaveAccessibleDescription(/beklenen sonuç yazılmaz/);
    expect(f.getByLabelText("Hazır olma durumu")).toHaveAccessibleDescription(/en az bir açık soru seçin/);
    expect(within(f.getByRole("group", { name: "Açık soru atıfları" })).getByRole("checkbox", { name: /Q1/ })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    expect(await screen.findByTestId("yeni-case-hata-ozeti")).toHaveTextContent("“Soru bekliyor” case en az bir açık soruya atıf yapmalı.");
    await u.selectOptions(f.getByLabelText("Hazır olma durumu"), "ready");
    expect(beklenen).toHaveValue("Not görünür");
    expect(beklenen).not.toHaveAttribute("readonly");
  });

  it("kayıttan sonra liste süzgeçleri temizlenir; bildirim Analist onayını anlatır ve üstte çıkar", async () => {
    uygulama(`${TPD1}?yeni=1&filtre=onayli&hazirlik=blocked&teknik=EP&sekme=kararlar`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    await formuDoldur(u);
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Yeni case formu" })).toBeNull());
    expect(konum).toMatch(/\?sekme=kararlar#case-/);
    const bildirim = await screen.findByText(/taslak olarak eklendi: .*Kabul ettiğinizde Analist onayına gider\./);
    expect(bildirim.closest(".bildirimler")).toHaveClass("bildirimler-ust");
  });

  it("K10: yoklama toplam süre sınırında durur; 'Tekrar dene' sürdürür", async () => {
    vi.spyOn(api, "caseYardimDurumu").mockResolvedValue({ durum: "running", taslak: null, aciklama: null, uyarilar: [], ai_call_id: null, hata: null });
    caseYardimAyari.aralikMs = 5;
    caseYardimAyari.sureSiniriMs = 20;
    try {
      uygulama(`${TPD1}?yeni=1`);
      const u = userEvent.setup();
      const panel = within(await screen.findByTestId("case-asistani"));
      await u.type(panel.getByLabelText("Talimat"), "Uzun süren talimat");
      await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
      expect(await screen.findByText(/Asistan 3 dakikadır yanıt vermedi/)).toBeInTheDocument();
      const n = (api.caseYardimDurumu as unknown as { mock: { calls: unknown[] } }).mock.calls.length;
      await new Promise((r) => setTimeout(r, 30));
      expect((api.caseYardimDurumu as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(n);
      caseYardimAyari.sureSiniriMs = 180_000;
      await u.click(screen.getByRole("button", { name: /Tekrar dene|Yeniden dene|Yenile/ }));
      expect(await screen.findByText(/Asistan taslağı hazırlıyor/)).toBeInTheDocument();
    } finally {
      caseYardimAyari.sureSiniriMs = 180_000;
    }
  });

  it("K10: taslak uygulandıktan sonra form tamamen yeniden yazılırsa yardım bağı kayda gitmez", async () => {
    const olustur = vi.spyOn(api, "caseOlustur");
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    const panel = within(await screen.findByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Yanlış kupon kodu girilince sipariş reddedilsin");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    await waitFor(() => expect(within(form()).getByLabelText(/^Başlık/)).toHaveValue("Yanlış kupon kodu girilince sipariş reddedilsin"));
    const f = within(form());
    await u.clear(f.getByLabelText(/^Başlık/));
    await u.type(f.getByLabelText(/^Başlık/), "Tamamen başka bir case");
    for (const i of [1, 2, 3]) {
      const el = within(form()).getByLabelText(`S${i} eylem`);
      await u.clear(el);
      await u.type(el, `yeni eylem ${i}`);
    }
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    await waitFor(() => expect(olustur).toHaveBeenCalledTimes(1));
    expect(olustur.mock.calls[0][1].yardim_call_id).toBeNull();
    expect((await olustur.mock.results[0].value).yardim_ile).toBe(false);
  });

  it("taslakta maskeli gizli değer (•••): uyarı Türkçe; istemci denetimi test verisi alanını işaretler, kayıt gitmez", async () => {
    const olustur = vi.spyOn(api, "caseOlustur");
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    const panel = within(await screen.findByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Gizli anahtarla giriş yapılsın");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    expect(await screen.findByText(/Test verisi: Taslakta atfa çevrilemeyen gizli değer maskelendi/)).toBeInTheDocument();
    await waitFor(() => expect(within(form()).getByLabelText("Veri 2 değeri")).toHaveValue("•••"));
    await u.click(screen.getByRole("button", { name: "Case'i kaydet" }));
    const ozet = await screen.findByTestId("yeni-case-hata-ozeti");
    expect(ozet).toHaveTextContent("Test verisi: Maskeli gizli değer (•••) kaydedilemez");
    expect(olustur).not.toHaveBeenCalled();
    expect(within(form()).getByRole("group", { name: "Test verisi" })).toHaveAccessibleDescription(/Maskeli gizli değer/);
  });

  it("K14: /caseler listesinde elle case 'Elle yazıldı' işaretli", async () => {
    const icerik: TestCaseIcerik = {
      ...bosIcerik(),
      title: "Listede görünen elle case",
      acceptance_criteria_refs: ["AC1"],
      covers: [kayitOzetiHesapla(mockVerisi(), "req-tpd-1")?.coverage_items.find((o) => o.id.startsWith("EP-"))?.id ?? "EP-V1"],
      steps: [{ id: "S1", action: "x", data: null, expected: "y" }],
      expected_result: "z",
    };
    await api.caseOlustur("req-tpd-1", { icerik: icerikTemizle(icerik) });
    uygulama("/caseler");
    const satir = (await screen.findByRole("link", { name: "Listede görünen elle case" })).closest("tr")!;
    expect(within(satir).getByTestId("liste-elle-yazildi")).toHaveTextContent("Elle yazıldı");
  });
});

describe("mock hizası (§4.4)", () => {
  beforeEach(async () => {
    await oturumAc("testci");
  });
  const icerik = (ek: Partial<TestCaseIcerik> = {}): TestCaseIcerik => ({
    ...bosIcerik(),
    title: "T",
    acceptance_criteria_refs: ["AC1"],
    technique: ["EP"],
    covers: ["EP-V1"],
    steps: [{ id: "S1", action: "x", data: null, expected: "y" }],
    expected_result: "z",
    ...ek,
  });

  it("409 kodları: süren derinleştirme `uretim_suruyor`, ajan ürünü `ajan_urunu`; yardım başlatma aynı ön koşulları uygular", async () => {
    const v = mockVerisi();
    (v.derinlestirmeler ??= {})["req-tpd-1"] = { durum: "calisiyor", tur: "negatif", teknik: null, uretim_no: 2, yeni_case_sayisi: null, uyarilar: [], hata: null };
    await expect(api.caseOlustur("req-tpd-1", { icerik: icerik() })).rejects.toMatchObject({ status: 409, kod: "uretim_suruyor" });
    await expect(api.caseYardimBaslat("req-tpd-1", { talimat: "x" })).rejects.toMatchObject({ status: 409, kod: "uretim_suruyor" });
    delete v.derinlestirmeler!["req-tpd-1"];
    await expect(api.caseYardimBaslat("req-ft-1", { talimat: "x" })).rejects.toMatchObject({ status: 409, kod: "cakisma" });
  });

  it("yardım başlatma: gizli bilgi 422 `sir_icerik`, kart no 422 `kisisel_veri`, boş talimat 422 `yardim_gecersiz`, hız sınırı 429 `hiz_siniri`", async () => {
    await expect(api.caseYardimBaslat("req-tpd-1", { talimat: "parola: Gizli123 ile giriş" })).rejects.toMatchObject({ status: 422, kod: "sir_icerik", message: YARDIM_SIR_METNI });
    await expect(api.caseYardimBaslat("req-tpd-1", { talimat: "Kart 5105 1051 0510 5100 ile öde" })).rejects.toMatchObject({ status: 422, kod: "kisisel_veri", message: YARDIM_KISISEL_METNI });
    await expect(api.caseYardimBaslat("req-tpd-1", { talimat: " " })).rejects.toMatchObject({ status: 422, kod: "yardim_gecersiz" });
    // TCKN reddedilmez: iş yüküne maskeli gider (taslak başlığında etiket).
    const y = await api.caseYardimBaslat("req-tpd-1", { talimat: "TC 12345678901 ile kayıt olunsun" });
    let d = await api.caseYardimDurumu("req-tpd-1", y.job_id);
    for (let i = 0; i < 20 && d.durum === "running"; i++) {
      await new Promise((r) => setTimeout(r, 10));
      d = await api.caseYardimDurumu("req-tpd-1", y.job_id);
    }
    expect(d.taslak?.title).toContain("[TCKN maskelendi]");
    expect(JSON.stringify(d)).not.toContain("12345678901");
    manuelCaseAyar.hizSiniri = 2;
    await api.caseYardimBaslat("req-tpd-1", { talimat: "ilk" });
    await expect(api.caseYardimBaslat("req-tpd-1", { talimat: "ikinci" })).rejects.toMatchObject({ status: 429, kod: "hiz_siniri" });
  });

  it("sira_no üretim başına; tekrar kümesine düzeltilmiş case'in AI özgün içeriği dahil; yardım bağı yalnız kendi yardımına", async () => {
    const v = mockVerisi();
    const no = Math.max(...v.caseler.filter((c) => c.requirement_id === "req-tpd-1").map((c) => c.uretim_no ?? 1));
    const ayniUretim = v.caseler.filter((c) => c.requirement_id === "req-tpd-1" && (c.uretim_no ?? 1) === no);
    const tc = await api.caseOlustur("req-tpd-1", { icerik: icerik(), yardim_call_id: "aicall-baskasi" });
    expect(tc.sira_no).toBe(Math.max(...ayniUretim.map((c) => c.sira_no)) + 1);
    expect(tc.yardim_ile).toBe(false);
    expect(v.denetim.some((d) => d.nesne === tc.id && /yardım bağı reddedildi/.test(d.ozet))).toBe(true);
    // Düzeltilmiş AI case'in özgün içeriği (AI-generated etiketli) elle yeniden yazılırsa 409.
    const duzeltilmis = v.caseler.find((c) => c.requirement_id === "req-tpd-1" && c.ai_generated)!;
    const ozgun = { ...icerik({ title: "AI özgün" }), tags: ["AI-generated", "smoke"] };
    duzeltilmis.ai_icerik = ozgun;
    await expect(api.caseOlustur("req-tpd-1", { icerik: { ...ozgun, tags: ["smoke"] } })).rejects.toMatchObject({ status: 409, kod: "ayni_icerik" });
  });

  it("yardım uyarıları alan önekli (core biçimi); taslak AI-generated taşımaz; uygun öğe yoksa yeni kapsam öğesi önerilir", async () => {
    const y = await api.caseYardimBaslat(V3_GEREKSINIM_ID, { talimat: "Sınır değer: 300 karakterlik not" });
    let d = await api.caseYardimDurumu(V3_GEREKSINIM_ID, y.job_id);
    for (let i = 0; i < 20 && d.durum === "running"; i++) {
      await new Promise((r) => setTimeout(r, 10));
      d = await api.caseYardimDurumu(V3_GEREKSINIM_ID, y.job_id);
    }
    expect(d.durum).toBe("done");
    expect(d.taslak?.tags).not.toContain("AI-generated");
    expect(d.uyarilar.every((x) => /^[\w/[\].()kö]+: /.test(x))).toBe(true);
    // V3 özetinde BV öğesi var: yeni öğe önerilmez.
    expect(d.yeni_kapsam_ogeleri).toEqual([]);
  });
});

describe("K8 açıkları: özetsiz üretim (Ö1) ve ikinci tur yeni öğeler (Ö2)", () => {
  const V3 = `/gereksinimler/${V3_GEREKSINIM_ID}/caseler`;
  const acRef = () => mockVerisi().gereksinimler.find((g) => g.id === V3_GEREKSINIM_ID)!.kabul_kriterleri[0].ref;
  const oge = { id: "EP-V7", ac_ref: "AC1", definition: "Kullanıcının tanımı", valid: true };
  const icerik = (ek: Partial<TestCaseIcerik> = {}): TestCaseIcerik => ({
    ...bosIcerik(),
    title: "T",
    acceptance_criteria_refs: ["AC1"],
    technique: ["EP"],
    covers: ["EP-V1"],
    steps: [{ id: "S1", action: "x", data: null, expected: "y" }],
    expected_result: "z",
    ...ek,
  });
  /** req-tpd-1'in üretim özetleri silinir: `kayit_ozeti` null (özetsiz IDE üretimi gibi). */
  const ozetsizYap = () => {
    delete mockVerisi().caseUretimleri!["req-tpd-1"];
  };
  async function bitir(rid: string, jobId: string) {
    let d = await api.caseYardimDurumu(rid, jobId);
    for (let i = 0; i < 20 && d.durum === "running"; i++) {
      await new Promise((r) => setTimeout(r, 10));
      d = await api.caseYardimDurumu(rid, jobId);
    }
    return d;
  }

  beforeEach(async () => {
    await oturumAc("testci");
  });

  it("lib: özet yokken yeni öğe istemci denetiminde engellenir; çakışma kümesi core'unki; birleştirmede formdaki tanım kalır", () => {
    const acler = [{ ref: "AC1", metin: "a" }];
    const ogeForm = { ...oge, teknik: "EP" as const };
    expect(istemciHatalari(icerik({ covers: ["EP-V7"] }), acler, null, [ogeForm]).map((h) => h.mesaj)).toContain(OZETSIZ_YENI_OGE_METNI);
    const ozet = { coverage_items: [{ id: "EP-V1", ac_ref: "AC1", definition: "d", valid: true }], assumptions: [], open_questions: [] };
    expect(istemciHatalari(icerik({ covers: ["EP-V7"] }), acler, ozet, [ogeForm])).toEqual([]);
    // Diğer üretim özetindeki (birleşik özet / kapsam matrisi) kimlik de çakışır.
    expect(istemciHatalari(icerik({ covers: ["EP-V7"] }), acler, ozet, [ogeForm], ["EP-V7"]).map((h) => h.mesaj)).toEqual([
      "Öğe 1: EP-V7 kapsam listesinde zaten var; sıradaki numarayı kullanın.",
    ]);
    expect(
      cakisanKapsamKimlikleri({
        uretimler: [],
        kayit_ozeti: { ...sonUretimOzeti([])!, ...ozet } as never,
        kapsam_matrisi: [
          { item: "AC1", tur: "ac", tanim: "", valid: null, covered_by: [], gerekce: null },
          { item: "BV-3", tur: "oge", tanim: "", valid: true, covered_by: [], gerekce: null },
        ],
      }),
    ).toEqual(["EP-V1", "BV-3"]);
    expect(cakisanKapsamKimlikleri(null)).toEqual([]);
    const birlesik = ogeleriBirlestir([ogeForm], [{ ...oge, definition: "Asistanın tanımı" }, { ...oge, id: "EP-V8" }]);
    expect(birlesik.map((o) => [o.id, o.definition])).toEqual([
      ["EP-V7", "Kullanıcının tanımı"],
      ["EP-V8", "Kullanıcının tanımı"],
    ]);
  });

  it("Ö1: özetsiz üretimde 'Yeni kapsam öğesi ekle' yok, açıklama satırı var; asistanın önerdiği öğe forma alınmaz", async () => {
    ozetsizYap();
    vi.spyOn(api, "caseYardimDurumu").mockResolvedValue({
      durum: "done",
      taslak: { ...bosIcerik(), title: "Kupon", covers: ["EP-I7"], acceptance_criteria_refs: ["AC1"], steps: [{ id: "S1", action: "a", data: null, expected: "b" }], expected_result: "c" },
      aciklama: "Taslak.",
      uyarilar: [OZETSIZ_YARDIM_HATASI],
      ai_call_id: "aicall-x",
      hata: null,
      yeni_kapsam_ogeleri: [{ id: "EP-I7", ac_ref: "AC1", definition: "Önerilen", valid: false }],
    });
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    expect(within(form()).queryByRole("button", { name: "Yeni kapsam öğesi ekle" })).toBeNull();
    expect(within(form()).getByTestId("yeni-case-ozetsiz")).toHaveTextContent(OZETSIZ_YENI_OGE_METNI);
    const panel = within(screen.getByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Geçersiz kupon");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    await waitFor(() => expect(within(form()).getByLabelText(/^Başlık/)).toHaveValue("Kupon"));
    expect(screen.queryByTestId("yeni-kapsam-ogesi")).toBeNull();
  });

  it("Ö1 mock: özetsiz üretimde kayıt 422 `yeni_kapsam_ogeleri` (özet kurulmaz); yardım başlatma 422 `yardim_gecersiz`", async () => {
    ozetsizYap();
    await expect(api.caseOlustur("req-tpd-1", { icerik: icerik({ covers: ["EP-V7"] }), yeni_kapsam_ogeleri: [oge] })).rejects.toMatchObject({
      status: 422,
      kod: "case_gecersiz",
      hatalar: [OZETSIZ_YENI_OGE_HATASI],
    });
    expect(mockVerisi().caseUretimleri?.["req-tpd-1"]).toBeUndefined();
    await expect(api.caseYardimBaslat("req-tpd-1", { talimat: "x", mevcut_icerik: icerik(), yeni_kapsam_ogeleri: [oge] })).rejects.toMatchObject({
      status: 422,
      kod: "yardim_gecersiz",
      hatalar: [OZETSIZ_YARDIM_HATASI],
    });
    // Yardım özetsiz üretimde yeni öğe önermez.
    const y = await api.caseYardimBaslat("req-tpd-1", { talimat: "Sınır değer: 300 karakterlik not" });
    expect((await bitir("req-tpd-1", y.job_id)).yeni_kapsam_ogeleri).toEqual([]);
  });

  it("Ö2 mock: formdaki öğeler kayıtla aynı denetim (çakışma 422 `yardim_gecersiz`); geçerli öğe tanımlı sayılır, yeniden önerilmez", async () => {
    const mevcutId = kayitOzetiHesapla(mockVerisi(), V3_GEREKSINIM_ID)!.coverage_items[0].id;
    await expect(
      api.caseYardimBaslat(V3_GEREKSINIM_ID, { talimat: "x", mevcut_icerik: icerik(), yeni_kapsam_ogeleri: [{ ...oge, id: mevcutId, ac_ref: acRef() }] }),
    ).rejects.toMatchObject({ status: 422, kod: "yardim_gecersiz", hatalar: [expect.stringMatching(/^yeni_kapsam_ogeleri\[0\]\.id: /)] });
    const formOge = { ...oge, id: "EP-V9", ac_ref: acRef() };
    const y = await api.caseYardimBaslat(V3_GEREKSINIM_ID, {
      talimat: "Bir adım ekle",
      mevcut_icerik: icerik({ acceptance_criteria_refs: [acRef()], covers: ["EP-V9"] }),
      yeni_kapsam_ogeleri: [formOge],
    });
    const d = await bitir(V3_GEREKSINIM_ID, y.job_id);
    expect(d.durum).toBe("done");
    expect(d.yeni_kapsam_ogeleri).toEqual([]);
    expect(d.uyarilar.filter((x) => x.startsWith("covers"))).toEqual([]);
  });

  it("Ö2: ikinci turda formdaki yeni öğeler gönderilir; cevaptaki aynı kimlik formdaki tanımı değiştirmez, yenisi eklenir", async () => {
    const baslat = vi.spyOn(api, "caseYardimBaslat");
    uygulama(`${V3}?yeni=1`);
    const u = userEvent.setup();
    await screen.findByRole("form", { name: "Yeni case formu" });
    const f = within(form());
    await u.type(f.getByLabelText(/^Başlık/), "Emoji notu");
    await u.click(f.getAllByRole("checkbox", { name: new RegExp(`^${acRef()}\\b`) })[0]);
    await u.click(f.getByRole("button", { name: "Yeni kapsam öğesi ekle" }));
    await u.type(within(f.getByTestId("yeni-kapsam-ogesi")).getByLabelText(/^Tanım/), "Kullanıcının tanımı");
    const kimlik = (within(f.getByTestId("yeni-kapsam-ogesi")).getByLabelText(/^Kimlik/) as HTMLInputElement).value;
    vi.spyOn(api, "caseYardimDurumu").mockResolvedValue({
      durum: "done",
      taslak: { ...bosIcerik(), title: "Emoji notu", covers: [kimlik, "EP-V8"], acceptance_criteria_refs: [acRef()], steps: [{ id: "S1", action: "a", data: null, expected: "b" }], expected_result: "c" },
      aciklama: "Düzelttim.",
      uyarilar: [],
      ai_call_id: "aicall-y",
      hata: null,
      yeni_kapsam_ogeleri: [
        { id: kimlik, ac_ref: acRef(), definition: "Asistanın tanımı", valid: true },
        { id: "EP-V8", ac_ref: acRef(), definition: "Asistanın yeni öğesi", valid: true },
      ],
    });
    const panel = within(screen.getByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Bir adım ekle");
    await u.click(panel.getByRole("button", { name: "Formu asistanla düzelt" }));
    expect(baslat.mock.calls[0][1].yeni_kapsam_ogeleri).toEqual([{ id: kimlik, ac_ref: acRef(), definition: "Kullanıcının tanımı", valid: true }]);
    await u.click(await screen.findByRole("button", { name: "Forma uygula" }));
    await waitFor(() => expect(screen.getAllByTestId("yeni-kapsam-ogesi")).toHaveLength(2));
    const [ilk, ikinci] = screen.getAllByTestId("yeni-kapsam-ogesi");
    expect(within(ilk).getByLabelText(/^Tanım/)).toHaveValue("Kullanıcının tanımı");
    expect(within(ikinci).getByLabelText(/^Kimlik/)).toHaveValue("EP-V8");
  });
});
