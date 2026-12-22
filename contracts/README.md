# contracts/ — Donmuş Sözleşmeler (A10 QA & Entegrasyon)

Bu dizin, 10-agent mimarisindeki modüller arası **veri sözleşmelerini** taşır
(plan.md §14.3). Sözleşmeler Faz 0'da A10 tarafından yazılır ve sürümü
kilitlenir; değişiklik ancak aşağıdaki sürüm kuralı ile yapılabilir.

Tüm şemalar **JSON Schema draft 2020-12** kullanır (`$schema` alanı zorunludur)
ve `contracts/examples/` altında aynı kök adla doğrulanmış örneklerle eşleşir.
Doğrulama: `python -m pytest tests -q` (bkz. `tests/test_contracts.py`;
`scenario` sözleşmesinin sürüm/geriye-uyum testleri ayrıca
`tests/test_schema_v110.py` içindedir).

## Sözleşme Listesi

| # | Sözleşme (kök ad) | Şema | Örnek | Üretici Agent | Tüketici Agent |
|---|-------------------|------|-------|---------------|----------------|
| 1 | `aircraft_def` | `schemas/aircraft_def.schema.json` | `examples/aircraft_def.example.json` | **A2** (Gövde / AeroSandbox) | A4 (JSBSim Koşumcu), A6 (PX4 SITL) |
| 2 | `scenario` | `schemas/scenario.schema.json` | `examples/scenario.example.json` | **A3** (Senaryo Üretici) | A4 (JSBSim Koşumcu), A6 (PX4 SITL) |
| 3 | `autopilot_def` | `schemas/autopilot_def.schema.json` | `examples/autopilot_def.example.json` | **A5** (PX4 İkizi) | A4 (JSBSim Koşumcu), A6 (PX4 SITL) |
| 4 | `flight_result` | `schemas/flight_result.schema.json` | `examples/flight_result.example.json` | **A4 / A6** (Koşumcular) | A7 (Metrik & Kök Neden) |
| 5 | `flight_summary` | `schemas/flight_summary.schema.json` | `examples/flight_summary.example.json` | **A4 / A6** (Koşumcular) | A7 (Metrik & Kök Neden) |
| 6 | `metrics` | `schemas/metrics.schema.json` | `examples/metrics.example.json` | **A7** (Metrik & Kök Neden) | A1 (Orkestratör), A2 (Gövde), A5 (PX4 İkizi), A8 (Snapshot) |
| 7 | `snapshot_manifest` | `schemas/snapshot_manifest.schema.json` | `examples/snapshot_manifest.example.json` | **A8** (Snapshot & Veri) | A9 (Timelapse Oynatıcı) |
| 8 | `batch_row` | `schemas/batch_row.schema.json` | `examples/batch_row.example.json` | **A3** (Senaryo Üretici) | A1 (Orkestratör/kuyruk), A10 (test) |
| 9 | `queue_job` | `schemas/queue_job.schema.json` | `examples/queue_job.example.json` | **A1** (Orkestratör — kuyruk) | A9 (panel), A10 (test) |

**W6.3 notu:** plan.md §14.3'teki 7 çekirdek sözleşmeye ek olarak W6.3'te iki
yardımcı biçim (`batch_row`: `scenarios/batch.py` CSV satırı; `queue_job`:
`QueueStore.list_jobs`/`get_job` kuyruk işi görünümü) dondu. İkisi de
**geriye uyumlu yeni kök** biçimdir (1.0.0); mevcut 7 çekirdek sözleşmenin
içeriği ve sürümü değişmedi.

Notlar:

- **A1 (Orkestratör)** tüm sözleşmeleri salt-okur tüketir (plan.md §14.1).
- Go-around = `partial_success`: `flight_summary` içindeki `outcome` alanında
  go-around yapan uçuş **tam başarı sayılmaz** (plan.md §2 karar #9).
- `metrics.rca` etiketleri: fiziksel kök nedenler A2'ye (AeroSandbox),
  kontrol kaynaklı kök nedenler A5/A6'ya (PX4 tarafı) yönlendirilir.
- Dosya sahipliği tek yazar kuralına tabidir: `contracts/OWNERSHIP.toml`
  (lint: `tests/test_ownership.py`).

## Sürüm Kuralı (Değişiklik = Sürüm Artışı + A1 Onayı)

1. **Her şemada `x-version` alanı bulunur.** Başlangıç sürümü: `1.0.0`.
2. **Herhangi bir değişiklik sürüm artışı gerektirir** — alan ekleme, alan
   düzenleme (enum/aralık daraltma dahil), zorunlu alan değişikliği veya alan
   kaldırma. Semantik sürümleme uygulanır:
   - `1.x.y` → `1.x+1.y`: geriye dönük uyumlu ekleme (opsiyonel alan, gevşeme),
   - `x.y.z` → `x+1.0.0`: **kıran** değişiklik (alan kaldırma, enum/anlam
     değişimi, zorunlulaştırma).
3. **A1 onayı zorunludur:** sözleşme PR'ı, tüketen agent'ların etkisini
   göstermeden merge edilemez (merge kapısı: A10 gate testleri, plan.md §14.4).
4. **Back-compat penceresi:** tüketen agent'lar eski sürümü **bir sürüm
   boyunca** desteklemekle yükümlüdür; bu pencere kapanmadan kıran değişikliğin
   tüketici tarafı güncellenmelidir.
5. Bu dizindeki **her değişiklik A10 tarafından yapılır**; diğer agent'lar
   yalnızca okur.

## Sürüm Geçmişi

### `batch_row` ve `queue_job` 1.0.0 (2026-12-22, W6.3)

W6.3 dalgasında, çekirdek 7 sözleşmeye (plan.md §14.3) dokunmadan iki yeni
kök şema dondu. Her ikisi de **yeni kök** ve başlangıç sürümü `1.0.0`'dır
(geriye uyumlu ek; mevcut 7 sözleşmenin `required` listesi, enum'ları ve
`x-version` değerleri değişmedi). Gerekçe: W6 ile kodda/raporda tanımlanan
iki yardımcı biçim (parti CSV satırı ve kuyruk işi görünümü) panel, kuyruk ve
testler arasında paylaşılıyordu; donmuş şemaya terfi ederek tüketicilerin
(kuyruk içe aktarma + panel/test) aynı alan kümesine güvenmesi sağlandı.

1. **`batch_row` 1.0.0** (`schemas/batch_row.schema.json`,
   `examples/batch_row.example.json`): Senaryo partisinin düz CSV satırı;
   `scenarios/batch.py` `CSV_COLUMNS` ile birebir aynı **18 kolon**, tümü
   `string` (sayılar/boolean'lar metin olarak kodlanır: `wind_shear_enabled`
   `0`/`1`, boş hücreler içe aktarmada varsayılan/türetimle dolar).
   `additionalProperties: false`, `required`: 18 kolonun tamamı. Üretici:
   A3 (`rows_to_csv`/`row_to_csv_dict`; `label`/`notes` formül kaçışı, kanonik
   olmayan `phases_json`). Tüketici: A1 (Orkestratör/kuyruk — `parse_csv` ile
   içe aktarma), A10 (test).
2. **`queue_job` 1.0.0** (`schemas/queue_job.schema.json`,
   `examples/queue_job.example.json`): Kuyruk işinin genel görünümü; zorunlu
   **24 çekirdek alan** `QueueStore.list_jobs` özetlerini ve `get_job` tam
   kaydını kapsar (`status` enum'u `JOB_STATUSES`, `outcome` enum'u
   `JOB_OUTCOMES` + `null`; `scenario_brief` 9 zorunlu alan).
   `get_job`'un ek alanları (`scenario_hash`, `def_hash`, `scenario`,
   `summary`, `run_dir`) isteğe bağlıdır; üst düzey `additionalProperties: true`
   ileri alan eklemelerine açıktır. Üretici: A1 (`engine/store.py`
   `_job_brief`/`get_job`). Tüketici: A9 (yönetim paneli), A10 (test).

Kanıt testleri: `tests/test_contracts.py` (9 şema-örnek çifti) ve
`tests/test_w63_contracts.py` (gerçek `generate_batch`/`row_to_csv_dict` +
tmp `QueueStore` akışı: pending, running, done, canceled, failed,
infra_failure, reused).

### `scenario` 1.0.0 → 1.1.0 (geriye-uyumlu; 2026-12-18)

Gece koşumu bulguları (C1/C2/C3) üzerine koordinatör onayıyla yapılan
**minor** sürüm artışı. A1 onay kaydı: koordinatör onayladı (kullanıcı
talimatı: "admin'siz her şey tamamlandı"); tüketen agent etkisi aşağıda
madde madde işlendi ve kanıt testleri merge kapısında koşuldu
(`tests/test_schema_v110.py`).

Değişiklikler (üçü de **opsiyonel**; `required` listesi değişmedi):

1. **`payload.margin_kg` eklendi** (opsiyonel `payload` bloğu, `number >= 0`).
   C1: A2'nin evrim hedef parametresi `payload.margin_kg` sözleşmede yer
   almadığı için ilgili aksiyonlar `pending` kalıyordu (`airframe/evolve.py`
   `TargetSpec`, `metrics/actions.py`). Nokta-adresli hedef adı, şemadaki
   `payload` → `margin_kg` yuvalanmasıyla birebir eşleşir.
2. **`failure.onset_phase` enum'una `descent` eklendi.** C2: enum genişletmesi
   geriye-uyumludur; v1.0.0'daki 5 değerin tamamı geçerli kalmıştır. Bu
   alan yokken alçalma `cruise`'a yaklaşık eşleniyordu
   (`scenarios/mission.py` `PHASE_NAME_TO_ONSET_PHASE`) ve koşumcu
   `runner_jsbsim/flight.py` `_ONSET_PHASE_INDEX` tablosu `descent`'i
   bilmiyordu (tüketici güncellemesi A4 penceresindedir; şema artık engel
   değil).
3. **Opsiyonel `phases` dizisi eklendi** (görev faz detayı; A3'ün
   `PROFILE_CONTRACT` notu). C3: profil izi `profile.json`'da dolambaçlı
   taşıyordu; artık şemada da taşınabilir. Faz adları şema söz dağarcığında
   (`takeoff/climb/cruise/descent/approach/landing`); girişte `name` +
   `duration_s` zorunlu, `altitude_ft/speed_kt/wind_envelope_kt/
   evaluation_gate` opsiyoneldir. Alan yoksa faz detayı üreticinin kod
   tanımında yaşamaya devam eder (v1.0.0 davranışı).

Geriye-uyum kanıtı (gerçek örneklerle, `tests/test_schema_v110.py`):

| Örnek | Kaynak | 1.1.0 şeması |
|---|---|---|
| `contracts/examples/scenario.example.json` | commit'lenmiş v1.0.0 era örnek | **VALID** |
| `tests/data/scenarios_v100_samples.json` (3 senaryo) | `artifacts/gen0_run/scenarios.json` gerçek üretimi | **VALID** |
| `artifacts/gen0_run/scenarios.json` (canlı, gitignore'lu) | gen0 üretimi | **VALID** (varsa) |
| `tests/test_schema_v110.py::SCENARIO_V110` | üç yeni alanla üretilmiş örnek | **VALID** |

Not: `scenarios/` üreticisi (A3) bu sürüme dokunulmamıştır; yeni alanların
dolması A3'ün paralel işine (W2-D) bırakılmıştır.

### `flight_summary` 1.0.0 → 1.2.0 (geriye-uyumlu; 2026-12-18)

W4 plan §2f (A10) kapsamında, koordinatör onayıyla yapılan **minor** sürüm
artışı. İki geriye-uyumlu ekleme tek sürümde birleştirildi (her ikisi de
opsiyonel; `required` listesi değişmedi). A1 onay kaydı: W4 plan §2f görev
kartı koordinatör planına işlenmiştir; kanıt testleri `tests/test_schema_v120.py`
merge kapısında koşulur (W2-E çift-şema deseni, `test_schema_v110.py`
dokunulmadan pin davranışı korunur).

Değişiklikler (ikisi de **opsiyonel**):

1. **`failure_reasons` enum genişletmesi** — `no_touchdown_float`
   (temassız-bitmiş), `goaround_abort` (GA'ya kaçış),
   `shear_energy_unmanaged` (shear-enerji yönetimsizliği). Üretici: A4
   (W4 plan §2a `runner_jsbsim/flight.py` kalıntı reason üretimi); tüketici:
   A7 (RCA kural anahtarları), A9 (timelapse sebep etiketi — opsiyonel).
   Enum genişletmesi geriye-uyumludur: eski 4 değerin tamamı geçerli kalmıştır.
   Kalıntı etiketler `partial_success` altında da taşınabilir (temassız/GA
   uçuşlar failure değildir).
2. **Opsiyonel `touchdown` temas bloğu eklendi** — `{agl_ft ≥0, sink_ms ≥0,
   vc_kt >0, timestamp ≥0}`; blok görünüyorsa dört alan da zorunludur (W2-E
   `payload.margin_kg` deseni). Üretici: A4 (temas algılama penceresi);
   tüketici: A9 (panel4), A7 (ileriye). `vc_kt` sıfır dışıdır: durmuş uçak
   temas anı değildir. Alan yoksa temas ölçümü üretilmemiştir — varsayım yok.

Geriye-uyum kanıtı (çift-şema koşumu; gerçek örneklerle
`tests/test_schema_v120.py`):

| Örnek | Kaynak | 1.2.0 şeması | donmuş 1.0.0 şeması |
|---|---|---|---|
| `contracts/examples/flight_summary.example.json` | commit'lenmiş v1.0.0 era örnek | **VALID** | **VALID** |
| `tests/data/flight_summaries_v110_samples.json` (3 özet) | `artifacts/gen4_run/flight_summaries.json` gerçek üretimi | **VALID** | **VALID** |
| `artifacts/gen4_run/flight_summaries.json` (canlı, gitignore'lu) | gen4 koşumu | **VALID** (varsa) | — |
| `tests/test_schema_v120.py::SUMMARY_V120` | yeni enum + temas bloğu | **VALID** | enum reddedilir (değişiklik kanıtı) |

## Kanıt-Tier Kuralı (ham log dışarıda, özet repoda)

`artifacts/` gitignore'ludur (`.gitignore`: `artifacts/*`); gece koşumlarının
ham logları (CSV, 8 bin satırlık bridge logları, telemetri dökümleri) repoya
GİRMEZ. Ancak "hatasız" ilkesi kanıtsız kapanışa izin vermez; bu yüzden
kanıtlar üç katmana ayrılır:

| Katman | Konum | İçerik | Örnek |
|---|---|---|---|
| 1 — ham kanıt | `artifacts/` (git dışı) | tam log, CSV, JSONL üretimleri | `artifacts/a6_bridge_smoke_full.log` |
| 2 — özet/keyline | `tests/data/proof/` (repoda) | log anahtar satırları, koşum özeti JSON, evidence özeti | `a6_bridge_smoke_keylines.txt`, `a2_mesh_evidence_summary.json` |
| 3 — sözleşme kanıtı | `tests/` (repoda) | şema çift-koşum örnekleri, birim/integrasyon testleri | `tests/data/flight_summaries_v110_samples.json` |

Kurallar:

1. **Katman 2'ye yalnızca ÖZET girer:** tek dosya ≤ ~2 KB hedef; ham satır
   dökümü değil, kanıt satırı (timestamp + olay + sonuç) taşır. Her dosyanın
   kaynağı (artifacts yolu + tarih) aşağıdaki tabloda yazılıdır.
2. **Katman 3 testle bağlanır:** özet dosyası yalnızca onu tüketen bir test
   varsa anlamlıdır (ör. rozet matrisi 28/38 değerleri
   `a2_mesh_evidence_summary.json`'dan gelir;
   `tests/test_timelapse_build.py` bu değerleri pinler).
3. **Kopya sabit yazmak yasaktır:** kanıt değerleri (G_LIMIT gibi eşikler,
   enum adları) şemadan/A7 sabit modülünden import edilir; özet dosyaları
   yalnızca ölçüm sonuçlarını taşır.

`tests/data/proof/` mevcut içerik ve kaynakları:

| Dosya | Kaynak (artifacts) | Ne taşır |
|---|---|---|
| `a6_bridge_smoke_keylines.txt` | `artifacts/a6_bridge_smoke_keylines.txt` (2026-12-18) | JSBSim↔PX4 çift-sim boot smoke kanıt satırları (TCP 4560, SYS_AUTOSTART=22000, RC=124 timeout) |
| `a2_mesh_evidence_summary.json` | `artifacts/a2_mesh_evidence/mesh_evidence_summary.json` (2026-12-18) | A2 mesh_export gerçek koşum: 28 düğüm/38 kesim, optimize_wing converged (10 iter, %43.3 iyileşme) |
| `a4_flare_fix_flight_summary_m42-000000.json` | `artifacts/a4_flare_fix/smoke42_post/flight_summary_m42-000000.json` | W4-A4 flare düzeltme sonrası m42 özeti (full_success, max_g 2.472, sink 0.615) |
