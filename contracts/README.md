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
