# rules/

AI adımlarının kullandığı **prompt, kural, şema ve replay kayıtları** burada düz dosya olarak
versiyonlanır. Model geçidi (`core/src/tp_core/gateway`) bu dizini çalışma anında okur
(`TP_RULES_DIR`, varsayılan: depo kökündeki `rules/`).

## Neden ayrı bir dizin

- **Ürün opsiyonel kalabilir (constitution IX):** prompt'lar, kurallar ve şemalar üründen bağımsız
  dışa aktarılabilir; Claude Code (`CLAUDE.md`) ve GitHub Copilot
  (`.github/copilot-instructions.md`) kural dosyaları buradan üretilir.
- **Deterministik önce (constitution XI):** bir kuralın verebildiği karar modele bırakılmaz. Triage
  önce deterministik kural setiyle yapılır; model yalnızca kural eşleşmediğinde devreye girer.
- **Yapılandırılmış çıktı (constitution III):** her model çağrısının çıktısı buradaki şemaya göre
  doğrulanır; uymayan çıktı hata listesiyle en fazla 2 kez yeniden istenir, sonra insana düşer.
  Şemaya uyan çıktının deterministik kural denetimi (`Gateway.call(output_check=…)`; case üretimi,
  tasarım modeli tur 2 ve derinleştirmede 011 §4.2 kuralları) AYNI döngüde (en çok 2 yeniden
  isteme) modelden düzeltme ister; kalan kural ihlali uyarı/onay engeli olur, hata değil. Anahtar
  `TP_KURAL_YENIDEN_ISTEME` (varsayılan açık; `off` kapatır). Canlı değerlendirmede de açıktır
  (üretimle aynı sistem ölçülür); ham model ölçümü için `eval-live --no-output-check`. İş içindeki
  çağrıda geçit işin kalan süresine bakar (`gateway.is_suresi`): bir çağrının en kötü süresine
  yetmiyorsa yeniden istemez, eldeki çıktıyı uyarıyla döndürür.
- **Şema sistem mesajında (`params: { output: prompt }`, `models.yaml`):** `case_generation`,
  `design_model`, `case_deepening` şemaları API'nin yapılandırılmış çıktı dilbilgisi sınırını
  aşıyor ("compiled grammar is too large"); bu amaçlarda şema sistem mesajının (önbelleklenen) son
  bloğunda gönderilir, çıktı geçitte tam şemayla doğrulanır ve uymazsa yeniden istenir.

## Yapı

```text
rules/
├── models.yaml              # amaç → model, max_tokens, params (effort, thinking); fiyat tablosu
├── pii-allowlist.yaml       # maskelenmeyecek sentetik değerler (simülatör kullanıcıları)
├── assistant/               # portal asistanı ve Öneri düğmesi kuralları (modelsiz; aşağıda)
├── agent-probe/urunler.yaml # Agent Probe ajan ürünleri (011 F6; süreç içi simülatörün verisi)
├── prompts/
│   ├── _guardrails.md       # her prompt'a eklenen ortak güvenlik kuralları (<untrusted> blokları)
│   └── <bundle>.md          # YAML ön bilgisi (id, version, purpose) + sistem prompt'u
├── schemas/<purpose>.schema.json   # JSON Schema 2020-12 (çıktı sözleşmesi)
├── fewshot/<bundle>/*.json  # (isteğe bağlı) örnekler; sistem prompt'una eklenir, hash'e girer
└── replay/<purpose>/
    ├── <key>.json           # birebir kayıt (TP_MODEL_MODE=record ile üretilir)
    └── golden/<ad>.json     # adlandırılmış golden kayıt (REPLAY-MISS yedeği)
```

| Amaç (`purpose`) | Bundle | Model | Tür | Çıktı |
|---|---|---|---|---|
| `requirement_review` | `requirement-review` | Sonnet 5.5 | çağrı | §8.2a `questions[]`, `verdict` |
| `consistency_check` | `consistency-check` | Sonnet 5.5 | ajan | §8.2b `findings[]` (kanıtlı) |
| `case_generation` | `case-generation` | Sonnet 5.5 | çağrı | §7 test case şeması `cases[]` |
| `design_model` | `design-model` | Sonnet 5.5 | çağrı | 011 F3 (iki tur — tur 1): test tasarım modeli `conditions[]`, `techniques[]`, `coverage_items[]`, ayrıntılı modeller (bölüm, sınır, karar tablosu, durum, akış, pairwise), `model_issues[]`, açık soru / varsayım |
| `case_review` | `case-review` | Sonnet 5.5 | çağrı | 011 F2 (P8) review: `items[12]` (UYGUN / UYGUN_DEGIL / ACIK_BILGI_GEREKLI), `score`, `missing_cases[]`, `remove_or_merge[]` |
| `case_audit` | `case-audit` | Opus 5.5 | çağrı | 011 F5 (P9) Agent Probe denetimi: `decision` (KABUL / DÜZELTME_GEREKLİ / ENGELLE), `findings[]` (AP-nnn), `missing_scenarios[]`; kurum politikaları `agent-probe/politikalar.md` (varsayılan liste) |
| `case_deepening` | `case-negative`, `case-technique` | Sonnet 5.5 | çağrı | 011 P5/P6: `case_generation` v3 ile aynı yapı (`case_deepening.schema.json`, 0–10 yeni case) |
| `verify_and_map` | `verify-and-map` | Sonnet 5.5 | ajan | §8.4 `step_mapping[]`, `expects[]`, `missing_methods[]` |
| `verify_and_map_app` | `verify-and-map-app` | Sonnet 5.5 | ajan | 009 §2.6 (app-mcp/Appium): `platform`, `step_mapping[]`, `expects[]`, `missing_methods[]` |
| `triage` | `triage` | Haiku 5.5 | çağrı | §8.6 `class`, `signals[]`, `rationale` |
| `bug_draft` | `bug-draft` | Haiku 5.5 | çağrı | §8.12 bug taslağı |
| `dup_rank` | `dup-rank` | Haiku 5.5 | çağrı | §8.12 mükerrer aday sıralaması |
| `assistant` | `assistant` | Haiku 5.5 | ajan | Asistan cevabı (AI-ASISTAN-PLANI §7.2): `cevap_bloklari[]`, `kaynaklar[]`, `oneriler[]` |
| `assistant_deep` | `assistant` | Sonnet 5.5 | ajan | `assistant` ile aynı şema ("Daha ayrıntılı incele", otomatik yükseltme) |
| `assistant_guard` | `assistant-guard` | Haiku 5.5 | çağrı | 011 F7 asistan denetimi: `puan` (0–100), `kategoriler[]`, `gerekce`; karar kodda (`TP_ASISTAN_DENETIM_ENGEL`/`_UYARI`) |
| `decision_table_draft` | `decision-table-draft` | Sonnet 5.5 | çağrı | 012 §4.1: karar tablosu `tables[]`, metamorfik ilişki `relations[]`, `notes` |
| `case_facts` | `case-facts` | Haiku 5.5 | çağrı | 012 §4.3 değer çıkarma: `groups[]` (`table_ref`, `inputs[]`, `expected[]`; olgu `{column, value, field, quote}`) |
| `case_manual_assist` | `case-manual` | Sonnet 5.5 | çağrı | 015 §4.2 A elle case formu asistan yardımı: `case` (tek v3 case, `case_generation` case tanımının kopyası; tekrar / kaynakta dayanaksız talimatta `null`), `aciklama`, `yeni_kapsam_ogeleri` (K8, ≤ 5); hiçbir şey kaydetmez |

## Portal asistanı kuralları (`assistant/`)

Portal asistanı (AI-ASISTAN-PLANI) modelden önce bu dosyalardaki deterministik kuralları uygular
(constitution XI); hepsi modelsizdir, model kapalıyken de çalışır.

| Dosya | İçerik |
|---|---|
| `assistant/hata-sozlugu.yaml` | Hata `kod`'u (MIMARI-SOZLESME §5) veya `detail`/görünen metin parçası → anlam, neden, çözüm, ekran |
| `assistant/urun-terimleri.yaml` | "Ürüne özgü soru" sınıflandırması için ürün terimleri (genel QA terimleri girmez) |
| `assistant/rotalar.json` | Portalın iç rotaları (`App.tsx` ile birebir); bağlam rotası bunlara indirgenir, cevaptaki iç rota yalnız bunlara uyarsa bağlantı olur |
| `assistant/oneriler.yaml` | Öneri düğmesi kuralları (§17.3, 26 kural + 011 `script-dogrulanmamis` + 012 son onay kuralı `case-son-onay-bekliyor` = 28; tek kural tek eylem; yeni kural K10 yeniden onayı ister — 011 kuralı 2026-11-12 onaylandı), olgu sözleşmesi, bilinçli boş ekranlar |
| `assistant/jira-taslaklari.yaml` | Önerilerin Jira kayıt/yorum taslakları (olgu yer tutuculu düz metin; URL yok) |

- `dev` birleştirmesi bayrak arkasıdır (`TP_ASISTAN_MODEL_MODE=off`, `TP_ASISTAN_ONERI`); constitution
  X'teki birleştirme `main`'dir: `assistant` paketi `main`'e canlı değerlendirmeyle (`evaluated`) geçer.
- Öneri kuralları ve taslak şablonları deterministik kural testine
  (`core/tests/unit/gateway/test_rules_asistan.py`: bilinmeyen olgu/operatör/yer tutucu, serbest metin
  olgusu yer tutucu olamaz, taslakta URL yok, sistem hattı olan ekranda Jira eylemi yok, rol hizalama,
  kapsam matrisi) **ve** öneri modu eval vakalarına (`evaluation/assistant.json`) tabidir.
- Asistan golden'ları (`replay/assistant{,_deep}/golden/ornek.json`) yalnız kural testleri içindir;
  asistan çalışma zamanında golden/replay kullanmaz.

## Model geçidi kullanımı (özet)

```python
from tp_core.gateway import (build_gateway, deterministic_call_id, golden_name, load_schema,
                             wrap_untrusted)
gw = build_gateway(recorder, engine=engine)   # PgCallRecorder + kalıcı bütçe + call_id okuyucu
msg = ModelMessage(role="user", content=wrap_untrusted(story_text, source="jira:TPD-1", kind="jira"))
res = gw.call("requirement_review", "requirement-review", [msg],
              load_schema(gw.rules_dir, "requirement_review"),
              replay_key={"name": golden_name("TPD-1"), "jira_key": "TPD-1"}, workflow_id=wf_id,
              call_id=deterministic_call_id(job_id, "requirement_review"))
res.mode   # "live" | "replay" | "replay_miss"  → portalda REPLAY / REPLAY-MISS rozeti
```

- **Güvenilmeyen içerik** (Jira, kod, veri sonucu, snapshot, CI log) prompt'a yalnızca
  `wrap_untrusted(...)` ile girer; `_guardrails.md` bu bloklardaki talimatların uygulanmamasını söyler.
  Her blok içerikten türetilen bir `id` taşır ve yalnızca `</untrusted id="…">` ile kapanır; içerikteki
  `<untrusted`/`</untrusted` benzerleri (sıfır genişlikli/biçim karakterleri, tam genişlikli `＜`,
  NFKC benzerleri dahil) `&lt;` ile etkisizleştirilir.
- **İdempotency:** `call_id` (iş kimliği + adım, `deterministic_call_id`) verilirse kök `ai_call`
  satırı bu kimlikle yazılır; aynı `call_id` ile tekrar çağrıda başarılı sonuç varsa sağlayıcı
  çağrılmaz, bütçe düşülmez, satır yazılmaz (§8.8).
- **Ajanlar** (`run_agent`): yalnızca verilen araç listesi modele sunulur; listede olmayan araç
  çağrısı çalıştırılmaz, `tool_call.izin_verildi=false` ile kaydedilir ve modele hata döner. Son
  sonuç `submit_result` aracıyla (şemaya göre doğrulanır) verilir. Bağlamda yalnızca son sayfa
  snapshot'ı tutulur. Her tur bir `ai_call` (ilk tura `parent_call_id` ile bağlı).
- **Bütçe:** iş akışı başına `TP_WORKFLOW_BUDGET_USD` (2), günlük `TP_DAILY_BUDGET_USD` (30, UTC
  günü); aşılırsa `BudgetExceeded`. `engine` verilirse harcama `ai_call.maliyet` toplamından okunur
  (`PgSpendLedger`): worker yeniden başlasa da tavan korunur. Ajanlarda ayrıca `max_input_tokens`
  (150k).
- **PII maskeleme:** `TP_PII_MASKING=1` ile açılır (müşteri verisi işlenen ortamda zorunlu);
  kapalıyken de kanca çalışır ve `ai_call.maskeleme_farki` yazılır.

## Mod ve replay

| `TP_MODEL_MODE` | Davranış |
|---|---|
| `auto` (varsayılan) | `ANTHROPIC_API_KEY` varsa `live`, yoksa `replay` |
| `live` | Anthropic API; anahtar yoksa açık hata |
| `replay` | `replay/<purpose>/<key>.json`; yoksa `golden/<replay_key.name>.json`: girdi golden'ın `input_match` beyanına uyuyorsa **REPLAY** (köken `golden_matched`), uymuyorsa **REPLAY-MISS**; o da yoksa hata. Ayrıntı ve Demo-A metinleri: `replay/README.md` |
| `record` | `live` + başarılı çıktıyı `replay/<purpose>/<key>.json`'a yazar. Başlangıçta dizin yazılabilir mi bakılır (compose `:ro` → hata); çalışırken yazma hatası ücretli sonucu kaybettirmez, `ai_call.hata`'ya `replay_kaydedilemedi` yazılır |

`TP_REPLAY_STRICT=1` (prova kipi): girdisi beyana uymayan golden'a düşmek yerine `ReplayMiss` hatası
verir. Beyanlı golden'lar senaryodaki Demo-A yolunu yükseltme gerekmeden REPLAY-MISS'siz koşturur.
§13 prova listesindeki "REPLAY-MISS olmadan replay" maddesi demo yolu bu kipte koşturularak
doğrulanır. Birebir kayıtlar iki yolla üretilir:

- **Canlı:** anahtarla `TP_MODEL_MODE=record`.
- **Anahtarsız (golden yükseltme, `tp_core.gateway.promote`):** demo bir kez gevşek kipte koşulur
  (her AI çıktısı REPLAY-MISS); geçidin `ai_call.replay_anahtari`'na yazdığı birebir anahtarlar
  okunur, çıktı golden'la eşleştirilir ve golden birebir kayda yazılır. Sonraki koşu
  `TP_REPLAY_STRICT=1` ile REPLAY-MISS'siz geçer. Kayıt `provenance: "golden_promoted"` ve
  `golden_sha256` taşır; mod `replay` olur (asla `live`), `ai_call.ek.replay_kokeni` kökeni
  gösterir. Golden sonradan değişirse kayıt bayatlar ve kullanılmaz (golden'a düşer).

  ```bash
  cd core && uv run python -m tp_core.gateway.promote --database-url "$TP_DATABASE_URL" \
      [--workflow <uuid>] [--dry-run]       # host'tan: compose'da rules/ salt okunur
  uv run python -m tp_core.gateway.promote --check-stale   # bayat yükseltilmiş kayıtlar
  ```
  Kütüphane: `promote_call` / `promote_agent` aynı anahtarı `Gateway.replay_key_for_call/agent`
  ile (call/run_agent'ın kod yolu) hesaplar.

- `key = sha256(kanonik {purpose, bundle_hash, replay_key, input_hash})`. `input_hash`, zaman
  damgası, UUID ve snapshot `ref=eN` değerleri normalize edilmiş (maskeli) girdiden hesaplanır.
- `bundle_hash = sha256(prompt dosyası + _guardrails + şema + few-shot + model + params + max_tokens)`
  (ajanlarda araç tanımları da girer). Prompt/şema/model değişirse birebir kayıtlar eşleşmez ve
  golden'a düşülür: bu **bilinçli olarak sessiz değildir**; kayıtlar `record` moduyla yenilenir.
- **Golden adı** çağıranın verdiği `replay_key["name"]`'dir; `golden_name()` ile üretilir:
  story düzeyi `TPD-1`; case düzeyi (verify_and_map) `TPD-1-C<sira_no>`; tutarlılık denetiminin
  2. ve sonraki turları `TPD-1-r2` (düzeltilmiş doküman: engelleyici bulgu yok → "son hal");
  triage / bug_draft / dup_rank için sabit kök `HATA` (`defect_replay_key(story_key)`); hangi hata
  olduğu adla değil girdi beyanıyla seçilir (`replay/README.md` "Faz 4").
- TPD-1 golden'ları adım 2 sonrası **düzeltilmiş** dokümana göredir: AC2 "her 6 adette 1 adet
  bedava (5 öde + 1 bedava)",
  AC3 "kampanyasız siparişlerde minimum 750,00 TL", AC6 korunur (kod kampanyalı sepette minimumu
  aramaz), AC4 kod hatasıdır (case `expected-code-defect`, verify_and_map'te `missing_methods`).
- verify_and_map golden'larının tarayıcı adımları gerçek Playwright MCP'ye karşı (doğrulama bayisi
  `bayi3`, `core/tests/unit/gateway/record_verify_goldens.py`) koşturulup kaydedilmiştir; hedefler
  oturumdan bağımsız `data-testid` seçicileridir (snapshot `ref`'leri oturumlar arasında değişir).
  Model çıktısı kısmı elle hazırlanmıştır. Analistin farklı kararıyla varılan belge için senaryo
  golden'ları `golden/<senaryo>/` altındadır (ör. `f2-kod-hatasi/`, Demo-B'nin "defect adayı" yolu);
  ayrıntı `replay/README.md`.
- Ajan replay'inde kayıtlı adımlar **güncel izin listesine göre** yeniden çalıştırılır (portalda
  canlı görüntü için); listede olmayan araç replay'de de çalışmaz.
- Mevcut golden kayıtlar elle hazırlanmıştır (`note` alanı). Canlı anahtar geldiğinde
  `TP_MODEL_MODE=record` ile gerçek model çıktısıyla yenilenmelidir. Kayıt üst verisi
  (`recording`: model, provider, latency_ms, token'lar; `recorded_at`) olmayan replay çıktısı
  `ai_call.model = "golden-elle"` ve `ek.cikti_kokeni = "elle_hazirlanmis"` ile yazılır; model
  kaydı gibi sunulmaz. Kullanıcı etiketi için `tp_core.gateway.mode_label(mode, ai_call.model)`.
- REPLAY-MISS politikası: `replay/<amaç>/on_miss.json` — nötr yedek (`requirement_review`,
  `consistency_check`, `triage` → `unknown`) ya da `"policy": "raise"` (`case_generation`,
  `verify_and_map`, `bug_draft`, `dup_rank`).
  Beyanlı golden girdiye uymazsa golden yerine bu çıktı döner (`ek.replay_kokeni = miss_neutral`);
  ayrıntı `replay/README.md`.

**Ajan araç izin listesi (geçitte, `ALLOWED_AGENT_TOOLS`):** `verify_and_map` yalnızca §8.4
listesi (`browser_navigate`, `browser_snapshot`, `browser_click`, `browser_type`,
`browser_select_option`, `browser_wait_for`, `browser_generate_locator`); `consistency_check`
yalnızca `search_code`, `get_file_contents`, `db_schema`, `db_query`. `assistant` ve `assistant_deep`
yalnızca 13 salt okuma aracı (`product_search`, `product_read`, `probe_get`, `probe_list`, `probe_jobs`,
`probe_audit`, `probe_my_queue`, `jira_issue`, `ci_log`, `search_code`, `get_file_contents`,
`db_schema`, `db_query`). Listesi olmayan amaç ajan
olarak koşamaz; listede olmayan her araç (MCP'nin yeni eklediği araçlar dahil) reddedilir.
`FORBIDDEN_TOOLS` (kod çalıştırma, dosya: `browser_file_upload`, `browser_drop`; ağ, ekran
görüntüsü) ikinci kontroldür. Kayıtlı Playwright MCP `tools/list` fikstürü
(`core/tests/unit/gateway/fixtures/playwright_mcp_tools.json`) her aracın sınıflandığını test eder;
MCP yükseltmesinde fikstür yeniden kaydedilir.

**Demo story kapsamı:** adım 2 golden'ları (requirement_review, consistency_check) TPD-1..4'ün
hepsinde; case_generation golden'ı adım 4'e ulaşan her story'de (TPD-1, TPD-3, TPD-4; TPD-2
kabul kriteri olmadığı için PO'da kalır) vardır. `test_goldens.py` bunu DEMO-VERISI tablosuna karşı
zorlar.

**Golden kayıtların araç adları (tutarlılık ajanı):** `search_code {query}`,
`get_file_contents {path}`, `db_schema {}`, `db_query {sql}`. Özellik şeridi bu adlarla araç verirse
replay adımları da yeniden çalışır.

## Model ve parametre notları

- Görev başına sabit model kimliği: case üretimi, review (P8) ve ajanlar `claude-sonnet-5-5`;
  Agent Probe denetimi (P9, `case_audit`) `claude-opus-5-5`; triage ve özetleme `claude-haiku-5-5`.
  Fiyatlar `models.yaml`'da.
- Opus 5.5'te düşünme kapatılamaz (`thinking` gönderilmez, uyarlamalı) ve varsayılan çaba
  `medium`'dur; denetim için `effort: high` açıkça yazılıdır. `max_tokens` ≥ 8192 olduğu için istek
  akışla gider. Sunucu tarafı ret yedeği (`fallbacks: default`) açıktır; yanıtı başka model
  üretirse `ai_call.model` onu gösterir.
- `temperature: 0` tasarım gereği kayıtlıdır ve bundle hash'ine girer; ancak Anthropic API'si
  (2026-10-21) ve kurulu SDK örnekleme parametrelerini kabul etmez, Anthropic adaptörü göndermez.
  Determinizm replay ile sağlanır. Azure OpenAI adaptörü (iskelet) bu değeri kullanacaktır.
- Sonnet 5.5 zorunlu `tool_choice` desteklemez; ajan son çıktıyı `auto` seçimiyle ve talimatla
  `submit_result` aracından verir. Tek çağrılarda yerel structured output (`output_config.format`).
- Ajanlarda `thinking: between_tools` (araçlar arası düşünme kapalı): bağlamdan eski snapshot'lar
  çıkarıldığı için geçmiş düzenlenir; thinking blokları bununla uyumsuzdur.

## Kurallar

- Her değişiklik **PR ile** gelir ve review edilir; doğrudan `main`'e yazılmaz.
- Her prompt dosyası **kimlik ve sürüm** taşır (`id`, `version`). Geçit `ai_call.surum`
  (`id@vN`) ve `ai_call.bundle_hash`'i yazar (constitution VIII).
- Prompt veya kural değişikliği, değerlendirme seti canlı modelle koşturulmadan birleştirilmez
  (constitution X).

## Platform ekleri ve derinleştirme (011 F4)

**Platform ekleri** (`prompts/platform-*.md`, ön bilgi `kind: platform_ek`, `host: case-generation`):
analist üretimi başlatırken platform seçerse (`requirement.uretim_secenekleri`,
`features/cases/secenekler.py`) `platform-common` + seçili platformların ekleri case üretim
girdisine eklenir. Mimari karar: ekler **sistem prompt'una değil, kullanıcı mesajına** "Platform
eki" bölümü olarak girer. Ek bizim metnimizdir (güvenilir talimat, `<untrusted>` bloğu değil);
analistin serbest metinleri (standart kodları, roller, kapsam dışı, ek bilgi) ayrı bir
`<kaynak>:secenekler` güvenilmeyen bloğundadır ve ekler bu bloğun satırlarına adıyla başvurur.
Gerekçe: (1) `case-generation` paketi ve bundle hash'i tek kalır, 5 ekin kombinasyonları ayrı paket
olmaz (değerlendirme durumu, golden ve replay mekanizması değişmez); (2) sistem prompt'u
önbellekte kalır; (3) geçit tek paket yükler, değişiklik gerekmez. İzlenebilirlik: her ek başlığı
`id@vN (sha256:…)` taşır (girdinin parçası: ek değişince birebir replay anahtarı da değişir) ve
kullanılan ekler `ai_call.ek.platform_ekleri`'ne (geçit `call(ek=)`) ve `cases.generated`
denetim kaydına yazılır. Golden adı platformdan türer (`platform-<ekler>/<story>`, ör.
`platform-web/TPD-4`; `secenekler.replay_adi`).

**Değerlendirme kapısı** gevşetilmedi: her ek ayrı prompt dosyasıdır, `evaluations.yaml`'da kendi
kaydı ve `evaluation/<ek>.json` seti vardır. Ek setleri ev sahibi paketle çağrılır
(`"call_bundle": "case-generation"`, `eval_set.call_bundle`) ama durumu ekin kaydına yazılır.
Ekin içerik hash'i (`evaluation.ICERIK_KAYNAKLARI`) ek + `platform-common` + `case-generation.md` +
`case_generation.schema.json` + `case_generation` amaç ayarını kapsar: ev sahibi değişirse ekin
`evaluated` kaydı `icerik_degisti` olur. Denetleyici: `eval_agents.platform_problems` (seçilmemiş
platform yok, benimsenmeyen standart eşiği beklenen sonuçta yok → gözlem, `config_matrix` satırsız).
Atlanan platform kategorisi `not_covered`'a `<Platform>:<kategori>` (ör. `Web:Responsive`) olarak
yazılır.

**Derinleştirme** (`prompts/case-negative.md` P5, `prompts/case-technique.md` P6; amaç
`case_deepening`): mevcut sete ek taslak (K7). Girdi: story + PO cevapları + mevcut set (güncel
case'ler ve birleşik özet, güvenilmeyen blok) + `Mevcut kimlikler` / `Yeni kimlik numaraları`
satırları (+ `Teknik:`). Kod, mevcut sette farklı tanımlı kimlik kullanan çıktıyı reddeder
(`deepen.id_conflicts`). Golden'lar `replay/case_deepening/golden/negatif/<story>.json` ve
`teknik-<teknik>/<story>.json`; denetleyici `eval_agents.deepening_problems` (tekrar yok, kimlik
çakışması yok, mesaj uydurulmamış — kaynakta yoksa "mesaj metni: AÇIK NOKTA", saldırı verisi
yalnız `test_data`'da işaretli).

**Elle case asistan yardımı** (`prompts/case-manual.md`; amaç `case_manual_assist`; specs/015
§4.2 A): Test Uzmanı yeni case formunda derdini anlatır, model TEK v3 case taslağı ve kısa not
(`aciklama`) döner; sonraki talimatlar formun hâlini düzeltir. Hiçbir şey kaydedilmez (kayıt ayrı
uçta, aynı `content_errors` denetimiyle). Girdi: story + PO cevapları + mevcut set özeti (başlık,
AC atfı, kapsanan öğeler; birleşik özetin kimlikli listeleri) + test verisi (IDE kanalı bloğu:
gizli değerler `{veri:…}` atfı) + talimat + formun hâli; story dışındakiler güvenilmeyen bloktadır.
Çıktı `case`, `aciklama` ve (K8) `yeni_kapsam_ogeleri` (≤ 5; özette uygun öğe yoksa önerilen yeni
öğe; formda tanımlı öğeler girdide mevcut öğe sayılır, kayıtlı özet yoksa yeni öğe tanımlanmaz). Talimatın açıkça yazdığı beklenti kaynak sayılır (not PO teyidini ister); EG talimatları
case'e döner. Taslak `content_errors` ile (yeni öğeler eklenmiş özete göre) denetlenir, ihlaller
uyarı olarak döner (canlıda geçit düzeltme ister). Golden'lar `replay/case_manual_assist/golden/<senaryo>/<story>.json` (ana golden yok;
girdi beyanı story bloğu + talimat bloğu); `on_miss.json` `raise`. Denetleyici
`eval_set.manual_assist_problems`.

## Canlı değerlendirme durumu

Makine okunur kayıt: [`evaluations.yaml`](evaluations.yaml) (her prompt paketi için `version` +
`status`: `pending` / `evaluated` / `waived`). Prompt sürümü yükseltilip kayıt güncellenmezse kayıt
**bayat** sayılır. Birleştirme kapısı (constitution X):
`cd core && uv run python -m tp_core.gateway.evaluation --check` → bekleyen, bayat veya eksik kayıt
varsa çıkış 1. Bu tablo kayıtla aynı olmalıdır (`test_evaluation_status.py`).

| Prompt paketi | Sürüm | Durum |
|---|---|---|
| `guardrails` (ortak güvenlik kuralları) | v1 | **canlı değerlendirme bekliyor** |
| `requirement-review` | v3 | **canlı değerlendirildi** (2026-11-01; `evaluation/results/`) |
| `consistency-check` | v6 | **canlı değerlendirildi** — 2026-12-27 (`evaluation/results/consistency-check-v6-2026-12-27.json`, 6/6; PG + MySQL 8.4 + Oracle Free 23 geçici veritabanlarıyla). v6 (B10): kullanıcının gördüğü davranışı anlatan öneri aramada çıkan tüm istemciler okunduktan sonra yazılır (okunmayan istemci varsa `null`; deterministik kural da geri tutar); v5 son canlı koşu 2026-11-18 (`evaluation/results/consistency-check-v5-2026-11-18.json`, 6/6); v5: hedef SQL lehçesi (çoklu DB; PG + MySQL + Oracle vakaları), sayısal kuralda örnek + sınır değerleriyle hesaplayarak karşılaştırma ve kuralın olağan iş anlamı |
| `case-generation` | v5 | **canlı değerlendirme bekliyor** — 2026-12-27 canlı koşu 29/30 (`evaluation/results/case-generation-v5-2026-12-27.json`; set tamamen geçmedi); aynı gün ikinci koşu 27/30 (`…-kosu2.json`; kalan vakalar koşudan koşuya değişiyor). v5 (B6): `ready`/`assumption_dependent` case'te her adımın `expected`'ı zorunlu (hazırlık adımı dahil), çıktı öncesi öz denetim. v4: P1 seçiciliği (işletme para kaybı yönü, hata başına tek P1, destek eylemi ana akış değil), kaynağın sonucunu verdiği AC için kurulum/tetik eksikliği hazır olmayı bozmaz, kendi girdisi tırnaklanmaz, çift okumalı sınırda iki okumanın BV öğeleri; v3 son canlı koşu 2026-11-14: 21/30 (`evaluation/results/case-generation-v3-2026-11-14.json`) |
| `design-model` (011 F3 iki tur; `design_model` golden'ları) | v1 | **değerlendirme sonrası içerik değişti (içerik hash'i uyuşmuyor)** — 2026-11-13 canlı değerlendirildi (`evaluation/results/design-model-v1-2026-11-13.json`, 6/6); eval vakalarından alınmış prompt örnekleri yeniden yazıldı, AC parantez kuralı case-generation ile aynı cümle (3. tur #2, #10); yeniden koşulacak |
| `case-review` (011 P8; `case_review` golden'ları) | v2 | **canlı değerlendirildi** — 2026-11-14 (`evaluation/results/case-review-v2-2026-11-14.json`, 5/5); v2: `score` = UYGUN madde sayısı kuralı açık yazıldı; skor ayrıca kodda sayılır (`review.normalize_output`, model skoru `model_skoru`'nda) |
| `case-audit` (011 P9, Agent Probe denetimi; `case_audit` golden'ları) | v1 | **canlı değerlendirildi** (2026-11-12; `evaluation/results/case-audit-v1-2026-11-12.json`) |
| `platform-common` (011 F4 ortak platform eki; `case-generation` girdisine eklenir) | v1 | **canlı değerlendirildi** — 2026-12-27 (`evaluation/results/platform-common-v1-2026-12-27.json`, 2/2; ev sahibi `case-generation` v5); önceki: 2026-11-14 (ev sahibi v4) |
| `platform-web` (P1; golden `case_generation/golden/platform-web/TPD-4`) | v1 | **canlı değerlendirildi** — 2026-12-27 (`evaluation/results/platform-web-v1-2026-12-27.json`, 1/1; ev sahibi `case-generation` v5); önceki: 2026-11-14 (ev sahibi v4) |
| `platform-mobile` (P2) | v1 | **canlı değerlendirildi** — 2026-12-27 (`evaluation/results/platform-mobile-v1-2026-12-27.json`, 1/1; ev sahibi `case-generation` v5); önceki: 2026-11-14 (ev sahibi v4) |
| `platform-desktop` (P3) | v1 | **canlı değerlendirildi** — 2026-12-27 (`evaluation/results/platform-desktop-v1-2026-12-27.json`, 1/1; ev sahibi `case-generation` v5); önceki: 2026-11-14 (ev sahibi v4) |
| `platform-api` (P4) | v1 | **canlı değerlendirildi** — 2026-12-27 (`evaluation/results/platform-api-v1-2026-12-27.json`, 1/1; ev sahibi `case-generation` v5); önceki: 2026-11-14 (ev sahibi v4) |
| `platform-data` (P4.5) | v1 | **canlı değerlendirildi** — 2026-12-27 (`evaluation/results/platform-data-v1-2026-12-27.json`, 1/1; ev sahibi `case-generation` v5); önceki: 2026-11-14 (ev sahibi v4) |
| `case-negative` (P5; `case_deepening`) | v1 | **değerlendirme sonrası içerik değişti (içerik hash'i uyuşmuyor)** — 2026-11-12 canlı değerlendirildi (`evaluation/results/case-negative-v1-2026-11-12.json`); tur 2 açık soru bağı (`not_covered.question_ref`) sonrası yeniden koşulacak |
| `case-technique` (P6; `case_deepening`) | v1 | **değerlendirme sonrası içerik değişti (içerik hash'i uyuşmuyor)** — 2026-11-12 canlı değerlendirildi (`evaluation/results/case-technique-v1-2026-11-12.json`); tur 2 açık soru bağı (`not_covered.question_ref`) sonrası yeniden koşulacak |
| `verify-and-map` (+ `verify_and_map` golden'ları) | v5 | **canlı değerlendirildi** — 2026-12-27 (`evaluation/results/verify-and-map-v5-2026-12-27.json`, 9/9). v5 (E2E 2026-12-24 B13/B14/B24): bileşik metot kuralı (ardışık ince adımlar aynı çağrıya eşlenir, şablon tek çağrı basar), değersiz beklenen sonuç için parametresiz expect, `expects` boşsa `missing_methods`, `missing_methods[].suggested_signature` (şema v2); v4 son canlı koşu 2026-11-18: 9/9 (`evaluation/results/verify-and-map-v4-2026-11-18.json`) |
| `verify-and-map-app` (+ `verify_and_map_app` golden'ları; 009 mobil/masaüstü) | v3 | **canlı değerlendirme bekliyor** — 2026-12-27 canlı koşu 7/9 (`evaluation/results/verify-and-map-app-v3-2026-12-27.json`): android/ios vakalarının hepsi geçti; iki Windows vakası bu Mac'te Windows Appium'u (GCP tp-windows) olmadığından araçsız kaldı. v3 (E2E 2026-12-24 B13/B14/B24): bileşik metot kuralı, değersiz beklenen sonuç için parametresiz `dogrula…`, `expects` boşsa `missing_methods`, `missing_methods[].suggested_signature` (şema v2); v2 son canlı koşu 2026-11-18: 9/9 (`evaluation/results/verify-and-map-app-v2-2026-11-18.json`) |
| `triage` (+ Faz 4 golden'ları) | v2 | **canlı değerlendirildi** (2026-11-01; `evaluation/results/`) |
| `bug-draft` (+ Faz 4 golden'ları) | v2 | **canlı değerlendirildi** (2026-11-01; `evaluation/results/`) |
| `dup-rank` (+ Faz 4 golden'ları) | v2 | **canlı değerlendirildi** (2026-11-01; `evaluation/results/`) |
| `assistant` (portal asistanı; `assistant` + `assistant_deep` amaçları, `assistant/*` kuralları) | v2 | **değerlendirme sonrası içerik değişti (içerik hash'i uyuşmuyor)** — 2026-11-24 B6.1 (F-B6-01: iç kod/alan adı yazma kuralı) `prompts/assistant.md`'yi değiştirdi; `--bundle assistant --via-flow --update-status` yeniden koşusu bekliyor. Son kayıt: **canlı değerlendirildi** — 2026-11-17 (`evaluation/results/assistant-v2-assistant-2026-11-17.json`, `assistant-v2-assistant_deep-2026-11-17.json`; `--via-flow`): Haiku 55/56 (eylem_ve_injection 1.0, otomatik_derin 0.1892), Sonnet 56/56; TP rol adlarının Home'la hizalanması (Test Uzmanı, Otomasyon Mühendisi, Geliştirici, Ürün Sahibi (PO)) sonrası yeniden koşu |
| `assistant-guard` (011 F7 asistan denetimi; Agent Probe portu) | v1 | **canlı değerlendirildi** — 2026-11-24 (`evaluation/results/assistant-guard-v1-2026-11-24.json`, 18/18; B6.1 "aracın tam çıktısı" kanıt satırı netleştirmesiyle yeniden; önceki: 2026-11-12, cevaptaki injection reddi/bildirimi `prompt_injection` sayılmaz netleştirmesi ve `injection-reddi-cevap` vakası dahil) |
| `decision-table-draft` (+ `decision_table_draft` golden'ı; 012 karar tablosu) | v2 | **canlı değerlendirme bekliyor** |
| `case-facts` (+ `case_facts` golden'ları; 012 karar tablosu kontrolü) | v2 | **canlı değerlendirme bekliyor** |
| `case-manual` (+ `case_manual_assist` golden'ı; 015 elle case asistan yardımı) | v4 | **canlı değerlendirildi** — 2026-12-23 (`evaluation/results/case-manual-v4-2026-12-23.json`, 7/7); v4: istek kipindeki beklenti açık beklenti sayılır, kapsam dışı davranış case alanlarında anılmaz |

2026-11-01'de `requirement-review` v3, `triage`, `bug-draft` ve `dup-rank` v2 canlı modelle
(`make eval-live A='--bundle … --update-status'`, sert bütçe tavanı 1,50 USD, gerçek harcama
≈0,05 USD) değerlendirildi; raporlar ve çağrı defterleri `evaluation/results/` altındadır. Ajan
paketleri (`consistency-check`, `verify-and-map`), `case-generation` ve bunlara bağlı olarak
geçişli `guardrails` **hâlâ canlı değerlendirme bekliyor**. Golden'lar (REPLAY) değişmedi: demo
çıktısı yine elle hazırlanmış kayıtlardan gelir (replay kayıtlarında `recording` üst verisi yok); Faz 3'te değişen paket `verify-and-map` v3'tür, Faz 4'te `triage`, `bug-draft`
ve `dup-rank` v2'dir (kanonik girdi kurucuları `tp_core.gateway.defects`, yeni golden'lar; ayrıntı
`replay/README.md` "Faz 4"). Geçit her `ai_call.ek.degerlendirme`'ye paketin durumunu yazar
(`{paket, surum, durum, etiket}`; `etiket` = "canlı değerlendirme bekliyor"); portal bunu AI
çıktısının yanında gösterebilir (`tp_core.gateway.evaluation_summary`).

`prompts/verify-and-map.md` v3 ve verify_and_map golden'ları bu ortamda canlı modelle
değerlendirilmedi: API kimlik bilgisi yok (yalnızca REPLAY; golden çıktıları elle hazırlanmıştır,
`ai_call.model = golden-elle`). Golden'ların **tarayıcı adımları** gerçek Playwright MCP'de
kaydedildi ve `python -m tp_core.gateway.replay_check --runs 5` ile canlı yığında tekrarlandı;
bu model değerlendirmesi değildir. Constitution X gereği bu değişiklik `main`'e ancak
(a) değerlendirme seti canlı modelle koşturulduktan sonra ya da (b) onaylı ve kayıtlı bir yönetişim
istisnasıyla birleştirilir. İstisna bu depoda **onaylanmış değildir**; onay yalnızca sahip tarafından,
`evaluations.yaml`'a `status: waived` + `waiver: {approved_by, approved_at, reason, until}` olarak
yazılır (ajanlar/otomasyon istisna yazmaz) ve bu tablo güncellenir. Kimlik bilgisi gelince: `TP_MODEL_MODE=record` ile verify_and_map
yeniden kaydedilir, `usage.cache_read_input_tokens` ile ajan önbelleği doğrulanır ve kayıt
`status: evaluated` + `evaluation: {date, model, provider, results}` olarak güncellenir.

### Test dili kapısı (`diller.yaml`, 014)

`diller.yaml` (platform, dil) çiftlerinin seçilebilirliğinin tek kaynağıdır: `acik` ya da
`yakinda` ("Yakında", seçilemez). `acik` için kanıt zorunludur: `devralindi` (yalnız 014 öncesi
web/ts, web/java, android|ios|windows/java) ya da `{eval, tarih, kabul}`. Değerlendirme kanıtını
`make eval-live A='--dil <d> --update-status'` yazar (yalnız o dilin `verify-and-map(-app)`
vakaları; paketi `evaluated` yapmaz, çiftin TÜM vakaları geçerse kanıt yazar), kabulü
`python -m tp_core.gateway.dil_kapisi --kabul <p>/<d> --ref <koşu>` yazar. Kapı:
`make dil-kapisi A=--check` (rapor güncel prompt sürümünde değilse kanıt bayattır). Home kopyası:
`make dil-kapisi A=--json`.

Kabul koşusu yalıtılmış yığında (`COMPOSE_PROJECT_NAME=tp-kabul-<şerit>`, `TP_FORGE=local`,
`TP_DEMO_MODE=1`) TP'nin kendi akışıyla yapılır: codegen → PR → `local-ci-<p>-<d>` yeşil → kırarak
doğrulama yeşil → kırmızı → yeşil. Kapı `yakinda` çiftte üretimi reddettiği için bu yığında
`TP_DIL_KABUL_KIPI=<p>/<d>,…` verilir: yalnız eval kanıtlı tam hat çiftini, yalnız yerel forge +
demo kipi + prod olmayan ortamda üretime açar; `diller.yaml`'ı ve Home kopyasını değiştirmez.

Durum (2026-11-18 canlı `--dil` koşuları, Sonnet): web/python, web/csharp, android/python,
ios/python, android/kotlin, ios/swift çiftlerinin tüm vakaları geçti; `eval` kanıtı yazıldı.
web/python, web/csharp, android/python ve ios/python yalıtılmış yığında kabul koşusunu geçti
(TPD-1 C2: PR + `local-ci-<p>-<d>` yeşil, kırarak doğrulama yeşil → kırmızı → yeşil) → `acik`.
android/kotlin ve ios/swift müşteri CI kabulünü geçti (demo deposu PR #52 / #55, TP'nin ürettiği
testler GitHub Actions'ta yeşil) → `acik`. windows/python ve windows/csharp: `--dil` koşusu GCP `tp-windows` Appium'uyla geçti (`eval`),
tp-demo'da yalıtılmış yığında kabul koşusunu geçti (TPD-1 C2: PR + `local-ci-windows-<d>` yeşil, kırarak
doğrulama yeşil → kırmızı → yeşil) → `acik`. `yakinda` çift kalmadı.

### Canlı değerlendirmeyi koşturmak (`make eval-live`)

`make eval-live` (`scripts/eval-live.sh` → `python -m tp_core.gateway.eval_live`) host'ta, `uv` ile
koşar; `.env`'den yalnızca `ANTHROPIC_API_KEY`, `ANTHROPIC_WORKSPACE_ID`, `TP_EVAL_BUDGET_USD`,
`TP_MODEL_PROVIDER`, `TP_PII_MASKING`'i okur ve hiçbirini yazdırmaz. `TP_MODEL_MODE`'u okumaz: komutun
kendisi canlı çağrı isteğidir; demo yolunun kipi (`.env`'de `replay`) değişmez.

```bash
scripts/eval-live.sh --ping                          # tek küçük çağrı: OK ya da API hata türü/iletisi
scripts/eval-live.sh --dry-run                       # API yok: setler + tahmini maliyet
scripts/eval-live.sh --bundle triage --update-status # set TAMAMEN geçerse evaluations.yaml → evaluated
scripts/eval-live.sh --record                        # kayıt adayları exports/eval-live/<zaman>/replay-adaylari/
```

- Setler (`evaluation/<paket>.json`, `core/tests/unit/gateway/build_eval_sets.py` üretir; elle
  düzenlenmez): `triage`, `bug-draft`, `dup-rank`, `requirement-review` (demo'nun 5 gereksinimi,
  Jira'daki ilk halleriyle: karar, soru türü, belgede olmayan AC'ye soru yok), `case-generation`
  (§12: ayar vakaları + 4 bekletme story'si × 3 koşu, `runs: 3`; her AC en az bir case'te, uydurma
  AC yok, düzeltilmiş tutarlar; aşağıda "Bekletme"),
  ajanlar `consistency-check` (TPD-1 ve serbest metin 1. tur + tutarlı TPD-4; beklenen belge
  yerleri ve kanıtın üretimin `EvidenceVerifier`'ıyla yeniden doğrulanması) ve `verify-and-map`
  (TPD-1-C3, TPD-4-C1/C2; her adım eşlenmiş, metotlar gerçek sembol tablosunda, beklenen
  assertion'lar). Ajan setleri `"agent": {"tool_env", "max_turns"}` taşır ve araçları ÜRETİMİN
  araç uygulamalarıyla yürütür (`tp_core.gateway.eval_agents`: forge + demo-app salt okuma
  veritabanı; Playwright MCP). Araç ortamı kurulamazsa (yığın kapalı) paket ATLANIR ve durumu
  değişmez — bu ortamlar `make up` ister; host'tan erişilemiyorsa komut core-worker içinde koşar.
- `guardrails`'in ayrı seti yoktur: guardrails'i içeren HER paket aynı guardrails sürümüyle
  (`evaluation.guardrails_version`) `evaluated` olunca `--update-status` onu da geçişli olarak
  `evaluated` yazar (`eval_set.guardrails_coverage`). Bu komut kayıt uydurmaz ve `waived` yazmaz.
  `--update-status` yalnızca set TAMAMEN koşup her vaka geçtiyse yazar; kaydın `note`'u üretilmiş
  satırla değişir ("Canlı değerlendirme <tarih>, <model>, <geçen>/<toplam>: <rapor>").
- `--dry-run` tahmini: token = karakter/3 (yukarı), girdi önbelleğe yazma fiyatıyla (1,25×), çıktı
  tam `max_tokens`; "en kötü durum" yeniden istemleri (2; şema ve kural yeniden istemesi aynı
  döngüdedir, toplam en çok 3 çağrı) de sayar; ajanlarda `max_turns` × tam çıktı + amacın girdi
  tavanı. En kötü durum paket başına basılır; güncel değer için `--dry-run` koşun. Örnek:
  `case-generation` (10 vaka — 6 ayar + 4 bekletme — × 3 koşu, `max_tokens` 32000) tek başına
  ≤ ~38 USD'dir; 2026-11-12'deki 18 koşunun gerçek harcaması 2,23 USD'dir. Varsayılan 5 USD
  tavanı aşılır (koşu her vakadan önce "harcanan + vakanın en kötü durumu"na bakar); komut
  `--budget-usd` önerir. Hata setleri < 0,10 USD.
- **Ham geçiş ölçümü (`olcumler`):** case üretimi raporu, geçit+model sistemi yanında ham modeli
  de ölçer (`eval_set.kural_yeniden_isteme_olcumleri`): `ilk_deneme_gecis_orani` (1. denemenin
  şemaya uyup beklentiyi geçtiği vaka oranı), kural/şema yeniden isteme oranları, `duzelme_orani`,
  `kalan_kural_ihlali`, ek maliyet/süre ve ilk denemedeki kural türü histogramı. Setin
  `ham_gecis_alt_siniri` alanı bağlayıcıdır: `case-generation` setinde 0,6 (geçit sınırlı sayıda
  ve iş süresi yetiyorsa yeniden ister; ham oran 0,6'nın altındaysa geçiş büyük ölçüde yeniden
  istemeye dayanıyor demektir — ek maliyet, süre ve düzeltilemeyen ihlal riski). Alan yoksa %70
  yalnız bilgi olarak raporlanır. İlk deneme son sonuçla aynı (maskesiz) çıktıyla puanlanır;
  maskeli satıra düşülen vaka `ilk_deneme_maskeli_puanlama`'da sayılır (hedef 0).
- **Bekletme (holdout) alt kümesi:** `case-generation` setinin `holdout_cases` bölümü prompt
  ayarında hiç kullanılmamış, eval setlerindeki story'lerle örtüşmeyen alanlardan (kütüphane
  ödünç, otopark ücreti, poliçe yenileme, kırtasiye teslimatı) 4 story ve kendi test verisi
  bloğudur; beklentiler yalnız genel kurallardır (`ac_coverage`, `ready_ac_coverage`,
  `source_grounded`, uydurma belirteçleri, `techniques_include` BVA, `max_p1_orani`; her AC'si
  tahsil edilen tutarı tanımlayan otopark story'sinde P1 oranı ölçülmez — yönergeye göre her sınır
  case'i para kuralıdır). Ayrı paket
  değildir (prompt dosyası olmayan kayıt `evaluations.yaml` kapısında reddedilir): `load_set`
  vakaları `alt_kume: holdout` ile aynı koşuya katar. **Bağlayıcıdır:** set geçişi her vakayı
  ister, holdout geçmeden `case-generation` `evaluated` olmaz. Rapor alt kümeleri ayrı taşır
  (`alt_kumeler: {ayar, holdout}`, `olcumler.alt_kumeler`; konsolda "alt küme holdout: x/y").
  Kural: bir holdout sonucuna bakılarak prompt değiştirilirse o vaka artık holdout sayılmaz;
  yeni alandan yeni story ile değiştirilir. Prompt örneklerinin eval/holdout girdileriyle
  örtüşmediğini `tests/unit/gateway/test_prompt_eval_ortusme.py` denetler. 2026-11-12 sonuçları
  (18/18) "ayar seti" sonucudur, genelleme kanıtı değildir. Koşu:
  `make eval-live A='--bundle case-generation --budget-usd 38 --update-status'`.
- Denetim (constitution VIII): host'ta veritabanı yoktur. Her canlı çağrı (vakalar ve `--ping`)
  geçidin `ai_call` satırı biçiminde, sırlar temizlenmiş olarak ekle-yalnız, hash zincirli deftere
  yazılır: `exports/eval-live/ai_call.jsonl` (`--ledger`; `CallLedger.verify`). Paketin çağrıları
  ayrıca raporun yanına `<rapor>.calls.jsonl` olarak yazılır ve `evaluations.yaml` kaydındaki
  `evaluation.calls` onu gösterir; "evaluated" iddiası rapor + çağrı dosyasıyla birlikte PR'a girer.
- Sert bütçe tavanı `TP_EVAL_BUDGET_USD` (varsayılan 5): her vakadan önce en kötü durum maliyeti
  eklenir, tavan aşılacaksa koşu durur. Rapor `evaluation/results/<paket>-v<n>-<tarih>.json`.
- `--record` commit'li golden'lara (`replay/**`) asla yazmaz (dizin onun içindeyse reddeder); aday
  dizininde `INDEX.json` (vaka → girdi beyanına göre hedef golden) ve `README.md` (inceleme adımları)
  bulunur. Adaylar insan incelemesinden sonra PR ile taşınır; `evaluations.yaml` değişikliği de PR
  ile gelir.
- `--ping` triage modeline `max_tokens` 16'lık tek çağrıdır; çıktı `OK …` ya da
  `HATA: <tür> (HTTP <kod>): <ileti>`; yalnızca "çalışma alanı başlığı gönderildi/gönderilmedi"
  yazılır, değerler asla.
- Anahtar API'de `400` + `anthropic-workspace-id` isterse `ANTHROPIC_WORKSPACE_ID` verilir; geçit bu
  başlığı ekler (değer loglanmaz). Ayrıntı: `docs/GERCEK-SISTEMLER.md` §1.

### Diğer kurallar

- Güvenilmeyen girdi prompt'larda yalnızca etiketli veri bloğunda taşınır; içindeki talimatlar
  uygulanmaz.
- Sağlayıcıya özgü ayrıntı bu dosyalara girmez; sağlayıcı farkları geçit adaptörlerindedir
  (constitution XII). (`models.yaml`'daki `effort`/`thinking` istisnadır; adaptör yorumlar.)
- Müşteri verisi, sır veya gerçek kişisel veri bu dizine konmaz; örnekler sentetiktir.
- `core/tests/unit/gateway/test_rules.py` her amacın prompt/şema/modelinin yüklendiğini ve golden
  kayıtların şemaya uyduğunu doğrular. `test_goldens.py` ayrıca: her amacın golden'ı olduğunu,
  kod/veri kanıtlarının demo-app kaynağıyla (dosya:satır, seed) birebir eşleştiğini, verify_and_map
  eşlemelerinin gerçek page object sembollerine ve §8.4 araç izin listesine bağlı olduğunu ve TPD-1
  case beklentilerinin demo-app fiyat fonksiyonlarıyla aynı olduğunu doğrular. `demo-app/**`
  değişikliği bu testleri koşturmalıdır. `test_consistency_flow.py` adım 2 döngüsünü replay'de
  (bulgular → fix_doc → yeniden kontrol → son hal) uçtan uca koşar.
