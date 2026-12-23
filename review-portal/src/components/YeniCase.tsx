// 015 elle case ekleme (specs/015-manuel-case/ANALIZ.md §4.1–§4.3): Case review ekranındaki "Yeni case"
// bölümü. Form v3 case alanlarını (düzeltme formuyla aynı alan kümesi) toplar ve `POST
// /requirements/{id}/cases` ile kaydeder; "Asistana anlat" paneli `case-draft-assist` işini başlatıp
// yoklar ve taslağı forma doldurur. Asistan hiçbir şey kaydetmez: kaydı kullanıcı "Case'i kaydet" ile yapar.
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api } from "../api/client";
import { ApiError } from "../api/http";
import {
  CASE_HAZIRLIKLARI,
  CASE_ONCELIKLERI,
  CASE_TEKNIKLERI,
  CASE_TURLERI,
  DOGRULAMA_NOKTALARI,
  TEST_SEVIYELERI,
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
import { hataListesi, TEKNIK_ONEK_IPUCU } from "../lib/caseV3";
import { YOKLAMA_HATA_SINIRI } from "../lib/derinlestirme";
import { CASE_HAZIRLIK, CASE_ONCELIGI, CASE_TEKNIGI, CASE_TURU, DOGRULAMA_NOKTASI, TEST_SEVIYESI } from "../lib/etiketler";
import {
  ALAN_ADI,
  ASISTAN_NOTU,
  BASLIK_EN_COK,
  bosIcerik,
  formBosMu,
  icerikTemizle,
  istemciHatalari,
  sunucuHatalari,
  TALIMAT_EN_COK,
  taslagiFormaCevir,
  type FormAlani,
  type FormHatasi,
} from "../lib/yeniCase";
import { OtoMetin } from "./CaseKarti";
import { AlanHatasi, HataKutusu, IslemDugmesi, Uyari } from "./ui";
import "../stiller/yeni-case.css";

/** Asistan işinin yoklama aralığı (ms); testler küçültür. */
export const caseYardimAyari = { aralikMs: 1500 };

export const YENI_CASE_BASLIK_ID = "yeni-case-baslik";

/** Alanın DOM kimliği (hata özetindeki bağlantı ve `aria-describedby` için). */
const alanKimligi = (onek: string, alan: FormAlani) => `${onek}-${alan}`;

/**
 * "Yeni case" bölümü: asistan paneli + form. Form durumu burada tutulur; asistan taslağı forma bu
 * katmanda uygulanır ve son uygulanan yardımın `ai_call_id`'si kayıtta `yardim_call_id` olarak gider.
 */
export function YeniCaseBolumu({
  requirementId,
  acler,
  kaydedildi,
  kapat,
  ozet = null,
}: {
  /** Gereksinimin EN SON üretiminin özeti: kapsam öğesi / varsayım / açık soru seçicileri yalnız bunu sunar. */
  ozet?: CaseUretimOzeti | null;
  requirementId: string;
  /** Gereksinimin kabul kriterleri (atıf seçimi; en az biri zorunlu, K7). */
  acler: readonly KabulKriteri[];
  kaydedildi: (tc: TestCase) => void;
  kapat: () => void;
}) {
  const kimlik = useId();
  const [icerik, setIcerik] = useState<TestCaseIcerik>(bosIcerik);
  const [yardimCallId, setYardimCallId] = useState<string | null>(null);
  const [uygulamaNo, setUygulamaNo] = useState(0);
  const baslikRef = useRef<HTMLHeadingElement>(null);
  // Bölüm açılınca odak başlığa (ekran okuyucu bölümü duyurur; ?yeni=1 bağlantısıyla gelen de).
  useEffect(() => {
    requestAnimationFrame(() => baslikRef.current?.focus());
  }, []);

  const uygula = useCallback(
    (d: CaseYardimDurumu): string[] => {
      if (!d.taslak) return [];
      const { icerik: yeni, atilanAc } = taslagiFormaCevir(d.taslak, acler);
      setIcerik(yeni);
      setYardimCallId(d.ai_call_id);
      setUygulamaNo((n) => n + 1);
      // Odak forma (başlık alanı): kullanıcı taslağı gözden geçirmeye oradan başlar.
      requestAnimationFrame(() => (document.getElementById(alanKimligi(kimlik, "title")) as HTMLInputElement | null)?.focus());
      return atilanAc;
    },
    [acler, kimlik],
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
        <CaseAsistani requirementId={requirementId} icerik={icerik} uygula={uygula} />
        <YeniCaseFormu
          key={uygulamaNo}
          kimlik={kimlik}
          requirementId={requirementId}
          acler={acler}
          icerik={icerik}
          setIcerik={setIcerik}
          yardimCallId={yardimCallId}
          kaydedildi={kaydedildi}
          vazgec={kapat}
          asistanTaslagi={uygulamaNo > 0}
          ozet={ozet}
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
  yardimCallId,
  kaydedildi,
  vazgec,
  asistanTaslagi,
  ozet,
}: {
  /** Gereksinimin en son üretiminin özeti (kimlik seçicileri); yoksa kapsam öğesi serbest metin. */
  ozet: CaseUretimOzeti | null;
  kimlik: string;
  requirementId: string;
  acler: readonly KabulKriteri[];
  icerik: TestCaseIcerik;
  setIcerik: (f: (i: TestCaseIcerik) => TestCaseIcerik) => void;
  yardimCallId: string | null;
  kaydedildi: (tc: TestCase) => void;
  vazgec: () => void;
  /** Form asistan taslağıyla dolduruldu (gözden geçirme notu gösterilir). */
  asistanTaslagi: boolean;
}) {
  const islem = useIslem();
  const [istemci, setIstemci] = useState<FormHatasi[]>([]);
  const ozetRef = useRef<HTMLDivElement>(null);
  const id = (alan: FormAlani) => alanKimligi(kimlik, alan);
  const yaz = <K extends keyof TestCaseIcerik>(alan: K, deger: TestCaseIcerik[K]) => setIcerik((i) => ({ ...i, [alan]: deger }));

  // 422: sunucunun alan bazlı listesi (`hatalar`; yoksa detay metninin maddeleri).
  const e = islem.hataNesnesi;
  const maddeler = hataListesi(islem.hata).maddeler;
  const sunucu: FormHatasi[] =
    e instanceof ApiError && e.status === 422 ? sunucuHatalari(e.hatalar?.length ? e.hatalar : maddeler.length ? maddeler : [islem.hata ?? ""]) : [];
  const hatalar = istemci.length ? istemci : sunucu;
  const alanHatalari = (alan: FormAlani) => hatalar.filter((h) => h.alan === alan).map((h) => h.mesaj);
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
  const ozeteOdaklan = () => requestAnimationFrame(() => ozetRef.current?.focus());
  const alanaGit = (alan: FormAlani) => {
    const el = document.getElementById(id(alan)) as HTMLElement | null;
    // Fieldset'te ilk denetime odaklanılır.
    const hedef = el && el.tagName === "FIELDSET" ? (el.querySelector("input, textarea, select, button") as HTMLElement | null) : el;
    hedef?.focus();
  };

  async function kaydet(ev: FormEvent) {
    ev.preventDefault();
    const h = istemciHatalari(icerik, acler, ozet);
    setIstemci(h);
    if (h.length) {
      islem.temizle();
      return ozeteOdaklan();
    }
    const tc = await islem.calistir(() => api.caseOlustur(requirementId, { icerik: icerikTemizle(icerik), yardim_call_id: yardimCallId }));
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
  const teknikDegistir = (t: CaseTeknigi) =>
    setIcerik((c) => {
      const m = c.technique ?? [];
      return { ...c, technique: m.includes(t) ? m.filter((x) => x !== t) : CASE_TEKNIKLERI.filter((x) => x === t || m.includes(x)) };
    });
  const acDegistir = (ref: string) =>
    setIcerik((c) => {
      const m = c.acceptance_criteria_refs;
      return { ...c, acceptance_criteria_refs: m.includes(ref) ? m.filter((x) => x !== ref) : acler.map((a) => a.ref).filter((x) => x === ref || m.includes(x)) };
    });

  // 015: kapsam öğesi / varsayım / açık soru seçicileri yalnız gereksinimin EN SON üretiminin kimliklerini sunar
  // (eski üretimin kimliği sunucuda 422). Formda listede olmayan kimlik (ör. asistan taslağından) ayrıca söylenir.
  const ozetOgeleri = ozet?.coverage_items ?? [];
  type ListeAlani = "covers" | "assumption_refs" | "open_question_refs";
  const listeDegistir = (alan: ListeAlani, deger: string) =>
    setIcerik((c) => {
      const m = (c[alan] ?? []).filter((x) => x.trim());
      return { ...c, [alan]: m.includes(deger) ? m.filter((x) => x !== deger) : [...m, deger] };
    });
  const tanimsiz = (alan: ListeAlani, bilinen: string[]) => {
    const l = (icerik[alan] ?? []).map((x) => x.trim()).filter((x) => x && !bilinen.includes(x));
    return l.length ? (
      <p className="kucuk uyari-metin" data-testid={`yeni-case-tanimsiz-${alan}`}>
        Son üretimde tanımlı değil (sunucu reddeder): <span className="mono">{l.join(", ")}</span>{" "}
        <button type="button" className="baglanti-dugme" onClick={() => setIcerik((c) => ({ ...c, [alan]: (c[alan] ?? []).filter((x) => bilinen.includes(x.trim())) }))}>
          Kaldır
        </button>
      </p>
    ) : null;
  };
  const atifSecici = (alan: "assumption_refs" | "open_question_refs", baslik: string, secenekler: { id: string; metin: string }[]) => (
    <div className="alan" role="group" aria-label={baslik}>
      <span className="kucuk">{baslik}</span>
      {secenekler.length === 0 ? (
        <p className="soluk kucuk">Son üretimde kayıt yok.</p>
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
  const hazirDegil = (icerik.readiness ?? "ready") !== "ready";

  return (
    <form className="case-duzenle yeni-case-form" onSubmit={(ev) => void kaydet(ev)} noValidate aria-label="Yeni case formu">
      {asistanTaslagi && (
        <p className="kucuk yeni-case-not" data-testid="yeni-case-asistan-notu">
          {ASISTAN_NOTU}
        </p>
      )}
      {hatalar.length > 0 && (
        <div ref={ozetRef} tabIndex={-1} className="uyari-kutusu uyari-hata yeni-case-ozet" role="alert" data-testid="yeni-case-hata-ozeti">
          <strong>{istemci.length ? "Kaydetmeden önce düzeltin" : "Sunucu case'i kaydetmedi; düzeltin"} ({hatalar.length})</strong>
          <ul>
            {hatalar.map((h, i) => (
              <li key={`${h.alan}-${i}`}>
                {h.alan ? (
                  <>
                    <button type="button" className="baglanti-dugme" onClick={() => alanaGit(h.alan!)}>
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
          <select id={id("priority")} value={icerik.priority ?? "P2"} onChange={(ev) => yaz("priority", ev.target.value as TestCaseIcerik["priority"])} {...a11y("priority")}>
            {CASE_ONCELIKLERI.map((k) => (
              <option key={k} value={k}>
                {CASE_ONCELIGI[k].aciklama}
              </option>
            ))}
          </select>
          {alanMesaji("priority")}
        </div>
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
        </div>
      </div>

      <div className="alan">
        <label htmlFor={id("priority_rationale")}>Öncelik gerekçesi</label>
        <OtoMetin
          id={id("priority_rationale")}
          maxLength={300}
          value={icerik.priority_rationale ?? ""}
          onChange={(ev) => yaz("priority_rationale", ev.target.value)}
          {...a11y("priority_rationale")}
        />
        {alanMesaji("priority_rationale")}
      </div>

      <fieldset className="alan" id={id("technique")} {...grup("technique")}>
        <legend>
          Test tasarım teknikleri <span aria-hidden="true">*</span>
        </legend>
        <div className="satir-ogeler">
          {CASE_TEKNIKLERI.map((t) => (
            <label key={t}>
              <input type="checkbox" checked={(icerik.technique ?? []).includes(t)} onChange={() => teknikDegistir(t)} /> {t} <span className="soluk kucuk">({CASE_TEKNIGI[t]})</span>
            </label>
          ))}
        </div>
        {alanMesaji("technique")}
      </fieldset>

      {ozetOgeleri.length > 0 ? (
        <fieldset className="alan" id={id("covers")} {...grup("covers", `${id("covers")}-ipucu`)}>
          <legend>
            Kapsadığı öğeler <span aria-hidden="true">*</span>
          </legend>
          <p id={`${id("covers")}-ipucu`} className="soluk kucuk">
            Son üretimin (üretim {ozet!.uretim_no}) kapsam öğeleri; önek seçili teknikle uyumlu olmalı ({TEKNIK_ONEK_IPUCU}).
          </p>
          <div className="yeni-case-acler">
            {ozetOgeleri.map((o) => (
              <label key={o.id}>
                <input type="checkbox" checked={(icerik.covers ?? []).includes(o.id)} onChange={() => listeDegistir("covers", o.id)} /> <strong className="mono">{o.id}</strong>{" "}
                <span className="soluk">{o.definition}</span>
              </label>
            ))}
          </div>
          {tanimsiz("covers", ozetOgeleri.map((o) => o.id))}
          {alanMesaji("covers")}
        </fieldset>
      ) : (
        <div className="alan">
          <label htmlFor={id("covers")}>
            Kapsadığı öğeler <span aria-hidden="true">*</span>
          </label>
          <input
            id={id("covers")}
            className="mono"
            placeholder="EP-V1, BV-2"
            value={(icerik.covers ?? []).join(",")}
            onChange={(ev) => yaz("covers", ev.target.value.split(","))}
            {...a11y("covers", `${id("covers")}-ipucu`)}
          />
          <span id={`${id("covers")}-ipucu`} className="soluk kucuk">
            Virgülle ayırın. Kimlik öneki seçili teknikle uyumlu olmalı ({TEKNIK_ONEK_IPUCU}); tanımsız öğe sunucuda reddedilir.
          </span>
          {alanMesaji("covers")}
        </div>
      )}

      <fieldset className="alan" id={id("readiness")} {...grup("readiness", `${id("readiness")}-ipucu`)} data-testid="yeni-case-hazirlik">
        <legend>Hazır olma durumu</legend>
        <div className="alan">
          <label htmlFor={`${id("readiness")}-durum`}>Durum</label>
          <select
            id={`${id("readiness")}-durum`}
            value={icerik.readiness ?? "ready"}
            onChange={(ev) => yaz("readiness", ev.target.value as TestCaseIcerik["readiness"])}
          >
            {CASE_HAZIRLIKLARI.map((k) => (
              <option key={k} value={k}>
                {CASE_HAZIRLIK[k].etiket}
              </option>
            ))}
          </select>
        </div>
        <p id={`${id("readiness")}-ipucu`} className="soluk kucuk">
          Elle case çoğunlukla "Hazır" yazılır. Varsayıma bağlı ya da soru bekleyen case yalnız son üretimin varsayım / açık sorularına atıf yapabilir.
        </p>
        {icerik.readiness === "assumption_dependent" && atifSecici("assumption_refs", "Varsayım atıfları", (ozet?.assumptions ?? []).map((a) => ({ id: a.id, metin: a.statement })))}
        {icerik.readiness === "blocked" && atifSecici("open_question_refs", "Açık soru atıfları", (ozet?.open_questions ?? []).map((q) => ({ id: q.id, metin: q.question })))}
        {(icerik.readiness === "ready" && ((icerik.assumption_refs ?? []).length > 0 || (icerik.open_question_refs ?? []).length > 0)) || hazirDegil ? (
          <button
            type="button"
            className="dugme dugme-ikincil dugme-kucuk"
            onClick={() => setIcerik((c) => ({ ...c, readiness: "ready", assumption_refs: [], open_question_refs: [] }))}
          >
            Hazır yap: atıfları boşalt
          </button>
        ) : null}
        {alanMesaji("readiness")}
      </fieldset>

      <div className="alan">
        <label htmlFor={id("preconditions")}>Ön koşullar (her satır bir ön koşul)</label>
        <OtoMetin id={id("preconditions")} value={icerik.preconditions.join("\n")} onChange={(ev) => yaz("preconditions", ev.target.value.split("\n"))} {...a11y("preconditions")} />
        {alanMesaji("preconditions")}
      </div>

      <fieldset className="alan" id={id("steps")} {...grup("steps")}>
        <legend>
          Adımlar <span aria-hidden="true">*</span>
        </legend>
        <p className="soluk kucuk">Her adımda eylem zorunlu; "Hazır" case'te her adımın beklenen sonucu da dolu olmalı.</p>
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
        <label htmlFor={id("expected_result")}>Beklenen sonuç</label>
        <OtoMetin id={id("expected_result")} value={icerik.expected_result} onChange={(ev) => yaz("expected_result", ev.target.value)} {...a11y("expected_result")} />
        {alanMesaji("expected_result")}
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
  | { tur: "suruyor"; jobId: string; talimat: string }
  | { tur: "durdu"; jobId: string; talimat: string; hata: unknown }
  | { tur: "bitti"; talimat: string; d: CaseYardimDurumu; uygulandi: boolean; atilanAc: string[] }
  | { tur: "iptal"; talimat: string };

/**
 * "Asistana anlat" (ANALIZ §4.2 A): talimat → `case-draft-assist` işi → yoklama. Bitince taslak boş
 * forma doğrudan uygulanır; formda içerik varsa üzerine yazmadan önce "Forma uygula" sorulur. Takip
 * talimatı formun o anki hâlini `mevcut_icerik` olarak gönderir. Yoklama ardışık 3 okuma hatasında
 * durur ("Tekrar dene"); "Yoklamayı bırak" işi izlemeyi keser (sunucuda iş kendi biter, sonuç kullanılmaz).
 */
function CaseAsistani({
  requirementId,
  icerik,
  uygula,
}: {
  requirementId: string;
  icerik: TestCaseIcerik;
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
  const icerikRef = useRef(icerik);
  icerikRef.current = icerik;
  const uygulaRef = useRef(uygula);
  uygulaRef.current = uygula;

  const suruyor = hal.tur === "suruyor";
  const jobId = hal.tur === "suruyor" ? hal.jobId : null;
  useEffect(() => {
    if (!jobId || hal.tur !== "suruyor") return;
    const talimatMetni = hal.talimat;
    let iptal = false;
    const zaman = setTimeout(() => {
      api
        .caseYardimDurumu(requirementId, jobId)
        .then((d) => {
          if (iptal) return;
          hataSayisi.current = 0;
          if (d.durum === "running") return setTur((n) => n + 1);
          if (d.durum === "done" && d.taslak && formBosMu(icerikRef.current)) {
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
          if (hataSayisi.current >= YOKLAMA_HATA_SINIRI) setHal({ tur: "durdu", jobId, talimat: talimatMetni, hata: e });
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
    const bos = formBosMu(icerik);
    const y = await baslat.calistir(() => api.caseYardimBaslat(requirementId, { talimat: metin, ...(bos ? {} : { mevcut_icerik: icerikTemizle(icerik) }) }));
    if (!y) return;
    hataSayisi.current = 0;
    setTalimat("");
    setHal({ tur: "suruyor", jobId: y.job_id, talimat: metin });
  }

  const bitti = hal.tur === "bitti" ? hal : null;
  const talimatId = `${kimlik}-talimat`;
  return (
    <section className="yeni-case-asistan" aria-labelledby={`${kimlik}-baslik`} data-testid="case-asistani">
      <h4 id={`${kimlik}-baslik`}>Asistana anlat</h4>
      <p id={`${kimlik}-aciklama`} className="soluk kucuk">
        Test etmek istediğinizi düz yazıyla anlatın; asistan formu doldurur. Formda içerik varsa talimatınız o içeriği düzeltir ("adım 3'ü ikiye böl", "negatif hâlini
        yaz").
      </p>
      <form onSubmit={(ev) => void gonder(ev)} noValidate>
        <div className="alan">
          <label htmlFor={talimatId}>Talimat</label>
          <textarea
            id={talimatId}
            rows={3}
            maxLength={TALIMAT_EN_COK}
            value={talimat}
            aria-describedby={`${kimlik}-aciklama ${kimlik}-sayac`}
            onChange={(ev) => setTalimat(ev.target.value)}
            placeholder="ör. Yanlış parola üç kez girilince hesap kilitlensin, onu test et"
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
            {formBosMu(icerik) ? "Asistana gönder" : "Formu asistanla düzelt"}
          </IslemDugmesi>
        </div>
      </form>
      {baslat.hata && <AlanHatasi asistan={{ hata: baslat.hata, kaynak: baslat.hataNesnesi }}>{baslat.hata}</AlanHatasi>}

      <div role="status" aria-live="polite" className="yeni-case-asistan-durum" data-testid="case-asistani-durum">
        {suruyor && (
          <p className="kucuk">
            <span className="donen donen-kucuk" aria-hidden="true" /> Asistan taslağı hazırlıyor…
          </p>
        )}
        {hal.tur === "iptal" && <p className="soluk kucuk">Yoklama bırakıldı; bu talimatın sonucu forma uygulanmayacak.</p>}
        {bitti?.d.durum === "done" && bitti.uygulandi && <p className="kucuk">Asistanın taslağı forma uygulandı. Kaydetmeden önce gözden geçirin.</p>}
      </div>
      {suruyor && (
        <button type="button" className="dugme dugme-hayalet dugme-kucuk" onClick={() => setHal({ tur: "iptal", talimat: hal.talimat })}>
          Yoklamayı bırak
        </button>
      )}
      {hal.tur === "durdu" && (
        <HataKutusu
          hata={`Asistanın sonucu okunamadı (${YOKLAMA_HATA_SINIRI} deneme). Bağlantıyı kontrol edip yeniden deneyin.`}
          kaynak={hal.hata}
          yenile={() => {
            hataSayisi.current = 0;
            setHal({ tur: "suruyor", jobId: hal.jobId, talimat: hal.talimat });
          }}
        />
      )}

      {bitti && (
        <div ref={sonucRef} tabIndex={-1} className="yeni-case-asistan-sonuc" data-testid="case-asistani-sonuc">
          <p className="soluk kucuk">
            Talimat: <q>{bitti.talimat}</q>
          </p>
          {bitti.d.durum === "failed" ? (
            <AlanHatasi>{bitti.d.hata ?? "Asistan taslak hazırlayamadı."}</AlanHatasi>
          ) : (
            <YardimSonucu bitti={bitti} uygula={() => setHal({ ...bitti, uygulandi: true, atilanAc: uygula(bitti.d) })} yoksay={() => setHal({ tur: "bos" })} />
          )}
        </div>
      )}
      <p className="kucuk yeni-case-not">{ASISTAN_NOTU}</p>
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
  return (
    <>
      {d.aciklama && <p className="kucuk" data-testid="case-asistani-aciklama">{d.aciklama}</p>}
      {d.uyarilar.length > 0 && (
        <Uyari baslik="Asistanın taslağında düzeltilecekler">
          <ul>
            {d.uyarilar.map((u) => (
              <li key={u}>{u}</li>
            ))}
          </ul>
        </Uyari>
      )}
      {atilanAc.length > 0 && (
        <p className="kucuk uyari-metin">Gereksinimde olmayan kabul kriteri atfı forma alınmadı: {atilanAc.join(", ")}.</p>
      )}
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
