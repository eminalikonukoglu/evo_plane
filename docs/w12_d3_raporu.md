# W12 D3 (Evrim Döngüsünü Birleştir) — A5 Doğrulama ve Entegrasyon Raporu

Tarih: 2026-12-23 · Dal: `w12-onarim` · Taban: `12d0bc2` (D2 kapandı) + D3 çalışma ağacı
Plan: [w12_duzeltme_plani_5_ajan.md](w12_duzeltme_plani_5_ajan.md) §3–§5 D3 + **KAPI 3** + §8–§9
Önceki raporlar: [w12_d2_raporu.md](w12_d2_raporu.md) · [w12_d1_raporu.md](w12_d1_raporu.md)

> **Durum:** D3 kod birleştirmesi (A4) + seçim kalibrasyonu tamam; A5 pin güncellemeleri,
> sahte-fonksiyonlu döngü testleri (`tests/test_w12_d3_loop.py`, 34 test), doküman ve tam paket
> doğrulaması yapıldı. **Gerçek 5 nesillik KAPI 3 koşusu koordinatörce başlatılacak** (komut §5);
> KAPI 3 tablosu ölçümden sonra doldurulacak notuyla bırakıldı. Gerçek 1 nesillik duman
> (`artifacts/w12_d3_smoke`, kalibrasyon öncesi) ve kalibrasyon sonrası yeniden değerlendirme
> kanıtı §2'dedir.

## 1. Ne değişti (özet)

### A4 — Yeni nesil akışı (`orchestrator/w12_loop.py`, `w12_cma.py`, `workers.py`, `run0.py`, `multigen.py`, `cli.py`)

- **`w12_loop.py::run_w12_generations(n_generations=2, count=20, base_seed=43,
  max_minutes=30.0, out_root=None, *, resume=False, layout="conventional", workers=None,
  synth_workers=None, cruise_speedup=1.0, propose_fn=None, screen_fn=None,
  synthesize_fn=None, run_fn=None)`** — `--strategy w12` (CLI varsayılanı).
  - **16 aday/nesil** (`CANDIDATES_PER_GENERATION=16`): **8 CMA-ES** (`CMA_CANDIDATES=8`;
    `W12CmaEs`, λ=8, μ=4, σ0=0.25, `[0,1]^10` kırpım, başlangıç ortalaması şampiyonun normalize
    genleri) + **4 arşiv/elit** (`ARCHIVE_CANDIDATES=4`; arşivdeki en iyi adaylara
    `ELITE_MUTATION_SIGMA=0.08` tohumlu mutasyon; arşiv boşsa `archive_fill="cma"` ile CMA
    dolgusu) + **4 çeşitlilik** (`DIVERSITY_CANDIDATES=4`; tohumlu LHS + `DIVERSITY_MIN_DISTANCE=0.75`
    Öklid, en fazla 60 deneme). Tohumlar `derive_seed(base_seed, g, purpose)` (sha256; süreç
    bağımsız). 10 gen: `W12_GENE_KEYS` = `wingspan_m, wing_area_m2, sweep_deg, taper,
    tip_twist_deg, camber, thickness, tail_volume_ratio, cg_fraction, control_surface_scale`
    (`W12_GENE_BOUNDS` normalizasyon kutusu).
  - **Öneri/ekran:** her aday `propose_airframe(parent=şampiyon aircraft_def, genes, max_step=0.10)`
    → `ok=False` → `propose_failed`; ardından `screen_definition(cand_def)` → `ok=False` →
    `screen_failed`. Aynı tanım parmak izi (`aircraft_fingerprint`: `aircraft_id`/`generation`
    hariç kanonik sha256) çakışırsa tohumlu gen jitter'ı (`JITTER_SIGMA=0.03`) ile **bir kez**
    yeniden önerilir; hâlâ çakışıyorsa `duplicate_fingerprint` (uçmaz).
  - **Sentez:** kalan her adaya `synthesize_autopilot(cand_def, DEFAULT_AUTOPILOT_DEF,
    seed=synth_seed)`; `synth_seed = 1000 + ((g·40 + j·3) mod 300)` → **1000–1299** bandı (16
    adayda tekil; A2 ayar havuzu 1000–1299; eval 1500+g ve onay 5000+ ile çakışmaz).
    `ProcessPoolExecutor` ≤ **8** işçi (`resolve_synth_workers`: `W12_SYNTH_WORKERS` /
    `EVO_WORKERS` / `resolve_workers()`, 8 ile sınırlı); `synth_workers=1` ya da `synthesize_fn`
    verilirse seri. `ok=False` → `synth_failed` (istisna değilse `errors`'a girmez).
  - **Finalistler (4):** sentezi `ok` adaylar `objective.selected` (küçük iyi) + `margins.ok` +
    indeks sırasıyla; ilk 4 finalist, kalanlar `not_in_top4`.
  - **Değerlendirme:** `eval_seed = 1500 + g`; `gen_mission_scenarios(count, eval_seed)` bir kez
    üretilir (CRN) ve şampiyon + 4 finalist aynı havuzda
    `run0.run_generation(..., use_twin_commands=True, write_telemetry=False,
    write_snapshot=False, screen=False, workers=workers, cruise_speedup=..., complete_event=None,
    failed_event="w12_run_failed", error_label="W12 uçuş koşumu")` ile koşulur. Varsayılan
    `count=20` → 5×20 = **100 uçuş**/nesil. Her finalist için `evaluate_promotion(cand_rows,
    champ_rows, candidate_meta={"empty_kg": ..., "score_version": "w12-v1"},
    incumbent_meta=...)` (20 çift).
  - **Umut veren + onay:** umut veren = `safety.ok` ve `veto_reasons` boş VE
    (`fuel_delta_kg_per_nm < 0` ya da `pareto.candidate_dominates is True`); en iyisi (en düşük
    yakıt deltası, beraberlikte en düşük `empty_kg`, sonra aday sırası) onaya gider.
    1. havuz `confirm_seed = 5000 + 15·g` (250 çift = 500 uçuş; aday + şampiyon aynı 250
    senaryoda) → `evaluate_promotion` (**`n_flights` verilmez**; 250 çift); `need_more` ve
    `next_n == 500` → 2. havuz `confirm_seed + 7` (+250 çift) → 500 çiftlik birleşik havuzla
    yeniden değerlendirme → `promoted` / `held` (500'de hâlâ `need_more` ise `held` güvenlik
    ağı). `promoted` → şampiyon güncellenir; `held` / umut veren yok → şampiyon sabit.
  - **Katkı ayrıştırması:** nesilin en iyi finalisti (onaya giden ya da `_best_finalist`)
    için aynı `eval_seed` havuzunda 2 ek koşum (2×`count` = 40 uçuş):
    `airframe_only` = aday gövde + `DEFAULT_AUTOPILOT_DEF`, `autopilot_only` = şampiyon gövde
    (terfi öncesi) + aday otopilot; ayrıca `combined` (finalistin değerlendirmesi) ve `champion`.
    Bloklar: `n_flights, full, partial, failure, full_rate, fuel_per_nm_kg,
    td_speed_error_abs_median_kt, max_g_land_p90, safety_ok, vetoes`. Diğer finalistlerde
    `attribution` yalnız `combined` + `None` blokları.
  - **CMA-ES güncellemesi:** yalnız kendi 8 örneğiyle `tell` (küçük iyi uygunluk: uçan + güvenlik
    geçti + yakıt deltası → `fuel_rel_delta`; güvenlik geçti yakıtsız → 1.0; vetolu →
    `10 + 0.1·kod sayısı`; uçuş hatası 50; finalist değil 75; sentez başarısız 100; ekran reddi
    200; öneri başarısız 300). Arşiv/çeşitlilik adayları CMA dağılımını güncellemez.
  - **Arşiv:** terfide eski şampiyon + bu neslin güvenliği geçen finalistleri; parmak izi
    tekilleştirme (daha iyi skor günceller, `promoted` bayrağı birleşir), `ARCHIVE_MAX=24`,
    skor küçük iyi. Kayıt: `{fingerprint, genes, x, aircraft_def, autopilot_def, gen,
    eval_full_rate, fuel_per_nm_kg, empty_kg, promoted, score}` (rapor özetinde tanımlar yok).
  - **Sabit aksiyon tablosu yön vermez:** eski `evolve_generation` aksiyon/morf/gradyan/keşif
    mekanizması kullanılmaz; `actions_info` / `actions_coverage` (`used_for_direction: False`)
    yalnız bilgi. **Aile nişi:** `niches.conventional{champion, archive, generations}`; D3'te
    yalnız `layout="conventional"` (diğer layout `ValueError`).
  - **Durum/rapor/olaylar:** `<root>/w12_state.json` (`schema="w12_state/1"`,
    `schema_version=1`, `strategy="w12"`, `score_version="w12-v1"`, `params` (n_generations,
    count, base_seed, max_minutes, layout, cruise_speedup), `next_generation`, `cma{mean,sigma,
    C,pc,ps,generation,dim,lambda,mu}`, tam `archive`, `champion` (tam tanımlar +
    `promotion_history`), `champion_history`, `generations`, `errors`, `flights_total`,
    `flight_budget`, `flight_budget_breakdown{base,attribution,confirm}`, `seen_aircraft_fps`,
    `distinct_airframes_flown`, güvenlik sayaçları, `stopped_reason`, `elapsed_s`, `niches`;
    her nesil sonunda + hata sonrası atomik); `<root>/w12_report.json`
    (`schema="w12_report/1"`, `strategy`, `score_version`, `params`, `n_planned`, `completed`,
    `failed`, `next_generation`, `resumed`, `stopped_reason` (`completed|time_budget|base_failed`),
    `errors[]`, `safety_pass_rate`, `safety_finalists{total,passed}`, `distinct_airframes_flown`,
    `distinct_airframe_fingerprints`, `flights_total`, `flight_budget`,
    `flight_budget_breakdown`, `elapsed_s`, `champion{...aircraft_def, autopilot_def,
    promotion_history}`, `champion_history`, `archive`, `niches`, `actions_info`,
    `actions_coverage`, `generations[]` (adaylar 16, `counts`, `finalist_ids`, `promising`,
    `selected_candidate_id`, `confirmation{trigger, pools[], final, decision, raw_decision,
    flights, reason}`, `promoted`, `champion_before/after`, `attribution`, `timings`,
    `flights`, `flight_budget_breakdown`, `score_version`, `strategy`), `state_path`,
    `report_path`, `events_path`); `<root>/w12_events.jsonl` (`gen_started`,
    `candidate_screened`, `candidates_synthesized`, `finalists_flown`, `confirm_started`,
    `confirm_done`, `promotion`/`held`, `gen_completed`, `stopped` — her kayıtta
    `score_version="w12-v1"` + `strategy="w12"`).
  - **Resume:** `resume=True` → `w12_state.json` yoksa `FileNotFoundError`
    ("w12_state.json bulunamadı"), bozuksa `ValueError` ("okunamadı/bozuk"); `strategy`/
    `score_version`/`schema`/`schema_version` uyumsuzluğu, eksik zorunlu alan, bozuk `cma`/
    `champion`/`params` açık `ValueError`/`TypeError`; **state parametreleri çağrı argümanlarına
    üstündür**; terminal durumda (`completed`/`base_failed`) yeni iş yapmaz, raporu yeniden
    yazar; `time_budget` taze bütçeyle sürer. `max_minutes` nesil sınırında denetlenir.
  - **Bütçe:** nesil başına taban `5×count` (varsayılan 100) + atıf `2×count` (40) + onay
    `0/500/1000` (250/500 çift); `flights_total`, `flight_budget` ve kırılım rapor/state'te.
- **`w12_cma.py`:** saf numpy (μ/μ_w, λ)-CMA-ES; `sample/ask/tell/to_dict/from_dict`;
  tohum çağıranda (`random.Random`); [0,1] kırpım; σ ∈ [1e-4, 1.0]; durum JSON turu.
- **`workers.py::resolve_workers(workers=None)`:** açık değer (pozitif tamsayı, aynen) →
  `EVO_WORKERS` (pozitif tamsayı) → `max(1, cpu_count − 4)`. `run0.run_generation(...,
  workers=None)` / `evolve_generation(..., workers=None)` varsayılanı `min(count,
  resolve_workers())`; `WORKERS_CEILING=5` yalnız tarihsel sabit (üst sınır değil).
  `multigen.run_generations(..., workers=None)` tüm alt çağrılara aktarır; rapora
  `strategy="legacy"`, `score_version="w10-v1"` ekler.
- **CLI (`cli.py`):** `run-gens --strategy {w12, legacy}` (varsayılan **w12**), `--workers`;
  w12'de `--layout` yalnız `conventional`; `--no-paired` / `--init-from` / `--base-fallback`
  açık hata (çıkış 2); `--no-early-stop` yok sayılır (stderr notu); `--dry-run` W12 planını
  basar (dosya yazmaz); `status --root` `w12_state.json` / `w12_report.json` varsa W12 özetini
  basar (strateji, score_version, tamamlanan/planlanan, şampiyon, son nesil kararları,
  uçuş/bütçe, uçan farklı gövde, durum). `base_failed` çıkış kodu 2.

### A4 — Seçim kuralı kalibrasyonu (`orchestrator/selection_w12.py`; `SCORE_VERSION="w12-v1"` kaldı)

Gerçek 1 nesillik duman koşusu (aşağıda §2) iki kuralın kalibre edilmemiş olduğunu gösterdi;
`w12-v1` sürümü değiştirilmedi, yalnız iki güvenlik maddesi gerçek A1 özetleriyle düzeltildi:

1. **`inis_g_ihlali` — YALNIZ mutlak eşik:** aday `max_g_land` p90'ı (2. en yüksek; geçerli
   değer yoksa `max_g` yedeği) **> 3.0 G** ise veto. "Şampiyonun p90'ının üstünde olmak" artık
   veto değil, yalnız bilgi alanı `relative_above` (check'te `rel_violation` kaldırıldı;
   `abs_violation`, `relative_above`, `missing`). Gerekçe: plan §5 D2 A4 yalnız "iniş G'si en
   çok 3,0" der ve W10 kuralı da mutlaktır; 20 çiftlik değerlendirmede p90 örneklem gürültüsüyle
   ±0,1–0,2 G oynayabiliyor (aday 2,12 vs şampiyon 1,98 — ikisi de 3,0'ın çok altında).
2. **`hiz_takibi_yetersiz` — göreli +%10 + KOŞULLU mutlak 25 kt tavanı:** göreli kural her
   durumda: aday medyanı `> 1.10 × şampiyon medyanı` (iki tarafta da medyan varsa). Mutlak
   25 kt tavanı **yalnız şampiyonun medyanı da ≤ 25 kt ise** uygulanır (`abs_cap_applies`
   alanı); şampiyon kendi tabanıyla tavanı aşıyorsa (gerçek uçuşlarda `speed_track_rms_kt`
   ~98–117 kt; şampiyon ~107,6 kt) tavan devre dışı kalır, göreli koşul geçerli olur. Şampiyonda
   metrik yoksa eski davranış: yalnız aday > 25 kt. Gerekçe: koşulsuz tavan, şampiyonun kendisi
   dahil profildeki tüm adayları veto ediyordu; 25 kt hedefi `MAX_SPEED_TRACK_RMS_KT` sabiti
   olarak duruyor, koşulu veriyle ölçüldü. `thresholds` bloğuna
   `landing_g_relative_is_veto: False`, `speed_track_abs_cap_requires_incumbent_within_cap: True`
   eklendi; `_veto_detail_lines` metinleri `relative_above=` / `tavan uygulanır=` gösterir.

### A5 — Doğrulama altyapısı (bu dalga)

- **Pin güncellemeleri** (§3 tablo): `test_run0.py` (işçi çözümü), `test_cli.py` (legacy
  çağrılarına `--strategy legacy`, parser pinleri), `test_w11_integration.py` (legacy layout
  testi), `test_w12_d2_selection.py` (kalibrasyon pinleri + yeni koşullu tavan testleri),
  `test_multigen.py` / `test_w10_morph.py` (düşük çekirdekli CI'da da işçi pinleri için
  `EVO_WORKERS`).
- **Yeni `tests/test_w12_d3_loop.py`** (KAPI 3 düzeltmesiyle **34 test** — D3 ilk teslimde 27;
  sahte fonksiyonlarla ~1 dk; §5 "Düzeltme" ve aşağıdaki not): akış/sıra,
  `run_fn` çağrı sözleşmesi (CRN, slim bayraklar, işçi), eleme yolları (propose/screen/synth/
  duplicate + jitter/flight_error/base_failed), onay kademesi (250→500, 250'de doğrudan
  promoted/held, no_promising, `evaluate_promotion` çağrı sözleşmesi: 20/20/20/20 + 250 + 500
  satır, meta `{empty_kg, score_version:"w12-v1"}`, `n_flights`/`max_pairs` kwarg'ı YOK,
  bütçe 100/40/0-500-1000),
  attribution 4 blok + diğerlerinde yalnız combined + atıf hata yolu, arşiv `_archive_add`
  (tekilleştirme/sıralama/24 tavan), aday genom örnekleme (8+4+4, arşiv dolgusu, mutasyon),
  `W12CmaEs` sözleşmesi, determinizm (iki taze koşu), resume (kesintisizle aynı; terminal resume
  iş yapmaz; eksik/bozuk/yanlış sürüm hataları; state parametreleri argümana üstün;
  `max_minutes` → `time_budget` + resume), parametre doğrulama, `resolve_workers` /
  `resolve_synth_workers`, CLI (w12 dry-run, açık hatalar, legacy yönlendirmesi, sahte w12
  koşumu + `base_failed` çıkış 2, `--resume` eksik state → çıkış 2 + "w12_state.json
  bulunamadı", `status --root` w12 özeti state-only / state+report / report-only), sürüm
  engeli (`ensure_compatible_score_version("w10-v1","w12-v1")` → `ValueError`; w12
  report/state/events her kayıtta `w12-v1`/`w12`; legacy stub koşu raporu
  `strategy="legacy"`, `score_version="w10-v1"` + `workers` aktarımı).
- **Bu rapor** + `CHANGELOG.md` `[Unreleased] — W12 D3` + `README.md` w12 komut örneği.

## 2. Kalibrasyon gerekçesi ve duman verisi

### 2.1 Gerçek 1 nesillik duman koşusu (kalibrasyon ÖNCESİ; `artifacts/w12_d3_smoke`)

Komut: `python -m orchestrator.cli run-gens --strategy w12 --n 1 --count 20 --seed 43
--root artifacts\w12_d3_smoke --max-minutes 0` → çıkış 0, rapor `elapsed_s` **479,47 s**
(propose 54,15 + screen 0,01 + sentez 280,32 (16 aday, 8 işçi, 2 dalga; 16/16 ok) + eval
103,01 (100 uçuş) + atıf 41,24 (40 uçuş) + onay 0). 140/140 uçuş, 0 hata, **5 farklı gövde**,
4 finalist (objective 155,48 / 156,99 / 176,89 / 182,45), CMA σ 0,25 → 0,2319, arşiv boş
(güvenlik geçen finalist yok, terfi yok), şampiyon taban (`gen_000`, 19/20 full + 1 partial,
yakıt 3,22269 kg/nm, |td hata| medyanı 57,59 kt, G p90 1,9787). Eski kurallarla güvenlik
**0/4**, umut veren yok → onay yok, `held`.

Şampiyon gövde/otopilotun değerlendirmesi (duman `attribution`): `combined` c03 20/20 full,
yakıt 3,161185, td 4,35 kt, G p90 2,1199; `airframe_only` (gövde yalnız) 9/20 full, yakıt
3,111055, td 44,04 kt, G p90 3,8274; `autopilot_only` (otopilot yalnız) 20/20 full, yakıt
3,280655, td 7,055 kt, G p90 2,3089 — yani gövde değişikliği tek başına güvenli değil,
otopilot sentezi birlikte gerekli (birlikte tasarım kanıtı yönünde).

### 2.2 Kalibrasyon SONRASI yeniden değerlendirme (`recheck_selection.json`, A4 scratch)

Aynı 20 çiftlik duman satırları güncel `evaluate_promotion` ile yeniden değerlendirildi
(girdi satırları ve şampiyon değişmedi; yalnız iki güvenlik maddesi kalibre):

| Aday | Full | Eski vetolar | Yeni vetolar | Güvenlik | Umut | Karar | Yakıt Δ (kg/nm) | Rel | GA %95 | G p90 aday / şampiyon |
|---|---|---|---|---|---|---|---|---|---|---|
| `g000-c01` | %15 | crash, hard_landing, temas, hız | crash, hard_landing, temas | ✗ | hayır | held | +0,15877 | +5,11% | [+0,15313, +0,16691] | 1,646 / 1,9787 (abs yok; relative_above yok) |
| `g000-c15` | %30 | crash, hard_landing, temas, hız | crash, hard_landing, temas | ✗ | hayır | held | +0,17939 | +5,30% | [+0,17414, +0,18440] | 1,4849 / 1,9787 |
| **`g000-c03`** | **%100** | **inis_g_ihlali, hız** | **— (yok)** | **✓** | **evet** | **need_more → 250** | **−0,05843** | **−1,76%** | **[−0,06571, −0,05161]** | 2,1199 / 1,9787 (**abs yok; relative_above True**) |
| `g000-c09` | %50 | crash, hard_landing, inis_g, temas, hız | crash, hard_landing, inis_g, temas | ✗ | hayır | held | +0,23501 | +7,69% | [+0,21775, +0,24660] | **3,6441** / 1,9787 (abs=True) |

- **Güvenlik geçen: 0/4 → 1/4** (`c03`); **umut veren: [] → [`g000-c03`]**; c03 için onay
  tetiklenir (20 çiftlik ön değerlendirme `need_more`/250 → gerçek onay 250 çift = 500 uçuş).
- Ayrıntı `c03`: `td_speed_error_abs_median_kt` 4,35 kt (temas oranı düşüşü yok); hız takibi
  aday 101,967 vs şampiyon 107,609 kt (göreli sınır 118,3699; `abs_cap_applies=False`,
  `rel_violation=False`, `abs_violation=False`, `status="ok"`); iniş G'si p90 2,1199 vs
  1,9787 (`abs_violation=False`, `relative_above=True`, `violated=False`, `status="ok"`).
- `c01`/`c15`: hız takibi vetosu kalktı (99,96 / 99,61 ≤ 118,37; tavan devre dışı) ama
  crash + hard_landing + temas hızı vetoları sürüyor → held. `c09`: mutlak G 3,6441 > 3,0
  olduğu için `inis_g_ihlali` **hâlâ veto** (mutlak eşik korunur).
- 9 sınır kontrolü (A4 `recheck_selection.json::edge_checks`) hepsi True:
  `g_relative_above_not_veto`, `g_absolute_still_veto`, `speed_rel_boundary`,
  `speed_abs_cap_when_incumbent_ok` (24 → 25,8 abs veto, rel yok),
  `speed_cap_disabled_when_incumbent_above_cap` (107,6 → 102 veto yok, `abs_cap_applies=False`),
  `speed_relative_still_veto_above_cap` (107,6 → 130 yalnız göreli),
  `speed_incumbent_missing_abs_only`, `speed_candidate_missing_veto`,
  `speed_cap_at_incumbent_25` (25,0 → 25,5 abs veto).

**Dürüst not:** Kalibrasyon sonuç görüldükten sonra eşik gevşetme değildir: `inis_g_ihlali`
plan §5 D2 A4 ve W10 kuralındaki mutlak "≤ 3,0 G" şartına döndürüldü; `hiz_takibi_yetersiz`
mutlak 25 kt tavanı korunup yalnız "şampiyon da tavanı sağlıyorsa" koşuluna bağlandı (göreli
+%10 her durumda geçerli). Gerçek A1 özetlerindeki `speed_track_rms_kt` ~100 kt değerinin
nedeni (profil hız hedefleriyle uçulan hız arasındaki fark) A1'in metrik tanımıdır; D4 öncesi
A1 ile netleştirilmesi önerilir (§6).

## 3. Pin değişiklikleri tablosu

| Dosya: satır / test | Eski pin | Yeni değer | Gerekçe |
|---|---|---|---|
| `tests/test_run0.py:283-300` `test_mini_generation_caps_workers_at_ceiling` | `workers == 5` (sabit `WORKERS_CEILING`) | `EVO_WORKERS=5` monkeypatch → `workers == 5`; yeni `test_mini_generation_default_workers_follow_resolve_workers` (`EVO_WORKERS=9` → 9) ve `test_generation_explicit_workers_kwarg` (`workers=3` → 3) | W12 D3: `workers = min(count, resolve_workers())`; 5 tavanı kalktı |
| `tests/test_run0.py:184-196, 252-264` (mevcut testler) | `count=3` → `workers == 3` ortam verilmeden | `monkeypatch.setenv("EVO_WORKERS", "8")` eklendi (pin değerleri aynı: 3) | Düşük çekirdekli CI'da (`cpu−4 ≤ 0` → 1) pin ortamdan bağımsız kalsın |
| `tests/test_multigen.py:587-620` `test_pool_count_and_seed_chain_per_generation` | `workers == 4` (yorum: `min(count, WORKERS_CEILING)`) | `EVO_WORKERS=8` + `workers == 4` (yorum `min(count, resolve_workers())`) | Aynı; CI'da 4 çekirdekte `resolve_workers()=1` olurdu |
| `tests/test_w10_morph.py:205-268` `test_run_generation_uses_given_scenarios_and_slim_flags` | `summary["workers"] == 2` ortam verilmeden | `EVO_WORKERS=8` eklendi (pin aynı: 2) | Aynı |
| `tests/test_cli.py:57-84` parser | `strategy`/`workers` pini yok | `bare_gens.strategy == "w12"`, `bare_gens.workers is None`; `--strategy legacy --workers 7` | Yeni CLI bayrakları |
| `tests/test_cli.py:163,174` (`warns_when_previous_state_exists`), `236,256,263,272,285` (`passes_early_stop_and_base_twin_flags`), `386,404` (`passes_w10_flags`), `417` (`resume_without_state_is_explicit_error`), `437,451,463` (`dry_run_w10_warnings_and_estimates`), `497,509` (`start_warnings_on_stderr`) | `cli.main(["run-gens", ...])` varsayılan (W10) yol | Çağrılara `"--strategy", "legacy"` eklendi | Varsayılan strateji artık w12; bu testler legacy W10 yolunu (stub `multigen.run_generations`, W10 dry-run/uyarıları, `run_state.json` mesajı) sınar. w12 yolu `test_w12_d3_loop.py`'de ayrıca sınanır (`run-gens --resume` → "w12_state.json bulunamadı" + çıkış 2) |
| `tests/test_w11_integration.py:1016-1110` `test_cli_run_gens_layout_passed_help_and_unknown` (satır 1056, 1080, 1099, 1105) | `run-gens ... --layout ...` legacy varsayımı | 4 çağrıya `"--strategy", "legacy"` eklendi | `--layout` (flying_wing/ucan_daire) legacy yolda sınanır; w12 yalnız `conventional` kabul eder ve `--layout flying_wing` → çıkış 2 (yeni test) |
| `tests/test_w12_d2_selection.py:472-535` `test_veto_landing_g_...` | Göreli G (`+0,15`, ≤ 3,0) → `[VETO_LANDING_G]`, `rel_violation is True` | Göreli G → `veto_reasons == []`, `decision == "promoted"`, `relative_above is True`, `abs_violation is False`, `"rel_violation" not in check`, `violated False`, `status "ok"`; mutlak/2. en yüksek/`max_g` yedeği/ölçüm yok kısımları aynen | D3 kalibrasyonu: `inis_g_ihlali` yalnız mutlak p90 > 3,0 |
| `tests/test_w12_d2_selection.py:587-628` `test_veto_speed_track_...` | Yalnız 24 → 25,8 abs tavan + eksik medyan; `abs_cap_applies` yok | Eklendi: 107,6 → 102 veto yok (`abs_cap_applies False`), 107,6 → 130 yalnız göreli, 25,0 → 25,5 abs veto + `abs_cap_applies True`, 25,0 → 25,0 eşitlik ihlal değil; `inc_none` `abs_cap_applies True` | D3 kalibrasyonu: koşullu 25 kt tavanı; sınır vakaları |
| `tests/test_w12_d2_selection.py` (`evaluate_promotion` `thresholds`, `_veto_detail_lines`) | İki anahtar yok; metin `rel=` içeriyor | `landing_g_relative_is_veto is False`, `speed_track_abs_cap_requires_incumbent_within_cap is True`; veto satırında `relative_above=` / `tavan uygulanır=` | Yeni rapor alanları |

Diğer eski testler değişmeden yeşil (tam paket §4).

## 4. Doğrulama

- `ruff check .` → **All checks passed** (yeni `test_w12_d3_loop.py` ilk turda 10 stil hatası
  — import sırası + `dict()` literal — düzeltildi).
- **Hedefli set** (`-m "not slow"`): `test_w12_d1_*`, `test_w12_d2_*`, `test_w12_d3_loop.py`,
  `test_cli.py`, `test_run0.py`, `test_multigen.py`, `test_w10_multigen.py`,
  `test_evolve_generation.py`, `test_w11_integration.py`, `test_selection_w9.py`,
  `test_baseline_gate.py`, `test_contract_compat.py` → **404 passed, 1 deselected (slow D2
  sentez testi), 163,09 s**.
- **Yeni test dosyası:** `tests/test_w12_d3_loop.py` → **34 passed** (KAPI 3 düzeltmesi
  sonrası; ilk teslimde 27 passed; sahte fonksiyonlar, `prescreen_fn=fake_prescreen`; gerçek
  sim/sentez yok). Gerçek 1-nesil duman için opsiyonel `@slow @sim` test
  eklenmedi (koordinatör gerçek KAPI 3 koşusunu ayrıca yapacak; §5).
- **Tam paket:** `.venv\Scripts\python -m pytest -q -o addopts=""` (sim + slow dâhil) →
  **2032 passed in 421,48 s (7 dk 01 sn)**, 0 kırık, 0 atlama (D2: 2003 passed; +29 test:
  27 `test_w12_d3_loop` + 2 `test_run0`). En yavaşlar: `test_w12_d2_synthesis.py::test_real_synthesis_default_aircraft_seed0`
  103,52 s; `test_flight_variant.py::test_real_export_and_run_flight_geometry_variant` 15,72 s;
  `test_w12_d2_selection.py::test_monte_carlo...` 10,98 s; `test_w12_d3_loop.py::test_determinism...`
  3,67 s. Log: `%TEMP%\ivmex\w12\d3\a5\full_pytest.log` (scratch, repoda değil).

## 5. KAPI 3

**Şart (plan §5):** 5 nesillik koşu, **0 altyapı hatası**. Adayların en az yarısı güvenlik
şartlarını geçer (güvenlik geçen finalist oranı ≥ %50). En az **10 farklı gövde** uçar.
Uçuş bütçesi: nesil başına yaklaşık 100 tam uçuş, onay varsa 500 ek uçuş (bizim akışta nesil
başına taban 5×20 = 100 + katkı ayrıştırması 2×20 = 40; onay 250 çift = 500 uçuş, belirsizse
+250 çift = 1000 uçuş).

**Koşu komutu (koordinatör, repo kökü; `artifacts/w12_gate3` gitignored):**

```powershell
python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 43 --root artifacts\w12_gate3 --max-minutes 0
```

Süre beklentisi: duman 1 nesil ~8 dk (onaysız); 5 nesil onaysız ~40 dk, onay tetiklenirse
her onay +500/1000 uçuş ekler (paralel 22+ işçi; sentez 8 işçi ≤ 8). `--workers` verilmezse
`EVO_WORKERS` ya da `max(1, çekirdek−4)`; sentez havuzu `W12_SYNTH_WORKERS` (≤ 8).

**Koşu notu (ilk deneme — altyapı bulgusu, 2026-12-23 21:20–21:42):** İlk `seed 43` koşusu
gen_000 onay havuzunda (`confirm250`, 250+250 uçuş) **100 aday / 50 şampiyon `infra_failure`**
üretti; `n_pairs=150`'ye düşen onay, bozuk alt küme üzerinden `hard_landing_artisi` +
`inis_g_ihlali` vetosuyla `held` oldu. Kök neden: `runner_jsbsim/runner.py::plan_batches`
senaryoları `DEFAULT_WORKERS=5` dilime bölüyordu (`Tier1Runner.run` `self.workers`'ı
kullanmıyordu) → 250 senaryo = 5 dilim × 50 uçuş = ~210 sn/görev > `Tier1Runner.timeout_s=120`
watchdog → görevler düşürüldü. Düzeltme (A1, commit `e77f5c3`): `plan_batches(scenarios, *,
workers=DEFAULT_WORKERS)` + `Tier1Runner.run` `workers=self.workers` geçirir (parametresiz
çağrı bayt-eşit; `test_runner_cancel` 2 pin güncellendi). Bu aynı zamanda D3 madde 4'ün ("işçi
sınırını 5'ten çekirdek−4'e çıkar") gerçekten etkili olması için gerekliydi: 20 senaryo + 24 işçi
artık 20 görev (1 uçuş/görev), 250 senaryo 24 dilim (~11 uçuş/görev, ~46 sn < 120 sn).
İlk deneme `artifacts/w12_gate3_infra_deneme`'ye taşındı; koşu düzeltilmiş bölmeyle yeniden
başlatıldı.

### İlk gerçek 5 nesillik koşu (`artifacts/w12_gate3_fail_safety`) — KAPI 3 KALDI (güvenlik %35)

Düzeltilmiş işçi bölmesiyle yapılan ilk gerçek `seed 43` koşusu **0 altyapı hatasıyla** tamamlandı
ama **güvenlik geçen finalist oranı 7/20 = %35 < %50** satırında kaldı. Koşu kökü:
`artifacts/w12_gate3_fail_safety/` (`w12_report.json`, `w12_state.json`, `w12_events.jsonl`).

| Ölçüt | Şart | Ölçüm | Durum |
|---|---|---|---|
| Nesil tamamlama / altyapı | 5 nesil, `errors == []`, `stopped_reason="completed"` | `completed=5`, `failed=0`, `errors=[]`, `stopped_reason="completed"` | **GEÇTİ** |
| Güvenlik geçen finalist oranı | ≥ %50 | **7/20 = %35** (`safety_finalists {total: 20, passed: 7}`, `safety_pass_rate 0.35`; nesil başına 1/4, 1/4, 1/4, 3/4, 1/4) | **KALDI** |
| Uçan farklı gövde | ≥ 10 | 21 | **GEÇTİ** |
| Uçuş bütçesi | `flights_total ≤ flight_budget`; taban ~100/nesil + onay 500 | `flights_total = flight_budget = 3200`; `flight_budget_breakdown {base: 500, attribution: 200, confirm: 2500}` (5 × 640 uçuş/nesil = 100 taban + 40 atıf + 500 onay; onay 500'e çıkmadı) | **GEÇTİ** (aşılmadı) |

- **Süre:** 2908,7 sn ≈ 48,5 dk (nesil başına ~9,7 dk: sentez ~260–277 sn, onay ~185–195 sn,
  değerlendirme ~49–53 sn, öneri ~43–54 sn, atıf ~20 sn).
- **Terfi (1 adet):** gen_004 **`g004-c09`** (origin=candidate, boş kütle **6315,1 kg**;
  20 senaryoda 20/20 full, yakıt 3,20693 kg/nm, td medyanı 3,18 kt, G p90 1,8432; onay 250 çift:
  Δ = −0,02969 kg/nm, rel **−%0,87**, GA %95 [−0,03383, −0,02529], 199 yakıt çifti, veto yok →
  `promoted`). Şampiyon geçmişi: initial → held (g000-c03) → held (g001-c08) → held (g002-c08)
  → held (g003-c08) → **promoted (g004-c09)**.
- **20 finalist değerlendirmesi:** 287 full / 63 partial / 50 failure (400 uçuş; %71,8 full).
  Başarısızlık nedenleri: **`no_touchdown_float` 54**, **`hard_landing` 33**, **`crash` 17**,
  `goaround_abort` 9. Güvenlik vetosu alan **13/20** finalist; veto dağılımı (aynı adayda birden
  çok veto olabilir): **`hard_landing_artisi` 12, `temas_hizi_hatasi` 11, `crash_artisi` 9,
  `inis_g_ihlali` 6** (`hiz_takibi_yetersiz` 0).
- **20 senaryoluk değerlendirmede güvenliği geçen 7 finalistin 4'ü 250 çiftlik onay havuzunda
  güvenlik vetosuyla `held` oldu** (yakıt GA'ları tamamen negatif olmasına rağmen):

| Nesil | Aday | Onay 250 çift: yakıt rel / GA %95 | Onay vetosu | Rapordan neden |
|---|---|---|---|---|
| 0 | g000-c03 | −%1,78 / [−0,0628, −0,0589] | `hard_landing_artisi`, `inis_g_ihlali` | aday 5 > şampiyon 0 sert iniş; aday p90 3,914 G > 3,0 G |
| 1 | g001-c08 | −%3,56 / [−0,1221, −0,1176] | `hard_landing_artisi`, `inis_g_ihlali` | aday 16 > şampiyon 3 sert iniş; aday p90 4,577 G |
| 2 | g002-c08 | −%2,10 / [−0,0741, −0,0686] | `crash_artisi`, `hard_landing_artisi`, `inis_g_ihlali` | aday 1 > şampiyon 0 kaza; aday 2 > şampiyon 1 sert iniş |
| 3 | g003-c08 | −%2,70 / [−0,0935, −0,0888] | `hard_landing_artisi`, `inis_g_ihlali` | aday 22 > şampiyon 0 sert iniş; aday p90 5,274 G |
| 4 | g004-c09 | −%0,87 / [−0,0338, −0,0253] | — (`safety.ok=True`) | güvenlik ok → **promoted** |

**Kök neden (A4 analizi; `docs/w12_duzeltme_plani_5_ajan.md` ruhuna uygun dürüst teşhis):**

1. **Farklı ayar havuzlarıyla kıyaslanamayan `objective_selected`:** Eski döngü her adayı ayrı
   tohumla sentezliyordu (`1000 + ((g·40 + j·3) mod 300)`; ör. gen_000 finalistleri 1003, 1009,
   1027, 1045). Finalist seçimi yalnız segment objective'ine bakıyordu; farklı ayar havuzlarından
   gelen objective değerleri kıyaslanabilir değildi. Kanıt: gen_000'de en iyi objective'li
   `g000-c01` (obj 155,48; seed 1003) tam görevde **%15 full** ile kaza/sert iniş/temas vetosu
   aldı; `g000-c03` (obj 176,89) %100 full başarı gösterdi. gen_004'te finalistlerin **en kötü**
   objective'lisi `g004-c09` (obj 190,18) tek güvenlik-geçen aday olarak terfi etti; en iyi
   objective'li `g004-c08` (obj 151,03) `temas_hizi_hatasi` vetosu aldı.
2. **Segment → tam görev genellemesi:** Sentez objective'i segment/kısa çalışmaya dayanıyor; tam
   görev uçuşu (20 senaryo) bunu temsil etmiyordu → 20 finalistin 13'ü vetolu, değerlendirme
   uçuşlarının %28,2'si full dışı; kaza/sert iniş ve `no_touchdown_float` finalist seçiminde hiç
   görünmüyordu. 20 senaryoda güvenliği geçen 4 adayın 250 çiftlik onay havuzunda güvenlik
   vetosu alması da aynı genelleme açığının kanıtı.

**Düzeltme (A4, commit'siz working tree: `orchestrator/w12_loop.py` + `orchestrator/cli.py`):**

- **Ortak sentez tohumu:** `synth_seed_for(g, j) = 1000 + g` (j'den bağımsız; nesil içi 16 aday
  da aynı ayar havuzu → objective aynı havuzda kıyaslanabilir; gen başına tek tohum, 1000–1066).
- **Uçuş ön elemesi (prescreen):** sentez-ok **TÜM** adaylar değerlendirme havuzunun ilk 4
  senaryosunda (`gen_mission_scenarios(count, eval_seed)[:4]`) paralel slim tam görev uçuşuyla
  koşulur: varsayılan `_prescreen_candidates` → `multiprocessing.Pool(resolve_workers())` +
  `runner_jsbsim.runner.worker_entry`; test enjeksiyonu `prescreen_fn(configs, scenarios, *,
  workers)`; `PRESCREEN_SCENARIOS=4`, `PRESCREEN_TASK_TIMEOUT_S=180.0`. Aday kaydı:
  `prescreen{flights, full, partial, failure, crash_count, hard_landing_count, full_rate,
  scenario_ids, scenarios_expected, error}` (eksik/bozuk satır full sayılmaz; ön eleme hatası
  `errors`'a yazılmaz — aday eleme kanıtı). Bütçe: `flight_budget_breakdown` →
  `{base, attribution, confirm, prescreen}` (`prescreen = n_ok×4 ≤ 64/nesil`); `flights_total` /
  `flight_budget` prescreen'i içerir; `timings["prescreen_s"]`, `counts["prescreened"]`, nesil
  kaydı `prescreen{candidates, scenarios, scenario_ids, flights, full, budget}`, olay
  `candidates_prescreened`. Eski state (`flight_budget_breakdown`'da `prescreen` yok) resume'da
  0 ile yüklenir; `run_w12_generations(..., prescreen_fn=None)`.
- **Yeni finalist sırası:** `_prescreen_sort_key = (satır var mı, crash+hard_landing asc, full
  desc, objective_selected asc, index asc)` → ilk 4 (sentez-ok ≤ 4 ise hepsi; prescreen yine
  koşulur).
- **CLI dry-run/summary:** `Sentez tohumları : 1000 + g (nesil içi TÜM adaylar aynı ayar
  havuzu)`; `Uçuş bütçesi : nesil başına 100 (5×20) + atıf 40 + ön eleme ≤ 64 (n_ok×4) + onay
  0/500/1000`; yeni `Ön eleme` satırı; koşum özeti `Uçuş / bütçe` satırına `ön eleme` eklendi.
- **A5 testleri:** `tests/test_w12_d3_loop.py` harness'ı `prescreen_fn=fake_prescreen` geçirir
  (gerçek JSBSim havuzu açılmaz); güncel pinler + 7 yeni test (prescreen çağrı sözleşmesi +
  `candidates_prescreened` olayı, `_prescreen_record` / `_prescreen_sort_key` /
  `_select_finalists`, uçtan uca finalist sırası, ≤4 sentez-ok, eksik satırda bütçe/uçuş
  tutarlılığı, eski state resume'da `prescreen=0`, ortak sentez tohumu 1000/1001) → **34 test**.

### Yeniden koşu (`artifacts/w12_gate3`, prescreen + ortak tohum) — 22:36:17–23:18:00, 2501,21 sn (41,7 dk)

Komut aynı: `python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 43 --root artifacts\w12_gate3 --max-minutes 0`.
Sonuç: 5/5 nesil tamam, `failed=0`, `errors=[]`, `stopped_reason="completed"`, `next_generation=5`;
`flight_budget_breakdown = {base: 500, attribution: 200, prescreen: 296, confirm: 1000}`,
`flights_total = flight_budget = 1996`; `distinct_airframes_flown = 21`; **`safety_finalists = 9/20 = %45,0`**;
terfi yok (şampiyon `gen_000` tabanı `jet_f16class_g000`, boş 6400 kg, fingerprint `56708f358ca1`).
Nesil süreleri: gen_000 626,7 sn (onay 500 uçuş: 250 çift `held` — `hard_landing_artisi` + `inis_g_ihlali`;
aday g000-c03 20/20 full, yakıt −%1,78); gen_001 409,7 sn (umut veren yok); gen_002 441,8 sn (yok);
gen_003 614,5 sn (onay 500: `held` — `hard_landing_artisi`; aday g003-c08 20/20 full, yakıt −%0,52);
gen_004 408,3 sn (umut veren yok). Ön eleme: 16 finalistin tamamı 4/4 full, 0 kaza/sert iniş ile geldi
(296 ön eleme uçuşu: 16+14+15+15+14 = 74 aday × 4).

**Nesil bazında güvenlik (finalistler, 20 senaryo):**

| Nesil | Güvenlik geçen | Finalist özeti (full/20, veto) |
|---|---|---|
| gen_000 | **2/4** | c03 20/20 geçti; c05 20/20 `temas_hizi_hatasi` (td medyanı 16,38 kt > 15); c04 20/20 geçti; c01 9/20 `hard_landing_artisi, inis_g_ihlali, temas_hizi_hatasi` |
| gen_001 | **1/4** | c05 20/20 geçti; c08 19/20 `hard_landing_artisi`; c07 19/20 `crash_artisi, temas_hizi_hatasi`; c03 17/20 `crash_artisi` |
| gen_002 | **0/4** | c00 15/20, c08 18/20, c11 18/20, c01 16/20 — hepsi `hard_landing_artisi` (+`inis_g_ihlali`/`temas_hizi_hatasi`/`crash_artisi`) |
| gen_003 | **2/4** | c08 20/20 geçti; c00 20/20 geçti; c09 17/20 `hard_landing_artisi, inis_g_ihlali`; c04 19/20 `hard_landing_artisi` |
| gen_004 | **4/4** | c00, c06, c05, c10 — dördü de 20/20 full, veto yok (yakıt deltaları +%1,4…+%3,0; umut veren yok) |

**KAPI 3 tablosu — yeniden koşu (`artifacts/w12_gate3`, prescreen + ortak tohum):**

| Ölçüt | Şart | Ölçüm | Durum |
|---|---|---|---|
| Nesil tamamlama / altyapı hatası | 5 nesil, `errors == []` (0 altyapı hatası); `stopped_reason="completed"`, `completed=5` | 5/5 tamam, `failed=0`, `errors=[]`, `stopped_reason="completed"`, `next_generation=5` (2501,21 sn) | **GEÇTİ** |
| Güvenlik geçen aday oranı | ≥ %50 (güvenlik şartlarını geçen finalist oranı) | **9/20 = %45,0** (`safety_pass_rate=0.45`; ilk koşuda 7/20 = %35,0; prescreen + ortak tohum +%10 puan getirdi, eşiğin 1 aday altında kaldı) | **KALDI** |
| Uçan farklı gövde | ≥ 10 | **21** (`distinct_airframes_flown=21`; 5×(4 finalist + 1 şampiyon) − tekrarlar) | **GEÇTİ** |
| Uçuş bütçesi | nesil başına ~100 tam uçuş + onay varsa 500 ek; `flights_total ≤ flight_budget` | `1996 ≤ 1996`; kırılım `{base: 500, attribution: 200, prescreen: 296, confirm: 1000}`; 2 nesil onay (250 çift = 500 uçuş) koştu, 3 nesilde umut veren yok | **GEÇTİ** (bütçe `prescreen` +296 kalemiyle planın ~100 tabanının üzerinde; gerekçe: 4-senaryoluk ön eleme tek başına %35→%45 getirdi) |
| Determinizm / resume / sürüm | Aynı tohum iki koşu aynı; `--resume` sürdürür; `score_version="w12-v1"` her kayıtta; legacy `w10-v1` | `tests/test_w12_d3_loop.py` 34/34 (determinizm, resume, `time_budget`+resume, sürüm engeli, ön eleme + ortak tohum); koşu 0 hata | **GEÇTİ** |

**KAPI 3 sonucu: KALDI** (5 nesil 0 hata, 21 gövde, bütçe tutarlı; **güvenlik geçen finalist oranı %45 < %50**).
Eşik gevşetilmedi. Plan kuralı ("Bir kapı geçilmeden sonraki dalga başlamaz") gereği **D4 (20 nesillik
koşu + ikinci evrim tohumu + 9000 son denetimi ve sürüm) başlatılmadı**; `scripts/w12_acceptance.py` ve
`docs/w12_d4_raporu.md` hazır bekliyor. D3'ün kalan güvenlik açığı: 20 senaryoluk havuzda 1 sert iniş /
1 kaza ya da medyan temas hızı hatası 15 kt sınırını 1–2 kt aşan adaylar finalist olabiliyor (gen_002'de
tüm adayların td hatası 19,7–24,1 kt: o neslin ortak ayar havuzu 1002 temsili değil); sonraki adım
sentez ayar havuzunun genişletilmesi / güvenlik-farkındalı ön eleme + 8-senaryo ölçümüdür.

## 6. Açık işler / dürüst notlar

1. **KAPI 3 gerçek 5 nesillik koşu** bu dalgada A5 tarafından koşulmadı (koordinatör
   başlatacak; komut §5). Gerçek 1 nesillik duman kalibrasyon ÖNCESİ yapıldı; kalibrasyon
   sonrası aynı duman satırlarının yeniden değerlendirmesi c03'ün güvenlik geçtiğini ve
   onayın tetiklendiğini gösteriyor (0/4 → 1/4). Bu nedenle gerçek 1 neslin kalibrasyon sonrası
   yeniden koşusu (onay havuzu 500 uçuş dahil) koordinatörün 5 nesillik koşusunda ilk kez
   gerçek uçuşlarla sınanacak. **Güncelleme:** İlk gerçek 5 nesillik koşu
   (`artifacts/w12_gate3_fail_safety`) 0 altyapı hatasıyla bitti ancak güvenlik 7/20 = %35 < %50
   ile KAPI 3 KALDI; kök neden ve düzeltme (ortak sentez tohumu `1000+g` + uçuş ön elemesi + yeni
   finalist sırası) §5'te "İlk gerçek 5 nesillik koşu" ve "Düzeltme" bölümlerinde. Yeniden koşu
   `artifacts/w12_gate3` altında sürüyor; sonuçları §5'teki tabloya koordinatör işleyecek.
2. **`speed_track_rms_kt` ölçeği:** Gerçek A1 özetlerinde hız takibi medyanı ~98–117 kt
   (şampiyon 107,6 kt; `alt_track_rms_ft` ~7482 ft). Mutlak 25 kt tavanı bu nedenle koşullu
   yapıldı; göreli +%10 kuralı yeterince seçici (c03 101,97 vs 107,61 → geçer; 130 vs 107,6 →
   veto). Metriğin kendisinin (profil hedefleri vs uçulan hız) A1 tarafından netleştirilmesi
   D4 öncesi önerilir; eşik değiştirilmedi (`MAX_SPEED_TRACK_RMS_KT=25.0`).
3. **Aile nişleri:** D3'te yalnız `layout="conventional"` uçar; diğer aileler açık `ValueError`
   / CLI çıkış 2 (plan §5 D3 A4-5). Niş altyapısı (`niches.conventional`) hazır.
4. **Legacy yol:** `--strategy legacy` eski `multigen.run_generations`'ı birebir çağırır; rapora
   `strategy="legacy"`, `score_version="w10-v1"` eklenir; `--workers` oraya da geçer.
   W10 testleri `EVO_WORKERS` monkeypatch'i dışında değişmedi.
5. **`WORKERS_CEILING=5`:** yalnız tarihsel sabit (test_run0 sabit pinini korumak için duruyor);
   işçi sayısı artık `resolve_workers()` (EVO_WORKERS / `max(1, cpu−4)`), sentez havuzu ≤ 8.
6. **Opsiyonel `@slow @sim` gerçek 1-nesil koşu testi eklenmedi** (tam paketi ~8 dk
   uzatırdı); gerçek koşu KAPI 3 komutuyla yapılacak. Sahte-fonksiyonlu 34 test akışın tüm
   dallarını kapsıyor.
7. **D2 seçim testleri:** `test_w12_d2_selection.py` kalibrasyona göre güncellendi (göreli G
   artık veto değil; koşullu hız tavanı); D2 raporundaki "D2 ölçümü" geçmiş kayıt olarak
   durur, güncel kural D3'tür (`SCORE_VERSION="w12-v1"` kaldı).

## 7. W12.2 güncellemesi — KAPI 3 seed 47 tekrarı (koordinatör, 2026-12-24)

W12.2 iniş odaklı düzeltme turu sonrası (ara kapı GEÇTİ: 5 otopilot × 40 uçuş = 198/200 tam,
`artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json`) KAPI 3 aynı eşiklerle tekrarlandı:
`python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 47 --root artifacts\w12_gate3_seed47_d32 --max-minutes 0`
(3033,34 sn = 50,6 dk, çıkış 0; `artifacts/w12_gate3_seed47_d32/w12_report.json`).

| Ölçüt | Şart | Ölçüm | Durum |
|---|---|---|---|
| Nesil / altyapı | 5 nesil, `errors == []` | 5/5 nesil, 0 hata, `stopped_reason="completed"` | GEÇTİ |
| Güvenlik geçen finalist | ≥ %50 (10/20) | **5/20 = %25,0** (3/4, 1/4, 0/4, 1/4, 0/4) | **KALDI** |
| Uçan farklı gövde | ≥ 10 | 21 | GEÇTİ |
| Uçuş bütçesi | `flights_total ≤ flight_budget` | 1308/1308 (`base 500, fair_incumbent 400, attribution 100, prescreen 308, confirm 0`) | GEÇTİ |
| Terfi | — | 0 terfi (şampiyon gen_000 tabanı 6400 kg) | — |

Sentez tohumları/yapıları: 1040 base, 1041 cascade_vs+flare_hddot+speed_accel, 1042 aynı,
1043 rate_pi, 1044 low_alt_guard+speed_accel. Adil taban (şampiyon gövde + aynı AP) 388/400
tam; aday gövde uçuşları 362/400 tam: 26 partial (25 `no_touchdown_float`, 1 `goaround_abort`),
12 failure (5 `hard_landing`, 7 `crash`: 6 `early_touch`, 1 `nz>9`). Vetolar:
`temas_hizi_hatasi` 13 (hepsi `touchdown_drop`; medyan |hata| 11,6–14,5 kt ≤ 15 kt; aday temas
oranı 0,80–0,95 vs adil 1,00), `crash_artisi` 7; `hard_landing_artisi` 0, `inis_g_ihlali` 0,
`hiz_takibi_yetersiz` 0. **Önceki koşularla karşılaştırma:** %35 → %45 → %0 → **%25**; hard
landing ve pas geçme vetoları sıfırlandı, kalan engel aday gövdenin taban-gövde otopilotuyla
iniş uyumu (float + erken temas kazaları). Eşikler gevşetilmedi; D4 başlatılmadı. Ayrıntı
`docs/w12_2_inceleme_duzeltme_raporu.md` §4.3.

## 8. W12.3 güncellemesi — KAPI 3 seed 47 d33 koşusu **GEÇTİ** (koordinatör, 2026-12-25)

W12.3 iniş uyumlu ön eleme düzeltmesi (20'lik ayrı havuzdan 12 senaryo; finalist sırası
`kaza, temas etmeyen, sert iniş, full, objective, index`; ayrıntı
`docs/w12_3_inceleme_duzeltme_raporu.md`) sonrası KAPI 3 aynı eşiklerle tekrarlandı:
`python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 47 --root artifacts\w12_gate3_seed47_d33 --max-minutes 0`
(4053,0 sn = 67,6 dk, çıkış 0; `artifacts/w12_gate3_seed47_d33/w12_report.json`).

| Ölçüt | Şart | Ölçüm | Durum |
|---|---|---|---|
| Nesil / altyapı | 5 nesil, `errors == []` | 5/5 nesil, 0 hata, `completed` | GEÇTİ |
| Güvenlik geçen finalist | ≥ %50 (10/20) | **12/20 = %60,0** (3/4, 3/4, 3/4, 1/4, 2/4) | **GEÇTİ** |
| Uçan farklı gövde | ≥ 10 | 21 | GEÇTİ |
| Uçuş bütçesi | `flights_total ≤ flight_budget` | 3912/3912 (`base 500, fair_incumbent 400, attribution 100, prescreen 912, confirm 2000`) | GEÇTİ |
| Terfi | — | 0 terfi (şampiyon gen0 tabanı 6400 kg); 4×250 onay `held` | — |

Nesil güvenlik: 3/4, 3/4, 3/4, 1/4, 2/4. Sentez tohumları/yapıları: 1040 base, 1041
cascade_vs+flare_hddot+speed_accel, 1042 aynı, 1043 rate_pi, 1044 low_alt_guard+speed_accel.
Aday gövde uçuşları 388/400 tam (%97; 8 float, 3 HL, 1 crash); adil taban 97/100 (%97; 1
float, 2 HL). Vetolar: `temas_hizi_hatasi` 7 (hepsi `touchdown_drop`), `crash_artisi` 1;
`hard_landing_artisi` 0, `inis_g_ihlali` 0, `hiz_takibi_yetersiz` 0. **KAPI 3 GEÇİLDİ**;
eşikler değiştirilmedi; sıradaki dalga D4/KAPI 4 (`docs/w12_d4_raporu.md`).
