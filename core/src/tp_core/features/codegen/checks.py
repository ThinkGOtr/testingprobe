"""Eşlemenin deterministik kontrolleri (TEKNIK-TASARIM §8.4 adım 3; Constitution IV, V, XI).

Ajanın `step_mapping` / `expects` çıktısı koda dönüşmeden önce:

1. Model `missing_methods` bildirdiyse durulur ("page object'te eksik metot" → mühendis).
2. Case'in her adımı eşlenmiş (ya da eksik metot olarak bildirilmiş) ve uygulamada doğrulanmış
   (`verified=true`) olmalı; case'te olmayan adım kimliği reddedilir. Eşleme case'in adım
   sırasını izlemeli (art arda tekrarlar tek adım sayılır): sırası bozuk, bir adımı başka adımdan
   sonra yeniden açan ya da aynı çağrıyı art arda yineleyen eşleme reddedilir; adım başına en çok
   `MAX_ADIM_CAGRI` çağrı.
3. Her `po.method` sembol tablosunda olmalı; adım eşlemeleri `kind=action`, doğrulamalar
   `kind=expect` metot kullanır (assertion adım eşlemesinin içine gizlenemez); argüman sayısı ve
   türleri imzaya uymalı (`string` ↔ metin, `number` ↔ sayı, `boolean` ↔ mantıksal).
4. En az bir doğrulama olmalı (doğrulamasız test hiçbir şey yakalamaz).
5. Her doğrulama argümanı onaylı case'in beklenen metninde (`steps[].expected`,
   `expected_result`) **literal** geçmeli (normalize edilerek: `1.250,00 TL` ≡ `1250`); adım
   argümanları case metninin herhangi bir yerinde (başlık, ön koşul, eylem, veri, beklenen,
   v3 `test_data[].value` ve `teardown[]`; B26b) geçmeli. Kaynaksız değer → insan ("kaynağı
   olmayan beklenen değer"). Doğrulamanın metin (string) değeri ayrıca case'teki yazımla
   **aynen** geçmeli (`150 TL` ≠ `150,00 TL`): doğrulama metotları birebir metin karşılaştırır;
   biçim farkı aksi halde sahte "defect adayı" üretir.

Bileşik metot (B14/B24): ardışık FARKLI adımların aynı çağrıya (aynı `po.method` + argümanlar)
eşlenmesi meşrudur (ör. S2 kullanıcı adı, S3 parola, S4 Giriş yap → `LoginPage.login(u, p)`); her
adım ayrıca `verified` olmalıdır. Şablon böyle bir koşuyu tek çağrı olarak basar
(`render.adim_gruplari`). Aynı adım içinde aynı çağrının art arda yinelenmesi ise reddedilir.
B32: şablon böyle bir koşuyu birleştiremiyorsa (bölünen adım bilinçli tekrar değil: kendi
verisiyle argümanı yinelemiyor, eylemi önceki adımla aynı değil) kod üretilmeden açık bir bulgu
çıkar (`_bilesik_tekrar_bulgulari`: "LoginPage.login aynı argümanlarla ardışık 3 adımda tekrar
çağrılıyor"); aksi halde test bileşik metodu (girişi) her adımda yeniden çağırır ve koşu hatası
yanlışlıkla "Locator / eşleme hatası" diye sınıflanır.

Eksik metot (B14): `missing_methods[].suggested_signature` modelin önerdiği metot imzasıdır
(sembol tablosunun dilinde); bulguda `onerilen_imza` olarak taşınır, portal "Page object'e metot
ekle" bağlantısının yanında gösterir. Kod üretimine girmez (yalnız öneri metni).

Doğrulamasız eşleme (B13): `expects` boş ve `missing_methods` boşsa engel (4. kural); mesaj
modelin beklenen sonucu eksik metot olarak bildirmesi gerektiğini söyler.

Çözülmemiş test verisi atfı (B26b): denetim çözülmüş case (`testveri.case_coz`) üzerinde koşar;
argümanda `{veri:…}` atfı kalmışsa ajan gerçek değeri değil atıf metnini yazmış demektir (şablon
atfı literal basardı). Bu durum ayrı ve açık bir `unsourced_value` bulgusudur.

Biri tutmazsa kod üretilmez; neden Türkçe ve adım kimliğiyle insana gösterilir.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tp_core.features.codegen.normalize import find_exact_source, find_source

# B26b: `{veri:<anahtar>}` atfı (`testveri.atif.ATIF_RE` ile aynı biçim; saf modül bağımlılığı yok).
_ATIF_RE = re.compile(r"\{veri:[a-z0-9_]+(?:\.[a-z0-9_]+){0,5}\}")
# `\A…\Z` + `fullmatch`: `$` sondaki `\n`'i geçirirdi (GÜV-D1).
IDENT_RE = re.compile(r"\A[A-Za-z_$][A-Za-z0-9_$]*\Z")
# Engel türleri: öncelik sırasıyla (ilk görülen tür script'in engel_turu olur).
ONCELIK = ("missing_method", "unknown_method", "unverified_step", "unsourced_value")
MAX_ADIM_CAGRI = 6  # tek case adımına eşlenebilecek en çok page object çağrısı


@dataclass(frozen=True)
class Bulgu:
    tur: str
    mesaj: str
    step_id: str | None = None
    # B14: `missing_method` bulgusunda modelin önerdiği metot imzası (yoksa None).
    onerilen_imza: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"tur": self.tur, "mesaj": self.mesaj, "step_id": self.step_id}
        if self.onerilen_imza:
            out["onerilen_imza"] = self.onerilen_imza
        return out


@dataclass
class Sonuc:
    bulgular: list[Bulgu] = field(default_factory=list)
    # expects sırasıyla: her doğrulamanın değerlerinin kaynak metni (portal "kaynak_metin").
    kaynaklar: list[str | None] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.bulgular

    @property
    def engel_turu(self) -> str | None:
        turler = {b.tur for b in self.bulgular}
        return next((t for t in ONCELIK if t in turler), None)

    def ozet(self) -> str:
        return "; ".join(b.mesaj for b in self.bulgular[:10]) + (
            f" (+{len(self.bulgular) - 10})" if len(self.bulgular) > 10 else ""
        )


class SymbolTable:
    """toolchain-worker `/symbols` çıktısı üstünde arama."""

    def __init__(self, table: Mapping[str, Any]) -> None:
        self.raw = dict(table)
        self.sha: str | None = table.get("sha")
        self._methods: dict[tuple[str, str], Mapping[str, Any]] = {}
        self.classes: dict[str, Mapping[str, Any]] = {}
        for po in table.get("page_objects") or []:
            cls = po.get("class")
            if not isinstance(cls, str):
                continue
            self.classes[cls] = po
            for m in po.get("methods") or []:
                if isinstance(m.get("name"), str):
                    self._methods[(cls, m["name"])] = m

    def method(self, po: str, name: str) -> Mapping[str, Any] | None:
        return self._methods.get((po, name))

    def locators(self) -> dict[str, Mapping[str, Any]]:
        """Tüm sınıfların locator anahtarları (`login.submit` → {testId, prefix, within, …})."""
        out: dict[str, Mapping[str, Any]] = {}
        for po in self.classes.values():
            for k, v in (po.get("locators") or {}).items():
                if isinstance(k, str) and isinstance(v, Mapping):
                    out.setdefault(k, v)
        return out

    def for_prompt(self) -> list[dict[str, Any]]:
        """Modele giden sade tablo: sınıf, metot imzaları, locator niyetleri (yol/satır yok)."""
        out = []
        for cls, po in sorted(self.classes.items()):
            out.append(
                {
                    "class": cls,
                    "doc": po.get("doc"),
                    "methods": [
                        {
                            "name": m.get("name"),
                            "kind": m.get("kind"),
                            "params": [
                                {"name": p.get("name"), "type": p.get("type")}
                                for p in m.get("params") or []
                            ],
                            "returns": m.get("returns"),
                            "doc": m.get("doc"),
                        }
                        for m in po.get("methods") or []
                    ],
                    "locators": {
                        k: {
                            kk: v.get(kk)
                            for kk in ("testId", "role", "name", "intent", "within")
                            if v.get(kk) is not None
                        }
                        for k, v in sorted((po.get("locators") or {}).items())
                    },
                }
            )
        return out


def fixture_name(po_class: str) -> str:
    """Page object sınıfının e2e fikstür adı (`CartPage` → `cartPage`)."""
    return po_class[:1].lower() + po_class[1:]


INT_MIN, INT_MAX = -(2**31), 2**31 - 1
LONG_MIN, LONG_MAX = -(2**63), 2**63 - 1


def _tamsayi(deger: Any) -> bool:
    return isinstance(deger, int) and not isinstance(deger, bool)


def _tur_uyar(tip: str, deger: Any) -> bool | None:
    """True/False: tür uyumu; None: desteklenmeyen parametre türü.

    TypeScript (`string`/`number`/`boolean`) ve Java (009 §2.8: `String`/`int`/`long`/`double`/
    `boolean`) türleri. Java literal uyumu `java-araclar guard` ile aynıdır: `int` yalnız 32 bit
    tamsayı, `long` 64 bit tamsayı, `double` sonlu sayı (tamsayı genişletilir); kesirli değer `int`/
    `long`'a, sayı `String`'e geçmez.
    """
    t = (tip or "").strip()
    if t in ("string", "String"):
        return isinstance(deger, str)
    if t == "number":
        return isinstance(deger, int | float) and not isinstance(deger, bool)
    if t == "boolean":
        return isinstance(deger, bool)
    if t == "int":
        return _tamsayi(deger) and INT_MIN <= deger <= INT_MAX
    if t == "long":
        return _tamsayi(deger) and LONG_MIN <= deger <= LONG_MAX
    if t == "double":
        if _tamsayi(deger):
            return LONG_MIN <= deger <= LONG_MAX
        return isinstance(deger, float) and math.isfinite(deger)
    return None


def _imza(
    table: SymbolTable,
    po: str,
    method: str,
    args: Sequence[Any],
    kind: str,
    yer: str,
    sid: str | None,
) -> list[Bulgu]:
    if not (IDENT_RE.fullmatch(po or "") and IDENT_RE.fullmatch(method or "")):
        return [Bulgu("unknown_method", f"{yer}: geçersiz ad {po}.{method}", sid)]
    m = table.method(po, method)
    if m is None:
        return [
            Bulgu(
                "unknown_method",
                f"{yer}: {po}.{method} page object kütüphanesinde yok (eksik metot)",
                sid,
            )
        ]
    out: list[Bulgu] = []
    if m.get("kind") != kind:
        beklenen = "eylem (action)" if kind == "action" else "doğrulama (expect*)"
        out.append(
            Bulgu("unknown_method", f"{yer}: {po}.{method} bir {beklenen} metodu değil", sid)
        )
    params = list(m.get("params") or [])
    zorunlu = sum(1 for p in params if not p.get("optional") and "default" not in p)
    if not (zorunlu <= len(args) <= len(params)):
        out.append(
            Bulgu(
                "unknown_method",
                f"{yer}: {po}.{method} {zorunlu}"
                + (f"–{len(params)}" if len(params) != zorunlu else "")
                + f" argüman bekler, {len(args)} verildi",
                sid,
            )
        )
        return out
    for p, a in zip(params, args, strict=False):
        uyum = _tur_uyar(str(p.get("type")), a)
        if uyum is None:
            out.append(
                Bulgu(
                    "unknown_method",
                    f"{yer}: {po}.{method}({p.get('name')}) parametre türü desteklenmiyor: "
                    f"{p.get('type')}",
                    sid,
                )
            )
        elif not uyum:
            out.append(
                Bulgu(
                    "unknown_method",
                    f"{yer}: {po}.{method}({p.get('name')}: {p.get('type')}) için tür uyumsuz "
                    f"değer: {a!r}",
                    sid,
                )
            )
    return out


ONERILEN_IMZA_TAVANI = 300
# Kontrol, satır ayırıcı, sıfır genişlik, yön ve görünmez biçim karakterleri (BOM, word joiner,
# Moğolca ünlü ayırıcı dahil).
_IMZA_KONTROL = re.compile(
    r"[\x00-\x1f\x7f\u180e\u2028\u2029\u200b-\u200f\u202a-\u202e\u2060-\u2064"
    r"\u2066-\u2069\ufeff]"
)


def onerilen_imza(deger: Any) -> str | None:
    """Modelin önerdiği metot imzası: tek satır, kontrol/yön karakterleri silinmiş, en çok
    `ONERILEN_IMZA_TAVANI` karakter; boşsa None. Yalnız gösterim metnidir (koda girmez)."""
    if not isinstance(deger, str):
        return None
    metin = " ".join(_IMZA_KONTROL.sub(" ", deger).split())
    return metin[:ONERILEN_IMZA_TAVANI] or None


def case_texts(case: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """(beklenen metinleri, tüm case metinleri)."""
    steps = [s for s in case.get("steps") or [] if isinstance(s, Mapping)]
    beklenen = [str(s.get("expected") or "") for s in steps]
    beklenen.append(str(case.get("expected_result") or ""))
    tum = [str(case.get("title") or ""), *(str(p) for p in case.get("preconditions") or [])]
    for s in steps:
        tum += [str(s.get("action") or ""), str(s.get("data") or ""), str(s.get("expected") or "")]
    tum.append(str(case.get("expected_result") or ""))
    # B26b: v3 case girdiyi adımda değil adlandırılmış test verisinde taşıyabilir (adım veriye
    # adıyla atıf yapar; parola `test_data[].value`'da). Onaylı case metnidir: girdi kaynağı
    # sayılır (beklenen değer kaynağı değil). Temizlik adımları da onaylı metindir.
    tum += [
        str(v.get("value") or "") for v in case.get("test_data") or [] if isinstance(v, Mapping)
    ]
    tum += [str(t) for t in case.get("teardown") or [] if isinstance(t, str)]
    return [t for t in beklenen if t], [t for t in tum if t]


def _sira_bulgulari(eslemeler: Sequence[Mapping[str, Any]], adimlar: Sequence[str]) -> list[Bulgu]:
    """Eşleme onaylı case'in adım sırasını izlemeli; adım tekrar açılamaz, çağrı tekrarlanamaz.

    Şablon çağrıları eşleme sırasıyla basar ve adım kimliği değiştikçe yeni adım grubu açar:
    sırası bozuk, araya başka adım giren ya da aynı çağrıyı iki kez yapan eşleme onaylı case'ten
    farklı bir test üretir. Böyle bir testin assertion hatası "defect adayı" değil modelin eşleme
    hatasıdır; bu yüzden kod üretilmeden insana gider.
    """
    out: list[Bulgu] = []
    sira = {sid: i for i, sid in enumerate(adimlar)}
    gruplar: list[str] = []
    onceki: tuple[Any, ...] | None = None
    adim_cagri: dict[str, int] = {}
    for m in eslemeler:
        sid = str(m.get("step_id"))
        cagri = (sid, str(m.get("po")), str(m.get("method")), repr(list(m.get("args") or [])))
        if cagri == onceki:
            out.append(
                Bulgu(
                    "unverified_step",
                    f"{sid}: {cagri[1]}.{cagri[2]} aynı argümanlarla art arda iki kez eşlenmiş "
                    "(onaylı case'te tek eylem)",
                    sid,
                )
            )
        onceki = cagri
        adim_cagri[sid] = adim_cagri.get(sid, 0) + 1
        if not gruplar or gruplar[-1] != sid:
            gruplar.append(sid)
    for sid, n in adim_cagri.items():
        if n > MAX_ADIM_CAGRI:
            out.append(
                Bulgu(
                    "unverified_step",
                    f"{sid}: tek adıma {n} çağrı eşlenmiş (en çok {MAX_ADIM_CAGRI})",
                    sid,
                )
            )
    gorulen: set[str] = set()
    for sid in gruplar:
        if sid in gorulen:
            out.append(
                Bulgu(
                    "unverified_step",
                    f"{sid}: adım başka bir adımdan sonra yeniden eşlenmiş (araya giren adım)",
                    sid,
                )
            )
        gorulen.add(sid)
    bilinen = [sid for sid in dict.fromkeys(gruplar) if sid in sira]
    if bilinen != sorted(bilinen, key=sira.__getitem__):
        out.append(
            Bulgu(
                "unverified_step",
                "eşleme sırası onaylı case'in adım sırasına uymuyor ("
                + " → ".join(bilinen)
                + "; beklenen "
                + " → ".join(sorted(bilinen, key=sira.__getitem__))
                + ")",
            )
        )
    return out


def _bilesik_tekrar_bulgulari(
    eslemeler: Sequence[Mapping[str, Any]], case: Mapping[str, Any]
) -> list[Bulgu]:
    """B32: ardışık farklı adımlara eşlenmiş aynı bileşik çağrı (aynı `po.method` + argümanlar)
    şablonda tek çağrıya inemiyorsa bulgu. Bilinçli tekrar (adım kendi verisiyle argümanı
    yineliyor ya da eylemi önceki adımla aynı) bulgu değildir."""
    from tp_core.features.codegen import render

    adimlar = {str(s.get("id")): s for s in case.get("steps") or [] if isinstance(s, Mapping)}
    td = [v for v in case.get("test_data") or [] if isinstance(v, Mapping)]

    def anahtar(m: Mapping[str, Any]) -> tuple[str, str, str]:
        return (str(m.get("po")), str(m.get("method")), repr(list(m.get("args") or [])))

    kosular: list[list[Mapping[str, Any]]] = []
    for m in eslemeler:
        k = kosular[-1] if kosular else None
        if (
            k
            and m.get("args")
            and anahtar(k[-1]) == anahtar(m)
            and str(m.get("step_id")) not in {str(x.get("step_id")) for x in k}
        ):
            k.append(m)
        else:
            kosular.append([m])
    out: list[Bulgu] = []
    for kosu in kosular:
        if len(kosu) < 2:
            continue
        gruplar = render.adim_gruplari(kosu, adimlar, (), lambda m: m, td)
        if len(gruplar) < 2:
            continue
        args = list(kosu[0].get("args") or [])
        bolunen = False
        for onceki, g in itertools.pairwise(gruplar):
            adim = adimlar.get(g["sidler"][0])
            onceki_eylemler = {render._eylem_norm(adimlar.get(x)) for x in onceki["sidler"]}
            bilincli = (
                render._veri_var_mi(adim) and bool(render._katki(adim, args, td))
            ) or render._eylem_norm(adim) in onceki_eylemler
            bolunen = bolunen or not bilincli
        if not bolunen:
            continue
        sidler = [str(m.get("step_id")) for m in kosu]
        po, method = str(kosu[0].get("po")), str(kosu[0].get("method"))
        out.append(
            Bulgu(
                "unverified_step",
                f"{render._aralik(sidler)}: {po}.{method} aynı argümanlarla ardışık "
                f"{len(sidler)} adımda tekrar çağrılıyor; bileşik metot tek çağrıda "
                "birleştirilemedi (adımlar argümanların kaynağını göstermiyor), test eylemi "
                f"{len(gruplar)} kez yapardı. Adımları case'te birleştirin ya da adım verisine "
                "değeri / test verisi adını yazın",
                sidler[0],
            )
        )
    return out


def check_mapping(
    output: Mapping[str, Any],
    case: Mapping[str, Any],
    table: SymbolTable,
    *,
    fixtures: set[str] | None = None,
    fixture_kaynagi: str = "tests/fixtures.ts",
) -> Sonuc:
    sonuc = Sonuc()
    b = sonuc.bulgular
    adimlar = [str(s.get("id")) for s in case.get("steps") or [] if isinstance(s, Mapping)]
    eslemeler = [m for m in output.get("step_mapping") or [] if isinstance(m, Mapping)]
    expects = [e for e in output.get("expects") or [] if isinstance(e, Mapping)]
    eksikler = [e for e in output.get("missing_methods") or [] if isinstance(e, Mapping)]

    for e in eksikler:
        b.append(
            Bulgu(
                "missing_method",
                f"{e.get('step_id')}: page object'te eksik metot — {e.get('reason')}",
                str(e.get("step_id")),
                onerilen_imza=onerilen_imza(e.get("suggested_signature")),
            )
        )
    eksik_adim = {str(e.get("step_id")) for e in eksikler}
    eslenen = {str(m.get("step_id")) for m in eslemeler}
    for sid in adimlar:
        if sid not in eslenen and sid not in eksik_adim:
            b.append(Bulgu("unverified_step", f"{sid}: adım eşlenmedi", sid))
    for sid in sorted((eslenen | eksik_adim) - set(adimlar)):
        b.append(Bulgu("unverified_step", f"{sid}: case'te böyle bir adım yok", sid))
    b.extend(_sira_bulgulari(eslemeler, adimlar))
    b.extend(_bilesik_tekrar_bulgulari(eslemeler, case))

    _beklenen_metin, tum_metin = case_texts(case)
    kullanilan: set[str] = set()
    for m in eslemeler:
        sid = str(m.get("step_id"))
        po, method, args = str(m.get("po")), str(m.get("method")), list(m.get("args") or [])
        if sid in eksik_adim:
            continue  # zaten "eksik metot" olarak insana gidiyor
        if not m.get("verified"):
            b.append(
                Bulgu(
                    "unverified_step",
                    f"{sid}: adım uygulamada doğrulanmadı (verified=false); eşleme kabul edilmez",
                    sid,
                )
            )
        b.extend(_imza(table, po, method, args, "action", sid, sid))
        kullanilan.add(po)
        for a in args:
            atiflar = _ATIF_RE.findall(a) if isinstance(a, str) else []
            if atiflar:
                b.append(
                    Bulgu(
                        "unsourced_value",
                        f"{sid}: {po}.{method} girdisi çözülmemiş test verisi atfı içeriyor "
                        f"({', '.join(dict.fromkeys(atiflar))}); ajan gerçek değeri değil atıf "
                        "metnini yazmış, eşleme kabul edilmez",
                        sid,
                    )
                )
            elif find_source(a, tum_metin) is None:
                b.append(
                    Bulgu(
                        "unsourced_value",
                        f"{sid}: {po}.{method} girdisi {a!r} onaylı case metninde yok",
                        sid,
                    )
                )

    if not expects and not eksikler:
        b.append(
            Bulgu(
                "unsourced_value",
                "doğrulama (expect) yok: test hiçbir sonucu denetlemez; beklenen sonuç bir "
                "expect metoduyla doğrulanmalı ya da uygun metot yoksa eksik metot "
                "(missing_methods) olarak bildirilmeli",
            )
        )
    for i, e in enumerate(expects, start=1):
        po, method, args = str(e.get("po")), str(e.get("method")), list(e.get("args") or [])
        yer = f"Doğrulama {i}"
        b.extend(_imza(table, po, method, args, "expect", yer, None))
        kullanilan.add(po)
        kaynak: str | None = None
        for a in args:
            k = find_source(a, _beklenen_metin)
            if k is None:
                b.append(
                    Bulgu(
                        "unsourced_value",
                        f"{yer}: {po}.{method} beklenen değeri {a!r} onaylı case'in beklenen "
                        "sonuç metninde yok (kaynağı olmayan beklenen değer)",
                    )
                )
            elif find_exact_source(a, _beklenen_metin) is None:
                b.append(
                    Bulgu(
                        "unsourced_value",
                        f"{yer}: {po}.{method} beklenen değeri {a!r} case'teki yazımla aynı "
                        f"değil (case: {k[:120]!r}); doğrulama birebir metin karşılaştırır, "
                        "değer case'teki biçimiyle yazılmalı",
                    )
                )
            kaynak = kaynak or k
        sonuc.kaynaklar.append(kaynak)

    if fixtures is not None:
        for po in sorted(kullanilan):
            # Erişimci adı dile göre: ts/java/kotlin lowerCamel (`cartPage`), C# sınıf adının
            # kendisi (`CartPage`; 014 Ş2). İkisinden biri yeterli.
            if (
                table.classes.get(po) is not None
                and fixture_name(po) not in fixtures
                and po not in fixtures
            ):
                b.append(
                    Bulgu(
                        "unknown_method",
                        f"{po} için e2e fikstürü ({fixture_name(po)}) {fixture_kaynagi} içinde yok",
                    )
                )
    return sonuc


_FIXTURE_RE = re.compile(r"^\s{2}([A-Za-z_$][A-Za-z0-9_$]*)\s*:", re.MULTILINE)


def fixtures_in(source: str) -> set[str]:
    """`tests/fixtures.ts` `interface Fixtures { … }` alan adları (sözdizimsel; çalıştırılmaz)."""
    m = re.search(r"interface\s+Fixtures\s*\{(?P<govde>[^}]*)\}", source)
    if m is None:
        return set()
    return set(_FIXTURE_RE.findall(m.group("govde")))
