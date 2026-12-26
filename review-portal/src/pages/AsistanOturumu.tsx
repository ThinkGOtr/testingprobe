// AP → TP "TP kaydı" bağlantısı (e2e 2026-12-26 A-05): Agent Probe etkileşim ayrıntısı
// `/asistan/oturum/<sohbet kimliği>` adresine bağlanır. Asistan sohbeti kullanıcıya özeldir (sunucu
// yalnız sahibine döndürür); sohbet okunabiliyorsa asistan paneli o sohbetle açılır ve kullanıcı ana
// sayfaya yönlendirilir, okunamıyorsa (başka kullanıcının sohbeti, silinmiş ya da saklama süresi dolmuş)
// "Sayfa bulunamadı" yerine nedeni anlatan bir ekran çizilir.
import { useEffect, useState } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router-dom";
import { PID_PARAMETRESI } from "../lib/proje";
import { ApiError } from "../api/http";
import { asistanApi } from "../api/asistan";
import { acSekme } from "../components/asistan/kontrol";
import { BosDurum, Kart, SayfaBasligi, Yukleniyor } from "../components/ui";

const KIMLIK_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type Durum = "okunuyor" | "acildi" | "yok" | "hata";

export function AsistanOturumu() {
  const { id = "" } = useParams();
  const [arama] = useSearchParams();
  const gecerli = KIMLIK_RE.test(id);
  // `?pid=` (D-07): proje seçici önce projeyi değiştirir ve parametreyi atar; sohbet proje kapsamlı
  // olduğu için o bitmeden okunmaz.
  const pidBekliyor = arama.has(PID_PARAMETRESI);
  const [durum, setDurum] = useState<Durum>(gecerli ? "okunuyor" : "yok");
  useEffect(() => {
    if (!gecerli || pidBekliyor) return;
    let canli = true;
    asistanApi
      .mesajlar(id)
      .then(() => {
        if (!canli) return;
        acSekme("sohbet", { sohbetAc: id });
        setDurum("acildi");
      })
      .catch((e: unknown) => {
        if (!canli) return;
        setDurum(e instanceof ApiError && (e.status === 404 || e.status === 403) ? "yok" : "hata");
      });
    return () => {
      canli = false;
    };
  }, [id, gecerli, pidBekliyor]);
  if (durum === "okunuyor") return <Yukleniyor metin="Asistan oturumu açılıyor…" />;
  if (durum === "acildi") return <Navigate to="/" replace />;
  return (
    <>
      <SayfaBasligi baslik="Asistan oturumu" />
      <Kart>
        <BosDurum baslik={durum === "yok" ? "Bu asistan oturumu açılamıyor." : "Asistan oturumu şu an okunamadı."}>
          {durum === "yok"
            ? "Asistan sohbetleri yalnız sohbeti başlatan kullanıcıya görünür; oturum silinmiş ya da saklama süresi dolmuş da olabilir. Etkileşimin soru ve cevabı Agent Probe'daki kayıtta durur."
            : "Biraz sonra yeniden deneyin."}{" "}
          <Link to="/">Ana sayfaya dön</Link>
        </BosDurum>
      </Kart>
    </>
  );
}
