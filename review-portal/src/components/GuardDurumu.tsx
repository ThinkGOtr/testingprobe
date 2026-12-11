// AP Guard gereksinim kararının gösterimi (AP-ÜRÜNLEŞTİRME v4.1 §5.4): gözlem bilgi satırı (admin/auditor),
// "Denetlenmedi" çipi, "AP bekleniyor" rozeti ve Koruma modu engel banner'ı (uyarı tonu; hata değil).
// Bulunan bölüm düz metindir (tıklanamaz); görünmez karakterler ⟦U+200B⟧ biçiminde yazılır.
import { useState } from "react";
import { api } from "../api/client";
import type { ApDurumu, GuardBilgisi } from "../api/types";
import { useOturum } from "../auth";
import { GOZLEM_ROLLERI, GUARD_METNI, bulguKonumu, gorunmezleriGoster, guardSanalDurum, kisaOlayNo } from "../lib/guard";
import { tarih } from "../lib/format";
import { useBildirim } from "./Bildirim";
import { KopyalaDugmesi } from "./tasarim";
import { Cip, DisBaglanti, HataKutusu } from "./ui";
import { useIslem } from "../hooks";

/** Liste/özet rozeti: durdu → "Güvenlik kontrolünde durdu", bekleniyor → "AP bekleniyor", denetlenmedi → gri çip. */
export function GuardRozeti({ guard }: { guard: GuardBilgisi | null | undefined }) {
  const s = guardSanalDurum(guard);
  if (!s) return null;
  return (
    <span data-testid="guard-rozeti">
      <Cip ton={s.ton} title={guard?.durum === "denetlenmedi" ? GUARD_METNI.denetlenmedi : undefined}>
        {s.etiket}
      </Cip>
    </span>
  );
}

/** Gereksinim ayrıntısının üst alanı. Göstermeyecekse null döner. */
export function GuardDurumu({
  requirementId,
  guard,
  jiraUrl,
  degisti,
  saltOkunur = false,
  apDurumu = null,
}: {
  requirementId: string;
  guard: GuardBilgisi | null | undefined;
  jiraUrl: string | null;
  degisti?: () => void;
  /** Denetçi görünümü: banner'daki eylem düğmeleri çizilmez (yalnız bilgi). */
  saltOkunur?: boolean;
  /** Proje düzeyi AP durumu; `onay_bekleniyor` iken gözlem satırı yerine açıklayıcı durum. */
  apDurumu?: ApDurumu | null;
}) {
  const rol = useOturum().kullanici?.rol ?? null;
  // Duman E-1: onay yokken guard verisi oluşmaz; gözlem satırını görecek rollere nedenini söyle.
  const onaySatiri = <OnayBekleniyor goster={apDurumu === "onay_bekleniyor" && !!rol && GOZLEM_ROLLERI.has(rol)} />;
  if (!guard) return onaySatiri;
  const gozlemSatiri =
    // Gözlem modu TP'yi asla bloklamaz: yalnız bilgi satırı (admin/denetçi), ve yalnız gözlem
    // modunda gerçekten olay varken (AP'siz/temiz projede "0 olay" gösterilmez; kod-tur1 K12).
    guard.gozlem_olay_sayisi != null &&
    guard.gozlem_olay_sayisi > 0 &&
    guard.mode === "shadow" &&
    rol &&
    GOZLEM_ROLLERI.has(rol) ? (
      <p className="soluk kucuk" data-testid="guard-gozlem">
        Agent Probe gözlem: {guard.gozlem_olay_sayisi} olay{guard.olay_no || guard.check_id ? ` (${guard.olay_no ?? guard.check_id})` : ""}
      </p>
    ) : null;
  if (guard.durum === "durdu") {
    return (
      <>
        <GuardBanner requirementId={requirementId} guard={guard} jiraUrl={jiraUrl} degisti={degisti} saltOkunur={saltOkunur} />
        {gozlemSatiri}
        {onaySatiri}
      </>
    );
  }
  if (guard.durum === "denetlenmedi") {
    return (
      <>
        <p data-testid="guard-denetlenmedi">
          <Cip ton="notr">{GUARD_METNI.denetlenmedi}</Cip>
        </p>
        {gozlemSatiri}
        {onaySatiri}
      </>
    );
  }
  if (guard.durum === "temel") {
    return (
      <div className="uyari-kutusu uyari-uyari guard-temel" role="note" data-testid="guard-temel">
        <strong>{GUARD_METNI.temelBaslik}</strong>
        <p>{GUARD_METNI.temelAciklama}</p>
        {guard.bulgular.length > 0 && (
          <p>
            <strong>Nerede:</strong> {guard.bulgular.map((b) => bulguKonumu(b)).join("; ")}
          </p>
        )}
        <p className="soluk kucuk">{GUARD_METNI.temelEk}</p>
        {onaySatiri}
      </div>
    );
  }
  if (guard.durum === "bekleniyor") {
    return (
      <>
        <p data-testid="guard-bekleniyor">
          <Cip ton="bilgi">{GUARD_METNI.bekleniyor}</Cip>
        </p>
        {gozlemSatiri}
        {onaySatiri}
      </>
    );
  }
  return (
    <>
      {gozlemSatiri}
      {onaySatiri}
    </>
  );
}

function OnayBekleniyor({ goster }: { goster: boolean }) {
  if (!goster) return null;
  return (
    <p className="soluk kucuk" role="status" data-testid="guard-onay-bekleniyor">
      <Cip ton="bilgi">{GUARD_METNI.onayBekleniyor}</Cip> {GUARD_METNI.onayBekleniyorAciklama}
    </p>
  );
}

function GuardBanner({
  requirementId,
  guard,
  jiraUrl,
  degisti,
  saltOkunur,
}: {
  requirementId: string;
  guard: GuardBilgisi;
  jiraUrl: string | null;
  degisti?: () => void;
  saltOkunur: boolean;
}) {
  const yeniden = useIslem();
  const inceleme = useIslem();
  const bildir = useBildirim();
  const [istendi, setIstendi] = useState(false);
  const kisa = kisaOlayNo(guard);
  const tam = guard.olay_no ?? guard.check_id;
  const son = guard.son_degisiklik;
  return (
    <div className="uyari-kutusu uyari-uyari guard-banner" role="note" data-testid="guard-banner">
      <strong>{GUARD_METNI.bannerBaslik}</strong>
      <p>{GUARD_METNI.bannerAciklama}</p>
      {guard.bulgular.length > 0 && (
        <div data-testid="guard-nerede">
          <strong>Nerede:</strong>{" "}
          {guard.bulgular.map((b, i) => (
            <span key={i}>
              {i > 0 && "; "}
              {bulguKonumu(b)}
            </span>
          ))}
          {son && (son.kim || son.zaman) && (
            <span className="soluk">
              {" "}
              · son değişiklik: {[son.kim, son.zaman ? tarih(son.zaman) : null].filter(Boolean).join(", ")}
            </span>
          )}
          {jiraUrl && (
            <>
              {" "}
              <DisBaglanti href={jiraUrl}>Jira'da aç</DisBaglanti>
            </>
          )}
        </div>
      )}
      {guard.bulgular.some((b) => b.metin) && (
        <div data-testid="guard-bolum">
          <strong>Bulunan bölüm:</strong>
          {guard.bulgular
            .filter((b) => b.metin)
            .map((b, i) => (
              <pre key={i} className="guard-bolum kucuk">
                {gorunmezleriGoster(b.metin ?? "")}
              </pre>
            ))}
        </div>
      )}
      {!saltOkunur && <div>
        <strong>Ne yapabilirsiniz:</strong>
        <ol>
          <li>
            {GUARD_METNI.duzelt}{" "}
            <button
              type="button"
              className="dugme dugme-ikincil dugme-kucuk"
              disabled={yeniden.calisiyor}
              onClick={async () => {
                const s = await yeniden.calistir(() => api.guardYenidenKontrol(requirementId));
                if (s !== undefined) {
                  bildir("Yeniden kontrol başlatıldı.");
                  degisti?.();
                }
              }}
            >
              {GUARD_METNI.yenidenKontrol}
            </button>
          </li>
          <li>
            {GUARD_METNI.incele}{" "}
            <button
              type="button"
              className="dugme dugme-ikincil dugme-kucuk"
              disabled={inceleme.calisiyor || istendi}
              onClick={async () => {
                const s = await inceleme.calistir(() => api.guardIncelemeIste(requirementId));
                if (s !== undefined) {
                  setIstendi(true);
                  bildir("İnceleme isteğiniz Agent Probe'a iletildi.");
                }
              }}
            >
              {istendi ? "İnceleme istendi" : GUARD_METNI.incelemeIste}
            </button>
            ; {GUARD_METNI.inceleSonrasi}
          </li>
        </ol>
      </div>}
      {yeniden.hata && <HataKutusu hata={yeniden.hata} kaynak={yeniden.hataNesnesi} />}
      {inceleme.hata && <HataKutusu hata={inceleme.hata} kaynak={inceleme.hataNesnesi} />}
      {kisa && tam && (
        <p className="kucuk" data-testid="guard-olay-no">
          Olay no: <span className="mono">…{kisa}</span> <KopyalaDugmesi deger={tam} etiket="Olay numarasını kopyala" />
        </p>
      )}
    </div>
  );
}
