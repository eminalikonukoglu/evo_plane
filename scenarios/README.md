# scenarios — Senaryo Üretici (A3)

Grid + Monte Carlo hibrit senaryo havuzu üretimi (plan.md §2 karar 7, §6,
§14.1 A3 satırı). **Sahiplik: A3** — bu klasöre yalnızca A3 yazar
(plan.md §14.2). Havuz bellek içi `list[Scenario]` döner; parquet
serileştirme tüketici agent'ın (A4) işidir.

## API

```python
from scenarios.generator import ScenarioGenerator

gen = ScenarioGenerator()          # 6400 kg boş, 12000 kg MTOW, 40 kt, seed=42
grid = gen.build_grid_corners()    # 1500 kararlı köşe (tam çarpım)
mc = gen.build_monte_carlo(500)    # 500 tekdüze MC senaryosu
pool = gen.build_pool(2000)        # 1500 grid + 500 MC
```

CLI: `python -m scenarios.generator N` → N senaryoluk havuz üretip özet
yazar (grid/MC sayıları, arıza dağılımı, aralık denetimi).

| Çağrı | Davranış |
|---|---|
| `build_grid_corners()` | Tam çarpım: 5 hız × 5 yön × 4 kütle × 3 CG × 5 arıza = **1500** |
| `build_monte_carlo(count, seed=None)` | Tekdüze örnekleme; `seed=None` → `self.seed + 1` |
| `build_pool(total)` | Önce tam grid, kalan MC; `total < grid boyutu` → `ValueError` |
| `build_pool(total, small_ok=True)` | Duman testi: eşit dağılımlı grid alt kümesi + MC karışımı |

## Parametre Aralıkları

| Parametre | Grid köşeleri | Monte Carlo |
|---|---|---|
| Rüzgâr hızı (kt) | {0, 10, 20, 30, 40} | uniform 0–40 |
| Rüzgâr yönü (°) | {0 baş, 45, 90 yan, 135, 180 kuyruk} | uniform 0–360 |
| Kütle (kg) | kesir {0.0, 0.5, 1.0, 1.2} | uniform 6400–14400 |
| CG ofseti (m) | {−0.05, 0.0, +0.05} | uniform ±0.05 |
| Arıza türü | {none, engine, flap_gear, cg_shift, sensor_noise} | ağırlıklı: 40/20/15/15/10 % |
| Arıza şiddeti | 1.0 (none → 0.0) | uniform 0.1–1.0 (none → 0.0) |

Kütle kesri dönüşümü: `0.0 → boş ağırlık`, `1.0 → MTOW`, `>1.0 → MTOW × kesir`
(böylece `1.2 → MTOW+%20 aşırı yük`, plan.md §2 karar 6).

## Üretim Kuralları

- **Gust:** `min(wind_max_kt × 0.5, 0.15 × hız)` kt, tek ondalık.
- **Shear:** hız ≥ 15 kt → etkin; tepe irtifa **600 m** (plan.md §2 karar 5).
- **Başlangıç fazı:** `engine → approach|cruise`, `flap_gear → approach`,
  `cg_shift → takeoff|landing`, `sensor_noise → rastgele faz`; `none → cruise`
  (nötr varsayılan). Faz seçimi tohumlu `random` ile yapılır.
- **Kimlik:** `s{seed}-{index:06d}`; grid `seed`, MC `seed+1` kullanır —
  havuz içinde kimlikler hep tektir.
- **Determinizm:** aynı seed → birebir aynı havuz; MC çizim sırası sabittir
  (hız → yön → kütle → CG → şiddet → tür → faz).
- **Sözleşme:** `Scenario.to_dict()` alanları `contracts/scenario.schema.json`
  (A10, plan.md §14.3-2) ile birebir eşleşir; şema hazır olduğunda A10 testleri
  bunu doğrular.

## Tam Görev Profili (`scenarios.mission`)

plan.md §2 karar 3'ün "tam görev profili" motoru: kalkış → tırmanış →
seyir → alçalma → yaklaşma → iniş, F-16 ölçeğinde 6 faz, toplam
**760 sn ≈ 12,7 dk**.

| Faz | Süre (sn) | Hedef irtifa (ft) | Hedef hız (kt) | Değerlendirme kapısı | Rüzgâr zarfı (0-40 kt ölçekli) |
|---|---|---|---|---|---|
| KALKIS | 40 | 500 | 180 | `lateral_dev < 15 ft` | 40 kt (%100) |
| TIRMANIS | 120 | 22.000 | 350 | `vspeed > 500 fpm` | 32 kt (%80) |
| SEYIR | 300 | 22.000 | 450 | `alt_dev < 200 ft` | 24 kt (%60) |
| ALCALMA | 150 | 8.000 | 300 | `sink_rate < 3000 fpm` | 28 kt (%70) |
| YAKLASMA | 90 | 1.500 | 180 | `glim_slip < 5 deg` | 36 kt (%90) |
| INIS | 60 | 0 | 140 | `sink_rate < 600 fpm` | 40 kt (%100) |

Rüzgâr zarfı gerekçesi: kalkış/iniş %100 maruz (düşük hız, yer etkisi,
pist kenar boşluğu); tırmanış/alçalma %80/%70 (yüksek hız marjı pay
bırakır); yaklaşma %90 (glideslope hassasiyeti); seyir %60 (yüksek
irtifada gust genliği hız marjına karşı küçük kalır).

### Kullanım

```python
from scenarios.mission import (
    FULL_MISSION,
    MissionPhase,
    apply_wind_scale,
    gen_mission_scenarios,
    inject_phase,
)

pool = gen_mission_scenarios(200, seed=42)  # şema sözlükleri (profile=full_mission)
phase = apply_wind_scale(FULL_MISSION[0], 30.0)  # KALKIS: etkin rüzgâr 30.0 kt
record = inject_phase("full_mission", scenario_dict)  # şema 'profile' alanını yazar
```

- `apply_wind_scale(phase, wind_kt)`: faz zarfını mutlak rüzgârla ölçekler;
  `wind_kt` [0, 40] dışında `ValueError` yükseltir.
- `inject_phase(profile, scenario)`: donmuş sözleşmedeki `profile` alanını
  yazar; girdi sözlüğü değiştirmez, yeni sözlük döndürür.
- Kimlikler `m{seed}-{index:06d}`; MC alt havuzu `seed + 1` kullanır
  (generator kuralı); aynı seed aynı havuzu verir.

### Sözleşme Uyumu ve Bilinen Kısıtlar

- `scenario.schema.json` 1.0.0 profil bilgisini **yalnızca** `profile`
  enum string'i olarak taşır; faz-bazlı detay dizisi (phases/segments)
  **yoktur**. Bu nedenle 6 fazlı detay kodda (`FULL_MISSION`) yaşar ve
  tüketici (A4/A6) profili `scenarios.mission` üzerinden genişletir. Faz
  detayı alanı eklemek donmuş sözleşmeyi kırar (sürüm artışı + A1 onayı
  gerekir) — karar koordinatöredir.
- Şema `failure.onset_phase` enum'unda ayrı bir "descent" değeri yoktur;
  `PHASE_NAME_TO_ONSET_PHASE` ALCALMA'yı `cruise`a eşler.

## Profil Evrimi (`scenarios.mission.apply_profile_actions`)

A7 kök neden → aksiyon zincirinin **A3 bacağı**: `metrics.actions.recommend`
çıktısındaki `mission_profile` türü aksiyonlar artık bu modülde uygulanabilir
(A1'in evrim zinciri bu bacağı evvelce skip ediyordu). Gövde (A2) ve
otopilot (A5) aksiyonları burada uygulanmaz; gerekçeleriyle `skipped`
listesine düşer ve sahiplik yönlendirmesi sürer (sessiz kayıp yok).

```python
from metrics.actions import recommend
from scenarios.mission import apply_profile_actions, gen_mission_scenarios

actions = recommend({"root_causes": ["wind_shear"]})
result = apply_profile_actions(actions)            # taban: FULL_MISSION
pool = gen_mission_scenarios(3, profile=result.profile)  # evrilmiş profille
```

### Kurallar

| Kural | Değer |
|---|---|
| Uygulanan hedef | `approach.speed_margin_kt` → YAKLAŞMA fazının `speed_kt`'si |
| Adım | `yön × ağırlık × 5 kt` (birincil 0.90→4.5, destek 0.60→3.0, yardımcı 0.40→2.0) |
| Mutlak bant | `[40, 200] kt` — alt: havuzun 0-40 kt rüzgâr bandıyla tutarlılık (en güçlü havuz rüzgârı yaklaşma hızına erişemez); üst: 200 kt tavan (taban 180 + 20 kt pay) |
| Kırpım | Bant dışı istek sınıra kırpılır (`bound`="low"/"high", istenen≠uygulanan şeffaf); kırpım sıfır hareket üretirse aksiyon gerekçeyle `skipped` |
| Donmuşluk | Fazlar `dataclasses.replace` ile KOPYA üzerinde değişir; `FULL_MISSION` asla değiştirilmez |
| Skip gerekçeleri | Sahiplik dışı türler (gövde→A2, otopilot→A5, kütle→A2/A1), eşlenmeyen `mission_profile` hedefleri (ör. `engine_out.glide_profile`), ağırlık/yön ihlali, sıfır hareket |

Adım boyu gerekçesi: havacılık pratiğinde hız tamponları 5 kt
kademeleriyle konuşulur (Vref+5); shear enerji marjı tek nesilde bu
kademiyi aşmamalı, ağırlık (0-1) ise RCA önceliğini payın büyüklüğüne
çevirir.

### Sonuç Yapısı (`ProfileActionResult`, frozen)

| Alan | İçerik |
|---|---|
| `applied` | `ProfileAppliedAction` kayıtları: hedef, faz, yön, ağırlık, işaretli adım, `before/requested/after` (kt), `bound` |
| `skipped` | `ProfileSkippedAction` kayıtları: hedef + Türkçe gerekçe |
| `changed_phases` | Hızı gerçekten değişen fazların YENİ örnekleri (görev sırasını izler) |
| `profile` | Evrilmiş profilin tamamı — `gen_mission_scenarios(profile=...)`'a doğrudan verilir |

### `gen_mission_scenarios(count, seed=42, profile=None)`

- `profile=None` (varsayılan) → `FULL_MISSION`; mevcut çağrılar etkilenmez.
- Verilen profil doğrulanır: `MissionPhase` demeti, boş olamaz ve kanonik
  6 faz adını/sırasını taşımak zorundadır (`"full_mission"` enum sözü;
  `str`/tek faz reddedilir).
- **Sözleşme kısıtı (dürüstlük notu):** `scenario.schema.json` 1.0.0 faz
  detayını taşımadığı için kayıtlar profil sürümünden bağımsız kalır (bkz.
  "Sözleşme Uyumu ve Bilinen Kısıtlar"); evrilmiş fazlar tüketiciye
  (A4/A6) `scenarios.mission` üzerinden, A1 evrim zincirinin bağlantısıyla
  ulaşır. Kayıtlara faz-detay alanı eklemek donmuş sözleşmeyi kırar
  (sürüm artışı + A1 onayı gerekir).

## Doğrulama (repo kökünden)

```bash
python -m scenarios.generator 200
python -m scenarios.mission --demo
python -m scenarios.mission 50 --seed 7
python -c "from scenarios.generator import ScenarioGenerator; \
p = ScenarioGenerator().build_pool(1600); print(len(p)); print(p[0].to_dict())"
python -c "from metrics.actions import recommend; \
from scenarios.mission import apply_profile_actions; \
r = apply_profile_actions(recommend({'root_causes': ['wind_shear']})); \
print([(p.name, p.speed_kt) for p in r.changed_phases])"
```

Not: `build_pool(50)` grid boyutunun (1500) altında olduğu için spec gereği
`ValueError` yükseltir; küçük duman havuzu için `build_pool(50, small_ok=True)`
veya `build_monte_carlo(50)` kullanın.
