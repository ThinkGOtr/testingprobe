import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readFileSync } from "node:fs";

const EKRAN_DIZINI = "e2e/ekranlar";
const ACIK_EKRAN_DIZINI = `${EKRAN_DIZINI}/acik`;
mkdirSync(ACIK_EKRAN_DIZINI, { recursive: true });

/** Web fontları yüklenene dek bekler: boyut/taşma ölçümleri ve ekran görüntüleri yedek fontla alınmasın. */
async function fontlariBekle(page: Page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
}

async function girisYap(page: Page, kullanici: string) {
  await page.goto("/giris");
  await fontlariBekle(page);
  await page.getByLabel("Kullanıcı adı").fill(kullanici);
  await page.getByLabel("Parola").fill("Demo123!");
  await page.getByRole("button", { name: "Giriş yap" }).click();
  await expect(page.getByRole("navigation", { name: "Ana menü" })).toBeVisible();
  await fontlariBekle(page);
}

/**
 * Tam sayfa görüntüsü sayfa tepesinden: sayfa kaydırılmışken (ör. tıklanan düğme görünüme kaydırıldı)
 * Chromium tam sayfa yakalamada yapışkan üst çubuk ve yan menüyü o kaydırma konumunda çizer; görüntüde
 * sayfanın ortasında ikinci bir başlık varmış gibi görünür (yerleşim hatası değil, viewport'ta tektir).
 */
async function tamSayfaUstten(page: Page, path: string) {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path, fullPage: true });
}

/** Akış göstergesinde kutuları üst üste binen adım adı çiftleri (1 px tolerans). */
async function akisAdCakismalari(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const kutular = [...document.querySelectorAll(".akis-ad")].map((e) => ({ m: e.textContent, r: e.getBoundingClientRect() }));
    const sonuc: string[] = [];
    for (let i = 0; i < kutular.length; i++)
      for (let j = i + 1; j < kutular.length; j++) {
        const a = kutular[i].r;
        const b = kutular[j].r;
        if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) sonuc.push(`${kutular[i].m} ↔ ${kutular[j].m}`);
      }
    return sonuc;
  });
}

function konsolHatalariniTopla(page: Page): string[] {
  const hatalar: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") hatalar.push(m.text());
  });
  page.on("pageerror", (e) => hatalar.push(String(e)));
  return hatalar;
}

/** `rol`: ekran yalnız o role açıksa (ANALIZ 012 §4.2) gezinti o hesapla yapılır; yoksa analist. */
const ROTALAR: { yol: string; ad: string; baslik: RegExp; rol?: string }[] = [
  { yol: "/gereksinimler", ad: "01-gereksinimler", baslik: /^Gereksinimler$/ },
  { yol: "/gereksinimler/req-tpd-1", ad: "02-gereksinim-tpd1", baslik: /Kampanyalı sepet/ },
  { yol: "/gereksinimler/req-ft-1", ad: "03-gereksinim-serbest-metin", baslik: /Sepetten ürün çıkarma/ },
  { yol: "/gereksinimler/req-tpd-3", ad: "04-gereksinim-tpd3-injection", baslik: /Ürün arama/ },
  { yol: "/gereksinimler/req-tpd-1/caseler", ad: "05-case-review", baslik: /^TPD-1 Case review$/ },
  { yol: "/gereksinimler/req-tpd-1/yayin", ad: "06-yayin-onizleme", baslik: /^Yayın önizleme$/, rol: "testci" },
  { yol: "/caseler", ad: "06b-test-caseleri", baslik: /^Test case'leri$/ },
  { yol: "/kod", ad: "07-kod-uretimi", baslik: /^Kod üretimi$/ },
  { yol: "/kod/scr-2", ad: "08-script-detay", baslik: /7 adet kampanyalı/ },
  { yol: "/kod/scr-3", ad: "08b-script-defect-adayi", baslik: /6 adet kampanyalı/ },
  // 011 üretim dili: web + Java PR'ı ve doğrulanmamış Python kaynağı.
  { yol: "/kod/scr-java", ad: "08c-script-web-java", baslik: /Kampanyalı siparişte minimum sipariş tutarı şartı aranmaz/ },
  { yol: "/kod/scr-py", ad: "08d-script-dogrulanmamis", baslik: /Onaylanan siparişin numarası gösterilir/ },
  { yol: "/kosular", ad: "09-kosular", baslik: /^Koşular$/ },
  { yol: "/kosular/run-107", ad: "10-kosu-detay", baslik: /run-107/ },
  { yol: "/hatalar/fail-2", ad: "11-triage-locator", baslik: /^TPD-1 C1 · / },
  { yol: "/hatalar/fail-1", ad: "12-triage-defect", baslik: /^TPD-1 C2 · / },
  { yol: "/bug-taslaklari", ad: "13-bug-taslaklari", baslik: /^Bug taslakları$/ },
  { yol: "/bug-taslaklari/bug-1", ad: "14-bug-taslak-detay", baslik: /7 adet Portakal Gazozu/ },
  { yol: "/kontrol-kulesi", ad: "15-kontrol-kulesi", baslik: /^Kontrol Kulesi$/ },
  { yol: "/denetim", ad: "16-denetim", baslik: /^Denetim kaydı$/ },
  { yol: "/hatalar/fail-4", ad: "40-triage-c3-defect", baslik: /^TPD-1 C3 · / },
  { yol: "/hatalar/fail-3", ad: "41-triage-ortam", baslik: /^TPD-1 C1 · / },
  { yol: "/bug-taslaklari/bug-4", ad: "42-bug-c3-taslak", baslik: /6 adet Portakal Gazozu/ },
  { yol: "/bug-taslaklari/bug-3", ad: "43-bug-f2-tutarlilik", baslik: /TPD-1 AC2/ },
  { yol: "/kosular/run-109", ad: "44-kosu-ortam-hatasi", baslik: /run-109/ },
  { yol: "/yol-haritasi", ad: "52-yol-haritasi", baslik: /^Demo yol haritası$/, rol: "sunucu" },
  // 012 Ş7: karar tabloları ve ilişkiler.
  { yol: "/gereksinimler/req-tpd-1/karar-tablolari", ad: "70-karar-tablolari", baslik: /^Karar tabloları$/ },
];

test("giriş ekranı", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  await page.goto("/gereksinimler");
  await expect(page).toHaveURL(/\/giris$/);
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/00-giris.png`, fullPage: true });
  expect(hatalar).toEqual([]);
});

test("tüm rotalar gezilir (ekran görüntüleri; rol kısıtlı ekranlar yetkili hesapla)", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  await girisYap(page, "analist");
  await expect(page.getByText("ÖRNEK VERİ", { exact: true })).toBeVisible();
  // Örnek veri derlemesinde her ekranın üstünde tam genişlik "gerçek değil" bandı.
  await expect(page.getByTestId("ornek-veri-bandi")).toContainText("ÖRNEK VERİ — gerçek değil");
  let aktif = "analist";
  for (const r of [...ROTALAR].sort((a, b) => (a.rol ?? "").localeCompare(b.rol ?? ""))) {
    const rol = r.rol ?? "analist";
    if (rol !== aktif) {
      await page.getByRole("button", { name: "Çıkış" }).click();
      await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible(); // çıkış bitmeden yeni giriş eski oturumda kalıyordu
      await girisYap(page, rol);
      aktif = rol;
    }
    await page.goto(r.yol);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(r.baslik);
    await expect(page.getByRole("status").filter({ hasText: "Yükleniyor" })).toHaveCount(0);
    await page.screenshot({ path: `${EKRAN_DIZINI}/${r.ad}.png`, fullPage: true });
  }
  expect(hatalar).toEqual([]);
});

test("insan kapıları uçtan uca: bulgu kararı → düzeltme → PO teyidi", async ({ page }) => {
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-ft-1");
  const bulgular = page.getByRole("article");
  // Serbest metin golden'ı (SERBEST): 3 engelleyici bulgu, REPLAY etiketli; tur sayacı görünür.
  await expect(bulgular).toHaveCount(3);
  await expect(page.getByText("REPLAY", { exact: true }).first()).toBeVisible();
  await expect(page.getByTestId("bulgu-sayaclari")).toContainText("Kontrol turu 1/3");

  const ilk = bulgular.nth(0);
  await ilk.getByLabel("Dokümanı düzelt").check();
  await expect(ilk.getByLabel("Önerilen değişiklik farkı").locator("ins")).toContainText("6");
  await ilk.getByRole("button", { name: "Kararı kaydet" }).click();
  await expect(ilk.getByText("Uygulanmayı bekliyor")).toBeVisible();

  const ikinci = bulgular.nth(1);
  await ikinci.getByLabel("Dokümanı düzelt").check();
  await ikinci.getByRole("button", { name: "Kararı kaydet" }).click();
  await expect(ikinci.getByText("Uygulanmayı bekliyor")).toBeVisible();

  const ucuncu = bulgular.nth(2);
  await ucuncu.getByLabel("Bilinçli fark").check();
  await ucuncu.getByRole("button", { name: "Kararı kaydet" }).click();
  await expect(ucuncu.getByRole("alert")).toContainText("gerekçe zorunludur");
  await ucuncu.getByLabel(/Gerekçe/).fill("Aynı AC3 düzeltmesi bir önceki bulguda kabul edildi");
  await ucuncu.getByRole("button", { name: "Kararı kaydet" }).click();
  await expect(ucuncu.getByText("Aynı AC3 düzeltmesi bir önceki bulguda kabul edildi")).toBeVisible();

  await expect(page.getByRole("button", { name: /Düzeltmeleri uygula \(2\) · tur 1\/3/ })).toBeEnabled();
  await page.screenshot({ path: `${EKRAN_DIZINI}/19-akis-kararlar-tur-sayaci.png`, fullPage: true });
  await page.getByRole("button", { name: /Düzeltmeleri uygula/ }).click();
  await expect(page.locator(".sayfa-basligi").getByText("PO teyidi bekliyor")).toBeVisible();
  // Serbest metinde Jira yok: düzeltme dokümana uygulanır; akışın 1. adımı "Serbest metin".
  await expect(page.getByText("Dokümana uygulandı").first()).toBeVisible();
  await expect(page.getByText("Jira'ya yazıldı")).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: /14 adımlı akış/ }).getByText("Serbest metin")).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/20-akis-po-bekliyor.png`, fullPage: true });

  // Serbest metin gereksinimde PO teyidi portalda (requirement.po_approve_free_text; Jira story'de etiketle).
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();
  await girisYap(page, "po");
  // YD-05: üst çubukta görünen ad (kullanıcı adı ipucunda).
  await expect(page.locator(".kullanici-ad")).toHaveAttribute("title", /\(po\)$/);
  await page.goto("/gereksinimler/req-ft-1");
  await page.getByRole("button", { name: "PO olarak onayla" }).click();
  await expect(page.locator(".sayfa-basligi").getByText("PO onaylı")).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/21-akis-po-onayli.png`, fullPage: true });
});

test("Demo-A: Test Uzmanı taslağa alır ve kabul eder, Analist onaylar; yayın (kısmi sonuç, jira-sim), Claude Code token'ı", async ({ page }) => {
  await girisYap(page, "testci");
  await page.goto("/gereksinimler/req-tpd-1/caseler");
  const kart = (etiket: string) => page.getByRole("article").filter({ has: page.locator(".cip", { hasText: new RegExp(`^${etiket}$`) }) }).first();
  const red = kart("Reddedildi");
  // Golden C10 (C2 tekrarı) de reddedilmiş olarak gelir: biri taslağa alınınca 1 ret kalır.
  await red.getByRole("button", { name: "Taslağa al" }).click();
  await expect(page.getByRole("button", { name: "Reddedilen (1)" })).toBeVisible();
  // Taslağa alınan case'e yeniden karar verilir (ölçüm görüntülemeden yeniden başlar).
  const taslak = page.getByRole("article").filter({ hasText: "taslağa alındı (önceki karar: ret)" });
  await expect(taslak.getByRole("button", { name: "Kabul et" })).toBeEnabled();
  await taslak.getByRole("button", { name: "Kabul et" }).click();
  await expect(page.getByRole("button", { name: "Onaya hazır (1)" })).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/26-case-taslaga-al.png`, fullPage: true });

  // Analist son onayı verir (ANALIZ 012 §5).
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible(); // çıkış bitmeden yeni giriş eski oturumda kalıyordu
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1/caseler");
  const hazir = kart("Onaya hazır");
  await expect(hazir.getByRole("button", { name: "Onayla" })).toBeEnabled();
  await hazir.getByRole("button", { name: "Onayla" }).click();
  await expect(page.getByRole("button", { name: "Onaya hazır (0)" })).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/26b-case-analist-onayi.png`, fullPage: true });

  // Yayın Test Uzmanında.
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible(); // çıkış bitmeden yeni giriş eski oturumda kalıyordu
  await girisYap(page, "testci");

  await page.goto("/gereksinimler/req-tpd-1/yayin");
  await expect(page.getByTestId("yayin-hedefi")).toContainText("Jira (Test issue) · proje TPD");
  await expect(page.getByRole("link", { name: /TPD-9/ })).toHaveAttribute("href", "http://127.0.0.1:8090/browse/TPD-9");
  await page.getByRole("button", { name: /Seçilenleri yayınla/ }).click();
  await expect(page.getByTestId("yayin-ozeti")).toContainText("oluşturuldu");
  await expect(page.getByTestId("yayin-ozeti").locator("..").getByRole("link").first()).toHaveAttribute("href", /^http:\/\/127\.0\.0\.1:8090\/browse\/TPD-\d+$/);
  await page.screenshot({ path: `${EKRAN_DIZINI}/27-yayin-sonucu.png`, fullPage: true });
});

test("case kararları durum makinesine uyar: reddedilen kabul edilemez, onaylı reddedilemez", async ({ page }) => {
  await girisYap(page, "testci");
  await page.goto("/gereksinimler/req-tpd-1/caseler");
  const kart = (etiket: string) => page.getByRole("article").filter({ has: page.locator(".cip", { hasText: new RegExp(`^${etiket}$`) }) }).first();
  const red = kart("Reddedildi");
  await expect(red).toBeVisible();
  // Karar verilmiş case'te karar düğmeleri hiç gösterilmez (pasif düğme yerine kilit notu + "Taslağa al").
  await expect(red.getByTestId("case-karar-kilit")).toBeVisible();
  for (const ad of ["Kabul et", "Düzelterek kabul", "Reddet"]) await expect(red.getByRole("button", { name: ad })).toHaveCount(0);
  // Karar değiştirmenin tek yolu taslağa almaktır (yeniden review).
  await expect(red.getByRole("button", { name: "Taslağa al" })).toBeEnabled();
  const onayli = kart("Onaylı");
  await expect(onayli.getByTestId("case-karar-kilit")).toBeVisible();
  for (const ad of ["Kabul et", "Düzelterek kabul", "Reddet"]) await expect(onayli.getByRole("button", { name: ad })).toHaveCount(0);
  // Taslak case'te Test Uzmanı kararları açık ve çalışır.
  const taslak = kart("Karar bekliyor");
  await expect(taslak.getByRole("button", { name: "Kabul et" })).toBeEnabled();
  await page.screenshot({ path: `${EKRAN_DIZINI}/24-case-karar-kilidi.png`, fullPage: true });
});

test("Case review: ana sekme şeridi ≥641 px'te yapışık; case süzgeci sekme panelinde akışta (iki yapışkan üst üste binmez)", async ({ page }) => {
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1/caseler");
  const serit = page.locator(".ds-sekme-serit-yapiskan");
  await expect(serit).toHaveCSS("position", "sticky");
  await expect(serit).toHaveCSS("top", "56px");
  const suzgec = page.getByRole("group", { name: "Case filtresi" });
  await expect(suzgec).toBeVisible();
  await expect(page.getByRole("article").first()).toBeVisible();
  await expect
    .poll(async () => {
      await page.evaluate(() => window.scrollTo(0, 1500));
      return Math.round((await serit.boundingBox())!.y);
    })
    .toBe(56);
  // Süzgeç yapışmaz: kaydırınca şeridin altında kalmaz, yukarı kayar.
  expect((await suzgec.boundingBox())!.y).toBeLessThan(56);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(serit).toHaveCSS("position", "static");
});

test("TPD-3: seed metni, golden soruları ve golden uyarı bulgusu görünür ('Bulgu yok' değil)", async ({ page }) => {
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-3?sekme=dokuman");
  await expect(page.getByText("Bayi katalogda ürün adının bir bölümünü yazdığında yalnızca eşleşen ürünler listelenir.").first()).toBeVisible();
  await page.getByRole("tab", { name: /^PO teyidi/ }).click();
  await expect(page.getByText(/Aramanın başlaması için en az kaç karakter girilmeli/)).toBeVisible();
  await page.getByRole("tab", { name: /^Tutarlılık/ }).click();
  await expect(page.getByText("api/src/demoapp_api/main.py:331")).toBeVisible();
  await expect(page.getByText("Bulgu yok: doküman kod ve veriyle tutarlı.")).toHaveCount(0);
  await page.screenshot({ path: `${EKRAN_DIZINI}/25-tpd3-golden.png`, fullPage: true });
});

test("mühendis: kod üretimi canlı adımlar ve kırarak doğrulama", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  await girisYap(page, "muhendis");
  // Rol bazlı açılış (IA-01): mühendis → İşlerim (core `/work-queue` yoksa eski açılış Kod üretimi).
  await expect(page).toHaveURL(/\/(islerim|kod)$/);
  if (!/\/kod$/.test(page.url())) await page.goto("/kod");
  await expect(page).toHaveURL(/\/kod$/);
  await page.getByRole("checkbox", { name: /Kampanyasız siparişte minimum tutarın altında/ }).check();
  await page.getByRole("button", { name: /Seçilenler için kod üret/ }).click();
  await page.getByRole("link", { name: /Kampanyasız siparişte minimum tutarın altında/ }).first().click();
  await expect(page.getByText("Ajan çalışıyor…")).toBeVisible();
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `${EKRAN_DIZINI}/22-kod-uretimi-canli.png`, fullPage: true });
  // Golden'lı case: adımlar doğrulanır, eşleme + şablon, yerel kontrol yeşil → PR (LocalForge, local-ci).
  // Detay sekmeli (DS-1): üretim sürerken "Ajan adımları", PR açılınca sıradaki adımın sekmesi (kırarak doğrula).
  await expect(page.getByTestId("ozet-karti")).toContainText("PR #", { timeout: 20_000 });
  await page.getByRole("tab", { name: /^Ajan adımları/ }).click();
  await expect(page.getByRole("region", { name: "Eşlenen adımlar tablosu" })).toContainText('CartPage.expectMinOrderWarning("Minimum sipariş tutarı 750,00 TL")');
  await page.getByRole("tab", { name: /^Pull request/ }).click();
  // IA-14: hepsi yeşilse tek satır özet; liste açılır ayrıntıda.
  await page.getByTestId("check-ozeti").first().locator("summary").click();
  await expect(page.getByRole("list", { name: "PR check'leri" })).toContainText("local-ci");
  // Kırma yapılmadı: kapı değil, açık kabul isteyen uyarı (TEKNIK-TASARIM §2 adım 6).
  await expect(page.getByTestId("merge-kapisi")).toContainText("açık ✓");
  await expect(page.getByTestId("merge-uyarilari")).toContainText("Kırarak doğrulama yapılmadı");
  await expect(page.getByRole("button", { name: "Merge et" })).toBeDisabled();
  await page.getByRole("checkbox", { name: /kırarak doğrulama kanıtı olmadan merge et/ }).check();
  await expect(page.getByRole("button", { name: "Merge et" })).toBeEnabled();
  await page.getByRole("checkbox", { name: /kırarak doğrulama kanıtı olmadan merge et/ }).uncheck();
  await page.screenshot({ path: `${EKRAN_DIZINI}/24-kod-pr-acik.png`, fullPage: true });

  // Defect adayı: assertion kırmızı, PR yok, insana düştü.
  await page.goto("/kod/scr-3");
  await expect(page.getByTestId("yerel-sinif")).toContainText("Defect adayı");
  await page.getByRole("tab", { name: /^Pull request/ }).click();
  await expect(page.getByText("PR açılmadı: defect adayı insana düştü.")).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/25-kod-defect-adayi.png`, fullPage: true });

  await page.goto("/kod/scr-2?sekme=kirarak-dogrula");
  await page.getByRole("button", { name: "Yeniden doğrula" }).click();
  await expect(page.getByText("Koşuyor").first()).toBeVisible();
  await expect(page.getByText("Test hata yakalıyor ✓")).toBeVisible({ timeout: 20_000 });
  await page.getByRole("tab", { name: /^Pull request/ }).click();
  await expect(page.getByTestId("merge-kapisi")).toContainText("açık ✓");
  await page.getByRole("button", { name: "Merge et" }).click();
  await expect(page.getByText("Birleşti")).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/23-kirarak-dogrula-merge.png`, fullPage: true });
  expect(hatalar).toEqual([]);
});

test("Sistem Yöneticisi (sunucu): açılış Demo yol haritası; Kontrol Kulesi (KPI kaynağı), koşu süzgeci; deploy tetiği Otomasyon Mühendisinde", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  await girisYap(page, "sunucu");
  await expect(page).toHaveURL(/\/yol-haritasi$/);
  await expect(page.getByRole("list", { name: "14 adımlı demo akışı" }).getByRole("listitem")).toHaveCount(14);
  await page.goto("/kontrol-kulesi");
  await expect(page.getByRole("img", { name: /^Kaynak: run tablosu|^Kaynak: test_result/ }).first()).toBeVisible();
  await page.getByRole("img", { name: /^Kaynak: test_result \(JUnit XML\)/ }).first().focus();
  // IA-12 (27bbde3b): baz değer uyarısı kullanıcı dilinde ("ölçülmüş baz yok" → "ölçülmüş manuel baz değer yok").
  await expect(page.getByText(/ölçülmüş manuel baz değer yok/).first()).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/26-kontrol-kulesi-kaynak.png`, fullPage: true });
  await page.goto("/kosular");
  await page.getByRole("combobox", { name: "Tetik" }).selectOption("break_verify");
  await expect(page).toHaveURL(/tetik=break_verify/);
  // CI tetikleri Otomasyon Mühendisindedir (ANALIZ 012 §6); Sistem Yöneticisi düğme görmez.
  await expect(page.getByRole("button", { name: "Deploy sonrası testleri koş" })).toHaveCount(0);
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible(); // çıkış bitmeden yeni giriş eski oturumda kalıyordu
  await girisYap(page, "muhendis");
  await page.goto("/kosular");
  await page.getByRole("button", { name: "Deploy sonrası testleri koş" }).click();
  await expect(page.getByText(/Deploy koşusu sıraya alındı/).first()).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/27-kosular-suzgec.png`, fullPage: true });
  await page.goto("/kosular/run-108?sekme=raporlar");
  await expect(page.getByRole("region", { name: "Raporlar ve bağlantılar" })).toContainText("Playwright HTML raporu");
  await page.screenshot({ path: `${EKRAN_DIZINI}/28-kosu-yerel-kontrol.png`, fullPage: true });
  expect(hatalar).toEqual([]);
});

test("sunucu: Kontrol Kulesi'nde ekilmiş hata koşusu başlatır (web); ilerleme, hata × platform tablosu ve kaçan hatalar (012)", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  await girisYap(page, "sunucu");
  await page.goto("/kontrol-kulesi");
  // KPI şeridi: iki kalite karosu ve kaynak ipuçları.
  // u2 N1: örnek veriden hesaplanır (başlangıçta yalnız T1 onaylı: 3/3).
  await expect(page.getByTestId("beklenti-dogrulugu")).toHaveText("%100");
  // K12 + u2 N4: ana oran üretilmiş (AI) testlerle — C2 testi 3 kampanya hatasını yakalar; C3 temelde kırmızı (hariç).
  await expect(page.getByTestId("hata-yakalama")).toHaveText("%35");
  await expect(page.getByRole("img", { name: /^Kaynak: Son tamamlanan tam katalog ekilmiş hata koşusu/ })).toBeVisible();
  // IA-19: ekilmiş hata koşusu bir eylemdir; Kule'den Demo kontrolleri'ne gidilir (uygulama içi, örnek veri korunur).
  await page.getByRole("link", { name: "Demo kontrolleri →" }).click();
  await expect(page).toHaveURL(/\/demo$/);
  const kart = page.getByRole("region", { name: "Ekilmiş hata koşusu" });
  // Örnek verideki bitmiş koşu (web + android): web demo uygulamada ölçülen gerçek matris (el yazısı suite
  // 8/9, yalnız kampanya_tek_bedava kaçar — K9); geçersiz adım orana girmez; kaçan hatalar ayrı listede.
  await expect(kart.getByTestId("hk-oran-web")).toHaveText("%89 (8/9)");
  await expect(kart.getByTestId("hk-oran-android")).toContainText("%88 (7/8)");
  await expect(kart.getByTestId("hk-oran-android")).toContainText("1 geçersiz (orana girmez)");
  await expect(kart.getByTestId("hk-hucre-android-min_siparis_1000")).toContainText("Neden: Cihaz/Appium erişilemiyor");
  await expect(kart.locator(".hk-kacan-liste > li")).toHaveCount(1);
  await expect(kart.getByTestId("hk-ai-kacanlar")).toContainText("AI testlerinin kaçırdıkları (6)");
  await tamSayfaUstten(page, `${EKRAN_DIZINI}/60-kule-ekilmis-hata.png`);

  // Yalnız iki hatayla web koşusu (web işaretli gelir; uygulama platformları işaretsiz).
  await expect(kart.getByRole("checkbox", { name: "Web" })).toBeChecked();
  await expect(kart.getByRole("checkbox", { name: "Android" })).not.toBeChecked();
  for (const ad of [
    "Kampanya indirimi iki kez düşülüyor",
    "Minimum sipariş sınırı dahil değil",
    "Kampanyalı sepet minimumdan muaf değil",
    "Minimum sipariş tutarı 500",
    "Minimum sipariş tutarı 1000",
    "P-004 fiyatı 31",
    "Kampanyalı ürün P-002",
  ]) {
    await kart.getByRole("checkbox", { name: ad }).uncheck();
  }
  await expect(kart.getByTestId("hk-tahmin")).toContainText("2 hata + 2 çerçeve koşusu (temel, kapanış) = 4 koşu / platform");
  await kart.getByRole("button", { name: "Koşuyu başlat" }).click();
  await expect(kart.getByTestId("hk-ilerleme")).toBeVisible();
  await expect(kart.getByTestId("hk-sayac")).toContainText("/ 4");
  await expect(kart.getByRole("button", { name: "Koşuyu başlat" })).toBeDisabled();
  await tamSayfaUstten(page, `${EKRAN_DIZINI}/61-kule-ekilmis-hata-ilerleme.png`);
  // Koşu biter: ilerleme kapanır, tablo yeni koşuyu gösterir.
  await expect(kart.getByTestId("hk-ilerleme")).toHaveCount(0, { timeout: 30_000 });
  await expect(kart.getByTestId("hk-sonuc")).toHaveAttribute("data-kosu", "hk-2");
  await expect(kart.getByRole("region", { name: "Ekilmiş hata sonuç tablosu" }).getByRole("columnheader")).toHaveText(["Hata", "Web"]);
  await expect(kart.getByTestId("hk-temel-web")).toContainText("✓ yeşil");
  await expect(kart.getByTestId("hk-hucre-web-kampanya_bedava_yok")).toContainText("✓ yakalandı");
  await expect(kart.getByTestId("hk-hucre-web-kampanya_tek_bedava")).toContainText("✗ kaçtı");
  await expect(kart.getByTestId("hk-kapanis-web")).toContainText("✓ yeşil");
  await expect(kart.getByTestId("hk-oran-web")).toHaveText("%50 (1/2)");
  await expect(kart.getByTestId("hk-kacan-kampanya_tek_bedava")).toContainText("Kampanyada en çok 1 bedava · Web");
  // Geçmişte iki koşu.
  await expect(kart.getByTestId("hk-gecmis").getByRole("row")).toHaveCount(3);
  await tamSayfaUstten(page, `${EKRAN_DIZINI}/62-kule-ekilmis-hata-sonuc.png`);
  // Hücre kendi koşusuna bağlanır.
  await kart.getByTestId("hk-hucre-web-kampanya_bedava_yok").getByRole("link").click();
  await expect(page).toHaveURL(/\/kosular\/hk-2-r2$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Kırarak doğrula koşusu");
  await expect(page.getByText(/Ekilmiş hata koşusu: uygulama bu koşuda bilerek bozuldu/)).toBeVisible();
  // Kule ölçüsüne yalnız tam katalog koşusu girer (kısmi seçim girmez).
  await page.getByRole("navigation", { name: "Ana menü" }).getByRole("link", { name: /Kontrol Kulesi/ }).click();
  await expect(page.getByTestId("hata-yakalama")).toHaveText("%35");
  expect(hatalar).toEqual([]);
});

test("mobil görünüm ve koyu tema", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  // İşletim sistemi açık temada olsa da varsayılan koyudur (tema seçilmemiş, depolama boş).
  await page.emulateMedia({ colorScheme: "light" });
  await girisYap(page, "sunucu");
  await page.goto("/kontrol-kulesi");
  await expect(page.getByRole("heading", { name: "Kontrol Kulesi", level: 1 })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await fontlariBekle(page);
  const tasanlar = await page.evaluate(() =>
    [...document.querySelectorAll("body *")]
      .filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1 && !e.closest(".tablo-sarici, .yan-menu, pre, .gorunmez"))
      .map((e) => `${e.tagName}.${e.className}`),
  );
  expect(tasanlar).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: `${EKRAN_DIZINI}/30-mobil-koyu-kontrol-kulesi.png`, fullPage: true });
  await page.getByRole("button", { name: "Menü" }).click();
  await expect(page.getByRole("link", { name: "Koşular" })).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/31-mobil-menu.png` });
});

test("mobil menü kapalıyken Tab sırasına girmez (dikey ve yatay telefon); menüden gezinince odak içeriğe geçer", async ({ page }) => {
  // jsdom CSS görmediği için kapalı menünün Tab dışlaması (visibility + overflow) yalnız burada sınanır.
  await girisYap(page, "sunucu");
  for (const [genislik, yukseklik] of [
    [390, 844],
    [844, 390],
  ] as const) {
    await page.setViewportSize({ width: genislik, height: yukseklik });
    await page.goto("/kosular");
    await expect(page.getByRole("heading", { name: "Koşular", level: 1 })).toBeVisible();
    const menu = page.locator("#yan-menu");
    const menuDugmesi = page.getByRole("button", { name: "Menü" });
    await expect(menu.getByRole("link", { name: "Denetim kaydı" })).toBeHidden();
    const menudeOdak = () => page.evaluate(() => !!document.activeElement?.closest("#yan-menu"));
    for (let i = 0; i < 12; i++) {
      await page.keyboard.press("Tab");
      expect(await menudeOdak(), `${genislik}×${yukseklik} Tab ${i + 1}`).toBe(false);
    }
    // Kipsel menüde yüzen asistan başlatıcısı perdenin üstünde görünmez ve inert'tir; menü kapanınca geri gelir.
    // (Başlatıcı asistan durumu okununca çizilir: menü ondan önce açılırsa inert listesine giremez.)
    const baslatici = page.getByRole("button", { name: "Asistanı aç", exact: true });
    await expect(baslatici).toBeVisible();
    await menuDugmesi.click();
    await expect(menu.getByRole("link", { name: "Denetim kaydı" })).toBeVisible();
    await expect(baslatici).toBeHidden();
    expect(await page.locator(".asistan-baslatici").evaluate((e) => (e as HTMLElement).inert)).toBe(true);
    await page.keyboard.press("Escape");
    await expect(menuDugmesi).toBeFocused();
    await expect(menu.getByRole("link", { name: "Denetim kaydı" })).toBeHidden();
    await expect(baslatici).toBeVisible();
    // Açık menü kipsel (WCAG 2.4.11): açılışta odak ilk bağlantıda; Tab / Shift+Tab yalnız menü ile menü
    // düğmesi arasında dolaşır, menünün altında kalan içeriğe geçmez.
    await page.keyboard.press("Enter");
    await expect(menuDugmesi).toHaveAttribute("aria-expanded", "true");
    await expect(menu.getByRole("link").first()).toBeFocused();
    const odakYeri = () =>
      page.evaluate(() => {
        const e = document.activeElement;
        return e?.closest("#yan-menu") ? "menu" : e?.classList.contains("menu-dugmesi") ? "dugme" : `${e?.tagName}.${e?.className}`;
      });
    for (const tus of ["Tab", "Shift+Tab"]) {
      const yerler = new Set<string>();
      // Menü öğesi sayısı + düğme (İşlerim, Hatalar eklendi): döngü iki kez dolaşılır.
      for (let i = 0; i < 30; i++) {
        await page.keyboard.press(tus);
        const yer = await odakYeri();
        expect(["menu", "dugme"], `${genislik}×${yukseklik} açık menü ${tus} ${i + 1}: ${yer}`).toContain(yer);
        yerler.add(yer);
      }
      expect([...yerler].sort(), `${genislik}×${yukseklik} ${tus} döngüsü`).toEqual(["dugme", "menu"]);
    }
    await expect(menuDugmesi).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Escape");
    await expect(menuDugmesi).toBeFocused();
    // Perdeye (menünün sağındaki karartılmış içerik) dokunmak menüyü kapatır; odak menü düğmesine döner.
    await menuDugmesi.click();
    await expect(menu.getByRole("link", { name: "Denetim kaydı" })).toBeVisible();
    await page.mouse.click(genislik - 10, yukseklik - 20);
    await expect(menuDugmesi).toHaveAttribute("aria-expanded", "false");
    await expect(menuDugmesi).toBeFocused();
    await expect(menu.getByRole("link", { name: "Denetim kaydı" })).toBeHidden();
    await expect(page.locator("#ana-icerik")).not.toHaveAttribute("inert", "");
    await menuDugmesi.click();
    await menu.getByRole("link", { name: "Denetim kaydı" }).click();
    await expect(page.getByRole("heading", { name: "Denetim kaydı", level: 1 })).toBeVisible();
    await expect(menuDugmesi).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("#ana-icerik")).toBeFocused();
  }
});

test("320–480 px üst çubuk: \"Testing Probe\" / \"TP\" markası rozet sayılı Öneri düğmesi ve ÖRNEK VERİ ile de kesilmez", async ({ page }) => {
  // En dolu üst çubuk: Öneri düğmesi rozetli (bekleyen iş 1) + ÖRNEK VERİ + bağlantı + tema + Çıkış.
  await page.setViewportSize({ width: 320, height: 640 });
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-ft-1");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("oneri-dugmesi").locator(".oneri-rozet")).toHaveText("1");
  await expect(page.locator(".ust-sag > .rozet-mock")).toBeVisible();
  await fontlariBekle(page);
  for (const genislik of [320, 340, 360, 390, 440, 480]) {
    await page.setViewportSize({ width: genislik, height: 640 });
    const olcu = await page.evaluate(() => {
      const kap = document.querySelector(".ust-cubuk .marka > span:last-child")!;
      return {
        tasma: kap.scrollWidth - kap.clientWidth,
        // Dar alanda "TP" kısaltması (.marka-kisa), değilse tam ad; görünen biçimin vurgusu ölçülür.
        kisa: getComputedStyle(document.querySelector(".ust-cubuk .marka-kisa")!).display !== "none",
        sag: document
          .querySelector(getComputedStyle(document.querySelector(".ust-cubuk .marka-kisa")!).display !== "none" ? ".ust-cubuk .marka-kisa strong" : ".ust-cubuk .marka-tam strong")!
          .getBoundingClientRect().right,
        kapSag: kap.getBoundingClientRect().right,
        sayfa: document.documentElement.scrollWidth,
        testing: document.querySelector(".ust-cubuk .marka-on")!.getBoundingClientRect().width,
      };
    });
    // Yalnız "Probe" kalmaz: alan yetiyorsa "Testing Probe", yetmiyorsa "TP" (en dolu çubukta 480 px'te tam ad).
    if (!olcu.kisa) expect(olcu.testing, `${genislik}px "Testing" görünür`).toBeGreaterThan(20);
    if (genislik >= 480) expect(olcu.kisa, `${genislik}px kısaltma yok`).toBe(false);
    expect(olcu.tasma, `${genislik}px marka taşması`).toBeLessThanOrEqual(0);
    expect(olcu.sag, `${genislik}px marka vurgusu`).toBeLessThanOrEqual(olcu.kapSag + 0.5);
    expect(olcu.sayfa, `${genislik}px yatay kaydırma`).toBeLessThanOrEqual(genislik);
  }
  // Öneri düğmesinin görünüp kaybolması sağ grubu kaydırmaz: düğme grubun en solunda.
  await page.setViewportSize({ width: 1440, height: 900 });
  const solKenar = () => page.locator(".ust-sag > .rozet-mock").evaluate((e) => e.getBoundingClientRect().left);
  const oneriliSol = await solKenar();
  await page.goto("/kod/scr-2");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("oneri-dugmesi")).toHaveCount(0);
  expect(await solKenar()).toBe(oneriliSol);
});

test("ilk boyama kayıtlı temada: açık/sistem seçen kullanıcı paket gelmeden koyu görmez", async ({ page }) => {
  // Uygulama paketi geciktirilir: tema yalnız tema-on.js'ten (head'deki klasik betik) gelebilir.
  await page.route(/\/assets\/index-[\w-]+\.js$/, async (r) => {
    await new Promise((z) => setTimeout(z, 1500));
    await r.continue();
  });
  await page.emulateMedia({ colorScheme: "light" });
  for (const [tema, beklenen] of [
    ["acik", "light"],
    ["sistem", null],
    ["koyu", "dark"],
  ] as const) {
    await page.addInitScript((t) => {
      localStorage.setItem("tp-tema-v", "2");
      localStorage.setItem("tp-tema", t);
    }, tema);
    await page.goto("/giris", { waitUntil: "commit" });
    await expect.poll(() => page.evaluate(() => document.body !== null)).toBe(true);
    // Paket henüz çalışmadı (kök boş) ama tema uygulanmış.
    expect(await page.evaluate(() => document.getElementById("root")?.childElementCount ?? -1)).toBe(0);
    expect(await page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe(beklenen);
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).colorScheme)).toBe(tema === "koyu" ? "dark" : "light");
  }
});

test("CSP: önizleme nginx.conf başlığını gönderir; ekranlarda CSP ihlali yok", async ({ page }) => {
  const nginxCsp = /add_header\s+Content-Security-Policy\s+"([^"]+)"/.exec(readFileSync("nginx.conf", "utf8"))?.[1];
  expect(nginxCsp).toBeTruthy();
  const ihlaller: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error" && /Content Security Policy/i.test(m.text())) ihlaller.push(m.text());
  });
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => console.error(`Content Security Policy ihlali: ${e.violatedDirective} ${e.blockedURI}`));
  });
  const yanit = await page.goto("/giris");
  expect(yanit?.headers()["content-security-policy"]).toBe(nginxCsp);
  await expect(page.getByRole("button", { name: "Giriş yap" })).toBeVisible();
  await girisYap(page, "analist");
  for (const yol of ["/gereksinimler/req-tpd-1", "/kod/scr-2", "/kosular/run-107", "/kontrol-kulesi", "/yol-haritasi", "/denetim"]) {
    await page.goto(yol);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await fontlariBekle(page);
  }
  expect(ihlaller).toEqual([]);
});

test("hiçbir rolde ölü iç bağlantı yok (her href bir ekrana çıkar)", async ({ page }) => {
  // 8 rol × tüm rotalar + her rolün bağlantıları: rota sayısı arttıkça 180 sn sınırı aşılıyordu (takılma değil).
  test.setTimeout(480_000);
  for (const rol of ["analist", "muhendis", "sunucu", "po", "testci", "denetci", "gelistirici", "izleyici"]) {
    await girisYap(page, rol);
    const hrefler = new Set<string>();
    for (const r of ROTALAR) {
      await page.goto(r.yol);
      // Rol yetkisi olmayan ekran (ör. Claude Code kanalı) başlık yerine yetki mesajı gösterir.
      // Yetkisiz ekranda artık hem "Erişim yok" başlığı hem yetki mesajı var (ikisi birden eşleşir).
      await expect(page.getByRole("heading", { level: 1 }).or(page.getByText("Bu ekran için yetkiniz yok.")).first()).toBeVisible();
      await expect(page.getByRole("status").filter({ hasText: "Yükleniyor" })).toHaveCount(0);
      for (const h of await page.locator("a[href]").evaluateAll((as) => as.map((a) => a.getAttribute("href") ?? ""))) {
        if (h.startsWith("/")) hrefler.add(h);
      }
    }
    // Artifact/forge sunucusu yok: bu yollara bağlantı üretilmemeli.
    expect([...hrefler].filter((h) => /^\/(forge|artifacts)\//.test(h))).toEqual([]);
    for (const h of hrefler) {
      await page.goto(h);
      await expect(page.getByRole("heading", { name: "Sayfa bulunamadı", level: 1 }), `${rol}: ${h}`).toHaveCount(0);
      // İzinsiz rotaya bağlantı verilmez (ROTA_IZINLERI; düz metin): her href rolün açabildiği ekrandır.
      await expect(page.getByText("Bu ekran için yetkiniz yok."), `${rol}: ${h}`).toHaveCount(0);
      await expect(page.getByRole("heading", { level: 1 }), `${rol}: ${h}`).toBeVisible();
    }
    await page.getByRole("button", { name: "Çıkış" }).click();
    await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();
  }
});

test("mobil gereksinim detayı: kanıt blokları yatay taşmaz", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1?sekme=tutarlilik");
  await expect(page.getByText("api/src/demoapp_api/pricing.py:97").first()).toBeVisible();
  await fontlariBekle(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const tasanlar = await page.evaluate(() =>
    [...document.querySelectorAll(".kanit, .kanit-baslik, .kanit-baslik *")]
      .filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1)
      .map((e) => `${e.tagName}.${e.className}`),
  );
  expect(tasanlar).toEqual([]);
  await page.screenshot({ path: `${EKRAN_DIZINI}/32-mobil-gereksinim-kanit.png`, fullPage: true });
});

test("mobil tablolar kart görünümünde: sütun kırpılmaz, adım metni dar sütuna sıkışmaz", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await girisYap(page, "analist");
  await page.goto("/gereksinimler");
  const satir = page.locator(".tablo-yigin tbody tr").first();
  await expect(satir).toBeVisible();
  await fontlariBekle(page);
  // Her hücre görünür ve ekran içinde (yatay kaydırma gerekmez).
  const hucreler = await page.evaluate(() =>
    [...document.querySelectorAll(".tablo-yigin tbody td")].map((td) => {
      const r = td.getBoundingClientRect();
      // a2800471: mobil liste kartında ikincil (Çekim) ve boş değerli (PO yok, 0 bulgu) hücreler bilerek gizli.
      const bilerekGizli = getComputedStyle(td).display === "none" && (td.classList.contains("sutun-ikincil") || td.classList.contains("bos-yigin"));
      return { etiket: td.getAttribute("data-etiket"), sag: r.right, gen: r.width, bilerekGizli };
    }),
  );
  expect(hucreler.length).toBeGreaterThan(0);
  expect(hucreler.filter((h) => !h.bilerekGizli && (h.sag > 391 || h.gen < 1))).toEqual([]);
  expect(new Set(hucreler.map((h) => h.etiket))).toEqual(new Set(["Anahtar", "Başlık", "Durum", "Sıradaki", "PO", "Açık bulgu", "Case (onaylı)", "Çekim"]));
  await page.screenshot({ path: `${EKRAN_DIZINI}/33-mobil-gereksinim-listesi.png`, fullPage: true });

  await page.goto("/gereksinimler/req-tpd-1/caseler");
  // Kartlar kompakt (DZ-20): adım tablosu kartın açılır ayrıntısında.
  await page.locator("details.case-ayrinti").first().waitFor();
  await page.evaluate(() => document.querySelectorAll("details.case-ayrinti").forEach((d) => ((d as HTMLDetailsElement).open = true)));
  await expect(page.locator(".tablo-yigin").first()).toBeVisible();
  await fontlariBekle(page);
  const adimGenislik = await page.evaluate(() =>
    Math.min(...[...document.querySelectorAll('.tablo-yigin td[data-etiket="Adım"]')].map((td) => td.getBoundingClientRect().width)),
  );
  expect(adimGenislik).toBeGreaterThan(250);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: `${EKRAN_DIZINI}/34-mobil-case-adimlari.png`, fullPage: true });
});

// ---------------------------------------------------------------- erişilebilirlik (axe) — tasarım planı §8

type TemaTuru = {
  tema: "koyu" | "acik" | "sistem";
  /** Beklenen hesaplanmış `color-scheme` (html). */
  colorScheme: "dark" | "light";
  /** Beklenen `html[data-theme]`; null = nitelik yok (sistem kipi). */
  dataTheme: "dark" | "light" | null;
  /** İşletim sistemi tercihi: acik/koyu turunda bilerek ters seçilir (seçilen tema OS'u ezmeli). */
  os: "dark" | "light";
  genislikler: number[];
};

const TEMA_TURLARI: TemaTuru[] = [
  { tema: "koyu", colorScheme: "dark", dataTheme: "dark", os: "light", genislikler: [1440, 390] },
  { tema: "acik", colorScheme: "light", dataTheme: "light", os: "dark", genislikler: [1440, 390] },
  { tema: "sistem", colorScheme: "light", dataTheme: null, os: "light", genislikler: [1440] },
];

/** axe sayfaları: yol, ekran görüntüsü adı (açık tema, 1440 px) ve içeriğin yüklendiğini gösteren bekleme. */
const AXE_SAYFALARI: { yol: string; ad: string; hazir: (p: Page) => Promise<void> }[] = [
  { yol: "/gereksinimler", ad: "01-gereksinimler", hazir: (p) => expect(p.getByRole("region", { name: "Gereksinimler tablosu" })).toBeVisible() },
  { yol: "/gereksinimler/req-tpd-1?sekme=tutarlilik", ad: "02-gereksinim-tpd1", hazir: (p) => expect(p.getByText("api/src/demoapp_api/pricing.py:94").first()).toBeVisible() },
  { yol: "/gereksinimler/req-tpd-1?sekme=po-teyidi", ad: "02b-gereksinim-po-sekmesi", hazir: (p) => expect(p.getByRole("region", { name: "Ön inceleme soruları" })).toBeVisible() },
  { yol: "/gereksinimler/req-ft-1", ad: "03-gereksinim-serbest-metin", hazir: (p) => expect(p.getByText("Kontrol turu").first()).toBeVisible() },
  {
    yol: "/gereksinimler/req-tpd-1/caseler",
    ad: "05-case-review",
    hazir: (p) => expect(p.getByText("5 adet kampanyalı üründe bedava ürün verilmez").first()).toBeVisible(),
  },
  { yol: "/gereksinimler/req-tpd-1/yayin", ad: "06-yayin-onizleme", hazir: (p) => expect(p.getByText("Oluşturulacak kayıtlar").first()).toBeVisible() },
  { yol: "/caseler", ad: "06b-test-caseleri", hazir: (p) => expect(p.getByRole("region", { name: "Test case'leri tablosu" })).toBeVisible() },
  { yol: "/kod", ad: "07-kod-uretimi", hazir: (p) => expect(p.getByRole("region", { name: "Üretilen testler tablosu" })).toBeVisible() },
  // Script detayı sekmeli (DS-1): varsayılan PR; kırarak doğrula ve ajan adımları ayrı sekmelerde.
  { yol: "/kod/scr-2", ad: "08-script-detay", hazir: (p) => expect(p.getByRole("heading", { name: "Pull request" })).toBeVisible() },
  { yol: "/kod/scr-2?sekme=kirarak-dogrula", ad: "08e-script-kirma", hazir: (p) => expect(p.getByText("Test hata yakalıyor ✓")).toBeVisible() },
  { yol: "/kod/scr-2?sekme=ajan", ad: "08f-script-ajan", hazir: (p) => expect(p.getByRole("list", { name: "Ajan adımları" })).toBeVisible() },
  // 011: web + Java (Java kontrol adımları) ve doğrulanmamış Python (uyarı bandı, karar kartı yerine açıklama).
  { yol: "/kod/scr-java?sekme=kontrol", ad: "08c-script-web-java", hazir: (p) => expect(p.getByRole("list", { name: "Yerel kontrol adımları" })).toContainText("pom kilidi") },
  { yol: "/kod/scr-py", ad: "08d-script-dogrulanmamis", hazir: (p) => expect(p.getByTestId("dogrulanmamis-bandi")).toBeVisible() },
  { yol: "/kosular", ad: "09-kosular", hazir: (p) => expect(p.getByRole("region", { name: "Koşular tablosu" })).toBeVisible() },
  {
    yol: "/kosular/run-107",
    ad: "10-kosu-detay-ayrinti",
    // Örnek veride (Ek B2) ilk satır başarısız C2: açılınca denemeler, adım ağacı, ekran görüntüsü eki.
    hazir: async (p) => {
      await expect(p.getByRole("tab", { name: /^Raporlar ve bağlantılar/ })).toBeVisible();
      await p.getByRole("region", { name: "Test sonuçları tablosu" }).getByRole("button").first().click();
      await expect(p.getByRole("region", { name: /^Test ayrıntısı: / })).toBeVisible();
      await expect(p.getByRole("img", { name: /^Ekran görüntüsü: / }).first()).toBeVisible();
    },
  },
  {
    yol: "/kosular/run-108",
    ad: "28-kosu-yerel-kontrol-sauce",
    hazir: (p) => expect(p.getByTestId("sauce-uyarisi")).toContainText("oturum sınırı dolu"),
  },
  { yol: "/hatalar/fail-2", ad: "11-triage-locator", hazir: (p) => expect(p.getByRole("region", { name: "Locator onarım önerisi" })).toBeVisible() },
  // DS-1 FAZ 2: triage sekmeleri; kanıt sekmesi ayrı ölçülür (eski tek sayfanın alt kümesi).
  { yol: "/hatalar/fail-2?sekme=kanit", ad: "11b-triage-kanit", hazir: (p) => expect(p.getByText("Locator yoklaması (locator-probe)").first()).toBeVisible() },
  { yol: "/bug-taslaklari", ad: "13-bug-taslaklari", hazir: (p) => expect(p.getByRole("heading", { name: "Bug taslakları" })).toBeVisible() },
  { yol: "/bug-taslaklari/bug-4", ad: "42-bug-c3-taslak", hazir: (p) => expect(p.getByText("Olası mükerrerler").first()).toBeVisible() },
  { yol: "/kontrol-kulesi", ad: "15-kontrol-kulesi", hazir: (p) => expect(p.getByText("Karne (story ve uygulama alanı)").first()).toBeVisible() },
  // 012 rol/yetki: zincir doğrulaması yalnız Sistem Yöneticisi ve Denetçide; bu turun rolü kendi olaylarını görür.
  { yol: "/denetim", ad: "16-denetim", hazir: (p) => expect(p.getByRole("region", { name: /^Olaylar(ınız)? \(\d+\)$/ })).toBeVisible() },
  { yol: "/yol-haritasi", ad: "52-yol-haritasi", hazir: (p) => expect(p.getByText("Test bakımı yolu").first()).toBeVisible() },
  // 012 Ş7: "Örnekle dene" açık (form alanları da denetlensin).
  {
    yol: "/gereksinimler/req-tpd-1/karar-tablolari",
    ad: "70-karar-tablolari",
    hazir: async (p) => {
      const t1 = p.getByRole("region", { name: /T1 · Kampanya/ });
      await expect(t1).toBeVisible();
      await t1.getByText("Örnekle dene").click();
      await expect(t1.getByRole("button", { name: "Dene" })).toBeVisible();
      // Satır anlamı ve sınır örnekleriyle kart uzadı: tıklama sayfayı kaydırır; yapışkan üst çubuk içeriğin
      // üstünde kalınca axe çubuktaki metnin zeminini çözemez ("incomplete"). Ölçüm F0'daki gibi sayfa tepesinden.
      await p.evaluate(() => window.scrollTo(0, 0));
    },
  },
];

/**
 * F0 tabanı (e2e/F0-TABAN.md "Yenileme sonrası taban", Ek B2 fikstürü dahil): sayfa başına axe
 * `color-contrast` **incomplete** düğüm sayısı. Sıra: koyu 1440, koyu 390, açık 1440, açık 390, sistem 1440.
 * Tasarım değişikliği bu sayıları aşamaz (§8 sayısal kapı); azalırsa taban düşürülür.
 */
// UX elden geçirmesi (2026-11-19 yeniden ölçüm; renk değişmedi, ciddi ihlal 0): 390 px'te yatay kayan akış
// şeridi ve sekme çubuğu (görünür alan dışı öğe), Kule grafik SVG metinleri ve koşu detayı adım simgeleri axe'ın
// kontrastı belirleyemediği ("incomplete") düğümleri artırdı. Tavanlar ölçülen değere çekildi: tutarlılık/PO
// sekmesi, case review, req-ft-1, scr-py, Kule, run-107, run-108. Bu bir ihlal değil; ihlal ayrı denetlenir.
const F0_INCOMPLETE: Record<string, [number, number, number, number, number]> = {
  "/giris": [0, 0, 0, 0, 0],
  "/gereksinimler/req-tpd-1": [6, 9, 6, 9, 6],
  // DS-1: sayfa sekmelere bölündü; her sekme eski tek sayfanın alt kümesi → eski tavan korunur.
  "/gereksinimler/req-tpd-1?sekme=tutarlilik": [6, 14, 6, 14, 6],
  "/gereksinimler/req-tpd-1?sekme=po-teyidi": [6, 11, 6, 11, 6],
  "/gereksinimler/req-tpd-1/caseler": [0, 3, 0, 3, 0],
  "/kod/scr-2": [8, 8, 8, 8, 8],
  // DS-1 (FAZ 2): script detayı sekmelere bölündü; her sekme eski tek sayfanın alt kümesi → eski tavan korunur.
  "/kod/scr-2?sekme=kirarak-dogrula": [8, 8, 8, 8, 8],
  "/kod/scr-2?sekme=ajan": [8, 8, 8, 8, 8],
  "/kod/scr-java?sekme=kontrol": [8, 9, 8, 9, 8],
  // 011 tur 1 (D4) ölçümü: scr-java'nın kırma/onay simgeleri scr-2 ile aynı ("yalnız metin dışı karakter");
  // scr-py 390 px'te dosya yolu `.kod-dosya` arka planı belirlenemez. Değerler bu turdan önceki dalda da
  // aynıydı (ölçüldü); eski [0…] tabanı sayfalar hiç ölçülmeden yazılmıştı.
  "/kod/scr-java": [8, 9, 8, 9, 8],
  "/kod/scr-py": [0, 2, 0, 2, 0],
  "/denetim": [0, 0, 0, 0, 0],
  "/kontrol-kulesi": [6, 6, 6, 6, 6],
  "/gereksinimler/req-ft-1": [2, 13, 2, 13, 2],
  "/gereksinimler/req-tpd-1/yayin": [0, 0, 0, 0, 0],
  "/hatalar/fail-2": [11, 11, 11, 11, 11],
  // DS-1 FAZ 2: triage sekmelere bölündü; her sekme eski tek sayfanın alt kümesi → eski tavan korunur.
  "/hatalar/fail-2?sekme=kanit": [11, 11, 11, 11, 11],
  "/bug-taslaklari/bug-4": [0, 0, 0, 0, 0],
  "/yol-haritasi": [8, 8, 8, 8, 8],
  "/gereksinimler": [0, 0, 0, 0, 0],
  "/caseler": [0, 0, 0, 0, 0],
  "/kod": [0, 0, 0, 0, 0],
  "/kosular": [0, 0, 0, 0, 0],
  "/kosular/run-107": [18, 17, 17, 17, 17],
  "/kosular/run-108": [1, 2, 1, 2, 1],
  "/bug-taslaklari": [0, 0, 0, 0, 0],
  "/demo": [0, 0, 0, 0, 0],
  // 012 Ş7 (yeni sayfa; ilk ölçüm 2026-11-11).
  "/gereksinimler/req-tpd-1/karar-tablolari": [0, 0, 0, 0, 0],
};

function f0Taban(yol: string, tema: TemaTuru["tema"], genislik: number): number {
  const SIRA: Record<string, number> = { "koyu 1440": 0, "koyu 390": 1, "acik 1440": 2, "acik 390": 3, "sistem 1440": 4 };
  const sira = SIRA[`${tema} ${genislik}`];
  const satir = F0_INCOMPLETE[yol];
  if (!satir || sira === undefined) throw new Error(`F0 tabanı yok: ${tema} ${genislik} ${yol}`);
  return satir[sira];
}

/** Tema gerçekten uygulandı mı: hesaplanmış color-scheme ve html[data-theme] (OS tercihinden bağımsız). */
async function temaDogrula(page: Page, tur: TemaTuru) {
  await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme)).toBe(tur.colorScheme);
  if (tur.dataTheme) await expect(page.locator("html")).toHaveAttribute("data-theme", tur.dataTheme);
  else await expect(page.locator("html")).not.toHaveAttribute("data-theme");
}

for (const tur of TEMA_TURLARI) {
  test(`erişilebilirlik (axe, WCAG 2 AA) — ${tur.tema} tema`, async ({ page }) => {
    test.setTimeout(300_000);
    // Tema emulateMedia ile değil, kullanıcının seçimiyle: her belge yüklenmeden önce depolamaya yazılır.
    await page.addInitScript((t) => {
      localStorage.setItem("tp-tema-v", "2");
      localStorage.setItem("tp-tema", t);
    }, tur.tema);
    await page.emulateMedia({ colorScheme: tur.os });
    const ihlaller: string[] = [];
    const asimlar: string[] = [];
    const sayilar: string[] = [];

    const denetle = async (yol: string, genislik: number, ad: string | null) => {
      await expect(page.getByRole("status").filter({ hasText: "Yükleniyor" })).toHaveCount(0);
      await temaDogrula(page, tur);
      await fontlariBekle(page);
      if (ad && tur.tema === "acik" && genislik === 1440) {
        await page.screenshot({ path: `${ACIK_EKRAN_DIZINI}/${ad}.png`, fullPage: true, animations: "disabled" });
      }
      // Büyük dekoratif pseudo zeminler (ortam ışıması, giriş ızgarası) kontrastı "incomplete"e düşürmesin.
      await page.addStyleTag({ content: ".kabuk::before,.giris-sayfa::before,.giris-sayfa::after{display:none}" });
      const sonuc = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
      for (const v of sonuc.violations.filter((x) => x.impact === "serious" || x.impact === "critical")) {
        ihlaller.push(`${genislik}px ${yol}: ${v.id} → ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
      }
      const eksik = sonuc.incomplete.find((x) => x.id === "color-contrast")?.nodes ?? [];
      const taban = f0Taban(yol, tur.tema, genislik);
      sayilar.push(`${genislik}px ${yol}: ${eksik.length} (F0 ${taban})`);
      if (eksik.length > taban) {
        asimlar.push(`${genislik}px ${yol}: color-contrast incomplete ${eksik.length} > F0 ${taban} → ${eksik.map((n) => n.target.join(" ")).slice(0, 5).join(", ")}`);
      }
    };

    for (const genislik of tur.genislikler) {
      await page.setViewportSize({ width: genislik, height: 900 });
      // Giriş ekranı oturum açmadan önce.
      await page.goto("/giris");
      await expect(page.getByRole("button", { name: "Giriş yap" })).toBeVisible();
      await denetle("/giris", genislik, "00-giris");

      await girisYap(page, "analist");
      for (const s of AXE_SAYFALARI) {
        await page.goto(s.yol);
        await s.hazir(page);
        await denetle(s.yol, genislik, s.ad);
      }
      await page.getByRole("button", { name: "Çıkış" }).click();
      await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();

      // Demo kontrolleri Sistem Yöneticisi + Otomasyon Mühendisinde (demo.manage); onay grubu açık haliyle.
      await girisYap(page, "sunucu");
      await page.goto("/demo");
      await page.getByRole("button", { name: "Buton kimliğini değiştir" }).click();
      await expect(page.getByRole("group", { name: "Buton kimliği değiştirme onayı" })).toBeVisible();
      await denetle("/demo", genislik, "45-demo-kontrolleri-onay");
      await page.getByRole("button", { name: "Çıkış" }).click();
      await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();
    }
    await test.info().attach(`color-contrast incomplete (${tur.tema})`, { body: sayilar.join("\n"), contentType: "text/plain" });
    expect(ihlaller).toEqual([]);
    expect(asimlar).toEqual([]);
  });
}

test("%125 zoom eşdeğeri (1152×720): Script detayında özet, sekmeler ve PR kartı ilk ekranda; Triage'da onarım kartı ilk ekranda", async ({ page }) => {
  await page.setViewportSize({ width: 1152, height: 720 });
  await girisYap(page, "muhendis");
  await page.goto("/kod/scr-2");
  // DS-1 (FAZ 2): PR ve Kırarak doğrula ayrı sekmeler; sıradaki adım ve sekme şeridi ilk ekranda.
  const pr = page.getByRole("region", { name: "Pull request" });
  await expect(pr).toBeVisible();
  await fontlariBekle(page);
  const a = await pr.boundingBox();
  const sekme = await page.getByRole("tab", { name: /^Kırarak doğrula/ }).boundingBox();
  const siradaki = await page.getByTestId("siradaki-adim").boundingBox();
  expect(a && sekme && siradaki).toBeTruthy();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1152);
  expect(a!.y).toBeLessThan(720);
  expect(sekme!.y).toBeLessThan(720);
  expect(siradaki!.y).toBeLessThan(720);
  await page.screenshot({ path: `${EKRAN_DIZINI}/57-script-detay-1152.png`, fullPage: true });

  // Triage (§5 görsel kapı, DS-1): özet kartında sınıf, sekmeler ve varsayılan Onarım sekmesinde "Onarım PR'ı aç" ilk ekranda.
  await page.goto("/hatalar/fail-2");
  const onarim = page.getByRole("region", { name: "Locator onarım önerisi" });
  await expect(onarim).toBeVisible();
  await fontlariBekle(page);
  for (const bolge of [page.getByTestId("triage-sinif"), page.getByRole("tab", { name: /^Sinyaller/ }), onarim]) {
    const k = await bolge.boundingBox();
    expect(k!.y).toBeLessThan(720);
  }
  const dugme = await onarim.getByRole("button", { name: "Onarım PR'ı aç" }).boundingBox();
  expect(dugme!.y + dugme!.height).toBeLessThanOrEqual(720);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1152);
  await page.screenshot({ path: `${EKRAN_DIZINI}/58-triage-1152.png` });

  // Öneri yok (ortam sorunu, fail-3): karar alanında ortam notu, varsayılan Kanıt sekmesi; Onarım sekmesi boş
  // durumda sonraki adımı söyler (#onarim çapası yine var).
  await page.goto("/hatalar/fail-3");
  await expect(page.getByTestId("karar-yuvasi").getByText("Ortam sorunu", { exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: /^Kanıt/ })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: /^Onarım/ }).click();
  await expect(page.locator("#onarim")).toContainText("Ortam sorunu için onarım ya da bug taslağı üretilmez.");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1152);
});

test("%125 zoom eşdeğeri (1152×720): TPD-1 üretim düğmesi görünür pasiflik nedenleriyle de sağ üstte; düğme aralıkları 8 px", async ({ page }) => {
  await page.setViewportSize({ width: 1152, height: 720 });
  // Test Uzmanında üretim düğmesi görünür; Analistin adımı (ön inceleme) düğme yerine "kimi bekliyoruz" satırıdır
  // (IA-10, .dugme-neden): nedenler grubu genişletmemeli.
  await girisYap(page, "testci");
  await page.goto("/gereksinimler/req-tpd-1");
  const baslik = page.locator(".sayfa-basligi");
  const caseUret = baslik.getByRole("button", { name: "Tasarım modelini üret (iki tur)" });
  await expect(caseUret).toBeVisible();
  await expect(baslik.locator(".dugme-neden").first()).toBeVisible();
  await fontlariBekle(page);
  const h1 = (await baslik.locator("h1").boundingBox())!;
  const d = (await caseUret.boundingBox())!;
  const kap = (await baslik.boundingBox())!;
  // Sağ üst: içerik ortasının sağında ve h1 ile aynı bantta (başlığın altına inmemiş).
  expect(d.x).toBeGreaterThan(kap.x + kap.width / 2);
  expect(d.y).toBeLessThan(h1.y + h1.height);
  const kutular = await baslik.locator(".eylemler > button, .eylemler > .dugme-neden-sarici > button, .eylemler > a").evaluateAll((es) =>
    es.map((e) => e.getBoundingClientRect()).map((r) => ({ x: r.left, r: r.right, y: r.top })),
  );
  kutular.sort((a, b) => a.x - b.x);
  for (let i = 1; i < kutular.length; i++) {
    if (Math.abs(kutular[i].y - kutular[i - 1].y) < 2) expect(Math.round(kutular[i].x - kutular[i - 1].r)).toBe(8);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1152);
});

test("pasiflik nedeni yerleşimi (review 3): neden kendi düğmesinin altında, grup kenarından taşmaz; kart başlıkları hizalı; sarmış başlıkta grup sağda", async ({ page }) => {
  const kutu = async (l: import("@playwright/test").Locator) => (await l.boundingBox())!;
  /** Nedenin metin satırlarının en sol / en sağ kenarı (kutunun değil, metnin). */
  const metinKenari = (l: import("@playwright/test").Locator) =>
    l.evaluate((e) => {
      const r = document.createRange();
      r.selectNodeContents(e);
      const s = [...r.getClientRects()];
      return { sol: Math.min(...s.map((x) => x.left)), sag: Math.max(...s.map((x) => x.right)), satir: new Set(s.map((x) => Math.round(x.top))).size };
    });

  // Case review, analist, 1440: 'Taslağa al' Test Uzmanı kararıdır; Analistte düğme yerine "kimi bekliyoruz"
  // satırı çizilir (IA-10) ve satır kendi grubunun içinde kalır. Script detayında da Analist merge edemez.
  await page.setViewportSize({ width: 1440, height: 900 });
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1/caseler");
  const satir = page.locator(".satir-ogeler:has(> .neden-var)").first();
  await expect(satir).toBeVisible();
  await fontlariBekle(page);
  await expect(satir.getByRole("button", { name: "Taslağa al" })).toHaveCount(0);
  const bekleyen = satir.locator(".bekleyen-rol");
  await expect(bekleyen).toHaveText(/^Bu adım Test Uzmanı rolünde: .+ bekleniyor$/);
  const satirK = await kutu(satir);
  const bekleyenK = await metinKenari(bekleyen);
  expect(bekleyenK.sag).toBeLessThanOrEqual(satirK.x + satirK.width + 1);
  // Analist yayın önizlemesini salt okunur görür (publish.preview): başlıkta bağlantı, neden yok.
  const yayin = page.locator(".sayfa-basligi .eylemler");
  await expect(yayin.getByRole("link", { name: "Yayın önizleme" })).toBeVisible();
  await expect(yayin.locator(".dugme-neden")).toHaveCount(0);

  // Script detay, analist: merge grubunda düğme yok, tek "kimi bekliyoruz" satırı; komşu kart başlıkları aynı hizada.
  for (const g of [1440, 1152]) {
    await page.setViewportSize({ width: g, height: 900 });
    await page.goto("/kod/scr-2");
    const pr = page.getByRole("region", { name: "Pull request" });
    await expect(pr).toBeVisible();
    await fontlariBekle(page);
    await expect(pr.getByRole("button", { name: "Merge et" })).toHaveCount(0);
    await expect(pr.locator(".bekleyen-rol").first()).toHaveText(/^Bu adım Otomasyon Mühendisi rolünde: .+ bekleniyor$/);
  }

  // TPD-1, analist: 1024'te özet kartı iki sütun (eylemler sağda, son düğme kartın sağ kenarında); ≤960 yığılınca
  // (390) DZ-21: eylemler sola yaslı tek akış, ilk düğme başlıkla aynı sol kenarda, nedenler de soldan başlar (zikzak yok).
  await page.context().clearCookies();
  await girisYap(page, "analist");
  for (const g of [1024, 390]) {
    await page.setViewportSize({ width: g, height: 900 });
    await page.goto("/gereksinimler/req-tpd-1");
    const baslik = page.locator(".sayfa-basligi");
    await expect(baslik.locator(".eylemler .dugme").first()).toBeVisible();
    await fontlariBekle(page);
    const kart = await kutu(baslik);
    const ic = await baslik.evaluate((e) => {
      const c = getComputedStyle(e);
      return { sag: parseFloat(c.paddingRight) + parseFloat(c.borderRightWidth), sol: parseFloat(c.paddingLeft) + parseFloat(c.borderLeftWidth) };
    });
    if (g > 960) {
      const son = await kutu(baslik.locator(".eylemler .dugme").last());
      expect(Math.abs(son.x + son.width - (kart.x + kart.width - ic.sag))).toBeLessThanOrEqual(1);
    } else {
      const ilk = await kutu(baslik.locator(".eylemler .dugme").first());
      expect(Math.abs(ilk.x - (kart.x + ic.sol))).toBeLessThanOrEqual(1);
      for (const n of await baslik.locator(".eylemler .dugme-neden").all()) {
        const k = await metinKenari(n);
        expect(k.sol).toBeGreaterThanOrEqual(kart.x + ic.sol - 1);
        expect(k.sag).toBeLessThanOrEqual(kart.x + kart.width - ic.sag + 1);
      }
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(g);
  }
});

test("mobil (375 px) yayın önizleme ve akış göstergesi: sayfa yatay kaymaz, adım adları çakışmaz", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1/yayin");
  await expect(page.getByTestId("yayin-hedefi")).toBeVisible();
  await expect(page.locator(".tablo-sarici table")).toBeVisible();
  await fontlariBekle(page);
  // Tablo kendi kabında kayar; görsel gizli metinler dahil hiçbir şey sayfayı genişletmez.
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.screenshot({ path: `${EKRAN_DIZINI}/35-mobil-yayin.png`, fullPage: true });

  await page.goto("/gereksinimler/req-tpd-1");
  await expect(page.locator(".akis-ad").first()).toBeVisible();
  await fontlariBekle(page);
  expect(await akisAdCakismalari(page)).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

// DS-1: detay sayfasında akış kompakt şerittir — dar kapta 7x2'ye sarmak yerine tek satır kalır ve kendi
// içinde yatay kayar (sayfa kaymaz); şimdiki adım görünür alana getirilir.
test("akış göstergesi 1024 px (1280 ekran %125): kompakt şerit tek satır, kendi içinde kayar, adım adları çakışmaz; tamamlanmış AI adımı kesik kalır", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1");
  await expect(page.locator(".akis-ad").first()).toBeVisible();
  await fontlariBekle(page);
  expect(await akisAdCakismalari(page)).toEqual([]);
  expect(await page.locator(".akis ol").evaluate((e) => getComputedStyle(e).gridTemplateColumns.split(" ").length)).toBe(14);
  await expect(page.locator(".akis-kompakt")).toHaveCSS("overflow-x", "auto");
  await expect(page.locator('.akis-kompakt [aria-current="step"]')).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1024);
  // Kesik kenar regresyonu: tür dolgusu kenarın altına boyanmaz (background-clip: padding-box), kenar kesik kalır.
  const aiNo = page.locator(".akis-tamam.akis-tur-ai .akis-no").first();
  await expect(aiNo).toBeAttached();
  expect(await aiNo.evaluate((e) => [getComputedStyle(e).backgroundClip, getComputedStyle(e).borderTopStyle])).toEqual(["padding-box", "dashed"]);
  await page.screenshot({ path: `${EKRAN_DIZINI}/59-akis-1024.png` });

  await page.setViewportSize({ width: 1440, height: 900 });
  await expect.poll(() => page.locator(".akis ol").evaluate((e) => getComputedStyle(e).gridTemplateColumns.split(" ").length)).toBe(14);
  expect(await akisAdCakismalari(page)).toEqual([]);

  await page.goto("/yol-haritasi");
  const yhAi = page.locator('.yh-adim.yh-tamam[data-tur="ai"] .yh-no').first();
  await expect(yhAi).toBeVisible();
  expect(await yhAi.evaluate((e) => [getComputedStyle(e).backgroundClip, getComputedStyle(e).borderTopStyle])).toEqual(["padding-box", "dashed"]);
});

test("bilinmeyen sayfa: h1 başlığı var (axe page-has-heading-one)", async ({ page }) => {
  await girisYap(page, "analist");
  await page.goto("/yok-boyle");
  await expect(page.getByRole("heading", { name: "Sayfa bulunamadı", level: 1 })).toBeVisible();
  const sonuc = await new AxeBuilder({ page }).withRules(["page-has-heading-one"]).analyze();
  expect(sonuc.violations.map((v) => v.id)).toEqual([]);
});

// Detay sayfa iskeleti (DS-1): ana sekme şeridi ≥641 px'te üst çubuğun altında yapışkan; seçim `?sekme=`'de;
// eski bölüm çapası (`#bulgular`) ilgili sekmeyi açar ve bölüm şeridin altına gelir (WCAG 2.4.11). 390 px'te
// şerit kendi içinde kayar, sayfa yatay kaymaz; klavye ←/→ sekme değiştirir.
test("detay sekmeleri: yapışkan şerit, ?sekme= derin bağlantı, eski çapa, klavye; 390 px'te sayfa kaymaz", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1#bulgular");
  const liste = page.getByRole("tablist", { name: "Gereksinim bölümleri" });
  await expect(liste.getByRole("tab", { name: /^Tutarlılık/ })).toHaveAttribute("aria-selected", "true");
  const bolum = page.getByRole("region", { name: /Tutarlılık bulguları/ });
  await expect(bolum).toBeInViewport();
  await expect(page).toHaveURL(/\?sekme=tutarlilik#bulgular$/);
  // Kaydırınca şerit üst çubuğun altında kalır.
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect(liste).toBeInViewport();
  const ust = (await page.locator(".ust-cubuk").boundingBox())!;
  const serit = (await liste.boundingBox())!;
  expect(serit.y).toBeGreaterThanOrEqual(ust.y + ust.height - 1);
  // Klavye: ← önceki sekme (PO teyidi), adres güncellenir, odak sekmede.
  await liste.getByRole("tab", { name: /^Tutarlılık/ }).focus();
  await page.keyboard.press("ArrowLeft");
  const po = liste.getByRole("tab", { name: /^PO teyidi/ });
  await expect(po).toHaveAttribute("aria-selected", "true");
  await expect(po).toBeFocused();
  await expect(page).toHaveURL(/\?sekme=po-teyidi$/);
  await expect(page.getByRole("region", { name: "PO teyidi" })).toBeVisible();
  await expect(bolum).toBeHidden();
  // 390 px: şerit yatay kayar, sayfa kaymaz; özet kartı yığılır.
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(liste).toHaveCSS("overflow-x", "auto");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const h1 = (await page.getByRole("heading", { level: 1 }).boundingBox())!;
  const eylem = (await page.getByTestId("ozet-karti").locator(".eylemler .dugme").first().boundingBox())!;
  expect(eylem.y).toBeGreaterThan(h1.y + h1.height);
  await page.screenshot({ path: `${EKRAN_DIZINI}/36-mobil-detay-sekmeleri.png`, fullPage: true });
});

// ---------------------------------------------------------------- Faz 4

test("Faz 4 locator yolu: sunucu kırar → CI kırmızı → triage → mühendis onarım PR'ı → merge", async ({ page }) => {
  test.setTimeout(120_000);
  const hatalar = konsolHatalariniTopla(page);
  await girisYap(page, "sunucu");
  await page.getByRole("link", { name: "Demo kontrolleri" }).click();
  await expect(page.getByRole("heading", { name: "Demo kontrolleri", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "Buton kimliğini değiştir" }).click();
  await expect(page.getByRole("group", { name: "Buton kimliği değiştirme onayı" })).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/45-demo-kir-onay.png`, fullPage: true });
  await page.getByRole("button", { name: "Evet, buton kimliğini değiştir" }).click();
  const ilerleme = page.getByRole("list", { name: "Locator kırılması ilerlemesi" });
  await expect(ilerleme.getByRole("link", { name: "onarım önerisini aç" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("list", { name: "Demo olay günlüğü" })).toContainText("demo-admin bypass");
  await page.screenshot({ path: `${EKRAN_DIZINI}/46-demo-kir-ilerleme.png`, fullPage: true });
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();

  await girisYap(page, "muhendis");
  await page.goto("/hatalar/fail-2");
  await expect(page.getByTestId("triage-sinif")).toContainText("Karar kaynağı: otomatik kural");
  await page.getByRole("tab", { name: /^Kanıt/ }).click();
  await expect(page.getByRole("region", { name: "Locator yoklaması (locator-probe)" })).toContainText("commit eşleşiyor");
  await page.getByRole("tab", { name: /^Onarım/ }).click();
  await page.screenshot({ path: `${EKRAN_DIZINI}/47-triage-locator-oneri.png`, fullPage: true });
  await page.getByRole("button", { name: "Onarım PR'ı aç" }).click();
  const merge = page.getByRole("button", { name: "Onarımı onayla ve merge et" });
  await expect(merge).toBeEnabled({ timeout: 30_000 });
  await expect(page.getByRole("list", { name: "Onarım hattı" })).toContainText("3/3 geçti");
  await page.screenshot({ path: `${EKRAN_DIZINI}/48-onarim-pr-acik.png`, fullPage: true });
  await merge.click();
  await expect(page.getByText(/Onarım birleşti/)).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/49-onarim-birlesti.png`, fullPage: true });
  expect(hatalar).toEqual([]);
});

test("Faz 4 bug yolu: C3 defect → triage → TPD-5 mükerrer → testçi bağlar → Jira bağlantısı", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  await girisYap(page, "muhendis");
  await page.goto("/kod/scr-3?sekme=kirarak-dogrula");
  await expect(page.getByRole("button", { name: "Kırarak doğrula" })).toBeDisabled();
  await page.getByRole("tab", { name: /^Pull request/ }).click();
  await page.getByRole("link", { name: "Triage sonucu ve bug taslağı" }).click();
  await expect(page.getByTestId("triage-sinif")).toContainText("Ürün hatası");
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();

  await girisYap(page, "testci");
  await page.goto("/hatalar/fail-4");
  await page.getByRole("link", { name: "Bug taslağına git" }).click();
  // Bug taslağı detayı sekmeli (DS-1): adaylar "Olası mükerrerler" sekmesinde.
  await page.getByRole("tab", { name: /^Olası mükerrerler/ }).click();
  const aday = page.getByRole("list", { name: "Mükerrer adayları" }).getByRole("listitem").first();
  await expect(aday).toContainText("yüksek olasılık");
  await expect(aday).toContainText("AI gerekçesi");
  await expect(page.getByText("canlı değerlendirme bekliyor").first()).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/50-bug-mukerrer-tpd5.png`, fullPage: true });
  await aday.getByRole("button", { name: "TPD-5 kaydına bağla" }).click();
  const sonuc = page.getByTestId("yayin-sonucu");
  await expect(sonuc).toContainText("kaydına bağlandı");
  await expect(sonuc.getByRole("link")).toHaveAttribute("href", /\/browse\/TPD-5$/);
  await page.screenshot({ path: `${EKRAN_DIZINI}/51-bug-baglandi.png`, fullPage: true });
  expect(hatalar).toEqual([]);
});

test("Faz 5: PO TPD-1'e ölçülmüş baz değer girer → Kontrol Kulesi kazancı yalnız o story'den; yol haritası", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  // 012 rol/yetki: baz değeri PO girer (core `baseline.manage` yalnız PO); analist yalnız görür.
  await girisYap(page, "po");
  // Ölçüm girilmeden önce case review özeti kazanç göstermez (baz değer uydurulmaz).
  await page.goto("/gereksinimler/req-tpd-1/caseler?sekme=olculer");
  await expect(page.getByTestId("case-baz")).toContainText("Ölçülmedi");
  await expect(page.getByTestId("case-kazanc")).toHaveText("—");
  await expect(page.getByText(/F0 ölçümü/)).toHaveCount(0);
  await page.goto("/gereksinimler/req-tpd-1");
  const kart = page.getByRole("region", { name: "Manuel baz değer" });
  await expect(kart.getByText("Ölçülmedi", { exact: true })).toBeVisible();
  await kart.getByRole("button", { name: "Ölçüm gir" }).click();
  await kart.getByLabel("Dakika").fill("45");
  await kart.getByRole("button", { name: "Kaydet" }).click();
  await expect(kart.getByRole("alert")).toContainText("Ölçüm notu gerekli");
  await kart.getByLabel("Ölçüm notu (kim, nasıl ölçtü)").fill("İsmail, F0 haftası, kronometre");
  await kart.getByRole("checkbox").check();
  await kart.screenshot({ path: `${EKRAN_DIZINI}/53-baz-deger-formu.png` });
  await kart.getByRole("button", { name: "Kaydet" }).click();
  await expect(kart.getByTestId("baz-deger-sure")).toHaveText("45 dk 00 sn");
  await expect(kart.getByText("Ölçüm", { exact: true })).toBeVisible();
  await kart.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${EKRAN_DIZINI}/54-baz-deger-olcum.png`, fullPage: true });
  // Case review özeti: baz değer "Ölçüm" etiketli, girenin adıyla.
  await page.goto("/gereksinimler/req-tpd-1/caseler?sekme=olculer");
  await expect(page.getByTestId("case-baz")).toContainText("45 dk 00 sn");
  await expect(page.getByTestId("case-baz")).toContainText("Ölçüm");
  await expect(page.getByTestId("case-baz-aciklama")).toContainText("ölçüm · Cengizhan Gunaydin · PO"); // YD-05: kişi görünen adıyla
  await page.getByRole("button", { name: "Çıkış" }).click();

  await girisYap(page, "sunucu");
  // IA-19 (1ccd1ee9): hazırlık kazancı "Hız ve maliyet" sekmesinde; oran yoksa yüzde kutusu çizilmez, neden
  // "Ölçülmeyenler" satırında.
  await page.goto("/kontrol-kulesi?bolum=hiz-maliyet");
  // Örnek veri REPLAY: ölçüm girilse de yüzde yok (yalnız review; verimlilik iddiası değil).
  await expect(page.getByTestId("hazirlik-kazanci")).toHaveCount(0);
  await expect(page.getByTestId("olculmeyen-Hazırlık kazancı")).toContainText("REPLAY çıktılarında AI süresi ölçülmez");
  await expect(page.getByTestId("hazirlik-TPD-1")).toContainText("REPLAY: yalnız review");
  await expect(page.getByTestId("hazirlik-TPD-1")).toContainText("Ölçüm");
  await page.getByRole("heading", { name: "Hazırlık süresi (story bazında)" }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${EKRAN_DIZINI}/55-kontrol-kulesi-kazanc.png`, fullPage: true });

  await page.goto("/yol-haritasi");
  await expect(page.getByTestId("yh-mod")).toContainText("REPLAY");
  await expect(page.getByTestId("yh-adim-1")).toHaveAttribute("data-hal", "tamam");
  await page.screenshot({ path: `${EKRAN_DIZINI}/52-yol-haritasi.png`, fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload();
  await expect(page.getByRole("list", { name: "14 adımlı demo akışı" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: `${EKRAN_DIZINI}/56-mobil-yol-haritasi.png`, fullPage: true });
  expect(hatalar).toEqual([]);
});

test("v3 case review (req-ft-2) axe: ciddi ihlal yok; özellik listesi definition-list kuralına uyar (UX B4)", async ({ page }) => {
  test.setTimeout(120_000);
  await girisYap(page, "analist");
  for (const genislik of [1440, 390]) {
    await page.setViewportSize({ width: genislik, height: 900 });
    await page.goto("/gereksinimler/req-ft-2/caseler");
    await page.locator("details.case-ayrinti").first().waitFor();
    await page.evaluate(() => document.querySelectorAll("details.case-ayrinti").forEach((d) => ((d as HTMLDetailsElement).open = true)));
    await expect(page.getByTestId("case-v3").first()).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "Yükleniyor" })).toHaveCount(0);
    await fontlariBekle(page);
    const sonuc = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    const ciddi = sonuc.violations
      .filter((x) => x.impact === "serious" || x.impact === "critical")
      .map((v) => `${genislik}px ${v.id} → ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
    expect(ciddi).toEqual([]);
    const liste = sonuc.violations.filter((x) => x.id === "definition-list" || x.id === "aria-allowed-role").map((v) => v.id);
    expect(liste).toEqual([]);
  }
});

test("015 yeni case formu ve asistan taslağı axe: ciddi ihlal yok (geniş ve dar ekran); kayıt sonrası 'Elle yazıldı'", async ({ page }) => {
  test.setTimeout(120_000);
  const hatalar = konsolHatalariniTopla(page);
  await girisYap(page, "testci");
  for (const genislik of [1440, 390]) {
    await page.setViewportSize({ width: genislik, height: 900 });
    await page.goto("/gereksinimler/req-tpd-1/caseler?yeni=1");
    const form = page.getByRole("form", { name: "Yeni case formu" });
    await expect(form).toBeVisible();
    const panel = page.getByTestId("case-asistani");
    await panel.getByLabel("Talimat").fill("Yanlış kupon kodu girilince sipariş reddedilsin");
    await panel.getByRole("button", { name: "Asistana gönder" }).click();
    await expect(form.getByLabel(/^Başlık/)).toHaveValue("Yanlış kupon kodu girilince sipariş reddedilsin", { timeout: 15_000 });
    // Hata özeti de denetlensin: başlık silinip kaydedilir.
    await form.getByLabel(/^Başlık/).fill("");
    await form.getByRole("button", { name: "Case'i kaydet" }).click();
    await expect(page.getByTestId("yeni-case-hata-ozeti")).toBeVisible();
    await fontlariBekle(page);
    await page.screenshot({ path: `${EKRAN_DIZINI}/015-yeni-case-${genislik}.png`, fullPage: true });
    const sonuc = await new AxeBuilder({ page }).include('[data-testid="yeni-case"]').withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    const ciddi = sonuc.violations
      .filter((x) => x.impact === "serious" || x.impact === "critical")
      .map((v) => `${genislik}px ${v.id} → ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
    expect(ciddi).toEqual([]);
  }
  const form = page.getByRole("form", { name: "Yeni case formu" });
  await form.getByLabel(/^Başlık/).fill("Yanlış kupon kodu girilince sipariş reddedilir");
  await form.getByRole("button", { name: "Case'i kaydet" }).click();
  await expect(form).toHaveCount(0);
  await expect(page.getByTestId("elle-yazildi-rozeti").first()).toBeVisible();
  expect(hatalar).toEqual([]);
});

test("012 demo adım 2–3: PO ızgarada AI sınır hatasını görür → değişiklik iste → analist `< 750` → PO onaylar → AI'ın C6 hatası engellenir → Test Uzmanı istisnayla kabul eder", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  await girisYap(page, "po");
  await page.goto("/gereksinimler/req-tpd-1/karar-tablolari");
  let t2 = page.getByRole("region", { name: /T2 · Minimum sipariş/ });
  await expect(t2.getByText("PO onayı bekliyor")).toBeVisible();
  // Sınır örnekleri açık: 750,00 eşik satırında AI'ın `<= 750` taslağı "uyarı görünür" der; story "altında" der.
  const esik = t2.locator("tr[data-esik='true']").filter({ hasText: /^yanlış750/ });
  await expect(esik).toContainText("uyarı görünür");
  await expect(esik).toContainText("AC3:");
  await tamSayfaUstten(page, `${EKRAN_DIZINI}/71-karar-tablosu-po-sinir-hatasi.png`);
  await t2.getByRole("button", { name: "Değişiklik iste" }).click();
  await t2.getByLabel("Değişiklik gerekçesi").fill("AC3 'altında' diyor; tam 750,00 TL'de uyarı olmamalı.");
  await t2.getByRole("button", { name: "Değişiklik isteğini gönder" }).click();
  await expect(t2.getByText("PO değişiklik istedi")).toBeVisible();
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();

  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1/karar-tablolari");
  await t2.getByRole("button", { name: "Düzenle" }).click();
  await t2.getByRole("group", { name: "Satır R2" }).getByLabel("Koşul").fill("sepet_tutari < 750");
  await t2.getByRole("button", { name: "Kaydet" }).click();
  await expect(t2.getByTestId("kt-duzenleyici")).toHaveCount(0);
  await expect(t2.getByTestId("kt-ai-ozgun")).toContainText("AI taslağında: sepet_tutari <= 750");
  await t2.getByRole("button", { name: "PO onayına gönder" }).click();
  await expect(t2.getByText("PO onayı bekliyor")).toBeVisible();
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();

  await girisYap(page, "po");
  await page.goto("/gereksinimler/req-tpd-1/karar-tablolari");
  t2 = page.getByRole("region", { name: /T2 · Minimum sipariş/ });
  await expect(t2.locator("tr[data-esik='true']").filter({ hasText: /^yanlış750/ })).toContainText("uyarı görünmez");
  await t2.getByRole("button", { name: "PO olarak onayla" }).click();
  await expect(t2.getByText("Onaylı", { exact: true })).toBeVisible();
  await expect(t2.getByTestId("kt-onay")).toContainText("PO onayı:");
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();

  // 012 rol modeli: kapı Test Uzmanının kabulünde ("Kabul et"); Analist son onayında yeniden uygulanır.
  await girisYap(page, "testci");
  await page.goto("/gereksinimler/req-tpd-1/caseler");
  const c6 = page.getByRole("article", { name: /minimum tutara eşit toplamda/ });
  await expect(c6.getByText("Tabloyla uyuşmuyor ✗")).toBeVisible();
  await expect(c6.getByRole("button", { name: "Kabul et", exact: true })).toBeDisabled();
  await expect(c6.locator(".dugme-neden").filter({ hasText: "gerekçeli istisna olmadan onaylanamaz" })).toBeVisible();
  await page.screenshot({ path: `${EKRAN_DIZINI}/72-case-tablo-uyusmazligi.png`, fullPage: true });
  // V10: iki yol; "Case doğru, istisnayla onayla" gerekçe ister (≥ 20 karakter, ≥ 10 harf).
  await expect(c6.getByTestId("oracle-tablo-yanlis")).toBeVisible();
  await c6.getByRole("button", { name: "Case doğru, istisnayla onayla" }).click();
  const gerekce = c6.getByLabel("İstisna gerekçesi");
  await expect(gerekce).toBeFocused();
  await gerekce.fill("PO ile görüşüldü: 750,00 TL sınırı dahil kabul edildi.");
  await c6.getByTestId("istisna-formu").getByRole("button", { name: "Case doğru, istisnayla onayla" }).click();
  await expect(c6.getByTestId("oracle-istisna")).toContainText("PO ile görüşüldü");
  await expect(c6.getByTestId("case-karar-kilit")).toBeVisible();
  await page.getByRole("button", { name: "Çıkış" }).click();
  await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();

  // Analist son onayı: aynı tür + tablo kümesiyle verilmiş istisna yeniden gerekçe istemez.
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1/caseler");
  const c6b = page.getByRole("article", { name: /minimum tutara eşit toplamda/ });
  await expect(c6b.getByTestId("oracle-kapi")).toHaveAttribute("data-tur", "sakli");
  await c6b.getByRole("button", { name: "Onayla", exact: true }).click();
  await expect(c6b.getByTestId("case-karar-kilit")).toContainText("Analist onayladı");
  expect(hatalar).toEqual([]);
});

test("012 mobil (390 px) karar tabloları: sayfa ve düzenleyici yatay taşmaz", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await girisYap(page, "analist");
  await page.goto("/gereksinimler/req-tpd-1/karar-tablolari");
  const t2 = page.getByRole("region", { name: /T2 · Minimum sipariş/ });
  await expect(t2).toBeVisible();
  await fontlariBekle(page);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  // T2 PO onayı bekler (u2 N2): analist geri çekip düzenler.
  await t2.getByRole("button", { name: "Geri çek" }).click();
  await t2.getByRole("button", { name: "Düzenle" }).click();
  await t2.getByText("Örnekle dene").click();
  await expect(t2.getByTestId("kt-duzenleyici")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: `${EKRAN_DIZINI}/73-mobil-karar-tablosu-duzenleyici.png`, fullPage: true });
});

// 011 üretim dili: Kod üretimi dil seçicisi (algılanan → elle seçim → doğrulanmamış uyarı) ve
// doğrulanmamış script detayı (indirme). Ekran görüntüleri açık temada 1440 ve 390 px:
// e2e/ekranlar/dil/ (gitignore). 390 px'te sayfa yatay kaymaz.
test("011: dil seçici, doğrulanmamış dil uyarısı ve doğrulanmamış script (1440 ve 390 px, açık tema)", async ({ page }) => {
  const DIL_DIZINI = `${EKRAN_DIZINI}/dil`;
  mkdirSync(DIL_DIZINI, { recursive: true });
  const hatalar = konsolHatalariniTopla(page);
  await page.addInitScript(() => {
    localStorage.setItem("tp-tema-v", "2");
    localStorage.setItem("tp-tema", "acik");
    // 014 (8452d613): değerlendirilmemiş dil artık seçilemez ("Yakında"); 011 doğrulanmamış C#/Python hattı
    // yalnız 014 öncesi core'u taklit eden örnek veri senaryosunda.
    sessionStorage.setItem("tp-mock-senaryo", "eski-dogrulanmamis");
  });
  const kaymaYok = async () =>
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  for (const genislik of [1440, 390]) {
    await page.setViewportSize({ width: genislik, height: 900 });
    await girisYap(page, "muhendis");
    await page.goto("/kod");
    const dil = page.getByRole("group", { name: "Dil" });
    await expect(dil.getByRole("radio", { name: "TypeScript" })).toBeChecked();
    await expect(page.getByTestId("dil-notu")).toHaveText("TypeScript repodan algılandı (9 elle yazılmış test dosyası).");
    await kaymaYok();
    await page.screenshot({ path: `${DIL_DIZINI}/01-kod-algilandi-${genislik}.png`, fullPage: true, animations: "disabled" });
    // Klavye: ok tuşlarıyla Python'a (TypeScript → Java → C# → Python).
    await dil.getByRole("radio", { name: "TypeScript" }).focus();
    for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
    await expect(dil.getByRole("radio", { name: "Python" })).toBeChecked();
    await expect(page.getByTestId("dogrulanmamis-dil-uyarisi")).toContainText("Kod derlenmez ve koşulmaz; PR açılmaz.");
    await page.getByRole("checkbox", { name: /Kampanyasız siparişte minimum tutarın altında/ }).check();
    await expect(page.getByRole("button", { name: "Seçilenler için kod üret (1) · Python" })).toBeEnabled();
    await kaymaYok();
    await page.screenshot({ path: `${DIL_DIZINI}/02-kod-dogrulanmamis-secili-${genislik}.png`, fullPage: true, animations: "disabled" });
    const sonuc = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(sonuc.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
    await page.getByRole("button", { name: "Algılanana dön (TypeScript)" }).click();
    await expect(page.getByTestId("dogrulanmamis-dil-uyarisi")).toHaveCount(0);
    // Android: tek dil (Java), salt bilgi.
    await page.getByRole("group", { name: "Hedef platform" }).getByText("Android", { exact: true }).click();
    await expect(page.getByTestId("dil-bilgi")).toContainText("bu platformda tek dil");
    await page.screenshot({ path: `${DIL_DIZINI}/03-kod-android-tek-dil-${genislik}.png`, fullPage: true, animations: "disabled" });

    await page.goto("/kod/scr-py");
    const bant = page.getByTestId("dogrulanmamis-bandi");
    await expect(bant).toContainText("Doğrulanmamış kod: Python (pytest + pytest-playwright)"); // 014 çatı adı
    await expect(page.getByRole("button", { name: "Merge et" })).toHaveCount(0);
    const indirme = page.waitForEvent("download");
    await bant.getByRole("button", { name: "Kodu indir" }).click();
    const d = await indirme;
    expect(d.suggestedFilename()).toMatch(/^test_tpd_1_c8_[0-9a-f]{8}\.py$/);
    expect(readFileSync(await d.path(), "utf8")).toContain("def test_tpd_1_c8_");
    await kaymaYok();
    await page.screenshot({ path: `${DIL_DIZINI}/04-script-dogrulanmamis-${genislik}.png`, fullPage: true, animations: "disabled" });

    await page.goto("/kod/scr-java?sekme=kontrol");
    await expect(page.getByRole("list", { name: "Yerel kontrol adımları" })).toContainText("Playwright (Java)");
    await kaymaYok();
    await page.screenshot({ path: `${DIL_DIZINI}/05-script-web-java-${genislik}.png`, fullPage: true, animations: "disabled" });
    await page.getByRole("button", { name: "Çıkış" }).click();
    await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();
  }
  expect(hatalar).toEqual([]);
});

test("011 tur 2: dil algılanamadı, dil çakışması ve Otomasyon sütunu liste sınırı (1440 ve 390 px)", async ({ page }) => {
  const hatalar = konsolHatalariniTopla(page);
  const kaymaYok = async () =>
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  // D-4 (tur 3): senaryo belgeden ÖNCE kurulur (addInitScript; son eklenen kazanır) ve mevcut belgeye de
  // yazılır; ilk istekler senaryosuz yola düşmez. Ardından etkin olduğu doğrulanır.
  const senaryo = async (ad: string) => {
    await page.addInitScript((x) => sessionStorage.setItem("tp-mock-senaryo", x), ad);
    await page.evaluate((x) => sessionStorage.setItem("tp-mock-senaryo", x), ad);
  };
  const senaryoEtkin = async (ad: string) =>
    expect.poll(() => page.evaluate(() => sessionStorage.getItem("tp-mock-senaryo"))).toBe(ad);
  for (const genislik of [1440, 390]) {
    await page.setViewportSize({ width: genislik, height: 900 });
    await girisYap(page, "muhendis");
    await senaryo("depo-okunamadi");
    await page.goto("/kod");
    await senaryoEtkin("depo-okunamadi");
    await expect(page.getByTestId("dil-notu")).toHaveText("Depo okunamadığı için dil algılanamadı; varsayılan: TypeScript. Dili elle seçebilirsiniz.");
    // Depo okunamadı nedeni seçenek kutularında tekrarlanmaz; notta bir kez.
    await expect(page.getByRole("group", { name: "Dil" }).getByTestId("secenek-neden")).toHaveCount(0);
    await kaymaYok();

    await senaryo("uzun-gecmis");
    await page.goto("/kod");
    await page.getByRole("checkbox", { name: /TPD-13/ }).check();
    await page.getByRole("button", { name: "Seçilenler için kod üret (1)" }).click();
    await expect(page.getByTestId("dil-cakismasi")).toContainText("silen bir PR'ı merge edin");
    await page.getByRole("checkbox", { name: /TPD-10/ }).check();
    await page.getByRole("checkbox", { name: /minimum tutarın altında/ }).check();
    await page.getByRole("button", { name: "Seçilenler için kod üret (3)" }).click();
    await expect(page.getByTestId("uretim-atlananlar")).toContainText("2 case için üretim başlamadı");
    await kaymaYok();
    const sonuc = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    expect(sonuc.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);

    await page.goto("/caseler");
    await expect(page.getByTestId("otomasyon-bilinmiyor").first()).toBeVisible();
    await kaymaYok();
    await senaryo("");
    await page.goto("/caseler");
    await expect(page.getByTestId("otomasyon-pr").first()).toBeVisible();
    await page.getByTestId("otomasyon-pr").first().click();
    await expect(page).toHaveURL(/\/kod\/scr-[^#]+#pr$/);
    // D-2 (tur 3): PR kartı veri gelince çizilir; çapa ona kaydırır ve odak verir.
    await expect(page.locator("#pr")).toBeInViewport();
    await expect(page.locator("#pr")).toBeFocused();
    await page.getByRole("button", { name: "Çıkış" }).click();
    await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();
  }
  expect(hatalar).toEqual([]);
});

// YD-01 / CL-01 regresyonu (geometri): düğmesi olmayan rolde eylem grubunda yalnız "Bu adım <Rol> rolünde: … bekleniyor"
// notu kalınca not 0–8 px genişliğe eziliyor, metin harf harf dikey akıyordu. Her rol × detay/liste sayfası × genişlikte
// görünür her pasiflik/rol notu okunur genişlikte (≥ 120 px ya da kabının tamamı) ve makul yükseklikte kalmalı.
test("düğmesiz eylem grubunda 'kimi bekliyoruz' notu ezilmez (her rol, 1440/960/390)", async ({ page }) => {
  test.setTimeout(600_000);
  const yollar = [
    "/gereksinimler",
    "/gereksinimler/req-tpd-1",
    "/gereksinimler/req-ft-1",
    "/gereksinimler/req-tpd-1/caseler",
    "/gereksinimler/req-tpd-1/karar-tablolari",
    "/kod/scr-2",
    "/kod/scr-3",
    "/kosular/run-107",
    "/hatalar/fail-2",
    "/hatalar/fail-1",
    "/bug-taslaklari/bug-1",
  ];
  const ezikler: string[] = [];
  for (const rol of ["muhendis", "sunucu", "po", "testci", "denetci", "gelistirici", "izleyici", "analist"]) {
    await girisYap(page, rol);
    for (const yol of yollar) {
      for (const genislik of [1440, 960, 390]) {
        await page.setViewportSize({ width: genislik, height: 900 });
        await page.goto(yol);
        await expect(page.getByRole("heading", { level: 1 }).or(page.getByText("Bu ekran için yetkiniz yok.")).first()).toBeVisible();
        await expect(page.getByRole("status").filter({ hasText: "Yükleniyor" })).toHaveCount(0);
        const kotu = await page.evaluate(() =>
          [...document.querySelectorAll<HTMLElement>(".dugme-neden")]
            .filter((e) => e.offsetParent !== null && (e.textContent ?? "").trim().length > 20)
            .map((e) => ({ r: e.getBoundingClientRect(), kap: e.parentElement!.closest(".eylemler, .satir-ogeler, .kart")?.getBoundingClientRect(), t: e.textContent!.trim().slice(0, 40) }))
            .filter(({ r, kap }) => (r.width < 120 && (!kap || r.width < kap.width - 1)) || r.height > 160)
            .map(({ r, t }) => `${Math.round(r.width)}×${Math.round(r.height)} "${t}"`),
        );
        for (const k of kotu) ezikler.push(`${rol} ${yol} @${genislik}: ${k}`);
      }
    }
    await page.getByRole("button", { name: "Çıkış" }).click();
    await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();
  }
  expect(ezikler).toEqual([]);
});

test("B4 (tur 3): Kod üretimi aday listesi dil seçenekleri yüklenince kaymaz (platform değişimi ve sayfaya dönüş; 1440 ve 390 px)", async ({ page }) => {
  // Her DOM değişiminde aday başlığının konumu kaydedilir; "yükleniyor" iskeleti ile yüklenmiş seçici
  // arasında başlık yeri değişmemeli (layout shift = 0).
  await page.addInitScript(() => {
    const w = window as unknown as { __b4: number[] };
    w.__b4 = [];
    new MutationObserver(() => {
      const h = document.querySelector(".kod-aday-baslik h3");
      if (h) w.__b4.push(h.getBoundingClientRect().top + window.scrollY);
    }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
  });
  const konumlar = async () => {
    const k = await page.evaluate(() => (window as unknown as { __b4: number[] }).__b4.splice(0));
    return [...new Set(k.map((x) => Math.round(x * 10) / 10))];
  };
  const platformlar = page.getByRole("group", { name: "Hedef platform" });
  for (const genislik of [1440, 390]) {
    await page.setViewportSize({ width: genislik, height: 900 });
    await girisYap(page, "muhendis");
    // İlk ziyaret: dil alanı bu genişlikte ölçülür (ilk kez görülen birleşimde iskelet yapısal tahmindir).
    await page.goto("/kod");
    await expect(page.getByTestId("dil-notu")).toBeVisible();
    await expect(page.getByTestId("dil-yukleniyor")).toHaveCount(0);
    await konumlar();
    // Platform değişimi (yeni platform ilk kez) ve geri dönüş: dönüşte kayma yok.
    await platformlar.getByText("Android", { exact: true }).click();
    await expect(page.getByTestId("dil-yukleniyor")).toHaveCount(0);
    await konumlar();
    await platformlar.getByText("Web", { exact: true }).click();
    await expect(page.getByTestId("dil-notu")).toBeVisible();
    await expect(page.getByTestId("dil-yukleniyor")).toHaveCount(0);
    expect(await konumlar()).toHaveLength(1);
    await platformlar.getByText("Android", { exact: true }).click();
    await expect(page.getByTestId("dil-yukleniyor")).toHaveCount(0);
    expect(await konumlar()).toHaveLength(1);
    // Sayfaya yeniden giriş: başlık ilk çizildiği yerde kalır.
    await page.goto("/kod");
    await expect(page.getByTestId("dil-notu")).toBeVisible();
    await expect(page.getByTestId("dil-yukleniyor")).toHaveCount(0);
    await page.waitForTimeout(300);
    expect(await konumlar()).toHaveLength(1);
    if (genislik === 1440) {
      await page.getByRole("button", { name: "Çıkış" }).click();
      await expect(page.getByRole("heading", { name: "Oturum aç" })).toBeVisible();
    }
  }
});

test("B29 (tur 3): asistan paneli açıkken üst çubuğun rol menüsü panelin üstünde", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await girisYap(page, "testci");
  await page.goto("/gereksinimler");
  await page.getByRole("button", { name: "Asistanı aç", exact: true }).click();
  await expect(page.getByTestId("asistan-paneli")).toBeVisible();
  // Örnek veride oturum tek rollü (seçici çizilmez): RolSecici'nin `katmanli` menüsüyle aynı yapı (gövdenin
  // çocuğu, aynı sınıflar, düğmenin altındaki konum) kurulur; panelle örtüşen noktada en üstteki öğe menü olmalı.
  const sonuc = await page.evaluate(() => {
    const menu = document.createElement("div");
    menu.className = "rol-secici-menu rol-secici-menu-katmanli";
    menu.setAttribute("role", "menu");
    Object.assign(menu.style, { top: "62px", right: "16px", height: "200px" });
    menu.textContent = "Rolleriniz";
    document.body.appendChild(menu);
    const p = document.querySelector('[data-testid="asistan-paneli"]')!.getBoundingClientRect();
    const m = menu.getBoundingClientRect();
    const ust = document.elementFromPoint(Math.max(p.left, m.left) + 5, Math.max(p.top, m.top) + 20);
    return { ortusuyor: m.right > p.left && m.bottom > p.top, menuUstte: !!ust && menu.contains(ust), bilgi: JSON.stringify({ p, m, ust: ust?.className }) };
  });
  expect(sonuc.ortusuyor, sonuc.bilgi).toBe(true);
  expect(sonuc.menuUstte, sonuc.bilgi).toBe(true);
});
