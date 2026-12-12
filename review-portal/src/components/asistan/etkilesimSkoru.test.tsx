// AP ürünleştirme v4.1 §4A.5, §11.2-2: kanonik "Etkileşim skoru" yalnız "Kontrol ayrıntısı"nda; TP'nin
// kendi puanı "İçerik kontrolü (TP)"; cevabın yanında rozet yok; engelde "Bunun bir hata olduğunu düşünüyorum".
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { asistanApi, type AsistanMesaji, type CevapDenetimi, type EtkilesimSkoru } from "../../api/asistan";
import { BildirimProvider } from "../Bildirim";
import { CevapKarti } from "./CevapKarti";
import { SKOR_TAZELEME, etkilesimSkoruMetni } from "./DenetimKutusu";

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
