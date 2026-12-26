// AP ürünleştirme v4.1 §4A.5, §11.2-2: kanonik "Etkileşim skoru" yalnız "Kontrol ayrıntısı"nda; TP'nin
// kendi puanı "İçerik kontrolü (TP)"; cevabın yanında rozet yok; engelde "Bunun bir hata olduğunu düşünüyorum".
import { readFileSync } from "node:fs";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { asistanApi, type AsistanMesaji, type CevapDenetimi, type EtkilesimSkoru } from "../../api/asistan";
import { BildirimProvider } from "../Bildirim";
import { CevapKarti } from "./CevapKarti";
import { SKOR_TAZELEME, YEDEK_METNI, etkilesimSkoruMetni, tazelemeAraligi } from "./DenetimKutusu";

const GEC: CevapDenetimi = {
  karar: "gec",
  engellenen: null,
  soru: { puan: 97, karar: "gec", kategoriler: ["temiz"], gerekce: "", kaynak: "tp-gecit" },
  cevap: { puan: 96, karar: "gec", kategoriler: ["temiz"], gerekce: "", kaynak: "tp-gecit" },
};
const ENGEL: CevapDenetimi = {
  karar: "engelle",
  engellenen: "soru",
  soru: { puan: 5, karar: "engelle", kategoriler: ["prompt_injection"], gerekce: "", kaynak: "tp-gecit" },
  cevap: null,
};

function mesaj(denetim: CevapDenetimi | null, skor: EtkilesimSkoru | null): AsistanMesaji {
  return {
    id: "m1",
    sohbet_id: "s1",
    sira: 2,
    rol: "assistant",
    ust_mesaj_id: null,
    icerik: "soru",
    cevap: { cevap_bloklari: [{ tur: "paragraf", metin: "Cevap" }], kaynaklar: [], yonlendirmeler: [], eylem_reddi: false, denetim },
    durum: "done",
    hata_kodu: null,
    kaynak: "model",
    amac: "assistant",
    kip: "soru",
    tetik: "kullanici",
    maliyet_usd: null,
    sure_ms: null,
    geri_bildirim: null,
    olusturma: new Date().toISOString(),
    tamamlanma: null,
    etkilesim_skoru: skor,
  };
}

function kart(m: AsistanMesaji, geriBildir?: (d: -1 | 1) => void) {
  return render(
    <MemoryRouter>
      <BildirimProvider>
        <CevapKarti mesaj={m} geriBildir={geriBildir} />
      </BildirimProvider>
    </MemoryRouter>,
  );
}

describe("Etkileşim skoru · Agent Probe", () => {
  it.each<[EtkilesimSkoru, string]>([
    [{ durum: "scored", overall: 72, karar: "pass" }, "Etkileşim skoru 72/100 · Agent Probe"],
    [{ durum: "scoring", overall: null, karar: null }, "Skorlanıyor…"],
    [{ durum: "not_sampled", overall: null, karar: null }, "Kalite skorlanmadı (örneklem)"],
    [{ durum: "tp_blocked", overall: null, karar: "blocked" }, "TP engelledi"],
    [{ durum: "tp_check_failed", overall: null, karar: null }, "TP denetimi çalışmadı"],
    [
      { durum: "tp_check_failed", overall: 64, karar: "fail" },
      "TP denetimi çalışmadı · Etkileşim skoru 64/100 · Agent Probe",
    ],
    [{ durum: "unchecked", overall: null, karar: null }, "Denetlenmedi · Agent Probe"],
    [
      { durum: "content_expired", overall: 72, karar: "pass" },
      "Etkileşim skoru 72/100 · İçerik süresi doldu · Agent Probe",
    ],
    [
      { durum: "ap_onay_bekleniyor", overall: null, karar: null },
      "Etkileşim skoru yok: Agent Probe veri işleme onayı bekleniyor (onay verilene kadar Agent Probe'a veri gönderilmez)",
    ],
    [{ durum: "ap_kapali", overall: null, karar: null }, "Etkileşim skoru yok: Agent Probe bu projede asistanı skorlamıyor"],
    [
      { durum: "ap_gonderim_bekliyor", overall: null, karar: null },
      "Agent Probe skoru bekleniyor: etkileşim gönderim sırasında",
    ],
    [{ durum: "ap_gonderilemedi", overall: null, karar: null }, "Etkileşim skoru yok: etkileşim Agent Probe'a gönderilemedi"],
    [{ durum: "ap_skor_okunuyor", overall: null, karar: null }, "Etkileşim skoru Agent Probe'dan okunuyor…"],
    [{ durum: "ap_skor_alinamadi", overall: null, karar: null }, "Etkileşim skoru şu an Agent Probe'dan alınamadı"],
  ])("%o → metin", (s, metin) => {
    expect(etkilesimSkoruMetni(s)).toBe(metin);
  });

  it("geçen cevap: rozet yok, skor yalnız katlanmış ayrıntıda; TP puanı 'İçerik kontrolü (TP)'", () => {
    kart(mesaj(GEC, { durum: "scored", overall: 72, karar: "pass" }));
    expect(screen.queryByTestId("denetim-rozeti")).toBeNull();
    expect(screen.queryByTestId("denetim-kutusu")).toBeNull();
    const ayrinti = screen.getByTestId("denetim-ayrinti");
    expect(ayrinti.tagName).toBe("DETAILS");
    expect(ayrinti).not.toHaveAttribute("open");
    expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("Etkileşim skoru 72/100 · Agent Probe");
    expect(ayrinti).toHaveTextContent("İçerik kontrolü (TP): Geçti · puan 96/100");
    expect(ayrinti.textContent ?? "").not.toMatch(/İçerik kontrolü \(TP\)[^·]*skor/i);
  });

  it("duman 4 E-2: geçen cevapta AP'ye gönderilemeyen etkileşim katlanmış ayrıntıda dürüstçe söylenir", () => {
    kart(mesaj(GEC, { durum: "ap_gonderilemedi", overall: null, karar: null }));
    expect(screen.queryByTestId("denetim-kutusu")).toBeNull();
    expect(screen.getByTestId("denetim-ayrinti")).not.toHaveAttribute("open");
    expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("Etkileşim skoru yok: etkileşim Agent Probe'a gönderilemedi");
  });

  it("duman 4 E-5: geçen cevapta skor önbellekte yoksa satır görünür; ayrıntı açılınca tek mesaj ucundan tazelenir", async () => {
    const eski = SKOR_TAZELEME.aralikMs;
    SKOR_TAZELEME.aralikMs = 1;
    const m = mesaj(GEC, { durum: "ap_skor_okunuyor", overall: null, karar: null });
    const oku = vi
      .spyOn(asistanApi, "mesaj")
      .mockResolvedValueOnce({ ...m, etkilesim_skoru: { durum: "ap_skor_okunuyor", overall: null, karar: null } })
      .mockResolvedValueOnce({ ...m, etkilesim_skoru: { durum: "scored", overall: 72, karar: "pass" } });
    try {
      kart(m);
      expect(screen.queryByTestId("denetim-kutusu")).toBeNull();
      expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("Etkileşim skoru Agent Probe'dan okunuyor…");
      expect(oku).not.toHaveBeenCalled(); // açılmayan karttan istek yok
      await userEvent.click(screen.getByText("Kontrol ayrıntısı"));
      await waitFor(() => expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("Etkileşim skoru 72/100 · Agent Probe"));
      expect(oku).toHaveBeenCalledTimes(2);
      expect(oku).toHaveBeenCalledWith("m1");
    } finally {
      oku.mockRestore();
      SKOR_TAZELEME.aralikMs = eski;
    }
  });

  it("duman 4 E-5: kesin skorda ayrıntı açılınca istek atılmaz", async () => {
    const oku = vi.spyOn(asistanApi, "mesaj");
    try {
      kart(mesaj(GEC, { durum: "scored", overall: 72, karar: "pass" }));
      await userEvent.click(screen.getByText("Kontrol ayrıntısı"));
      expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("Etkileşim skoru 72/100 · Agent Probe");
      expect(oku).not.toHaveBeenCalled();
    } finally {
      oku.mockRestore();
    }
  });

  it("AP yok (null): yalnız İçerik kontrolü, skor satırı yok", () => {
    kart(mesaj(GEC, null));
    expect(screen.queryByTestId("etkilesim-skoru")).toBeNull();
    expect(screen.queryByTestId("denetim-ayrinti")).toBeNull();
  });

  it("engel: 'Bunun bir hata olduğunu düşünüyorum' geri bildirimi (Faydasız) gönderir", async () => {
    const geri = vi.fn();
    kart(mesaj(ENGEL, { durum: "tp_blocked", overall: null, karar: "blocked" }), geri);
    await userEvent.click(screen.getByTestId("denetim-hata-bildir"));
    expect(geri).toHaveBeenCalledWith(-1);
    expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("TP engelledi");
  });
});

describe("e2e 2026-12-26 · TP şeridi", () => {
  it("D-02: skor birkaç denemeden sonra gelse de ayrıntı açıkken yoklama sürer (Skorlanıyor… takılmaz)", async () => {
    const eski = SKOR_TAZELEME.aralikMs;
    SKOR_TAZELEME.aralikMs = 1;
    const m = mesaj(null, { durum: "scoring", overall: null, karar: null });
    const sk = (durum: EtkilesimSkoru["durum"], overall: number | null = null): AsistanMesaji => ({
      ...m,
      etkilesim_skoru: { durum, overall, karar: overall == null ? null : "pass" },
    });
    const oku = vi
      .spyOn(asistanApi, "mesaj")
      .mockResolvedValueOnce(sk("scoring"))
      .mockResolvedValueOnce(sk("scoring"))
      .mockResolvedValueOnce(sk("scoring"))
      .mockResolvedValueOnce(sk("scoring"))
      .mockResolvedValueOnce(sk("scored", 88));
    try {
      kart(m);
      await userEvent.click(screen.getByText("Kontrol ayrıntısı"));
      await waitFor(() => expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("Etkileşim skoru 88/100 · Agent Probe"));
      expect(oku).toHaveBeenCalledTimes(5);
    } finally {
      oku.mockRestore();
      SKOR_TAZELEME.aralikMs = eski;
    }
  });

  it("D-02: aralık artar ve üst sınırı aşmaz", () => {
    expect(tazelemeAraligi(1)).toBe(SKOR_TAZELEME.aralikMs);
    expect(tazelemeAraligi(3)).toBeGreaterThan(tazelemeAraligi(2));
    expect(tazelemeAraligi(40)).toBe(SKOR_TAZELEME.azamiAralikMs);
  });

  it("D-03 / K1: AP bağlıyken TP puanı ve 'İçerik kontrolü (TP)' görünmez; yalnız AP skoru", async () => {
    const ap: CevapDenetimi = {
      karar: "uyar",
      engellenen: null,
      soru: null,
      cevap: { puan: 60, karar: "uyar", kategoriler: ["kisisel_veri"], gerekce: "x", kaynak: "agent-probe" },
      degerlendirici: "agent-probe",
      mod: "enforce",
    };
    kart(mesaj(ap, { durum: "scored", overall: 88, karar: "pass" }));
    await userEvent.click(screen.getByText("Kontrol ayrıntısı"));
    expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("Etkileşim skoru 88/100 · Agent Probe");
    const ayrinti = screen.getByTestId("denetim-ayrinti");
    expect(ayrinti).not.toHaveTextContent("İçerik kontrolü (TP)");
    expect(ayrinti).not.toHaveTextContent("puan 60/100");
    expect(ayrinti).toHaveTextContent("Agent Probe kontrolü: Uyarı");
    expect(screen.getByTestId("denetim-kutusu")).toHaveTextContent("Agent Probe uyarısı");
  });

  it("K1 gözlem: TP denetimi yok, kutu yok; ayrıntıda yalnız AP skoru", () => {
    const gozlem: CevapDenetimi = { karar: "gec", engellenen: null, soru: null, cevap: null, degerlendirici: "agent-probe", mod: "shadow" };
    kart(mesaj(gozlem, { durum: "ap_derin_bekleniyor", overall: null, karar: null }));
    expect(screen.queryByTestId("denetim-kutusu")).toBeNull();
    expect(screen.getByTestId("etkilesim-skoru")).toHaveTextContent("Agent Probe skoru ayrıntılı cevap tamamlanınca verilir");
    expect(etkilesimSkoruMetni({ durum: "ap_derin_bekleniyor", overall: null, karar: null })).toContain("ayrıntılı cevap");
  });

  it("KR-1/MT-05: AP'ye ulaşılamadıysa TP yedek kararı ekranda yazar (geçen ve engellenen cevapta)", () => {
    const tpOzet = { puan: 93, karar: "gec" as const, kategoriler: ["temiz"], gerekce: "", kaynak: "tp-gecit" };
    const gec: CevapDenetimi = {
      karar: "gec",
      engellenen: null,
      soru: tpOzet,
      cevap: tpOzet,
      degerlendirici: "tp",
      mod: null,
      yedek: true,
      yedek_metni: YEDEK_METNI,
    };
    const { unmount } = kart(mesaj(gec, null));
    expect(screen.getByTestId("denetim-yedek")).toHaveTextContent("AP'ye ulaşılamadı — TP koruması devrede");
    expect(screen.getByTestId("denetim-ayrinti")).toHaveTextContent("İçerik kontrolü (TP)");
    unmount();
    const engel: CevapDenetimi = { ...gec, karar: "engelle", engellenen: "soru", soru: { ...tpOzet, karar: "engelle", puan: 20 } };
    kart(mesaj(engel, null));
    expect(screen.getByTestId("denetim-kutusu")).toHaveTextContent("AP'ye ulaşılamadı — TP koruması devrede");
  });

  it("UX2-02: uyarı/engel kutusunda yedek notu tam satır (styles.css `.uyari-kutusu > div { flex: 1 }` ezmez)", () => {
    const tpOzet = { puan: 60, karar: "uyar" as const, kategoriler: ["rakip"], gerekce: "", kaynak: "tp-gecit" };
    const uyar: CevapDenetimi = {
      karar: "uyar",
      engellenen: null,
      soru: tpOzet,
      cevap: null,
      degerlendirici: "tp",
      mod: null,
      yedek: true,
      yedek_metni: YEDEK_METNI,
    };
    const { unmount } = kart(mesaj(uyar, null));
    const kutu = screen.getByTestId("denetim-kutusu");
    // Not kutunun doğrudan çocuğu bir <div>; aşağıdaki CSS kuralı bu yapıyı hedefler.
    expect(kutu.matches(".uyari-kutusu.asistan-denetim")).toBe(true);
    expect(screen.getByTestId("denetim-yedek").parentElement).toBe(kutu);
    expect(screen.getByTestId("denetim-yedek").tagName).toBe("DIV");
    unmount();
    const engel: CevapDenetimi = { ...uyar, karar: "engelle", engellenen: "soru", soru: { ...tpOzet, karar: "engelle", puan: 20 } };
    kart(mesaj(engel, null));
    const engelKutu = screen.getByTestId("denetim-kutusu");
    expect(engelKutu.matches(".uyari-kutusu.asistan-denetim")).toBe(true);
    expect(screen.getByTestId("denetim-yedek").parentElement).toBe(engelKutu);

    // Özgüllük: (0,2,1) > styles.css `.uyari-kutusu > div` (0,1,1); yükleme sırasından bağımsız.
    const css = readFileSync("src/components/asistan/asistan.css", "utf8");
    expect(css).toMatch(/\.uyari-kutusu\.asistan-denetim > div,[^{]*\{\s*flex: 1 1 100%;/);
  });
});
