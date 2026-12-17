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

## Doğrulama (repo kökünden)

```bash
python -m scenarios.generator 200
python -c "from scenarios.generator import ScenarioGenerator; \
p = ScenarioGenerator().build_pool(1600); print(len(p)); print(p[0].to_dict())"
```

Not: `build_pool(50)` grid boyutunun (1500) altında olduğu için spec gereği
`ValueError` yükseltir; küçük duman havuzu için `build_pool(50, small_ok=True)`
veya `build_monte_carlo(50)` kullanın.
