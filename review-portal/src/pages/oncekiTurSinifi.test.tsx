// B34 (E2E tur 4): script detayında doğrulama / yerel kontrol sürerken kayıtlı yerel kontrol sınıfı önceki
// turundur; başlık çipi ve yerel kontrol kartı onu "Önceki tur: …" diye etiketler (güncel sonuç gibi görünmez).
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Rotalar } from "../App";
import { api } from "../api/client";
import type { ScriptDurumu } from "../api/types";
import { OturumProvider } from "../auth";
import { BildirimProvider } from "../components/Bildirim";
import { oturumAc, sekmeAc } from "../test/yardimci";
import { tekrarTuruSuruyor } from "./ScriptDetay";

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

async function durumla(durum: ScriptDurumu) {
  const gercek = api.script;
  vi.spyOn(api, "script").mockImplementation(async (id) => {
    const d = await gercek(id);
    return { ...d, durum, yerel_sinif: "locator", yerel_kontrol: d.yerel_kontrol ? { ...d.yerel_kontrol, sinif: "locator" } : d.yerel_kontrol };
  });
}

afterEach(() => vi.restoreAllMocks());

describe("B34 önceki tur sınıflaması", () => {
  it("tekrarTuruSuruyor: yalnız pending / verifying / checking", () => {
    expect(["pending", "verifying", "checking"].every((d) => tekrarTuruSuruyor(d as ScriptDurumu))).toBe(true);
    expect(["blocked", "pr_open", "merged", "closed", "failed", "unverified"].some((d) => tekrarTuruSuruyor(d as ScriptDurumu))).toBe(false);
  });

  it("yerel kontrol sürerken çip ve kart 'Önceki tur:' etiketlidir", async () => {
    await oturumAc("muhendis");
    await durumla("checking");
    uygulama("/kod/scr-3");
    const cip = await screen.findByTestId("onceki-tur-sinifi");
    expect(cip).toHaveTextContent("Önceki tur: Locator / eşleme hatası");
    await sekmeAc("Yerel kontrol");
    expect(screen.getByTestId("yerel-sinif")).toHaveTextContent("Önceki tur: Locator / eşleme hatası");
  });

  it("tur bitmişse (insana düştü) sınıf güncel olarak gösterilir", async () => {
    await oturumAc("muhendis");
    await durumla("blocked");
    uygulama("/kod/scr-3");
    expect(await screen.findByTestId("yerel-sinif")).toHaveTextContent("Locator / eşleme hatası");
    expect(screen.getByTestId("yerel-sinif")).not.toHaveTextContent("Önceki tur");
    expect(screen.queryByTestId("onceki-tur-sinifi")).toBeNull();
  });
});
