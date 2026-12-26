// e2e 2026-12-26 A-05: AP "TP kaydı" bağlantısı `/asistan/oturum/<id>` TP'de 404 veriyordu.
// D-07: ürün değiştiricideki başka ürün bağlantısı seçili projeyi taşır.
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { asistanApi } from "../api/asistan";
import { ApiError } from "../api/http";
import * as kontrol from "../components/asistan/kontrol";
import { projeliUrunAdresi } from "../components/AiprobeDegistirici";
import { AsistanOturumu } from "./AsistanOturumu";

const ID = "bf0c6de1-2ce0-4ff3-b644-494073930ebd";

function ciz(yol: string) {
  return render(
    <MemoryRouter initialEntries={[yol]}>
      <Routes>
        <Route path="/" element={<p>ana sayfa</p>} />
        <Route path="/asistan/oturum/:id" element={<AsistanOturumu />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("A-05 · /asistan/oturum/<id>", () => {
  afterEach(() => vi.restoreAllMocks());

  it("sohbet okunabiliyorsa paneli o sohbetle açar ve ana sayfaya gider", async () => {
    vi.spyOn(asistanApi, "mesajlar").mockResolvedValue([]);
    const ac = vi.spyOn(kontrol, "acSekme");
    ciz(`/asistan/oturum/${ID}`);
    await waitFor(() => expect(screen.getByText("ana sayfa")).toBeInTheDocument());
    expect(ac).toHaveBeenCalledWith("sohbet", { sohbetAc: ID });
  });

  it("başka kullanıcının / silinmiş sohbeti: 'Sayfa bulunamadı' yerine neden", async () => {
    vi.spyOn(asistanApi, "mesajlar").mockRejectedValue(new ApiError(404, "yok"));
    ciz(`/asistan/oturum/${ID}`);
    await waitFor(() => expect(screen.getByText("Bu asistan oturumu açılamıyor.")).toBeInTheDocument());
    expect(screen.getByText(/yalnız sohbeti başlatan kullanıcıya görünür/)).toBeInTheDocument();
  });

  it("geçersiz kimlikte istek atılmaz", () => {
    const oku = vi.spyOn(asistanApi, "mesajlar");
    ciz("/asistan/oturum/../../x");
    expect(oku).not.toHaveBeenCalled();
  });

  it("?pid= varken proje seçici bitmeden sohbet okunmaz", () => {
    const oku = vi.spyOn(asistanApi, "mesajlar");
    ciz(`/asistan/oturum/${ID}?pid=abcdef012345`);
    expect(oku).not.toHaveBeenCalled();
    expect(screen.getByText("Asistan oturumu açılıyor…")).toBeInTheDocument();
  });
});

describe("D-07 · ürün bağlantısında proje", () => {
  const koken = "https://testing.aiprobe.test";
  it("başka ürüne oid ve pid eklenir", () => {
    expect(projeliUrunAdresi("https://agent.aiprobe.test/app/", "0123456789ab", "abcdef012345", koken)).toBe(
      "https://agent.aiprobe.test/app/?oid=0123456789ab&pid=abcdef012345",
    );
  });
  it("aynı köken, var olan pid ve projesiz oturum olduğu gibi kalır", () => {
    expect(projeliUrunAdresi(`${koken}/kod`, "o", "p", koken)).toBe(`${koken}/kod`);
    expect(projeliUrunAdresi("https://agent.aiprobe.test/app/?pid=x", "o", "p", koken)).toBe("https://agent.aiprobe.test/app/?pid=x");
    expect(projeliUrunAdresi("https://agent.aiprobe.test/app/", "o", null, koken)).toBe("https://agent.aiprobe.test/app/");
    expect(projeliUrunAdresi("not a url", "o", "p", koken)).toBe("not a url");
  });
});
