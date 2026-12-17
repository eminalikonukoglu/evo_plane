# orchestrator — A1 Orkestratör Modülü

> plan.md referansları: **§3** (hesap/izleme ayrık), **§4** (nesil döngüsü), **§14** (10-agent mimarisi, A1 sahipliği).

## Rol

A1 (Orkestratör), Self-Evolving UAV projemin nesil döngüsünü yönetir: durum
makinesi, yapılandırma, CLI, gen dizin yönetimi ve agent dağıtımı. Bu modül
hesaplama yapmaz (plan.md §3); Tier-1/Tier-2 koşumları A4/A6'dadır, orkestratör
yalnızca akışı ilerletir ve her faz geçişinde `gen_state.json` dosyasını yazar.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `config.py` | `OrchestratorConfig` — eşikler + `load`/`save`/`validate` |
| `state.py` | `GenState` — faz makinesi (`idle → … → done`) + JSON kalıcılık; ayrıca `gen_events.jsonl` olay günlüğü (`append_event`/`read_events`) |
| `gen0.py` | `Gen0Plan` — Gen 0 taban çizgisi plan üretici (`build_plan`/`validate_plan`/`to_json`) |
| `run0.py` | `run_mini_generation` — uçtan uca mini-nesil koşumu (plan → senaryo → koşum → metrik → snapshot → olay) |
| `cli.py` | `status`, `run`, `plan-gen0` ve `run-gen0` alt komutları |

## Komutlar (depo kökünden)

```bash
# Durum özeti: gen_state.json yoksa "Henüz koşum yok (Gen 0 bekleniyor)"
python -m orchestrator.cli status

# Nesil döngüsünü başlat (Faz 0'da stub; Faz 1'de etkinleşir)
python -m orchestrator.cli run --config config.json --gens 20

# Gen 0 planını üret: artifacts/gen0/plan.json + gen0_planned olayı
python -m orchestrator.cli plan-gen0

# Planı yalnızca yazdır (dosya yazmaz, olay kaydetmez)
python -m orchestrator.cli plan-gen0 --dry-run

# Bütçe geçersiz kılmalarıyla üret
python -m orchestrator.cli plan-gen0 --pool 2000 --tier1 1000000 --tier2 30000

# Mini-nesil koşumu: 3 uçuşluk GERÇEK JSBSim turu (≈7 sn/uçuş)
python -m orchestrator.cli run-gen0 --count 3 --seed 42

# Önce ne koşacağına bak (koşmaz, dosya yazmaz)
python -m orchestrator.cli run-gen0 --count 3 --seed 42 --dry-run
```

`run` ve `plan-gen0` çıktı kodları: `0` başarı, `2` bilinen hata
(doğrulama ihlali, eksik/bozuk config, uygulanmamış koşum). `run-gen0`
için `2`, koşum katmanlarından birinin hatası demektir.

## Mini-Nesil Koşumu (`run-gen0`, plan.md §5-§8)

`run-gen0`, nesil döngüsünün **ilk gerçek turunu** tek komutta koşar.
Orkestrasyon `orchestrator/run0.py` içindedir; A3/A4/A7/A8 modülleri
değiştirilmez, yalnızca import edilir (plan.md §14.2 tek yazar kuralı):

1. **Plan** — `gen0.build_plan`, `scenario_pool_size = count` ve
   `workers = min(count, 5)` ile daraltılır; `validate_plan` ihlali
   durumunda hiçbir şey koşulmaz.
2. **Senaryo** — `scenarios.mission.gen_mission_scenarios(count, seed)`
   gerçek tam görev profili (6 faz, 760 sn) havuzu üretir.
3. **Gerçek koşum** — `runner_jsbsim.Tier1Runner` senaryoları JSBSim f16
   üzerinde 120 Hz fizikle uçurur (uçuş başına ≈7 sn; porsiyon aşımı
   watchdog ile `failure` kapanır, plan.md §2 karar 25).
4. **Metrik** — `metrics.engine.evaluate(summaries, generation=0,
   scenarios=...)` → `metrics.schema.json` kaydı (başarı oranları,
   `max_g_p99`, RCA).
5. **Snapshot** — `snapshots.writer.SnapshotWriter` paketi
   `artifacts/gen0_run/gen_000/` altına yazar: `aircraft_mesh.json`,
   `autopilot_graph.mmd`, `metrics.json`, `champion_flight` (JSONL/parquet)
   ve `snapshot_manifest.json` (sha256'lı). Mesh/graf bugün A2/A5
   üreticileri devrede olmadığı için koşum tanımından türetilen açık yer
   tutuculardır; **şampiyon görev kaydı gerçektir**: en zorlu uçuş
   (failure < partial_success < full_success; eşitlikte en yüksek `max_g`)
   seçilir ve `run_flight` deterministik olduğundan (RNG = scenario_id +
   seed) o senaryo 100 Hz telemetriyle tek sefer daha koşularak kaydedilir.
6. **Olay günlüğü** — `<root>/gen_events.jsonl`'ye append-only
   `gen0_run_complete` (başarı) ya da `gen0_run_failed` (herhangi bir
   katmanda hata + Türkçe mesaj) satırı eklenir.

Ek iz dosyaları paket köküne yazılır: `plan.json`, `scenarios.json`,
`flight_summaries.json`, `champion_flight_<id>.csv` (100 Hz) ve
`champion_flight_result.json`.

### Örnek çıktı

```text
$ python -m orchestrator.cli run-gen0 --count 3 --seed 42
Mini-nesil koşumu tamamlandı (plan.md §5-§8 ilk gerçek tur)
Nesil           : 0
Senaryo / işçi  : 3 / 3 (seed=42)
Tam başarı      : %33.3
Yarı başarı     : %0.0
Kaza oranı      : %66.7
max G (p99/tepe): 1.164 / 1.164
Süre            : 11.87 sn
Şampiyon uçuş   : m42-000001
Snapshot paketi : artifacts/gen0_run/gen_000
Manifest        : artifacts/gen0_run/gen_000/snapshot_manifest.json
Olay günlüğü    : gen_events.jsonl
```

Oranlar koşuma göre değişir (Gen-0 taban otopilotu bilinçli olarak vasıfsızdır,
plan.md §5); önemli olan sayıların **gerçek uçuşlardan** gelmesidir.

### `--dry-run`

Planı ve senaryo havuzunu gösterir; koşmaz, dosya yazmaz, olay kaydetmez:

```text
$ python -m orchestrator.cli run-gen0 --count 3 --seed 42 --dry-run
{ ... Gen0Plan JSON ... }
Senaryo sayısı : 3 (seed=42)
  m42-000000: ruzgar=0.0kt kutle=11200kg ariza=none@takeoff
  ...
Koşmak için    : python -m orchestrator.cli run-gen0 --count 3 --seed 42
```

## Gen 0 Planlama (plan.md §11 Faz 1)

`plan-gen0`, Gen 0 taban çizgisi koşusunun planını üretir. Plan kendisi hesap
koşmaz (plan.md §3); A3/A4/A6'nın üreteceği sözleşmeleri referanslar ve koşum
bütçelerini sabitler. JSON çıktısı `artifacts/gen0/plan.json` altına yazılır
(`artifacts/` gitignored; plan dosyası yeniden üretilebilir).

### Varsayılanlar (plan.md karar kaydından)

| Alan | Varsayılan | Kaynak |
|---|---|---|
| `aircraft_id` | `f16_base` | karar 29: Gen 0 = insanlı F-16 referansı |
| `autopilot` | `px4_default` | §5 Gen 0: hazır jet + PX4 varsayılan kazançlar |
| `scenario_pool_size` | `1500` | A3 grid havuzu (karar 7; tam ölçek Faz 6) |
| `tier1_budget` | `1000000` | karar 18 / §4: Tier-1 ~1M koşu ölçeği |
| `tier2_budget` | `30000` | karar 19: Tier-2 30–50k bandının alt ucu |
| `workers` | `5` | karar 24: 5 çekirdek → 5 süreç |
| `mission_profile` | `full_mission_v1` | §6: kalkış→tırmanış→seyir→yaklaşma→iniş |
| `contracts` | 7 şema listesi | §14.3: donmuş sözleşmeler (salt okuma) |

`build_plan`, `OrchestratorConfig` ile ortak anahtarları takma ad olarak kabul
eder (`tier1_scenarios` → `tier1_budget`, `tier2_validations` → `tier2_budget`,
`max_processes` → `workers`); bilinmeyen anahtarlar yoksayılır.

### Doğrulama (`validate_plan`)

- `tier2_budget ≤ tier1_budget × %5` — plan.md §4 iki kademeli huni oranı.
- `scenario_pool_size ≤ tier1_budget` — havuz, Tier-1 bütçesini aşamaz.
- Bütçeler/havuz/işçi sayısı ≥ 1; kimlik alanları boş olamaz.

İhlal varsa **hiçbir dosya yazılmaz**, ihlaller yazdırılır ve çıkış `2` olur.

### Olay günlüğü

`plan-gen0` (dry-run olmayan) yazımdan sonra kök dizindeki
`gen_events.jsonl`'ye append-only bir `gen0_planned` satırı ekler
(`orchestrator.state.append_event`); `gen_state.json` faz şeması
değişmez. `--dry-run` modunda olay kaydedilmez.

## Faz Makinesi (plan.md §4)

`idle → designing → scenario_pool → tier1 → tier2 → rca → snapshot → done`

Geriye dönük geçiş `ValueError` üretir; tanımsız faz adı da reddedilir.

## Sahiplik (plan.md §14.2, §14.4)

- Yazma hakkı: **yalnızca A1**, yalnızca `orchestrator/` klasöründe.
- Üretilen: `gen_state.json` (gen kök dizininde).
- Tüketilen: `config.json` (okur), tüm sözleşmeler yalnızca okuma amaçlı.
- Diğer agent'lar (A2-A10) bu klasöre yazamaz; `config.json` şemasına
  değişiklik ancak A1 onayıyla yapılır.

## Örnek `config.json`

```json
{
  "root": ".",
  "generations": 20,
  "tier1_scenarios": 1000000,
  "tier2_validations": 30000,
  "tier2_sample_seed": 42,
  "max_processes": 5,
  "tier2_max_concurrent": 3,
  "plateau_window": 3,
  "plateau_threshold_pct": 0.05,
  "target_success_rate": 0.99,
  "target_max_g": 3.0,
  "wind_max_kt": 40,
  "overload_pct": 20
}
```

Bilinmeyen anahtarlar hata vermez; `extra` sözlüğüne alınır (ileri uyumluluk).
Kısıtlar: `tier2_validations <= tier1_scenarios`, oranlar 0-1 aralığında,
`wind_max_kt > 0`, `overload_pct >= 0` (tam liste: `OrchestratorConfig.validate`).

## Kısıtlar

- Python 3.11+, yalnızca standart kütüphane; dış bağımlılık yok.
- Satır uzunluğu ≤ 100 (ruff); tam tip ipuçları + Türkçe docstring'ler.
