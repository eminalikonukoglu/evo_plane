# W10 — Analiz Bulgularının Uygulanması (8 Ajanlı Dalga, v0.18.0)

Tarih: 2026-12-23 · Taban: `v0.17.0` (`c56f1ea`) · Kaynak plan: `docs/w10_full_analysis.md` §5 (P0 #1–#12 + P1
#13–#21) · Yöntem: 8 paralel uygulama ajanı (SEL, CONTRACTS, EVOL, GAINS, PHYS, MULTI, CORE, UI-SCALE; dosya
sahiplikleri ayrık, `git add/commit` yok) + koordinatör entegrasyonu (pin düzeltmeleri, tailstrike doğrusallığı,
tam test, kısa koşu sondası, doküman/sürüm/tag).

**Sonuç:** **877 → 1171 test** (+294; hepsi yeşil, ~4–5 dk), `ruff check .` temiz; uçtan uca 3 nesillik
sondada (`artifacts/w10_probe`, 6 senaryo) 3/3 tamam, 0 hata, slim paired 36,6→19,2 sn; veto, gövde-parmak-izı
dedup, gradyan bacağı, `run_state.json`/`progress.json`, `status --root` gerçek koşuda çalıştı.

---

## 1. Ne değişti (iş paketi → dosya → öz)

### 1.1 W10-SEL — seçim/skor/karar (`orchestrator/selection.py`)

Yeni skor (sabit payda **1,55**; eksik anahtar 0):

```
G_içerik  = 0 k (g ≤ 3,0; 3,0 altında ÖDÜL YOK) | −(g−3) (3<g<4) | −1 (g≥4)
TS_içerik = −min(1,0, 10,0·tailstrike_rate)        (1/20 → −0,5; 2/20 → −1,0; 0–2/20 doğrusal)
skor      = clip( (1,0·tam + 0,25·yarı + 0,20·G_içerik + 0,10·TS_içerik) / 1,55 , 0, 1 )
```

- G anahtarı önceliği: `max_g_land_p90` → `max_g_robust` → `max_g_p99` → `max_g_peak`.
- Doğrulama: %100/G≤3 = **0,6452**; %100/G=4 = 0,5161 (ağır G artık %90+%10yarım/G=3,05 = 0,5903'e açık ara
  kaybeder); %100/G=3,25 = 0,6129 > 0,5903; %60 tam+%40 yarım/G=1 = 0,4516 < %100/G=3,0 (G 3,0 altında ödül yok).
- Yardımcılar: `second_highest(values)`; `paired_outcome_stats(cand, inc)` → `{b, c, n, delta_flight_score, se,
  p_value, n_incumbent_only}` (McNemar kesin p; b=5,c=0 → 0,03125); `classify_promotion(..., se=, veto_reasons=,
  z=1.645)` → `"promoted"|"held"|"gray"`; `decide_promotion(..., se=, veto_reasons=)` (veto/gray → HOLD;
  `PromotionDecision` + `se`, `veto_reasons`, `gray`). `PROMOTION_MARGIN=0,0001` korunur; eşik
  `max(PROMOTION_MARGIN, z·se)`.
- Koordinatör düzeltmesi: `TAILSTRIKE_PENALTY_RATE` 20→**10** (SEL'in `−min(1, 20·rate)` biçimi 1/20'de
  doyuyordu → 2/20 ek ceza üretmiyordu; artık 1/20 → −0,05/1,55, 2/20 → −0,10/1,55 doğrusal).
- `tests/test_selection_w9.py` güncellendi + yeni `tests/test_selection_w10.py` (16 test).

### 1.2 W10-MULTI — çok-nesilli sürücü (`orchestrator/multigen.py`, `cli.py`, yeni `chain_state.py`)

- **Karar:** `max_g_land_p90 = second_highest(max_g_land)` (yoksa `max_g_robust`), `maneuver_g90 =
  second_highest(max_g_flight/max_g)`; `paired_outcome_stats` → `se/b/c/p_value`; **4 veto:**
  `hard_landing_artisi`, `crash_artisi`, `inis_g_ihlali` (`max_g_land_p90 > 3,0`), `tam_basari_dususu` (aday tam
  oranı < şampiyonun); `gray` → `confirm_eval/genNNN_rK/{candidate,incumbent}` altında **2 bağımsız onay havuzu**
  (`seed+1000`, `seed+2000`, slim) → birleşik fark ortalaması + `sqrt(Σse²)/K` → tekrar karar; hâlâ gray → HOLD
  "onay belirsiz". Rapor/olay yeni alanları: `se`, `veto_reasons`, `gray`, `confirm_pools`, `paired_b/c/p_value`,
  `max_g_land_p90`, `maneuver_g90`, `incumbent_*`, `aircraft_fingerprint`, `duplicate_airframe_of`, `audit_score`.
- **Arama/çeşitlilik:** `recent_success_rates` artık **şampiyon zinciri skorları** (aday oranları değil);
  **`morph_attempt`** sayacı (HOLD'da +1, PROMOTE'ta 0 → `evolve_generation(morph_round=)`); **gövde parmak
  izi dedup** (aynı `aircraft_def` aynı şampiyon döneminde tekrar uçurulmaz → `duplicate_airframe_of`); **slim
  paired** (`write_telemetry=False, write_snapshot=False`; sondada 51→19 sn).
- **Dayanıklılık/operasyon:** `--resume` + `run_state.json` (atomik, benzersiz tmp + `os.replace`, her epok +
  hata sonrası; tamamlanmış paketlerin manifest sha doğrulaması; bozuk/eksik nesil baştan; rapor artımlı yazılır);
  `--max-minutes 0` sınırsız + dry-run/başlangıç uyarıları (n>50 + erken duruş, süre/bütçe tahmini); `--init-from
  <snapshot_dir>` (gen_000 atlanır); `--cruise-speedup FLOAT`; epok log satırı (`[gen_001] 56.0s run=36.6
  paired=19.2 skor=0.0054 şampiyon=gen_000 karar=held`); `progress.json` (epoch, avg_s, eta_s, disk_free_gb,
  champion, errors); `status --root` (`run_state.json`/`epoch_times.json`'dan tamamlanan/planlanan, ETA, şampiyon,
  bütçe); **artımlı defter** (`_merge_ledger` O(n²) kalktı); PROMOTE sonrası **out-of-sample `audit_score`**
  (`seed+9000`, slim).
- `tests/test_multigen.py` + `test_cli.py` yeni formüle/davranışa göre güncellendi; yeni `tests/test_w10_multigen.py`
  (19 test).

### 1.3 W10-GAINS — otopilot genomu 6 → 25 kazanç (`px4_twin/evolve.py`, `metrics/actions.py`, `metrics/strategy.py`)

- `GAIN_TARGET_MAP` 31 kayıt = **25 kazanç** (19 yeni: pitch_alt/att/rate, roll_att kp/ki, heading ki, xtk kp/ki/kd,
  yaw_head kp, yaw_rate ki, throttle ki, steer kp/kd/ki/kcross/kcross_ki, speedbrake kp — hepsi `controller._gain`
  canlı). `GainTargetSpec`: `mode` (`multiplicative`|`additive`), `min_value`, `max_value`.
  `fw_pitch_att_ki` ve `fw_yaw_rate_ki` (varsayılan 0) **additive** (±0,02×w×step_scale, 0'dan açılır); diğerleri
  çarpımsal, taban `DEFAULT_GAINS×0,25`; `fw_approach_speed_kt` **`min_value=140`** (150→136,5 → 140'a kırpılır;
  140'ta DECREASE → `skipped` "tabanda (140 kt)"); `AppliedGain` + `mode/clamped/requested_after/note`.
- `metrics/actions.py`: 19 yeni hedef 11 RCA'ya dağıtıldı (0,4–0,9); `flare.speed_law_block` önerilerden çıkarıldı
  (haritada geriye uyum için durur; mevcut blokta skip "blok zaten mevcut"); `recommend` zıt etkin hedef çiftini
  (`approach.speed_margin_kt` ↔ `profile.approach_speed`) eler (net 0 önlenir). `coverage_table`: 57 satır (44 apply
  / 13 foreign).
- `metrics/strategy.py`: `EXPLORATION_POOL` 6→**22 hedef** (18 kazanç + `wing.area`, `landing_gear.height`,
  `tail.volume_ratio`, `rudder.area`); `exploration_actions(slot)` tohumlu `splitmix64` Fisher–Yates karışımıyla her
  turda 22 hedefi bir kez gezer, yön/ağırlık (0,35/0,55/0,75) tohumlu; ilk 60 slotta 22/22 hedef, 58/60 farklı üçlü,
  36-slot periyodu kırık; determinizm korunur.
- Yeni `tests/test_w10_gains.py`; `test_live_actions/test_twin_evolve/test_actions/test_boost_steps/test_w9_fixes`
  güncellendi (92 passed).

### 1.4 W10-EVOL — morf araması + gradyan + run0 API (`orchestrator/run0.py`, `airframe/morphology.py`, `evolve.py`, `optimizer.py`, `limit_box.py`)

- **`morph_step` iki yönlü + kademeli:** planform `taper±0,10, twist±1,2°, (taper±,twist±)`; airfoil `camber±0,01,
  thickness±0,01, camber_pos±0,05`; kutular `PLANFORM_BOUNDS` taper (0,30–1,0), twist (−6…+2°); `AIRFOIL_BOUNDS`
  m (0–0,08), p (0,20–0,60), t (0,06–0,16); `budget` 6→10 (`auto`da 4 planform + 6 airfoil → ilk adım pinleri
  korundu: `test_morph_feedback` değişmeden geçti). `MORPH_PROPOSAL_CYCLE` aynı ("planform","planform","auto").
- `ACTION_TARGET_MAP`: `wing.sweep` (`geometry.sweep_deg`, ±%4) + 19 yeni otopilot hedefi foreign kayıt (import
  tutarlılığı).
- **Span-bending cezası:** `_structural_feedback`: `mass_ratio = (S/S_ref)·(b/b_ref)^2,5`; `DEFAULT_LIMIT_BOX.
  wingspan_m` 14→**20 m**. Gerçek VLM `optimize_wing` ölçümü: **b=18,60 m**, S=40, J 0,0605→**0,0296**, 12 iter
  (p=1,5/2,0 20 m duvarına yapışıyordu; p=3,0 → 16,6 m).
- `run_generation(..., scenarios=None, write_telemetry=True, write_snapshot=True, cruise_speedup=1.0)`; slim modda
  telemetri/CSV/snapshot yazılmaz, `flight_summaries`/metrik kalır. `evolve_generation(..., morph_round=None,
  cruise_speedup=1.0)`.
- Yeni `tests/test_w10_morph.py` (8 test; gerçek VLM span testi dâhil); `test_evolve_generation/test_morphology/
  test_airframe_evolve` güncellendi.

### 1.5 W10-CORE — uçuş/ölçüm/kontrol/görev (`runner_jsbsim/flight.py`, `runner.py`, `px4_twin/controller.py`, `scenarios/mission.py`)

- **Özet alanları (additive; şema `additionalProperties` serbest):** `max_g_flight` (eski 100 Hz max), `max_g_land`
  (temas ±0,5 sn, 120 Hz `land_nz`; temas yoksa `None`), `crash_cause` (`sink>6`/`roll>25`/`nz>9`/`early_touch`/
  `solver`), `infra_failure` + `infra_error`; özet `max_g = max(100 Hz, max_g_land)`.
- **Altyapı düşmesi:** `worker_entry` senaryo başına `try/except` + bir kez retry; yine düşerse `infra_failure:
  true` (chunk'ın kalanı koşar; 60/600 düşme sorunu biter). Koordinatör entegrasyonu: `metrics/engine.py::evaluate`
  ve `orchestrator/multigen.py::_measure` `infra_failure: True` satırlarını oranların, G dağılımının, veto
  sayımlarının ve paired eşleşmesinin **paydasından çıkarır** (ölçüm gelmemiş uçuş başarısızlık sayılmaz);
  geçerli hiç satır kalmazsa `evaluate` `ValueError` verir (nesil 0% başarı diye yazılmaz; sürücü nesli hata
  olarak kaydeder). Yeni `tests/test_w10_infra_exclusion.py` (6 test).
- **Profil bağlandı:** `scenario["phases"]` → faz irtifa/hız hedefleri + `PX4Twin.from_definition(phase_targets=)`
  + `_BaselineAutopilot`; profil YAKLASMA hızı değişmişse faz 4/5 hız hedefi odur (140 kt tabanı uygulanmaz;
  123 kt gerçekten uçulur). Ölçüm (örnek uçak, twin-real, m43-000000): **profil 160 kt → failure hard_landing
  (G 4,65, sink 4,46 m/s)**; **180 kt → full_success (G 1,92, sink 0,25)**.
- **Hover/grace/flare:** `_landing_grace_active` LPF'li hdot ile `< +1,0 ft/s` (5,7 ft hover'da grace kapanmaz;
  eski katı `hdot<0` varsayılan `hdot_lpf=None` ile korunur); taban flare servosunda hdot LPF τ=0,15 s; opsiyonel
  `fw_flare_pitch_kp/hdot_gain/sink_fps/engage_agl_ft` `DEFAULT_GAINS`'te.
- **Kütle:** `gen_mission_scenarios` `mass_kg` artık **[7760,78, 12275,84] kg** (rüzgâr/CG/arıza/seed aynı;
  `payload.margin_kg` tutarlı türetilir).
- **Go-around:** süre 60→**20 s**; G-sınırlı çekiliş (>200 kt'ta gaz 0,05 + süruptör + `GA_THETA_RAD·(200/vc)²`;
  `nz>2,4` üstüne burun-aşağı düzeltme). Ölçüm: m43-000003 fallback **crash → partial goaround_abort**;
  m43-000004/005'te `shear_energy_unmanaged` etiketi kalktı.
- **Tek kaynak:** `DEFAULT_AUTOPILOT_DEF["gains"] = dict(DEFAULT_GAINS)` (25 çekirdek + 4 flare = 29 anahtar;
  `steer_kp 3,2`, `fw_throttle_kp 0,001` — ters seçim `px4_twin.verification`'ı kırıyordu). `PX4Twin` bilinmeyen
  üst düzey alanları (`gain_schedule`, `limits`, `fcs_blocks`, `architecture`, keyfi) `_extra`'da korur
  (kayıpsız tur).
- `px4_twin.verification` 29/29; yeni `tests/test_w10_flight.py` (18 birim + 1 `sim` gerçek uçuş testi).

### 1.6 W10-PHYS — fizik (`airframe/xml_export.py`)

- **Atalet tensörü (her zaman; ankrajda no-op):** `Ixx = Ixx0·(m/m0)·r²`, `Iyy = Izz = I0·(m/m0)`, `Ixz =
  Ixz0·(m/m0)·r` (m0=7900 kg, r=b/b0, b0=9,96 m; stok değerler kaynaktan). `example()` için: ixx 9496→**7692,96**,
  iyy 55814→**45216,4**, izz 63100→**51119,0**, ixz −982→**−795,5** slug·ft²; pozitif tanımlılık export +
  `verify_variant`'ta; manifest `inertia`. Ankraj XML sha'sı W10 öncesiyle aynı.
- **Aero scaling 25 tabloya çıktı:** α-eksenli 24 tablo (5 LIFT + `CmDh, CmDsb, Cmq, Clp, Clr, Clb, Clda, Cldr,
  Cnb, Cnp, Cnr, Cnda, Cndr, CYp, CYr, CDDlef, CDDsb, CDq, CDq_Dlef`) α ölçeği + kayması ile + `CDDh` poları;
  `Δcm0` `CmDh` hücrelerine sabit ofset; `kept` 35→16 (Mach tabloları + `kCLge` + 6 sabit); `ΔCLmax` bilinçli
  olarak yalnız manifestte (3B sonlu kanada taşınamaz; stall kapısı W11).
- **`control_surface_scale` + `tail_volume_ratio`:** cs δa/δr türevleri ×cs, δe'de yalnız δe-farkı ×cs; kuyruk
  oranı `ratio/0,72` ile δe-farkı + `Cmq/Cnb/Cndr/Cldr/CYdr` ve `metrics/htailarea|vtailarea`; `ratio=0` →
  tailless (kuyruk türevleri 0). Varsayılan (1,0 / 0,72) no-op.
- **Motor `count` + per-engine itki (xml katmanı):** `total_thrust_scale(count, N) = count·N/129000` (bant toplam
  üzerinden; `example()` 2×76000 = 152 kN → 1,178 bant içi, motor dosyası motor-başı 0,589; `count=2` →
  `<engine>/<thruster>` 2 kopya y=±0,5976 m). Manifest `propulsion` + `engine_patch.{count, per_engine_*,
  total_thrust_n}`.
- **Dürüst sınır (ertelendi):** `runner_jsbsim/flight.py::_engine_patch_blocker` hâlâ `max_thrust_n/129000`
  kullanıyor → `example()` uçuşta motor yamasını **atlar** (W9 davranışı korunur). Neden: JSBSim'de genel
  `fcs/throttle-cmd-norm` yalnız `[0]` motorunu besliyor; ikinci motor için `fcs/throttle-cmd-norm[1]` yazımı ve
  motor-başı arıza/spool semantiği gerekir (W11). Sondada doğrulandı: `[1]` yazılmazsa 2. motor rölantide kalır.
- Yeni `tests/test_physics_w10.py`; `test_morph_feedback` + `test_conversion` değişmeden geçti.

### 1.7 W10-CONTRACTS — sözleşme v1.1.0 + kayıpsız tur (`contracts/**`, `airframe/definition.py`, `pyproject.toml`)

- `aircraft_def` **v1.1.0** (additive; `required` aynı, eski örnek geçerli): `morph_genes` kapalı blok (5 gen,
  `MorphGenes` aralıkları), `tail_volume_ratio: minimum 0`, opsiyonel `planform` (istasyonlar + dihedral), `tails`
  (`kind` enum: conventional/t_tail/v_tail/canard/three_surface/tailless), `propulsion` (`layout`, `units[]`),
  `fuselage`, opsiyonel `engine.spool_tau_s`/`sfc_scale`.
- `autopilot_def` **v1.1.0**: `gain_schedule`, `limits`, `fcs_blocks` (`{id,type,params}[]`), `architecture`.
- **`airframe/definition.py`:** `Geometry.tail_volume_ratio=0` kabul; `to_dict` `spool_tau_s`/`sfc_scale` (set
  edilmişse) + yeni bloklar + bilinmeyen kök anahtarlar (`extra`) kayıpsız taşınır (`None` iken çıktı bayt-eşit).
- `contracts/versions.json` (9 kök), `contracts/README.md` (v1.1.0 geçmişi, donmuş örnek kuralı, `versions.json`),
  `tests/test_contract_compat.py`, `test_schema_aircraft_v110.py`, `test_schema_autopilot_v110.py`,
  `tests/data/*_v110_sample.json`; `pyproject.toml` pytest marker'ları (`slow`, `sim`, `http`, `golden`).

### 1.8 W10-UI-SCALE — timelapse 500 epok ölçekleme (`timelapse/build.py`, testler, README)

- Yeni bayraklar: **`--from-chain <kök>`** (`artifacts/gen*_run` sayısal sıralı; rapor/epoch_times kökten; 500
  `--from-run` argümanı sorunu biter), **`--step N`**, **`--compact`/`--no-compact`** (`surf_ref`/`flight_ref`
  tekilleştirme; N>60'ta otomatik), **`--max-full-gens K`** (çapalar tam + her k. nesil tam, kalanı hafif),
  **`--fast`** (yalnız SHA doğrulamasını atlar; varsayılan doğrular).
- **Akışlı JSONL seyreltme:** 287–338 ms/nesil → **45 ms/nesil** (6–7×); `--from-chain` 30 nesil uçtan uca
  14,2 s → **3,2–3,5 s** (`--fast` 1,5–1,7 s); nokta seçimi eski toplu okumayla birebir (testli).
- 30 nesil: non-compact 1,72 MB (evo-data + şampiyon eski çıktıyla bayt-eşit), `--compact` **1,02 MB**.
  Sentetik 500 nesil: `--compact --max-full-gens 24 --fast` **4,12 MB** (44 tam / 456 hafif; ~9 s sıcak); yalnız
  `--compact` tahmini 11–13 MB, yalnız `--step 5` 8–9 MB; gerçek 17 MB'lık 500 nesil collect tahmini ~40 s (eski ~3 dk).
- H1'in 8 panel (4×2), 🏆 ŞAMPİYON bölümü ve hız seçici (0,5×/1×/2×/4×) korunur; headless Edge ekran görüntüleri
  (`%TEMP%\ivmex\w10_impl\ui\*.png`). Koordinatör: `_estimate_composite_score`/`_g_component` W10 formülüne
  güncellendi; `preview_w9b` (1681 KB) + `preview_w8` (1656 KB) `--from-chain` ile yeniden üretildi.

---

## 2. Entegrasyon ve doğrulama

| Adım | Sonuç |
|---|---|
| Tam paket | **1171 passed** (önceki 877 → **+294 test**) |
| ruff | `ruff check .` temiz |
| Koordinatör düzeltmeleri | tailstrike eğimi 20→10 (doğrusal 0–2/20) + test pinleri; `test_evolve_generation` 2 pin (`fw_throttle_kp` artık `DEFAULT_GAINS` = 0,001; `DEFAULT_AUTOPILOT_DEF["gains"] == DEFAULT_GAINS`); timelapse skor tahmini W10 formülü + testi; `infra_failure` dışlama (`metrics/engine.py::evaluate` + `orchestrator/multigen.py::_measure` + `tests/test_w10_infra_exclusion.py` 6 test); preview'lar yeniden üretildi |
| Gerçek uçuş sondası (`run-gens --n 3 --count 6 --seed 43 --root artifacts/w10_probe --max-minutes 30 --no-early-stop`) | 3/3 tamam, **0 hata, 122,1 sn**; `[gen_000] 31.5s skor=0.2849`; `[gen_001] 56.0s run=36.6 paired=19.2 skor=0.0054 karar=held` (veto: `inis_g_ihlali`, `tam_basari_dususu`; 16 uygulandı/1 atlandı; **+grad 2.4 sn**); `[gen_002] 34.6s karar=held duplicate_airframe_of=gen_001` (17 uygulandı/1 atlandı; +grad 1.5 sn); `run_state.json`, `progress.json`, `epoch_times.json`, `run_generations_report.json` yazıldı; `status --root` zincir özeti/ETA bastı. Not: 6 senaryoluk minik sonda olduğu için oranlar/kazanç yorumlanmaz (amaç: boru hattı dumanı). |
| `px4_twin.verification` | 29/29 PASS |

---

## 3. Davranış değişiklikleri / geriye uyum notları

1. **Skor formülü değişti** (G cezası yalnız >3,0; partial 0,25; tailstrike doğrusal; payda 1,55). W9b rapor
   skorları yeni formülle kıyaslanamaz; eski `artifacts/w9b_chain` kayıtları aynen durur.
2. **`DEFAULT_AUTOPILOT_DEF["gains"] = dict(DEFAULT_GAINS)`**: gen0 taban otopilot artık `steer_kp 3,2`,
   `fw_throttle_kp 0,001` (önce 0,2 / 0,4 kopyası) ve 25+4 anahtarın tamamını taşır; `px4_twin.verification`
   29/29 ve 6 temsili real uçuş 6/6 full kaldı. W7-90 toplu A/B yeni tabanla yeniden koşulmadı (takip).
3. **Senaryo kütlesi** artık [7760,78; 12275,84] kg (6400/13296 gibi kırpılan değerler yok); aynı seed'lerde
   rüzgâr/arıza/CG aynı, kütle farklı → W9 öncesi havuzlarla birebir outcome kıyası yapılamaz.
4. **Limit kutusu** `wingspan_m` (8,0–20,0) m; gradyan 14 m duvarından kurtuldu (sondada gradyan 2,4 s).
5. **Varyant önbelleği:** `xml_export.py` imzası değişti → eski `artifacts/w6_variants/*` anahtarları geçersiz,
   ilk uçuşta yeniden export edilir (otomatik).
6. **Sözleşmeler:** `aircraft_def`/`autopilot_def` 1.1.0 additive; donmuş örnekler ve `flight_summary`/
   `scenario`/`metrics`/`snapshot` şemaları değişmedi; yeni uçuş özeti alanları (`max_g_land`, `max_g_flight`,
   `crash_cause`, `infra_failure`, `infra_error`) `additionalProperties` serbest olduğu için ek şema artışı
   gerektirmedi.
7. **`run_state.json`** (resume) state parametreleri (`n/count/seed/max_minutes/cruise_speedup`) çağrı
   argümanlarına üstündür; `run-gens --resume` yeni/eksik state'te açık hata verir.
8. **Timelapse bayrakları:** `--from-run` davranışı aynen; `--from-chain` ile birlikte kullanılamaz (kod 2).

---

## 4. Ertelenenler / bilinen açıklar (dürüst)

| Konu | Durum / neden |
|---|---|
| W11 fütüristik fizik: tam uçak `AeroBuildup` (+`ControlSurface`, `Fuselage`, `run_with_stability_derivatives`) delta seti, gerçek `export_jsbsim_xml` (stok şablon bağımsız aero tabloları), FCS mixer (elevon/ruddervator/canard), kütle/atalet bütçesi (`MassProperties`), genom v2 (`topology.layout`, `planform.stations[]`, `tail`, `fuselage`, `propulsion.engines[]`, `control_surfaces[]`, `morphing`), `screen_definition`, `KulfanAirfoil`, uçan kanat/V-tail/canard aileleri | W11 dalgası (analiz §5.3) |
| Çok motorlu uçuş (`count>1`): `flight.py::_engine_patch_blocker` toplam bant + `fcs/throttle-cmd-norm[i]` tüm motorlara yazım + motor-başı arıza/spool | xml katmanı hazır/testli; uçuş bağlantısı W11 (sondada genel throttle'ın yalnız motor[0]'ı beslediği doğrulandı) |
| `airframe/evolve.py::_ENGINE_FIELD_BOUNDS` count=2 için motor-başı bandı | Tek-motor bandı korundu (motor yaması uçuşta atlandığı için tutarlı); count>1 uçuşuyla birlikte W11 |
| `LimitBox.tail_volume_ratio` hâlâ (0,5–1,2) | `definition.py` 0 kabul ediyor; `validate_limits` tailless=0'ı ihlal sayar — LimitBox sürüm artışıyla W11 |
| `airframe/conversion.py` yeni `aircraft_def` bloklarını (`planform/tails/propulsion/fuselage/extra`) taşımıyor | W11 (conversion + form dönüşümü) |
| Olay-tabanlı görev çizelgesi (faz koşul süreleri), temas hızı/batış kriteriyle outcome değişimi, `dive_overspeed` adı, twin flare yasasının taban servodan devralınması | W11 kontrol/görev dalgası |
| `--compact --max-full-gens` 500 nesilde H1 çipleri (500 buton) DOM'da uzun; `--step` azaltır; çip katlama UI işi | Açık (küçük UX) |
| `mesh.schema.json`, `flight_summary` v1.3.0 (yeni neden kodları), `prune-chain` aracı, telemetri tek yazım/gzip | W10'da yapılmadı (P1 kuyruğunun kalanı) |
| W7-90 toplu A/B ve W9b'nin yeni taban/fizik/skorla yeniden koşumu | Yeni 30 epokluk W10/W11 koşusu ile ölçülmeli |
| `README.md` satır 629/696'daki "b = 14 m kutu üst sınırı" ifadeleri | W4/W5 tarihsel koşu kayıtları (o günkü gerçek sınır); güncel kutu 8–20 m bu rapor ve `plan.md` §21'de belgelenir — tarihsel bölüm değiştirilmedi |

---

## 5. Değişen/eklenen dosyaların özeti

- **Kaynak:** `orchestrator/{selection,multigen,cli,run0,chain_state}.py`, `px4_twin/{controller,evolve}.py`,
  `metrics/{actions,strategy}.py`, `runner_jsbsim/{flight,runner}.py`, `scenarios/mission.py`,
  `airframe/{definition,evolve,limit_box,morphology,optimizer,xml_export}.py`, `timelapse/build.py`,
  `contracts/{README.md,versions.json,schemas/aircraft_def.schema.json,schemas/autopilot_def.schema.json}`,
  `pyproject.toml`.
- **Testler:** yeni `test_selection_w10.py`, `test_w10_multigen.py`, `test_w10_gains.py`, `test_w10_morph.py`,
  `test_w10_flight.py`, `test_w10_infra_exclusion.py`, `test_physics_w10.py`, `test_contract_compat.py`,
  `test_schema_aircraft_v110.py`, `test_schema_autopilot_v110.py`; güncellenen 20+ test dosyası; yeni
  `tests/data/*_v110_sample.json`.
- **Doküman:** `docs/w10_implementation_report.md` (bu dosya), `docs/w10_full_analysis.md` (analiz),
  `README.md`, `CHANGELOG.md`, `plan.md` §21, `timelapse/README.md`, `contracts/README.md`.
- **Sürüm:** 0.17.0 → **0.18.0**; tag **v0.18.0**.
