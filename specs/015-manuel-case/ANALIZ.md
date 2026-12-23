# 015 — Elle test case ekleme (asistan destekli)

Durum: kararlar verildi (2026-12-23), geliştirme başladı.

## 1. İhtiyaç

AI'ın ürettiği case setine Test Uzmanı kendi case'ini ekleyebilmeli. Eklerken asistandan destek
alabilmeli: derdini düz yazıyla anlatır, asistan formu doldurur.

## 2. Bugünkü durum

Case'in sisteme girdiği dört yol var, hiçbiri "kullanıcı boş formdan yazar" değil:

| Yol | Üreten | Uç |
|---|---|---|
| Case üretimi | AI | `POST /requirements/{id}/generate-cases` |
| Derinleştirme | AI | `POST /requirements/{id}/deepen` |
| IDE taslağı | Claude Code (MCP) | `submit_draft_cases` → `cases.service.submit_drafts` |
| Ek case türet | Deterministik | `POST /requirements/{id}/metamorphic-cases` |

- Kullanıcı mevcut case'i "düzelt" kararıyla değiştirebilir, yeni case açamaz.
- Xray entegrasyonu tek yönlüdür (`integrations/xray.py`, `import_tests`). Xray'de elle açılan
  testi Testing Probe görmez.
- Asistan eylem yapmaz (AI-ASISTAN-PLANI §2 S7): 13 aracının tamamı okuma aracıdır, eylem isteğine
  ekran bağlantısıyla cevap verir (`eylem_rotasi.py`, `rules/assistant/eylem-rotalari.yaml`).

Hazır altyapı:

- `TestCase.ai_generated`: metrikler yalnız `true` olanları sayar; elle case metrikleri bozmaz.
- `CaseKarti.tsx` `ai_generated=false` case için "Elle yazıldı (model çağrısı yok)" yazar.
- `schema.content_errors`: insan düzeltmesi için v3 şema + AC atıfı + tutarlılık denetimi.
- Yayın hattı kaynağa bakmaz: onaylı her case Xray'e Manual Test olarak gider.

## 3. Kararlar (kullanıcı, 2026-12-22)

| # | Karar |
|---|---|
| K1 | Tek yön: yalnız portaldan ekleme. Xray'den içeri alma kapsam dışı. |
| K2 | Elle case AI case'iyle aynı süreçten geçer: Test Uzmanı kabulü → Analist son onayı → yayın. |
| K3 | Yalnız Test Uzmanı (`tester`) ekleyebilir. |
| K4 | Formda asistan desteği: kullanıcı anlatır, asistan formu doldurur. |
| K5 | Asistan yüzeyi: A (forma gömülü yardım, ayrı model amacı). Asistana yazma aracı yok. |
| K6 | Gereksinim `done` iken de ek case açılabilir; onaylanınca ayrı yayınlanır. |
| K7 | Elle case en az bir kabul kriterine bağlanır (bugünkü v3 kuralı). |
| K8 | (Review turu, öneri olarak alındı) Elle case yeni kapsam öğesi tanımlayabilir; öğe güncel üretimin özetine `kaynak: "manuel"` ile eklenir. AI'ın kaçırdığı senaryo çoğu zaman kapsam listesinde yoktur. |
| K9 | Sohbet asistanından forma giden yol `/gereksinimler/:id/caseler/yeni` (013 `rota_gecerli` sorgulu rotayı reddeder); `?yeni=1` portal içi düğmede kalır. |
| K10 | Elle case'te `AI-generated` etiketi yoktur (içerikte ve Jira'da). |

## 4. Tasarım

### 4.1 Çekirdek: elle case

**Uç:** `POST /requirements/{id}/cases` — gövde `{icerik}` (v3 case), izin `case.create` (yeni
anahtar, yalnız `tester`).

Ön koşullar `submit_drafts` ile aynı: gereksinim PO onaylı ve onay güncel, ajan ürünü engeli yok,
süren üretim/derinleştirme yok (409).

Yazım:

- `content_errors(icerik, kabul_kriterleri, ozet=birleşik özet)`; ihlal → 422, alan bazlı hata.
- Güncel setteki bir case'le aynı içerik hash'i → 409.
- `draft`, `kanal="manuel"`, `ai_generated=False`, `ai_call_id=None`, `uretim_modu=None`.
  `uretim_no` güncel üretimin numarası, `sira_no` o üretimdeki sıradaki boş numara, kimlik
  `case_id(req, sira_no, uretim_no)` (metamorfik türetmeyle aynı kural).
- `case.generated` olayı, `case.manual_created` denetim kaydı (aktör, gereksinim, hash).
- Oracle kontrolü kuyruğa alınır (`oracle.check_requirement`, `neden="manuel"`).

Sonraki akış değişmez (K2). Yazan Test Uzmanı kendi case'ini "kabul" edebilir; son onay Analistte
olduğu için dört göz korunur.

**Dokunulan yerler:**

| Yer | Değişiklik |
|---|---|
| `auth/yetki.py` | `case.create` |
| `cases/api.py`, `cases/service.py` | uç + `create_manual` |
| `cases/service.py` `preserved_set`, `_supersede_previous` | yeniden üretimde `manuel` taslak korunur (IDE taslağı kuralının eşi) |
| `publish/service.py` `mode_of`, `MOD_ETIKETI` | `manuel` → Jira etiketi `tp-mod-manuel` |
| Migrasyon `0062` | `test_case.kanal` kısıtı varsa `manuel` eklenir |
| Kalite review / denetim imzası | set imzası değişir, review bayat olur (mevcut davranış) |

**Köken etiketi (düzeltme, 2026-12-23):** elle case `AI-generated` etiketi taşımaz. Kayıtta ve
düzeltmede (`edit`) `tags`'ten sessizce çıkarılır; şema denetimi elle case için bu zorunluluğu
uygulamaz (`content_errors(manuel=True)`; AI çıktısı için kural aynen kalır). Asistan taslağı model
şeması gereği etiketi taşıyabilir; forma dönmeden ayıklanır. İçeriğe yerine bir etiket eklenmez:
kaynak sunucunun atadığı `kanal="manuel"`'dir. Jira/Xray'de köken etiketi `AI-generated` yerine
`tp-mod-manuel` (yayının mod etiketiyle aynı ad; issue oluşturulurken basılır, çiftlenmez);
açıklamada "Test Uzmanı tarafından elle yazıldı". Demo reset taraması (`jira_seed`) iki etiketi de
arar.

**Portal:** Case inceleme ekranında (`/gereksinimler/:id/caseler`) "Yeni case" düğmesi, yalnız
`case.create` izniyle görünür. Form düzeltme formunun alanlarını kullanır: başlık, ön koşullar,
adımlar (eylem / veri / beklenen), kabul kriteri atıfları (gereksinimin AC listesinden seçim),
teknik, öncelik + gerekçe, test verisi, etiketler. Kayıttan sonra case listede "Elle yazıldı"
rozetiyle taslak olarak görünür.

### 4.2 Asistan desteği

İlke: **asistan formu doldurur, kaydı kullanıcı yapar.** Asistana yazma aracı verilmez; S7 ve 013
güvenlik modeli korunur. Kaydedilen her içerik kullanıcının gördüğü ve "Kaydet"e bastığı içeriktir,
aynı `content_errors` denetiminden geçer.

**Öneri (A): forma gömülü asistan, ayrı model amacı.**

- Formun yanında "Asistana anlat" alanı. Kullanıcı yazar ("yanlış parola üç kez girilince hesap
  kilitlensin, onu test et"), asistan tek bir v3 case taslağı döner, form dolar.
- Sonraki mesajlar formun o anki hâlini düzeltir ("adım 3'ü ikiye böl", "negatif hâlini yaz").
- Uç: `POST /requirements/{id}/case-draft-assist` → iş (202), sonuç yoklanır. Gövde
  `{talimat, mevcut_icerik?}`. Hiçbir şey kaydetmez.
- Model geçidinde yeni amaç `case_manual_assist`, prompt `rules/prompts/case-manual.md`, şema
  `case_generation` v3'ün tek case'li alt kümesi. Girdi: story + PO cevapları + mevcut set özeti
  (güvenilmeyen blok) + kullanıcı talimatı + formun hâli. Bütçe, maskeleme, replay, `ai_call`
  kaydı derinleştirmeyle aynı altyapıdan.
- Asistanın önerdiği içerik değiştirilmeden kaydedilse de case `ai_generated=False` kalır;
  `ai_call_id` yardım çağrısına bağlanır (iz sürülebilir, AI doğruluk metriğine girmez).
- Genel sohbet asistanına tek ekleme: `eylem-rotalari.yaml`'a `case-ekle` kaydı ("case ekle",
  "yeni case", "elle case", "manuel case", "test case ekle"; kökler bitişik → K9 rotası
  `/gereksinimler/:id/caseler/yeni`). Kayıt karar/yayın/üretim kayıtlarından sonra gelir; modelin
  kayıt ekranının yerine alt ekranı koyma (`alt_ekran_oncelikli`) yalnız bu kayıtta. Sohbette "şu
  test case'i ekle" diyen kullanıcı formun açık hâline yönlenir.

**Seçenek (B): genel sohbet asistanı formu doldurur.** Sohbet cevabına yapılandırılmış
`case_taslagi` alanı ve panelde "Forma aktar" düğmesi. Cevap şemasına, son işleme, çıktı güvenlik
süzgecine, eylem sınıflandırıcısına ve canlı eval setine dokunur; canlı eval'i geçmiş asistanı
yeniden doğrulamak gerekir. Kazancı: tek sohbet yüzeyi.

**Seçenek (C): asistan doğrudan kaydeder.** Asistana yazma aracı. S7'yi ve 013 rol politikasını
değiştirir; prompt enjeksiyonu yüzeyi açar. Önerilmez.

A önerilir: kullanıcıya aynı deneyimi verir, canlıdaki asistanın davranışına ve eval'ine dokunmaz,
çekirdekle paralel geliştirilebilir.

## 4.3 Sözleşme (şeritler arası)

**Elle case oluşturma** — `POST /requirements/{id}/cases`, izin `case.create` (yalnız `tester`).

```jsonc
// istek
{ "icerik": { /* v3 case; case_id istemciden gelmez, sunucu atar */ },
  "yardim_call_id": "uuid | null" }   // asistan yardımından geldiyse son yardımın ai_call kimliği
// 201: serialize_cases öğesi (GET /cases/{id} ile aynı biçim; kanal="manuel", ai_generated=false)
// 422: { "detail": ..., "hatalar": ["alan: mesaj", ...] }   content_errors çıktısı
// 409: gereksinim uygun değil / süren üretim / aynı içerikte case var
```

Gereksinim durumu `cases_ready` ya da `done` olmalı (K6), PO onayı güncel.

**Asistan yardımı** — izin `case.create`; hiçbir şey kaydetmez.

```jsonc
// POST /requirements/{id}/case-draft-assist  → 202
{ "talimat": "≤2000 karakter", "mevcut_icerik": { /* formun o anki hâli, isteğe bağlı */ } }
{ "job_id": "uuid", "durum": "started" }

// GET /requirements/{id}/case-draft-assist/{job_id}  (yalnız işi başlatan kullanıcı; değilse 404)
{ "durum": "running" | "done" | "failed",
  "taslak": { /* v3 case (case_id yok) */ } | null,
  "aciklama": "asistanın kısa notu (ne yaptı / neyi varsaydı)" | null,
  "uyarilar": ["content_errors çıktısı; taslak yine döner"],
  "ai_call_id": "uuid" | null,
  "hata": "kullanıcıya gösterilecek metin" | null }
```

Model amacı `case_manual_assist`, prompt paketi `rules/prompts/case-manual.md`, şema
`rules/schemas/case_manual_assist.schema.json` (`{case, aciklama}`; `case` v3 tek case).

### 4.4 Review turu sözleşme eki (2026-12-23)

- `GET /requirements/{id}/case-summary` yeni alan `kayit_ozeti`: elle kaydın ve asistan yardımının
  doğrulamada kullandığı özet (`AuditSummaries.of(guncel_uretim_no)`, `normalize_ozet` biçimi).
  Portal seçicileri ve istemci denetimi YALNIZ bunu kullanır (derinleştirme sonrası birleşik özet).
- `POST /requirements/{id}/cases` gövdesine isteğe bağlı `yeni_kapsam_ogeleri`: şemadaki
  `coverage_items` öğesi biçiminde liste (en çok 5). Kimlik özetteki mevcut kimliklerle çakışamaz
  (çakışırsa 422 `yeni_kapsam_ogeleri[i].id: …`); öğe kayıtla aynı işlemde güncel üretimin özetine
  `kaynak: "manuel"` ile eklenir, case `covers` ile atıf yapabilir.
- Asistan yardımı `taslak` yanında `yeni_kapsam_ogeleri` döndürebilir (aynı biçim); portal bunları
  forma "yeni kapsam öğesi" olarak taşır.
- Özetsiz üretimde (`kayit_ozeti` null) yeni kapsam öğesi yoktur: kayıt 422, yardım öğe döndürmez
  (uyarı kalır), portal "Yeni kapsam öğesi ekle"yi gizler ve asistan öğelerini forma almaz.
- `POST …/case-draft-assist` gövdesine isteğe bağlı `yeni_kapsam_ogeleri` (formda tanımlı, kaydedilmemiş
  öğeler; kayıtla aynı biçim ve denetim, hatada 422 `yardim_gecersiz` + `hatalar`). Öğeler modele form
  bloğunda gider, denetimde tanımlı sayılır; model aynı kimliği yeniden önerirse çiftlenmez (formdaki
  tanım kalır).
- Serileştirmede `yardim_ile: bool` (case `ai_call_id`'si bir `case_manual_assist` çağrısı mı); kart
  "Elle yazıldı · asistan yardımıyla" der.
- 409 kodları: gereksinim durumu/PO `cakisma`, süren üretim ya da derinleştirme `uretim_suruyor`,
  Jira PO etiketi `kapi_kapali`, ajan ürünü `ajan_urunu`, aynı içerik `ayni_icerik`. Asistan yardımı
  başlatma aynı ön koşulları uygular. 422 gövdesi iki uçta da `{detail, kod, hatalar: [...]}`.

## 5. İş şeritleri

| Şerit | İçerik | Bağımlılık |
|---|---|---|
| Ş1 | Backend çekirdek: izin, uç, servis, koruma kuralı, yayın modu, migrasyon, testler | — |
| Ş2 | Portal: "Yeni case" formu, rozet, mock işleyiciler, testler | Ş1 sözleşmesi |
| Ş3 | Asistan yardımı backend: amaç, prompt, şema, uç, iş, replay kaydı, testler | Ş1 şema |
| Ş4 | Portal: "Asistana anlat" alanı, form doldurma, yoklama | Ş2, Ş3 sözleşmesi |
| Ş5 | Ürün bilgi paketi, eylem rotası, rotalar.json, jira-sim uçtan uca | Ş1–Ş4 |

## 6. Açık noktalar

Yok (K5–K7 ile kapandı).
