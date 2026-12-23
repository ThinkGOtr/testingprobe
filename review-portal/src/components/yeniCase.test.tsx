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
import { MANUEL_DURUM_HATASI } from "../api/mock/manuelCase";
import type { TestCaseIcerik } from "../api/types";
import { OturumProvider } from "../auth";
import { aiEtiketiniAyikla, bosIcerik, caseYardimDurumuUyarla, formBosMu, icerikTemizle, istemciHatalari, sonUretimOzeti, sunucuHatalari, taslagiFormaCevir } from "../lib/yeniCase";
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

/** İstemci denetiminden geçen asgari içerik (TPD-1 AC1, EP). */
async function formuDoldur(u: UserEvent) {
  const f = within(form());
  await u.type(f.getByLabelText(/^Başlık/), "Geçersiz kuponla sipariş reddedilir");
  await u.click(f.getByRole("checkbox", { name: /^AC1\b/ }));
  await u.click(within(f.getByRole("group", { name: /^Test tasarım teknikleri/ })).getByRole("checkbox", { name: /^EP\b/ }));
  // Son üretimin özeti varsa kapsam öğesi listeden seçilir (çekirdek notu 4), yoksa yazılır.
  const kapsam = f.queryByRole("group", { name: /^Kapsadığı öğeler/ });
  if (kapsam) await u.click(within(kapsam).getAllByRole("checkbox", { name: /^EP-/ })[0]);
  else await u.type(f.getByLabelText(/^Kapsadığı öğeler/), "EP-I1");
  await u.type(f.getByLabelText("S1 eylem"), "Geçersiz kupon kodu girin");
  await u.type(f.getByLabelText("S1 beklenen"), "Hata mesajı görünür");
  await u.type(f.getByLabelText("Beklenen sonuç"), "Sipariş oluşmaz");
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
    expect(ozet).toHaveTextContent("En az bir test tasarım tekniği seçin.");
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
    expect(within(form()).getByRole("group", { name: /^Adımlar/ })).toHaveAccessibleDescription("[0].expected Beklenen sonuç ölçülebilir olmalı.");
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
    expect(within(kart).getByText(/Elle yazıldı \(model çağrısı yok\)/)).toBeInTheDocument();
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

  it("Yoklamayı bırak: iş izlenmez, sonuç forma uygulanmaz", async () => {
    vi.spyOn(api, "caseYardimDurumu").mockResolvedValue({ durum: "running", taslak: null, aciklama: null, uyarilar: [], ai_call_id: null, hata: null });
    caseYardimAyari.aralikMs = 5;
    uygulama(`${TPD1}?yeni=1`);
    const u = userEvent.setup();
    const panel = within(await screen.findByTestId("case-asistani"));
    await u.type(panel.getByLabelText("Talimat"), "Sınır değerini test et");
    await u.click(panel.getByRole("button", { name: "Asistana gönder" }));
    expect(await screen.findByText(/Asistan taslağı hazırlıyor/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Yoklamayı bırak" }));
    expect(screen.getByText(/Yoklama bırakıldı/)).toBeInTheDocument();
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
    expect(await screen.findByText(/Asistanın sonucu okunamadı \(3 deneme\)/)).toBeInTheDocument();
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
    await u.selectOptions(within(form()).getByLabelText("Durum"), "assumption_dependent");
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
    expect(e.hatalar).toEqual(expect.arrayContaining([expect.stringMatching(/^covers: Kapsam öğesi tanımlı değil: EP-V1/)]));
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
      { alan: "title", mesaj: "kısa" },
      { alan: "covers", mesaj: "tanımsız EP-X" },
      { alan: "steps", mesaj: "[2].action boş" },
      { alan: null, mesaj: "Kapsam öğesi tanımlı değil: X" },
      { alan: null, mesaj: "yok" },
    ]);
  });

  it("istemciHatalari: geçerli içerikte boş; bilinmeyen AC, teknik öneki, sentetik olmayan veri, maske yakalanır", () => {
    expect(istemciHatalari(gecerli(), AC)).toEqual([]);
    const h = istemciHatalari(
      { ...gecerli(), acceptance_criteria_refs: ["AC9"], technique: ["EP", "BVA"], test_data: [{ name: "v", value: "•••", class: null, synthetic: false, is_attack_payload: false }] },
      AC,
    );
    expect(h.map((x) => x.alan)).toEqual(["acceptance_criteria_refs", "covers", "test_data", null]);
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
  });
});

describe("mock uçları (sözleşme §4.3)", () => {
  it("izin: Analist 403; durum uygun değilse 409; başkasının yardım işi 404", async () => {
    await oturumAc("analist");
    await expect(api.caseOlustur("req-tpd-1", { icerik: bosIcerik() })).rejects.toMatchObject({ status: 403 });
    await api.logout();
    await oturumAc("testci");
    await expect(api.caseOlustur("req-ft-1", { icerik: bosIcerik() })).rejects.toMatchObject({ status: 409, message: MANUEL_DURUM_HATASI, kod: "kapi_kapali" });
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
    expect((e as ApiError).hatalar).toEqual(expect.arrayContaining(["title: Başlık boş olamaz.", "acceptance_criteria_refs: En az bir kabul kriterine atıf gerekir."]));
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
