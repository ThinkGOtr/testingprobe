// 015 elle case ekleme (specs/015-manuel-case/ANALIZ.md §4.1–§4.4): Case review ekranındaki "Yeni case"
// bölümü. Form v3 case alanlarını toplar ve `POST /requirements/{id}/cases` ile kaydeder; "Asistana
// anlat" paneli `case-draft-assist` işini başlatıp yoklar ve taslağı forma doldurur. Asistan hiçbir şey
// kaydetmez: kaydı kullanıcı "Case'i kaydet" ile yapar. Kimlik seçicileri ve istemci denetimi kayıt
// özetini (`kayit_ozeti`) kullanır; teknik seçilen kapsam öğelerinden türetilir (Ö5).
import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api } from "../api/client";
import { ApiError } from "../api/http";
import {
  CASE_HAZIRLIKLARI,
  CASE_ONCELIKLERI,
  CASE_TEKNIKLERI,
  CASE_TURLERI,
  DOGRULAMA_NOKTALARI,
  TEST_SEVIYELERI,
  type CaseOnceligi,
  type CaseTeknigi,
  type CaseTestVerisi,
  type CaseUretimOzeti,
  type CaseYardimDurumu,
  type KabulKriteri,
  type TestAdimi,
  type TestCase,
  type TestCaseIcerik,
} from "../api/types";
import { useIslem } from "../hooks";
import { hataListesi } from "../lib/caseV3";
import { YOKLAMA_HATA_SINIRI } from "../lib/derinlestirme";
import { CASE_HAZIRLIK, CASE_ONCELIGI, CASE_TEKNIGI, CASE_TURU, DOGRULAMA_NOKTASI, TEST_SEVIYESI } from "../lib/etiketler";
import {
  ALAN_ADI,
  ASISTAN_NOTU,
  BASLIK_EN_COK,
  bosIcerik,
  EK_ALANLAR,
  formBosMu,
  GEREKCE_EN_COK,
  gonderilecekOgeler,
  gerekceOneriMi,
  icerikTemizle,
  istemciHatalari,
  kimlikTeknigi,
  ogeleriBirlestir,
  ONCELIK_GEREKCE_ONERISI,
  OZETSIZ_YENI_OGE_METNI,
  sonrakiKapsamKimligi,
  sunucuHatalari,
  TALIMAT_EN_COK,
  TANIM_EN_COK,
  taslagiFormaCevir,
  teknikTuret,
  yardimBagiSurerMi,
  YENI_OGE_EN_COK,
  yeniOgeTemizle,
  type FormAlani,
  type FormHatasi,
  type YeniKapsamOgesi,
} from "../lib/yeniCase";
import { OtoMetin } from "./CaseKarti";
import { AlanHatasi, Cip, HataKutusu, IslemDugmesi, Uyari } from "./ui";
import "../stiller/yeni-case.css";

/** Asistan işinin yoklama aralığı ve toplam bekleme sınırı (ms); testler küçültür. */
export const caseYardimAyari = { aralikMs: 1500, sureSiniriMs: 180_000 };

export const YENI_CASE_BASLIK_ID = "yeni-case-baslik";

/** Alanın DOM kimliği (hata özetindeki bağlantı ve `aria-describedby` için). */
const alanKimligi = (onek: string, alan: FormAlani) => `${onek}-${alan}`;
/** Yeni kapsam öğesi alt alanının DOM kimliği. */
const ogeKimligi = (onek: string, n: number, alt: string) => `${onek}-yeni-${n}-${alt}`;

/**
 * "Yeni case" bölümü: asistan paneli + form. Form durumu burada tutulur; asistan taslağı forma bu
 * katmanda uygulanır ve form taslaktan geldiği sürece son yardımın `ai_call_id`'si kayıtta
 * `yardim_call_id` olarak gider (form boşaltılır ya da tamamen yeniden yazılırsa bağ düşer, K10).
 */
export function YeniCaseBolumu({
  requirementId,
  acler,
  kaydedildi,
  kapat,
  ozet = null,
  cakisanKimlikler = [],
}: {
  /** Kayıt özeti (§4.4 `kayit_ozeti`): kapsam öğesi / varsayım / açık soru seçicileri yalnız bunu sunar. */
  ozet?: CaseUretimOzeti | null;
  /** Yeni kapsam öğesinin çakışamayacağı kimlikler (core `mevcut_kapsam_kimlikleri`; `cakisanKapsamKimlikleri`). */
  cakisanKimlikler?: readonly string[];
  requirementId: string;
  /** Gereksinimin kabul kriterleri (atıf seçimi; en az biri zorunlu, K7). */
  acler: readonly KabulKriteri[];
  kaydedildi: (tc: TestCase) => void;
  kapat: () => void;
}) {
  const kimlik = useId();
  const [icerik, setIcerik] = useState<TestCaseIcerik>(bosIcerik);
  const [yeniOgeler, setYeniOgeler] = useState<YeniKapsamOgesi[]>([]);
  const [yardim, setYardim] = useState<{ callId: string | null; taslak: TestCaseIcerik } | null>(null);
  const [uygulamaNo, setUygulamaNo] = useState(0);
  const baslikRef = useRef<HTMLHeadingElement>(null);
  // Bölüm açılınca odak başlığa (ekran okuyucu bölümü duyurur; ?yeni=1 bağlantısıyla gelen de).
  useEffect(() => {
    requestAnimationFrame(() => baslikRef.current?.focus());
  }, []);
  // K10: form boşaltıldı ya da taslaktan hiçbir şey kalmadıysa yardım bağı düşer.
  const bagSurer = !!yardim && yardimBagiSurerMi(icerik, yardim.taslak, yeniOgeler);
  useEffect(() => {
    if (yardim && !bagSurer) setYardim(null);
  }, [yardim, bagSurer]);

  const uygula = useCallback(
    (d: CaseYardimDurumu): string[] => {
      if (!d.taslak) return [];
      const { icerik: yeni, atilanAc } = taslagiFormaCevir(d.taslak, acler);
      setIcerik(yeni);
      // Asistanın önerdiği yeni kapsam öğeleri formdakilerle birleşir; aynı kimlikte formdaki tanım kalır
      // (`ogeleriBirlestir`). Ö1: kayıt özeti yoksa kayıt öğeyi reddeder: öneri forma alınmaz.
      const onerilen = ozet ? (d.yeni_kapsam_ogeleri ?? []) : [];
      if (onerilen.length) setYeniOgeler((l) => ogeleriBirlestir(l, onerilen));
      setYardim({ callId: d.ai_call_id, taslak: yeni });
      setUygulamaNo((n) => n + 1);
      // Odak forma (başlık alanı): kullanıcı taslağı gözden geçirmeye oradan başlar.
      requestAnimationFrame(() => (document.getElementById(alanKimligi(kimlik, "title")) as HTMLInputElement | null)?.focus());
      return atilanAc;
    },
    [acler, kimlik, ozet],
  );

  return (
    <section className="kart yeni-case" aria-labelledby={YENI_CASE_BASLIK_ID} data-testid="yeni-case">
      <div className="yeni-case-ust">
        <h3 id={YENI_CASE_BASLIK_ID} ref={baslikRef} tabIndex={-1}>
          Yeni case
        </h3>
        <p className="soluk kucuk">
          Elle yazdığınız case taslak olarak eklenir ve AI case'leriyle aynı süreçten geçer: Test Uzmanı kabulü, Analist son onayı, yayın. AI ölçümlerine
          girmez.
        </p>
      </div>
      <div className="yeni-case-izgara">
        <CaseAsistani requirementId={requirementId} icerik={icerik} yeniOgeler={yeniOgeler} uygula={uygula} />
        <YeniCaseFormu
          key={uygulamaNo}
          kimlik={kimlik}
          requirementId={requirementId}
          acler={acler}
          icerik={icerik}
          setIcerik={setIcerik}
          yeniOgeler={yeniOgeler}
          setYeniOgeler={setYeniOgeler}
          yardimCallId={bagSurer ? (yardim?.callId ?? null) : null}
          kaydedildi={kaydedildi}
          vazgec={kapat}
          ozet={ozet}
          cakisanKimlikler={cakisanKimlikler}
        />
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ form

function YeniCaseFormu({
  kimlik,
  requirementId,
  acler,
  icerik,
  setIcerik,
  yeniOgeler,
  setYeniOgeler,
  yardimCallId,
  kaydedildi,
  vazgec,
  ozet,
  cakisanKimlikler,
}: {
  /** Kayıt özeti (kimlik seçicileri); yoksa kapsam öğesi serbest metin. */
  ozet: CaseUretimOzeti | null;
  cakisanKimlikler: readonly string[];
  kimlik: string;
  requirementId: string;
  acler: readonly KabulKriteri[];
  icerik: TestCaseIcerik;
  setIcerik: (f: (i: TestCaseIcerik) => TestCaseIcerik) => void;
  yeniOgeler: YeniKapsamOgesi[];
  setYeniOgeler: (f: (l: YeniKapsamOgesi[]) => YeniKapsamOgesi[]) => void;
  yardimCallId: string | null;
  kaydedildi: (tc: TestCase) => void;
  vazgec: () => void;
}) {
  const islem = useIslem();
  const [istemci, setIstemci] = useState<FormHatasi[]>([]);
  const [ekAcik, setEkAcik] = useState(() => (icerik.test_data ?? []).length > 0 || (icerik.teardown ?? []).some((x) => x.trim()) || icerik.tags.length > 0);
  const ozetRef = useRef<HTMLDivElement>(null);
  // "Soru bekliyor"a geçerken silinen beklenen sonuç; başka duruma dönülünce geri gelir.
  const beklenenYedek = useRef("");
  const id = (alan: FormAlani) => alanKimligi(kimlik, alan);
  const yaz = <K extends keyof TestCaseIcerik>(alan: K, deger: TestCaseIcerik[K]) => setIcerik((i) => ({ ...i, [alan]: deger }));

  // 422: sunucunun alan bazlı listesi (`hatalar`; yoksa detay metninin maddeleri).
  const e = islem.hataNesnesi;
  const maddeler = hataListesi(islem.hata).maddeler;
  const sunucu: FormHatasi[] =
    e instanceof ApiError && e.status === 422 ? sunucuHatalari(e.hatalar?.length ? e.hatalar : maddeler.length ? maddeler : [islem.hata ?? ""]) : [];
  const hatalar = istemci.length ? istemci : sunucu;
  const alanHatalari = (alan: FormAlani) => hatalar.filter((h) => h.alan === alan && h.indeks === undefined).map((h) => h.mesaj);
  const hataId = (alan: FormAlani) => `${id(alan)}-hata`;
  /** Alanın erişilebilirlik özellikleri: hatalıysa `aria-invalid` ve hata metnine bağlantı. */
  const a11y = (alan: FormAlani, ipucu?: string) => {
    const var_ = alanHatalari(alan).length > 0;
    const tanim = [ipucu, var_ ? hataId(alan) : undefined].filter(Boolean).join(" ") || undefined;
    return { "aria-invalid": var_ || undefined, "aria-describedby": tanim };
  };
  /** Grup (fieldset) için yalnız açıklama bağlantısı (`aria-invalid` grup rolünde geçerli değil). */
  const grup = (alan: FormAlani, ipucu?: string) => ({ "aria-describedby": a11y(alan, ipucu)["aria-describedby"] });
  const alanMesaji = (alan: FormAlani) => {
    const m = alanHatalari(alan);
    return m.length ? (
      <p id={hataId(alan)} className="hata-metin kucuk yeni-case-alan-hata">
        {m.join(" ")}
      </p>
    ) : null;
  };
  // Ek alanlarda hata varsa katlanır bölüm açılır (hata görünmeden kalmasın).
  const ekteHata = hatalar.some((h) => h.alan !== null && EK_ALANLAR.includes(h.alan));
  useEffect(() => {
    if (ekteHata) setEkAcik(true);
  }, [ekteHata]);
  const ozeteOdaklan = () => requestAnimationFrame(() => ozetRef.current?.focus());
  const alanaGit = (h: FormHatasi) => {
    if (!h.alan) return;
    const git = () => {
      const ogeEl = h.alan === "yeni_kapsam_ogeleri" && h.indeks !== undefined ? document.getElementById(ogeKimligi(kimlik, h.indeks, h.alt === "definition" ? "tanim" : "id")) : null;
      const el = ogeEl ?? (document.getElementById(id(h.alan!)) as HTMLElement | null);
      // Fieldset'te ilk denetime odaklanılır.
      const hedef = el && el.tagName === "FIELDSET" ? (el.querySelector("input, textarea, select, button") as HTMLElement | null) : el;
      hedef?.focus();
    };
    // Katlanır "Ek alanlar" kapalıysa önce açılır, odak çizimden sonra.
    if (EK_ALANLAR.includes(h.alan) && !ekAcik) {
      setEkAcik(true);
      requestAnimationFrame(git);
    } else git();
  };

  async function kaydet(ev: FormEvent) {
    ev.preventDefault();
    const h = istemciHatalari(icerik, acler, ozet, yeniOgeler, cakisanKimlikler);
    setIstemci(h);
    if (h.length) {
      islem.temizle();
      return ozeteOdaklan();
    }
    const tc = await islem.calistir(() =>
      api.caseOlustur(requirementId, {
        icerik: icerikTemizle(icerik),
        yardim_call_id: yardimCallId,
        ...(yeniOgeler.length ? { yeni_kapsam_ogeleri: yeniOgeler.map(yeniOgeTemizle) } : {}),
      }),
    );
    if (tc) kaydedildi(tc);
    else ozeteOdaklan();
  }

  // Adımlar
  const adimId = (i: number, alan: "a" | "d" | "e" | "yukari" | "asagi" | "sil") => `${kimlik}-adim-${i}-${alan}`;
  const odakla = (elId: string) => requestAnimationFrame(() => (document.getElementById(elId) as HTMLElement | null)?.focus());
  const adimGuncelle = (i: number, ek: Partial<TestAdimi>) => setIcerik((c) => ({ ...c, steps: c.steps.map((s, j) => (j === i ? { ...s, ...ek } : s)) }));
  const adimEkle = () => {
    const n = icerik.steps.length;
    setIcerik((c) => ({ ...c, steps: [...c.steps, { id: `S${c.steps.length + 1}`, action: "", data: null, expected: "" }] }));
    odakla(adimId(n, "a"));
  };
  const adimSil = (i: number) => {
    const kalan = icerik.steps.length - 1;
    setIcerik((c) => ({ ...c, steps: c.steps.filter((_, j) => j !== i) }));
    odakla(kalan === 0 ? `${kimlik}-adim-ekle` : adimId(Math.min(i, kalan - 1), "a"));
  };
  const adimTasi = (i: number, yon: -1 | 1) => {
    const j = i + yon;
    if (j < 0 || j >= icerik.steps.length) return;
    setIcerik((c) => {
      const l = [...c.steps];
      [l[i], l[j]] = [l[j], l[i]];
      return { ...c, steps: l };
    });
    // Odak taşınan adımla gider; uca geldiyse (düğme pasif) diğer yön düğmesine.
    const son = icerik.steps.length - 1;
    odakla(adimId(j, yon === -1 ? (j === 0 ? "asagi" : "yukari") : j === son ? "yukari" : "asagi"));
  };

  // Test verisi
  const veriGuncelle = (i: number, ek: Partial<CaseTestVerisi>) => setIcerik((c) => ({ ...c, test_data: (c.test_data ?? []).map((v, j) => (j === i ? { ...v, ...ek } : v)) }));
  const acDegistir = (ref: string) =>
    setIcerik((c) => {
      const m = c.acceptance_criteria_refs;
      return { ...c, acceptance_criteria_refs: m.includes(ref) ? m.filter((x) => x !== ref) : acler.map((a) => a.ref).filter((x) => x === ref || m.includes(x)) };
    });
  // Ö2: öncelik değişince gerekçe değiştirilmemiş öneriyse yeni önceliğin önerisi gelir.
  const oncelikDegistir = (p: CaseOnceligi) => setIcerik((c) => ({ ...c, priority: p, priority_rationale: gerekceOneriMi(c.priority_rationale) ? ONCELIK_GEREKCE_ONERISI[p] : c.priority_rationale }));
  // Ö4: "Soru bekliyor"da beklenen sonuç yazılmaz (alan kilitlenir; değer saklanır, dönülünce geri gelir).
  const hazirlikDegistir = (d: NonNullable<TestCaseIcerik["readiness"]>) =>
    setIcerik((c) => {
      if (d === "blocked") {
        if (c.expected_result.trim()) beklenenYedek.current = c.expected_result;
        return { ...c, readiness: d, expected_result: "" };
      }
      const geri = c.readiness === "blocked" && !c.expected_result.trim() ? beklenenYedek.current : c.expected_result;
      return { ...c, readiness: d, expected_result: geri };
    });

  // Kapsam öğeleri: kayıt özetinin öğeleri + formda eklenen yeni öğeler; teknik bunlardan türetilir.
  const ozetOgeleri = ozet?.coverage_items ?? [];
  const listeKipi = ozetOgeleri.length > 0;
  const tumOgeler = useMemo(
    () => [
      ...ozetOgeleri.map((o) => ({ id: o.id, metin: o.definition, yeni: false, elle: o.kaynak === "manuel" })),
      ...yeniOgeler.filter((o) => o.id.trim()).map((o) => ({ id: o.id.trim(), metin: o.definition || "(tanım bekleniyor)", yeni: true, elle: true })),
    ],
    [ozetOgeleri, yeniOgeler],
  );
  const gruplar = CASE_TEKNIKLERI.map((t) => ({ t, ogeler: tumOgeler.filter((o) => kimlikTeknigi(o.id) === t) })).filter((g) => g.ogeler.length);
  const digerOgeler = tumOgeler.filter((o) => !kimlikTeknigi(o.id));
  const turetilen = teknikTuret(icerik.covers);
  type ListeAlani = "covers" | "assumption_refs" | "open_question_refs";
  const listeDegistir = (alan: ListeAlani, deger: string) =>
    setIcerik((c) => {
      const m = (c[alan] ?? []).filter((x) => x.trim());
      return { ...c, [alan]: m.includes(deger) ? m.filter((x) => x !== deger) : [...m, deger] };
    });
  const tanimsiz = (alan: ListeAlani, bilinen: string[]) => {
    // K10: özet yoksa (özetsiz IDE üretimi) atıf tanımsız sayılmaz; sunucu da saymaz.
    if (!ozet) return null;
    const l = (icerik[alan] ?? []).map((x) => x.trim()).filter((x) => x && !bilinen.includes(x));
    return l.length ? (
      <p className="kucuk uyari-metin" data-testid={`yeni-case-tanimsiz-${alan}`}>
        Kayıt özetinde tanımlı değil (sunucu reddeder): <span className="mono">{l.join(", ")}</span>{" "}
        <button type="button" className="baglanti-dugme" onClick={() => setIcerik((c) => ({ ...c, [alan]: (c[alan] ?? []).filter((x) => bilinen.includes(x.trim())) }))}>
          Kaldır
        </button>
      </p>
    ) : null;
  };

  // Yeni kapsam öğesi (K8)
  const digerKimlikler = (haric: number) => [...ozetOgeleri.map((o) => o.id), ...cakisanKimlikler, ...yeniOgeler.filter((_, j) => j !== haric).map((o) => o.id.trim())];
  const ogeEkle = () => {
    const n = yeniOgeler.length;
    const teknik: CaseTeknigi = turetilen[0] ?? "EP";
    const oge: YeniKapsamOgesi = { teknik, id: sonrakiKapsamKimligi(teknik, true, digerKimlikler(n)), ac_ref: icerik.acceptance_criteria_refs[0] ?? null, definition: "", valid: true };
    setYeniOgeler((l) => [...l, oge]);
    // Yeni öğe case'in kapsamına hemen girer (kullanıcı listeden çıkarabilir).
    setIcerik((c) => ({ ...c, covers: [...(c.covers ?? []).filter((x) => x.trim()), oge.id] }));
    odakla(ogeKimligi(kimlik, n, "tanim"));
  };
  const ogeGuncelle = (n: number, ek: Partial<YeniKapsamOgesi>) => {
    const eski = yeniOgeler[n];
    const yeni = { ...eski, ...ek };
    // Teknik / geçerlilik değişince kimlik, değiştirilmemiş öneriyse yeniden önerilir.
    if ((ek.teknik !== undefined || ek.valid !== undefined) && ek.id === undefined && eski.id === sonrakiKapsamKimligi(eski.teknik, eski.valid, digerKimlikler(n))) {
      yeni.id = sonrakiKapsamKimligi(yeni.teknik, yeni.valid, digerKimlikler(n));
    }
    setYeniOgeler((l) => l.map((o, j) => (j === n ? yeni : o)));
    // Kimlik değişirse case'in kapsamındaki atıf da taşınır.
    if (yeni.id !== eski.id) setIcerik((c) => ({ ...c, covers: (c.covers ?? []).map((x) => (x.trim() === eski.id.trim() ? yeni.id : x)) }));
  };
  const ogeSil = (n: number) => {
    const eski = yeniOgeler[n];
    setYeniOgeler((l) => l.filter((_, j) => j !== n));
    setIcerik((c) => ({ ...c, covers: (c.covers ?? []).filter((x) => x.trim() !== eski.id.trim()) }));
    odakla(ozet ? `${kimlik}-oge-ekle` : `${id("covers")}-serbest`);
  };
  const ogeHatalari = (n: number, alt: string) => hatalar.filter((h) => h.alan === "yeni_kapsam_ogeleri" && h.indeks === n && (h.alt ?? "id") === alt).map((h) => h.mesaj);

  const atifSecici = (alan: "assumption_refs" | "open_question_refs", baslik: string, secenekler: { id: string; metin: string }[]) => (
    <div className="alan" role="group" aria-label={baslik}>
      <span className="kucuk">
        {baslik} <span aria-hidden="true">*</span>
      </span>
      {!ozet ? (
        <>
          {/* Özet yok (özetsiz IDE üretimi): kimlikler elle yazılır. */}
          <label className="gorunmez" htmlFor={`${kimlik}-${alan}-serbest`}>{baslik}</label>
          <input
            id={`${kimlik}-${alan}-serbest`}
            className="mono"
            placeholder={alan === "assumption_refs" ? "A1, A2" : "Q1"}
            value={(icerik[alan] ?? []).join(",")}
            onChange={(ev) => yaz(alan, ev.target.value.split(","))}
          />
        </>
      ) : secenekler.length === 0 ? (
        <p className="soluk kucuk">Kayıt özetinde {alan === "assumption_refs" ? "varsayım" : "açık soru"} yok; bu durum seçilemez.</p>
      ) : (
        <div className="yeni-case-acler">
          {secenekler.map((o) => (
            <label key={o.id}>
              <input type="checkbox" checked={(icerik[alan] ?? []).includes(o.id)} onChange={() => listeDegistir(alan, o.id)} /> <strong className="mono">{o.id}</strong>{" "}
              <span className="soluk">{o.metin}</span>
            </label>
          ))}
        </div>
      )}
      {tanimsiz(alan, secenekler.map((o) => o.id))}
    </div>
  );
  const genel = hatalar.filter((h) => h.alan === null);
  const durum = icerik.readiness ?? "ready";
  const soruBekliyor = durum === "blocked";
  const ekOzet = [
    (icerik.test_data ?? []).length && `${(icerik.test_data ?? []).length} test verisi`,
    (icerik.teardown ?? []).filter((x) => x.trim()).length && "temizlik",
    icerik.tags.filter((x) => x.trim()).length && `${icerik.tags.filter((x) => x.trim()).length} etiket`,
  ].filter(Boolean);

  return (
    <form className="case-duzenle yeni-case-form" onSubmit={(ev) => void kaydet(ev)} noValidate aria-label="Yeni case formu">
      {hatalar.length > 0 && (
        <div ref={ozetRef} tabIndex={-1} className="uyari-kutusu uyari-hata yeni-case-ozet" role="alert" data-testid="yeni-case-hata-ozeti">
          <strong>{istemci.length ? "Kaydetmeden önce düzeltin" : "Sunucu case'i kaydetmedi; düzeltin"} ({hatalar.length})</strong>
          <ul>
            {hatalar.map((h, i) => (
              <li key={`${h.alan}-${i}`}>
                {h.alan ? (
                  <>
                    <button type="button" className="baglanti-dugme" onClick={() => alanaGit(h)}>
                      {ALAN_ADI[h.alan]}
                    </button>
                    : {h.mesaj}
                  </>
                ) : (
                  h.mesaj
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {islem.hata && !sunucu.length && !istemci.length && (
        <div ref={ozetRef} tabIndex={-1}>
          <AlanHatasi asistan={{ hata: islem.hata, kaynak: islem.hataNesnesi }}>{islem.hata}</AlanHatasi>
        </div>
      )}

      <div className="alan">
        <label htmlFor={id("title")}>
          Başlık <span aria-hidden="true">*</span>
        </label>
        <input id={id("title")} value={icerik.title} maxLength={BASLIK_EN_COK} required aria-required="true" onChange={(ev) => yaz("title", ev.target.value)} {...a11y("title")} />
        {alanMesaji("title")}
      </div>

      <fieldset className="alan" id={id("acceptance_criteria_refs")} {...grup("acceptance_criteria_refs", `${id("acceptance_criteria_refs")}-ipucu`)}>
        <legend>
          Kabul kriteri atıfları <span aria-hidden="true">*</span>
        </legend>
        <p id={`${id("acceptance_criteria_refs")}-ipucu`} className="soluk kucuk">
          Case'in doğruladığı kabul kriterlerini seçin; en az biri zorunlu.
        </p>
        {acler.length === 0 ? (
          <p className="soluk kucuk">Gereksinimde kabul kriteri yok; elle case kabul kriterine bağlanmalı.</p>
        ) : (
          <div className="yeni-case-acler">
            {acler.map((a) => (
              <label key={a.ref}>
                <input type="checkbox" checked={icerik.acceptance_criteria_refs.includes(a.ref)} onChange={() => acDegistir(a.ref)} /> <strong className="mono">{a.ref}</strong>{" "}
                <span className="soluk">{a.metin}</span>
              </label>
            ))}
          </div>
        )}
        {alanMesaji("acceptance_criteria_refs")}
      </fieldset>

      <fieldset className="alan" id={id("covers")} {...grup("covers", `${id("covers")}-ipucu ${id("covers")}-teknik`)}>
        <legend>
          Kapsadığı öğeler <span aria-hidden="true">*</span>
        </legend>
        <p id={`${id("covers")}-ipucu`} className="soluk kucuk">
          {listeKipi
            ? `Case'in çalıştırdığı kapsam öğelerini seçin (üretim ${ozet!.uretim_no} kapsam listesi). Listede yoksa aşağıdan yeni kapsam öğesi ekleyin.`
            : ozet
              ? "Kapsam listesinde öğe yok: aşağıdan yeni kapsam öğesi ekleyin."
              : "Bu gereksinimin kayıtlı kapsam listesi yok: kimlikleri virgülle ayırarak yazın (ör. EP-V1, BV-2) ya da yeni kapsam öğesi ekleyin."}
        </p>
        {listeKipi ? (
          <div className="yeni-case-gruplar">
            {[...gruplar.map((g) => ({ anahtar: g.t, baslik: `${g.t} · ${CASE_TEKNIGI[g.t]}`, ogeler: g.ogeler })), ...(digerOgeler.length ? [{ anahtar: "diger", baslik: "Diğer", ogeler: digerOgeler }] : [])].map(
              (g) => (
                <div key={g.anahtar} className="yeni-case-grup" role="group" aria-labelledby={`${id("covers")}-${g.anahtar}`}>
                  <p id={`${id("covers")}-${g.anahtar}`} className="kucuk yeni-case-grup-baslik">
                    {g.baslik}
                  </p>
                  <div className="yeni-case-acler">
                    {g.ogeler.map((o) => (
                      <label key={o.id}>
                        <input type="checkbox" checked={(icerik.covers ?? []).includes(o.id)} onChange={() => listeDegistir("covers", o.id)} /> <strong className="mono">{o.id}</strong>{" "}
                        <span className="soluk">{o.metin}</span>
                        {o.yeni ? (
                          <>
                            {" "}
                            <Cip ton="bilgi" boyut="kucuk">
                              yeni
                            </Cip>
                          </>
                        ) : o.elle ? (
                          <>
                            {" "}
                            <Cip boyut="kucuk">elle eklendi</Cip>
                          </>
                        ) : null}
                      </label>
                    ))}
                  </div>
                </div>
              ),
            )}
          </div>
        ) : (
          <>
            <label className="gorunmez" htmlFor={`${id("covers")}-serbest`}>
              Kapsam öğesi kimlikleri
            </label>
            <input
              id={`${id("covers")}-serbest`}
              className="mono"
              placeholder="EP-V1, BV-2"
              value={(icerik.covers ?? []).join(",")}
              onChange={(ev) => yaz("covers", ev.target.value.split(","))}
              {...a11y("covers", `${id("covers")}-ipucu`)}
            />
          </>
        )}
        {tanimsiz("covers", tumOgeler.map((o) => o.id))}
        <p id={`${id("covers")}-teknik`} className="kucuk" data-testid="yeni-case-teknik">
          Test tasarım tekniği:{" "}
          {turetilen.length ? (
            <strong>{turetilen.map((t) => `${t} (${CASE_TEKNIGI[t]})`).join(", ")}</strong>
          ) : (
            <span className="soluk">kapsam öğesi seçince belirlenir</span>
          )}
        </p>
        {alanMesaji("covers")}

        <div className="yeni-case-yeni-ogeler" data-testid="yeni-case-yeni-ogeler">
          {yeniOgeler.map((o, n) => {
            const idHata = ogeHatalari(n, "id");
            const tanimHata = ogeHatalari(n, "definition");
            const oneri = sonrakiKapsamKimligi(o.teknik, o.valid, digerKimlikler(n));
            const ipucuId = ogeKimligi(kimlik, n, "ipucu");
            return (
              <fieldset key={n} className="yeni-case-oge" data-testid="yeni-kapsam-ogesi">
                <legend>Yeni kapsam öğesi {n + 1}</legend>
                <div className="yeni-case-oge-satir">
                  <div className="alan">
                    <label htmlFor={ogeKimligi(kimlik, n, "teknik")}>Teknik</label>
                    <select id={ogeKimligi(kimlik, n, "teknik")} value={o.teknik} onChange={(ev) => ogeGuncelle(n, { teknik: ev.target.value as CaseTeknigi })}>
                      {CASE_TEKNIKLERI.map((t) => (
                        <option key={t} value={t}>
                          {t} · {CASE_TEKNIGI[t]}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="alan">
                    <label htmlFor={ogeKimligi(kimlik, n, "id")}>
                      Kimlik <span aria-hidden="true">*</span>
                    </label>
                    <input
                      id={ogeKimligi(kimlik, n, "id")}
                      className="mono"
                      value={o.id}
                      maxLength={12}
                      aria-invalid={idHata.length > 0 || undefined}
                      aria-describedby={[ipucuId, idHata.length ? `${ogeKimligi(kimlik, n, "id")}-hata` : ""].filter(Boolean).join(" ")}
                      onChange={(ev) => ogeGuncelle(n, { id: ev.target.value.toUpperCase() })}
                    />
                    <span id={ipucuId} className="soluk kucuk">
                      Önerilen: <span className="mono">{oneri}</span>
                    </span>
                    {idHata.length > 0 && (
                      <p id={`${ogeKimligi(kimlik, n, "id")}-hata`} className="hata-metin kucuk yeni-case-alan-hata">
                        {idHata.join(" ")}
                      </p>
                    )}
                  </div>
                  <div className="alan">
                    <label htmlFor={ogeKimligi(kimlik, n, "ac")}>Kabul kriteri</label>
                    <select id={ogeKimligi(kimlik, n, "ac")} value={o.ac_ref ?? ""} onChange={(ev) => ogeGuncelle(n, { ac_ref: ev.target.value || null })}>
                      <option value="">Bağlı değil</option>
                      {acler.map((a) => (
                        <option key={a.ref} value={a.ref}>
                          {a.ref}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                <label className="yeni-case-oge-gecersiz">
                  <input type="checkbox" checked={!o.valid} onChange={(ev) => ogeGuncelle(n, { valid: !ev.target.checked })} /> Geçersiz durum (reddedilen girdi, yasak geçiş, hata
                  koşulu)
                </label>
                <div className="alan">
                  <label htmlFor={ogeKimligi(kimlik, n, "tanim")}>
                    Tanım <span aria-hidden="true">*</span>
                  </label>
                  <OtoMetin
                    id={ogeKimligi(kimlik, n, "tanim")}
                    maxLength={TANIM_EN_COK}
                    value={o.definition}
                    placeholder="ör. Süresi dolmuş kupon kodu"
                    aria-invalid={tanimHata.length > 0 || undefined}
                    aria-describedby={tanimHata.length ? `${ogeKimligi(kimlik, n, "tanim")}-hata` : undefined}
                    onChange={(ev) => ogeGuncelle(n, { definition: ev.target.value })}
                  />
                  {tanimHata.length > 0 && (
                    <p id={`${ogeKimligi(kimlik, n, "tanim")}-hata`} className="hata-metin kucuk yeni-case-alan-hata">
                      {tanimHata.join(" ")}
                    </p>
                  )}
                </div>
                <button type="button" className="dugme dugme-hayalet dugme-kucuk" aria-label={`Yeni kapsam öğesi ${n + 1} sil${o.id ? ` (${o.id})` : ""}`} onClick={() => ogeSil(n)}>
                  Sil
                </button>
              </fieldset>
            );
          })}
          {ozet ? (
            <>
              <button
                type="button"
                id={`${kimlik}-oge-ekle`}
                className="dugme dugme-ikincil dugme-kucuk"
                disabled={yeniOgeler.length >= YENI_OGE_EN_COK}
                title={yeniOgeler.length >= YENI_OGE_EN_COK ? `Bir kayıtta en çok ${YENI_OGE_EN_COK} yeni kapsam öğesi eklenir.` : undefined}
                onClick={ogeEkle}
              >
                Yeni kapsam öğesi ekle
              </button>
              <p className="soluk kucuk">Listede olmayan senaryo için: öğe case'le birlikte kaydedilir ve bu üretimin kapsam listesine "elle eklendi" olarak girer.</p>
            </>
          ) : (
            // Ö1: özetsiz üretimde (ör. özetsiz IDE taslağı) core yeni öğeyi reddeder; düğme gösterilmez.
            <p className="soluk kucuk" data-testid="yeni-case-ozetsiz">
              {OZETSIZ_YENI_OGE_METNI}
            </p>
          )}
          {alanMesaji("yeni_kapsam_ogeleri")}
        </div>
      </fieldset>

      <div className="case-duzenle-ozellik">
        <div className="alan">
          <label htmlFor={id("type")}>Tür</label>
          <select id={id("type")} value={icerik.type} onChange={(ev) => yaz("type", ev.target.value as TestCaseIcerik["type"])} {...a11y("type")}>
            {CASE_TURLERI.map((k) => (
              <option key={k} value={k}>
                {CASE_TURU[k]}
              </option>
            ))}
          </select>
          {alanMesaji("type")}
        </div>
        <div className="alan">
          <label htmlFor={id("priority")}>Öncelik</label>
          <select id={id("priority")} value={icerik.priority ?? "P2"} onChange={(ev) => oncelikDegistir(ev.target.value as CaseOnceligi)} {...a11y("priority")}>
            {CASE_ONCELIKLERI.map((k) => (
              <option key={k} value={k}>
                {CASE_ONCELIGI[k].aciklama}
              </option>
            ))}
          </select>
          {alanMesaji("priority")}
        </div>
      </div>

      <div className="alan">
        <label htmlFor={id("priority_rationale")}>
          Öncelik gerekçesi <span aria-hidden="true">*</span>
        </label>
        <OtoMetin
          id={id("priority_rationale")}
          maxLength={GEREKCE_EN_COK}
          required
          aria-required="true"
          value={icerik.priority_rationale ?? ""}
          onChange={(ev) => yaz("priority_rationale", ev.target.value)}
          {...a11y("priority_rationale", `${id("priority_rationale")}-ipucu`)}
        />
        <span id={`${id("priority_rationale")}-ipucu`} className="soluk kucuk">
          Seçilen önceliğe göre önerildi; case'inize göre düzenleyin (etki ve olasılık, tek cümle).
        </span>
        {alanMesaji("priority_rationale")}
      </div>

      <div className="alan" data-testid="yeni-case-hazirlik">
        <label htmlFor={id("readiness")}>Hazır olma durumu</label>
        <select id={id("readiness")} value={durum} onChange={(ev) => hazirlikDegistir(ev.target.value as NonNullable<TestCaseIcerik["readiness"]>)} {...a11y("readiness", `${id("readiness")}-ipucu`)}>
          {CASE_HAZIRLIKLARI.map((k) => (
            <option key={k} value={k}>
              {CASE_HAZIRLIK[k].etiket}
            </option>
          ))}
        </select>
        <p id={`${id("readiness")}-ipucu`} className="soluk kucuk">
          {durum === "ready"
            ? "Beklenen sonuçlar kabul kriterine dayanıyor; varsayım ya da açık soru atfı yok. Elle case çoğunlukla böyledir."
            : durum === "assumption_dependent"
              ? "Beklenen sonuç bir varsayıma dayanıyor: en az bir varsayım seçin. Varsayım doğrulanmadan case onaylanamaz."
              : "Beklenen sonuç bir açık sorunun yanıtına bağlı: en az bir açık soru seçin. Beklenen sonuç boş kalır; yanıt gelince düzeltme ile yazılır."}
        </p>
        {durum === "assumption_dependent" && atifSecici("assumption_refs", "Varsayım atıfları", (ozet?.assumptions ?? []).map((a) => ({ id: a.id, metin: a.statement })))}
        {durum === "blocked" && atifSecici("open_question_refs", "Açık soru atıfları", (ozet?.open_questions ?? []).map((q) => ({ id: q.id, metin: q.question })))}
        {durum === "ready" && ((icerik.assumption_refs ?? []).length > 0 || (icerik.open_question_refs ?? []).length > 0) ? (
          <button
            type="button"
            className="dugme dugme-ikincil dugme-kucuk"
            onClick={() => setIcerik((c) => ({ ...c, readiness: "ready", assumption_refs: [], open_question_refs: [] }))}
          >
            Atıfları boşalt
          </button>
        ) : null}
        {alanMesaji("readiness")}
      </div>

      <div className="alan">
        <label htmlFor={id("preconditions")}>Ön koşullar (her satır bir ön koşul)</label>
        <OtoMetin id={id("preconditions")} value={icerik.preconditions.join("\n")} onChange={(ev) => yaz("preconditions", ev.target.value.split("\n"))} {...a11y("preconditions")} />
        {alanMesaji("preconditions")}
      </div>

      <fieldset className="alan" id={id("steps")} {...grup("steps")}>
        <legend>
          Adımlar <span aria-hidden="true">*</span>
        </legend>
        <p className="soluk kucuk">Her adımda eylem zorunlu; "Hazır" ve "Varsayıma bağlı" case'te her adımın beklenen sonucu da dolu olmalı.</p>
        <ol className="yeni-case-adimlar">
          {icerik.steps.map((s, i) => (
            <li key={i} className="adim-duzenle yeni-case-adim" data-testid="yeni-case-adim">
              <span className="mono">S{i + 1}</span>
              <label className="gorunmez" htmlFor={adimId(i, "a")}>{`S${i + 1} eylem`}</label>
              <OtoMetin id={adimId(i, "a")} placeholder="Eylem" value={s.action} onChange={(ev) => adimGuncelle(i, { action: ev.target.value })} />
              <label className="gorunmez" htmlFor={adimId(i, "d")}>{`S${i + 1} veri`}</label>
              <OtoMetin id={adimId(i, "d")} placeholder="Veri" value={s.data ?? ""} onChange={(ev) => adimGuncelle(i, { data: ev.target.value === "" ? null : ev.target.value })} />
              <label className="gorunmez" htmlFor={adimId(i, "e")}>{`S${i + 1} beklenen`}</label>
              <OtoMetin id={adimId(i, "e")} placeholder="Beklenen" value={s.expected} onChange={(ev) => adimGuncelle(i, { expected: ev.target.value })} />
              <span className="yeni-case-adim-eylem">
                <button
                  type="button"
                  id={adimId(i, "yukari")}
                  className="dugme dugme-hayalet dugme-kucuk"
                  aria-label={`S${i + 1} adımını yukarı taşı`}
                  disabled={i === 0}
                  onClick={() => adimTasi(i, -1)}
                >
                  ↑
                </button>
                <button
                  type="button"
                  id={adimId(i, "asagi")}
                  className="dugme dugme-hayalet dugme-kucuk"
                  aria-label={`S${i + 1} adımını aşağı taşı`}
                  disabled={i === icerik.steps.length - 1}
                  onClick={() => adimTasi(i, 1)}
                >
                  ↓
                </button>
                <button type="button" className="dugme dugme-hayalet dugme-kucuk" aria-label={`S${i + 1} adımını sil`} onClick={() => adimSil(i)}>
                  Sil
                </button>
              </span>
            </li>
          ))}
        </ol>
        <button type="button" id={`${kimlik}-adim-ekle`} className="dugme dugme-ikincil dugme-kucuk" onClick={adimEkle}>
          Adım ekle
        </button>
        {alanMesaji("steps")}
      </fieldset>

      <div className="alan">
        <label htmlFor={id("expected_result")}>
          Beklenen sonuç {!soruBekliyor && <span aria-hidden="true">*</span>}
        </label>
        <OtoMetin
          id={id("expected_result")}
          value={icerik.expected_result}
          readOnly={soruBekliyor}
          aria-readonly={soruBekliyor || undefined}
          placeholder={soruBekliyor ? "Soru yanıtlanınca yazılır" : undefined}
          onChange={(ev) => yaz("expected_result", ev.target.value)}
          {...a11y("expected_result", soruBekliyor ? `${id("expected_result")}-kilit` : undefined)}
        />
        {soruBekliyor && (
          <span id={`${id("expected_result")}-kilit`} className="soluk kucuk">
            "Soru bekliyor" case'te beklenen sonuç yazılmaz: açık soru yanıtlanınca düzeltme ile eklenir.
          </span>
        )}
        {alanMesaji("expected_result")}
      </div>

      <details className="yeni-case-ek" open={ekAcik} onToggle={(ev) => setEkAcik((ev.currentTarget as HTMLDetailsElement).open)} data-testid="yeni-case-ek-alanlar">
        <summary>
          Ek alanlar <span className="soluk kucuk">({ekOzet.length ? ekOzet.join(", ") : "test seviyesi, doğrulama noktası, test verisi, temizlik, etiketler"})</span>
        </summary>
        <div className="case-duzenle-ozellik">
          <div className="alan">
            <label htmlFor={id("verification_point")}>Doğrulama noktası</label>
            <select
              id={id("verification_point")}
              value={icerik.verification_point ?? "UI"}
              onChange={(ev) => yaz("verification_point", ev.target.value as TestCaseIcerik["verification_point"])}
              {...a11y("verification_point")}
            >
              {DOGRULAMA_NOKTALARI.map((k) => (
                <option key={k} value={k}>
                  {DOGRULAMA_NOKTASI[k]}
                </option>
              ))}
            </select>
            {alanMesaji("verification_point")}
          </div>
          <div className="alan">
            <label htmlFor={id("test_level")}>Test seviyesi</label>
            <select id={id("test_level")} value={icerik.test_level ?? ""} onChange={(ev) => yaz("test_level", ev.target.value || null)} {...a11y("test_level")}>
              <option value="">Belirtilmedi</option>
              {TEST_SEVIYELERI.map((k) => (
                <option key={k} value={k}>
                  {TEST_SEVIYESI[k]}
                </option>
              ))}
            </select>
            {alanMesaji("test_level")}
          </div>
        </div>

        <fieldset className="alan" id={id("test_data")} {...grup("test_data")}>
          <legend>Test verisi</legend>
          <p className="soluk kucuk">Yalnız sentetik veri. Güvenlik testi girdisi (saldırı verisi) yalnız burada yazılır; adımlarda verinin adıyla anılır.</p>
          {(icerik.test_data ?? []).map((v, i) => (
            <div key={i} className="veri-duzenle">
              <label className="gorunmez" htmlFor={`${kimlik}-v${i}-ad`}>{`Veri ${i + 1} adı`}</label>
              <input id={`${kimlik}-v${i}-ad`} className="mono" placeholder="Ad" maxLength={60} value={v.name} onChange={(ev) => veriGuncelle(i, { name: ev.target.value })} />
              <label className="gorunmez" htmlFor={`${kimlik}-v${i}-deger`}>{`Veri ${i + 1} değeri`}</label>
              <OtoMetin
                id={`${kimlik}-v${i}-deger`}
                className="oto-metin mono"
                placeholder="Değer"
                maxLength={2000}
                spellCheck={false}
                value={v.value}
                onChange={(ev) => veriGuncelle(i, { value: ev.target.value })}
              />
              <label className="gorunmez" htmlFor={`${kimlik}-v${i}-sinif`}>{`Veri ${i + 1} kapsam öğesi`}</label>
              <input
                id={`${kimlik}-v${i}-sinif`}
                className="mono"
                placeholder="Kapsam öğesi"
                value={v.class ?? ""}
                onChange={(ev) => veriGuncelle(i, { class: ev.target.value === "" ? null : ev.target.value })}
              />
              <span className="veri-duzenle-isaret">
                <label>
                  <input type="checkbox" checked={v.synthetic} onChange={(ev) => veriGuncelle(i, { synthetic: ev.target.checked })} /> Sentetik
                </label>
                <label>
                  <input type="checkbox" checked={v.is_attack_payload} onChange={(ev) => veriGuncelle(i, { is_attack_payload: ev.target.checked })} /> Güvenlik testi girdisi
                </label>
              </span>
              <button
                type="button"
                className="dugme dugme-hayalet dugme-kucuk"
                aria-label={`Veri ${i + 1} sil${v.name ? ` (${v.name})` : ""}`}
                onClick={() => setIcerik((c) => ({ ...c, test_data: (c.test_data ?? []).filter((_, j) => j !== i) }))}
              >
                Sil
              </button>
            </div>
          ))}
          <button
            type="button"
            className="dugme dugme-ikincil dugme-kucuk"
            onClick={() => setIcerik((c) => ({ ...c, test_data: [...(c.test_data ?? []), { name: "", value: "", class: null, synthetic: true, is_attack_payload: false }] }))}
          >
            Veri ekle
          </button>
          {alanMesaji("test_data")}
        </fieldset>

        <div className="alan">
          <label htmlFor={id("teardown")}>Temizlik adımları (her satır bir adım)</label>
          <OtoMetin id={id("teardown")} value={(icerik.teardown ?? []).join("\n")} onChange={(ev) => yaz("teardown", ev.target.value.split("\n"))} {...a11y("teardown")} />
          {alanMesaji("teardown")}
        </div>

        <div className="alan">
          <label htmlFor={id("tags")}>Etiketler</label>
          <input
            id={id("tags")}
            placeholder="giris, guvenlik"
            value={icerik.tags.join(",")}
            onChange={(ev) => yaz("tags", ev.target.value.split(","))}
            {...a11y("tags", `${id("tags")}-ipucu`)}
          />
          <span id={`${id("tags")}-ipucu`} className="soluk kucuk">
            Virgülle ayırın.
          </span>
          {alanMesaji("tags")}
        </div>
      </details>

      {genel.length > 0 && istemci.length === 0 && <p className="soluk kucuk">Alana bağlanamayan hatalar yukarıdaki özette.</p>}

      <div className="eylemler">
        <IslemDugmesi izin="case.create" type="submit" calisiyor={islem.calisiyor}>
          Case'i kaydet
        </IslemDugmesi>
        <button type="button" className="dugme dugme-hayalet" disabled={islem.calisiyor} onClick={vazgec}>
          Vazgeç
        </button>
      </div>
    </form>
  );
}

// ------------------------------------------------------------------ asistan

type YardimHali =
  | { tur: "bos" }
  | { tur: "suruyor"; jobId: string; talimat: string; baslangic: number }
  | { tur: "durdu"; jobId: string; talimat: string; hata: unknown; neden: "okuma" | "sure" }
  | { tur: "bitti"; talimat: string; d: CaseYardimDurumu; uygulandi: boolean; atilanAc: string[] }
  | { tur: "iptal"; talimat: string };

/**
 * "Asistana anlat" (ANALIZ §4.2 A): talimat → `case-draft-assist` işi → yoklama. Bitince taslak boş
 * forma doğrudan uygulanır; formda içerik varsa üzerine yazmadan önce "Forma uygula" sorulur. Takip
 * talimatı formun o anki hâlini `mevcut_icerik` olarak gönderir. Yoklama ardışık okuma hatasında ya da
 * toplam süre sınırında (3 dk) durur ("Tekrar dene"); "Beklemeyi bırak" işi izlemeyi keser (sunucuda iş
 * kendi biter, sonuç kullanılmaz).
 */
function CaseAsistani({
  requirementId,
  icerik,
  yeniOgeler,
  uygula,
}: {
  requirementId: string;
  icerik: TestCaseIcerik;
  yeniOgeler: readonly YeniKapsamOgesi[];
  /** Taslağı forma uygular; gereksinimde olmayan (forma alınmayan) kabul kriteri atıflarını döner. */
  uygula: (d: CaseYardimDurumu) => string[];
}) {
  const kimlik = useId();
  const [talimat, setTalimat] = useState("");
  const [hal, setHal] = useState<YardimHali>({ tur: "bos" });
  const [tur, setTur] = useState(0);
  const hataSayisi = useRef(0);
  const baslat = useIslem();
  const sonucRef = useRef<HTMLDivElement>(null);
  // Yoklama bitince formun boş olup olmadığı o anki hâle göre (kapanış eski değeri görmesin).
  const bosRef = useRef(formBosMu(icerik, yeniOgeler));
  bosRef.current = formBosMu(icerik, yeniOgeler);
  const uygulaRef = useRef(uygula);
  uygulaRef.current = uygula;

  const suruyor = hal.tur === "suruyor";
  const jobId = hal.tur === "suruyor" ? hal.jobId : null;
  useEffect(() => {
    if (!jobId || hal.tur !== "suruyor") return;
    const { talimat: talimatMetni, baslangic } = hal;
    let iptal = false;
    const zaman = setTimeout(() => {
      // Toplam bekleme sınırı: iş bitmediyse yoklama durur, kullanıcı isterse sürdürür.
      if (Date.now() - baslangic > caseYardimAyari.sureSiniriMs) {
        setHal({ tur: "durdu", jobId, talimat: talimatMetni, hata: null, neden: "sure" });
        return;
      }
      api
        .caseYardimDurumu(requirementId, jobId)
        .then((d) => {
          if (iptal) return;
          hataSayisi.current = 0;
          if (d.durum === "running") return setTur((n) => n + 1);
          if (d.durum === "done" && d.taslak && bosRef.current) {
            const atilanAc = uygulaRef.current(d);
            setHal({ tur: "bitti", talimat: talimatMetni, d, uygulandi: true, atilanAc });
          } else {
            setHal({ tur: "bitti", talimat: talimatMetni, d, uygulandi: false, atilanAc: [] });
            requestAnimationFrame(() => sonucRef.current?.focus());
          }
        })
        .catch((e: unknown) => {
          if (iptal) return;
          // İş bulunamadı (süresi doldu / başka oturum): yoklama sürdürülmez.
          if (e instanceof ApiError && e.status === 404) {
            return setHal({
              tur: "bitti",
              talimat: talimatMetni,
              d: { durum: "failed", taslak: null, aciklama: null, uyarilar: [], ai_call_id: null, hata: "Asistan işi bulunamadı; talimatı yeniden gönderin." },
              uygulandi: false,
              atilanAc: [],
            });
          }
          hataSayisi.current += 1;
          if (hataSayisi.current >= YOKLAMA_HATA_SINIRI) setHal({ tur: "durdu", jobId, talimat: talimatMetni, hata: e, neden: "okuma" });
          else setTur((n) => n + 1);
        });
    }, caseYardimAyari.aralikMs);
    return () => {
      iptal = true;
      clearTimeout(zaman);
    };
    // `tur` her yoklama turunda efekti yeniden kurar.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, tur, requirementId]);

  async function gonder(ev: FormEvent) {
    ev.preventDefault();
    const metin = talimat.trim();
    if (!metin || suruyor) return;
    const bos = formBosMu(icerik, yeniOgeler);
    // Ö2: takip talimatında formda tanımlı (kimliği ve tanımı dolu) yeni kapsam öğeleri de gider; asistan
    // onları mevcut öğe sayar, core denetimde tanımlı sayar ve aynı kimliği yeniden önermez.
    const ogeler = bos ? [] : gonderilecekOgeler(yeniOgeler);
    const y = await baslat.calistir(() =>
      api.caseYardimBaslat(requirementId, {
        talimat: metin,
        ...(bos ? {} : { mevcut_icerik: icerikTemizle(icerik) }),
        ...(ogeler.length ? { yeni_kapsam_ogeleri: ogeler } : {}),
      }),
    );
    if (!y) return;
    hataSayisi.current = 0;
    setTalimat("");
    setHal({ tur: "suruyor", jobId: y.job_id, talimat: metin, baslangic: Date.now() });
  }

  const bitti = hal.tur === "bitti" ? hal : null;
  const talimatId = `${kimlik}-talimat`;
  // Talimatı reddeden 422 (gizli bilgi, kişisel veri, uzunluk) talimat alanına bağlanır.
  const talimatHatasi = baslat.hataNesnesi instanceof ApiError && baslat.hataNesnesi.status === 422;
  const durumMetni = (t: string) => <q className="yeni-case-talimat">{t.length > 120 ? `${t.slice(0, 117)}…` : t}</q>;
  return (
    <section className="yeni-case-asistan" aria-labelledby={`${kimlik}-baslik`} data-testid="case-asistani">
      <h4 id={`${kimlik}-baslik`}>Asistana anlat</h4>
      <p id={`${kimlik}-aciklama`} className="soluk kucuk">
        Test etmek istediğinizi düz yazıyla anlatın; asistan formu doldurur. Formda içerik varsa talimatınız o içeriği düzeltir (ör. "AC3 için sınır değer case'i
        yaz", "S2'nin negatif hâlini yaz").
      </p>
      <form onSubmit={(ev) => void gonder(ev)} noValidate>
        <div className="alan">
          <label htmlFor={talimatId}>Talimat</label>
          <textarea
            id={talimatId}
            rows={3}
            maxLength={TALIMAT_EN_COK}
            value={talimat}
            aria-invalid={talimatHatasi || undefined}
            aria-describedby={[`${kimlik}-aciklama`, `${kimlik}-sayac`, talimatHatasi ? `${kimlik}-talimat-hata` : ""].filter(Boolean).join(" ")}
            onChange={(ev) => setTalimat(ev.target.value)}
            placeholder="ör. AC3 için sınır değer case'i yaz"
          />
          <span id={`${kimlik}-sayac`} className="soluk kucuk">
            {talimat.length}/{TALIMAT_EN_COK} karakter
          </span>
        </div>
        <div className="eylemler">
          <IslemDugmesi
            izin="case.create"
            type="submit"
            tur="ikincil"
            calisiyor={baslat.calisiyor || suruyor}
            disabled={!talimat.trim()}
            title={!talimat.trim() ? "Önce talimatı yazın." : undefined}
          >
            {formBosMu(icerik, yeniOgeler) ? "Asistana gönder" : "Formu asistanla düzelt"}
          </IslemDugmesi>
        </div>
      </form>
      {baslat.hata && (
        <div id={`${kimlik}-talimat-hata`}>
          <AlanHatasi asistan={{ hata: baslat.hata, kaynak: baslat.hataNesnesi }}>
            {talimatHatasi && baslat.hataNesnesi instanceof ApiError && baslat.hataNesnesi.hatalar?.length
              ? sunucuHatalari(baslat.hataNesnesi.hatalar)
                  .map((h) => h.mesaj)
                  .join(" ")
              : baslat.hata}
          </AlanHatasi>
        </div>
      )}

      <div role="status" aria-live="polite" className="yeni-case-asistan-durum" data-testid="case-asistani-durum">
        {hal.tur === "suruyor" && (
          <p className="kucuk">
            <span className="donen donen-kucuk" aria-hidden="true" /> Asistan taslağı hazırlıyor: {durumMetni(hal.talimat)}
          </p>
        )}
        {hal.tur === "iptal" && <p className="soluk kucuk">Beklemeyi bıraktınız; bu talimatın sonucu forma uygulanmayacak.</p>}
        {bitti?.d.durum === "done" && bitti.uygulandi && <p className="kucuk">Asistanın taslağı forma uygulandı. Kaydetmeden önce gözden geçirin.</p>}
      </div>
      {suruyor && (
        <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={() => setHal({ tur: "iptal", talimat: hal.talimat })}>
          Beklemeyi bırak
        </button>
      )}
      {hal.tur === "durdu" && (
        <HataKutusu
          hata={
            hal.neden === "sure"
              ? "Asistan 3 dakikadır yanıt vermedi; beklemeyi durdurduk. Tekrar deneyebilir ya da talimatı kısaltıp yeniden gönderebilirsiniz."
              : "Asistanın sonucu alınamadı. Bağlantınızı kontrol edip tekrar deneyin."
          }
          kaynak={hal.neden === "okuma" ? hal.hata : undefined}
          kayitDisi={hal.neden === "sure"}
          yenile={() => {
            hataSayisi.current = 0;
            setHal({ tur: "suruyor", jobId: hal.jobId, talimat: hal.talimat, baslangic: Date.now() });
          }}
        />
      )}

      {bitti && (
        <div ref={sonucRef} tabIndex={-1} className="yeni-case-asistan-sonuc" data-testid="case-asistani-sonuc">
          <p className="soluk kucuk">Talimat: {durumMetni(bitti.talimat)}</p>
          {bitti.d.durum === "failed" ? (
            <AlanHatasi>{bitti.d.hata ?? "Asistan taslak hazırlayamadı."}</AlanHatasi>
          ) : (
            <YardimSonucu bitti={bitti} uygula={() => setHal({ ...bitti, uygulandi: true, atilanAc: uygula(bitti.d) })} yoksay={() => setHal({ tur: "bos" })} />
          )}
        </div>
      )}
      <p className="kucuk yeni-case-not" data-testid="yeni-case-asistan-notu">
        {ASISTAN_NOTU}
      </p>
    </section>
  );
}

function YardimSonucu({
  bitti,
  uygula,
  yoksay,
}: {
  bitti: Extract<YardimHali, { tur: "bitti" }>;
  uygula: () => void;
  yoksay: () => void;
}): ReactNode {
  const { d, uygulandi, atilanAc } = bitti;
  const uyarilar = sunucuHatalari(d.uyarilar);
  const ogeler = d.yeni_kapsam_ogeleri ?? [];
  return (
    <>
      {d.aciklama && (
        <p className="kucuk" data-testid="case-asistani-aciklama">
          {d.aciklama}
        </p>
      )}
      {ogeler.length > 0 && (
        <div className="kucuk" data-testid="case-asistani-yeni-ogeler">
          Önerilen yeni kapsam öğesi:
          <ul>
            {ogeler.map((o) => (
              <li key={o.id}>
                <span className="mono">{o.id}</span> {o.definition}
              </li>
            ))}
          </ul>
        </div>
      )}
      {uyarilar.length > 0 && (
        <Uyari baslik="Asistanın taslağında düzeltilecekler">
          <ul>
            {uyarilar.map((u, i) => (
              <li key={i}>{u.alan ? `${ALAN_ADI[u.alan]}: ${u.mesaj}` : u.mesaj}</li>
            ))}
          </ul>
        </Uyari>
      )}
      {atilanAc.length > 0 && <p className="kucuk uyari-metin">Gereksinimde olmayan kabul kriteri atfı forma alınmadı: {atilanAc.join(", ")}.</p>}
      {!uygulandi && d.taslak && (
        <>
          <p className="kucuk">
            Taslak hazır: <strong>{d.taslak.title || "(başlıksız)"}</strong> · {d.taslak.steps.length} adım. Formdaki içeriğin yerine geçer.
          </p>
          <div className="eylemler">
            <button type="button" className="dugme dugme-ikincil dugme-kucuk" onClick={uygula}>
              Forma uygula
            </button>
            <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={yoksay}>
              Yoksay
            </button>
          </div>
        </>
      )}
    </>
  );
}
