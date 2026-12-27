// B16: Xray bağlantı ön kontrolü (kimlik doğrulama denemesi). Yayın önizlemesi ve Ayarlar aynı
// sonucu ve aynı tek, sınıflı hatayı gösterir; core mesajı (`baglanti.mesaj`) olduğu gibi yazılır.
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { XrayBaglanti } from "../api/types";
import { useIslem } from "../hooks";
import { tarih } from "../lib/format";
import { EylemCubugu } from "./tasarim";
import { HataKutusu, IslemDugmesi, Kart, Uyari } from "./ui";

/** Hata sınıfı → kısa başlık (core `XrayAuthError.sinif`). */
export const XRAY_HATA_BASLIGI: Record<string, string> = {
  lisans: "Xray lisansı geçersiz",
  kimlik: "Xray kimlik doğrulaması başarısız",
  erisim: "Xray'e ulaşılamadı",
  yapilandirma: "Xray yapılandırılmamış",
  bilinmeyen: "Xray bağlantısı doğrulanamadı",
};

export function xrayHataBasligi(sinif: string | null | undefined): string {
  return (sinif && XRAY_HATA_BASLIGI[sinif]) || "Xray bağlantısı başarısız";
}

/**
 * Xray bağlantı durumu. `otomatik` ve `ilk` (önizlemedeki önbellek) yoksa açılışta kontrol bir kez
 * istenir (`yenile` yok: core 60 sn içindeki sonucu döndürür, Xray'e art arda istek gitmez).
 */
export function useXrayBaglanti(otomatik: boolean, ilk: XrayBaglanti | null | undefined) {
  const [baglanti, setBaglanti] = useState<XrayBaglanti | null>(ilk ?? null);
  const islem = useIslem();
  const { calistir } = islem;
  const istendi = useRef(false);
  useEffect(() => {
    if (ilk) setBaglanti(ilk);
  }, [ilk]);
  const kontrolEt = useCallback(
    async (yenile: boolean) => {
      const y = await calistir(() => api.xrayBaglantiTest(yenile));
      if (y) setBaglanti(y.baglanti);
    },
    [calistir],
  );
  useEffect(() => {
    if (!otomatik || ilk || istendi.current) return;
    istendi.current = true;
    void kontrolEt(false);
  }, [otomatik, ilk, kontrolEt]);
  return { baglanti, kontrolEt, calisiyor: islem.calisiyor, hata: islem.hata, hataNesnesi: islem.hataNesnesi };
}

/** Bağlantı başarısızken yayın düğmesinin yerine gösterilen tek hata (yeniden dene düğmeli). */
export function XrayBaglantiHatasi({ baglanti, yeniden, calisiyor }: { baglanti: XrayBaglanti; yeniden: () => void; calisiyor: boolean }) {
  return (
    <div data-testid="xray-baglanti-hatasi">
      <Uyari ton="hata" baslik={xrayHataBasligi(baglanti.sinif)}>
        {baglanti.mesaj}
        {baglanti.zaman && <span className="soluk kucuk"> · son kontrol {tarih(baglanti.zaman)}</span>}
        <EylemCubugu>
          <IslemDugmesi izin="publish.preview" tur="ikincil" calisiyor={calisiyor} onClick={yeniden}>
            Bağlantıyı yeniden dene
          </IslemDugmesi>
        </EylemCubugu>
      </Uyari>
    </div>
  );
}

/** Ayarlar: "Xray bağlantısını test et" (yayın hedefi Xray değilse kart çizilmez). */
export function XrayBaglantiTesti() {
  const [hedef, setHedef] = useState<"jira" | "xray" | null>(null);
  const [ilk, setIlk] = useState<XrayBaglanti | null>(null);
  useEffect(() => {
    let canli = true;
    api
      .xrayBaglanti()
      .then((y) => {
        if (!canli) return;
        setHedef(y.hedef);
        setIlk(y.baglanti);
      })
      .catch(() => {
        if (canli) setHedef(null);
      });
    return () => {
      canli = false;
    };
  }, []);
  // Ayarlar açılışında kontrol otomatik istenmez; yalnız düğmeyle (yenile: Xray'e yeni deneme).
  const { baglanti, kontrolEt, calisiyor, hata, hataNesnesi } = useXrayBaglanti(false, ilk);
  if (hedef !== "xray") return null;
  return (
    <Kart baslik="Xray bağlantısı">
      <div data-testid="xray-baglanti-testi">
        <p className="soluk kucuk">Yayın hedefi Xray Cloud. Test yalnız kimlik doğrulamayı dener; Xray'e kayıt yazmaz.</p>
        {baglanti?.ok && (
          <Uyari ton="basari" baslik="Xray bağlantısı çalışıyor">
            {baglanti.zaman ? `Son kontrol ${tarih(baglanti.zaman)}.` : "Kimlik doğrulama başarılı."}
          </Uyari>
        )}
        {baglanti && !baglanti.ok && (
          <Uyari ton="hata" baslik={xrayHataBasligi(baglanti.sinif)}>
            {baglanti.mesaj}
          </Uyari>
        )}
        {hata && <HataKutusu hata={hata} kaynak={hataNesnesi} />}
        <EylemCubugu>
          <IslemDugmesi izin="publish.preview" tur="ikincil" calisiyor={calisiyor} onClick={() => void kontrolEt(true)}>
            Xray bağlantısını test et
          </IslemDugmesi>
        </EylemCubugu>
      </div>
    </Kart>
  );
}
