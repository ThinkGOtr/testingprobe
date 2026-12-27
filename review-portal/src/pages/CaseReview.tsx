import { useEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useOlay } from "../api/events";
import type { AcikSorularYaniti } from "../api/acikSoruTipleri";
import type { BazKaynagi, CaseMetrikleri, KodUretimIsi, ManuelBaz, OtomatikKodSonucu, TestCase, TopluKararYaniti, TopluOtomatikKod } from "../api/types";
import { ApiError, hataMesaji } from "../api/http";
import { bazKaynagiUyarla, manuelBazUyarla } from "../api/uyumFaz5";
import { useCaseKisitli, useIzin, useKisiAdi, useOturum } from "../auth";
import { AcikSorularPaneli } from "../components/AcikSorular";
import { BAZ_KAYNAGI } from "../components/BazDegerKarti";
import { ACIK_SORULAR_ID, CASE_KARARLARI_ID, CaseDurumSeridi, DENETIM_ID, kararBekleyenMetni, useCaseListesineGit, yayinAcikMi } from "../components/CaseDurumSeridi";
import { AcMetinleri, caseCapasi, GORULDU_KURALI, goruntulemeAnahtari, goruntulenenKumesi, goruntulemeyiUnut, otomatikKodMetni } from "../components/CaseKarti";
import { CaseListesi } from "../components/CaseListesi";
import { DerinlestirmePaneli } from "../components/DerinlestirmePaneli";
import { GherkinIndir } from "../components/GherkinIndir";
import { DenetimPaneli, gonderBirincilMi, ReviewPaneli } from "../components/KalitePanelleri";
import { BeklentiDogruluguMetrigi, KaliteSaglayici, kararTablolariYolu } from "../components/kalite/oracle";
import { KapsamPaneli } from "../components/KapsamPaneli";
import { BosDurum, Cip, HataKutusu, IslemDugmesi, Kart, Metrik, ReplayRozeti, Uyari } from "../components/ui";
import { useBildirim } from "../components/Bildirim";
import { YeniCaseBolumu } from "../components/YeniCase";
import { cakisanKapsamKimlikleri, kayitOzeti, yeniCaseAcilirMi } from "../lib/yeniCase";
import { gereksinimDurumu } from "../lib/etiketler";
import { izinNedeni } from "../lib/yetki";
import { DetaySayfasi, OzetKarti, type DetaySekmesi } from "../components/DetaySayfasi";
import { MetaSatiri } from "../components/tasarim";
import "../stiller/detay-case.css";
import { HedefOlcer } from "../components/Grafikler";
import { useGeciktirilmis, useGuvenlikYoklamasi, useVeri } from "../hooks";
import { caseEski, dogrulamayiYay, gonderilmemisSoruSayisi } from "../lib/caseV3";
import { dolar, sure, yuzde } from "../lib/format";
import { siradakiAdim, siradakiMetni, surumDurumCumlesi, surumKumeleri, varsayilanSurum, type CaseSurumu } from "../lib/durumModeli";
import { ONIZLEME_YETKISI_YOK } from "./Yayin";

const ONAYLI = new Set(["approved", "published"]);
/** Serbest metin gereksinimde onaylı case'lerden sonraki adım (B3): Jira yayını yok, kod üretimi. */
export const KOD_URETIMI_YOLU = "/kod";

/** Düzeltme küçük mü: core bayrağı (`kucuk_duzeltme`) varsa o, yoksa §12 eşiği (ölçü ≤ 0,15). */
const kucukMu = (c: TestCase) => c.kucuk_duzeltme ?? (c.duzeltme_olcusu ?? 1) <= 0.15;

/**
 * Case sayaçları. Durum esastır: "Taslağa al" sonrası case `draft`'a döner ama core'un son karar
 * kaydı (`karar`) önceki kararı göstermeye devam eder — bu yüzden bekleyen = `draft`.
 * §12 kabul = onay + küçük düzeltmeyle onay / üretilen (yerel yaklaşık; çekirdek ölçümü varsa o).
 */
/** Core `TP_CT_REVIEW_MIN_S` varsayılanı (5 sn): bunun altındaki review süresi betik/API onayıdır, insan review'u sayılmaz. */
export const REVIEW_TABANI_MS = 5000;

export interface CaseBazi extends ManuelBaz {
  /** Baz değer (ms); ölçülmediyse null. Varsayılan (ortam) değer de burada durur ama kazanca girmez. */
  ms: number | null;
}

/**
 * Story başına manuel case hazırlama süresi (baz değer, TEKNIK-TASARIM §1.6/§12) ve KAYNAĞI.
 * Çekirdek `case-metrics` → `manuel_baz {deger_s, kaynak, giren, zaman, not}` (yoksa
 * `manuel_baz_ms` + `manuel_baz_kaynagi`). Kaynak bildirmeyen değer ölçüm sayılmaz (varsayılan).
 * Portal kendi baz değerini üretmez (derleme ayarı yok): değer yoksa "ölçülmedi".
 */
export function caseBazi(m?: CaseMetrikleri | null): CaseBazi {
  const yok: CaseBazi = { ms: null, deger_s: null, kaynak: "olculmedi", giren: null, zaman: null, not: null };
  if (!m) return yok;
  const ic = m.manuel_baz !== undefined && m.manuel_baz !== null ? manuelBazUyarla(m.manuel_baz) : undefined;
  if (ic) return { ...ic, ms: ic.deger_s === null ? null : Math.round(ic.deger_s * 1000) };
  const ms = typeof m.manuel_baz_ms === "number" && m.manuel_baz_ms > 0 ? m.manuel_baz_ms : null;
  if (ms === null) return yok;
  const ham = m.manuel_baz_kaynagi;
  const kaynak: BazKaynagi = ham === undefined || ham === null ? "varsayilan" : bazKaynagiUyarla(ham);
  if (kaynak === "olculmedi") return yok;
  return { ms, deger_s: ms / 1000, kaynak, giren: null, zaman: null, not: null };
}

/**
 * Review süresi kartının alt metni, süre ölçüm sayılmadığında. Toplu onay (K20) ayrı kategoridir:
 * kısa süre "betik/API onayı" diye yazılmaz (insan kararıdır ama kart başına süre vermez).
 */
export function reviewSuresiAlti(
  ozet: { reviewSure: number; topluOnay?: number },
  taban: number,
  tabanAlti: boolean,
): string {
  if (!tabanAlti) return "henüz ölçülmedi";
  if ((ozet.topluOnay ?? 0) > 0)
    return `ölçülmedi — toplu onay (${ozet.topluOnay} case): kart başına review süresi ölçülmez`;
  return `ölçülmedi — ${taban / 1000} sn altı (${sure(ozet.reviewSure)}): betik/API onayı, insan review'u sayılmaz`;
}

export const KAZANC_REPLAY_NEDENI = "REPLAY: AI süresi ölçülmedi — kazanç hesaplanmaz (verimlilik iddiası değil)";

/**
 * Story kazancı (Kontrol Kulesi / core `kazanc_orani` ile aynı kural): yalnızca story'ye özel
 * ÖLÇÜLMÜŞ baz değerle (`olcum`) ve insan review süresi ölçülmüşse (≥ taban) hesaplanır.
 * Varsayılan baz değer kazanca girmez; 5 sn altı (betik/API) review ölçüm sayılmaz; AI süresi
 * ölçülmemişse (REPLAY) oran hesaplanmaz.
 */
export function caseKazanci(
  baz: CaseBazi,
  ozet: { aiSure: number; reviewSure: number; olculenReview: number; topluOnay?: number },
  aiOlculmedi: boolean,
  taban = REVIEW_TABANI_MS,
): { oran: number | null; reviewOlculdu: boolean; hazirlikMs: number | null; neden: string | null } {
  const reviewOlculdu = ozet.olculenReview > 0 && ozet.reviewSure >= taban;
  const hazirlikMs = reviewOlculdu ? (aiOlculmedi ? ozet.reviewSure : ozet.aiSure + ozet.reviewSure) : null;
  let neden: string | null = null;
  if (baz.kaynak === "olculmedi" || baz.ms === null) neden = "baz değer ölçülmedi — kazanç hesaplanmaz";
  else if (baz.kaynak !== "olcum") neden = "ölçülmedi — varsayılan baz değer kazanca girmez";
  else if (!reviewOlculdu)
    neden =
      ozet.olculenReview > 0
        ? (ozet.topluOnay ?? 0) > 0
          ? "toplu onay: kart başına review süresi ölçülmedi — kazanç hesaplanmaz"
          : `review ${taban / 1000} sn altı (betik/API onayı) — kazanç hesaplanmaz`
        : "henüz review süresi ölçülmedi";
  // REPLAY: AI süresi ölçülmedi → yalnız review süresiyle oran, verimlilik iddiası değildir
  // (core `kazanca_girer`, Kontrol Kulesi `kazancOzeti` ile aynı kural; hedef %30–50'ye karşı gösterilmez).
  else if (aiOlculmedi) neden = KAZANC_REPLAY_NEDENI;
  const oran = neden === null && baz.ms && hazirlikMs ? 1 - hazirlikMs / baz.ms : null;
  return { oran, reviewOlculdu, hazirlikMs, neden: oran === null && neden === null ? "hazırlık süresi ölçülmedi" : neden };
}

/**
 * AI çağrılarının modu: hepsi kayıttan (replay / replay_miss) ise süre ve maliyet ölçülmemiştir
 * (REPLAY 0 ms / 0 token kaydeder); "0 ms / $0,00" ölçüm gibi gösterilmez. Bilinmiyorsa null.
 */
export function aiModu(caseler: TestCase[], m?: CaseMetrikleri | null): "live" | "replay" | "replay_miss" | "karisik" | null {
  const modlar = new Set<string>();
  if (m && Object.keys(m.ai_cagri_modlari ?? {}).length) {
    for (const [k, n] of Object.entries(m.ai_cagri_modlari)) if (n > 0) modlar.add(k);
  } else {
    for (const c of caseler) if (c.ai_generated && c.mode) modlar.add(c.mode);
  }
  if (modlar.size === 0) return null;
  if (!modlar.has("live")) return modlar.has("replay_miss") ? "replay_miss" : "replay";
  return modlar.size === 1 ? "live" : "karisik";
}

/** Test Uzmanının kararı (ölçümler bunu sayar, ANALIZ 012 §5); eski kayıtlarda Analist `approve` kabul sayılır. */
export const testciKarari = (c: TestCase) => c.testci_karari ?? (c.karar === "send_back" ? null : c.karar);

export function caseOzeti(caseler: TestCase[], m?: CaseMetrikleri | null) {
  const onayli = caseler.filter((c) => ONAYLI.has(c.durum));
  const kabulMu = (c: TestCase) => testciKarari(c) === "accept" || testciKarari(c) === "approve";
  const onay = onayli.filter(kabulMu).length;
  const duzeltilmis = onayli.filter((c) => testciKarari(c) === "edit").length;
  const kararli = caseler.filter((c) => c.durum !== "draft");
  const kucukDuzeltme = kararli.filter((c) => testciKarari(c) === "edit" && kucukMu(c)).length;
  const ret = caseler.filter((c) => c.durum === "rejected").length;
  const bekleyen = caseler.filter((c) => c.durum === "draft").length;
  const hazir = caseler.filter((c) => c.durum === "ready").length;
  const olculen = caseler.filter((c) => c.review_sure_ms !== null);
  const yerel = {
    /** 015 K15: AI'ın ürettiği case sayısı (elle yazılan ve ilişkiden türetilen sayılmaz; core `uretilen` ile aynı). */
    uretilen: caseler.filter((c) => c.ai_generated).length,
    /** 015: Test Uzmanının elle eklediği case sayısı (ayrı gösterilir). */
    elle: caseler.filter((c) => c.kanal === "manuel").length,
    onay,
    duzeltilmis,
    ret,
    bekleyen,
    /** Test Uzmanı kabul etti, Analist son onayı bekleniyor. */
    hazir,
    /** Hiç karar yoksa null: "%0 hedefin altında" denmez. */
    kabulOrani: caseler.length && kararli.length ? (kararli.filter(kabulMu).length + kucukDuzeltme) / caseler.length : (null as number | null),
    /** Kabul oranının kaynağı: çekirdek ölçümü (ilk karara göre, §12) ya da ekrandaki son durum. */
    kabulKaynagi: "yerel" as "cekirdek" | "yerel",
    aiSure: caseler.reduce((a, c) => a + c.ai_sure_ms, 0),
    reviewSure: olculen.reduce((a, c) => a + (c.review_sure_ms ?? 0), 0),
    /** Review süresi ölçülen (görüntüleme → karar) case sayısı ve ortalaması. */
    olculenReview: olculen.length,
    ortReviewSure: olculen.length ? olculen.reduce((a, c) => a + (c.review_sure_ms ?? 0), 0) / olculen.length : 0,
    maliyet: caseler.reduce((a, c) => a + c.maliyet_usd, 0),
    /** K20 toplu kararla verilen karar sayısı (yalnız çekirdek ölçümünden; yerelde bilinmez). */
    topluOnay: 0,
  };
  if (!m) return yerel;
  return {
    ...yerel,
    kabulOrani: m.karar_verilen > 0 ? m.kabul_orani : null,
    kabulKaynagi: "cekirdek" as const,
    uretilen: m.uretilen,
    aiSure: m.ai_sure_ms,
    reviewSure: m.review_sure_ms,
    ortReviewSure: m.ort_review_sure_ms ?? 0,
    topluOnay: m.toplu_onay_sayisi ?? 0,
    maliyet: m.maliyet_usd,
  };
}

/** Toplu onay isteğinin üst sınırı (core 1..200 öğe); fazlası sırayla parçalanır. */
export const TOPLU_UST_SINIR = 200;

/** 012 toplu karar türü: Test Uzmanı `accept` (taslak → onaya hazır), Analist `approve` (onaya hazır → onaylı). */
export type TopluKararTuru = "accept" | "approve";

/** Toplu kararın beklediği durum (core: kabul taslakta, son onay `ready`'de). */
const TOPLU_DURUM: Record<TopluKararTuru, TestCase["durum"]> = { accept: "draft", approve: "ready" };

/**
 * 013 §3.2/K3/K13' toplu karar adayları (012): kararı bekleyen durumdaki (kabulde `draft`, son onayda
 * `ready`), bu oturumda kartı en az 3 sn kesintisiz görünür kalan (yerel küme; anahtar
 * `goruntulemeAnahtari`) ve engeli olmayan case'ler. Sunucunun `goruldu` bayrağı tek başına uygun
 * saymaz (tur 3 QA #3): kart bir an görünse de sunucuda kayıt açılır. Sunucu yine kendi ≥ 3 sn
 * şartını uygular. `taslaklar`: kararı bekleyen case'ler (adı tarihsel).
 */
export function topluOnayAdaylari(caseler: TestCase[], gorulenler: ReadonlySet<string> = new Set(), karar: TopluKararTuru = "accept") {
  const taslaklar = caseler.filter((c) => c.durum === TOPLU_DURUM[karar]);
  const goruldu = (c: TestCase) => gorulenler.has(goruntulemeAnahtari(c));
  return {
    taslaklar,
    uygun: taslaklar.filter((c) => goruldu(c) && !c.onay_engeli),
    gorulmeyen: taslaklar.filter((c) => !goruldu(c)).length,
    engelli: taslaklar.filter((c) => goruldu(c) && !!c.onay_engeli).length,
    goruldu,
  };
}

/** Teyit anındaki hedef: id + ekranda görülen hash (liste değişirse teyit sıfırlanır). */
type HedefOge = Pick<TestCase, "id" | "icerik_hash">;
const hedefImzasi = (l: HedefOge[]) => l.map((c) => `${c.id}:${c.icerik_hash}`).join("|");

export interface TopluOnayCiktisi {
  yanit: TopluKararYaniti;
  /** Bir parça başarısız olduysa hatası (önceki parçaların sonucu `yanit`ta kalır). */
  hata: unknown;
  /** Hata yüzünden gönderilemeyen öğe sayısı. */
  gonderilmeyen: number;
  /** Parça başına açılan `codegen.otomatik` işleri (200'ü aşan onayda birden çok; sırayla). */
  kodIsleri?: string[];
  /** Toplu karar türü (yoksa `approve`: son onay). */
  karar?: TopluKararTuru;
}

/** Parçaların üst düzey otomatik kod sonuçlarını birleştirir (K16: parça başına tek iş). */
function otokodBirlestir(a: TopluOtomatikKod | null, b: TopluOtomatikKod | null): TopluOtomatikKod | null {
  if (!a) return b;
  if (!b) return a;
  const durum = a.durum === "kuyrukta" || b.durum === "kuyrukta" ? "kuyrukta" : a.durum === "kapali" || b.durum === "kapali" ? "kapali" : "yok";
  const atlanan = a.atlanan || b.atlanan ? [...(a.atlanan ?? []), ...(b.atlanan ?? [])] : undefined;
  return { durum, job_id: b.job_id ?? a.job_id, case_sayisi: a.case_sayisi + b.case_sayisi, ...(atlanan ? { atlanan } : {}) };
}

/**
 * İstekleri 200'lük parçalar halinde sırayla gönderir, sonuçları birleştirir. Bir parça hata verirse
 * durur; o ana kadarki sonuç kaybolmaz (kısmi sonuç + hata döner, fırlatmaz).
 */
export async function topluOnayla(
  ogeler: HedefOge[],
  gonder: (p: HedefOge[]) => Promise<TopluKararYaniti> = (p) => api.topluKarar("approve", p),
  karar: TopluKararTuru = "approve",
): Promise<TopluOnayCiktisi> {
  const yanit: TopluKararYaniti = { sonuclar: [], ozet: { onaylandi: 0, atlandi: 0, hata: 0 }, otomatik_kod: null };
  const kodIsleri: string[] = [];
  for (let i = 0; i < ogeler.length; i += TOPLU_UST_SINIR) {
    try {
      const y = await gonder(ogeler.slice(i, i + TOPLU_UST_SINIR));
      yanit.sonuclar.push(...y.sonuclar);
      yanit.ozet.onaylandi += y.ozet.onaylandi;
      yanit.ozet.atlandi += y.ozet.atlandi;
      yanit.ozet.hata += y.ozet.hata;
      yanit.otomatik_kod = otokodBirlestir(yanit.otomatik_kod, y.otomatik_kod);
      const is_ = y.otomatik_kod?.durum === "kuyrukta" ? y.otomatik_kod.job_id : null;
      if (is_ && !kodIsleri.includes(is_)) kodIsleri.push(is_);
    } catch (e) {
      return { yanit, hata: e, gonderilmeyen: ogeler.length - i, kodIsleri, karar };
    }
  }
  return { yanit, hata: null, gonderilmeyen: 0, kodIsleri, karar };
}

const OTOKOD_ETIKET = { kuyrukta: "kuyrukta", kapali: "kapalı", atlandi: "atlandı", reddedildi: "başlatılamadı", hata: "hata" } as const;

/** Toplu onayın kod üretimi notu (K16: tek arka plan işi; eski core öğe başına gönderir). */
export function topluOtokodMetni(y: TopluKararYaniti, isSayisi = 1): string | null {
  const o = y.otomatik_kod;
  if (o) {
    const m = o.atlanan?.length ?? 0;
    const atlananNotu = m > 0 ? ` ${m} case kod üretimine alınmadı (aşağıda nedeni).` : "";
    if (o.durum === "kuyrukta")
      return `Otomatik kod üretimi: ${o.case_sayisi} case için web kodu üretimi kuyruğa alındı (${isSayisi > 1 ? `${isSayisi} arka plan işi; her 200 case'lik parça için bir iş` : "tek arka plan işi"}).${atlananNotu}`;
    if (o.durum === "kapali") return "Otomatik kod üretimi kapalı (Otomasyon ayarı); kodu Kod üretimi ekranından başlatın.";
    if (m > 0) return `Otomatik kod üretimi başlatılmadı: onaylanan ${m} case'in hiçbiri kod üretimine alınmadı (aşağıda nedeni).`;
    return y.ozet.onaylandi > 0 ? "Otomatik kod üretimi başlatılmadı: üretilecek case yok." : null;
  }
  const eski = y.sonuclar.filter((s) => s.durum === "onaylandi" && s.otomatik_kod);
  if (eski.length === 0) return null;
  const sayac = new Map<string, number>();
  for (const s of eski) sayac.set(s.otomatik_kod!.durum, (sayac.get(s.otomatik_kod!.durum) ?? 0) + 1);
  return `Otomatik kod üretimi: ${[...sayac.entries()].map(([d, n]) => `${n} ${OTOKOD_ETIKET[d as keyof typeof OTOKOD_ETIKET] ?? d}`).join(" · ")}${
    sayac.has("kapali") ? " (Otomasyon ayarından kapalı; kodu Kod üretimi ekranından başlatın)" : ""
  }`;
}

export interface TopluSonucDurumu {
  cikti: TopluOnayCiktisi;
  /** Gönderilen case'ler (ad gösterimi; liste yenilenince de ad kaybolmasın). */
  caseler: TestCase[];
}

export const TOPLU_SONUC_BASLIK_ID = "toplu-onay-sonucu-baslik";

/** §10 (K13'): sunucu, görüntüleme kaydından hemen sonra gelen kararı bu nedenle atlar (case görülmüş sayılır). */
export const YENI_GORUNTULEME_NEDENI = "Görüntüleme yeni kaydedildi";
export const yeniGoruntulemeMi = (neden: string | null) => !!neden && neden.startsWith(YENI_GORUNTULEME_NEDENI);

const IS_DURUMU_ETIKETI: Record<KodUretimIsi["durum"], string> = {
  kuyrukta: "kuyrukta (henüz başlamadı)",
  calisiyor: "sürüyor",
  tamam: "bitti",
  hata: "hata verdi",
};
const OTOKOD_SONUC_ETIKETI: Record<OtomatikKodSonucu["durum"], { etiket: string; ton: "basari" | "uyari" | "hata" | "notr" }> = {
  kuyrukta: { etiket: "üretim başladı", ton: "basari" },
  atlandi: { etiket: "atlandı", ton: "uyari" },
  reddedildi: { etiket: "başlatılamadı", ton: "hata" },
  kapali: { etiket: "ayar kapalı", ton: "notr" },
  hata: { etiket: "hata", ton: "hata" },
};

/** Toplu onayın kod üretimi işinin case başına sonucu (`GET /automation/codegen-jobs/{job_id}`). */
function KodUretimIsiOzeti({ jobId, ad }: { jobId: string; ad: (id: string) => string }) {
  const is_ = useVeri(() => api.kodUretimIsi(jobId), [jobId]);
  const v = is_.veri;
  return (
    <div className="toplu-kod-isi" data-testid="kod-uretim-isi">
      {is_.yukleniyor && !v ? (
        <p className="soluk kucuk">Kod üretimi sonucu okunuyor…</p>
      ) : is_.hata && !v ? (
        <HataKutusu hata={is_.hata} kaynak={is_.hataNesnesi} yenile={() => void is_.yenile()} />
      ) : v ? (
        <>
          <p className="kucuk">
            Kod üretimi işi {IS_DURUMU_ETIKETI[v.durum]} · {v.case_sayisi} case
            {Object.entries(v.ozet).length > 0 &&
              ` · ${Object.entries(v.ozet)
                .map(([d, n]) => `${n} ${OTOKOD_SONUC_ETIKETI[d as OtomatikKodSonucu["durum"]]?.etiket ?? d}`)
                .join(" · ")}`}
          </p>
          {v.hata && <p className="kucuk hata-metin">{v.hata}</p>}
          {v.sonuclar.length > 0 && (
            <ul className="duz-liste kucuk" aria-label="Case başına kod üretimi sonucu">
              {v.sonuclar.map((o) => {
                const e = OTOKOD_SONUC_ETIKETI[o.durum];
                return (
                  <li key={o.case_id}>
                    <Cip ton={e.ton}>{e.etiket}</Cip> {ad(o.case_id)}
                    {o.neden && <> — {o.neden}</>}
                    {o.script_id && (
                      <>
                        {" "}
                        · <Link to={`/kod/${encodeURIComponent(o.script_id)}`}>Teste git</Link>
                      </>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          {(v.durum === "kuyrukta" || v.durum === "calisiyor") && (
            <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={() => void is_.yenile()}>
              Sonucu yenile
            </button>
          )}
        </>
      ) : null}
    </div>
  );
}

/** Bir kod üretimi işinin açılır özeti (200'ü aşan toplu onayda iş başına bir tane). */
function KodIsiCekmecesi({ jobId, sira, toplam, ad }: { jobId: string; sira: number; toplam: number; ad: (id: string) => string }) {
  const [acik, setAcik] = useState(false);
  const ayrintiId = `toplu-kod-isi-ayrinti-${sira}`;
  const ek = toplam > 1 ? ` (iş ${sira}/${toplam})` : "";
  return (
    <>
      <button type="button" className="dugme dugme-hayalet dugme-kucuk" aria-expanded={acik} aria-controls={ayrintiId} onClick={() => setAcik((a) => !a)}>
        {acik ? `Kod üretimi sonucunu gizle${ek}` : `Kod üretimi sonucunu göster${ek}`}
      </button>
      <div id={ayrintiId}>{acik && <KodUretimIsiOzeti jobId={jobId} ad={ad} />}</div>
    </>
  );
}

export function TopluOnaySonucu({ sonuc, kapat }: { sonuc: TopluSonucDurumu; kapat: () => void }) {
  const { yanit, hata, gonderilmeyen } = sonuc.cikti;
  const ad = (id: string) => {
    const c = sonuc.caseler.find((x) => x.id === id);
    return c ? `#${c.sira_no} ${c.icerik.title}` : id;
  };
  const sorunlu = yanit.sonuclar.filter((s) => s.durum !== "onaylandi");
  // Eski core: öğe başına otomatik kod notu (yeni core'da öğe `otomatik_kod` null).
  const otokodSorunlu = yanit.otomatik_kod
    ? []
    : yanit.sonuclar.filter((s) => s.durum === "onaylandi" && s.otomatik_kod && s.otomatik_kod.durum !== "kuyrukta" && s.otomatik_kod.durum !== "kapali");
  // Eski çağıranlar `kodIsleri` vermeyebilir: birleşik sonuçtaki tek iş kullanılır.
  const kodIsleri =
    sonuc.cikti.kodIsleri ?? (yanit.otomatik_kod?.durum === "kuyrukta" && yanit.otomatik_kod.job_id ? [yanit.otomatik_kod.job_id] : []);
  const otokod = topluOtokodMetni(yanit, kodIsleri.length);
  const otokodAtlanan = yanit.otomatik_kod?.atlanan ?? [];
  const yeniGoruntuleme = sorunlu.filter((s) => s.durum === "atlandi" && yeniGoruntulemeMi(s.neden)).length;
  const kabul = sonuc.cikti.karar === "accept";
  const ton = hata || yanit.ozet.hata > 0 ? "hata" : yanit.ozet.atlandi > 0 ? "uyari" : "basari";
  return (
    <div className={`kart toplu-sonuc toplu-sonuc-${ton}`} data-ton={ton} role="status" data-testid="toplu-onay-sonucu">
      <h3 tabIndex={-1} className="toplu-sonuc-baslik" id={TOPLU_SONUC_BASLIK_ID}>
        {kabul ? "Toplu kabul" : "Toplu onay"}: {yanit.ozet.onaylandi} {kabul ? "kabul edildi" : "onaylandı"} · {yanit.ozet.atlandi} atlandı{yanit.ozet.hata > 0 && ` · ${yanit.ozet.hata} hata`}
        {gonderilmeyen > 0 && ` · ${gonderilmeyen} gönderilemedi`}
      </h3>
      {hata != null && (
        <HataKutusu
          hata={`${yanit.sonuclar.length > 0 ? `İlk ${yanit.sonuclar.length} case işlendi; kalan ${gonderilmeyen} case gönderilemedi. ` : ""}${hataMesaji(hata)}`}
          kaynak={hata}
        />
      )}
      {sorunlu.length > 0 && (
        <ul className="duz-liste kucuk" aria-label={kabul ? "Kabul edilmeyen case'ler" : "Onaylanmayan case'ler"}>
          {sorunlu.map((s) => (
            <li key={s.case_id}>
              <Cip ton={s.durum === "hata" ? "hata" : "uyari"}>{s.durum === "hata" ? "hata" : "atlandı"}</Cip> {ad(s.case_id)}
              {s.neden && <> — {s.neden}</>}
            </li>
          ))}
        </ul>
      )}
      {yeniGoruntuleme > 0 && (
        <p className="kucuk" data-testid="toplu-yeni-goruntuleme">
          {yeniGoruntuleme} case az önce ekranınıza geldiği için atlandı: görüntüleme kaydı en az 3 saniyelik olmalı. Birkaç saniye sonra
          "{kabul ? "Toplu kabul" : "Toplu onayla"}" ile yeniden deneyin; bu case'ler görülmüş sayılır.
        </p>
      )}
      {otokod && (
        <p className="kucuk" data-testid="toplu-otokod">
          {otokod}
        </p>
      )}
      {otokodAtlanan.length > 0 && (
        <ul className="duz-liste kucuk" aria-label="Kod üretimine alınmayan case'ler">
          {otokodAtlanan.map((a) => (
            <li key={a.case_id}>
              {ad(a.case_id)} — {a.neden ?? "Süren ya da açık PR'lı bir üretim var; yeniden üretim Otomasyon Mühendisi kararıyla."}
            </li>
          ))}
        </ul>
      )}
      {kodIsleri.map((j, i) => (
        <KodIsiCekmecesi key={j} jobId={j} sira={i + 1} toplam={kodIsleri.length} ad={ad} />
      ))}
      {otokodSorunlu.length > 0 && (
        <ul className="duz-liste kucuk" aria-label="Otomatik kod üretimi notları">
          {otokodSorunlu.map((s) => (
            <li key={s.case_id}>
              {ad(s.case_id)}: {otomatikKodMetni(s.otomatik_kod!)}
            </li>
          ))}
        </ul>
      )}
      <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={kapat}>
        Özeti kapat
      </button>
    </div>
  );
}

/**
 * Toplu karar çubuğu (013 §3.5; 012): Analist "Seçili onayla (n)" / "Toplu onayla (n)" (onaya hazır
 * case'ler), Test Uzmanı "Seçili kabul et (n)" / "Toplu kabul (n)" (taslaklar). Tarayıcı diyaloğu yok;
 * onay portalın kendi onay kutusuyla verilir. Teyit açılınca hedef (id + hash) sabitlenir; liste
 * değişirse teyit sıfırlanır. Her case ekranda görülen hash'iyle gönderilir.
 */
function TopluOnayCubugu({
  karar,
  caseler,
  gorulenler,
  secili,
  setSecili,
  bitti,
  gonderilmemisSoru = 0,
}: {
  karar: TopluKararTuru;
  caseler: TestCase[];
  gorulenler: ReadonlySet<string>;
  secili: ReadonlySet<string>;
  setSecili: Dispatch<SetStateAction<Set<string>>>;
  /** İşlem bitti (başarılı, kısmi ya da hatalı): sonuç gösterilir, liste her durumda yenilenir. */
  bitti: (s: TopluSonucDurumu) => void;
  /**
   * 011 (UX4 Bulgu 2): PO'ya gönderilmemiş açık soru sayısı. Teyit kutusunda uyarı olarak söylenir;
   * engel değildir (K6 yalnız hazır olmayan case'i engeller).
   */
  gonderilmemisSoru?: number;
}) {
  const [calisiyor, setCalisiyor] = useState(false);
  const [onay, setOnay] = useState<"secili" | "tumu" | null>(null);
  const [anladim, setAnladim] = useState(false);
  const [anlik, setAnlik] = useState<HedefOge[]>([]);
  const [listeDegisti, setListeDegisti] = useState(false);
  const teyitRef = useRef<HTMLInputElement>(null);
  const tetikleyen = useRef<"secili" | "tumu" | null>(null);
  // Onay sonrası otomatik kod ayarı teyit açılırken taze okunur (K16; başka kullanıcı değiştirmiş olabilir).
  const [otokod, setOtokod] = useState<"okunuyor" | "acik" | "kapali" | "bilinmiyor">("okunuyor");
  const ayarIstegi = useRef(0);
  const { uygun, gorulmeyen, engelli } = topluOnayAdaylari(caseler, gorulenler, karar);
  const kabul = karar === "accept";
  const izin = kabul ? "case.decide" : "case.approve";
  const seciliUygun = uygun.filter((c) => secili.has(c.id));
  const hedef = onay === "tumu" ? uygun : seciliUygun;
  const imza = hedefImzasi(hedef);
  const notId = "toplu-onay-notu";

  // Teyit açıkken hedef liste değişirse (sessiz yenileme, yeni görüntüleme) teyit sıfırlanır.
  useEffect(() => {
    if (!onay || calisiyor) return;
    if (imza !== hedefImzasi(anlik)) {
      setAnlik(hedef.map((c) => ({ id: c.id, icerik_hash: c.icerik_hash })));
      setAnladim(false);
      setListeDegisti(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [imza, onay, calisiyor]);

  function ac(tur: "secili" | "tumu") {
    const no = ++ayarIstegi.current;
    setOtokod("okunuyor");
    // Kod üretimi yalnız son onayda (Test Uzmanı kabulü kod üretmez): ayar yalnız onayda okunur.
    if (!kabul)
      api
        .otomasyonAyarlari()
        .then((a) => no === ayarIstegi.current && setOtokod(a.otomatik_kod_uretimi.acik ? "acik" : "kapali"))
        .catch(() => no === ayarIstegi.current && setOtokod("bilinmiyor"));
    tetikleyen.current = tur;
    setOnay(tur);
    setAnladim(false);
    setListeDegisti(false);
    setAnlik((tur === "tumu" ? uygun : seciliUygun).map((c) => ({ id: c.id, icerik_hash: c.icerik_hash })));
    requestAnimationFrame(() => teyitRef.current?.focus());
  }

  function vazgec() {
    setOnay(null);
    setAnladim(false);
    const t = tetikleyen.current;
    tetikleyen.current = null;
    requestAnimationFrame(() => (document.querySelector(`[data-toplu="${t}"]`) as HTMLElement | null)?.focus());
  }

  async function onayla() {
    const gonderilen = anlik;
    const adlar = caseler.filter((c) => gonderilen.some((g) => g.id === c.id));
    setCalisiyor(true);
    try {
      const cikti = await topluOnayla(gonderilen, (p) => api.topluKarar(karar, p), karar);
      setOnay(null);
      setAnladim(false);
      tetikleyen.current = null;
      const onaylanan = new Set(cikti.yanit.sonuclar.filter((s) => s.durum === "onaylandi").map((s) => s.case_id));
      // İstek sürerken yapılan seçimler korunur (fonksiyonel güncelleme).
      setSecili((s) => new Set([...s].filter((x) => !onaylanan.has(x))));
      bitti({ cikti, caseler: adlar });
    } finally {
      setCalisiyor(false);
    }
  }

  const n = anlik.length;
  return (
    <section className="kart toplu-onay" aria-label={kabul ? "Toplu kabul" : "Toplu onay"}>
      <div className="satir-ogeler toplu-onay-cubuk">
        <IslemDugmesi
          izin={izin}
          kucuk
          data-toplu="secili"
          disabled={seciliUygun.length === 0 || onay !== null}
          title={seciliUygun.length === 0 ? `${kabul ? "Kabul edilecek" : "Onaylanacak"} case'leri kartlardaki kutularla seçin.` : undefined}
          aria-describedby={notId}
          onClick={() => ac("secili")}
        >
          {kabul ? "Seçili kabul et" : "Seçili onayla"} ({seciliUygun.length})
        </IslemDugmesi>
        <IslemDugmesi
          izin={izin}
          kucuk
          tur="ikincil"
          data-toplu="tumu"
          disabled={uygun.length === 0 || onay !== null}
          title={
            uygun.length === 0
              ? kabul
                ? `Toplu kabule girecek taslak yok (yalnız ${GORULDU_KURALI}, engeli olmayanlar).`
                : `Toplu onaya girecek onaya hazır case yok (yalnız ${GORULDU_KURALI}, engeli olmayanlar).`
              : undefined
          }
          aria-describedby={notId}
          onClick={() => ac("tumu")}
        >
          {kabul ? "Toplu kabul" : "Toplu onayla"} ({uygun.length})
        </IslemDugmesi>
        {secili.size > 0 && (
          <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={() => setSecili(new Set())}>
            Seçimi temizle
          </button>
        )}
      </div>
      <p id={notId} className="soluk kucuk" data-testid="toplu-onay-notu">
        {kabul
          ? `Toplu kabule yalnız ${GORULDU_KURALI} ve engeli olmayan taslaklar girer; her case ekranda gördüğünüz içerikle kabul edilir ve Analist son onayına gider.`
          : `Toplu onaya yalnız ${GORULDU_KURALI} ve engeli olmayan onaya hazır case'ler girer; her case ekranda gördüğünüz içerikle onaylanır. Kabul eden hesap kendi kabulünü onaylayamaz.`}
        {gorulmeyen > 0 && ` ${gorulmeyen} case en az 3 saniye ekranda kalmadığı için dışarıda.`}
        {" Sayım bu sayfaya özeldir: sayfa yenilenince case'lerin yeniden en az 3 saniye ekranda kalması gerekir."}
        {engelli > 0 && ` ${engelli} case ${kabul ? "kabul" : "onay"} engeli nedeniyle dışarıda.`}
      </p>
      {onay && (
        <div className="onay-kutusu" role="group" aria-label={kabul ? "Toplu kabul teyidi" : "Toplu onay teyidi"}>
          {listeDegisti && (
            <p className="kucuk hata-metin" role="alert">
              Liste değişti; hedef güncellendi. Teyidi yeniden verin.
            </p>
          )}
          <label className="satir-ogeler">
            <input ref={teyitRef} type="checkbox" checked={anladim} onChange={(e) => setAnladim(e.target.checked)} />
            <span>
              {kabul
                ? `${n} taslak case kabul edilecek (${onay === "tumu" ? `${GORULDU_KURALI}in tümü` : "seçilenler"}). Her case kendi görüntülenen içeriğiyle kabul edilir ve Analist son onayına gider; içeriği sonradan değişen case atlanır.`
                : `${n} onaya hazır case onaylanacak (${onay === "tumu" ? `${GORULDU_KURALI}in tümü` : "seçilenler"}). Her case kendi görüntülenen içeriğiyle onaylanır; içeriği sonradan değişen case atlanır.`}
              {otokod === "acik" &&
                ` Onaylanan ${n} case için web kodu üretilecek (Otomasyon ayarı açık); açık PR'ı ya da süren üretimi olan case'lere dokunulmaz.`}
              {otokod === "bilinmiyor" && " Otomatik kod üretimi ayarı okunamadı; açıksa onaylananların web kodu üretilir."}
            </span>
          </label>
          {gonderilmemisSoru > 0 && (
            <p className="kucuk" data-testid="toplu-onay-soru-uyarisi">
              <strong>Dikkat:</strong> PO'ya gönderilmemiş {gonderilmemisSoru} açık soru var. {kabul ? "Kabul" : "Onay"} engellenmez; yanıt
              kapsamı değiştirebilir, soruları "Açık sorular ve PO yanıtları" panelinden Analist gönderir.
            </p>
          )}
          <div className="satir-ogeler">
            <IslemDugmesi izin={izin} calisiyor={calisiyor} disabled={!anladim || n === 0} onClick={() => void onayla()}>
              {kabul ? "Kabul et" : "Onayla"} ({n})
            </IslemDugmesi>
            <button type="button" className="dugme dugme-ikincil" disabled={calisiyor} onClick={vazgec}>
              Vazgeç
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

/** Uç yoksa (eski core: 404/501) panel verisi yok sayılır; diğer hatalar gösterilir. */
const yoksaNull = (e: unknown) => {
  if (e instanceof ApiError && (e.status === 404 || e.status === 501)) return null;
  throw e;
};

/**
 * `yeniRotasi`: `/gereksinimler/:id/caseler/yeni` (015; asistanın "case ekle" bağlantısı) — aynı sayfa,
 * "Yeni case" formu açık gelir; form kapanınca/kayıttan sonra `/gereksinimler/:id/caseler`'e dönülür.
 */
export function CaseReview({ yeniRotasi = false }: { yeniRotasi?: boolean } = {}) {
  const { id = "" } = useParams();
  const gereksinim = useVeri(() => api.gereksinim(id), [id]);
  const caseler = useVeri(() => api.caseler(id), [id]);
  // Çekirdek ölçümü yoksa (uç henüz yok / hata) sayaçlar listeden hesaplanır.
  const metrik = useVeri(() => api.caseMetrikleri(id).catch(() => null), [id]);
  // 011 çalışma ayrıntıları (kapsam, açık sorular, P8 review, P9 denetim, derinleştirme) taslak bilgisi
  // taşır: yalnız `case.analysis_read` (developer hariç) okur; izinsiz rolde istek atılmaz.
  const analiz = useIzin("case.analysis_read");
  // Kapsam ve açık noktalar (011 §4.4).
  const kapsam = useVeri(() => (analiz ? api.caseSummary(id).catch(yoksaNull) : Promise.resolve(null)), [id, analiz]);
  // P8 review ve P9 denetim (011 D). Uç yoksa (eski core) panel gösterilmez.
  const review = useVeri(() => (analiz ? api.caseReview(id).catch(yoksaNull) : Promise.resolve(null)), [id, analiz]);
  const denetim = useVeri(() => (analiz ? api.caseDenetim(id).catch(yoksaNull) : Promise.resolve(null)), [id, analiz]);
  const [kaliteIslem, setKaliteIslem] = useState<"review" | "denetim" | null>(null);
  // İşlem hatası ilgili panelin içinde gösterilir (UX-7: hata tek yerde).
  const [kaliteHata, setKaliteHata] = useState<{ tur: "review" | "denetim"; mesaj: string } | null>(null);
  const kaliteCalistir = async (tur: "review" | "denetim") => {
    setKaliteIslem(tur);
    setKaliteHata(null);
    try {
      if (tur === "review") review.setVeri(await api.caseReviewCalistir(id));
      else denetim.setVeri(await api.caseDenetimGonder(id));
    } catch (e) {
      setKaliteHata({ tur, mesaj: e instanceof Error ? e.message : String(e) });
    } finally {
      setKaliteIslem(null);
    }
  };
  // 013 toplu onay: seçim. "Görüldü" kümesi CaseKarti'nin oturum kaydından okunur (kişiye göre; K13');
  // küme değişince sayaç yeniden çizimi tetikler.
  const [secili, setSecili] = useState<Set<string>>(new Set());
  const [, setGorulmeSurumu] = useState(0);
  const gorulmeDegisti = () => setGorulmeSurumu((n) => n + 1);
  // Toplu onay sonucu çubuktan bağımsız tutulur: tüm taslaklar onaylanınca da görünür kalır.
  const [topluSonuc, setTopluSonuc] = useState<TopluSonucDurumu | null>(null);
  const kisiAdi = useKisiAdi();
  const paneller = (sessizce = true) => {
    void kapsam.yenile(sessizce);
    void review.yenile(sessizce);
    void denetim.yenile(sessizce);
    void acikSoruOn.yenile(true);
  };
  const sessiz = useGeciktirilmis(() => {
    void caseler.yenile(true);
    void metrik.yenile(true);
    paneller();
  });
  useOlay((o) => {
    // Başka gereksinimin olayı bu listeyi yenilemez (gereksinim kimliği taşıyorsa).
    if (typeof o.data.requirement_id === "string" && o.data.requirement_id !== id) return;
    sessiz();
  }, ["case.generated", "case.updated", "requirement.updated", "publish.updated", "case.review", "case.audit"]);
  // Review (P8) / denetim (P9) sürerken güvenlik yoklaması: bitiş `case.review` / `case.audit`
  // olayıyla gelir; olay kaçarsa panel "çalışıyor…"da kalmasın.
  useGuvenlikYoklamasi(!!(review.veri?.calisiyor || denetim.veri?.calisiyor), sessiz);

  const liste = caseler.veri ?? [];
  // `#case-<id>` (ek case türetme sonucu, Kule bağlantıları): liste yüklenince o karta kaydır ve odakla.
  const { hash, search } = useLocation();
  const odaklanan = useRef<string | null>(null);
  useEffect(() => {
    if (!hash.startsWith("#case-") || !caseler.veri || odaklanan.current === hash) return;
    const el = document.getElementById(decodeURIComponent(hash.slice(1)));
    if (!el) return;
    odaklanan.current = hash;
    el.scrollIntoView?.({ block: "start" });
    el.focus();
  }, [hash, caseler.veri]);
  // IA-04 tek durum modeli: önceki sürüm (`onceki_icerik`) case'leri ayrı kategori; özet, durum şeridi ve kapsam
  // uyarısı yalnız güncel sürümü sayar. Önceki sürüm varsa tepede tek durum cümlesi söylenir.
  const kumeler = useMemo(() => surumKumeleri(liste), [liste]);
  const guncelListe = useMemo(() => (kumeler.onceki.length ? liste.filter((c) => !c.onceki_icerik) : liste), [liste, kumeler]);
  const durumCumlesi = surumDurumCumlesi(gereksinim.veri, kumeler);
  // Kararlar sekmesinin listelediği kart sayısı (CaseListesi ile aynı `?surum=` kuralı).
  const surumParam = new URLSearchParams(search).get("surum");
  const seciliSurum: CaseSurumu = surumParam === "guncel" || surumParam === "onceki" ? surumParam : varsayilanSurum(kumeler);
  const seciliSurumSayisi = kumeler.onceki.length === 0 ? liste.length : seciliSurum === "onceki" ? kumeler.onceki.length : guncelListe.length;
  // Core'un "Önceki içerik için yayınlanmış N case var" uyarısı tepedeki durum cümlesiyle aynı şeyi söyler: tekrarlanmaz.
  const metrikUyarilari = (metrik.veri?.uyarilar ?? []).filter((u) => !(durumCumlesi && u.startsWith("Önceki içerik için")));
  const ozet = useMemo(() => caseOzeti(guncelListe, metrik.veri), [guncelListe, metrik.veri]);
  const g = gereksinim.veri;
  const yayinYetkili = useIzin("publish.preview");
  // Geliştirici: yalnız onaylı/yayınlanmış case'ler; karar özeti ve geçmişi yok (core süzgeci).
  const kisitli = useCaseKisitli();
  const { kullanici } = useOturum();
  const kullaniciAnahtari = kullanici ? kullanici.id || kullanici.kullanici_adi : null;
  // Oturum (kişi/rol) değişince seçim başkasına geçmez (görüntüleme kaydı zaten kişiye göre).
  useEffect(() => {
    setSecili(new Set());
  }, [kullaniciAnahtari]);
  const gorulenler = goruntulenenKumesi(kullaniciAnahtari);
  // 012 iki adım: Test Uzmanı taslakları toplu kabul eder (`case.decide`), Analist onaya hazır case'leri
  // toplu onaylar (`case.approve`). Bir hesap tek roldedir; ikisi birden olursa son onay önceliklidir.
  const testci = useIzin("case.decide");
  const onaylayici = useIzin("case.approve");
  const topluKarar: TopluKararTuru | null = onaylayici ? "approve" : testci ? "accept" : null;
  const toplu = topluOnayAdaylari(liste, gorulenler, topluKarar ?? "approve");
  const secimEngeli = (c: TestCase) =>
    !toplu.goruldu(c)
      ? `Toplu ${topluKarar === "accept" ? "kabule" : "onaya"} yalnız ${GORULDU_KURALI} girer; kart ekranınızda kaldıkça kaydedilir.`
      : c.onay_engeli
        ? `${topluKarar === "accept" ? "Kabule" : "Onaya"} engel: ${c.onay_engeli}`
        : null;
  const mod = aiModu(liste, metrik.veri);
  const aiOlculmedi = mod === "replay" || mod === "replay_miss";
  const baz = caseBazi(metrik.veri);
  const bazEtiket = BAZ_KAYNAGI[baz.kaynak];
  const taban = metrik.veri?.review_tabani_ms ?? REVIEW_TABANI_MS;
  const kz = caseKazanci(baz, ozet, aiOlculmedi, taban);
  const kazanc = kz.oran;
  const hazirlik = aiOlculmedi ? ozet.reviewSure : ozet.aiSure + ozet.reviewSure;
  const reviewBetik = ozet.olculenReview > 0 && !kz.reviewOlculdu;
  const yayinYolu = `/gereksinimler/${encodeURIComponent(id)}/yayin`;
  // 012: karar bekleyen = Test Uzmanı kararı bekleyen taslaklar + Analist son onayı bekleyen case'ler.
  const kararBekleyen = ozet.bekleyen + ozet.hazir;
  // Sayfada tek birincil eylem (UX-7): "Agent Probe'a gönder" birincilse yayın düğmesi ikincildir;
  // yayın düğmesi yalnız yayın kapısı açıkken birincil olur.
  const gonderBirincil = gonderBirincilMi(denetim.veri, kararBekleyen);
  // B3: serbest metinde yayın yok (Jira story'si yok); "Yayın önizleme" birincil eylem olmaz.
  const yayinBirincil = !gonderBirincil && yayinAcikMi(denetim.veri) && kararBekleyen === 0 && g?.kaynak !== "free_text";
  const listeyeGit = useCaseListesineGit();
  // Açık soru paneli core listesini buraya bildirir (şerit + toplu karar uyarısı; UX4 Bulgu 2).
  const [acikSorular, setAcikSorular] = useState<AcikSorularYaniti | null>(null);
  // Açık sorular sekmesi tembel çizilir: şerit, sekme sayısı ve toplu karar uyarısı paneli açılmadan da aynı
  // core listesini görsün diye liste burada da okunur (panel açılınca kendi yüklemesi de buraya bildirir).
  const acikSoruOn = useVeri(() => (analiz ? api.acikSorular(id).catch(yoksaNull) : Promise.resolve(null)), [id, analiz]);
  useEffect(() => {
    if (acikSoruOn.veri !== undefined) setAcikSorular(acikSoruOn.veri);
  }, [acikSoruOn.veri]);

  // 015 elle case: "Yeni case" yalnız Test Uzmanı (`case.create`) ve gereksinim `cases_ready` / `done` iken (K3, K6).
  // Form açıklığı adreste durur (`/caseler/yeni` rotası ya da `?yeni=1`): asistanın "case ekle" bağlantısı
  // (`rules/assistant/eylem-rotalari.yaml`) formu açık getirir.
  const caseEkleyebilir = useIzin("case.create");
  const yeniAcilir = caseEkleyebilir && !kisitli && yeniCaseAcilirMi(g?.durum);
  const [sorgu, setSorgu] = useSearchParams();
  const yeniIstendi = yeniRotasi || sorgu.get("yeni") === "1";
  const yeniAcik = yeniIstendi && yeniAcilir;
  const navigate = useNavigate();
  const bildir = useBildirim();
  const YENI_DUGME_ID = "yeni-case-dugmesi";
  const caselerYolu = `/gereksinimler/${encodeURIComponent(id)}/caseler`;
  /** Formu kapatırken adres: `?yeni` silinir; `/yeni` rotasındaysa case inceleme rotasına dönülür. */
  const kapaliAdres = (hash = "") => {
    const q = new URLSearchParams(search);
    q.delete("yeni");
    const qs = q.toString();
    return { ...(yeniRotasi ? { pathname: caselerYolu } : {}), search: qs ? `?${qs}` : "", hash };
  };
  const yeniFormu = (ac: boolean) => {
    if (!ac && yeniRotasi) {
      navigate(kapaliAdres(), { replace: true });
      return;
    }
    setSorgu(
      (q) => {
        const y = new URLSearchParams(q);
        if (ac) y.set("yeni", "1");
        else y.delete("yeni");
        return y;
      },
      { replace: true },
    );
  };
  const yeniKapat = () => {
    yeniFormu(false);
    requestAnimationFrame(() => document.getElementById(YENI_DUGME_ID)?.focus());
  };
  /**
   * Kayıt sonrası: liste ve paneller tazelenir, form kapanır, yeni karta (`#case-<id>`) gidilir. Liste
   * süzgeçleri (`filtre`, `hazirlik`, `teknik`, `uretim`) temizlenir: yeni kart süzgece takılıp gizlenmesin.
   * Bildirim üstte çıkar: alttaki bildirim kaydırılan kartın karar düğmelerini örtüyordu.
   */
  const yeniKaydedildi = (tc: TestCase) => {
    caseler.setVeri([...liste.filter((x) => x.id !== tc.id), tc]);
    void caseler.yenile(true);
    void metrik.yenile(true);
    void gereksinim.yenile(true);
    paneller();
    bildir(`Case #${tc.sira_no} taslak olarak eklendi: ${tc.icerik.title}. Kabul ettiğinizde Analist onayına gider.`, "basari", "ust");
    const adres = kapaliAdres(caseCapasi(tc.id));
    const q = new URLSearchParams(adres.search);
    for (const k of ["filtre", "hazirlik", "teknik", "uretim"]) q.delete(k);
    const qs = q.toString();
    navigate({ ...adres, search: qs ? `?${qs}` : "" }, { replace: true });
  };
  /** `/caseler/yeni` ya da `?yeni=1` ile gelen ama formu açamayan kullanıcıya neden (bağlantı asistandan gelebilir). */
  const yeniEngeli =
    !yeniIstendi || yeniAcilir || !g
      ? null
      : !caseEkleyebilir || kisitli
        ? izinNedeni("case.create")
        : `Yeni case yalnız "Case review aşamasında" ya da tamamlanmış gereksinime eklenir (şu an: ${gereksinimDurumu(g.durum).etiket}).`;

  const acMetinleri = useMemo(() => new Map((g?.kabul_kriterleri ?? []).map((a) => [a.ref, a.metin] as const)), [g]);
  const acikSoruSayisi = acikSorular?.sorular?.length ?? null;
  const caseVar = !!caseler.veri && liste.length > 0;
  const gYolu = `/gereksinimler/${encodeURIComponent(id)}`;
  const serbestMetin = g?.kaynak === "free_text";
  // Tek "Sıradaki adım" (IA-08/IA-10): önce karar, sonra denetim, sonra yayın; ilgili sekmeye götürür.
  const siradaki: { metin: string; sekme: string; git: string } | null = kisitli || !caseler.veri
    ? null
    : liste.length === 0
      ? { metin: "Henüz case yok: gereksinim ekranından üretimi başlatın (Test Uzmanı).", sekme: "", git: "Gereksinime git" }
      : guncelListe.length === 0
        ? // YD-03: güncel case yokken sıradaki adım gereksinimin gerçek adımıdır (ör. "Ön inceleme · Analist").
          { metin: g ? `${siradakiMetni(siradakiAdim(g))}. Güncel içerik için case'ler bu adımlardan sonra üretilir.` : "Güncel içerik için henüz case yok; gereksinimin akışı sürüyor.", sekme: "", git: "Gereksinime git" }
      : kararBekleyen > 0
        ? {
            metin: [ozet.bekleyen > 0 && `${ozet.bekleyen} case Test Uzmanı kararı`, ozet.hazir > 0 && `${ozet.hazir} case Analist onayı`].filter(Boolean).join(", ") + " bekliyor.",
            sekme: "kararlar",
            git: "Kararlar",
          }
        : gonderBirincil
          ? { metin: "Kararlar tamam: seti Agent Probe denetimine gönderin.", sekme: "denetim", git: "Denetim" }
          : yayinAcikMi(denetim.veri)
            ? serbestMetin
              ? // B3: serbest metinde Jira story'si yok, yayın imkânsız; sıradaki adım kod üretimi.
                { metin: "Kararlar tamam: onaylı case'lerden kod üretin (serbest metin gereksinimde Jira yayını yoktur).", sekme: "", git: "Kod üretimi" }
              : { metin: "Kararlar tamam: onaylı case'leri yayına hazırlayın.", sekme: "", git: "Yayın önizleme" }
            : { metin: "Yayın kapısı kapalı: Agent Probe denetim kararını inceleyin.", sekme: "denetim", git: "Denetim" };
  const siradakiYol = siradaki
    ? siradaki.git === "Yayın önizleme"
      ? yayinYolu
      : siradaki.git === "Kod üretimi"
        ? KOD_URETIMI_YOLU
        : siradaki.git === "Gereksinime git"
          ? gYolu
          : `?sekme=${siradaki.sekme}`
    : "";

  const kararlarPaneli = (
    <>
      {/* Durum şeridi ve derinleştirme "göster" bağlantılarının hedefi (A1). */}
      <div className="satir-ogeler bolum-basligi-satir">
        <h2 id={CASE_KARARLARI_ID} className="bolum-basligi-case">
          Case kararları
        </h2>
        {yeniAcilir && !yeniAcik && (
          <IslemDugmesi izin="case.create" id={YENI_DUGME_ID} tur="ikincil" kucuk onClick={() => yeniFormu(true)}>
            Yeni case
          </IslemDugmesi>
        )}
      </div>
      {yeniEngeli && (
        <Uyari ton="bilgi" baslik="Yeni case formu açılamadı">
          {yeniEngeli}
        </Uyari>
      )}
      {yeniAcik && g && <YeniCaseBolumu requirementId={id} acler={g.kabul_kriterleri ?? []} ozet={kayitOzeti(kapsam.veri)} cakisanKimlikler={cakisanKapsamKimlikleri(kapsam.veri)} kaydedildi={yeniKaydedildi} kapat={yeniKapat} />}
      {/* A2: süzgeç (URL ?filtre= / ?uretim= / ?hazirlik= / ?teknik=), toplu karar ve case kartları. */}
      <KaliteSaglayici requirementId={id}>
        <AcMetinleri.Provider value={acMetinleri}>
        <CaseListesi
          liste={liste}
          kisitli={kisitli}
          yukleniyor={caseler.yukleniyor && !caseler.veri}
          hata={caseler.veri ? null : caseler.hata}
          hataNesnesi={caseler.hataNesnesi}
          yeniden={() => void caseler.yenile()}
          yenile={() => void caseler.yenile(true)}
          guncellendi={(t) => {
            caseler.setVeri(liste.map((x) => (x.id === t.id ? t : x)));
            // Karar ya da yeniden açma: "görüldü" kaydı CaseKarti'de silindi (sunucuda yeni eşik).
            gorulmeDegisti();
            // Karar/düzeltme kapsamı, hazır olma dağılımını ve setin kimliğini değiştirir.
            paneller();
          }}
          uretimler={kapsam.veri?.uretimler}
          varsayimDogrulandi={(onceki, yeni, varsayimlar) => {
            // B2: aynı varsayıma dayanan diğer case'ler ve panel hemen "doğrulandı (#n)" der; ardından
            // liste sunucudan sessizce yenilenir (HazirlikYonlendirme `yenile`).
            caseler.setVeri(dogrulamayiYay(liste, onceki, yeni, varsayimlar));
            goruntulemeyiUnut(yeni.id);
            gorulmeDegisti();
            paneller();
          }}
          topluAlani={
            <>
              {topluKarar && !kisitli && toplu.taslaklar.length > 0 && (
                <TopluOnayCubugu
                  karar={topluKarar}
                  caseler={liste}
                  gorulenler={gorulenler}
                  secili={secili}
                  setSecili={setSecili}
                  gonderilmemisSoru={gonderilmemisSoruSayisi(acikSorular?.sorular)}
                  bitti={(sonuc) => {
                    setTopluSonuc(sonuc);
                    // Karar verilen case'ler artık bu evrede değil: görüntüleme kaydı yeni karardan önce kaldı.
                    const onaylanan = sonuc.cikti.yanit.sonuclar.filter((x) => x.durum === "onaylandi").map((x) => x.case_id);
                    for (const cid of onaylanan) goruntulemeyiUnut(cid);
                    gorulmeDegisti();
                    // Başarılı, kısmi ya da hatalı: liste her durumda yenilenir.
                    void caseler.yenile(true);
                    void metrik.yenile(true);
                    paneller();
                    requestAnimationFrame(() => document.getElementById(TOPLU_SONUC_BASLIK_ID)?.focus());
                  }}
                />
              )}
              {topluKarar && topluSonuc && (
                <TopluOnaySonucu
                  sonuc={topluSonuc}
                  kapat={() => {
                    setTopluSonuc(null);
                    // Odak body'ye düşmesin: varsa "Toplu kabul/onayla", yoksa filtre sekmesi.
                    requestAnimationFrame(() => {
                      const hedef =
                        (document.querySelector('[data-toplu="tumu"]:not(:disabled):not([aria-disabled="true"])') as HTMLElement | null) ??
                        (document.querySelector('[aria-label="Case filtresi"] [aria-pressed="true"]') as HTMLElement | null);
                      hedef?.focus();
                    });
                  }}
                />
              )}
            </>
          }
          secim={(c) =>
            topluKarar && !kisitli && c.durum === TOPLU_DURUM[topluKarar]
              ? {
                  secili: secili.has(c.id),
                  engel: secimEngeli(c),
                  degistir: (v) =>
                    setSecili((s) => {
                      const y = new Set(s);
                      if (v) y.add(c.id);
                      else y.delete(c.id);
                      return y;
                    }),
                }
              : undefined
          }
          goruntulendi={gorulmeDegisti}
        />
        </AcMetinleri.Provider>
      </KaliteSaglayici>
    </>
  );

  const sekmeler: DetaySekmesi[] = kisitli
    ? [{ id: "kararlar", ad: "Case'ler", sayi: caseler.veri ? liste.length : null, capalar: [CASE_KARARLARI_ID, ...liste.map((c) => caseCapasi(c.id))], icerik: kararlarPaneli }]
    : [
        {
          id: "kararlar",
          // YD-03: sayaç sekmenin gösterdiğini sayar. Karar bekleyen varsa "Kararlar (n bekleyen)"; yoksa sekme seçili
          // sürümün case kartlarını listeler → "Case'ler (n)" (0 sayaçla 15 kart çelişkisi yok).
          ad: kararBekleyen > 0 ? "Kararlar" : "Case'ler",
          sayi: caseler.veri ? (kararBekleyen > 0 ? kararBekleyen : seciliSurumSayisi) : null,
          dikkat: kararBekleyen > 0,
          // Kart çapaları (`#case-<id>`: kapsam matrisi, Test case'leri, Kule bağlantıları) da bu sekmeyi açar.
          capalar: [CASE_KARARLARI_ID, ...liste.map((c) => caseCapasi(c.id))],
          icerik: kararlarPaneli,
        },
        {
          id: "olculer",
          ad: "Özet ve ölçüler",
          capalar: ["case-ozeti"],
          icerik: () => (
            <>
          <Kart id="case-ozeti" baslik="Özet" eylemler={aiOlculmedi ? <ReplayRozeti mode={mod} /> : undefined}>
            <div className="metrik-izgara">
              {/* K15: "Üretilen" AI'ın ürettiğidir (core ölçümü); elle yazılan case'ler ayrı sayılır. */}
              <Metrik etiket="Üretilen" deger={ozet.uretilen} alt={ozet.elle > 0 ? `+ elle ${ozet.elle}` : undefined} />
              <Metrik etiket="Onaya hazır" deger={ozet.hazir} />
              <Metrik etiket="Onaylı" deger={ozet.onay} />
              <Metrik etiket="Düzeltilerek onaylı" deger={ozet.duzeltilmis} />
              <Metrik etiket="Reddedilen" deger={ozet.ret} />
              <Metrik etiket="Karar bekleyen" deger={ozet.bekleyen} />
              <BeklentiDogruluguMetrigi m={metrik.veri} />
            </div>
            {/* İkinci şerit: süre ve maliyet (kararlar şeridiyle eşit sütun ritmi; 11 öğe tek şeritte 7+4 sarıyordu). */}
            <div className="metrik-izgara">
              <Metrik
                etiket="AI süresi"
                deger={aiOlculmedi ? "—" : sure(ozet.aiSure)}
                alt={aiOlculmedi ? "REPLAY — ölçülmedi" : mod === "karisik" ? "kısmen REPLAY (yalnız canlı çağrılar)" : undefined}
              />
              <Metrik
                etiket="Review süresi"
                deger={kz.reviewOlculdu ? sure(ozet.reviewSure) : "—"}
                alt={
                  kz.reviewOlculdu
                    ? `${ozet.olculenReview} case · ort. ${sure(ozet.ortReviewSure)}${ozet.topluOnay ? ` · ${ozet.topluOnay} toplu onay` : ""}`
                    : reviewSuresiAlti(ozet, taban, reviewBetik)
                }
              />
              <Metrik
                etiket="AI + review"
                deger={aiOlculmedi && !kz.reviewOlculdu ? "—" : sure(kz.hazirlikMs ?? hazirlik)}
                alt={
                  aiOlculmedi
                    ? "yalnız review; AI süresi REPLAY'de ölçülmedi"
                    : ozet.bekleyen > 0
                      ? `review sürüyor (${ozet.bekleyen} case bekliyor)`
                      : undefined
                }
              />
              <Metrik
                etiket="Manuel baz (story başına)"
                deger={
                  <span data-testid="case-baz">
                    {/* Ölçülmemiş baz: yalnız "Ölçülmedi" çipi (tire + çip + açıklamada üçüncü kez "ölçülmedi" yazılmaz). */}
                    {baz.ms !== null ? `${sure(baz.ms)} ` : baz.kaynak === "olculmedi" ? null : "— "}
                    <Cip ton={bazEtiket.ton} title={bazEtiket.aciklama}>
                      {bazEtiket.etiket}
                    </Cip>
                  </span>
                }
                alt={
                  <span data-testid="case-baz-aciklama">
                    {baz.kaynak === "olcum"
                      ? `ölçüm${baz.giren ? ` · ${kisiAdi(baz.giren)}` : ""}${baz.not ? ` · ${baz.not}` : ""}`
                      : baz.kaynak === "varsayilan"
                        ? "varsayılan değer (yönetici ayarı) — bu story için ölçülmedi, kazanca girmez"
                        : "bu story için baz değer girilmedi"}
                  </span>
                }
              />
              <Metrik
                etiket="Kazanç"
                deger={<span data-testid="case-kazanc">{kazanc === null ? "—" : yuzde(kazanc)}</span>}
                alt={
                  kazanc === null
                    ? kz.neden
                    : `hedef %30–50 · ölçülmüş baz${ozet.bekleyen > 0 ? ` · ara değer, ${ozet.bekleyen} case bekliyor` : ""}`
                }
              />
              <Metrik etiket="AI maliyeti" deger={aiOlculmedi ? "—" : dolar(ozet.maliyet)} alt={aiOlculmedi ? "REPLAY — ölçülmedi" : undefined} />
            </div>
            <HedefOlcer
              etiket={
                ozet.kabulKaynagi === "cekirdek"
                  ? "Kabul oranı (ilk karar: onay + küçük düzeltme / üretilen)"
                  : "Kabul oranı (onay + küçük düzeltme / üretilen)"
              }
              deger={ozet.kabulOrani}
              hedef={metrik.veri?.kabul_hedefi ?? 0.7}
              bosMetin="henüz karar yok"
            />
            {/* Güncel case yokken "hiçbir güncel case atıf yapmıyor" uyarısı yanıltır (durum cümlesi yeterli). */}
            {kumeler.guncel.length > 0 && (metrik.veri?.kapsanmayan_ac?.length ?? 0) > 0 && (
              <Uyari baslik="Kapsanmayan kabul kriteri">
                Hiçbir güncel case şu kabul kriterlerine atıf yapmıyor: {metrik.veri!.kapsanmayan_ac!.join(", ")}. Reddetmeden önce kapsamı
                kontrol edin.
              </Uyari>
            )}
            {metrikUyarilari.length > 0 && (
              <ul className="soluk kucuk" data-testid="metrik-uyarilari">
                {metrikUyarilari.map((u) => (
                  <li key={u}>{u}</li>
                ))}
              </ul>
            )}
            <p className="soluk kucuk">
              Review süresi, case kartı ekranınızda en az 3 saniye kesintisiz kaldığında başlar ve kararınıza kadar sunucuda ölçülür.
              Taslağa alınan case'in süresi yeniden başlar.
            </p>
          </Kart>

            </>
          ),
        },
        ...(analiz
          ? [
              {
                id: "kapsam",
                ad: "Kapsam ve derinleştirme",
                capalar: ["kapsam"],
                icerik: () =>
                  caseler.veri ? (
                    <>
          {analiz && caseler.veri && (
            <KapsamPaneli
              ozet={kapsam.veri}
              yukleniyor={kapsam.yukleniyor}
              hata={kapsam.hata}
              hataKaynagi={kapsam.hataNesnesi}
              yenile={() => void kapsam.yenile()}
              caseSayisi={liste.length}
              eskiSema={liste.length > 0 && liste.every(caseEski)}
              baslangictaAcik={false}
              filtreSec={(f) => listeyeGit(f)}
            />
          )}

          {/* 011 P5/P6: derinleştirme bitince case listesi, kapsam özeti, ölçümler, review ve denetim tazelenir;
              "göster" listeyi o üretimin case'lerine süzer (`?uretim=`, A2 süzgeci) ve listeye kaydırır. */}
          {analiz && caseler.veri && liste.length > 0 && (
            <DerinlestirmePaneli
              gereksinim={g}
              tazele={() => {
                void gereksinim.yenile(true);
                void caseler.yenile(true);
                void metrik.yenile(true);
                paneller();
              }}
              goster={(no) => listeyeGit({ uretim: String(no) })}
            />
          )}

                    </>
                  ) : null,
              },
              {
                id: "acik-sorular",
                ad: "Açık sorular",
                sayi: acikSoruSayisi,
                capalar: [ACIK_SORULAR_ID],
                icerik: () =>
                  caseVar ? (
                    <>
          {/* 011 K16: açık soruların PO'ya gönderimi ve yanıtları; gönderim/yanıt case listesini tazeler. */}
          {analiz && caseler.veri && liste.length > 0 && (
            <AcikSorularPaneli requirementId={id} tazele={() => void caseler.yenile(true)} caseler={liste} veriDegisti={setAcikSorular} />
          )}

                    </>
                  ) : (
                    <BosDurum kip="sekme" baslik="Case yokken açık soru da yok.">Case üretildiğinde açık sorular ve PO yanıtları burada görünür.</BosDurum>
                  ),
              },
              {
                id: "denetim",
                ad: "AI review ve denetim",
                capalar: [DENETIM_ID, "review-bulgulari"],
                icerik: () =>
                  caseVar ? (
                    <>
          {analiz && review.veri !== null && caseler.veri && liste.length > 0 && (
            <ReviewPaneli
              gorunum={review.veri}
              yukleniyor={review.yukleniyor}
              hata={review.hata}
              hataKaynagi={review.hataNesnesi}
              yenile={() => void review.yenile()}
              calistir={() => void kaliteCalistir("review")}
              calisiyor={kaliteIslem === "review"}
              islemHata={kaliteHata?.tur === "review" ? kaliteHata.mesaj : null}
            />
          )}
          {analiz && denetim.veri !== null && caseler.veri && liste.length > 0 && (
            <DenetimPaneli
              gorunum={denetim.veri}
              yukleniyor={denetim.yukleniyor}
              hata={denetim.hata}
              hataKaynagi={denetim.hataNesnesi}
              yenile={() => void denetim.yenile()}
              gonder={() => void kaliteCalistir("denetim")}
              gonderiliyor={kaliteIslem === "denetim"}
              islemHata={kaliteHata?.tur === "denetim" ? kaliteHata.mesaj : null}
              bekleyen={kararBekleyen}
              toplam={guncelListe.filter((c) => c.durum !== "rejected" && c.durum !== "superseded").length}
              yayinYolu={yayinYolu}
            />
          )}
                    </>
                  ) : (
                    <BosDurum kip="sekme" baslik="Denetlenecek case yok.">AI review ve Agent Probe denetimi case üretildikten sonra çalışır.</BosDurum>
                  ),
              },
            ]
          : []),
      ];

  return (
    <DetaySayfasi
      key={id}
      sekmeEtiketi="Case review bölümleri"
      varsayilanSekme="kararlar"
      ozet={
        <OzetKarti
          kirinti={[{ ad: "Gereksinimler", yol: "/gereksinimler" }, { ad: g?.jira_key ?? "Gereksinim", yol: gYolu }, { ad: "Case review" }]}
          ust={<Link to={kararTablolariYolu(id)}>Karar tabloları</Link>}
          kimlik={g?.jira_key}
          baslik="Case review"
          sekme={`${g?.jira_key ? `${g.jira_key} ` : ""}Case review`}
          rozetler={
            caseler.veri && !kisitli ? (
              <>
                <Cip ton={kararBekleyen > 0 ? "uyari" : "basari"}>{kararBekleyenMetni(ozet.bekleyen, ozet.hazir)}</Cip>
                {aiOlculmedi && <ReplayRozeti mode={mod} />}
              </>
            ) : undefined
          }
          meta={
            g ? (
              <MetaSatiri
                ogeler={[
                  { deger: <Link to={gYolu}>{g.baslik}</Link> },
                  ...(caseler.veri ? [{ deger: `${guncelListe.length} case` }, { deger: `${ozet.onay} onaylı` }] : []),
                ]}
              />
            ) : undefined
          }
          siradaki={
            siradaki && (
              <>
                {siradaki.metin}{" "}
                <Link to={siradakiYol} className="ds-siradaki-git">
                  {siradaki.git} →
                </Link>
              </>
            )
          }
          eylemler={
            <>
              <GherkinIndir requirementId={id} anahtar={g?.jira_key ?? id} caseler={liste} />
              {/* B3: serbest metinde Jira story'si yok, yayın çıkmaz sokak: düğme gösterilmez. */}
              {kisitli || g?.kaynak === "free_text" ? null : yayinYetkili ? (
                <Link className={`dugme ${yayinBirincil ? "dugme-birincil" : "dugme-ikincil"}`} to={yayinYolu}>
                  Yayın önizleme
                </Link>
              ) : (
                <IslemDugmesi tur="ikincil" disabled title={ONIZLEME_YETKISI_YOK}>
                  Yayın önizleme
                </IslemDugmesi>
              )}
            </>
          }
        />
      }
      serit={
        !kisitli && caseVar && guncelListe.length > 0 ? (
          <CaseDurumSeridi caseler={guncelListe} denetim={denetim.veri} yayinYolu={yayinYolu} acikSorular={acikSorular?.sorular} yayinUygulanamaz={serbestMetin} />
        ) : undefined
      }
      ust={
        durumCumlesi || kisitli ? (
          <>
            {/* IA-04: önceki sürüm case'leri varsa tek durum cümlesi (sıradaki adım gereksinimin gerçek durumundan). */}
            {durumCumlesi && (
              <div data-testid="case-surum-durumu">
                <Uyari ton="bilgi" baslik={kumeler.guncel.length === 0 ? "Bu case'ler önceki sürüme ait" : "Önceki sürüm case'leri ayrı"}>
                  {durumCumlesi}
                </Uyari>
              </div>
            )}
            {kisitli && (
              <Uyari ton="bilgi" baslik="Salt okunur görünüm">
                Yalnız onaylı ve yayınlanmış case'ler gösterilir; karar geçmişi ve ölçümler bu rolde yer almaz.
              </Uyari>
            )}
          </>
        ) : undefined
      }
      sekmeler={sekmeler}
    />
  );
}
