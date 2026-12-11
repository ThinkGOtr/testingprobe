// Örnek veri: üst çubuk bildirim zili (`GET /notifications`, `POST /notifications/:id/read`).
// Core `features/bildirimler/api.py` (Home `/v1/inbox` vekili) yanıt biçimi; tek örnek bildirim.
import { ApiError } from "../http";
import type { Bildirim } from "../bildirimler";

type Rota = [string, RegExp, (m: RegExpMatchArray, q: URLSearchParams, govde: unknown) => unknown];

function ornekler(): Bildirim[] {
  return [
    {
      id: "0a1b2c3d4e5f60718293a4b5",
      template_key: "ap.protection.auto_scheduled",
      params: { channels: "Asistan" },
      deep_link: null,
      severity: "info",
      mandatory: false,
      created_at: Math.floor(Date.now() / 1000) - 3600,
      read_at: null,
      resolved_at: null,
    },
  ];
}

export function bildirimRotalari(girisGerekli: () => unknown): Rota[] {
  let ogeler: Bildirim[] | null = null;
  const liste = () => (ogeler ??= ornekler());
  return [
    [
      "GET",
      /^\/notifications$/,
      () => {
        girisGerekli();
        const l = liste();
        return { kullanilabilir: true, okunmamis: l.filter((o) => o.read_at == null).length, ogeler: l };
      },
    ],
    [
      "POST",
      /^\/notifications\/([^/]+)\/read$/,
      (m) => {
        girisGerekli();
        const o = liste().find((x) => x.id === decodeURIComponent(m[1]));
        if (!o) throw new ApiError(404, "Bildirim bulunamadı");
        o.read_at ??= Math.floor(Date.now() / 1000);
        return { ok: true };
      },
    ],
  ];
}
