# contracts/ — Donmuş Sözleşmeler (A10 QA & Entegrasyon)

Bu dizin, 10-agent mimarisindeki modüller arası **veri sözleşmelerini** taşır
(plan.md §14.3). Sözleşmeler Faz 0'da A10 tarafından yazılır ve sürümü
kilitlenir; değişiklik ancak aşağıdaki sürüm kuralı ile yapılabilir.

Tüm şemalar **JSON Schema draft 2020-12** kullanır (`$schema` alanı zorunludur)
ve `contracts/examples/` altında aynı kök adla doğrulanmış örneklerle eşleşir.
Doğrulama: `python -m pytest tests -q` (bkz. `tests/test_contracts.py`).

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
