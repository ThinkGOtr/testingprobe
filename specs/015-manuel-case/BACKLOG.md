# 015 — Backlog (review turlarından kalan küçükler)

Engelleyici ve önemli bulgular kapatıldı. Aşağıdakiler PR'ı bekletmeyen küçükler ve açık kararlardır.

## Kapıda bekleyen (main öncesi)

- **Canlı eval: `case-manual`** — `rules/evaluations.yaml` kaydı `pending` (v2, 7 vaka). Anayasa X gereği
  main'e geçiş kapısı. Ücretli model çağrısı: kullanıcı onayıyla `make eval-live A='--bundle case-manual --update-status'`.
  `output: prompt` seçimi grammar ölçümü yapılmadan verildi; canlı turda ölçülmeli.
- **Canlı eval: asistan** — `rules/assistant/rotalar.json`, `eylem-rotalari.yaml`, `oneriler.yaml`,
  `hata-sozlugu.yaml` değişti; asistan `evaluated` kaydı `icerik_degisti`. Kullanıcı onayıyla
  `make eval-live A='--bundle assistant --via-flow --update-status'` (yeni vaka `eylem-case-ekle`).
- **Bilgi paketi** — yeni ONBOARDING §3.2 metni bir sonraki `make asistan-paket` / `make up` ile pakete girer.

## Ürün kararı bekleyen

- **Metamorfik türetmenin kanalı** — elle case'ten türetilen case kaynağın `kanal="manuel"` değerini alıyor:
  Jira'da "Test Uzmanı tarafından elle yazıldı" ve `tp-mod-manuel` görünür, yeniden üretimde korunur.
  Köken "ilişkiden türetildi" olmalı mı? (kart zaten `metamorfik` etiketiyle "İlişkiden türetildi" diyor.)
- **Düzeltmede katalog eşlemesi** — elle kayıt düz katalog değerini atfa çevirir; `decide(edit)` çevirmez
  (013 §3.3 kararı). Aynı değer iki yolda farklı saklanır.
- **Reddedilen case'in kapsam öğesi** — kayıtla eklenen öğe case sonradan reddedilse de üretim özetinde
  kalır ve matriste kapsanmamış görünür.
- **Sohbet asistanında "Elle case oluştur"** — `case-uret`'e (AI üretimi) gider; "yeni case / case ekle /
  elle case / test case ekle" forma gider.

## Küçükler

- Asistan için kullanıcı başı günlük maliyet tavanı yok (yalnız saatte 30 istek + kurulum günlük tavanı).
- Kayıtta kapsam/varsayım atıflarının kart taraması: mock bağlamsız, backend `baglam=True`.
- Mock ön koşul sırası backend'den farklı (derinleştirme denetimi durum/PO'dan sonra); `kapi_kapali` simüle edilmiyor.
- Dar ekranda asistan paneli üstte; sonuç sonrası odak forma gider, paneli görmek için geri kaydırma gerekir.
- `docs/CLAUDE-CODE-KANALI.md` yalnız `korunan_ide_taslak`'tan söz ediyor; `korunan_manuel_taslak` eklenmeli.
- `preserved_set` `ready` durumundaki case'leri korunan kümeye almıyor (015'e özgü değil).

## Ayrı iş (015 dışı)

- **`ai_call` kaydında gizli test verisi** — geçidin `call()` yolu `maskeli_girdi`/`cikti`'yi yalnız PII
  maskesinden geçiriyor; case_generation/deepening demo parolasını modele düz veriyor. Ayrı oturum önerildi.
