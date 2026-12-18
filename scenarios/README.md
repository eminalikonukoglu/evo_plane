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

Arıza profili (tür-faz ağırlıkları + şiddet bantları) için aşağıdaki
"Arıza Profili (`scenarios.failure_profile`)" bölümüne bakın.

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
| Arıza türü | {none, engine, flap_gear, cg_shift, sensor_noise} | `FailureDistribution`: none %40, kalan 4 tür eşit |
| Arıza şiddeti | 1.0 (none → 0.0) | tür bantı: engine 0.60–1.00, flap_gear 0.20–1.00, cg_shift 0.15–1.00, sensor_noise 0.25–1.00 (none → 0.0) |
| Başlangıç fazı | türün faz ağırlıklarından tohumlu çizim (none → cruise) | türün kritik-faz öncelikli ağırlıkları (aşağıda) |

Kütle kesri dönüşümü: `0.0 → boş ağırlık`, `1.0 → MTOW`, `>1.0 → MTOW × kesir`
(böylece `1.2 → MTOW+%20 aşırı yük`, plan.md §2 karar 6).

## Üretim Kuralları

- **Gust:** `min(wind_max_kt × 0.5, 0.15 × hız)` kt, tek ondalık.
- **Shear:** hız ≥ 15 kt → etkin; tepe irtifa **600 m** (plan.md §2 karar 5).
- **Başlangıç fazı:** türün `FailureDistribution` faz ağırlıklarına göre
  tohumlu çizim (aşağıdaki "Arıza Profili" bölümü); `none → cruise`
  (nötr varsayılan). Eski izinli-faz uniform seçimi arşivlenmiştir.
- **Kimlik:** `s{seed}-{index:06d}`; grid `seed`, MC `seed+1` kullanır —
  havuz içinde kimlikler hep tektir.
- **Determinizm:** aynı seed → birebir aynı havuz; MC çizim sırası sabittir
  (hız → yön → kütle → CG → arıza türü → faz → şiddet). **Kırılma notu:**
  arıza çizimi `FailureDistribution`'a taşındığı için aynı seed artık
  ESKİ havuzu birebir üretmez — kabul edilmiş değişiklik (aşağıda).
- **Sözleşme:** `Scenario.to_dict()` alanları `contracts/scenario.schema.json`
  (A10, plan.md §14.3-2) ile birebir eşleşir; şema hazır olduğunda A10 testleri
  bunu doğrular.

## Arıza Profili (`scenarios.failure_profile`)

plan karar 4'ün senaryo tarafı derinliği: arıza enjeksiyonunun **hangi
fazda** başlayacağı ve **hangi şiddette** örnekleneceği tek bir donmuş
dağılım nesnesinde (`FailureDistribution`) yaşar; `ScenarioGenerator`
(grid + MC) ve stratified üretim bu dağılımı kullanır. Şema alan seti
(``failure.{type, onset_phase, severity}``) aynen korunur — dağılım
yalnızca ÖRNEKLEME davranışını belirler.

### Başlangıç-faz ağırlıkları (kritik fazlar riskli)

| Tür | takeoff | climb | cruise | approach | landing | Gerekçe |
|---|---|---|---|---|---|---|
| engine | %15 | %30 | %25 | %20 | %10 | Motor kaybında tırmanışta enerji (irtifa+hız) marjı en dar; yaklaşmada glideslope + itki marjı; inişte flare kısa |
| flap_gear | %10 | %5 | %5 | %55 | %25 | Takım/flap konfigürasyon değişimi yaklaşma/iniştedir; kalkışta geri çekilememe sürükleme cezası |
| cg_shift | %25 | %20 | %10 | %25 | %20 | Düşük hız + yüksek hücum açısında trim yetkisi dar; seyirde yüksek hız kompanize eder |
| sensor_noise | %10 | %15 | %20 | %35 | %20 | Kapı hassasiyeti + hız marjı yaklaşmada en dar; seyirde uzun süre/birikim |

Not: şemada `onset_phase` enum'u 5 fazlıdır (`descent` yok);
`mission.PHASE_NAME_TO_ONSET_PHASE` ALCALMA'yı `cruise`a eşler ve alçalma
payı seyir/yaklaşma ağırlıklarına yansıtılmıştır.

### Şiddet bantları (A4 enjeksiyon semantiğine göre)

| Tür | Bant | Gerekçe (A4 `flight.py` davranışı) |
|---|---|---|
| engine | 0.60–1.00 | İtki tavanı `max(0.05, 1−sev)`; %60 altı kayıp otopilot itki marjıyla kompanize eder (profil bilgisi yok); 1.00 = tam kayıp |
| flap_gear | 0.20–1.00 | 0.3 eşiği altında takım normal iner; bant eşiğin hemen altına iner ki sınır davranışı da örneklensin |
| cg_shift | 0.15–1.00 | Elevator bias `0.08 × sev`; 0.15 altı bias komut payında kaybolur |
| sensor_noise | 0.25–1.00 | "Sigma bandı": gürültü = sabit sigma × severity; 0.25 altı kalibrasyon toleransı içinde etkisiz |

Eşlik sınırlaması: `max_concurrent_failures = 1` — **iki arıza aynı anda
olmaz** (tek arıza/senaryo, mevcut desen); şema `failure` nesnesi tek arıza
üçlüsü taşıdığından veri biçimi de bunu zorlar. Tür dağılımında `none` payı
%40 korunur; kalan olasılık 4 tür arasında eşit bölünür.

### API

```python
import random
from scenarios.failure_profile import (
    FailureDistribution,
    count_failure_cells,
    format_failure_matrix,
    gen_failure_stratified,
    sample_failure,
)

failure = sample_failure(random.Random(7))
# {'type': 'engine', 'onset_phase': 'climb', 'severity': 0.912}

records = gen_failure_stratified(40, seed=42)   # şema sözlükleri
print(format_failure_matrix(records))           # tür-faz matrisi (rapor)
matrix = count_failure_cells(records)           # {'engine': {'climb': 2, ...}}
```

- `sample_failure(rng)`: sözleşmeye-uygun failure sözlüğü çizer (tür → faz
  → şiddet sırasıyla; `none` → severity 0.0, faz cruise).
- `gen_failure_stratified(count, seed)`: tür-faz (4×5 = 20 hücre) dağılımını
  **EŞİT** dağıtmış senaryo seti — Tier-1 filtresinin arıza kapsaması için.
  Hücre seçimi diyagonal (Latin benzeri) dolaşımdır (`tür = index % 4`,
  `faz = (index // 4 + index % 4) % 5`): `count ≥ 20`'de tüm hücreler
  bire bir dolar, kısmi sayılarda her tür ve olabildiğince çok faz
  temsil edilir, `count > 20`'de hücre başına ±1 dengesi korunur.
  Gövde (rüzgâr/kütle/CG) MC zincirinden gelir; şiddet tür bandından ayrı
  tohum akışıyla çizilir. Kimlikler `f{seed}-{index:06d}`. Set arıza
  odaklıdır, `none` üretmez (temiz köşeler grid'in `none` hücreleridir).

### Determinizm kırılması (kabul edilmiş değişiklik)

Arıza çizimi eskiden üreticinin içindeydi (tür ağırlıklı 40/20/15/15/10,
izinli-faz uniform seçimi, şiddet uniform 0.1–1.0); artık
`FailureDistribution`'dan gelir. Eski zincir **arşivlenmiştir** ve aynı
seed eski havuzu birebir üretemez — bu bilinçli bir kabuldür: eski dağılım
faz-şiddet eksenlerinde bilgi yoksunu (uniform) idi; bantlı/stratified yeni
taban Tier-1 filtresinin arıza kapsamasını gerçek olarak iyileştirir.
Gerekçe `failure_profile` modül docstring'indedir; karar koordinatöre
raporlanmıştır. Özel bir dağılım gerektiren çağrılar için:
`ScenarioGenerator(..., failure_distribution=FailureDistribution(...))`.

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

## Tier-2 Önceliklendirme (`scenarios.tier2_priority`)

plan.md §10 bilinen riskler madde 2'nin senaryo tarafı önlemi: 30–50k
gerçek PX4 SITL koşusu (plan.md §2 karar 19) 16 GB RAM'de nesil süresini
uzatabilir; Tier-1 (hızlı PX4 ikizi) havuzu eledikten sonra Tier-2'nin
dar bütçesi **sınırda/bilgilendirici** senaryolara harcanır (plan.md §4
huni: "sınırda kalanlar" gerçek SITL'e gider). Bütün fonksiyonlar
deterministiktir; rastgelelik yalnızca eşitlik bozmada ve tohumludur.

### Aşırılık skoru (`score_scenario`)

Skor 0..1'dir ve bileşen girdileri arttıkça monoton artar (0 = köşe
değil, 1 = tam sınırda). Bileşenler `PriorityWeights` (donmuş) ile
ağırlıklandırılır:

| Bileşen | Formül | Ağırlık | Gerekçe (kaynak hizalı) |
|---|---|---|---|
| rüzgâr | `speed_kt / 40` | 0.20 | 0–40 kt bandın üst bölgesi lateral dar kapıyı ve shear enerjisini vurur (plan karar 5). Gust ve shear hızı monoton izlediğinden ayrı terim yoktur; yön döngüsel olduğundan aşırılık ekseni değildir |
| aşırı yük | `(mass − 6400) / 8000` | 0.15 | Boş ağırlık→MTOW+%20 bandında lineer; MTOW üstü alt bandı ölçeğin üst %30'una denk gelir (plan karar 6; çapalar `ScenarioGenerator` varsayılanları) |
| arıza şiddeti | `severity × tür kritikliği` | 0.35 | En güçlü tek sinyal: A4 enjeksiyon bantlarının alt ucundan itibaren etki kompanize edilemez (engine 1.00, cg_shift 0.95, flap_gear 0.90, sensor_noise 0.80; `flight.py` semantiği SALT-okundu) |
| görev fazı kritikliği | `PHASE_CRITICALITY[faz]` | 0.30 | `mission.FULL_MISSION` rüzgâr zarf payları (SALT): takeoff/landing 1.00, approach 0.90, climb 0.80, cruise/descent 0.70. `none` senaryoda bileşen 0.0'dır (temiz köşe dibe düşer) |

```python
from scenarios.failure_profile import gen_failure_stratified
from scenarios.tier2_priority import (
    coverage_report,
    format_coverage,
    score_scenario,
    select_for_tier2,
)

pool = gen_failure_stratified(40, seed=42)          # 4×5 = 20 hücre, hücre başına 2
report = select_for_tier2(pool, budget=12, seed=42)  # SelectionReport (frozen)
print(report.summary())
print(format_coverage(coverage_report(list(report.selected), pool)))
score = score_scenario(pool[0])                      # tek senaryo skoru (0..1)
```

### Seçim stratejisi (`select_for_tier2`)

1. **Hücre garantisi:** havuzda bulunan her tür-faz hücresi (4 arıza
   türü × 5 faz = 20 hücre; `gen_failure_stratified` matrisiyle uyumlu)
   en iyi üyesiyle temsil edilir; hücreler en iyi üye skoruna göre
   önceliklenir. Bütçe 20 hücrenin altındaysa kapsanamayanlar raporda
   DÜRÜSTÇE listelenir (sessiz kayıp yok).
2. **Skor doldurması:** kalan bütçe, seçilmemişlerin skor sırasıyla
   doldurulur; eşit skor gruplarının iç sırası tohumlu RNG ile karılır.
3. **Eşitlik bozma RNG:** aynı havuz + bütçe + seed → birebir aynı
   seçim (final sıra skor sırası, eşitlikte kimlik).

`none/cruise` (ve şema 1.1.0'ın opsiyonel `descent` fazı) hücresi
garanti evreni dışındadır: temiz köşe Tier-2 bütçesini harcatmamalı,
bu üyeler yalnız skor sırasıyla girebilir. Seçim raporu
(`SelectionReport`, frozen): `selected` (skor sırasında) +
`selected_scores` + `guaranteed_ids` (hücre garantisi) + `rejected`
(`RejectionEntry`: kimlik, skor, Türkçe gerekçe) + bütçe/seed/havuz
özeti. `coverage_report(selected, pool)` JSON-uyumlu sözlük döndürür:
hücre kapsama oranı, kapsanmayan hücreler, seçim matrisi ve skor
dağılım özeti (min/p25/medyan/p75/maks/ortalama).

**Gerçek örnek çıktı** (`gen_failure_stratified(40, seed=42)` →

`select_for_tier2(budget=12, seed=42)`; bütçe < 20 hücre olduğundan
kapsama bütçeyle sınırlıdır):

```text
Tier-2 secim raporu: havuz=40 butce=12 seed=42
secilen=12 (hucre garantisinden=12, skor doldurmadan=0) red=28
hucre kapsamasi: 12/20; kapsanmayan=8
skor (secilen): min=0.7013 orta=0.7509 maks=0.8775 ort=0.7555
ust 3: f42-000036=0.8775, f42-000024=0.8151, f42-000038=0.7873

hucre kapsama: 12/20 (%60.0); havuzda bulunan hucre=20
kapsanmayan: flap_gear/climb, flap_gear/cruise, cg_shift/cruise, cg_shift/approach, sensor_noise/climb, sensor_noise/cruise, sensor_noise/approach, sensor_noise/landing
secim matrisi (sayilar secilen adedi):
tur\faz        takeoff     climb    cruise  approach   landing
engine              1         1         1         1         1
flap_gear           1         0         0         1         1
cg_shift            1         1         0         0         1
sensor_noise        1         0         0         0         0
skor (secilen): min=0.7013 p25=0.7157 orta=0.7493 p75=0.7787 maks=0.8775 ort=0.7555
```

Bütçe hücre sayısına ulaşınca tam kapsama garanti edilir
(`budget=25` → 20 hücre garantisi + 5 skor doldurma):

```text
Tier-2 secim raporu: havuz=40 butce=25 seed=42
secilen=25 (hucre garantisinden=20, skor doldurmadan=5) red=15
hucre kapsamasi: 20/20
skor (secilen): min=0.4719 orta=0.7080 maks=0.8775 ort=0.6941
ust 3: f42-000036=0.8775, f42-000024=0.8151, f42-000038=0.7873
```

### CLI köprüsü

`generator` CLI'sı havuzu `build_pool`'dan besler
(`--tier2-select` verilince havuz özeti yerine seçim + kapsama raporu
yazılır):

```bash
python -m scenarios.generator 40 --tier2-select 12 --seed 42
```

```text
Tier-2 secim raporu: havuz=40 butce=12 seed=42
secilen=12 (hucre garantisinden=12, skor doldurmadan=0) red=28
hucre kapsamasi: 12/20; kapsanmayan=2
skor (secilen): min=0.5581 orta=0.7550 maks=0.8566 ort=0.7356
ust 3: s43-000004=0.8566, s42-000751=0.8550, s42-000767=0.8350

hucre kapsama: 12/20 (%60.0); havuzda bulunan hucre=14
kapsanmayan: engine/climb, engine/cruise, flap_gear/climb, flap_gear/cruise, cg_shift/takeoff, sensor_noise/takeoff, sensor_noise/climb, sensor_noise/landing
secim matrisi (sayilar secilen adedi):
tur\faz        takeoff     climb    cruise  approach   landing
engine              1         0         0         1         1
flap_gear           1         0         0         1         1
cg_shift            0         1         1         1         1
sensor_noise        0         0         1         1         0
skor (secilen): min=0.5581 p25=0.6193 orta=0.7512 p75=0.8240 maks=0.8566 ort=0.7356
```

Not: `build_pool(40, small_ok=True)` havuzu 20 grid alt kümesi + 20 MC
karışımıdır ve yalnız 14 hücre içerir; kapsama evreni yine 20 hücredir
ve rapor havuzda hiç bulunmayan hücreleri de dürüstçe gösterir
(`pool_cells_present=14`). Tier-2 bütçe planı Tier-1 filtresi çıktısı
üzerinden beslendiğinde (sınırda kalanlar) aynı çağrı doğrudan
kullanılır.

### Determinizm

Aynı havuz + bütçe + seed seçimini birebir üretir (doğrulandı: iki
koşumun `selected`, `selected_scores` ve `rejected` alanları aynı);
`score_scenario`/`score_components` rastgelelik içermez.

## Doğrulama (repo kökünden)

```bash
python -m scenarios.generator 200
python -m scenarios.mission --demo
python -m scenarios.mission 50 --seed 7
python -c "from scenarios.failure_profile import gen_failure_stratified, format_failure_matrix; \
r = gen_failure_stratified(12); print(format_failure_matrix(r))"
python -c "from scenarios.failure_profile import gen_failure_stratified; \
from scenarios.tier2_priority import coverage_report, format_coverage, select_for_tier2; \
p = gen_failure_stratified(40, seed=42); r = select_for_tier2(p, budget=12, seed=42); \
print(r.summary()); print(format_coverage(coverage_report(list(r.selected), p)))"
python -m scenarios.generator 40 --tier2-select 12 --seed 42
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
