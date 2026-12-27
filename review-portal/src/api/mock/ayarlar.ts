// Ayarlar ekranının örnek verisi (AP-ÜRÜNLEŞTİRME G7): TP'ye özgü gruplar + "Projenin ortak
// ayarları" salt okunur kartı. Yazma core'daki gibi süzülür: ortak anahtar 403 `surface_home`.
import { ApiError } from "../http";
import type { AyarlarYaniti } from "../ayarlar";
import type { Kullanici } from "../types";
import type { Izin } from "../../lib/yetki";

type Rota = [string, RegExp, (m: RegExpMatchArray, q: URLSearchParams, govde: unknown) => unknown];

const HOME = "https://home.aiprobe.example/projects?pid=bayi";

function ilkDurum(): AyarlarYaniti {
  return {
    kaynak: "home",
    proje: { pid: "bayi", ad: "Bayi Portalı" },
    duzenlenebilir: true,
    yetkili: true,
    yeniden_giris_gerekli: false,
    gruplar: [
      {
        grup: "automation",
        etiket: "Otomasyon",
        alanlar: [
          { anahtar: "tp.ci.nightly_hour", etiket: "Gece koşusu saati", tur: "int", duzenlenebilir: true, deger: 2, yardim: "0–23 arası saat." },
          // B26: otomasyon ayarı etkili değerle (Otomasyon ekranı) salt okunur gelir.
          {
            anahtar: "tp.jira.trigger_enabled",
            etiket: "Jira durum tetiği",
            tur: "bool",
            duzenlenebilir: false,
            deger: false,
            kaynak: "otomasyon",
            yonetim_yolu: "/otomasyon",
            yardim: "Etkili değer Otomasyon ekranındaki ayardır; burada salt okunur gösterilir ve Otomasyon ekranından değiştirilir. AI Probe'daki aynı adlı kayıt Testing Probe tarafından kullanılmaz.",
          },
        ],
      },
      {
        grup: "assistant",
        etiket: "Asistan",
        alanlar: [
          { anahtar: "tp.assistant.model_mode", etiket: "Asistanda yapay zekâ modeli", tur: "enum", duzenlenebilir: true, deger: "off", secenekler: ["live", "off"] },
          { anahtar: "tp.assistant.suggestions", etiket: "Önerileri göster", tur: "bool", duzenlenebilir: true, deger: true },
        ],
      },
    ],
    ortak: [
      {
        bolum: "resources",
        etiket: "Jira projesi ve kod depoları",
        baglanti: `${HOME}&s=resources`,
        alanlar: [
          { anahtar: "project.jira.project_key", etiket: "Jira proje anahtarı", tur: "string", duzenlenebilir: false, deger: "BAYI" },
          {
            anahtar: "project.jira.po_account_ids",
            etiket: "PO onaycıları",
            tur: "list",
            duzenlenebilir: false,
            deger: ["712020:po-ornek", "712020:bilinmeyen"],
            kisiler: [
              { id: "712020:po-ornek", ad: "Ürün Sahibi Örnek" },
              { id: "712020:bilinmeyen", ad: null },
            ],
          },
        ],
      },
      {
        bolum: "environments",
        etiket: "Test ortamları",
        baglanti: `${HOME}&s=environments`,
        alanlar: [
          { anahtar: "project.env.urls.web", etiket: "Web adresi", tur: "url", duzenlenebilir: false, deger: "https://staging.bayi.example" },
          { anahtar: "project.env.db.password", etiket: "Salt okunur DB parolası", tur: "secret", duzenlenebilir: false, sir: true, sir_tanimli: true },
        ],
      },
    ],
    home_links: { resources: `${HOME}&s=resources`, environments: `${HOME}&s=environments` },
    bekleyen: ["JIRA_READ_TOKEN"],
    bakim: null,
  };
}

let durum = ilkDurum();

export function ayarlarMockSifirla(): void {
  durum = ilkDurum();
}

export function ayarlarRotalari(izinGerekli: (...izinler: [Izin, ...Izin[]]) => Kullanici): Rota[] {
  return [
    [
      "GET",
      /^\/settings$/,
      () => {
        izinGerekli("dashboard.read");
        return durum;
      },
    ],
    [
      "PUT",
      /^\/settings$/,
      (_m, _q, g) => {
        izinGerekli("settings.manage");
        const values = ((g ?? {}) as { values?: Record<string, unknown> }).values ?? {};
        const duzenlenebilir = new Map(durum.gruplar.flatMap((gr) => gr.alanlar).filter((a) => a.duzenlenebilir).map((a) => [a.anahtar, a]));
        const ortak = Object.keys(values).filter((k) => !duzenlenebilir.has(k));
        if (ortak.length) {
          throw new ApiError(403, "Bu ayar projenin ortak ayarıdır; yalnız AI Probe'da düzenlenir.", {
            kod: "surface_home",
            govde: { detail: "", kod: "surface_home", anahtarlar: ortak },
          });
        }
        for (const [k, v] of Object.entries(values)) {
          const a = duzenlenebilir.get(k);
          if (a) a.deger = v;
        }
        return { degisen: Object.keys(values), uyarilar: [], ayarlar: durum };
      },
    ],
  ];
}
