// B16: Xray lisansı/kimlik doğrulaması geçersizken yayın önizlemesi yayın düğmesi yerine tek, sınıflı
// hata gösterir; yayın sırasında kimlik hatası case başına satır değil tek toplu hata olur; Ayarlar'da
// "Xray bağlantısını test et".
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Rotalar } from "../App";
import { api } from "../api/client";
import type { XrayBaglanti } from "../api/types";
import { topluHataUyarla, xrayBaglantiUyarla, yayinSonucuUyarla } from "../api/uyum";
import { OturumProvider } from "../auth";
import { BildirimProvider } from "../components/Bildirim";
import { XrayBaglantiTesti } from "../components/XrayBaglanti";
import { tarih } from "../lib/format";
import { oturumAc } from "../test/yardimci";

const LISANS_MESAJI = "Xray lisansı geçersiz ya da süresi dolmuş (Xray: \"Invalid app license\"). Yayın yapılamaz — Jira yöneticinize başvurun.";
const LISANS: XrayBaglanti = { ok: false, sinif: "lisans", mesaj: LISANS_MESAJI, zaman: null };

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

/** Mock önizlemeyi Xray hedefine çevirir (mock core Jira hedeflidir). */
function xrayOnizleme(baglanti: XrayBaglanti | null) {
  const gercek = api.yayinOnizleme;
  vi.spyOn(api, "yayinOnizleme").mockImplementation(async (id) => ({ ...(await gercek(id)), hedef: "xray", baglanti }));
}

afterEach(() => vi.restoreAllMocks());

describe("B16 Xray bağlantı ön kontrolü", () => {
  it("önizlemede kontrol yoksa istenir; lisans geçersizse yayın düğmesi yerine tek hata", async () => {
    await oturumAc("testci");
    xrayOnizleme(null);
    const test = vi.spyOn(api, "xrayBaglantiTest").mockResolvedValue({ hedef: "xray", baglanti: LISANS });
    const u = userEvent.setup();
    uygulama("/gereksinimler/req-tpd-1/yayin");
    const hata = await screen.findByTestId("xray-baglanti-hatasi");
    expect(test).toHaveBeenCalledWith(false);
    expect(hata).toHaveTextContent("Xray lisansı geçersiz");
    expect(hata).toHaveTextContent("Jira yöneticinize başvurun");
    expect(screen.queryByRole("button", { name: /Seçilenleri yayınla/ })).not.toBeInTheDocument();
    // Yeniden dene: önbelleği atlar (yenile=true); başarılıysa düğme geri gelir.
    test.mockResolvedValue({ hedef: "xray", baglanti: { ok: true, sinif: null, mesaj: "Xray bağlantısı çalışıyor.", zaman: null } });
    await u.click(screen.getByRole("button", { name: "Bağlantıyı yeniden dene" }));
    expect(test).toHaveBeenLastCalledWith(true);
    expect(await screen.findByRole("button", { name: /Seçilenleri yayınla/ })).toBeInTheDocument();
    expect(screen.queryByTestId("xray-baglanti-hatasi")).not.toBeInTheDocument();
  });

  it("N7: beklenmeyen kontrol hatası (bilinmeyen) yayını gizlemez, açık uyarı gösterir", async () => {
    await oturumAc("testci");
    xrayOnizleme({ ok: false, sinif: "bilinmeyen", mesaj: "Xray bağlantısı beklenmeyen bir hatayla doğrulanamadı.", zaman: null });
    uygulama("/gereksinimler/req-tpd-1/yayin");
    const uyari = await screen.findByTestId("xray-baglanti-belirsiz");
    expect(uyari).toHaveTextContent("Xray bağlantısı doğrulanamadı");
    expect(screen.queryByTestId("xray-baglanti-hatasi")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Seçilenleri yayınla/ })).toBeInTheDocument();
  });

  it("önizlemedeki önbellek sonucu kullanılır (ikinci kontrol isteği yok)", async () => {
    await oturumAc("testci");
    xrayOnizleme(LISANS);
    const test = vi.spyOn(api, "xrayBaglantiTest");
    uygulama("/gereksinimler/req-tpd-1/yayin");
    expect(await screen.findByTestId("xray-baglanti-hatasi")).toBeInTheDocument();
    expect(test).not.toHaveBeenCalled();
  });

  it("B31 (tur 3): eski başarısız son yayın, sonraki başarılı ön kontrol varsa katlı 'eski sonuç'; ön kontrol başarısızsa açık", async () => {
    await oturumAc("testci");
    const basarisiz = Array.from({ length: 7 }, (_, i) => ({ case_id: `c-${i}`, durum: "failed" as const, external_key: null, hata: "Invalid app license" }));
    const sonYayin = { job_id: "j-eski", durum: "done" as const, hedef: "xray" as const, sonuclar: basarisiz, hata: null, bitis: "2026-12-26T10:00:00Z" };
    const gercek = api.yayinOnizleme;
    let baglanti: XrayBaglanti = { ok: true, sinif: null, mesaj: "Xray bağlantısı çalışıyor.", zaman: "2026-12-27T20:00:00Z" };
    vi.spyOn(api, "yayinOnizleme").mockImplementation(async (id) => ({ ...(await gercek(id)), hedef: "xray", baglanti, son_yayin: sonYayin }));
    const { unmount } = uygulama("/gereksinimler/req-tpd-1/yayin");
    const eski = await screen.findByTestId("yayin-eski-sonuc");
    expect(eski).not.toHaveAttribute("open");
    expect(eski).toHaveTextContent("Eski sonuç");
    expect(eski).toHaveTextContent("7 başarısız");
    expect(screen.queryByTestId("yayin-ozeti")).toBeNull();
    unmount();
    // Ön kontrol hâlâ başarısız (lisans): eski sonuç güncel sorunu anlatır, açık kalır.
    baglanti = { ...LISANS, zaman: "2026-12-27T20:00:00Z" };
    uygulama("/gereksinimler/req-tpd-1/yayin");
    expect(await screen.findByTestId("yayin-ozeti")).toHaveTextContent("7 başarısız");
    expect(screen.queryByTestId("yayin-eski-sonuc")).toBeNull();
    // B33 (tur 4): ön kontrol başarısızken de sonucun tarihi görünür.
    expect(screen.getByTestId("yayin-son-deneme")).toHaveTextContent(`Son deneme: ${tarih("2026-12-26T10:00:00Z")}`);
  });

  it("Jira hedefinde kontrol istenmez, yayın düğmesi görünür", async () => {
    await oturumAc("testci");
    const test = vi.spyOn(api, "xrayBaglantiTest");
    uygulama("/gereksinimler/req-tpd-1/yayin");
    expect(await screen.findByRole("button", { name: /Seçilenleri yayınla/ })).toBeInTheDocument();
    expect(test).not.toHaveBeenCalled();
  });

  it("yayında kimlik hatası: case başına kırmızı satır yerine tek toplu hata", async () => {
    await oturumAc("testci");
    vi.spyOn(api, "yayinla").mockResolvedValue({
      hedef: "xray",
      sonuclar: [],
      toplu_hata: { tur: "xray_kimlik", sinif: "lisans", mesaj: LISANS_MESAJI },
    });
    const u = userEvent.setup();
    uygulama("/gereksinimler/req-tpd-1/yayin");
    await u.click(await screen.findByRole("button", { name: /Seçilenleri yayınla/ }));
    const kart = await screen.findByTestId("yayin-toplu-hata");
    expect(kart).toHaveTextContent("Yayın yapılamadı: Xray lisansı geçersiz");
    expect(kart).toHaveTextContent("Hiçbir case yayınlanmadı");
    expect(screen.queryByTestId("yayin-ozeti")).not.toBeInTheDocument();
    // B33: yerel sonuçta da deneme zamanı (şimdi) gösterilir.
    expect(screen.getByTestId("yayin-son-deneme")).toHaveTextContent(/^Son deneme: \d{2} \S+ \d{2}:\d{2}$/);
  });

  it("N3: yayın ortasında kimlik hatası — hatayı alan case listede, 'yarıda kaldı' başlığı", async () => {
    await oturumAc("testci");
    vi.spyOn(api, "yayinla").mockResolvedValue({
      hedef: "xray",
      sonuclar: [{ case_id: "case-1-1", durum: "failed", external_key: null, hata: LISANS_MESAJI }],
      toplu_hata: { tur: "xray_kimlik", sinif: "lisans", mesaj: `${LISANS_MESAJI} Kalan case'ler yayınlanmadı (2).` },
    });
    const u = userEvent.setup();
    uygulama("/gereksinimler/req-tpd-1/yayin");
    await u.click(await screen.findByRole("button", { name: /Seçilenleri yayınla/ }));
    const kart = await screen.findByTestId("yayin-toplu-hata");
    expect(kart).toHaveTextContent("Yayın yarıda kaldı: Xray lisansı geçersiz");
    expect(kart).toHaveTextContent("Kalan case'ler yayınlanmadı (2)");
    expect(kart).toHaveTextContent("Denenen case'lerin sonucu aşağıda");
    expect(kart).not.toHaveTextContent("Hiçbir case yayınlanmadı");
  });

  it("Ayarlar bileşeni: hedef Xray ise 'Xray bağlantısını test et' yenile=true ile core'a gider", async () => {
    await oturumAc("testci");
    vi.spyOn(api, "xrayBaglanti").mockResolvedValue({ hedef: "xray", baglanti: null });
    const test = vi.spyOn(api, "xrayBaglantiTest").mockResolvedValue({ hedef: "xray", baglanti: LISANS });
    const u = userEvent.setup();
    render(
      <MemoryRouter>
        <OturumProvider>
          <XrayBaglantiTesti />
        </OturumProvider>
      </MemoryRouter>,
    );
    const dugme = await screen.findByRole("button", { name: "Xray bağlantısını test et" });
    expect(test).not.toHaveBeenCalled(); // açılışta otomatik istek yok
    await u.click(dugme);
    expect(test).toHaveBeenCalledWith(true);
    expect(await screen.findByText(LISANS_MESAJI)).toBeInTheDocument();
  });

  it("Ayarlar bileşeni: hedef Jira ise çizilmez", async () => {
    await oturumAc("testci");
    const oku = vi.spyOn(api, "xrayBaglanti").mockResolvedValue({ hedef: "jira", baglanti: null });
    const { container } = render(
      <MemoryRouter>
        <OturumProvider>
          <XrayBaglantiTesti />
        </OturumProvider>
      </MemoryRouter>,
    );
    await waitFor(() => expect(oku).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("uyarlayıcılar: baglanti ve toplu_hata; eksik/bozuk alan null", () => {
    expect(xrayBaglantiUyarla({ ok: false, sinif: "lisans", mesaj: "m", zaman: "2026-12-27T10:00:00Z" })).toEqual({
      ok: false,
      sinif: "lisans",
      mesaj: "m",
      zaman: "2026-12-27T10:00:00Z",
    });
    expect(xrayBaglantiUyarla(null)).toBeNull();
    expect(xrayBaglantiUyarla({ mesaj: "ok alanı yok" })).toBeNull();
    expect(topluHataUyarla({ tur: "xray_kimlik", sinif: "kimlik", mesaj: "x" })).toEqual({ tur: "xray_kimlik", sinif: "kimlik", mesaj: "x" });
    expect(topluHataUyarla({})).toBeNull();
    expect(yayinSonucuUyarla({ hedef: "xray", sonuclar: [], toplu_hata: { mesaj: "y" } }).toplu_hata?.mesaj).toBe("y");
  });
});
