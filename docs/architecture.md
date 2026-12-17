# Mimari — 10 Agent Paralel Yürütme

> Ana kaynak: [`../plan.md`](../plan.md) §14. Bu sayfa hızlı referanstır.

## Temel İlkeler

1. **Hesap ve izleme ayrık:** Tüm testler headless çalışır (5 çekirdek, `multiprocessing`); görselleştirme yalnızca talep üzerine.
2. **İki kademeli huni:** Tier-1 (~1M koşu, JSBSim + PX4 ikizi) hızlı eler; Tier-2 (30–50k koşu, gerçek PX4 SITL) doğrular.
3. **Tek yazar + donmuş sözleşmeler + QA kapısı:** Çakışma yok; entegrasyon maliyeti sabit.

## Agent Haritası

| ID | Klasör | Ürettiği | Tüketdiği |
|----|--------|----------|-----------|
| A1 | `orchestrator/` | `gen_state.json` | tüm sözleşmeler |
| A2 | `airframe/` | `aircraft_def.json`, `aircraft.xml`, `aircraft_mesh.json` | `metrics.json`, `rca_report.json` |
| A3 | `scenarios/` | `scenario_pool.parquet`, `scenario.spec.json` | config |
| A4 | `runner_jsbsim/` | `flight_result*.parquet`, `flight_summary.json` | `aircraft.xml`, `scenario_pool`, `autopilot_def` |
| A5 | `px4_twin/` | `autopilot_def.json` (ikiz kazançları) | `metrics.json` |
| A6 | `px4_sitl/` | Tier-2 `flight_result*.parquet` | `aircraft.xml`, `scenario_pool`, aday tanımları |
| A7 | `metrics/` | `metrics.json`, `rca_report.json`, `plateau_flag.json` | uçuş sonuçları |
| A8 | `snapshots/` | `gen_NNN/` paketleri + manifest | `metrics`, `rca`, mesh |
| A9 | `timelapse/` | `timelapse/index.html` | manifest |
| A10 | `contracts/`, `tests/` | şemalar, gate sonuçları | tüm sözleşmeler |

## Dalgalar

```
DALGA 0:  A1 iskelet ║ A10 sözleşme+test ║ A3 senaryo motoru
DALGA 1:  A2 gövde ║ A4 koşumcu ║ A5 PX4 ikizi ║ A6 SITL katmanı
DALGA 2:  A7 metrik+RCA ║ A8 snapshot ║ A9 timelapse
DALGA 3:  entegrasyon kapısı → Gen 0 → kalibrasyon
STEADY:   A2 → A3 → (A4 ∥ A5) → A6 → A7 → A8 → [A9]   (her nesil)
```

## Çakışma Önleme

- Tek yazar (bkz. [`../contracts/OWNERSHIP.toml`](../contracts/OWNERSHIP.toml))
- Sözleşme değişikliği = sürüm artışı + A1 onayı
- PR + A10 QA kapısı; branch: `agent/a1-…` … `agent/a10-qa`
- Hesap/geliştirme ayrımı: uzun koşumlar arka planda, çıktı yalnızca `artifacts/` üzerinden yayınlanır.
