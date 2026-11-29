// Ekran denetimi senaryoları için ortak okuyucu: `sessionStorage["tp-mock-senaryo"]` (virgüllü liste).
// handlers.ts'teki `mockSenaryosu` aynı anahtarı okur; bu modül döngüsel içe aktarmayı önlemek için ayrıdır
// (guard.ts ve asistan.ts handlers.ts'e bağımlı değildir).
export const SENARYO_ANAHTARI = "tp-mock-senaryo";

export function senaryoVar(ad: string): boolean {
  try {
    return (sessionStorage.getItem(SENARYO_ANAHTARI) ?? "").split(",").map((x) => x.trim()).includes(ad);
  } catch {
    return false;
  }
}
