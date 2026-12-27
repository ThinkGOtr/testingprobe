// Demo-B ekranları: Kod üretimi (eşleme, yerel kontrol / defect adayı, PR check'leri, merge kapısı,
// kırarak doğrulama), Koşular (süzgeç, raporlar), Kontrol Kulesi (KPI kaynağı, "ölçülmedi"), rol bazlı
// açılış ve core şekilli yanıtların uyarlanması (canlı derleme, örnek veri yok).
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Rotalar } from "../App";
import { yapilandir } from "../api/http";
import { kirmaUyarla } from "../api/uyumDemoB";
import { ayar, mockVerisi } from "../api/mock/handlers";
import { OturumProvider, varsayilanSayfa } from "../auth";
import { BildirimProvider } from "../components/Bildirim";
import { mergeEngelleri, mergeOnayNotu, mergeUyarilari } from "../lib/kapi";
import { oturumAc, sekmeAc } from "../test/yardimci";
import { kosulariSuz } from "./Kosular";
import { BirlesmisPrCi } from "./ScriptDetay";

function Konum() {
  const k = useLocation();
  return <div data-testid="konum">{k.pathname + k.search}</div>;
}

function uygulama(yol: string) {
  return render(
    <MemoryRouter initialEntries={[yol]}>
      <OturumProvider>
        <BildirimProvider>
          <Rotalar />
          <Routes>
            <Route path="*" element={<Konum />} />
          </Routes>
        </BildirimProvider>
      </OturumProvider>
    </MemoryRouter>,
  );
}

describe("Kod üretimi: ekranlar (örnek veri)", () => {
  it("defect adayı: eşleme tablosu, yerel kontrol açıklaması, PR yok ve merge kapısı gerekçesi", async () => {
    await oturumAc("muhendis");
    uygulama("/kod/scr-3");
    expect(await screen.findByRole("heading", { level: 1, name: /6 adet kampanyalı üründe bedava ürün verilmez/ })).toBeInTheDocument();
    // Defect adayında varsayılan sekme yerel kontrol (sıradaki adım: triage kararı).
    const sinif = screen.getByTestId("yerel-sinif");
    expect(sinif).toHaveTextContent("Defect adayı");
    expect(sinif).toHaveTextContent(/otomatik düzeltme yapılmaz/i);
    expect(screen.getByText(/Gerçekleşen:/).closest("li")).toHaveTextContent("bedava adet 1 · indirim 25,00 TL");
    expect(screen.getByTestId("siradaki-adim")).toHaveTextContent("Test Uzmanı");
    await sekmeAc("Ajan adımları");
    const tablo = screen.getByRole("region", { name: "Eşlenen adımlar tablosu" });
    const satir = within(tablo).getByText('CartPage.expectDiscount("0,00 TL")').closest("tr")!;
    expect(satir).toHaveTextContent("Doğrulama");
    expect(satir).toHaveTextContent("yerel kontrolde koşulur"); // doğrulama uygulamada gözlem iddia etmez
    expect(satir).toHaveTextContent("indirim 0,00 TL");
    await sekmeAc("Pull request");
    expect(screen.getByText("PR açılmadı: defect adayı insana düştü.")).toBeInTheDocument();
    // PR yokken merge kapısı yok (core merge_engelleri = []); PR kartı nedenini söyler.
    expect(screen.queryByTestId("merge-kapisi")).toBeNull();
    expect(screen.queryByRole("button", { name: "Merge et" })).not.toBeInTheDocument();
    // Kod görünümü renklendirilmiş (belirteç sınıfları) ve dosya adını taşır.
    await sekmeAc("Kod");
    const kod = screen.getByLabelText("demo-app/e2e/tests/tpd-1/c3-kampanya-6-adet-bedava-yok.spec.ts içeriği");
    expect(kod.querySelector(".tk-metin")).not.toBeNull();
  });

  it("hata yakalayan test: check listesi, kırma zaman çizelgesi, 'test hata yakalıyor ✓', merge kapısı açık", async () => {
    await oturumAc("muhendis");
    uygulama("/kod/scr-2?sekme=kirarak-dogrula");
    expect(await screen.findByText("Test hata yakalıyor ✓")).toBeInTheDocument();
    expect(screen.getByTestId("kirma-durum")).toHaveTextContent("Geçti: test hata yakalıyor.");
    const zaman = screen.getByRole("list", { name: "Kırarak doğrulama zaman çizelgesi" });
    expect(within(zaman).getAllByRole("listitem").map((l) => l.textContent)).toEqual([
      expect.stringContaining("Yeşil"),
      expect.stringContaining("Kırmızı"),
      expect.stringContaining("Yeşil"),
    ]);
    await sekmeAc("Pull request");
    // Hepsi yeşil check'ler tek satır özet (IA-14); liste açılır ayrıntıda.
    expect(screen.getByTestId("check-ozeti")).toHaveTextContent(/\d+\/\d+ check geçti/);
    const checks = screen.getByRole("list", { name: "PR check'leri" });
    expect(checks).toHaveTextContent("local-ci");
    expect(checks).toHaveTextContent("zorunlu");
    expect(screen.getByTestId("merge-kapisi")).toHaveTextContent("açık ✓");
    // İnsan kapısı henüz geçilmedi (merge insan kararı): amber "bekliyor" şeridi, yeşil değil.
    expect(screen.getByTestId("merge-kapisi")).toHaveClass("kapi-bekliyor");
    expect(screen.getByTestId("merge-kapisi")).not.toHaveClass("kapi-gecti");
    expect(screen.getByRole("button", { name: "Merge et" })).toBeEnabled();
  });

  it("PR açıklaması (core govde) katlanır bölümde güvenli Markdown alt kümesiyle çizilir", async () => {
    await oturumAc("muhendis");
    uygulama("/kod/scr-2");
    const bolum = await screen.findByTestId("pr-aciklamasi");
    expect(within(bolum).getByText("PR açıklaması")).toBeInTheDocument();
    expect(within(bolum).getByText("İzlenebilirlik").closest("strong")).not.toBeNull();
    expect(within(bolum).getByText("TPD-1").tagName).toBe("CODE");
    // Markdown tablosu gerçek tablo (DZ-03): satır hücreleri ayrı, sayfa yatay kaymaz.
    const tablo = within(bolum).getAllByRole("region", { name: "PR açıklaması tablosu" });
    const satir = tablo.map((t) => within(t).queryByText("expectFreeQuantity")).find(Boolean)!.closest("tr")!;
    expect(satir).toHaveTextContent("S3");
    expect(satir).toHaveTextContent("CartPage");
    expect(screen.queryByText(/LocalForge'un PR sayfası yok/)).not.toBeInTheDocument();
  });

  it("değişiklik iste / reddet: ret nedeni seçilmeden düğme kapalı; seçilince PR kapanır ve denetime yazılır", async () => {
    await oturumAc("muhendis");
    const u = userEvent.setup();
    uygulama("/kod/scr-2");
    const bolum = await screen.findByTestId("pr-ret");
    await u.click(within(bolum).getByText("Değişiklik iste / reddet"));
    const reddet = within(bolum).getByRole("button", { name: "Reddet" });
    expect(reddet).toBeDisabled();
    expect(reddet).toHaveAttribute("title", "Önce ret nedeni seçin");
    await u.selectOptions(within(bolum).getByRole("combobox", { name: "Ret nedeni" }), "wrong_element");
    expect(reddet).toBeEnabled();
    await u.click(reddet);
    await waitFor(() => expect(mockVerisi().denetim.at(-1)?.ozet).toContain("reddet · wrong_element"));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Merge et" })).not.toBeInTheDocument());
  });

  it("dal main'in gerisinde: uyarı ve 'Dalı güncelle' düğmesi core'a gider", async () => {
    await oturumAc("muhendis");
    const u = userEvent.setup();
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    s.pr!.dal = { geride: true, guncelleme: null, neden: null };
    uygulama("/kod/scr-2");
    expect(await screen.findByText("Dal main'in gerisinde")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Dalı güncelle" }));
    await waitFor(() => expect(screen.queryByText("Dal main'in gerisinde")).not.toBeInTheDocument());
  });

  it("B22: uygun mutasyon yoksa 'uygulanamaz' — zayıf test işareti yok, mutasyon listesi görünür", async () => {
    await oturumAc("muhendis");
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    s.zayif_test = false;
    s.break_verify = { durum: "not_applicable", asamalar: [], neden: "Kırarak doğrulama uygulanamaz: testin alanı için mutasyon yok." };
    uygulama("/kod/scr-2?sekme=kirarak-dogrula");
    const kutu = await screen.findByTestId("kirma-uygulanamaz");
    expect(kutu).toHaveTextContent("zayıf test işareti değildir");
    expect(screen.getByTestId("kirma-durum")).toHaveTextContent("Uygulanamaz");
    expect(screen.queryByText(/Zayıf test:/)).not.toBeInTheDocument();
  });

  it("B22: kirmaUyarla not_applicable ve mutasyonları uyarlar", () => {
    expect(kirmaUyarla({ durum: "not_applicable", neden: "yok", asamalar: [] }, false)).toEqual({
      durum: "not_applicable",
      asamalar: [],
      neden: "yok",
      mutasyonlar: [],
    });
    const bv = kirmaUyarla(
      {
        durum: "passed",
        asamalar: [],
        mutasyonlar: [{ kod: "giris_karsilama_adi", ad: "Giriş: karşılama adı yanlış", sonuc: "yakalandi" }, { ad: "kodsuz" }],
      },
      false,
    );
    expect(bv.mutasyonlar).toEqual([{ kod: "giris_karsilama_adi", ad: "Giriş: karşılama adı yanlış", sonuc: "yakalandi" }]);
  });

  it("B23: dal geride işaretli değilken de açık PR'da 'Dalı main ile güncelle' core'a gider", async () => {
    await oturumAc("muhendis");
    const u = userEvent.setup();
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    s.pr!.dal = { geride: false, guncelleme: null, neden: null };
    uygulama("/kod/scr-2");
    const dugme = await screen.findByRole("button", { name: "Dalı main ile güncelle" });
    expect(dugme).not.toHaveAttribute("title"); // N6: açıklama yalnız düğme kapalıyken
    expect(screen.queryByText("Dal main'in gerisinde")).not.toBeInTheDocument();
    await u.click(dugme);
    expect(await screen.findByText("Dal güncellemesi kuyruğa alındı.")).toBeInTheDocument();
  });

  it("B23: güncelleme sürerken 'Dalı main ile güncelle' kapalı", async () => {
    await oturumAc("muhendis");
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    s.pr!.dal = { geride: false, guncelleme: "queued", neden: null };
    uygulama("/kod/scr-2");
    const dugme = await screen.findByRole("button", { name: "Dalı main ile güncelle" });
    expect(dugme).toBeDisabled();
    expect(dugme).toHaveAttribute("title", "Dal güncellemesi sürüyor.");
  });

  it("N6: kırarak doğrulama sürerken 'Dalı main ile güncelle' kapalı", async () => {
    await oturumAc("muhendis");
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    s.pr!.dal = { geride: false, guncelleme: null, neden: null };
    s.break_verify = { ...s.break_verify, durum: "running" };
    uygulama("/kod/scr-2?sekme=pr");
    const dugme = await screen.findByRole("button", { name: "Dalı main ile güncelle" });
    expect(dugme).toBeDisabled();
    expect(dugme.getAttribute("title")).toContain("Kırarak doğrulama sürüyor");
  });

  it("Ö3: mutasyon denendi ama etkisiz — 'etkisiz/uygulanamaz', zayıf değil, aşamalar kalır", async () => {
    const bv = kirmaUyarla(
      {
        durum: "not_applicable",
        neden: "Mutasyon etkisiz/uygulanamaz: …",
        asamalar: [
          { ad: "baseline", sonuc: "passed", run_id: "r1", zaman: null },
          { ad: "broken", sonuc: "passed", run_id: "r2", zaman: null },
          { ad: "restored", sonuc: "passed", run_id: "r3", zaman: null },
        ],
        mutasyonlar: [{ kod: "fiyat_p004_31", ad: "P-004 fiyatı 31,00 TL okunur", sonuc: "etkisiz" }],
      },
      false,
    );
    expect(bv.durum).toBe("not_applicable");
    expect(bv.asamalar.map((a) => a.ad)).toEqual(["baseline", "broken", "restored"]);
    expect(bv.mutasyonlar?.[0].sonuc).toBe("etkisiz");
    await oturumAc("muhendis");
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    s.zayif_test = false;
    s.break_verify = bv;
    uygulama("/kod/scr-2?sekme=kirarak-dogrula");
    const kutu = await screen.findByTestId("kirma-uygulanamaz");
    expect(kutu).toHaveTextContent("Mutasyon etkisiz/uygulanamaz");
    expect(screen.getByTestId("kirma-durum")).toHaveTextContent("Mutasyon etkisiz");
    expect(screen.getByTestId("kirma-mutasyonlar")).toHaveTextContent("Etkisiz");
    expect(screen.queryByText(/Zayıf test:/)).not.toBeInTheDocument();
  });

  it("zayıf test: kapı açık, uyarı açık kabulle merge edilir ve kabul notu core'a gider", async () => {
    await oturumAc("muhendis");
    const u = userEvent.setup();
    uygulama("/kod/scr-1?sekme=kirarak-dogrula");
    expect(await screen.findByText(/Zayıf test: testin doğruladığı alana uygun kural bozulduğu hâlde kırılmış uygulamada da yeşil kaldı\./)).toBeInTheDocument();
    await sekmeAc("Pull request");
    const kapi = screen.getByTestId("merge-kapisi");
    expect(kapi).toHaveTextContent("açık ✓");
    // Mock core gibi `merge_kabul_gerekli` gönderir; portal metni aynen gösterir.
    expect(screen.getByTestId("merge-uyarilari")).toHaveTextContent("Zayıf test: testin alanına uygun kural bilerek bozulan uygulamada da yeşil kaldı (açık kabul gerekir).");
    const dugme = screen.getByRole("button", { name: "Merge et" });
    expect(dugme).toHaveAttribute("aria-disabled", "true");
    expect(dugme).toHaveAttribute("title", "Önce uyarıyı kabul edin");
    await u.click(screen.getByRole("checkbox", { name: /zayıf test olarak merge et/ }));
    expect(dugme).not.toHaveAttribute("aria-disabled");
    await u.click(dugme);
    // YD-07: kullanıcı kimliği değil görünen ad.
    await waitFor(() => expect(screen.getByTestId("merge-kapisi")).toHaveTextContent(/✓ Birleştirildi — (?!muhendis)\S/));
    expect(screen.getByTestId("merge-kapisi")).toHaveTextContent(/merge commit \w{7}/);
    expect(screen.getByTestId("merge-kapisi")).not.toHaveTextContent("kapalı");
    expect(screen.queryByRole("button", { name: "Merge et" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Kırarak|Yeniden) doğrula$/ })).not.toBeInTheDocument();
    expect(mockVerisi().denetim.at(-1)?.ozet).toContain("Zayıf test olarak merge edildi");
  });

  it("birleştirilmiş PR (core: merge_engelleri 'durum: merged'): kapı yerine birleştirme bilgisi", async () => {
    await oturumAc("muhendis");
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    s.durum = "merged";
    s.pr = { ...s.pr!, durum: "merged", merge_sha: "5b06333abc", merge_eden: "muhendis", merge_zamani: "2026-10-31T13:15:00Z" };
    s.merge_engelleri = ["PR merge edilebilir durumda değil (durum: merged)"];
    uygulama("/kod/scr-2");
    const kapi = await screen.findByTestId("merge-kapisi");
    expect(kapi).toHaveTextContent(/✓ Birleştirildi — (?!muhendis)\S/);
    expect(kapi).toHaveTextContent("merge commit 5b06333");
    expect(kapi).toHaveClass("kapi-gecti");
    expect(kapi).not.toHaveClass("kapi-bekliyor");
    expect(kapi).not.toHaveTextContent("durum: merged");
    expect(screen.queryByRole("button", { name: "Merge et" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Yeniden doğrula" })).not.toBeInTheDocument();
  });

  it("birleşmiş PR'ın kartı push CI sürerken 'CI: bekliyor · zorunlu' göstermez; push CI ayrı satırda", async () => {
    await oturumAc("muhendis");
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    s.durum = "merged";
    // LocalForge hızlı ileri merge: merge commit'i = PR head; core o commit'in check'lerini (push CI)
    // verir ve PR çıktısında merge_sha taşımaz (bilinmiyor → aynı commit sayılır).
    s.pr = {
      ...s.pr!,
      durum: "merged",
      ci: "pending",
      merge_sha: null,
      checks: [{ ad: "local-ci", durum: "pending", zorunlu: true, url: null, aciklama: null }],
      merge_eden: "muhendis",
    };
    uygulama("/kod/scr-2");
    const push = await screen.findByTestId("push-ci");
    expect(push).toHaveTextContent(/^main üzerinde push CI \(commit [0-9a-f]{7}…?\): koşuyor/);
    expect(push).not.toHaveTextContent("zorunlu");
    expect(within(push).getByRole("link", { name: "Koşular'da izle" })).toHaveAttribute("href", "/kosular?tetik=push");
    expect(screen.getByText("PR CI: merge öncesi yeşil")).toBeInTheDocument();
    expect(screen.queryByText(/^CI: bekliyor$/)).toBeNull();
    expect(screen.getByTestId("merge-kapisi")).toHaveTextContent("✓ Birleştirildi");
  });

  it("birleşmiş PR, ayrı merge commit'i: check'ler PR head'inin merge öncesi sonucu olarak gösterilir", () => {
    render(
      <MemoryRouter>
        <BirlesmisPrCi
          pr={{
            number: 7,
            url: null,
            baslik: "x",
            branch: "tp/x",
            durum: "merged",
            ci: "passed",
            icerik_hash: "h",
            head_sha: "aaaaaaa111",
            merge_sha: "bbbbbbb222",
            checks: [{ ad: "local-ci", durum: "passed", zorunlu: true, url: null, aciklama: null }],
          }}
        />
      </MemoryRouter>,
    );
    const push = screen.getByTestId("push-ci");
    // Uzun sha 7 karakter + "…" (tam değer ipucunda; TS-09).
    expect(push).toHaveTextContent("PR check'leri (merge öncesi, head aaaaaaa…)");
    expect(push).toHaveTextContent("main üzerinde push CI (merge commit bbbbbbb…)");
    expect(push).not.toHaveTextContent("zorunlu");
  });

  it("analist merge edemez (rol); düğme gerekçesi rolü söyler", async () => {
    await oturumAc("analist");
    uygulama("/kod/scr-2");
    expect((await screen.findAllByText("Bu adım Otomasyon Mühendisi rolünde: Gokhan Sipahi bekleniyor")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Merge et" })).toBeNull();
  });

  it("liste: defect adayı rozeti ve onaylı case seçimiyle kod üretimi canlı adımlarla PR'a ulaşır", async () => {
    ayar.isAdimiMs = 1;
    await oturumAc("muhendis");
    const u = userEvent.setup();
    uygulama("/kod");
    const satir = (await screen.findByRole("link", { name: /bedava ürün verilmez/ })).closest("tr")!;
    expect(satir).toHaveTextContent("Defect adayı");
    expect(satir).toHaveTextContent("İnsana düştü");
    // Aday: minimum sipariş case'i (C5, onaylı, kodu yok); beklenen sonucu görünür.
    const aday = screen.getByRole("checkbox", { name: /minimum tutarın altında uyarı/ });
    expect(aday.closest("li")).toHaveTextContent('Beklenen: "Minimum sipariş tutarı 750,00 TL"');
    await u.click(aday);
    await u.click(screen.getByRole("button", { name: "Seçilenler için kod üret (1)" }));
    await waitFor(() => expect(mockVerisi().scriptler.find((s) => s.case_ids.includes("case-1-4"))?.durum).toBe("pr_open"), { timeout: 4000 });
    ayar.isAdimiMs = 0;
  });

  it("PR'ı kapatılmış (değişiklik istendi) case yeniden üretim listesine döner", async () => {
    await oturumAc("muhendis");
    const s = mockVerisi().scriptler.find((x) => x.id === "scr-2")!;
    expect(s.case_ids).toEqual(["case-1-2"]); // C2: "7 adet kampanyalı üründe 1 adet bedava verilir"
    s.durum = "closed";
    uygulama("/kod");
    expect(await screen.findByRole("checkbox", { name: /7 adet kampanyalı üründe 1 adet bedava/ })).toBeInTheDocument();
  });
});

describe("merge kapısı gerekçeleri (core göndermezse türetilir)", () => {
  const temel = {
    durum: "pr_open" as const,
    zayif_test: false,
    yerel_sinif: "gecti" as const,
    break_verify: { durum: "passed" as const, asamalar: [] },
    pr: { number: 1, url: null, baslik: "", branch: "b", durum: "open" as const, ci: "passed" as const, icerik_hash: "", head_sha: "" },
  };
  it("açık kapı → boş; CI kırmızı → başarısız check adı; kırma yok/zayıf → kapı değil uyarı", () => {
    expect(mergeEngelleri(temel)).toEqual([]);
    expect(
      mergeEngelleri({
        ...temel,
        pr: { ...temel.pr, ci: "failed", checks: [{ ad: "local-ci", durum: "failed", zorunlu: true, url: null, aciklama: null }] },
      }),
    ).toEqual(["CI kırmızı: local-ci."]);
    const yok = { ...temel, break_verify: { durum: "not_started" as const, asamalar: [] } };
    expect(mergeEngelleri(yok)).toEqual([]);
    expect(mergeUyarilari(yok)[0]).toMatch(/Kırarak doğrulama yapılmadı/);
    expect(mergeOnayNotu(yok)).toMatch(/kırarak doğrulama yapılmadan merge/i);
    const zayif = { ...temel, zayif_test: true, break_verify: { durum: "weak" as const, asamalar: [] } };
    expect(mergeEngelleri(zayif)).toEqual([]);
    expect(mergeUyarilari(zayif)[0]).toMatch(/^Zayıf test/);
    expect(mergeOnayNotu(zayif)).toBe("Zayıf test olarak merge edildi (insan kabulü).");
    expect(mergeUyarilari(temel)).toEqual([]);
    expect(mergeEngelleri({ ...temel, break_verify: { durum: "running", asamalar: [] } })).toEqual(["Kırarak doğrulama sürüyor."]);
  });
  it("core'un gerekçeleri varsa yalnızca onlar gösterilir (portal kural eklemez)", () => {
    expect(mergeEngelleri({ ...temel, merge_engelleri: ["head sha değişti"] })).toEqual(["head sha değişti"]);
    // C1/C5 gibi kampanya dışı testler: core kapıyı açık sayar → portal da açık (zayıf işaretine rağmen).
    expect(mergeEngelleri({ ...temel, zayif_test: true, break_verify: { durum: "weak", asamalar: [] }, merge_engelleri: [] })).toEqual([]);
  });
});

describe("Koşular", () => {
  it("süzgeç adres çubuğunda; tetik ve kaynak çipleri; kırma koşuları gizlenebilir", async () => {
    await oturumAc("sunucu");
    const u = userEvent.setup();
    uygulama("/kosular");
    const tablo = await screen.findByRole("region", { name: "Koşular tablosu" });
    const toplam = within(tablo).getAllByRole("row").length - 1;
    await u.selectOptions(screen.getByRole("combobox", { name: "Tetik" }), "local_check");
    expect(screen.getByTestId("konum")).toHaveTextContent("tetik=local_check");
    const satirlar = within(screen.getByRole("region", { name: "Koşular tablosu" })).getAllByRole("row").slice(1);
    expect(satirlar.length).toBeLessThan(toplam);
    for (const r of satirlar) expect(r).toHaveTextContent("Yerel kontrol");
  });

  it("kosulariSuz: kırma koşuları kapatılınca BREAK_CAMPAIGN koşuları düşer", () => {
    const k = mockVerisi().kosular;
    const hepsi = kosulariSuz(k, { tetik: "", kaynak: "", durum: "", kirma: true });
    const kirmasiz = kosulariSuz(k, { tetik: "", kaynak: "", durum: "", kirma: false });
    expect(hepsi.length).toBe(k.length);
    expect(kirmasiz.every((x) => !x.break_campaign)).toBe(true);
    expect(kirmasiz.length).toBeLessThan(hepsi.length);
  });

  it("Otomasyon Mühendisi 'Deploy sonrası testleri koş' ile koşu kuyruğa alır; Sistem Yöneticisi tetik görmez", async () => {
    await oturumAc("muhendis");
    const u = userEvent.setup();
    const { unmount } = uygulama("/kosular");
    await u.click(await screen.findByRole("button", { name: "Deploy sonrası testleri koş" }));
    expect(await screen.findAllByText(/Deploy koşusu sıraya alındı/)).not.toHaveLength(0);
    unmount();
    await oturumAc("sunucu");
    uygulama("/kosular");
    await screen.findByRole("heading", { name: "Koşular" });
    expect(screen.queryByRole("button", { name: "Deploy sonrası testleri koş" })).toBeNull();
  });

  it("Geliştirici manuel koşu başlatır; prod'da core 403 mesajı gösterilir", async () => {
    const { mockOrtam } = await import("../api/mock/handlers");
    await oturumAc("gelistirici");
    const u = userEvent.setup();
    uygulama("/kosular");
    await u.click(await screen.findByRole("button", { name: "Manuel koşu başlat" }));
    expect(await screen.findAllByText(/Manuel koşusu sıraya alındı/)).not.toHaveLength(0);
    mockOrtam.ortam = "prod";
    try {
      await u.click(screen.getByRole("button", { name: "Manuel koşu başlat" }));
      expect(await screen.findByText(/prod ortamında koşu başlatamaz/)).toBeInTheDocument();
    } finally {
      mockOrtam.ortam = "dev";
    }
  });

  it("koşu detayı: raporlar kartı, adres yoksa nedeniyle düz metin; üretilen teste bağlantı", async () => {
    await oturumAc("muhendis");
    uygulama("/kosular/run-108?sekme=raporlar");
    const kart = await screen.findByRole("region", { name: "Raporlar ve bağlantılar" });
    expect(kart).toHaveTextContent("Playwright HTML raporu");
    expect(within(kart).queryByRole("link", { name: /Playwright HTML raporu/ })).not.toBeInTheDocument();
    expect(within(kart).getByRole("link", { name: "Üretilen test" })).toHaveAttribute("href", "/kod/scr-3");
  });
});

describe("Kontrol Kulesi", () => {
  it("her KPI'nın kaynak ipucu var; ölçülmüş baz değer yoksa kazanç yok; uyarılar görünür", async () => {
    await oturumAc("sunucu");
    uygulama("/kontrol-kulesi");
    await screen.findByRole("heading", { name: "Geçme oranı" });
    const ipuclari = screen.getAllByTestId("kaynak-ipucu");
    expect(ipuclari.length).toBeGreaterThanOrEqual(9);
    for (const i of ipuclari) expect(i.getAttribute("aria-label")).toMatch(/^Kaynak: /);
    expect(screen.getByRole("img", { name: /Kaynak: test_result \(JUnit XML\)/ })).toBeInTheDocument();
    // IA-19: ölçülmeyen KPI kutu olarak çizilmez; adı ve nedeni "Ölçülmeyenler" satırında.
    expect(screen.queryByTestId("hazirlik-kazanci")).toBeNull();
    expect(screen.getByTestId("kule-olculmeyenler")).toHaveTextContent(/Hazırlık kazancı: hiçbir story'de manuel baz değer ölçülmedi/);
    expect(screen.getByText(/ölçülmüş manuel baz değer yok/)).toBeInTheDocument();
    // Tasarımda geçme oranı hedefi yok: hedef çizgisi uydurulmaz.
    expect(screen.queryByText(/Kesikli çizgi/)).not.toBeInTheDocument();
  });

  it("açık defect adayı karnede 'Geçti'nin yanında ve geçme oranının altında görünür (mock: C3)", async () => {
    await oturumAc("sunucu");
    uygulama("/kontrol-kulesi");
    const ozet = await screen.findByTestId("defect-adayi-ozet");
    expect(ozet).toHaveTextContent("⚠ 1 açık defect adayı");
    expect(within(ozet).getByRole("link", { name: "Kod üretiminde incele" })).toHaveAttribute("href", "/kod");
    const tablo = screen.getByRole("region", { name: "Karne tablosu" });
    const satir = within(tablo).getByText("TPD-1").closest("tr")!;
    expect(within(satir).getByText("1 defect adayı")).toBeInTheDocument();
    const diger = within(tablo).getByText("TPD-4").closest("tr")!;
    expect(within(diger).queryByText(/defect adayı/)).toBeNull();
    // Sunucu düğmeleri core'da olmayan uçlara gitmez (404 yok).
    expect(screen.queryByRole("button", { name: "Buton kimliğini değiştir" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Demoyu sıfırla" })).toBeNull();
  });
});

describe("Kontrol Kulesi: günlük geçme oranı grafiği", () => {
  it("grafik kabı adlı group; her sütun role=img ve 'gün: oran' adı taşır; tek Tab durağı (ET-08)", async () => {
    await oturumAc("sunucu");
    uygulama("/kontrol-kulesi");
    const grafik = await screen.findByRole("group", { name: /ayrıntılar aşağıdaki tabloda\./i });
    // Kap img olsaydı alt öğeler sunumsal olur, odak durakları adsız kalırdı (4.1.2).
    expect(grafik).not.toHaveAttribute("role", "img");
    const sutunlar = [...grafik.querySelectorAll<SVGElement>("[tabindex]")];
    expect(sutunlar.length).toBeGreaterThan(0);
    for (const d of sutunlar) {
      expect(d).toHaveAttribute("role", "img");
      expect(d).toHaveAccessibleName(/^\S.*: %?\d/);
    }
    expect(within(grafik).getAllByRole("img")).toHaveLength(sutunlar.length);
    // Gezinen tabindex: yalnız bir sütun Tab durağı; ← ile önceki sütuna geçer.
    const duraklar = sutunlar.filter((d) => d.getAttribute("tabindex") === "0");
    expect(duraklar).toHaveLength(1);
    if (sutunlar.length > 1) {
      duraklar[0].focus();
      fireEvent.keyDown(duraklar[0], { key: "Home" });
      expect(sutunlar[0]).toHaveAttribute("tabindex", "0");
      expect(document.activeElement).toBe(sutunlar[0]);
    }
  });
});

describe("Kontrol Kulesi: KPI şeridi (F4)", () => {
  it("beş öğe şeritte; testid ve (i) ipucu öğeyle taşındı, kartlarda kopya yok; maliyet şeritte değil", async () => {
    await oturumAc("sunucu");
    uygulama("/kontrol-kulesi");
    const serit = await screen.findByTestId("kule-kpi");
    for (const id of ["gecme-orani", "defect-adayi-ozet"]) {
      expect(screen.getAllByTestId(id)).toHaveLength(1);
      expect(serit).toContainElement(screen.getByTestId(id));
    }
    expect(within(serit).getByRole("meter", { name: "Case kabul oranı" })).toBeInTheDocument();
    expect(screen.getAllByRole("meter", { name: "Case kabul oranı" })).toHaveLength(1);
    // Örnek veride review başarısı ölçülmedi: kutu yok, "Ölçülmeyenler" satırında.
    expect(within(serit).queryByText("Script ilk review başarısı")).toBeNull();
    expect(screen.getByTestId("kule-olculmeyenler")).toHaveTextContent("Script ilk review başarısı");
    for (const ad of [/^Kaynak: test_result/]) expect(within(serit).getAllByRole("img", { name: ad })).toHaveLength(1);
    expect(serit).not.toHaveTextContent(/Maliyet|Bugün/);
    expect(screen.getAllByRole("heading", { name: "Geçme oranı" })).toHaveLength(1);
    expect(within(serit).queryByRole("heading")).toBeNull();
    // IA-19: AI katkısı "Hız ve maliyet" bölüm sekmesinde.
    await sekmeAc("Hız ve maliyet");
    const ai = screen.getByRole("region", { name: "AI katkısı" });
    expect(within(ai).getByText("Maliyet (toplam)")).toBeInTheDocument();
    expect(within(ai).queryByTestId("hazirlik-kazanci")).toBeNull();
    await sekmeAc("Özet");
    expect(within(screen.getByRole("region", { name: "Geçme oranı" })).queryByTestId("gecme-orani")).toBeNull();
    // IA-19: ölçülmemiş kazanç şeritte kutu değil, tek "Ölçülmeyenler" satırında.
    expect(screen.queryByTestId("hazirlik-kazanci")).toBeNull();
    expect(screen.getByTestId("kule-olculmeyenler")).toHaveTextContent(/Ölçülmeyenler \(\d\): .*Hazırlık kazancı/);
  });

  it("(i) kaynak ipucu klavye odağıyla açılır, Escape ile kapanır; ad ve rol aynı (1.4.13)", async () => {
    await oturumAc("sunucu");
    uygulama("/kontrol-kulesi");
    const serit = await screen.findByTestId("kule-kpi");
    const ipucu = within(serit).getAllByRole("img", { name: /^Kaynak: test_result/ })[0];
    expect(ipucu).toHaveAttribute("tabindex", "0");
    expect(ipucu).not.toHaveAttribute("data-acik");
    const u = userEvent.setup();
    await u.click(document.body);
    ipucu.focus();
    await waitFor(() => expect(ipucu).toHaveAttribute("data-acik"));
    await u.keyboard("{Escape}");
    expect(ipucu).not.toHaveAttribute("data-acik");
    expect(ipucu).toHaveFocus();
    await u.hover(ipucu);
    expect(ipucu).toHaveAttribute("data-acik");
    await u.unhover(ipucu);
    expect(ipucu).not.toHaveAttribute("data-acik");
  });
});

describe("rol bazlı açılış", () => {
  it("varsayilanSayfa: sistem yöneticisi → Demo yol haritası, Otomasyon Mühendisi → Kod üretimi; uç yoksa sıradaki ekran", () => {
    expect(varsayilanSayfa("admin")).toBe("/yol-haritasi");
    // TP UX IA-01: insan kapısı olan rollerin açılışı İşlerim; core ucu yoksa eski sıra.
    expect(varsayilanSayfa("engineer")).toBe("/islerim");
    expect(varsayilanSayfa("engineer", (_m, y) => y !== "/work-queue")).toBe("/kod");
    expect(varsayilanSayfa("tester")).toBe("/islerim");
    expect(varsayilanSayfa("auditor")).toBe("/denetim");
    expect(varsayilanSayfa("viewer")).toBe("/kontrol-kulesi");
    expect(varsayilanSayfa("developer")).toBe("/kosular");
    // Kaldırılan `presenter` geçiş süresince Sistem Yöneticisi sayılır.
    expect(varsayilanSayfa("presenter" as never)).toBe("/yol-haritasi");
    const yalnizGereksinim = (_m: string, y: string) => y === "/requirements";
    expect(varsayilanSayfa("engineer", yalnizGereksinim)).toBe("/gereksinimler");
    expect(varsayilanSayfa("admin", (_m, y) => y === "/runs" || y === "/requirements")).toBe("/yol-haritasi");
    expect(varsayilanSayfa("admin", (_m, y) => y === "/runs")).toBe("/kosular");
  });

  it("örnek veri: sunucu girişte Demo yol haritasına, mühendis Kod üretimine düşer", async () => {
    await oturumAc("sunucu");
    uygulama("/");
    await waitFor(() => expect(screen.getByTestId("konum")).toHaveTextContent("/yol-haritasi"));
  });
});

describe("canlı derleme: core şekilli Demo-B yanıtları", () => {
  afterEach(() => vi.unstubAllGlobals());

  const OPENAPI = {
    paths: Object.fromEntries(
      ["/auth/me", "/auth/login", "/requirements", "/cases", "/scripts", "/scripts/{script_id}", "/runs", "/runs/{run_id}", "/control-tower", "/events"].map((p) => [
        p,
        { get: {} },
      ]),
    ),
  };

  function sahteCore(rol: string, ek: Record<string, unknown>) {
    return vi.fn().mockImplementation((url: string) => {
      const j = (status: number, govde: unknown) =>
        Promise.resolve(new Response(JSON.stringify(govde), { status, headers: { "Content-Type": "application/json" } }));
      if (url === "/api/openapi.json") return j(200, OPENAPI);
      if (url === "/api/auth/me") return j(200, { id: "u1", kullanici_adi: rol, rol });
      const yol = url.replace(/^\/api/, "").split("?")[0];
      if (yol in ek) return j(200, ek[yol]);
      return j(404, { detail: "Not Found" });
    });
  }

  it("Kontrol Kulesi: ölçülmemiş KPI'lar 'veri yok'/'ölçülmedi', a11y taranmadı; örnek sayı yok", async () => {
    yapilandir({ mockZorunlu: false, mockOtomatik: false, yetenekKesfi: true });
    vi.stubGlobal(
      "fetch",
      sahteCore("presenter", {
        "/control-tower": {
          son_kosular: [],
          gecme_orani: { oran: null, toplam: 0, gecen: 0, donem_gun: 7 },
          flaky: [],
          karne: [],
          ai_katkisi: { kabul_orani: null, script_ilk_review: null, manuel_baz_ms: null, maliyet_usd_toplam: 0 },
          a11y: null,
          kaynaklar: { gecme_orani: { kaynak: "test_result (JUnit XML)" } },
          uyarilar: [],
        },
      }),
    );
    uygulama("/kontrol-kulesi");
    // IA-19 / IA-21: hiç verisi olmayan projede ölçü kutuları yerine tek "ilk adım" kartı.
    expect(await screen.findByTestId("kule-bos")).toHaveTextContent(/İlk adım: Analist Jira'dan story çeker/);
    expect(screen.getByRole("link", { name: "Gereksinimlere git" })).toHaveAttribute("href", "/gereksinimler");
    expect(screen.queryByTestId("kule-kpi")).toBeNull();
    expect(screen.queryByText("ÖRNEK VERİ")).not.toBeInTheDocument();
    // Yüzde yalnızca tasarım hedeflerinde (Hedef ≥ %70 / %60) görünür; ölçüm yüzdesi uydurulmaz.
    expect(screen.queryAllByText(/%\d/).filter((e) => !/Hedef ≥/.test(e.textContent ?? ""))).toEqual([]);
  });

  it("Kontrol Kulesi: core karnesindeki acik_defect_adayi 'Geçti' yanında amber çip olarak çizilir", async () => {
    yapilandir({ mockZorunlu: false, mockOtomatik: false, yetenekKesfi: true });
    vi.stubGlobal(
      "fetch",
      sahteCore("presenter", {
        "/control-tower": {
          son_kosular: [],
          gecme_orani: { oran: 1, toplam: 3, gecen: 3, son_n: 20, birim: "kosu" },
          flaky: [],
          karne: [{ story_key: "TPD-1", baslik: "Sepet", case_sayisi: 4, otomasyon_kapsami: 0.75, son_sonuc: "passed", acik_bug: 2, bug_taslagi: 1, acik_defect_adayi: 1 }],
          ai_katkisi: {},
          a11y: null,
          kaynaklar: {},
          uyarilar: [],
        },
      }),
    );
    uygulama("/kontrol-kulesi");
    const tablo = await screen.findByRole("region", { name: "Karne tablosu" });
    const satir = within(tablo).getByText("TPD-1").closest("tr")!;
    expect(within(satir).getByText("Geçti")).toBeInTheDocument();
    expect(within(satir).getByText("1 defect adayı")).toHaveClass("cip-uyari");
    expect(screen.getByTestId("defect-adayi-ozet")).toHaveTextContent("1 açık defect adayı");
    // core karnesi: acik_bug = yayınlanmış farklı Jira anahtarı; bug_taslagi = yayınlanmamış (kırma hariç) taslak.
    expect(screen.getByTestId("karne-bug-TPD-1")).toHaveTextContent("2 · taslak 1");
  });

  it.each([
    ["karne boş", [], "—"],
    [
      "karnede açık defect adayı yok",
      [{ story_key: "TPD-1", baslik: "Sepet", case_sayisi: 4, otomasyon_kapsami: 1, son_sonuc: "passed", acik_bug: 0, bug_taslagi: 0, acik_defect_adayi: 0 }],
      "0",
    ],
  ])("Kontrol Kulesi KPI şeridi: %s → defect adayı '%s', amber yok, 'Kod üretiminde incele' yok", async (_ad, karne, beklenen) => {
    yapilandir({ mockZorunlu: false, mockOtomatik: false, yetenekKesfi: true });
    vi.stubGlobal(
      "fetch",
      sahteCore("presenter", {
        "/control-tower": {
          son_kosular: [],
          gecme_orani: { oran: 1, toplam: 3, gecen: 3, son_n: 20, birim: "kosu" },
          flaky: [],
          karne,
          ai_katkisi: {},
          a11y: null,
          kaynaklar: {},
          uyarilar: [],
        },
      }),
    );
    uygulama("/kontrol-kulesi");
    const ozet = await screen.findByTestId("defect-adayi-ozet");
    expect(ozet.querySelector(".metrik-deger")).toHaveTextContent(new RegExp(`^${beklenen}$`));
    expect(ozet).toHaveTextContent(`${beklenen} açık defect adayı`);
    expect(ozet).not.toHaveTextContent("⚠");
    expect(ozet.querySelector(".kule-kpi-uyari")).toBeNull();
    expect(within(ozet).queryByRole("link", { name: "Kod üretiminde incele" })).toBeNull();
  });

  it("script detayı DB kolon adlarıyla (kirma_dogrulama, uretim_modu, step_mapping, pull_request.checks) çizilir", async () => {
    yapilandir({ mockZorunlu: false, mockOtomatik: false, yetenekKesfi: true });
    vi.stubGlobal(
      "fetch",
      sahteCore("engineer", {
        "/scripts/s-1": {
          id: "s-1",
          test_case_ids: ["c-1"],
          jira_key: "TPD-1",
          title: "7 adet kampanyalı üründe 1 adet bedava verilir",
          dosya_yolu: "e2e/tests/tpd-1/c2.spec.ts",
          durum: "pr_open",
          uretim_modu: "replay",
          icerik: 'await cart.expectDiscount("25,00 TL");\n',
          zayif_test: false,
          kirma_dogrulama: { baseline: { sonuc: "passed", run_id: "r1" }, broken: { sonuc: "failed", run_id: "r2" }, restored: { sonuc: "passed", run_id: "r3" } },
          step_mapping: [{ adim_no: 1, adim_kimligi: "S4", po_sinifi: "CartPage", po_metodu: "expectDiscount", argumanlar: ["25,00 TL"], dogrulandi: true }],
          yerel_kontrol: { tsc: { ok: true }, eslint: { ok: true }, ast_guard: { ok: true }, repeat_each: 3, run: { run_id: "r0", status: "passed" } },
          pull_request: {
            number: 7,
            title: "test(TPD-1): …",
            branch: "tp/case-1",
            state: "open",
            head_sha: "abc",
            icerik_hash: "h",
            checks: [{ name: "local-ci", conclusion: "success", required: true }],
          },
          ajan_adimlari: [{ adim: 1, tool: "browser_navigate", ozet: "await page.goto('/giris')", ekran_goruntusu_url: "/scripts/s-1/screens/1.png" }],
        },
        "/scripts": [],
        "/cases": [],
      }),
    );
    uygulama("/kod/s-1?sekme=kirarak-dogrula");
    expect(await screen.findByText("Test hata yakalıyor ✓")).toBeInTheDocument();
    expect(screen.getAllByText("REPLAY", { selector: ".rozet-replay" }).length).toBeGreaterThan(0);
    await sekmeAc("Pull request");
    expect(screen.getByRole("list", { name: "PR check'leri" })).toHaveTextContent("local-ci");
    expect(screen.getByTestId("merge-kapisi")).toHaveTextContent("açık ✓");
    await sekmeAc("Ajan adımları");
    expect(screen.getByText('CartPage.expectDiscount("25,00 TL")')).toBeInTheDocument();
    // Core göreli ekran görüntüsü adresi portalda /api önekiyle açılır; ajan olayı doğrulama taşımıyorsa uydurulmaz.
    expect(screen.getByRole("img", { name: /Adım 1 ekran görüntüsü/ })).toHaveAttribute("src", "/api/scripts/s-1/screens/1.png");
    expect(screen.queryByText(/snapshot'ta doğrulandı/)).not.toBeInTheDocument();
  });
});
