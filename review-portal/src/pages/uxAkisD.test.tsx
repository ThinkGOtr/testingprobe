// UX denetimi (iş akışı) şerit D: IA-13 Kod üretimi nedenleri, IA-15 Koşular (sayfalama, başarısız
// test adı, kasıtlı kırma varsayılan gizli, boş durum), IA-19 Kontrol Kulesi (boş proje kartı).
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Rotalar } from "../App";
import { yapilandir } from "../api/http";
import type { Script } from "../api/types";
import { OturumProvider } from "../auth";
import { BildirimProvider } from "../components/Bildirim";
import { scriptUyarla } from "../api/uyumDemoB";
import { acikDefectMi, dikkatNedeni, eskiHataMi, ilkCumle, scriptGrubu } from "../lib/kodDikkat";
import { basarisizAdi, BasarisizOzetSatiri, KOSU_SAYFA } from "./Kosular";
import { kuleBosMu, platformDagilimi } from "./KontrolKulesi";

const OPENAPI = { paths: Object.fromEntries(["/auth/me", "/runs", "/runs/{run_id}", "/events"].map((p) => [p, { get: {} }])) };

/** Yalnız GET yanıtları; `/runs` sorgusu (offset) çağrılarda kayıtlıdır. */
function sahteCore(runs: (offset: number) => unknown[], sorgular: URLSearchParams[] = []) {
  return vi.fn().mockImplementation((url: string) => {
    const j = (status: number, govde: unknown) => Promise.resolve(new Response(JSON.stringify(govde), { status, headers: { "Content-Type": "application/json" } }));
    if (url === "/api/openapi.json") return j(200, OPENAPI);
    if (url === "/api/auth/me") return j(200, { id: "u1", kullanici_adi: "muhendis", rol: "engineer" });
    const [yol, q = ""] = url.replace(/^\/api/, "").split("?");
    if (yol === "/runs") {
      const p = new URLSearchParams(q);
      sorgular.push(p);
      return j(200, runs(Number(p.get("offset") ?? 0)));
    }
    return j(404, { detail: "Not Found" });
  });
}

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

const kosu = (i: number, ek: Record<string, unknown> = {}) => ({
  id: `${String(i).padStart(8, "0")}-0770-4afb-9f58-c9d437cf659d`,
  tetik: "nightly",
  kaynak: "local",
  commit: "abc1234",
  pr_no: null,
  durum: "passed",
  baslangic: "2026-11-18T02:00:00+00:00",
  sure_ms: 1000,
  toplam: 2,
  gecen: 2,
  basarisiz: 0,
  flaky: 0,
  atlanan: 0,
  break_campaign: false,
  script_id: null,
  saglik_hatasi: null,
  ...ek,
});

describe("IA-15 Koşular", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("başarısız koşu satırında test adı, sınıf ve Triage bağlantısı; kasıtlı kırma varsayılan gizli; sayfalama", async () => {
    yapilandir({ mockZorunlu: false, mockOtomatik: false, yetenekKesfi: true });
    const sorgular: URLSearchParams[] = [];
    const ilkSayfa = [
      kosu(1, {
        durum: "failed",
        gecen: 1,
        basarisiz: 1,
        basarisiz_ozet: [{ test_adi: "TPD-1 › 7 adet → 1 bedava", case_ref: "TPD-1·C10", failure_id: "f-1", sinif: "unknown" }],
      }),
      kosu(2, { tetik: "break_verify", break_campaign: true, durum: "failed", basarisiz: 1 }),
      ...Array.from({ length: KOSU_SAYFA - 2 }, (_, i) => kosu(i + 3)),
    ];
    vi.stubGlobal("fetch", sahteCore((o) => (o === 0 ? ilkSayfa : [kosu(999)]), sorgular));
    const u = userEvent.setup();
    uygulama("/kosular");
    const ozet = await screen.findByTestId("kosu-basarisiz-ozet");
    expect(ozet).toHaveTextContent("1 başarısız: TPD-1·C10 (Belirsiz) Triage");
    expect(within(ozet).getByRole("link", { name: "TPD-1·C10 triage sonucu" })).toHaveAttribute("href", "/hatalar/f-1");
    // Kırma koşusu varsayılan gizli; kutu işaretlenince görünür.
    expect(screen.getByText(`${KOSU_SAYFA - 1}/${KOSU_SAYFA} koşu (daha eskileri var)`)).toBeInTheDocument();
    const kirma = screen.getByRole("checkbox", { name: /Kasıtlı kırma koşularını göster/ });
    expect(kirma).not.toBeChecked();
    await u.click(kirma);
    expect(await screen.findByText(`${KOSU_SAYFA}/${KOSU_SAYFA} koşu (daha eskileri var)`)).toBeInTheDocument();
    // Süzgeç varken "temizle" görünür ve süzgeci kaldırır.
    await u.click(screen.getByRole("button", { name: "Süzgeçleri temizle" }));
    expect(await screen.findByText(`${KOSU_SAYFA - 1}/${KOSU_SAYFA} koşu (daha eskileri var)`)).toBeInTheDocument();
    // CL-04: numaralı sayfalama (25/sayfa); "daha eski" sunucu yüklemesi yalnız son sayfada.
    const sayfalar = screen.getByRole("navigation", { name: "Sayfalar" });
    expect(sayfalar).toHaveTextContent(`1–25 / ${KOSU_SAYFA - 1} koşu`);
    expect(screen.queryByTestId("kosu-sayfalama")).toBeNull();
    await u.click(within(sayfalar).getByRole("button", { name: "Sonraki" }));
    expect(screen.getByRole("navigation", { name: "Sayfalar" })).toHaveTextContent(`26–${KOSU_SAYFA - 1} / ${KOSU_SAYFA - 1} koşu`);
    // Daha eski sayfa offset ile istenir ve listeye eklenir.
    await u.click(screen.getByRole("button", { name: `Daha eski ${KOSU_SAYFA} koşuyu yükle` }));
    await waitFor(() => expect(sorgular.some((q) => q.get("offset") === String(KOSU_SAYFA))).toBe(true));
    expect(await screen.findByText(`${KOSU_SAYFA}/${KOSU_SAYFA + 1} koşu`)).toBeInTheDocument();
    expect(screen.queryByTestId("kosu-sayfalama")).toBeNull();
  });

  it("boş durum: ne olacak + kim + bağlantı", async () => {
    yapilandir({ mockZorunlu: false, mockOtomatik: false, yetenekKesfi: true });
    vi.stubGlobal("fetch", sahteCore(() => []));
    uygulama("/kosular");
    expect(await screen.findByText("Henüz koşu yok.")).toBeInTheDocument();
    expect(screen.getByText(/main'e birleşince CI'da başlar \(Otomasyon Mühendisi\)/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Kod üretimine git" })).toHaveAttribute("href", "/kod");
  });

  it("testler koşmadıysa nedeni tek satır; ad kısaltması", () => {
    render(<BasarisizOzetSatiri k={{ durum: "error", basarisiz: 0, toplam: 0, saglik_hatasi: "Uygulama ayağa kalkmadı" }} />);
    expect(screen.getByTestId("kosu-basarisiz-ozet")).toHaveTextContent("Testler koşmadı: Uygulama ayağa kalkmadı");
    expect(basarisizAdi({ test_adi: "Sepet › 7 adet → 1 bedava", case_ref: null, failure_id: null, sinif: null })).toBe("7 adet → 1 bedava");
  });
});

const script = (ek: Partial<Script>): Script => ({ id: "s1", durum: "merged", engel: null, yerel_sinif: null, mode: "live", failure_id: null, hata: null, ...ek }) as Script;

describe("IA-13 Kod üretimi: dikkat nedeni ve grup", () => {
  it("insana düşen: neden + doğru eylem; defect adayı triage'a; REPLAY-MISS ve ortam yeniden üretime", () => {
    const eksik = dikkatNedeni(script({ durum: "blocked", engel: { tur: "missing_method", neden: "S4: page object'te eksik metot. Ayrıntı." } }))!;
    expect(eksik.metin).toBe("İnsana düştü: page object'te eksik metot");
    // CL-07: "S4:" kodu ve başlığı tekrarlayan ayrıntı atılır.
    expect(eksik.ayrinti).toBeNull();
    const ek = dikkatNedeni(script({ durum: "blocked", engel: { tur: "missing_method", neden: "S4: page object'te eksik metot — CartPage.bedavaAdet yok. Devam." } }))!;
    expect(ek.ayrinti).toBe("CartPage.bedavaAdet yok.");
    expect(eksik.eylem).toEqual({ tur: "baglanti", etiket: "Page object'e metot ekle (script'i aç)", yol: "/kod/s1" });
    const defect = dikkatNedeni(script({ durum: "blocked", engel: { tur: "defect_candidate", neden: null }, failure_id: "f9" }))!;
    expect(defect.eylem).toEqual({ tur: "baglanti", etiket: "Triage sonucunu aç", yol: "/hatalar/f9" });
    expect(dikkatNedeni(script({ durum: "blocked", engel: { tur: "replay_miss", neden: null } }))!.metin).toBe(
      "İnsana düştü: kayıtlı model çıktısı yok, canlı model gerekir",
    );
    expect(dikkatNedeni(script({ durum: "failed", engel: { tur: "environment", neden: "x" } }))!.eylem?.tur).toBe("yeniden_uret");
    expect(scriptGrubu(script({ durum: "merged" }))).toBe("birlesen");
    expect(scriptGrubu(script({ durum: "pr_open" }))).toBe("suren");
    expect(scriptGrubu(script({ durum: "merged" }), true)).toBe("dikkat");
    expect(ilkCumle("x".repeat(200))).toHaveLength(140);
  });

  it("B14: eksik metotta önerilen imza bağlantının yanında; diğer engellerde yok", () => {
    const imza = "LoginPage.expectSubmitDisabled(): Promise<void>";
    const eksik = dikkatNedeni(
      script({ durum: "blocked", engel: { tur: "missing_method", neden: "S5: eksik metot", onerilen_imzalar: [imza] } }),
    )!;
    expect(eksik.eylem).toEqual({ tur: "baglanti", etiket: "Page object'e metot ekle (script'i aç)", yol: "/kod/s1" });
    expect(eksik.onerilenImzalar).toEqual([imza]);
    // Alan yoksa (eski core) boş; başka engel türünde gösterilmez.
    expect(dikkatNedeni(script({ durum: "blocked", engel: { tur: "missing_method", neden: null } }))!.onerilenImzalar).toEqual([]);
    expect(
      dikkatNedeni(script({ durum: "blocked", engel: { tur: "unknown_method", neden: null, onerilen_imzalar: [imza] } }))!.onerilenImzalar,
    ).toEqual([]);
    // Uyarlayıcı: core `engel.onerilen_imzalar` metin listesi; metin olmayanlar ve tekrarlar atılır.
    const uyarlanan = scriptUyarla({ id: "s9", durum: "blocked", engel: { tur: "missing_method", neden: "x", onerilen_imzalar: [imza, 3, null, imza] } });
    expect(uyarlanan.engel).toEqual({ tur: "missing_method", neden: "x", onerilen_imzalar: [imza] });
  });

  it("B6: eski ortam hatası ve yerine yenisi geçmiş hata dikkatten düşer; defect ve eksik metot düşmez", () => {
    const simdi = Date.parse("2026-12-27T10:00:00Z");
    const ortam = script({ id: "a1", durum: "failed", platform: "android", case_ids: ["c1"], olusturma: "2026-12-22T09:00:00Z", engel: { tur: "environment", neden: "app-mcp'ye bağlanılamadı" } });
    expect(eskiHataMi(ortam, [ortam], simdi)).toBe(true);
    expect(scriptGrubu(ortam, false, true)).toBe("eski");
    // Taze ortam hatası dikkatte kalır.
    expect(eskiHataMi({ ...ortam, olusturma: "2026-12-26T09:00:00Z" }, [ortam], simdi)).toBe(false);
    // Kod tarafında eylem isteyen neden yaşlanmaz.
    const eksik = { ...ortam, engel: { tur: "missing_method", neden: null } };
    expect(eskiHataMi(eksik, [eksik], simdi)).toBe(false);
    const defect = { ...ortam, engel: { tur: "defect_candidate", neden: null } };
    expect(eskiHataMi(defect, [defect], simdi)).toBe(false);
    // Aynı platformda aynı case için daha yeni üretim varsa yaşı ne olursa olsun eskidir; başka platform sayılmaz.
    const taze = { ...eksik, olusturma: "2026-12-26T09:00:00Z" };
    const yeni = script({ id: "a2", durum: "pr_open", platform: "android", case_ids: ["c1"], olusturma: "2026-12-26T12:00:00Z" });
    expect(eskiHataMi(taze, [taze, yeni], simdi)).toBe(true);
    expect(eskiHataMi(taze, [taze, { ...yeni, platform: "ios" }], simdi)).toBe(false);
    // Başarılı/süren kayıt eski hata değildir.
    expect(eskiHataMi(yeni, [yeni], simdi)).toBe(false);
    // Review Ö3: flaky yaşlanmaz (test kodu düzeltmesi isteyebilir).
    const flaky = { ...ortam, engel: { tur: "flaky", neden: null } };
    expect(eskiHataMi(flaky, [flaky], simdi)).toBe(false);
    // Review Ö4: yalnız case'lerinin hepsi daha yeni ve kapatılmamış kayıtlarla kapsanıyorsa yerine yenisi geçmiştir.
    const ikili = { ...taze, case_ids: ["c1", "c2"] };
    expect(eskiHataMi(ikili, [ikili, yeni], simdi)).toBe(false);
    expect(eskiHataMi(ikili, [ikili, yeni, { ...yeni, id: "a3", case_ids: ["c2"] }], simdi)).toBe(true);
    expect(eskiHataMi(taze, [taze, { ...yeni, durum: "closed" }], simdi)).toBe(false);
  });

  it("Tur 3 (Kule): triage'ı kapanmış defect adayı (core defect_kapali) dikkatte değil; platform tablosu açık adayı sayar", () => {
    const acik = script({ id: "d1", durum: "blocked", platform: "web", case_ids: ["c3"], olusturma: "2026-12-20T09:00:00Z", yerel_sinif: "defect_adayi", engel: { tur: "defect_candidate", neden: null }, failure_id: "f3", mode: "replay" });
    const kapali = { ...acik, id: "d2", defect_kapali: true };
    expect(acikDefectMi(acik)).toBe(true);
    expect(acikDefectMi(kapali)).toBe(false);
    expect(scriptGrubu(acik)).toBe("dikkat");
    expect(eskiHataMi(acik, [acik])).toBe(false);
    // Kapanan aday "Eski" grubunda nedeniyle durur; "triage bekliyor" denmez, triage bağlantısı kalır.
    expect(eskiHataMi(kapali, [kapali])).toBe(true);
    expect(scriptGrubu(kapali, false, true)).toBe("eski");
    expect(scriptGrubu(kapali)).toBe("eski");
    const neden = dikkatNedeni(kapali)!;
    expect(neden.metin).toMatch(/triage kararı verildi/);
    expect(neden.eylem).toEqual({ tur: "baglanti", etiket: "Triage sonucunu aç", yol: "/hatalar/f3" });
    // Kule platform tablosu: yalnız açık aday (Açık defect adayı kutusuyla aynı kural).
    const web = (l: Script[]) => platformDagilimi(l).find((r) => r.platform === "web")!.defect;
    expect(web([acik])).toBe(1);
    expect(web([kapali])).toBe(0);
    // Uyarlayıcı: core alanı yoksa (eski core) açık sayılır.
    expect(scriptUyarla({ id: "x", durum: "blocked", defect_kapali: true }).defect_kapali).toBe(true);
    expect(scriptUyarla({ id: "x", durum: "blocked" }).defect_kapali).toBe(false);
  });
});

describe("IA-19 Kontrol Kulesi: boş proje", () => {
  it("story, koşu ve hazırlık yoksa boş sayılır", () => {
    const bos = { karne: [], son_kosular: [], hazirlik: [], gecme_orani: { toplam: 0 } } as unknown as Parameters<typeof kuleBosMu>[0];
    expect(kuleBosMu(bos)).toBe(true);
    expect(kuleBosMu({ ...bos, gecme_orani: { toplam: 3 } } as unknown as Parameters<typeof kuleBosMu>[0])).toBe(false);
  });
});
