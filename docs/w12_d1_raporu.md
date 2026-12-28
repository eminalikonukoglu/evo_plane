# W12 D1 (Onarım) — A5 Doğrulama ve Entegrasyon Raporu

> **W12.6 notu:** Bu rapor 1×129000 tek motorlu taban, arıza maskeli twin mod ve w12-v1/v2 öncesi dönem koşullarıyla üretilmiştir; güncel taban 2×76000, arızalar twin'de gerçek; sonuçlar tarihseldir.

Tarih: 2026-12-23 · Dal: `w12-onarim` · Taban: `b780837` (v0.19.0) + D1 çalışma ağacı
Plan: [w12_duzeltme_plani_5_ajan.md](w12_duzeltme_plani_5_ajan.md) §5 D1 (A5 maddeleri + KAPI 1)

## 1. Ne değişti (özet)

### A1 — Motorları çalıştır (S1, `runner_jsbsim/flight.py`, `scenarios/failure_profile.py`)
- `_resolve_engine_count()`: motor sayısı sırası → varyant manifesti `propulsion.count`
  → tanım `engine.count` → FDM (`propulsion/num-engines` / motor indeks kataloğu) → 1.
- `_BaselineAutopilot.step` ilk adımda **tüm** motorlara `propulsion/engine[i]/set-running=1`
  yazar (tek motorda yalnız `engine[0]` — eski davranış birebir).
- Ortak `_write` yolu: `fcs/throttle-cmd-norm` ve `engine_count > 1` iken skaler +
  `[0]` aynı değer, `i ≥ 1` için `min(2 × komut, 2.0)` (stok f16 FCS gaz kazancı 2;
  üretilmiş v2 FCS skaler komutu ×2 sürer). İkiz komutları, flare ve go-around bu
  ortak yoldan geçtiği için hepsi kapsanır; diğer kanallar fan-out'suz.
- Motor arızası çok motorluda varsayılan **tek motor kaybı** (`engine_scope="single"`):
  yalnız `engine[0]` spool-down ile söner, diğerleri komutta; eski toplam itki kaybı
  `engine_scope="all"` (ya da `scope="all"`) ile seçilir; geçersiz değer `ValueError`.
  `ap.thr_cap` kalan toplam kapasiteyi raporlar (`single` 0.2625 vs `all` 0.025).
- `_engine_patch_blocker` itki bandı **toplam itkiye** göre (`count × max_thrust_n / 129000`):
  `example()` 2×76000 = 152 kN → 1.178294 bant içi → motor yaması uygulanır.
- A1 ek düzeltmesi: generated `variant_cache.engine_patch_requested/applied/skip_reason`
  ve entry `engine_patch=False` + `engine_patch_skip_reason` alanları generated
  `engine_patch` rapor bloğundan doldurulur (legacy ile aynı sözleşme).

### A2 — Yaklaşma hızını tek kaynağa bağla (S2, `px4_twin/controller.py`)
- `_profile_speed_bound` dallanması kaldırıldı. Tek kural:
  `hedef = fw_approach_speed_kt + (profil faz-4 hızı − 180)`, ardından
  `max(hedef, taban)` ve `[90, 200]` kt kıskaç.
- Taban her durumda 140 kt (`_VC_SPEED_FLOOR_KT`); daha düşük taban yalnız
  `autopilot_def["limits"]` içinde sayısal `stall_speed_kt`/`v_stall_kt` varsa
  `max(1.30 × Vs, 90)`.
- Varsayılan profil (faz-4 = 180 kt) → 150 kt (değişmedi); seyir 450 ↔ 449 kt profili
  ikisi de 150 kt yaklaşma hedefi (eski 150→180 sıçraması yok).
- A2 ölçümü: 6 senaryoda 450/449 outcome farkı **3/6 → 0/6**.

### A3 — İtkiyi doğru ölçekle (`airframe/xml_export.py`, `airframe/aircraft_xml.py`)
- `xml_export.engine_patch_blocker(parsed, count=None)` tek kaynak: yalnız turbofan,
  toplam itki bandı 0.7–1.3, `spool_tau_s` 1.6–2.6 sn, `sfc_scale` 0.7–1.4.
  `_verify_engine_patch` ayrıca `thrust_scale = count × max_thrust_n / 129000` ve
  `bypassratio` (spool yasası) tutarlılığını denetler.
- Generated XML hattı (`aircraft_xml.export_jsbsim_aircraft`) motor dosyasını da yamalar:
  `applied/skip_reason/engine_type` + legacy alanları `engine_patch` rapor bloğunda;
  `verify_generated_variant` 7. adım olarak motor dosyasını kanıtlar; bant dışında stok
  kopya bayt-eşit kalır ve neden açık yazılır.
- FCS `throttle_gain` 1.0 → 2.0 (stok f16 sözleşmesi: 0.5 = askerî güç, 1.0 = tam
  art-yakıcı; legacy FCS ve `flight.py THR_MIL=0.5` ile aynı ölçek).
- A3 ölçümü: legacy + generated example statik toplam **151.98 kN = 152 kN'ın %99.986'sı**,
  motor farkı %0. 8 aile presetinden yalnız `tandem` ve `boxwing` (2×76000) bant içi;
  `conventional`/`v_tail`/`canard`/`bwb` (1×76000 = 0.589) ve `flying_wing` (1×12000 = 0.093)
  bant dışı → stok motor kopyası (açık iş, D1'de değiştirilmedi).

### A5 — Doğrulama altyapısı (bu dalga)
- `scripts/baseline_gate.py`: dört ölçüm + `all` (ayrıntı §2).
- `.github/workflows/ci.yml`: `sim-flight-gate` işi (`[sim]` kurulu, ayrı iş; PR'da 8 uçuş
  eşik 7/8, PR dışı push main / workflow_dispatch / release'te 40 uçuş eşik 38/40;
  `test` işi ve fresh-clone jsbsim'siz import kanıtı değişmedi).
- Sözleşme `scenario` 1.2.0: `failure.engine_scope` opsiyonel enum `["single", "all"]`
  (varsayılan `"single"`); `contracts/versions.json`, `contracts/README.md`,
  `tests/test_schema_scenario_v120.py`, `tests/test_contract_compat.py`,
  `tests/test_schema_v110.py` sürüm pini.
- Yeni testler: `tests/test_w12_d1_autopilot.py`, `tests/test_w12_d1_multimotor.py`,
  `tests/test_w12_d1_engine_patch.py`, `tests/test_baseline_gate.py`,
  `tests/test_schema_scenario_v120.py`.
- Güncellenen eski pinler §4'te gerekçeli listelenmiştir.

## 2. KAPI 1 ölçümü

Komut (repo kökü):

```
python scripts/baseline_gate.py --mode all --json artifacts/w12_gate1/gate1.json
```

JSON: `artifacts/w12_gate1/gate1.json` (gitignored) · toplam süre **66.48 sn**
(gate 34.65 sn, continuity 31.78 sn, symmetry/static 0.02 sn) · `generated_at`:
2026-12-23T11:46:45+00:00 · varyant: `jet_f16class_g000`
(cache_key `2b961589…`, `engine_patch_applied: true`). İki ardışık `--mode all`
koşusu aynı sonucu verdi (36/40, fark 1, simetri %0.0000, statik 0.999859; ilk
koşu 71.31 sn) — uçuş sonuçları deterministik.

### KAPI 1 tablosu

| Ölçüt | Şart | Ölçüm | Durum |
|---|---|---|---|
| Taban, tohum 44 + 145 (2 motor, example) | En az 38/40 tam başarı | **36/40** (%90.0): tohum 44 → 18 full + 1 partial + 1 failure; tohum 145 → 18 full + 2 partial | **KALDI** |
| 450 ve 449 kt farkı (tohum 44, 20 senaryo) | En çok 1 uçuş | **1** fark (`m44-000013`: 450 kt failure/hard_landing → 449 kt full_success); 450: 18 full / 449: 19 full; 18 senaryoda yalnız touchdown anı farkı (outcome aynı) | GEÇTİ |
| İki motorun itki farkı (gaz 0.5, 2 s) | < %1 | **%0.0000** (10 291.2531 / 10 291.2531 lbf; `pos-norm` [1.0, 1.0], `cmd` [0.5, 1.0]) | GEÇTİ |
| Toplam statik itki (tam gaz fan-out, 2 s) | Tanımın ±%3'ü | **151 978.55 N / 152 000 N = 0.999859** (%99.986; motor başına 75 989.27 N) | GEÇTİ |
| Mevcut testler | Yeşil; değişen her pin gerekçeli | §4–§5 (ruff temiz, tam paket yeşil) | GEÇTİ |

**KAPI 1 sonucu: `all` çıkış kodu 1 — taban kapısı (≥38/40) sağlanmadı; diğer üç ölçüt geçti.**
Plan §5 D1 kuralı: "İki motorla 38/40 tutmazsa varsayılan tanım geçici olarak `count = 1`
yapılır. İki motorlu uçuş açık iş olarak kalır ve D2 beklemez." — Bu değişiklik A5
tarafından **uygulanmadı**; ajan sahipliği dışındadır (varsayılan tanım/karar koordinatör).
Not: `count=1` + `max_thrust_n=76000` legacy yolda toplam ölçek 0.589 → motor yaması bant
dışı → stok 129 kN motor kopyasıyla uçar (W10/W11 tek motorlu taban 39/40 iddiasının yolu).

### Tanı — 36/40 altı kalan 4 uçuş

| Senaryo | Tohum | Sonuç | Sebep | Ölçüm / neden |
|---|---|---|---|---|
| `m44-000013` | 44 | failure | `hard_landing` | `cg_shift` (takeoff, severity 0.226), kütle 7777.7 kg, rüzgâr 28 kt/332°; özet `max_g` 3.6157 (100 Hz uçuş max'ı), `max_g_land` 3.3037 (> 3.0), temas 1.035 m/s @ 186.4 kt. INIS kapısı geçti; 450↔449'da bu senaryo 449'da `full_success` (G sınırında) — süreklilik farkının tek kaynağı da bu. |
| `m44-000018` | 44 | partial | `no_touchdown_float` | Arıza yok, 9609.9 kg, cg +0.0367, hafif rüzgâr. INIS'te `agl` 5.728 ft'de (temas eşiği 5.6 ft) süzülüyor, `hdot` son 0.0; 790 s görev sonuna kadar temas algılanmıyor (hover/flare yumuşak yolu eşiğin ~0.13 ft üstünde kalıyor). |
| `m145-000006` | 145 | partial | `goaround_abort` | `engine` (takeoff, severity 1.0 → varsayılan tek motor kaybı), kütle 7760.8 kg, rüzgâr 0. Kalkışta asimetrik itki: `lateral_dev` 2289 ft (eşik 4.57), `runway_deviation_m` 12 560 m; `go_around=true`, `ga_reason="deviation"`; INIS'te 20 sn GA sonrası `partial_success`. İki motorlu uçakta kalkışta tek motor kaybının yan kuvveti taban otopilot/ikiz tarafından tutulamıyor. |
| `m145-000012` | 145 | partial | `no_touchdown_float` | `sensor_noise` (approach, severity 0.396), 9951.0 kg, cg −0.0467. `m44-000018` gibi temas eşiğinin ~0.11 ft üstünde (min `agl` 5.709 ft) kalıyor; temas yok. |

Ortak desen: 2 `no_touchdown_float` (temas algılama eşiği 5.6 ft'in 0.1–0.13 ft üstünde
süzülme), 1 `hard_landing` (sınırda iniş G'si 3.30–3.62: cg_shift + hafif kütle), 1
`goaround_abort` (kalkışta tek motor kaybı → 12.5 km yan sapma). Bunlar A1/A2/A3'ün
D1 kapsamındaki motor/yaklaşma düzeltmelerinin kapsamı dışında kalan iniş/flare ve
asimetrik itki kontrolü konularıdır; taban kapısı eşiği bu dalgada değiştirilmedi.

### PR (8 uçuş) ön kontrolü

`python scripts/baseline_gate.py --mode gate --seeds 44,145 --count 4 --min-full 7 --workers 4 --json <scratch>/gate_pr.json`
→ tohum 44: 4/4 full, tohum 145: 4/4 full → **8/8 full (eşik 7)**, 18.7 sn. CI PR adımı bu
eşikle geçer; 40 uçuşluk adım 36/40 ile kalır (KAPI 1 kararına bağlı).

## 3. Betik arayüzü (`scripts/baseline_gate.py`)

| Kip | Ne ölçer | Eşik / `passed` | JSON alanları (özet) |
|---|---|---|---|
| `gate` (varsayılan) | Tohum başına `--count` görev senaryosu (varsayılan 44,145 × 20 = 40), `example()` 2×76000 N + `DEFAULT_AUTOPILOT_DEF`, `use_twin_commands=True`, gerçek JSBSim; `ProcessPoolExecutor` + `worker_entry`, ön ısıtılmış varyant | `full >= --min-full` (38) | `per_seed[]`: `seed, count, full, partial, failure, full_rate, outcomes, failure_reasons, touchdown_speed_kt_median, touchdown_speed_kt_n, max_g{max,mean}, failures[], flights[]`; toplam `flights, full, partial, failure, full_rate, min_full, passed`; `variant{aircraft_id,cache_key,from_cache,engine_patch_applied,…}`, `workers`, `elapsed_s`, `generated_at` |
| `continuity` | İlk tohum (44) × `--count` senaryo, seyir 450 vs 449 kt (yalnız `phases[2].speed_kt` farkı doğrulanır: `pairs_identical_except_cruise`) | `diff_count <= --max-diff` (1); fark = `(outcome, failure_reasons)` farkı; touchdown anı farkı ayrı sayılır (`touchdown_different_count`) | `diffs[], diff_count, max_diff, passed, touchdown_different_count, outcomes_450/449, full_450/full_449` |
| `symmetry` | Legacy varyant, rüzgârsız düz koşu (yerde hızlanma), `_write` ile gaz 0.5 (skaler 0.5, `[0]` 0.5, `[1]` 1.0), 2 s; `propulsion/engine[i]/thrust-lbs` | `rel_diff < 0.01` ve en az 2 motor | `thrust_lbs[], thrust_n[], rel_diff, max_rel_diff, throttle_cmd_norm, throttle_cmd_norm_per_engine, throttle_pos_norm, engine_count, passed` |
| `static-thrust` | Legacy varyant, öteleme integratörü kapalı (Mach≈0), tam gaz fan-out, 2 s; toplam itki / `count × max_thrust_n` | `abs(ratio-1) <= 0.03` | `thrust_lbs[], per_engine_n[], thrust_n, expected_n, ratio, tolerance, passed` |
| `all` | Dördü sırayla; tek JSON | Hepsi `passed` ise 0, değilse 1 | `passed, modes{gate,continuity,symmetry,static-thrust}, aircraft, seeds, count, min_full, elapsed_s, generated_at` |

Ortak CLI: `--mode {gate,continuity,symmetry,static-thrust,all}`, `--seeds 44,145`,
`--count 20`, `--min-full 38`, `--workers N` (varsayılan `min(max(1, cpu−4), uçuş sayısı)`),
`--aircraft example|conventional|flying_wing|v_tail|canard|tandem|bwb|boxwing|lifting_body`,
`--max-diff 1`, `--json <yol>` (verilmezse `<repo>/artifacts/w12_gate1/<mode>.json`; `all`
→ `gate1.json`). Çıkış kodları: 0 geçti, 1 eşik altı, 2 kullanım hatası / `jsbsim` yok.

## 4. Kırılan pinler ve gerekçeler

| Dosya: test | Eski pin (W10/W11) | Yeni değer | Gerekçe |
|---|---|---|---|
| `tests/test_w10_flight.py::test_twin_profile_approach_160_vs_180_changes_targets_and_commands` | 160 profili → hedef/ref 160 kt, gaz 0.5, speedbrake 0.0, `target_fps(5)=160×KT2FPS` | 160 → **140 kt** (150+(160−180)=130 → 140 tabanı), 180 → 150; gaz ikisi de **0.0** (vt=155 > 140/150); speedbrake 160→**1.0**, 180→**0.7**; `target_fps(5)` 140 / 150 | W12 S2 tek kuralı; eski W10 profil dalı kaldırıldı |
| `tests/test_w10_flight.py::test_twin_profile_low_approach_speed_is_masked_by_140kt_floor` (eski adı `..._is_not_masked_...`) | 123 profili → hedef/ref 123 kt, gaz 0.08 | hedef **140.0**, 10 adım sonra ref **124.0** (123→140 rampası), gaz **0.5** | 140 kt tabanı artık her durumda; 123 profili 93 → 140 |
| `tests/test_w10_flight.py::test_twin_set_phase_targets_validates_inputs` | `_profile_speed_bound is True/False` | `_approach_target_kt(4)` 140.0 (160 profili) / 150.0 (None sonrası) | Bayrak kaldırıldı; tek kural |
| `tests/test_w10_flight.py::test_twin_extra_top_level_fields_roundtrip_lossless` | `with_targets._profile_speed_bound is True` | `_phase_spd_kt[4]==160`, `_approach_target_kt(4)==140` | Aynı |
| `tests/test_w10_flight.py::test_profile_approach_speed_160_vs_180_and_cruise_450_vs_449_real_flight` (eski adı `..._changes_real_flight`) | 160 ve 180 farklı outcome/touchdown üretir | Hedefler 160→140, 180→150, 449→150; gerçek uçuşta (seed 43 senaryo 0) 160/180 ve 450/449 **aynı sonuç etiketini** (`full_success`, `[]`) verir; 450↔449 temas hızı aynı (Δ≤1 kt); W10 özet sözleşmesi korunur | W12: sıçrama yok / 450↔449 süreklilik; ölçüm: her üç uçuş `full_success`, `max_g` 2.363 |
| `tests/test_control_w9.py::test_approach_speed_ref_clamps_gain_to_90_200_kt` | `fw=10` 161 adım → ref 90.0 | 161 adım → **120.25** (80+5×8.05), 241 adım → **140.0** (taban) | Alt uçta 140 kt güvenlik tabanı 90 kt kıskacından önce gelir |
| `tests/test_control_w9.py::test_approach_speed_floor_protects_gas_target` | `fw=120` 20 adım → ref 120.0, gaz 0.08 | ref **122.0** (120→140 rampası 0.4 sn), gaz **0.08** (değişmedi); `_VC_SPEED_FLOOR_KT=100` monkeypatch'inde hedef 120.0, gaz 0.0 | Hedef tabanlı 140; rampa ölçülen hızdan |
| `tests/test_flight_variant.py::test_example_definition_engine_patch_applied_in_band` (eski adı `..._skipped_explicitly`) | `export(engine_patch=False)`, skip reason `thrust_scale bant dışı`, `manifest` motor bloğu yok, `variant_cache.engine_patch_applied False` | `export(engine_patch=True)`, skip yok, `manifest.engine_patch.identity False`, `per_engine_thrust_scale 0.5891472868`, `thrust_scale 1.1782945736`, `total_thrust_n 152000`, `values.milthrust 10486.821705`, `maxthrust 17085.271318`, `variant_cache.engine_patch_requested/applied True`; ayrıca yeni test `test_single_engine_76000_definition_engine_patch_skipped_explicitly` (1×76000 → `thrust_scale bant dışı` + `toplam=1×76000.0 N`) | A1/A3 toplam itki bandı; 2×76000 bant içi, 1×76000 bant dışı |
| `tests/test_w11_integration.py::test_prepare_aircraft_variant_legacy_path_unchanged` | example için `engine_patch=False`, `entry["engine_patch"] is False`, skip reason var, `cache_key(..., engine_patch=False)` | `engine_patch=True`, `variant_cache.engine_patch_requested/applied True`, skip reason yok, `cache_key(..., engine_patch=True)` | Aynı (legacy yol aynı, bayrak artık True) |
| `tests/test_w11_integration.py::test_prepare_aircraft_variant_generated_path_and_cache[conventional,flying_wing]` | `variant_cache.engine_patch_requested False / applied False`, `manifest` içinde `engine_patch` yok | `engine_patch_requested True`, `applied False`, `skip_reason` "thrust_scale bant dışı"; `manifest.engine_patch` bloğu `applied False/identity True/skip_reason/total_thrust_n/per_engine_thrust_scale/changes {}`; entry `engine_patch=False` + `engine_patch_skip_reason`; diskteki motor dosyası stok bayt-eşit | A3 generated motor yaması + A1 ek düzeltmesi; iki aile de bant dışı |
| `tests/test_flight_wiring.py::test_import_chain_stays_jsbsim_free` | Aynı süreçte `"jsbsim" not in sys.modules` | Tembel kapı kimliği + **taze alt süreçte** `import runner_jsbsim.flight` sonrası `"jsbsim" not in sys.modules` | A3 motor yaması stok şablon için jsbsim paket dizinini `import jsbsim` ile çözer; motor yaması koşturan testler aynı pytest sürecinde jsbsim'i `sys.modules`'a bırakır. Pin sıra-bağımsız hâle getirildi (semantik aynı: flight importu jsbsim çekmez) |
| `tests/test_schema_v110.py::test_version_is_1_2_0` (eski adı `test_version_is_1_1_0`) | `x-version == "1.1.0"` | `x-version == "1.2.0"` | `scenario` 1.2.0 (failure.engine_scope opsiyonel); v1.1.0 alan/örnekleri hâlâ geçerli |

## 5. Doğrulama

- `ruff check .` → **All checks passed** (ilk turda 10 hata → 0; yeni dosyalar ruff
  kurallarına uydu).
- Hedefli setler (hızlı, `-m "not sim"`): `test_w12_d1_autopilot`,
  `test_w12_d1_multimotor`, `test_w12_d1_engine_patch`, `test_w10_flight`,
  `test_control_w9`, `test_flight_variant`, `test_w11_integration`,
  `test_flight_wiring`, `test_flight_quality`, `test_flight_sink`, `test_mission`,
  `test_contract_compat`, `test_schema_v110`, `test_schema_scenario_v120`,
  `test_baseline_gate`, `test_contracts` → **303 passed, 3 deselected** (29.13 sn).
  Sim seti (`-m sim` aynı üç dosyada: `test_sim_static_thrust_legacy_and_generated_example`,
  `test_sim_real_flight_example_two_engines_thrust_equal`,
  `test_profile_approach_speed_160_vs_180_and_cruise_450_vs_449_real_flight`) →
  **3 passed** (39.03 sn). Ek olarak `test_w11_aircraft_xml.py`, `test_physics_w10.py`,
  `test_w11_fcs_mixer.py`, `test_schema_scenario_v120.py` hedefli koşuda yeşil.
- CI'da `sim` işaretli testler `jsbsim`/`aerosandbox` yoksa `pytest.skip`; yeni generated
  export testleri `aerosandbox` **ve** `jsbsim` yoksa atlanır (`_require_export_deps`).
- Tam paket: `python -m pytest -q -o addopts=""` → **1750 passed in 384.02 sn
  (6 dk 24 sn)**, 0 kırık, 0 atlama (jsbsim + aerosandbox kurulu ortam; çıkış kodu 0).

## 6. Açık işler / notlar

1. **KAPI 1 taban maddesi (36/40 < 38/40) → plan §5 D1 fallback'i uygulandı (§7).**
   Tanı §2'de; öne çıkanlar: (a) 2 `no_touchdown_float` — temas eşiği 5.6 ft'in
   0.1–0.13 ft üstünde hover, (b) `m44-000013` sınırda `hard_landing` (`cg_shift`,
   `max_g_land` 3.3037), (c) `m145-000006` kalkışta tek motor kaybı → 12.5 km yan
   sapma → `goaround_abort`. İki motorlu uçuş açık iş olarak kalır (`--aircraft
   example_two_engine`; D2'de iki motor yeniden sınanır).
2. **Bant dışı aile presetleri (A3 ölçümü):** `conventional`, `v_tail`, `canard`, `bwb`
   (1×76000 = 0.589) ve `flying_wing` (1×12000 = 0.093) motor yamasını atlar → uçakta stok
   129 kN motor kalır (ör. conventional statik toplam ≈1.70× tanım). D1 kapsamında
   değiştirilmedi; `--aircraft conventional` ile `static-thrust` bu nedenle beklenen şekilde
   kalır (varsayılan `example` etkilenmez).
3. **Generated varyant önbelleği:** motor yaması kodu değiştiği için `aircraft_xml.py` /
   `xml_export.py` içerik imzası anahtarı tazeler; eski `artifacts/w6_variants` girdileri
   kendiliğinden geçersizleşir (ek işlem gerekmez).
4. **CI `sim-flight-gate`:** `python-version: "3.12"`, `pip install -e ".[dev,sim]"`,
   `--workers 4`; PR'da 8 uçuş (ölçüldü: 8/8, 18.7 sn), PR dışında 40 uçuş (KAPI 1 kararına
   bağlı olarak 36/40 ile kırmızı kalır). YAML `yaml.safe_load` ile doğrulandı.
5. **Uçuş özeti yeni alanları (D2):** bu dalgada `flight_summary` şemasına eklenmedi
   (plan gereği D2 işi). `scenario` şeması 1.2.0 dışındaki sözleşmeler değişmedi.

## 7. KAPI 1 fallback kararı (koordinatör, 2026-12-23)

Plan §5 D1 kuralı birebir uygulandı: *"İki motorla 38/40 tutmazsa varsayılan tanım geçici
olarak `count = 1` yapılır. İki motorlu uçuş açık iş olarak kalır ve D2 beklemez."*

- **Uygulama:** `airframe/definition.py::default_aircraft_definition()` —
  `AircraftDefinition.example()` + geçici `engine.count = 1` (`max_thrust_n = 76000 N`
  aynı; `DEFAULT_ENGINE_COUNT_OVERRIDE = 1`, `None` yapılınca eski davranış). Donmuş
  sözleşme örneği `AircraftDefinition.example()` (2 motor) ve
  `contracts/examples/aircraft_def.example.json` **değişmedi**.
  `orchestrator/run0.py` varsayılan taban çağrıları (gen0/tanım yazımı/kaynak tanım
  yokluğu) ve `scripts/baseline_gate.py --aircraft example` bu varsayılanı kullanır.
- **İki motorlu açık iş:** `scripts/baseline_gate.py --aircraft example_two_engine`
  (alias `example2`) donmuş 2 motorlu örneği ölçer; `symmetry` ve `static-thrust` kipleri
  iki motorlu itkiyi ölçtüğünden `--aircraft example` verildiğinde bu iki kipte otomatik
  `example_two_engine` kullanılır.
- **Fallback ölçümü (aynı havuz, tohum 44 + 145 × 20, paralel, gerçek JSBSim; tam kapı
  `--mode all` 65,8 sn):**

| Ölçüt | Şart | Ölçüm (fallback ile) | Durum |
|---|---|---|---|
| Taban (tohum 44+145, varsayılan `example`: 1×76000 N) | ≥ 38/40 tam | **39/40** (%97,5): tohum 44 → 19 full + 1 partial (`m44-000015 no_touchdown_float`), tohum 145 → 20/20 full | **GEÇTİ** |
| 450 ↔ 449 kt (tohum 44, 20 senaryo) | ≤ 1 uçuş | fark **1** (`m44-000015`: 450 partial → 449 full; 450: 19/20, 449: 20/20) | GEÇTİ |
| İki motor itki farkı (`example_two_engine`, gaz 0.5, 2 s) | < %1 | **%0,0000** (10 291,2531 / 10 291,2531 lbf) | GEÇTİ |
| Toplam statik itki (`example_two_engine`, tam gaz) | ±%3 | **151,98 kN / 152,00 kN = 0,9999** | GEÇTİ |
| Testler / pinler / ruff | Yeşil | tam paket yeşil, `ruff check .` temiz; `test_baseline_gate` fallback pinleri (example count=1, example_two_engine count=2) | GEÇTİ |

  **KAPI 1: GEÇTİ** (`artifacts/w12_gate1/gate1.json`; `all` çıkış kodu 0).
- **İki motorlu taban (36/40) açık iş:** D2'de (otopilot sentezi + tam doğrusallaştırma)
  iki motorlu `example_two_engine` yeniden sınanacak; 38/40'a ulaşırsa
  `DEFAULT_ENGINE_COUNT_OVERRIDE = None` ile varsayılan iki motora döner.
- **CI:** `sim-flight-gate` 40 uçuşluk adımı artık varsayılan (fallback) tanımla 39/40 →
  yeşil; PR adımı (8 uçuş, eşik 7) fallback ile de ölçüldü: 8/8 full (~19 sn).
