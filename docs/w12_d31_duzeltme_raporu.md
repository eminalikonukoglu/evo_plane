# W12 D3.1 — Düzeltme Dalgası Raporu (kullanıcı geri bildirimi sonrası)

> **W12.6 notu:** Bu rapor 1×129000 tek motorlu taban, arıza maskeli twin mod ve w12-v1/v2 öncesi dönem koşullarıyla üretilmiştir; güncel taban 2×76000, arızalar twin'de gerçek; sonuçlar tarihseldir.

Tarih: 2026-12-24 · Dal: `w12-onarim` · Taban: `603f27f` + commit'siz çalışma ağacı (A1/A2/A3/A4 kaynak düzeltmeleri + A5 test/CI/şema/doküman)
Rol: **A5** (doğrulama ve entegrasyon) · Durum: kaynak düzeltmeler yerinde, pinler + yeni davranış testleri güncel, KAPI 1/2 yeniden doğrulandı; **KAPI 3 seed 47 koşusu koordinatörce yapılacak** (§6).

> Bu dalga, KAPI 3'ün iki gerçek koşusunun (güvenlik %35 ve %45 < %50) ve kullanıcı geri
> bildiriminin (iniş ölçümü, `speed_track_rms_kt` ekseni, motor bandı/varsayılan 129 kN,
> adil olmayan kıyas, sentez havuzu/marjları, CI dal tetiklemesi) gösterdiği eksikleri
> kapatır. A5 kaynak dosyalara **yazmadı**; yalnız `tests/*`, `scripts/*` (değişiklik yok),
> `contracts/*`, `.github/*`, `docs/*`, `CHANGELOG.md` alanlarında çalıştı.

## 1. Kullanıcı geri bildirimi → düzeltme eşlemesi

| # | Bulgu (özet) | Düzeltme (A1/A2/A3/A4) | Dosyalar | A5 kanıtı (testler) |
|---|---|---|---|---|
| 1 | **İniş ölçümü dürüst değil:** doğru hızla inen aday 760 sn'de havada kalıp `no_touchdown_float` alıyordu (grace 30 sn / 500 ft / +1 ft/s); oturma AGL'si 5,6 ft üstünde olan uçak yerdeyken temas algılanmıyordu (m44-000015); grace içi temasta rollout kesiliyordu (`landing_distance_m` 0,0, `max_g_land` ±0,5 sn penceresi tek adımda kalıp iniş G tepesini kaçırıyordu) | **A1 `runner_jsbsim/flight.py`:** `LANDING_GRACE_S 30→60`, `LANDING_GRACE_MAX_AGL_FT 500→1500`, `LANDING_GRACE_HDOT_FPS 1→2`, yeni `LANDING_GRACE_ROLLOUT_S=5.0` (grace içi temasta ±0,5 sn iniş-G penceresi + 5 sn rollout + `landing_distance_m`; toplam üst sınır 760+60+5 = 825 < n_steps 840); temas algılama **`gear/wow`** (`TD_WOW_PROPERTY="gear/wow"`, `TD_WOW_THRESHOLD=0.5`; `_StateReader.NAMES` 20 kanal; `_state_from_raw(..., wow)` — sensor_noise kirletmez) **OR** mevcut AGL/batış kuralı (`_touchdown_step`) | `runner_jsbsim/flight.py`, `runner_jsbsim/runner.py` (docstring) | `tests/test_w9_fixes.py::test_landing_grace_constants`; `tests/test_w10_flight.py::test_landing_grace_accepts_hover_with_filtered_hdot_only` (hdot 1,99→True / 2,01→False; AGL 500,1→True / 1500,1→False), `test_wow_property_state_reader_and_clean_sensor_channel`, `test_real_flight_wow_touchdown_grace_rollout_and_tas_speed_track` (slow+sim; m44-000015 AGL 5,843 > 5,6 → WOW; 765,17 sn) |
| 2 | **`speed_track_rms_kt` ~80–110 kt absürt:** hedef `vc` (CAS) ile karşılaştırılıyordu (seyirde CAS/TAS ≈ 0,74 → ~80 kt sabit eksen hatası) ve hedef faz basamağıydı (geçişlerde dev hata) | **A1 `runner_jsbsim/flight.py`:** ölçüm **TAS (`vt`) − sürekli faz rampası**; `ramp_spd_kt` (kalkış sentinel 9999 → `_FULL_SPD_TARGETS[0]=180`); `target_k(t) = spd[k−1] + (spd[k] − spd[k−1]) · clamp((t − phase_start[k]) / süre_k, 0, 1)` (k=1..5); `alt_track_rms_ft` değişmedi. **Sözleşme:** `flight_summary.schema.json` `speed_track_rms_kt.description` güncellendi (sürüm 1.3.0 ve `required` aynı); `contracts/README.md` W12.1 notu | `runner_jsbsim/flight.py`, `runner_jsbsim/runner.py`, `contracts/schemas/flight_summary.schema.json`, `contracts/README.md` | `tests/test_w10_flight.py::test_real_flight_wow_touchdown_grace_rollout_and_tas_speed_track` (m44-000000 79,829 kt; m44-000015 81,133 kt); `tests/test_w12_d2_segments.py` (approach 80,188 kt), `tests/test_w12_d2_dryden.py`, `tests/test_w12_d2_summary_fields.py` |
| 3 | **Motor itki yaması etkisiz:** "tanım 76 kN diyor, uçak 129 kN ile uçuyor" — bant 0.7–1.3 iken varsayılan 1×76000 N (0,589) bant dışı sayılıyor, motor dosyası yamalanmıyor ve stok F100 (129 kN) uçuyordu | **A3 `airframe/xml_export.py`:** `ENGINE_THRUST_SCALE_BAND (0.7, 1.3) → (0.30, 1.60)` (toplam 38 700–206 400 N; 1×76000 = 0,589 ve 2×76000 = 1,178 bant içi → yama uygulanır; 1×20000 = 0,155 ve 1×12000 = 0,093 bant dışı → açık `skip_reason`). **`airframe/definition.py`:** `default_aircraft_definition()` artık `engine.count=1, max_thrust_n=129000.0` (`_DEFAULT_SINGLE_ENGINE_MAX_THRUST_N`; stok F100-PW-229 sınıfı, ölçek 1,0 → motor dosyası kimlik/bayt-eşit); `example()` 2×76000 **değişmez** (donmuş sözleşme) | `airframe/xml_export.py`, `airframe/definition.py`, `airframe/aircraft_xml.py`, `airframe/evolve.py`, `airframe/README.md` | `tests/test_physics_w10.py` (bant 0.30–1.60; 1×76000 bant içi + `export_f16_variant` yamalı; `single_weak` 1×20000 bant dışı); `tests/test_w12_d1_engine_patch.py` (`conventional` artık `applied True`; sentetik `single_20k` skip); `tests/test_w12_d1_multimotor.py::test_engine_patch_blocker_total_thrust_band`; `tests/test_flight_variant.py::test_single_20000_definition_engine_patch_skipped_explicitly`; `tests/test_w11_integration.py::test_prepare_aircraft_variant_generated_path_and_cache` (conventional applied / flying_wing skip); `tests/test_baseline_gate.py::test_default_aircraft_definition_single_129000...` + `test_aircraft_definition_example_and_family` |
| 4 | **Adil olmayan kıyas + sert iniş vetosu + fitness yığılması + tohum bandı:** finalist kendi sentezli AP'siyle, şampiyon eski AP'siyle kıyaslanıyordu (AP kazancı gövde avantajı sanılıyordu); 250 çiftlik onayda tek sert iniş (%0,4) tüm terfiyi engelliyordu; finalist olmayan sentez-ok adayların hepsi 75, ekran 200, öneri 300 alıyordu (CMA'ya sıralama sinyali yok); her `base_seed` aynı sentez/eval/onay tohumlarını kullanıyordu | **A4 `orchestrator/w12_loop.py` + `selection_w12.py` + `selection.py` + `cli.py`:** (a) **`fair_incumbent`** = şampiyon gövde + adayın sentezli AP'si (finalist başına ek koşum, 4×count): `evaluate_promotion(cand_rows, fair_rows)` → `screening`/`evaluation`; gerçek şampiyona göre `evaluation_vs_champion` bilgi; `promising`/onay adil tabana göre; onay havuzunda şampiyon tarafı `confirm/<r1|r2>/fair_incumbent` (şampiyon gövde + aday AP); bütçe `{base, fair_incumbent, attribution(1×count), prescreen, confirm}` → onaysız **264**, 250 onaylı **764**, 500 onaylı **1264** (count=20, n_ok=16); attribution blokları `airframe`/`autopilot`/`same_autopilot` + `baseline="fair_incumbent_same_autopilot"`, `autopilot_only` = fair satırları (ek uçuş yok); (b) **`HARD_LANDING_TOLERANCE_RATE=0.01`** (`hard_landing_artisi` yalnız sayı artışı VE aday oranı > %1; `checks.candidate_rate/incumbent_rate/tolerance/rate_exceeded`); (c) **fitness farklılaştırma** (`_objective_norm_ranks`; finalist değil sentez-ok `60 + 25(1−full_rate) + 8(crash+hard) + 6·obj_norm + 0.001·index`; sentez-fail `100+5·obj_norm`; ekran `150+0.001·i`; öneri `200+0.001·i`); (d) **tohum ofseti** `offset=base_seed mod 43`: sentez `1000+g+10·offset`, eval `1500+g+5·offset`, onay `5000+15g+2·offset` (+7); `W12_SYNTH_SEED_MAX=1486`; `max_generations_for_seed` 43→67, 47→66, 42→61; CLI dry-run/özet metinleri | `orchestrator/w12_loop.py`, `orchestrator/selection_w12.py`, `orchestrator/selection.py`, `orchestrator/cli.py` | `tests/test_w12_d3_loop.py` (36 test: fair_incumbent çağrı/bütçe/attribution/onay pinleri, `test_seed_offset_47_shifts_synth_eval_confirm_and_generation_limit`, `test_fitness_differentiation_objective_norm_and_stage_values`, CLI dry-run offset 43/47); `tests/test_w12_d2_selection.py::test_veto_hard_landing` (tolerans matrisi 250/100/20 + `_veto_detail_lines`), `test_constants_and_thresholds`; `tests/test_w12_d4_acceptance.py` (tolerans 1/100 yok, 2/100 veto) |
| 5 | **A2 sentez:** sensor_noise senaryoları ayar havuzunda yoktu (sentezli otopilot gürültülü inişte sert iniş yapıyordu); marjlar seçilen yöntem için değil hep LQR için raporlanıyordu; structured gaz kanalı PM'si 45°'nin altında kalabiliyordu; `hard_landing` cezası yoktu; flare batışı AGL'ye göre zamanlanmıyordu | **A2 `px4_twin/synthesis.py` + `controller.py`:** tuning havuzu **6 parça** (3 descent + 3 flare; sensor_noise dâhil; uygun yoksa klon `m<seed>-900003` sensor_noise/approach/0.6); `SEGMENT_CALL_BUDGET 96→108` (arama 102 + onarım 6; 17 arama adayı); `DEFAULT_WEIGHTS + hard_landing: 25.0` (`max_g_land > 3.0`); `ENERGY_PARAMS 11→13` (+`flare_td_sink_fps`, `p5_speed_margin_kt`); `_EG_DEFAULTS 31→35` (+`flare_td_sink_fps=2.0`, `flare_sched_agl_ft=90.0`, `flare_sched_agl_lo_ft=30.0`, `flare_hold_agl_ft=0.0`; `p5_speed_margin_kt 10→20` → faz-5 hız tavanı 170 kt / speedbrake eşikleri 170/190; `flare_sink_fps 5.75→7.0`); controller AGL zamanlı batış profili (7,0→2,0 ft/s; 90→30 ft) + hold AGL bandı; **seçilen yöntemin marjları**: `margins={ok, method, points[... kanal başına *_elevator/*_throttle], worst_gain_margin_db/worst_gm_db, worst_phase_margin_deg/worst_pm_deg, ...}`, `stage1_margins` (structured) ve `stage2_margins` (LQR) ayrı; `_structured_point_margins` / `_structured_margins`; structured gaz kanalı PM < 45° ise `_repair_structured_gains` (deterministik merdiven; `stage1.margin_repair`; default sentezde kp 0.001→0.002, probe'da kp 0.001→0.0015 + ki 0.0004→0.0002); `stage1.scenarios` 6 kayıt; `tuning_pool.sensor_noise` | `px4_twin/synthesis.py`, `px4_twin/controller.py` | `tests/test_w12_d2_synthesis.py` (17 test: 16 non-slow + 1 slow gerçek sentez; havuz kimlikleri/klon, `hard_landing` cezası, `_structured_point_margins`/`_repair_structured_gains`, `test_sim_structured_point_margins_throttle_pm_and_repair`, `unstable` → structured seçilir `ok=True` PM 46,18°); `tests/test_w12_d2_controller.py` (20 test; `test_flare_law_agl_scheduled_sink_profile_and_hold_agl_band`) |
| 6 | **CI yalnız `main` ve PR'da tetikleniyordu;** `w12-onarim` dalına push gerçek uçuş testini (`sim-flight-gate`) başlatmıyordu | **A5 `.github/workflows/ci.yml`:** `push.branches: [main, w12-onarim]` (`main` korunur; `pull_request`, `workflow_dispatch`, `release` aynen); `yaml.safe_load` doğrulandı | `.github/workflows/ci.yml` | Doğrulama: `yaml.safe_load` → `on.push.branches == ["main", "w12-onarim"]`; işler `test`, `sim-flight-gate` (40 uçuşluk `--mode gate` adımı `github.event_name != 'pull_request'` koşuluyla dala push'ta da çalışır) |

## 2. Önce/sonra ölçüm tabloları

### 2.1 İniş penceresi / WOW teması / rollout (A1)

| Ölçüm | Önce (W12 D2/D3) | Sonra (W12.1) |
|---|---|---|
| Sabitler | grace 30 sn · AGL 500 ft · hdot +1 ft/s · rollout yok | grace **60 sn** · AGL **1500 ft** · hdot **+2 ft/s** · rollout **5 sn** (`LANDING_GRACE_ROLLOUT_S`) |
| Temas algılama | AGL < 5,6 ft + batış kuralı | **`gear/wow` ≥ 0,5** OR mevcut AGL kuralı (`wow` temiz fizik bayrağı; `_StateReader` 20 kanal) |
| Taban kapısı (dürüst iniş + 1×76000 N motor yaması gerçekten uygulanınca) | 39/40 (motor yaması atlanınca stok 129 kN uçuyordu; m44-000015 `no_touchdown_float` partial gizleniyordu) | **37/40** — 3 sınırda `hard_landing`: m44-000011 G 3,0297; m145-000004 G 3,455; m145-000019 G 3,1746 (A1 `after_gate.json`) |
| Varsayılan taban (1×129000 N, `default_base_gate_d31.json`) | — | **39/40 (%97,5)**; tek kayıp `m44-000013 hard_landing` G 3,1667; td medyan 55,905 kt; 22,75 s |
| m44-000015 (oturma AGL 5,84 ft > 5,6; `gear/wow` yakalar) | `touched=False` → `no_touchdown_float` (partial) | temas **765,17 sn** (grace içi), AGL 5,843 ft, vc 195,5 kt, `max_g_land` 2,6188, `landing_distance_m` **529,13 m**, `speed_track_rms_kt` 81,133, `alt_track_rms_ft` 7524,34, `outcome="full_success"` |
| m44-000000 (grace içi temas 775,02 sn) | rollout kesilir: `landing_distance_m` 0,0, `max_g_land` tek adım (±0,5 sn penceresi kaçar; ör. g000-c01 m1500-000001'de 0,18 g) | temas **775,02 sn**, AGL 5,706 ft, `max_g_land` **1,9438**, `landing_distance_m` **452,07 m**, `speed_track_rms_kt` 79,829, `alt_track_rms_ft` 7329,22, `fuel_per_nm_kg` 2,9713 |

Kanıt: `tests/test_w10_flight.py::test_real_flight_wow_touchdown_grace_rollout_and_tas_speed_track` (yukarıdaki değerler birebir pin), `tests/test_w9_fixes.py`, `tests/test_w10_flight.py` grace birim testi; A1 scratch `before_gate.json` / `after_gate.json`.

### 2.2 `speed_track_rms_kt`: CAS-basamak → TAS-rampa (A1)

| Uçuş | Önce (vc − basamak hedef) | Sonra (TAS `vt` − sürekli rampa) |
|---|---|---|
| Varsayılan taban, tam görev m44-000000 | ~100 kt mertebesi (W12 D2 hız takibi medyanı ~98–117 kt; seyirde CAS/TAS ≈ 0,74 sabit hata + 450→300→180 geçiş basamakları) | **79,829 kt** |
| Varsayılan taban, m44-000015 | — | **81,133 kt** |
| W12 adayları (A1 ölçümü) | ~80 kt sabit eksen hatası | **~62–64 kt** |
| Segmentler (m44-000000, taban otopilot) | — | takeoff 273,489 · approach 80,188 · flare 47,033 · descent 85,444 kt (`alt_track_rms_ft` aynen: 2376,92 / 36,98 / 7945,46) |

Not: Mutlak 25 kt tavanı hâlâ kimse tarafından karşılanmıyor (göreli +%10 kuralı çalışıyor) — §7'de açık eksik.

### 2.3 Motor bandı ve statik itki (A3)

| Tanım / yol | Toplam ölçek | `engine_patch` | Statik itki (A3 ölçümü, 1. adım) |
|---|---|---|---|
| legacy default 1×76000 N | 0,589147 | yamalı (motor-başı 0,589147; milthrust 10 486,8 / maxthrust 17 085,3) | **75 990,41 N** (oran 0,999874) |
| generated default 1×76000 N | 0,589147 | **applied True** (W12.1 öncesi bant dışıydı → stok 129 kN uçuyordu) | **75 990,41 N** (0,999874) |
| legacy / generated `example()` 2×76000 N | 1,178295 | yamalı (motor-başı 0,589147) | **151 980,83 N** (0,999874) |
| generated `conventional` 1×76000 N | 0,589147 | **applied True** (W12.1) | **75 990,41 N** (0,999874) |
| generated `flying_wing` 1×12000 N | 0,093023 | applied False — `thrust_scale bant dışı: 0.0930233 (toplam=1×12000.0 N; bant [0.3, 1.6]; ...)` | stok motor (12 kN hedefi tutmaz; preset değişmedi) |
| generated sentetik `single_20k` 1×20000 N | 0,155039 | applied False — `toplam=1×20000.0 N` | stok motor |
| **Varsayılan tanım** `default_aircraft_definition()` | **1×129000 N** (ölçek 1,0) | gerekmez / kimlik: motor dosyası stok F100-PW-229 ile bayt-eşit; `engine_patch_blocker` None | tanım = uçan motor (129 kN) |

Bant: `ENGINE_THRUST_SCALE_BAND = (0.30, 1.60)` → toplam 38 700–206 400 N. Kanıt: `tests/test_physics_w10.py` (16 test), `tests/test_w12_d1_engine_patch.py` (10 test), `tests/test_w12_d1_multimotor.py` (24 test), `tests/test_flight_variant.py` (22 test), `tests/test_w11_integration.py` (23 test), `tests/test_baseline_gate.py` (15 test) — tümü geçiyor; A3 scratch `d31_a3_results.json`.

### 2.4 Adil kıyas (`fair_incumbent`) — tanım ve bütçe (A4)

- **Tanım:** her finalist için iki koşum: (1) `eval_finalist` = aday gövde + adayın sentezli AP'si; (2) **`fair_incumbent`** = **şampiyon gövde + adayın sentezli AP'si** (aynı otopilot → yalnız gövde etkisi). `evaluate_promotion(cand_rows, fair_rows)` → `candidate["screening"]` (= `evaluation`; güvenlik vetoları, yakıt GA'sı, Pareto); gerçek şampiyona (şampiyon gövde + şampiyon AP) göre kıyas bilgi amaçlı `evaluation_vs_champion`. `promising`, `_best_promising`, `_best_finalist` ve onay adil `screening`'i kullanır. Onay havuzlarında (250/500 çift) şampiyon tarafı `confirm/<r1|r2>/fair_incumbent` koşumudur (şampiyon gövde + adayın AP'si; aday tarafı aday gövde + adayın AP'si) → karar gövde katkısını izole eder. Attribution: `combined` (aday gövde+AP), `autopilot_only` = **fair satırları yeniden kullanılır (ek uçuş yok)**, `champion` (şampiyon gövde+AP), `airframe_only` = aday gövde + `DEFAULT_AUTOPILOT_DEF` (1×count uçuş); bloklarda `airframe`/`autopilot`/`same_autopilot` bayrakları; `baseline="fair_incumbent_same_autopilot"`.

| Bütçe kalemi (gen başına, count=20, n_ok=16) | Önce (D3) | Sonra (D3.1) |
|---|---|---|
| taban (`base`: şampiyon + 4 finalist × count) | 100 | 100 |
| adil taban (`fair_incumbent`: n_finalist × count) | — | **80** |
| katkı (`attribution`: `airframe_only` × count) | 40 (2×count) | **20** (1×count) |
| ön eleme (`prescreen`: n_ok × 4) | ≤ 64 | ≤ 64 (aynı) |
| onay (`confirm`) | 0 / 500 / 1000 | 0 / 500 / 1000 (aynı) |
| **Toplam (onaysız / 250 onaylı / 500 onaylı)** | 204 / 704 / 1204 | **264 / 764 / 1264** |

Kanıt: `tests/test_w12_d3_loop.py` (2 nesil: 2020 uçuş = 200+160+40+120+1500; gen0 756 = 100+80+20+56+500; gen1 1264 = 100+80+20+64+1000; ladder 1256; held250 756; no_promising 256; attribution çağrıları 10 = 1 şampiyon + 4 finalist + 4 fair + 1 airframe_only; onay çağrıları `confirm_candidate` + `confirm_fair_incumbent`).

### 2.5 Sert iniş toleransı (`HARD_LANDING_TOLERANCE_RATE = 0.01`) (A4)

| Havuz | Aday sert iniş | Şampiyon | Oran | Veto? |
|---|---|---|---|---|
| 250 çift | 1 | 0 | 0,004 | **yok** (terfi sürer) |
| 250 çift | 2 | 0 | 0,008 | yok |
| 250 çift | 3 | 0 | 0,012 | **`hard_landing_artisi`** (held) |
| 250 çift | 3 | 3 | 0,012 | yok (sayı artışı yok — VE kuralı) |
| 100 çift | 1 | 0 | 0,010 | yok (eşitlik ihlal değil) |
| 100 çift | 2 | 0 | 0,020 | **veto** |
| 20 çift | 1 | 0 | 0,050 | **veto** |

Diğer güvenlik maddeleri değişmedi: `crash_artisi` katı; `inis_g_ihlali` mutlak p90 > 3,0 G; `temas_hizi_hatasi` medyan |hata| ≤ 15 kt; `hiz_takibi_yetersiz` göreli +%10 + koşullu 25 kt tavanı. `thresholds.hard_landing_tolerance_rate = 0.01`; ayrıntı satırı: `hard_landing_artisi: aday 3 > şampiyon 0 sert iniş (oran 0.012 vs tolerans 0.010; oran aşıldı=True)`. Kanıt: `tests/test_w12_d2_selection.py::test_veto_hard_landing`, `tests/test_w12_d4_acceptance.py::test_reproducibility_safety_or_full_rate_rule`.

### 2.6 Fitness farklılaştırması (A4; küçük iyi)

| Aday durumu | Önce (D3) | Sonra (D3.1) | Örnek |
|---|---|---|---|
| uçan + güvenlik ok + yakıt kanıtı | `fuel_rel_delta` | aynı | −0,05 |
| uçan + güvenlik ok + yakıt kanıtı yok | 1,0 | 1,0 | 1,0 |
| uçan + güvenlik vetosu | 10 + 0,1·kod | aynı | 10,1 |
| uçuş hatası | 50 | 50 | 50 |
| finalist değil (sentez-ok) | **75 (düz)** | **60 + 25(1−full_rate) + 8(crash+hard) + 6·obj_norm + 0,001·index** | en iyi 60,003; 3/4 full + 2 kaza + obj_norm 1 + index 15 → 96,265 |
| sentez başarısız | 100 (düz) | **100 + 5·obj_norm** (objective yoksa 100) | 100 / 102,5 |
| ekran reddi | 200 (düz) | **150 + 0,001·index** | c08 → 150,008; c11 → 150,011 |
| öneri reddi (dup dâhil) | 300 (düz) | **200 + 0,001·index** | 200,005 |

`obj_norm`: o nesil sentez-ok adaylar arasında `objective_selected` (yoksa `objective_stage1`) sıra-normalizasyonu (0 en iyi … 1 en kötü; `_objective_norm_ranks`). Kanıt: `tests/test_w12_d3_loop.py::test_fitness_differentiation_objective_norm_and_stage_values` (uçtan uca: 10 finalist-dışı adayın fitness'ı tekil, [60,100), düz 75 yok; ekran c08/c11 = 150,008/150,011).

### 2.7 Tohum ofseti (A4)

`offset = base_seed mod 43` (`seed_offset_for`; `W12_SEED_OFFSET_MOD=43`); kaymalar: sentez +10, eval +5, onay +2 (`SYNTH_SEED_OFFSET_STRIDE=10`, `EVAL_SEED_OFFSET_STRIDE=5`, `CONFIRM_SEED_OFFSET_STRIDE=2`).

| `base_seed` | ofset | sentez `synth_seed_for(g)` | eval `eval_seed_for(g)` | onay `confirm_seed_for(g)` (+7 ikinci 250) | en fazla nesil |
|---|---|---|---|---|---|
| 43 (varsayılan; eski pinler birebir) | 0 | 1000 + g (1000–1066) | 1500 + g | 5000 + 15g (5000, 5015 …) | 67 |
| 47 | 4 | **1040 + g** | **1520 + g** | **5008 + 15g** → ikinci **5015 + 15g** (gen0 5008/5015; gen1 5023/5030) | **66** |
| 42 | 42 | 1420 + g (g ≤ 60 → 1480) | 1710 + g | 5084 + 15g (son gen 5984/5991) | **61** |
| 0 / 86 | 0 | 1000 + g | 1500 + g | 5000 + 15g | 67 |

`W12_SYNTH_SEED_MAX = 1486` (1000 + 66 + 42·10), `W12_SYNTH_SEED_MIN = 1000`. Geçersiz `base_seed` (negatif, bool, metin) → `ValueError` / CLI çıkış 2 (`--seed -1` → "negatif olmayan tamsayı"); sınır aşımı `run_w12_generations` → `ValueError("en fazla 66/61 …")`, CLI `--seed 47 --n 67` → `--n 1..66`. Kanıt: `tests/test_w12_d3_loop.py::test_constants_seed_bands_and_helpers`, `test_seed_offset_47_shifts_synth_eval_confirm_and_generation_limit` (seed 47: tüm adaylar 1040; eval/fair 1520 senaryoları `m1520-*`; onay 5008/5015; bütçe 1124 = 40+32+8+44+1000), `test_parameter_validation_errors`, CLI dry-run pinleri (43 ve 47).

### 2.8 A2: sensör gürültüsü havuzu + structured marjlar + onarım

| Ölçüm | Önce (W12 D2) | Sonra (W12.1) |
|---|---|---|
| Ayar havuzu | 2 descent + 2 flare (sabit indeksler 3,4 / 4,10) | **6 parça**: 3 descent + 3 flare (`_DESCENT_SCENARIO_INDICES = (3,4)`, `_FLARE_SCENARIO_INDICES = (4,10)` + seçilen sensor_noise descent + kalan en güçlü sensor_noise flare; uygun yoksa klon `m<seed>-900003` sensor_noise/approach/0,6). Örnek: seed 0 → 1000: descent [m1000-000003, 000004, 000009], flare [000004, 000010, 000011]; seed 5 → 1005: descent [000003, 000004, 000019], flare [000004, 000010, 000009]; seed 3 → 1003: descent [000003, 000004, **900003**], flare [000004, 000010, 000009] |
| Parça çağrısı bütçesi | 96 (4+4 parça) | **108** (arama 102 + marj onarımı 6; 17 arama adayı) |
| `hard_landing` cezası | yok | `DEFAULT_WEIGHTS["hard_landing"] = 25.0` (`max_g_land > 3.0`) |
| `speed_track_rms_kt` tüketicisi | 25 kt tavanı anlamsız yükseklikte | TAS-rampa (~62–64 kt adaylar); **25 kt mutlak tavanı hâlâ karşılanmıyor** (göreli +%10 çalışıyor) |
| sensor_noise alt kümeleri (A2 ölçümü) | eski W12 otopilotu: 11/12 full; 20/20 `hard_landing` (gürültülü iniş) | yeni sentez: **1/12** full (tek sınır uçuş G 3,10) ve **0/20** hard_landing; temas hızı medyanı 4,83 / 7,86 kt |
| Structured marjları (seçilen yöntem) | yalnız LQR bloğu ölçülüyordu; structured PM raporlanmıyordu | LQR: 5 nokta, GA 100 dB / PM 81,2°; **structured: GM 100 dB / PM min 46,98°** (nokta 0–4: 53,1 / 52,7 / 50,1 / 49,4 / 47,0°) — `stage1_margins`; onarımdan önce gaz kanalı PM 30,7–33,7° (< 45°) → `_repair_structured_gains` (default sentez: `fw_throttle_kp 0.001→0.002`; probe: `kp 0.001→0.0015`, `ki 0.0004→0.0002`; 2–9 deneme) → **PM 46,98° / 47,39°** (≥ 45°) |
| Gerçek sentez (default uçak, seed=0) | 102,35 s · 38/40 · medyan \|hata\| 3,44–3,95 kt · PM 81,20° · 96 parça çağrısı | **126,7–136,1 s** (A2 JSON 126,68 s; yeniden koşu 132,3 / 136,1 s) · **39/40** · medyan **7,11 kt** (8,19 / 6,195) · structured PM **46,98°** · 114 çağrı (102 arama + 6 onarım + 6 LQR); `method="structured"` (LQR 484,79 ≥ 248,49) |
| Probe (default + 18,6 m kanat, seed=5 → havuz 1005) | 106,59 s · 19/20 · medyan 8,21 kt · PM 87,42° | 147,7–203,6 s · **19/20 + 1 partial** (`m1100-000009`), medyan **3,62 kt**, structured PM **47,39°**, 112 çağrı |
| Determinizm | — | aynı tohum iki koşu (default & probe) `elapsed_s` dışında birebir aynı; `to_definition` kayıpsız; şema hatası 0; `flare_authority=twin`, eg 36 anahtar (A2 scratch `determinism_d31.log`) |

Kanıt: `artifacts/w12_gate2/default_synth_gate_d31.json`, `default_base_gate_d31.json`; A2 scratch `synth_run1_default.log`, `synth_run1_probe.log`, `determinism_d31.log`; testler `tests/test_w12_d2_synthesis.py`, `tests/test_w12_d2_controller.py`.

## 3. KAPI 1 yeniden doğrulama

Komut (repo kökü):

```powershell
.\.venv\Scripts\python scripts\baseline_gate.py --mode all --json artifacts\w12_gate1\gate1_d31.json
```

Çıktı (özet; tam JSON `artifacts/w12_gate1/gate1_d31.json`):

```
== W12 D1 TABAN KAPISI (KAPI 1) ==
== gate == uçak example (jet_f16class_g000) · otopilot default · 40 uçuş · 20 işçi · 21.96 sn
  tohum 44: full 19/20 · partial 0 · failure 1 · medyan temas 195.25 kt · medyan |hata| 45.235 kt · max G 3.1667 · sebepler {"hard_landing": 1}
    başarısız: m44-000013 · failure · ['hard_landing'] · maxG 3.1667
  tohum 145: full 20/20 · partial 0 · failure 0 · medyan temas 208.65 kt · medyan |hata| 58.64 kt · max G 2.9347 · sebepler {}
  TOPLAM: full 39/40 (97.5%) · eşik 38 · medyan |hata| 55.905 kt · GEÇTİ
== continuity == tohum 44 · 20 senaryo × 2 (450 vs 449 kt) · 19.04 sn
  450 kt full 19/20 · 449 kt full 19/20 · fark 0 (eşik ≤ 1) · GEÇTİ
== symmetry == uçak example_two_engine · 2 motor · gaz 0.5 · 0.02 sn
  itki (lbf): [10291.2531, 10291.2531] · göreli fark 0.0000% (eşik < 1.0%) · GEÇTİ
== static-thrust == uçak example_two_engine · 2 motor · 0.02 sn
  toplam itki 151.98 kN / beklenen 152.00 kN · oran 0.9999 (tolerans ±3.0%) · GEÇTİ
KAPI 1: GEÇTİ · süre 41.06 sn
JSON: artifacts\w12_gate1\gate1_d31.json
```

| Ölçüt | Şart | Ölçüm (W12.1) | Durum |
|---|---|---|---|
| Taban kapısı (varsayılan 1×129000 N) | ≥ 38/40 | **39/40 (%97,5)** — tohum 44: 19/20 (m44-000013 `hard_landing` G 3,1667); tohum 145: 20/20 | **GEÇTİ** |
| Süreklilik (450 ↔ 449 kt) | fark ≤ 1 uçuş | 450 kt 19/20 · 449 kt 19/20 → **fark 0** | **GEÇTİ** |
| Simetri (`example_two_engine`, 2 motor) | göreli fark < %1 | itki [10291,2531; 10291,2531] lbf → **%0,0000** | **GEÇTİ** |
| Statik itki (`example_two_engine`, 2×76000) | ±%3 | 151,98 kN / 152,00 kN → **oran 0,9999** | **GEÇTİ** |

Toplam süre 41,06 sn; JSON: `artifacts/w12_gate1/gate1_d31.json`. Not: `symmetry` / `static-thrust` `example_two_engine` (2×76000 N) kullanır — 129 kN'lik varsayılan `example` için motor yaması gerekmez (ölçek 1,0, stok motor kimlik; `test_default_aircraft_definition_single_engine_129000_matches_flying_engine`).

## 4. KAPI 2 D3.1 doğrulama tablosu

| Parça | Şart | Ölçüm (W12.1) | Durum |
|---|---|---|---|
| **Lineer model** | Sonlu farkla baskın modlarda en çok %10 fark | `tests/test_w12_d2_linear.py` → **5 test (tümü geçti)** (determinizm/izolasyon/geçersiz nokta + 2 motorlu `example()` noktası `ok=True`, `within_10pct=True`, `max_rel_diff ≤ 0.10`, `fcs_states_included=False`, kütle 7760,78 kg ± 1,0; varsayılan 129 kN ile trim noktaları testlerde güncel) | **GEÇTİ** |
| **Sentez, sağlam taban** | En az 38/40 | **39/40 (%97,5)** — tohum 44: **20/20**; tohum 145: **19/20** (tek kayıp `m145-000011 hard_landing`, max_g 6,1047). Sentez (seed=0): `structured`, ~127 s, 114 parça çağrısı (102 arama + 6 onarım + 6 LQR), PM structured **46,98°** / GM 100 dB, LQR bloğu PM 81,2° (484,79 ≥ 248,49 → structured); `artifacts/w12_gate2/default_synth_gate_d31.json` | **GEÇTİ** (38/40 sınırının üstünde; D2: 38/40) |
| **Sentez, sondanın 18,6 m kanadı** | Yeni havuzda en az 15/20 | A2 D3.1 probe (seed=5): **19/20 (%95)** — 1 partial (`m1100-000009`), medyan \|hata\| **3,62 kt**, structured PM **47,39°**; süre ~148–204 s (A2 scratch; bağımsız A5 koşusu yapılmadı, A2 logları okundu) | **GEÇTİ** (19 ≥ 15) |
| **Temas hızı** | Medyan hata en çok 15 kt | Sentezli taban: **7,11 kt** (tohum 44: 8,19; tohum 145: 6,195; n=39 temas); varsayılan otopilot: 55,905 kt (taban otopilotun kendi hatası; KAPI 2 şartı sentezli otopilot içindir); 18,6 m probe: 3,62 kt | **GEÇTİ** |
| **Gövde önerisi** | Tanımdaki kütle, bütçeyle en çok %2 farklı | `tests/test_w12_d2_codesign.py` → **23 test (tümü geçti)** (taban: `mass_budget_diff_pct = 0,0`; varsayılan 129 kN motor kütlesiyle CG 0,309 → kutu içi, `box_boundary.ok=True`, `at_bound=[]`, uyarı yok; S9 büyüme örneği; adım sınırı; determinizm; `AircraftDefinition.from_dict(new_def).to_dict() == new_def`) | **GEÇTİ** |
| **Uçuş hızı** | En az 2 kat; 40 uçuşta sonuç etiketleri aynı | Değişmedi (W12 D1 sıkılaştırması): tek uçuş ~1,8–2,0×, paralel **1,62×** < 2× (`artifacts/w12_gate2/speed_measure.json` D2 ölçümü); W12.1'de ek hız iyileştirmesi yapılmadı | **KISMİ** (değişmedi) |
| **Seçim** | Sentetik testte: aynı aday en çok %5 terfi eder, %5 daha iyi yakıt seçilir | `tests/test_w12_d2_selection.py` → **26 test (tümü geçti)**; üç dosya birlikte: **54 passed, 47,92 s**. Monte Carlo (`test_monte_carlo_same_candidate_better_slow_and_small_n`): aynı aday 250 çift/100 tekrar terfi ≤ %5; %5 daha iyi aday terfi ≥ %80; yavaş aday %100 held; n=40 %5 iyi aday → %100 need_more/250; tolerans testi 250'de 1–2 sert iniş → veto yok, 3 → veto, 100'de 1 → yok, 2 → veto, 20'de 1 → veto | **GEÇTİ** |

Kanıt JSON'ları: `artifacts/w12_gate2/default_synth_gate_d31.json`, `default_base_gate_d31.json` (A2); `artifacts/w12_gate2/linear_probe.json`, `codesign_probe.json`, `selection_mc.json`, `speed_measure.json` (D2 ölçümleri; şema/alanlar W12.1'de değişmedi). A5'in D3.1 özeti: `artifacts/w12_gate2/kapi2_d31_dogrulama.json` (bu raporun tablo sayıları).

## 5. A5 değişiklikleri — pin güncellemeleri ve yeni testler

Ayrıntılı dosya:test → eski/yeni tablo teslim raporundadır; özet:

- **Motor/129 kN (A3 pinleri):** `test_physics_w10.py` (bant 0.30–1.60; 1×76000 bant içi; dışarıda 1×20000/1×12000; `single_weak` 1×20000; 1×76000 export yamalı), `test_flight_variant.py` (`test_single_20000_definition_engine_patch_skipped_explicitly`, `jet_single_20000`), `test_w12_d1_engine_patch.py` (`conventional` artık `applied True`; sentetik `single_20k` skip), `test_w12_d1_multimotor.py` (bant 0.30–1.60; 1×76000 `is None`; flying_wing/20000 dışarıda), `test_w11_integration.py` (conventional applied / flying_wing skip dalları), `test_baseline_gate.py` (`example` 129000; yeni `test_default_aircraft_definition_single_engine_129000_matches_flying_engine`).
- **İniş/TAS (A1 pinleri):** `test_w9_fixes.py` (grace sabitleri 60/1500/2,0/rollout 5,0), `test_w10_flight.py` (hdot eşiği 2,0; 1,99→True / 2,01→False; AGL 500,1→True / 1500,1→False; yeni `test_wow_property_state_reader_and_clean_sensor_channel`; yeni `@slow @sim` `test_real_flight_wow_touchdown_grace_rollout_and_tas_speed_track`).
- **A2 pinleri:** `test_w12_d2_controller.py` (`len(_EG_DEFAULTS) 31→35`, `p5_speed_margin_kt 20`, faz-5 tavanı 170 kt, speedbrake eşikleri 170/190/200, `flare_sink_fps 7,0` → `theta_normal 0,01204`, `theta_later 0,01404`; yeni `test_flare_law_agl_scheduled_sink_profile_and_hold_agl_band`), `test_w12_d2_synthesis.py` (`SEGMENT_CALL_BUDGET 108`, `len(ENERGY_PARAMS) 13`, `DEFAULT_WEIGHTS + hard_landing`, havuz kimlikleri 6 parça + klon `m1003-900003` + `_pool_scenarios_meta` `cloned=True`, `len(energy_guidance) 36`, `stage2.segment_calls 6`, `margins` seçilen yöntem + `stage1_margins`/`stage2_margins`, `margin_repair` pinleri, `unstable` → `ok=True` structured PM 46,18° / LQR GM −8,17 dB; yeni `test_structured_point_margins_throttle_pm_and_repair_helpers`, `@sim` `test_sim_structured_point_margins_throttle_pm_and_repair` (gerçek nokta: kp 0,001 → gaz PM 33,699° < 45°; kp 0,002 → 53,132° ≥ 45°; onarım geçer); slow gerçek sentez: havuz 3+3 + `stage1_margins`/`stage2_margins`/`margin_repair`/`scenarios` 6), `test_w12_d2_segments.py` (approach 182,9 kt / hata 32,91 / batış 0,666 m/s / maxG 2,0103), `test_w12_d2_dryden.py` (PIN 182,9 / 0,666 / 2,0103 / 32,91), `test_w12_d2_codesign.py` (varsayılan 129 kN → CG 0,309; `box_boundary.ok=True`, `at_bound=[]`, `warning=""`, `reasons=[]`), `test_w12_d2_summary_fields.py` (değişmedi, geçiyor).
- **A4 pinleri:** `test_w12_d2_selection.py` (`HARD_LANDING_TOLERANCE_RATE` sabiti; `test_veto_hard_landing` tolerans matrisi), `test_w12_d3_loop.py` (36 test: harness `fair_incumbent` rolü/çağrı türü; 2 nesil 2020 uçuş, bütçe kalemleri; adil kıyas kanıtı −0,256 vs −0,304; attribution 10 çağrı + bayraklar + `autopilot_only` = fair satırları; ladder 1256 / held250 756 / no_promising 256 / screen_fail 112 / synth_fail 132 / attr 256 / base_failed 56/96 hedefi; onay çağrıları `confirm_candidate` + `confirm_fair_incumbent`; tohum ofseti 47; fitness farklılaştırma; eski state'te `prescreen`+`fair_incumbent` 0; CLI dry-run/özet metinleri + `--seed -1` / `--seed 47 --n 67` hataları), `test_w12_d4_acceptance.py` (1/100 sert iniş toleranslı → geçer; 2/100 → veto).
- **CI:** `.github/workflows/ci.yml` `push.branches: [main, w12-onarim]` (+yorum); `yaml.safe_load` doğrulaması (`on.push.branches`, işler, adımlar).
- **Sözleşme:** `contracts/schemas/flight_summary.schema.json` `speed_track_rms_kt.description`; `contracts/README.md` W12.1 notu (sürüm 1.3.0 kaldı).

## 6. KAPI 3 — seed 47 koşusu (koordinatörce yapılacak)

Önerilen komut (repo kökü; çıktı kökü `artifacts\w12_gate3_seed47`, gitignored):

```powershell
python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 47 --root artifacts\w12_gate3_seed47 --max-minutes 0
```

Tohumlar (seed 47 → ofset 4): sentez **1040 + g**, değerlendirme/ön eleme **1520 + g**, onay **5008 + 15g** (ikinci 250: **5015 + 15g**), nesil sınırı 66 (5 sorun değil); sentez havuzu A2'de `1000 + (seed mod 1000)` → 1040–1044.

**Beklenen bütçe/flight (nesil başına; `count=20`):** `base` 100 (5×20: şampiyon + 4 finalist) + `fair_incumbent` 80 (4×20) + `attribution` 20 (1×20, `airframe_only`) + `prescreen` `n_ok×4` (≤ 64; genelde 52–64) + `confirm` 0 / 500 (250 çift) / 1000 (500 çift). 5 nesil için örnek toplam (tüm adaylar sentez-ok 16 ve her nesil 250'de karar verirse): `5 × (100+80+20+64) + 2500 = 1320 + 2500 = 3820` uçuş; `flight_budget_breakdown = {base: 500, fair_incumbent: 400, attribution: 100, prescreen: ≤320, confirm: 500–5000}`. Onay 500'e çıkan her nesil +500; umut veren yoksa o nesil onaysız (−500). `flights_total == flight_budget` beklenir (eksik satır yoksa). Ölçülecek KAPI 3 satırları: 0 altyapı hatası (`errors==[]`, `completed==5`), `safety_pass_rate ≥ 0,50` (`safety_finalists.passed/total`), `distinct_airframes_flown ≥ 10`, `flights_total ≤ flight_budget`; rapor `w12_report.json`dan `docs/w12_d3_raporu.md` §5 tablosuna işlenecek.

## 7. Kalan eksikler / dürüst notlar

1. **25 kt mutlak hız-takibi tavanı hâlâ karşılanmıyor:** TAS-rampa ölçümüyle varsayılan ~80 kt, W12 adayları ~62–64 kt; `hiz_takibi_yetersiz` kuralı göreli +%10 ile çalışıyor, mutlak 25 kt tavanı yalnız şampiyon da ≤ 25 kt ise uygulanıyor. Eşik değiştirilmedi.
2. **Varsayılan kapıda tek `hard_landing`:** sentezli taban 39/40; kayıp `m145-000011` (max_g 6,1047 — gürültü/dalış sınır uçuşu). Taban otopilotta `m44-000013` (G 3,1667).
3. **sensor_noise tek sınır uçuş:** sentezli otopilot 1/12 gürültü alt kümesinde başarısız; tek sınır uçuş G **3,10** (3,0 eşiğinin hemen üstünde).
4. **Probe (18,6 m kanat) 19/20:** 1 partial (`m1100-000009`); medyan 3,62 kt, PM 47,39°.
5. **LQR seçilmiyor:** gerçek sentezde `method="structured"` (LQR aynı havuzda daha kötü: 484,79 ≥ 248,49; D2: 263,89 ≥ 185,41; D3.1 probe: 282,46 ≥ 278,11 — yakın). LQR blok marjları geçerli (PM 81,2°) ama objective'i geçmiyor.
6. **Marj payı dar:** structured PM min 46,98° (eşik 45°; pay ~2°); onarım merdiveni bu payı 30,7–33,7°'den 47°'ye çıkarıyor ama başka uçak tanımlarında tekrar onarım gerekebilir.
7. **`tuning_pool.sensor_noise` indeks 4 iki kez (kozmetik):** aynı senaryo (ör. m1003-000004) hem descent hem flare'de kullanılabiliyor; `sensor_noise` özet listesi bu yüzden yinelenen kimlik içerebilir (bilgi amaçlı; seçim mantığını etkilemez).
8. **KAPI 3 seed 47 koşusu yapılmadı** (bu dalgada A5 tarafından başlatılmadı; §6 komutu ve beklenen bütçe). KAPI 3'ün önceki iki koşusu (fail_safety %35; ikinci koşu %45) bu dalganın gerekçesidir; D4 koşuları KAPI 3 geçilene kadar başlatılmamalıdır.
9. **Testler:** tam paket sayıları §8'de; yeni `@slow @sim` testler (gerçek WOW/TAS uçuşu 2 uçuş ~21 s; gerçek sentez 1 test ~127–136 s) tam pakete dâhildir ve süreyi uzatır.

## 8. Doğrulama özeti (A5)

- **`ruff check .`** → **All checks passed** (tüm depo; değişen dosyalar `tests/*`, `contracts/*`, `.github/workflows/ci.yml`).
- **Tam paket** (`.venv\Scripts\python -m pytest -q -o addopts="" --durations=10`; sim + slow dâhil):
  - 2. koşu (temiz): **2087 passed in 540,92 s (9 dk 00 sn)**, 0 kırık, 0 atlama.
  - 1. koşu: 2086 passed, 1 failed — `tests/test_admin_security.py::test_origin_validation_blocks_cross_origin` (`ConnectionAbortedError [WinError 10053]`; yerel HTTP bağlantısı kopması — W12.1 ile ilgisiz flake; aynı test izolasyonda 3/3, dosyada 21/21 ve `-m "not slow"` taramasında geçti). Kod değişikliği yapılmadı (admin alanı bu dalganın kapsamı dışında), 2. tam koşu temiz geçti.
  - En yavaşlar (2. koşu): `test_w12_d2_synthesis.py::test_real_synthesis_default_aircraft_seed0` 124,74 s (slow+sim; W12.1'de ~125–136 s); `test_flight_variant.py::test_real_export_and_run_flight_geometry_variant` 17,31 s; `test_w10_flight.py::test_profile_approach_speed_160_vs_180_and_cruise_450_vs_449_real_flight` 13,87 s; `test_w12_d2_selection.py::test_monte_carlo_same_candidate_better_slow_and_small_n` 11,15 s; `test_w10_flight.py::test_real_flight_wow_touchdown_grace_rollout_and_tas_speed_track` 8,80 s (yeni); `test_w12_d2_synthesis.py::test_fake_determinism_and_seed_effect` 8,11 s.
  - Ön koşu `-m "not slow"`: 2084 passed, 2 deselected, 419,47 s (D2: 2003 → D3: 2032 → koordinatör D3.1 öncesi 2078 → W12.1 sonu 2087; yeni: `test_w12_d3_loop` +2 = 36, `test_w12_d2_synthesis` +2 = 17, `test_w12_d2_controller` +1 = 20, `test_w10_flight` +2 = 21, `test_baseline_gate` +1 = 15).
  - Loglar (scratch, repoda değil): `%TEMP%\ivmex\w12\d31\a5\full_pytest_rerun.log`, `full_pytest.log`, `nonslow_sweep.log`, `gate1_d31.log`.
- **Dosya başına test sayıları (son durum):** `test_w12_d3_loop.py` 36; `test_w12_d4_acceptance.py` 39; `test_w12_d2_synthesis.py` 17 (16 non-slow + 1 slow); `test_w12_d2_controller.py` 20; `test_w12_d2_selection.py` 26; `test_w12_d2_codesign.py` 23; `test_w12_d2_linear.py` 5; `test_w12_d2_segments.py` 4; `test_w12_d2_dryden.py` 31; `test_w12_d2_summary_fields.py` 26; `test_w12_d1_engine_patch.py` 10; `test_w12_d1_multimotor.py` 24; `test_w10_flight.py` 21; `test_w9_fixes.py` 12; `test_physics_w10.py` 16; `test_flight_variant.py` 22; `test_w11_integration.py` 23; `test_baseline_gate.py` 15.
- **Kapılar:** KAPI 1 `artifacts/w12_gate1/gate1_d31.json` (GEÇTİ, 41,06 s); KAPI 2 özeti `artifacts/w12_gate2/kapi2_d31_dogrulama.json` (GEÇTİ; hız satırı KISMİ — değişmedi); KAPI 3 seed 47 koşusu **yapılmadı** (koordinatör; §6).
- **Kapsam denetimi:** `git status --short` → A5 değişiklikleri yalnız `.github/workflows/ci.yml`, `CHANGELOG.md`, `contracts/README.md`, `contracts/schemas/flight_summary.schema.json`, `docs/w12_d31_duzeltme_raporu.md` (yeni), `tests/test_*.py` (18 dosya); kaynak dosyalar (`airframe/*`, `orchestrator/*`, `px4_twin/*`, `runner_jsbsim/*`) A1–A4'ün commit'siz değişiklikleridir — A5 dokunmadı; `git add/commit/checkout/restore` kullanılmadı; README/pyproject/scripts değişmedi.

## 9. KAPI 3 seed 47 gerçek koşusu (koordinatör, 2026-12-24)

Komut: `python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 47 --root artifacts\w12_gate3_seed47 --max-minutes 0`
(11:44:56–12:34:09, **2950,07 sn = 49,2 dk**, çıkış 0; JSON `artifacts/w12_gate3_seed47/w12_report.json`).

| Ölçüt | Şart | Ölçüm | Durum |
|---|---|---|---|
| Nesil / altyapı | 5 nesil, `errors == []` | 5/5 tamam, `failed=0`, `errors=[]`, `stopped_reason="completed"` (nesil süreleri 568,0 / 529,1 / 541,9 / 606,3 / 704,3 sn) | **GEÇTİ** |
| Güvenlik geçen aday | ≥ %50 (10/20) | **0/20 = %0,0** (`safety_finalists 0/20`; beş nesilde de `promising=[]`, onay havuzu hiç tetiklenmedi) | **KALDI** |
| Uçan farklı gövde | ≥ 10 | **21** (`distinct_airframes_flown=21`) | **GEÇTİ** |
| Uçuş bütçesi | `flights_total ≤ flight_budget` | 1280 / 1280 = `base 500 + fair_incumbent 400 + attribution 100 + prescreen 280 + confirm 0` | **GEÇTİ** |
| Determinizm/resume/sürüm | testler | `tests/test_w12_d3_loop.py` 36/36; seed 47 ofseti (sentez 1040+g, eval 1520+g, onay 5008+15g) koşuda kullanıldı (`score_version="w12-v1"`) | **GEÇTİ** |

**KAPI 3 sonucu: KALDI** (güvenlik %0,0 < %50; önceki iki koşu %35 ve %45 idi). Şampiyon değişmedi (gen_000 tabanı,
129 kN, boş 6400 kg, fingerprint `9b8ffda2d75f`); terfi yok.

**Neden — dürüst ölçüm ortaya çıkardı:** D3.1'in gerçek temas algılama (`gear/wow`) + grace-rollout ile ±0,5 sn
iniş-G penceresi, aday gövde + sentezli otopilot uçuşlarında iniş G'sini artık tam ölçüyor. Seed 47 finalistleri:
cand full 4–17/20 (fair incumbent = şampiyon gövde + **aynı** aday AP: 9–20/20 full). Vetolar: `hard_landing_artisi`
(çoğunlukla `hard_landing_artisi` + `inis_g_ihlali`), `inis_g_ihlali` (G p90 3,1–7,2 > 3,0), `temas_hizi_hatasi`,
`crash_artisi`; 1 vakada `hiz_takibi_yetersiz`. Tipik desen: temiz hızla (137–141 kt, |hata| 10–13 kt) inen aday
1,6–1,9 m/s batışla G 3,28–3,49 ile sınırda `hard_landing` oluyor (g000-c09: 4 senaryo; m1520-000012…19);
g000-c03 (S 28,6 m², tv 0,62) G 4,07–4,28; g000-c01 (S 25,6 m², cg 0,336) 6 `no_touchdown_float` + 4 HL.
**Adil taban da kırılgan:** g000-c03'te şampiyon gövde + aynı AP 14/20 full (6 HL) — yani sentez (6 parça: 3 descent +
3 flare, 1040+g havuzu) aday gövdelere ve yeni havuza seed 0'daki 39/40 başarısını genelleştirmiyor; W12 flare
yasasının AGL zamanlı batış profili (7→2 ft/s) + 17 adaylık arama bütçesi, rüzgâr/kütle/gürültü çeşitliliğinde G'yi
3,0 altında tutmaya yetmiyor. Sensör gürültüsü düzeltmesi seed 0'da çalıştı (gürültü alt kümesi 11/12→1/12,
20/20→0/20), ancak yeni ölçümle sınırda G>3 kuyrukları öne çıktı.

**Sonuç:** Kullanıcı bulguları 1, 2, 3 (ve 5, 6 + veto toleransı, TAS-rampa metriği, CI dal tetiklemesi) düzeltildi;
KAPI 1 (`39/40`) ve KAPI 2 (`39/40`, medyan 7,11 kt, probe 19/20) yeniden doğrulandı. KAPI 3 yeni tohumla tekrarlandı
ve **güvenlik oranı %0/20 ile kaldı**; eşik gevşetilmedi, D4 (20 nesillik koşular + 9000 son denetimi + sürüm)
başlatılmadı. Sıradaki iş: sentezin iniş-G sağlamlığını artırmak (ör. tam-görev yakıt-yanmış kütleli descent
parçası / daha geniş ayar havuzu / `hard_landing` cezası ve arama bütçesi ayarı / daha güvenli flare batış
varsayılanı) ve KAPI 3'ü tekrar koşmak; ayrıca kullanıcı bulgusu 4 (süpürme/sivrilme duyarlılığı) yeni 129 kN
itkiyle henüz ölçülmedi.

## 9. W12.2 devam notu (2026-12-24)

Kullanıcının `4a05996` incelemesi sonrası W12.2 iniş odaklı düzeltme turu başladı (ayrıntı:
`docs/w12_2_inceleme_duzeltme_raporu.md`). Bu rapordaki A1/A2/A3/A4 düzeltmeleri W12.1
tabanıdır; W12.2'de A1 fiziksel CG (`cg_offset_m`), A3 `cg_trim` pointmass, A4 ön eleme
ayrı tohum bandı + sayı tabanlı sert iniş toleransı + taban gövde tek sentezi eklendi;
A2 sentezi yeniden tasarlanıyor; A5 ara kapı betiği `scripts/w12_2_autopilot_gate.py`
(5 tohum × 40 uçuş ≥ 38 tam) hazır. KAPI 1/KAPI 2/KAPI 3 sayıları W12.2 sonunda yeniden
koşulacak; bu rapordaki W12.1 sayıları o koşular öncesi referanstır.
