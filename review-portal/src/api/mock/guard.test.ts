// AP Guard mock'ları ve uyarlayıcı: her durum için örnek, rol bazlı gözlem süzmesi, bilinmeyen durum.
import { describe, expect, it } from "vitest";
import { api } from "../client";
import { guardUyarla } from "../uyum";
import { GUARD_ORNEKLERI, guardMockAyarla } from "./guard";
import { oturumAc } from "../../test/yardimci";

describe("guard mock ve uyarlayıcı", () => {
  it("her durum için örnek var ve uyarlayıcıdan aynen geçer", () => {
    for (const d of ["gozlem", "denetlenmedi", "durdu", "bekleniyor", "temiz"] as const) {
      expect(guardUyarla(GUARD_ORNEKLERI[d])).toEqual(GUARD_ORNEKLERI[d]);
    }
    expect(guardUyarla({ durum: "bilinmeyen" })).toBeNull();
    expect(guardUyarla(null)).toBeNull();
  });

  it("gözlem olay sayısı yalnız admin/auditor'a gelir", async () => {
    guardMockAyarla("req-tpd-1", "gozlem");
    await oturumAc("analist");
    expect((await api.gereksinim("req-tpd-1")).guard?.gozlem_olay_sayisi).toBeNull();
    await oturumAc("sunucu");
    expect((await api.gereksinim("req-tpd-1")).guard?.gozlem_olay_sayisi).toBe(1);
  });

  it("yeniden kontrol yalnız durduğunda kabul edilir", async () => {
    await oturumAc("analist");
    await expect(api.guardYenidenKontrol("req-tpd-1")).rejects.toThrow();
    guardMockAyarla("req-tpd-1", "durdu");
    await expect(api.guardYenidenKontrol("req-tpd-1")).resolves.toBeTruthy();
  });
});
