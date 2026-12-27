import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { Rotalar } from "../App";
import { KAYNAK } from "../api/mock/fixtures";
import { mockOlayYayinla } from "../api/mock/olaylar";
import { OturumProvider } from "../auth";
import { BildirimProvider } from "../components/Bildirim";
import { oturumAc, sekmeAc } from "../test/yardimci";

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

describe("oturum ve yönlendirme", () => {
  it("oturumsuz kullanıcıyı girişe yönlendirir; girişten sonra role göre açılış ekranına gider", async () => {
    const u = userEvent.setup();
    uygulama("/kosular");
    expect(await screen.findByRole("heading", { name: "Oturum aç" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Giriş yap" }));
    expect(screen.getByRole("alert")).toHaveTextContent("zorunlu");
    await u.type(screen.getByLabelText("Kullanıcı adı"), "yok");
    await u.type(screen.getByLabelText("Parola"), "x");
    await u.click(screen.getByRole("button", { name: "Giriş yap" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Kullanıcı adı veya parola hatalı.");
    await u.clear(screen.getByLabelText("Kullanıcı adı"));
    await u.type(screen.getByLabelText("Kullanıcı adı"), "sunucu");
    await u.click(screen.getByRole("button", { name: "Giriş yap" }));
    // Geldiği sayfaya (koşular) döner
    expect(await screen.findByRole("heading", { name: "Koşular", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("ÖRNEK VERİ")).toBeInTheDocument();
  });

  it("menü: Claude Code kanalı ekranı kaldırıldı; hiçbir rolde menüde yok", async () => {
    await oturumAc("gelistirici");
    const ilk = uygulama("/");
    expect(await screen.findByRole("heading", { name: "Koşular", level: 1 })).toBeInTheDocument();
    let menu = screen.getByRole("navigation", { name: "Ana menü" });
    expect(within(menu).queryByText("Claude Code kanalı")).toBeNull();
    expect(within(menu).getByText("Kontrol Kulesi")).toBeInTheDocument();
    ilk.unmount();
    await oturumAc("muhendis");
    uygulama("/");
    // TP UX IA-01: Otomasyon Mühendisinin açılışı İşlerim (rolün kuyruğu).
    expect(await screen.findByRole("heading", { name: "İşlerim", level: 1 })).toBeInTheDocument();
    menu = screen.getByRole("navigation", { name: "Ana menü" });
    expect(within(menu).queryByText("Claude Code kanalı")).toBeNull();
  });

  it("eski /claude-code yer imi bilinmeyen rota olarak 'Sayfa bulunamadı' açar", async () => {
    await oturumAc("testci");
    uygulama("/claude-code");
    expect(await screen.findByRole("heading", { level: 1, name: "Sayfa bulunamadı" })).toBeInTheDocument();
  });

  it("çıkış oturumu kapatır", async () => {
    await oturumAc("analist");
    const u = userEvent.setup();
    uygulama("/denetim");
    await screen.findByRole("heading", { name: "Denetim kaydı", level: 1 });
    await u.click(screen.getByRole("button", { name: "Çıkış" }));
    expect(await screen.findByRole("heading", { name: "Oturum aç" })).toBeInTheDocument();
  });

  it("mobil menü Escape ile kapanır ve odak menü düğmesine döner", async () => {
    await oturumAc("analist");
    const u = userEvent.setup();
    uygulama("/denetim");
    await screen.findByRole("heading", { name: "Denetim kaydı", level: 1 });
    const dugme = screen.getByRole("button", { name: "Menü" });
    const menu = screen.getByRole("navigation", { name: "Ana menü" });
    await u.click(dugme);
    expect(dugme).toHaveAttribute("aria-expanded", "true");
    expect(menu).toHaveClass("acik");
    within(menu).getByRole("link", { name: "Bug taslakları" }).focus();
    await u.keyboard("{Escape}");
    expect(dugme).toHaveAttribute("aria-expanded", "false");
    expect(menu).not.toHaveClass("acik");
    expect(dugme).toHaveFocus();
    // Kapalıyken Escape bir şey yapmaz (odak çalınmaz).
    screen.getByRole("button", { name: "Çıkış" }).focus();
    await u.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Çıkış" })).toHaveFocus();
  });

  it("açık mobil menü kipseldir: odak ilk bağlantıda, içerik inert, Tab menü ile düğme arasında döner", async () => {
    await oturumAc("analist");
    const u = userEvent.setup();
    uygulama("/denetim");
    await screen.findByRole("heading", { name: "Denetim kaydı", level: 1 });
    const dugme = screen.getByRole("button", { name: "Menü" });
    const menu = screen.getByRole("navigation", { name: "Ana menü" });
    const ana = document.getElementById("ana-icerik")!;
    await u.click(dugme);
    const baglantilar = within(menu).getAllByRole("link");
    expect(baglantilar[0]).toHaveFocus();
    expect(ana.inert).toBe(true);
    baglantilar[baglantilar.length - 1]!.focus();
    await u.tab();
    expect(dugme).toHaveFocus();
    await u.tab({ shift: true });
    expect(baglantilar[baglantilar.length - 1]).toHaveFocus();
    await u.keyboard("{Escape}");
    expect(dugme).toHaveFocus();
    expect(ana.inert).toBe(false);
  });

  it("açık mobil menüden gezinince menü kapanır, odak yeni sayfanın içeriğine geçer (body'ye düşmez)", async () => {
    await oturumAc("analist");
    const u = userEvent.setup();
    uygulama("/denetim");
    await screen.findByRole("heading", { name: "Denetim kaydı", level: 1 });
    const dugme = screen.getByRole("button", { name: "Menü" });
    const menu = screen.getByRole("navigation", { name: "Ana menü" });
    await u.click(dugme);
    await u.click(within(menu).getByRole("link", { name: "Bug taslakları" }));
    await screen.findByRole("heading", { name: "Bug taslakları", level: 1 });
    expect(dugme).toHaveAttribute("aria-expanded", "false");
    expect(menu).not.toHaveClass("acik");
    expect(screen.getByRole("main")).toHaveFocus();
    // Menü kapalıyken (geniş ekran) bağlantıyla gezinmek odağı taşımaz.
    const kontrolKulesi = within(menu).getByRole("link", { name: "Kontrol Kulesi" });
    await u.click(kontrolKulesi);
    await screen.findByRole("heading", { name: "Kontrol Kulesi", level: 1 });
    expect(kontrolKulesi).toHaveFocus();
  });
});

describe("ekranlar", () => {
  it("gereksinim listesi durum çiplerini ve serbest metin satırını gösterir", async () => {
    await oturumAc("analist");
    uygulama("/gereksinimler");
    expect(await screen.findByText("Kampanyalı sepet ve sipariş onayı")).toBeInTheDocument();
    expect(screen.getByText("AC eksik")).toBeInTheDocument();
    // TPD-1: core durumu `done`, akış ipucu 6 (Review + kırma)
    expect(screen.getByText("Case'ler yayınlandı")).toBeInTheDocument();
    expect(screen.getByText("Review + kırma")).toBeInTheDocument();
    // TPD-1 case sayacı: 10 üretildi, 2 reddedildi → süitte 8; 6'sı onaylı/yayında
    expect(screen.getByText("6/8")).toBeInTheDocument();
    // İki serbest metin gereksinimi: req-ft-1 ve şema v3 örneği (req-ft-2).
    expect(screen.getAllByText("Serbest metin")).toHaveLength(2);
  });

  it("serbest metin formu gereksinim oluşturup detaya gider", async () => {
    await oturumAc("analist");
    const u = userEvent.setup();
    uygulama("/gereksinimler");
    await screen.findByText("Kampanyalı sepet ve sipariş onayı");
    await u.click(screen.getByRole("button", { name: "Serbest metin gereksinim" }));
    await u.type(screen.getByLabelText("Başlık"), "Sipariş iptali");
    await u.type(screen.getByLabelText("Açıklama"), "Bayi onaylanmamış siparişi iptal edebilmeli.");
    await u.type(screen.getByLabelText("AC1"), "İptal edilen sipariş geçmişte 'İptal' görünür.");
    await u.click(screen.getByRole("button", { name: "Gereksinimi oluştur" }));
    expect(await screen.findByRole("heading", { level: 1, name: /Sipariş iptali/ })).toBeInTheDocument();
    expect(screen.getByText("Serbest metin gereksinim")).toBeInTheDocument();
  });

  it("TPD-1 detayı: 4 bilinçli uyumsuzluk (+2. tur: kampanya ve kredi limiti kodda) kanıtlı ve kararlı görünür", async () => {
    await oturumAc("analist");
    uygulama("/gereksinimler/req-tpd-1?sekme=tutarlilik");
    // Golden TPD-1 F2 "observed" metni aynen.
    const f2 = KAYNAK.consistency_check["TPD-1"].findings.find((x) => x.id === "F2")!.observed;
    expect(await screen.findByText(f2)).toBeInTheDocument();
    const bulgular = await screen.findAllByRole("article");
    expect(bulgular).toHaveLength(6);
    expect(screen.getAllByText("api/src/demoapp_api/campaign.py:23").length).toBeGreaterThan(0);
    expect(screen.getAllByText("api/src/demoapp_api/pricing.py:97").length).toBeGreaterThan(0);
    expect(screen.getAllByText("SELECT anahtar, deger FROM ayar WHERE anahtar = 'min_siparis_tutari'").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/kanıt doğrulandı/)).toHaveLength(6);
    // Ana yol: kampanya farkı iki turda da doküman ↔ kod (F2 code_defect, AC2 değişmedi).
    expect(screen.getAllByText("Doküman ↔ kod")).toHaveLength(2);
    expect(screen.getByText("Doküman ↔ veri")).toBeInTheDocument();
    expect(screen.getAllByText("Kodda eksik")).toHaveLength(2);
    expect(screen.getByText("İç çelişki")).toBeInTheDocument();
    await sekmeAc("PO teyidi");
    // Jira etiketiyle onay: ham accountId değil, core'un çözdüğü görünen ad (canlı duman 4 T-3).
    const onaylayan = await screen.findByTestId("po-onaylayan");
    expect(onaylayan).toHaveTextContent("Cengizhan Gunaydin");
    expect(onaylayan.textContent).not.toMatch(/712020:/);
  });

  it("serbest metin: PO rolü portalda onaylar", async () => {
    // Önce analist bulguları kapatır
    const { api } = await import("../api/client");
    await oturumAc("analist");
    const bulgular = await api.bulgular("req-ft-1");
    const hash = (id: string) => bulgular.find((b) => b.id === id)!.icerik_hash;
    await api.bulguKarari("fnd-5", { icerik_hash: hash("fnd-5"), karar: "fix_doc" });
    await api.bulguKarari("fnd-6", { icerik_hash: hash("fnd-6"), karar: "accept_difference", gerekce: "ok" });
    await api.duzeltmeleriUygula("req-ft-1"); // Analist (requirement.review)
    await new Promise((r) => setTimeout(r, 20));
    await api.logout();
    await oturumAc("po");
    const u = userEvent.setup();
    uygulama("/gereksinimler/req-ft-1");
    const dugme = await screen.findByRole("button", { name: "PO olarak onayla" });
    await u.click(dugme);
    expect(await screen.findByText("Onaylı")).toBeInTheDocument();
  });

  it("PO onayı: içerik ekranda görüldükten sonra değiştiyse 409 → yeniden yükler, ikinci denemede onaylar", async () => {
    const { mockVerisi } = await import("../api/mock/handlers");
    const g = mockVerisi().gereksinimler.find((x) => x.id === "req-ft-1")!;
    g.durum = "pending_po";
    g.po = { durum: "pending", onaylayan: null, zaman: null, kanal: "portal" };
    await oturumAc("po");
    const u = userEvent.setup();
    uygulama("/gereksinimler/req-ft-1");
    const dugme = await screen.findByRole("button", { name: "PO olarak onayla" });
    // PO ekrana baktıktan sonra açıklama değişti (ör. analist düzeltme yazdı).
    g.aciklama = `${g.aciklama} Ek cümle.`;
    await u.click(dugme);
    expect(await screen.findByRole("alert")).toHaveTextContent("İçerik değişti, yeniden inceleyin.");
    expect(g.durum).toBe("pending_po");
    await sekmeAc("Doküman");
    expect(await screen.findByText(/Ek cümle\./)).toBeInTheDocument();
    await sekmeAc("PO teyidi");
    await u.click(screen.getByRole("button", { name: "PO olarak onayla" }));
    expect(await screen.findByText("Onaylı")).toBeInTheDocument();
    expect(g.durum).toBe("po_approved");
  });

  it("B2: serbest metinde PO soruları teyitle birlikte portalda cevaplar; cevap soruda görünür", async () => {
    const { mockVerisi } = await import("../api/mock/handlers");
    const g = mockVerisi().gereksinimler.find((x) => x.id === "req-ft-1")!;
    g.durum = "pending_po";
    g.po = { durum: "pending", onaylayan: null, zaman: null, kanal: "portal" };
    const ilk = g.on_inceleme!.questions.find((q) => !q.kararla_cozuldu && !q.cevap)!;
    await oturumAc("po");
    const u = userEvent.setup();
    uygulama("/gereksinimler/req-ft-1");
    await sekmeAc("PO teyidi");
    const alan = await screen.findByTestId(`po-cevap-${ilk.id}`);
    await u.type(alan, "Altı öde bir bedava.");
    await u.click(screen.getByRole("button", { name: "PO olarak onayla" }));
    expect(await screen.findByText("Onaylı")).toBeInTheDocument();
    expect(g.po_cevaplari?.map((c) => c.metin)).toEqual([`${ilk.id}: Altı öde bir bedava.`]);
    expect(await screen.findByText("↳ Altı öde bir bedava.")).toBeInTheDocument();
    // Serbest metinde cevap soruyla gösterilir; Jira'ya özgü "PO cevapları" bölümü çıkmaz.
    expect(screen.queryByTestId("po-cevaplari")).toBeNull();
    expect(screen.queryByTestId("po-cevap-alanlari")).toBeNull();
    // Review Ö4: cevaplanmayan soruda Jira ipucu yok (serbest metin).
    expect(screen.queryByText("PO Jira'da yanıtladı (aşağıda)")).toBeNull();
    expect(screen.getAllByText("Ayrı cevap yazılmadı; PO içeriği onayladı.").length).toBeGreaterThan(0);
  });

  it("B2 (mock): PO cevabı sınırları core ile aynı; satır sonu korunur", async () => {
    const { mockVerisi } = await import("../api/mock/handlers");
    const { api } = await import("../api/client");
    const g = mockVerisi().gereksinimler.find((x) => x.id === "req-ft-1")!;
    g.durum = "pending_po";
    g.po = { durum: "pending", onaylayan: null, zaman: null, kanal: "portal" };
    const qid = g.on_inceleme!.questions[0].id;
    await oturumAc("po");
    await expect(api.poOnayla(g, { [qid]: "a\u0007b" })).rejects.toMatchObject({ status: 422 });
    await expect(api.poOnayla(g, { QQQQQQQQQQQ: "a" })).rejects.toMatchObject({ status: 422 });
    await expect(api.poOnayla(g, { [qid]: "x".repeat(4001) })).rejects.toMatchObject({ status: 422 });
    const d = await api.poOnayla(g, { [qid]: "- bir\r\n-  iki" });
    expect(d.on_inceleme?.questions.find((q) => q.id === qid)?.cevap).toBe("- bir\n- iki");
  });

  it("Jira story'sinde PO onay düğmesi yok, Jira etiketi ipucu var (ANALIZ 012 K6)", async () => {
    const { mockVerisi } = await import("../api/mock/handlers");
    const g = mockVerisi().gereksinimler.find((x) => x.id === "req-tpd-1")!;
    g.durum = "pending_po";
    g.po = { durum: "pending", onaylayan: null, zaman: null, kanal: "jira" };
    await oturumAc("po");
    uygulama("/gereksinimler/req-tpd-1");
    expect(await screen.findByTestId("po-onay-ipucu")).toHaveTextContent("tp-po-approved");
    expect(screen.queryByRole("button", { name: "PO olarak onayla" })).toBeNull();
  });

  it("serbest metinde PO onay düğmesi PO olmayan rolde pasif ve gereken rolü söyler", async () => {
    const { mockVerisi } = await import("../api/mock/handlers");
    const g = mockVerisi().gereksinimler.find((x) => x.id === "req-ft-1")!;
    g.durum = "pending_po";
    g.po = { durum: "pending", onaylayan: null, zaman: null, kanal: "portal" };
    await oturumAc("analist");
    uygulama("/gereksinimler/req-ft-1");
    expect((await screen.findAllByText("Bu adım Ürün Sahibi (PO) rolünde: Cengizhan Gunaydin bekleniyor")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "PO olarak onayla" })).toBeNull();
    expect(screen.queryByTestId("po-onay-ipucu")).toBeNull();
  });

  it("script listesi: core durumu + türetilmiş işaret (merge'e hazır / zayıf test)", async () => {
    await oturumAc("muhendis");
    uygulama("/kod");
    // 009: aynı case'in uygulama platformu script'leri de listede; web script'i ilk satır.
    const hazir = (await screen.findAllByRole("link", { name: /7 adet kampanyalı/ }))[0].closest("tr")!;
    expect(within(hazir).getByText("PR açık")).toBeInTheDocument();
    expect(within(hazir).getByText("Merge'e hazır")).toBeInTheDocument();
    const zayif = screen.getByRole("link", { name: /sepet sayacı/ }).closest("tr")!;
    expect(within(zayif).getByText("PR açık")).toBeInTheDocument();
    // Kampanya kırılması sepet sayacını etkilemez: liste olguyu söyler, "AI zayıf test yazdı" demez.
    const isaret = within(zayif).getByText("Kırma etkilemedi");
    expect(isaret).toHaveAttribute("title", expect.stringMatching(/alana uygun kasıtlı kırma .* zayıf test/));
    expect(within(zayif).getByText("Kırma etkilemedi · kabul gerekli")).toBeInTheDocument();
    expect(within(zayif).queryByText(/zayıf test/i)).toBeNull();
  });

  it("merge: PR incelendikten sonra koda commit geldiyse 409 → yeniden yükler, merge olmaz", async () => {
    const { mockVerisi } = await import("../api/mock/handlers");
    await oturumAc("muhendis");
    const u = userEvent.setup();
    uygulama("/kod/scr-2");
    const dugme = await screen.findByRole("button", { name: "Merge et" });
    await waitFor(() => expect(dugme).toBeEnabled());
    mockVerisi().scriptler.find((s) => s.id === "scr-2")!.kod += "\n// sonradan\n";
    await u.click(dugme);
    expect(await screen.findByText("İçerik değişti, yeniden inceleyin.")).toBeInTheDocument();
    expect(mockVerisi().scriptler.find((s) => s.id === "scr-2")!.durum).toBe("pr_open");
    await u.click(screen.getByRole("button", { name: "Merge et" }));
    await waitFor(() => expect(mockVerisi().scriptler.find((s) => s.id === "scr-2")!.durum).toBe("merged"));
  });

  it("kod üretimi detayı canlı agent.step olayını ekler", async () => {
    await oturumAc("muhendis");
    uygulama("/kod/scr-2");
    expect(await screen.findByRole("button", { name: "Merge et" })).toBeEnabled();
    await sekmeAc("Kırarak doğrula");
    expect(screen.getByText("Test hata yakalıyor ✓")).toBeInTheDocument();
    await sekmeAc("Ajan adımları");
    expect(screen.getAllByRole("img", { name: /ekran görüntüsü/ })).toHaveLength(1);
    // Olay yolu abonelikten önce yayınlanan olayı kaçırır: önce bağlantının kurulmasını bekle.
    expect(await screen.findByText("Olaylar: örnek veri")).toBeInTheDocument();
    await act(async () => {
      mockOlayYayinla({
        type: "agent.step",
        id: "scr-2",
        data: { sira: 9, step_id: "S4", arac: "browser_snapshot", aciklama: "Canlı yeni adım", po: null, method: null, args: [], verified: true, ekran_goruntusu_url: null, zaman: "2026-10-30T12:00:00Z" },
      });
    });
    expect(await screen.findByText("Canlı yeni adım")).toBeInTheDocument();
  });

  it("triage: sınıf, sinyaller ve locator onarım önerisi", async () => {
    await oturumAc("muhendis");
    const u = userEvent.setup();
    uygulama("/hatalar/fail-2");
    expect(await screen.findByText("Test bakımı")).toBeInTheDocument();
    await sekmeAc("Sinyaller");
    expect(await screen.findByText("getByTestId('add-to-cart') 0 eleman döndürdü")).toBeInTheDocument();
    await sekmeAc("Onarım");
    expect(await screen.findByText('"cart-add"')).toBeInTheDocument();
    expect(screen.queryByText(/%\s*\d|güven(:|i\s*%)/i)).toBeNull();
    await u.click(screen.getByRole("button", { name: "Onarım PR'ı aç" }));
    expect(await screen.findByText("PR açık")).toBeInTheDocument();
  });

  it("bug taslağı: mükerrer adayıyla bağlanır", async () => {
    await oturumAc("testci");
    const u = userEvent.setup();
    uygulama("/bug-taslaklari/bug-1?sekme=mukerrer");
    expect(await screen.findByText("TPD-5")).toBeInTheDocument();
    expect(screen.getByLabelText("Jira anahtarı")).toHaveValue("TPD-5");
    // Artifact sunucusu yok: kanıtlar tıklanamaz metin (ölü bağlantı yok)
    await sekmeAc("Kanıt");
    expect(screen.getByText("Playwright trace (run-107)").closest("a")).toBeNull();
    await u.click(screen.getByRole("button", { name: "Mevcut kayda bağla" }));
    expect(await screen.findByText("Bağlandı: TPD-5")).toBeInTheDocument();
  });

  it("bug taslağı: değişen taslakta 409 → yeniden yükler; reddedilen taslak Jira'ya yazılmaz", async () => {
    const { mockVerisi } = await import("../api/mock/handlers");
    await oturumAc("testci");
    const u = userEvent.setup();
    uygulama("/bug-taslaklari/bug-1");
    const dugme = await screen.findByRole("button", { name: "Taslağı reddet" });
    // Ret gerekçesi zorunlu (core 422): yazılmadan düğme kapalı (EylemCubugu: aria-disabled, nedeni okunur).
    expect(dugme).toHaveAttribute("aria-disabled", "true");
    await u.type(screen.getByLabelText("Ret gerekçesi"), "Kasıtlı kırma koşusu; ürün hatası değil");
    await waitFor(() => expect(dugme).toBeEnabled());
    mockVerisi().bugTaslaklari.find((b) => b.id === "bug-1")!.icerik.actual = "Triage yeniden çalıştı: indirim 5,00 TL";
    await u.click(dugme);
    expect(await screen.findByRole("alert")).toHaveTextContent("İçerik değişti, yeniden inceleyin.");
    expect(await screen.findByDisplayValue("Triage yeniden çalıştı: indirim 5,00 TL")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Taslağı reddet" }));
    expect(await screen.findByText("Taslak reddedildi")).toBeInTheDocument();
    expect(screen.getByText(/Gerekçe: Kasıtlı kırma koşusu/)).toBeInTheDocument();
    expect(mockVerisi().bugTaslaklari.find((b) => b.id === "bug-1")!).toMatchObject({ durum: "dismissed", jira_key: null });
  });

  it("Kontrol Kulesi: kabul oranı, flaky, karne, erişilebilirlik", async () => {
    await oturumAc("sunucu");
    uygulama("/kontrol-kulesi");
    expect(await screen.findByRole("meter", { name: "Case kabul oranı" })).toBeInTheDocument();
    // IA-19: bölüm sekmeleri (Özet · Hatalar · Kalite · Hız ve maliyet); varsayılan Özet.
    expect(screen.getByRole("tab", { name: /^Özet/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { name: /Karne/ })).toBeInTheDocument();
    await sekmeAc("Hatalar");
    expect(screen.getByRole("heading", { name: "Flaky testler" })).toBeInTheDocument();
    await sekmeAc("Kalite");
    expect(screen.getByRole("heading", { name: "Erişilebilirlik" })).toBeInTheDocument();
    // POST /demo/break-locator ve /demo/reset core'da yok (Faz 4/5): sahnede 404 vermesin diye çizilmez.
    expect(screen.queryByRole("button", { name: "Demoyu sıfırla" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Buton kimliğini değiştir" })).toBeNull();
  });

  it("denetim: zincir doğrulama sonucu (Denetçi); diğer roller yalnız kendi olaylarını, doğrulamasız görür", async () => {
    await oturumAc("denetci");
    const { unmount } = uygulama("/denetim");
    expect(await screen.findByText("✓ Zincir doğrulandı")).toBeInTheDocument();
    unmount();
    await oturumAc("analist");
    uygulama("/denetim");
    expect(await screen.findByText(/Yalnız sizin olaylarınız gösterilir/)).toBeInTheDocument();
    expect(screen.queryByText("✓ Zincir doğrulandı")).toBeNull();
    expect(screen.queryByRole("button", { name: "Zinciri yeniden doğrula" })).toBeNull();
  });

  it("koşu detayı test sonuçlarını ve triage bağlantısını gösterir", async () => {
    await oturumAc("analist");
    uygulama("/kosular/run-107");
    expect(await screen.findByText(/Gerçekleşen: "0"/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Triage sonucu" })).toHaveAttribute("href", "/hatalar/fail-1");
    // Başarısızlıklar kartı: sınıf çipi + triage bağlantısı.
    const liste = screen.getByRole("list", { name: "Triage kayıtları" });
    expect(liste).toHaveTextContent("Ürün hatası · assertion");
    expect(within(liste).getByRole("link", { name: "Triage sonucunu aç" })).toHaveAttribute("href", "/hatalar/fail-1");
    await waitFor(() => expect(screen.getByText(/bilerek bozuldu \(kasıtlı kırma\)/)).toBeInTheDocument());
  });

  it("örnek veride koşu detayı ayrıntısı dolu: denemeler, adım ağacı, ekran görüntüsü eki, CI adımları; Sauce çipi run-108'de", async () => {
    await oturumAc("analist");
    const u = userEvent.setup();
    uygulama("/kosular/run-107?sekme=ci");
    const ci = await screen.findByRole("region", { name: "CI adımları" });
    expect(within(ci).getByRole("list", { name: "Yerel CI adımları" })).toHaveTextContent("1 test başarısız (TPD-1 C2)");
    await sekmeAc("Test sonuçları");
    const tablo = await screen.findByRole("region", { name: "Test sonuçları tablosu" });
    await u.click(within(tablo).getAllByRole("button")[0]);
    const ayrinti = screen.getByRole("region", { name: /^Test ayrıntısı: TPD-1 C2 · / });
    expect(within(ayrinti).getByText("Deneme 1")).toBeInTheDocument();
    expect(within(ayrinti).getByText("Deneme 2")).toBeInTheDocument();
    expect(within(ayrinti).getByRole("region", { name: "Adımlar (deneme 2)" }).querySelectorAll("[data-hatali='1']").length).toBeGreaterThan(0);
    expect(within(ayrinti).getByRole("img", { name: "Ekran görüntüsü: screenshot" }).getAttribute("src")).toMatch(/^data:image\/png;base64,/);
    expect(within(ayrinti).getByText("trace (dosya sunulmuyor)")).toBeInTheDocument();
    cleanup();
    uygulama("/kosular/run-108");
    // DZ-08: uzun Sauce nedeni özet kartının altında uyarı kutusunda.
    expect(await screen.findByTestId("sauce-uyarisi")).toHaveTextContent(/Sauce koşmadı.*oturum sınırı dolu/);
  });

  it("bilinmeyen sayfa", async () => {
    await oturumAc("analist");
    uygulama("/yok-boyle-bir-sayfa");
    // axe page-has-heading-one: 404 sayfası da birinci düzey başlık taşır.
    expect(await screen.findByRole("heading", { level: 1, name: "Sayfa bulunamadı" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ana sayfaya dön" })).toHaveAttribute("href", "/");
  });
});
