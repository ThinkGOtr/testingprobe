// Canlı duman 4 tur 2 (TP arayüz): 390 px üst çubuk (T2-1), simetrik içerik oluğu (T2-2), Gereksinimler Durum
// çipleri (T2-3), test verisi eylem sütunu (T2-4), asistan paneli landmark (T-19).
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OturumProvider } from "../auth";
import { oturumAc } from "../test/yardimci";
import { BildirimProvider } from "./Bildirim";
import { Kabuk } from "./Kabuk";
import { KabukDurumuSaglayici } from "./KabukDurumu";

const kok = resolve(__dirname, "..");
const oku = (yol: string) => readFileSync(resolve(kok, yol), "utf8");
const css = oku("styles.css");
const tur2 = css.slice(css.indexOf("/* ================================================================ canlı duman 4 tur 2"));

afterEach(() => vi.unstubAllGlobals());

function kabuk() {
  return render(
    <MemoryRouter initialEntries={["/kosular"]}>
      <OturumProvider>
        <BildirimProvider>
          <Routes>
            <Route
              element={
                <KabukDurumuSaglayici>
                  <Kabuk />
                </KabukDurumuSaglayici>
              }
            >
              <Route path="/kosular" element={<p>sayfa</p>} />
            </Route>
          </Routes>
        </BildirimProvider>
      </OturumProvider>
    </MemoryRouter>,
  );
}

describe("T2-1: dar üst çubuk", () => {
  it("Çıkış menü çekmecesinde de var (≤640 px'te üst çubuktaki gizlenir)", async () => {
    await oturumAc("analist");
    const u = userEvent.setup();
    kabuk();
    await screen.findByText("sayfa");
    const ust = document.querySelector("header.ust-cubuk") as HTMLElement;
    expect(within(ust).getByRole("button", { name: "Çıkış" })).toHaveClass("ust-cikis");
    await u.click(screen.getByRole("button", { name: "Menü" }));
    const blok = screen.getByTestId("menu-kullanici");
    expect(within(blok).getByRole("button", { name: "Çıkış" })).toHaveClass("menu-cikis");
  });

  it("CSS: ≤640 px'te Çıkış gizli, çekmecedeki görünür; Öneriler 40×40 yalnız ikon; marka en az işaret kadar", () => {
    expect(tur2).toMatch(/\.menu-cikis \{\s*display: none;/);
    const dar = tur2.slice(tur2.indexOf("@media (max-width: 640px)"));
    expect(dar).toMatch(/\.ust-sag > \.ust-cikis \{\s*display: none;/);
    expect(dar).toMatch(/\.menu-kullanici \.menu-cikis \{\s*display: inline-flex;/);
    expect(dar).toMatch(/\.ust-cubuk \.marka \{\s*min-width: 24px;/);
    expect(dar).toMatch(/\.ust-sag > \.dugme\.oneri-dugmesi \{[^}]*width: var\(--ust-kontrol\);[^}]*min-width: var\(--ust-kontrol\);[^}]*padding: 0;/);
    expect(dar).toMatch(/\.ust-sag > \.oneri-dugmesi \.oneri-etiket \{\s*display: none;/);
  });
});

describe("T2-2 / T2-3 / T2-4: CSS", () => {
  it("390 px'te içerik oluğu simetrik (sağ dolgu sol kadar)", () => {
    expect(css).toMatch(/body:has\(\.asistan-baslatici-kap\) \.icerik \{\s*padding-right: var\(--space-4\);/);
    expect(css).not.toMatch(/padding-right: calc\(var\(--space-4\) \+ 16px\)/);
  });

  it("1280–1439 px'te Durum çipi tek satır; test verisi eylemleri eşit genişlikte tek sütun", () => {
    expect(tur2).toMatch(/@media \(min-width: 1280px\) and \(max-width: 1439px\) \{\s*\.gereksinim-tablosu td\.sutun-durum \.cip \{\s*white-space: nowrap;/);
    expect(tur2).toMatch(/\.testveri-tablosu \.satir-eylemleri-liste \{\s*display: grid;\s*grid-template-columns: minmax\(5\.5rem, max-content\);\s*justify-items: stretch;/);
  });
});

describe("T-19: asistan paneli", () => {
  it("panel üst kısmı <header> değil (iç içe banner landmark'ı yok)", () => {
    const kaynak = oku("components/asistan/AsistanPaneli.tsx");
    expect(kaynak).toMatch(/<div className="asistan-panel-ust">/);
    expect(kaynak).not.toMatch(/<header[ >]/);
  });
});
