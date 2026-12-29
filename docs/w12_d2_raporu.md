# W12 D2 (Yapı Taşları) — A5 Doğrulama ve Entegrasyon Raporu

> **W12.6 notu:** Bu rapor 1×129000 tek motorlu taban, arıza maskeli twin mod ve w12-v1/v2 öncesi dönem koşullarıyla üretilmiştir; güncel taban 2×76000, arızalar twin'de gerçek; sonuçlar tarihseldir.

> **W12.7 notu:** `airframe/codesign.py` güven bölgesi yarıya indi (b/S ±%1; sivrilme ±0,015, burulma ±0,25°, süpürme ±0,5°, kuyruk ±0,025, CG ±0,005, kalınlık ±0,0025) ve `camber` Opti değişkeni değil (hedef değerinde sabit); aşağıdaki W12 D2 değerleri tarihseldir (bkz. `docs/w12_7_duzeltme_raporu.md`).

Tarih: 2026-12-23 · Dal: `w12-onarim` · Taban: `6ec2fba` (D1 kapandı) + D2 çalışma ağacı
Plan: [w12_duzeltme_plani_5_ajan.md](w12_duzeltme_plani_5_ajan.md) §3–§5 D2 + **KAPI 2** + §8–§9
Önceki rapor: [w12_d1_raporu.md](w12_d1_raporu.md)

> **KAPI 2 özeti: 6/7 satır GEÇTİ; "Uçuş hızı" satırı KISMİ** — 40 uçuşta sonuç
> etiketleri D1 ile birebir aynı (40/40; `max_g` ve `touchdown_vc_kt` de aynı), ancak
> hedef "en az 2 kat" hız karşılanmadı: tek uçuş **1,80×** duvar/CPU (A1 ölçümü
> 1,85–1,90× CPU / 2,0–2,1× duvar), 40 uçuş paralel kapı duvarı **1,62×** (32,75 → 20,25 s).
> Plan §5 D2 A1-5: "Yetmezse Numba veya Rust ayrı iş olarak önerilir." (bkz. §6).

## 1. Ne değişti (özet)

### A1 — Ölçüm, parçalar, türbülans ve hız (`runner_jsbsim/`)

- **Özet alanları (`flight.py`, `runner.py`):** `fuel_used_kg` (başlangıç−bitiş yakıt, kg),
  `distance_nm` (lat/lon adım toplamı, nm), `fuel_per_nm_kg` (`fuel_used/distance`; mesafe ≤ 0
  ya da veri yoksa None), `td_speed_error_kt` (`touchdown vc_kt − 150`; işaretli, temas yoksa
  None), `sink_rate_ms` (mevcut: temas batışı m/s; temas yoksa 0.0), `speed_track_rms_kt` /
  `alt_track_rms_ft` (hava fazları 1–5, temas öncesi; `vc − plan.spd_targets[faz]`,
  `alt − plan.alt_targets[faz]` RMS), `control_saturation_frac` (0..1; elevator/aileron/rudder
  |komut| ≥ 0.98 ya da gaz ≤ 0.02 / ≥ 0.98 oranı), ek **`landing_distance_m`** (temas→rollout
  sonu yatay yer mesafesi, m; görev penceresi içinde; temas yoksa None; grace'te temas
  edildiğinde çoğunlukla 0.0). `runner.summarize` yeni alanları kw-only kabul eder, doğrular
  (negatif/aralık dışı/NaN → Türkçe `ValueError`), `fuel_per_nm_kg` ve `td_speed_error_kt`'yi
  uygun girdilerden türetir; `worker_entry` aktarır; `_dropped_summary` güvenli (None / 0.0).
- **Doğrusallaştırma (`linear.py`):** `linearize_aircraft(aircraft_def, points)` —
  `prepare_aircraft_variant` + düzgün IC + `fdm.do_trim(TrimMode.FULL)` + `FGLinearization`
  (ısınma çağrısı + ikinci çağrı). Durum vektörü 12 (Vt, Alpha, Theta, Q, Beta, Phi, P, Psi,
  R, Latitude, Longitude, Alt), girdi 4 (ThtlCmd, DaCmd, DeCmd, DrCmd); **FCS PID/aktüatör iç
  durumları modele girmez (`fcs_states_included = False`)** — raporda açık. Merkezî sonlu fark
  doğrulaması (`h = 1e-4`, 12 durum / 4 komut, IC pertürbasyonu + iki `run_ic` + trim adımı)
  baskın modları (kısa periyot ωn/ζ, phugoid, holland roll, spiral, yatış sönümü) karşılaştırır
  (`finite_diff_check.within_10pct`). Hatalı nokta `ok=False + reason`; diğer noktalar etkilenmez.
- **Görev parçaları (`segments.py`):** `run_segment(kind, scenario, autopilot_def, aircraft_def)`
  — `kind ∈ {"takeoff", "approach", "flare", "descent"}`; aynı 120 Hz `run_flight` döngüsü
  (`_segment` iç parametresi), telemetri yok. `descent` = ALCALMA girişinden (faz 3→5) 22 000 ft /
  450 kt IC, temas + 0,5 sn iniş-G penceresinde biter (~1,7 s duvar). Sabit 21 anahtar: `ok,
  kind, duration_s, outcome_ok, touchdown, touchdown_speed_kt, td_speed_error_kt, sink_rate_ms,
  max_g, fuel_used_kg, distance_nm, fuel_per_nm_kg, speed_track_rms_kt, alt_track_rms_ft,
  control_saturation_frac, reason, elapsed_s, max_g_land, crashed, go_around, ga_reason`.
  Geçersiz tür `ValueError`. Temas hedefi: |td hata| ≤ 15 kt, batış ≤ 3,0 m/s, max_g_land ≤ 3,0,
  kaza/GA yok.
- **Tohumlu Dryden türbülansı (`turbulence.py`):** `wind.turbulence` opsiyonel bloğu
  (`model` varsayılan `"dryden"`, `intensity` σ_w kt ≥ 0 zorunlu, `seed` ≥ 0 opsiyonel —
  yoksa senaryo `seed`). MIL-F-8785C ölçek uzunlukları/σ oranları, 120 Hz ayrık filtre
  (u: AR(1); v,w: 2. durumlu, Lyapunov ile σ²'ye ölçekli), `random.Random(seed)`, başlık
  dönüşüyle NED. Blok yoksa eski sinüs rüzgâr/gust/shear yolu **bayt-eşit** (D1 approach pini
  aynı: 182,8 kt / 0,491 m/s / 2,0534 G / +32,75 kt).
- **Hız (S11):** `_StateReader` FGPropertyNode `get_double_value` (adım başına tek durum
  okuması; sahte FDM'de eski yola düşüş), `_BaselineAutopilot` önbellekli `_write_fast` düğüm
  tablosu (çok motorlu gaz fan-out'u `_write` ortak yolunda korunur), filtre α katsayıları dt
  başına bir kez, gürültüsüz hızlı yol, telemetri kapalıyken gereksiz iş yok. Sonuçlar
  (mod 1 motor, 40 uçuş) D1 ile birebir aynı (aşağıda §2.6).

### A2 — Otopilot sentezi ve enerji yönlendirmesi (`px4_twin/`)

- **`synthesis.py::synthesize_autopilot(aircraft_def, base_autopilot, *, weights=None, seed=0)`**
  → `{ok, autopilot_def, method: "structured"|"lqr", margins, trim_points, reasons, stage1,
  stage2, objective, elapsed_s}`.
  - **Aşama 1 (yapısal ayar):** 11 W12 enerji/iniş parametresi (`ENERGY_PARAMS`: `flare_sink_fps,
    flare_hold_margin_kt, flare_engage_agl_ft, flare_hold_kp, flare_hold_ki, p5_speed_margin_kt,
    p5_theta_max_rad, p4_theta_min_rad, p4_margin_lo_kt, p4_margin_hi_kt, speed_cap_max_rad`) +
    14 eski pitch/gaz/yatış/flare kazanımı (`STRUCTURED_PARAMS`), deterministik tohumlu koordinat
    inişi; parça havuzu `gen_mission_scenarios(20, seed=1000 + (seed mod 1000))` içinden
    **2 descent** (indeks 3, 4) + **2 flare** (indeks 4, 10); çağrı bütçesi **96**; aday başına
    4 çağrı (2 descent + 2 flare), önbellek tam kazanım+enerji anahtarıyla. Dar güvenli bantlar
    (`_PARAM_BOUNDS`, `_EG_BOUNDS`); amaç ağırlıkları `DEFAULT_WEIGHTS` (td_speed_error_kt 1.0,
    sink 3.0, speed_rms 0.2, alt_rms 0.005, saturation 2.0, outcome_fail 25, no_touchdown 60) +
    `weights` merge/doğrulama (negatif/NaN → `ValueError`, tür → `TypeError`).
  - **Aşama 2 (LQR + TECS + marj):** `linearize_aircraft` ile 5 nokta (`LINEAR_POINTS`:
    8000/300, 6000/280, 3000/230, 1500/190, 500/160; 22 000 ft seyir noktası bilinçli dışarıda —
    phugoid hafif kararsız, PM 31° < 45°), indirgenmiş boylamsal model ([theta, q, Vt, Alt] ×
    [elevator, throttle]) üzerinde `solve_continuous_are` (Q/R `LQR_Q`/`LQR_R`), nokta başına
    `k_alt/k_edot/k_dist_p/k_dist_i` + ham `k_elev_*`/`k_thr_*`; `gain_schedule` (`tecs` +
    `point_0..4`, tümü sayısal). Döngü marjları `L(jω) = K(jωI−A)⁻¹B` (10⁻³–10³ rad/s, 2400
    nokta): **GM ≥ 6 dB, PM ≥ 45°**; geçiş yoksa sentinel GM 100 dB, PM 180°. LQR adayı
    `gain_schedule` + `architecture="px4_cascaded_pid_tecs_lqr"` + `fcs_blocks` ile aynı parça
    havuzunda koşulur; **yalnız Aşama 1'den kesin düşük amaç verirse** `method="lqr"` seçilir,
    aksi halde `method="structured"` (Aşama 1 tanımı döner). `ok` = Aşama 1 tamamlandı **ve**
    marj şartı geçti (doğrusal model en az bir noktada çözüldü ve tüm çözülen noktalarda marjlar
    eşik üstü). Çıktı tanımda opt-in `energy_guidance = {"mode": "w12", ...31 parametre}` +
    `flare_authority = "twin"` her zaman yazılır. Determinizm: `elapsed_s` dışı tüm alanlar aynı
    (segment `elapsed_s` temizlenir). Girdi tanımları mutasyona uğramaz.
- **`controller.py` (opt-in yollar; üçü de yokken `step` bayt-eşit eski yol):**
  - `energy_guidance` (`mode: "w12"`): `_parse_energy_guidance` bilinmeyen/geçersiz alanları
    sessizce atlar, `mode != "w12"` → eski yol. Faz 3–5 hız tavanı korumalı irtifa yasası:
    `v_max` (faz 3: hedef+150 kt; faz 4: AGL 1500→8000 ft arasında +170→+215 kt doğrusal;
    faz 5: hedef+10 kt); `vc > v_max` → `min(speed_cap_kp·aşım, speed_cap_max_rad)` burun-yukarı
    düzeltmesi; faz 5 pitch alt kırpımı AGL 1100→80 ft arasında `p5_theta_min(−0.30)` →
    `p5_flat_theta_min(−0.03)` harmanı; gear-up (takım yukarı) faz-5'te W12 yasası atlanır,
    AGL < 400 ft & batış > 12 ft/s'te `gear_guard_kp` ile koruma; speedbrake eşiği
    `max(v_max + sb_margin_kt, sb_off_kt)` (rollout'ta 1.0).
  - `flare_authority == "twin"`: ikiz `_flare_law` (faz 5, havada, takım aşağı, AGL <
    `flare_engage_agl_ft`); eg yokken taban servo (prop + yavaş integral, 45 ft kapı, tek-atımlık
    rearm); eg w12 varken hız-farkındalıklı **hold-off** (`vc > temas hedefi + flare_hold_margin_kt`
    → batış hedefi `flare_hold_sink_fps`), PI (`flare_hold_kp/ki`, hata kırpımı ±12 ft/s,
    anti-windup: aday tavan/tabanı aşarken ve hata aynı yöndeyse integral donar), yapışkan latch,
    hold-off üst kırpımı `flare_hold_theta_max_rad` (0.24; normal 0.30), temas/faz dışında
    sıfırlama; `flight.py` bu bayrakla taban flare servo yazımını atlar.
  - `gain_schedule`: faz ≥ 4 havada TECS (`_tecs_law`: `E = h + V²/2g`, `Edot = hdot + V·Vdot/g`,
    `e_D = e_V + k_energy·(g/V)·e_E`; pitch = `k_alt·Δh − k_edot·Edot + k_couple·ΔV`, gaz = `e_D`
    PI) + en yakın nokta (`|Δalt|/5000 + |Δvc|/200`) kazançları; geçersiz çizelge sessizce
    eski yola düşer. Ek alanlar (`energy_guidance`, `flare_authority`, `gain_schedule`,
    `architecture`, `fcs_blocks`) `PX4Twin._extra` ile kayıpsız tur.

### A3 — İki noktalı birlikte tasarım (`airframe/codesign.py`)

`propose_airframe(aircraft_def, *, genes, max_step=0.10)` → `{ok, aircraft_def, predicted,
constraints, reasons, opti, timing_s, codesign_version="w12_codesign/1.0"}`.

- **İki nokta:** seyir 22 000 ft / 450 kt (TAS; Mach ≈ 0,74; AeroBuildup ile α_c/δe_c trimi,
  `D_c = q·S·CD`, `L/D_c`), yaklaşma 1500 ft (W11 `CL_approach = CL_max_ll/1,3²`, 2 geçişli
  `V_ref`; aynı noktadan `L/D_a`, statik marj, kumanda türevleri).
- **Amaç:** `fuel_per_nm_kg = TSFC · D · 1852 / V` (TSFC turbofan 1,8e-5, turbojet 2,4e-5,
  piston 2,0e-5 kg/(N·s); `engine.sfc_scale` çarpanı).
- **Yöntem:** hedef (gen) noktası + gerçek AeroBuildup iki nokta değerlendirmesi (14 çağrı),
  8 şekil değişkeni için gerçek AeroBuildup FD duyarlılıkları (24 çağrı), `asb.Opti`/IPOPT
  (güven bölgesi b/S ±%2, sivrilme ±0,03, burulma ±0,5°, süpürme ±1°, kuyruk ±0,05, CG ±0,01,
  kamber/kalınlık ±0,005) → aday AeroBuildup ile yeniden değerlendirilir (14 çağrı; toplam 52),
  `screen_definition` (W11) kapısı; Opti engelleyici kısıt/ekranı geçemezse hedef nokta sınanır.
- **Kısıtlar (`constraints`):** `static_margin` [0,02, 0,40], `approach_speed` (V_ref girdi
  tanımının +%10'u; `CL_approach ∈ [0,15, 0,95]`), `root_bending_moment` (M_kök = W·b/4 ≤
  1,25 × Gen-0), `wing_loading` [80, 650] kg/m², `control_authority` (elevator ≥ 0,05,
  aileron |dCl/dδa| ≥ 0,002/°, yatış hızı ≥ 25 °/s), `trim` (iki nokta yakınsadı, |δe| ≤
  0,85·δe_max), `limit_box`, `mass_budget` (kütle bütçesi yazımı; fark ≤ %2), `screen` (W11).
  **`box_boundary`** ve `step_limit` **engelleyici değil** (`blocking: False`): kutu sınırında
  `"kisit eksik: <alan> <üst|alt> sınırda (<değer>)"` uyarısı `reasons`'a yazılır, `ok`'u
  değiştirmez.
- **Kütle yazımı (S9):** `mass.empty_kg = bütçe empty_kg`, `mtow_kg = max(girdi mtow, empty +
  payload payı)`, `geometry.cg_fraction` (kutuya kırpılır), `mass_balance` bloğu (cg, atalet,
  `items`, `fixed_systems_kg`); `estimate_mass_budget(new_def).empty_kg` ile fark **0**.
- **Genler (10):** `wingspan_m, wing_area_m2, sweep_deg, taper, tip_twist_deg, camber, thickness,
  tail_volume_ratio, cg_fraction, control_surface_scale`; eksikler girdi tanımından /
  `morph_genes`'ten; bilinmeyen anahtar/geçersiz değer → `ok=False, aircraft_def=None,
  constraints["genes"]` (istisna değil); `genes` sözlük değilse `TypeError`, `max_step` pozitif
  sonlu sayı değilse `TypeError`/`ValueError`. Adım: b/S ±`max_step` (göreli), diğerleri
  `max_step/0,10` ile ölçekli; sıra istek → adım bandı → sabit sınırlar.
- **Determinizm / süre:** rastgelelik yok; aynı girdi → `timing_s` dışı birebir aynı; sıcak
  çağrı ~2,4–3,0 s (A5 ölçümü 2,36–2,90 s), ilk (soğuk) çağrı ~14–15 s (aerosandbox import).

### A4 — Seçim kuralı (`orchestrator/selection_w12.py` + `selection.py` additive)

- `SCORE_VERSION = "w12-v1"` (`LEGACY_SCORE_VERSION = "w10-v1"`); W10 `score` /
  `decide_promotion` / `paired_outcome_stats` / `multigen` akışı **değişmedi**; yeni adlar
  `orchestrator.selection`'dan yeniden dışa açılır (kimlik aynı).
- **`evaluate_promotion(candidate_rows, incumbent_rows, *, candidate_meta=None,
  incumbent_meta=None, n_flights=None, max_pairs=None, bootstrap_seed=20261223,
  bootstrap_samples=2000, confidence=0.95)`** → `decision` (`"promoted"|"held"|"need_more"`),
  `next_n` (250|500|None), `flights_needed`, `veto_reasons`, `fuel_delta_kg_per_nm`
  (aday − şampiyon; negatif = aday az yakıt), `fuel_ci95` (eşleştirilmiş yüzdelik bootstrap),
  `fuel_rel_delta`, `n_pairs`, `n_pairs_available`, `n_candidate_only`, `n_incumbent_only`,
  `n_fuel_pairs`, `n_fuel_excluded_outcome/missing_fuel/distance`, `fuel_coverage_ok`,
  `sample_ok`, `rung`, `pareto`, `safety`, `score_version`, `reasons`, `thresholds`,
  `outcome_stats`, `bootstrap`, `confidence`, meta kopyaları.
- **Güvenlik kapısı (sert veto, sabit sıra; `evaluate_safety` aynı bloğu döner):**
  `crash_artisi` (`failure_reasons` içinde `crash` ya da `crash_cause` dolu),
  `hard_landing_artisi` (`failure_reasons` içinde `hard_landing`), `inis_g_ihlali`
  (`max_g_land` p90'ı = 2. en yüksek; > 3,0 ya da şampiyonun p90'ının üstünde; geçerli
  `max_g_land` yoksa `max_g` yedeği; ölçüm yoksa unverified veto), `temas_hizi_hatasi`
  (medyan |`td_speed_error_kt`| > 15 kt ya da temas oranı düşüşü; ölçüm yoksa veto),
  `hiz_takibi_yetersiz` (aday `speed_track_rms_kt` medyanı > 1,10 × şampiyon ya da > 25 kt;
  şampiyon medyanı yoksa yalnız 25 kt tavanı; ölçüm yoksa veto). Herhangi bir veto →
  `held`, `next_n=None` (güçlü yakıt iyileşmesi bile).
- **Yakıt çifti:** yalnız iki taraf `full_success` + iki tarafta geçerli `fuel_per_nm_kg`
  (yoksa `fuel_used_kg / distance_nm`) + iki tarafta mesafe varsa göreli fark ±%2
  (`|aday − şampiyon| / şampiyon ≤ 0.02`); mesafesi eksik çift kabul; `infra_failure: True`
  dışarıda; aynı `scenario_id`'de ilk satır kazanır; kapsam `n_fuel_pairs ≥ 0,5 × n_pairs`
  ve ≥ 2.
- **Pareto:** `fuel_per_nm_kg`, `empty_kg` (meta: `empty_kg`, `mass.empty_kg`,
  `aircraft_def.mass.empty_kg`, satır medyanı), opsiyonel `landing_distance_m` (tüm adaylarda
  pozitifse üçüncü ölçüt; değilse `ignored_optional`) → `pareto_rank` katmanları (0 = ön cephe),
  `pareto_dominates`; `evaluate_promotion.pareto` bloğu ortak ölçütler, baskınlık, katmanlar.
- **Karar merdiveni (`n_pairs` = eşleştirilmiş çift; 250 çift = 500 uçuş):** veto → `held`;
  `n_pairs == 0` → `need_more/250`; GA üst < 0 (anlamlı iyileşme) & n ≥ 250 → `promoted`,
  n < 250 → `need_more/250`; GA alt > 0 (anlamlı gerileme) → `held`; belirsiz / yakıt kanıtı
  yetersiz: n < 250 → `need_more/250`, 250 ≤ n < 500 → `need_more/500`, n ≥ 500 → `held`;
  `flights_needed = next_n − n_pairs`. Terfi için asgari etki büyüklüğü şartı bu kuralda yok
  (KAPI 4'te ayrıca %5 aranır).
- **Sürüm:** `score_version_of` (alansız → `w10-v1`), `ensure_compatible_score_version`
  (uyumsuzda `ValueError`); `evaluate_promotion` iki meta'da farklı açık `score_version`
  varsa `ValueError`. Eski (W10) özet satırları (yeni alanlar yok) → güvenlik kanıtlanamaz →
  `held`, `veto_reasons=["temas_hizi_hatasi", "hiz_takibi_yetersiz"]`.
- **Sentetik MC (kısaltılmış, deterministik; A5 bağımsız koşumu):** aynı aday 100 tekrar →
  terfi **%2** (≤ %5), held %4, need_more %94 (hepsi `next_n=500`; 500'de 2 terfi / 92 held /
  0 need_more); %5 iyi yakıt 100 tekrar → terfi **%96** (≥ %80), need_more %4 (hepsi
  `next_n=500` → 4'ü de 500'de terfi); yavaş aday 50 tekrar → **%100 held**; n=40 100 tekrar →
  **%100 need_more/250**, 0 terfi. A4 tam koşusu (200 tekrar): %3,0 / %95,0 / %100 / %100.

### A5 — Doğrulama altyapısı (bu dalga)

- **Sözleşmeler:** `flight_summary` 1.3.0, `scenario` 1.3.0 (bkz. §5).
- **`scripts/baseline_gate.py`:** `--autopilot {default,synthesized}` + `--synth-seed`
  (varsayılan 0; synthesized yalnız `gate`/`continuity`/`all`); JSON'da `autopilot`, `synth_seed`,
  `synthesis` özeti, `per_seed[].td_speed_error_abs_median_kt`, `td_speed_error_kt_n`,
  üst düzey `td_speed_error_abs_median_kt`, uçuş kayıtlarında `td_speed_error_kt`.
  Sentez `autopilot_def` üretemezse `Hata:` + çıkış kodu 2. `tests/test_baseline_gate.py`
  stub testleri; `scripts/README.md`.
- **Yeni testler:** `test_w12_d2_summary_fields.py`, `test_w12_d2_linear.py`,
  `test_w12_d2_segments.py`, `test_w12_d2_dryden.py`, `test_w12_d2_synthesis.py`,
  `test_w12_d2_controller.py`, `test_w12_d2_selection.py`, `test_w12_d2_codesign.py`,
  `test_schema_scenario_v130.py`, `test_schema_flight_summary_v130.py`.

## 2. KAPI 2 ölçümü

Tüm JSON'lar `artifacts/w12_gate2/` altında (gitignored). Komutlar repo kökünden:

```powershell
# Sentez, sağlam taban (sentez ~102 s + 40 uçuş ~19 s)
.\.venv\Scripts\python scripts\baseline_gate.py --mode gate --autopilot synthesized --synth-seed 0 `
    --seeds 44,145 --count 20 --min-full 38 --workers 20 --json artifacts\w12_gate2\default_synth_gate.json
# Taban (varsayılan otopilot) 40 uçuş — D1 etiket karşılaştırması ve kapı duvarı
.\.venv\Scripts\python scripts\baseline_gate.py --mode gate --seeds 44,145 --count 20 `
    --min-full 38 --workers 20 --json artifacts\w12_gate2\default_base_gate.json
# 18,6 m kanat sondası: sentez(seed=5) + tohum 1100 × 20 sentezli/taban otopilot
.\.venv\Scripts\python $env:TEMP\ivmex\w12\d2\a5\probe_18m6.py
# Hız (tek uçuş D1 HEAD flight.py vs güncel + 40 uçuş kapı duvarı/etiket karşılaştırması)
.\.venv\Scripts\python $env:TEMP\ivmex\w12\d2\a5\speed_measure.py
```

### KAPI 2 tablosu

| Parça | Şart | Ölçüm | Durum |
|---|---|---|---|
| **Lineer model** | Sonlu farkla baskın modlarda en çok %10 fark | 6 nokta (5000/300; 15000/200,300,450; 22000/300,450) **6/6 ok**; A 12×12, B 12×4; `x_names` 12 / `u_names` 4; `fcs_states_included=False`; FD `h=1e-4`; `within_10pct` hepsi True; en büyük `max_rel_diff` **%6,75** (0,067486; 5000/300 — `roll_subsidence.lambda`), diğerleri %2,25–6,19; 6 nokta toplam 1,14 s. Kanıt: `tests/test_w12_d2_linear.py` (5 passed, 2,7 s), `artifacts/w12_gate2/linear_probe.json` | **GEÇTİ** |
| **Sentez, sağlam taban** | En az 38/40 | **38/40 (%95,0)** — tohum 44: **20/20**; tohum 145: **18/20** (partial `m145-000004 goaround_abort`; failure `m145-000011 hard_landing`, max_g 4,9381, temas 134,8 kt / hata −15,15 kt). Sentez (seed=0): `structured`, 102,35 s, Aşama 1 **96** parça çağrısı, amaç 185,41 (taban 218,88), iyileşenler `flare_hold_ki, p5_speed_margin_kt, speed_cap_max_rad, fw_pitch_vs_kp, fw_flare_pitch_kp`; Aşama 2 5/5 nokta LQR, marjlar GM **100 dB** / PM **81,20°** ≥ 6 dB/45°; LQR amaç 263,89 ≥ 185,41 → `structured` seçildi. Kapı 19,41 s. Kanıt: `artifacts/w12_gate2/default_synth_gate.json` | **GEÇTİ** (sınırda 38/40) |
| **Sentez, sondanın 18,6 m kanadı** | Yeni havuzda en az 15/20 (bugün 11/20) | Probe `default + wingspan 18.6 m, area 40.0 m²`; sentez(seed=5, ayar havuzu tohum 1005): `structured`, 106,59 s, 96 çağrı, amaç 224,71 (taban 337,22), 5/5 nokta, marjlar GM 100 dB / PM 87,42°, LQR 226,26 ≥ 224,71 → `structured`; değerlendirme `gen_mission_scenarios(20, seed=1100)`, `use_twin_commands=True`, 20 işçi: **19/20 (%95)** — tek başarısız `m1100-000009 hard_landing` (max_g_land 3,4375, temas 140,7 kt / −9,32 kt). Aynı havuzda taban otopilot: **8/20 (%40)** (6 `no_touchdown_float`, 6 `hard_landing`). Kanıt: `artifacts/w12_gate2/probe_18m6_synth_flights.json`, `probe_18m6_base_flights.json`, `probe_18m6_synth_result.json` | **GEÇTİ** (19 ≥ 15; tabana göre +11 uçuş) |
| **Temas hızı** | Medyan hata en çok 15 kt | Sağlam taban sentezli: medyan \|`td_speed_error_kt`\| **3,44 kt** (n=39 temas; tohum 44: 3,945 kt, medyan temas 147,3 kt; tohum 145: 3,44 kt, 19 temas, medyan 147,1 kt; hedef 150 kt). 18,6 m kanat sentezli: **8,21 kt** (n=20, medyan temas 145,4 kt). Aynı havuz taban otopilot: sağlam taban 57,51 kt (45,88 / 58,26), probe 23,4 kt. Kanıt: aynı JSON'lar (`td_speed_error_abs_median_kt`) | **GEÇTİ** |
| **Gövde önerisi** | Tanımdaki kütle, bütçeyle en çok %2 farklı | Tüm önerilerde `mass_budget_diff_pct = 0,0` (≤ 2); taban: tanım `mass.empty_kg` **6399,2672** == `estimate_mass_budget` **6399,2672** (fark **%0,000**); S9 büyüme örneği (b 10,9 m / S 29,9 m² hedefi): boş kütle 6399,27 → **6504,19 kg**, mtow 12000 → 12029,19 kg (bütçeyle birebir); `AircraftDefinition.from_dict(new_def).to_dict() == new_def`. `tests/test_w12_d2_codesign.py` **23 passed** (30,6 s; 6 `@sim` testi 8 çağrı: taban ×2 determinizm/süre, adım sınırı ×2, kutu kırpma, control_surface_scale 1,6, ekran reddi, AircraftDefinition+S9). Kanıt: `artifacts/w12_gate2/codesign_probe.json`, `tests/test_w12_d2_codesign.py` | **GEÇTİ** |
| **Uçuş hızı** | En az 2 kat; 40 uçuşta sonuç etiketleri aynı | **Etiketler:** D1 `gate1.json` (39/40) ↔ D2 `default_base_gate.json` (39/40): 40/40 uçuşta `(outcome, failure_reasons)` **birebir aynı**; ek olarak `max_g` ve `touchdown_vc_kt` de 40/40 aynı (0 fark). **Hız:** tek uçuş (m44-000000, 2 tekrar ort., D1 HEAD `flight.py`+`controller.py` vs güncel): duvar **7,562 → 4,196 s = 1,80×**, CPU **7,383 → 4,109 s = 1,80×** (A1 ölçümü: CPU 1,85–1,90×, duvar 2,0–2,1×); 40 uçuş paralel kapı duvarı: **32,75 → 20,25 s = 1,62×**. Darboğaz: `twin.step` ~%43, `fdm.run` ~%24, işçi başlangıcı/varyant. Kanıt: `artifacts/w12_gate2/speed_measure.json`, `default_base_gate.json` | **KISMİ** — etiket ✓; hız 1,62–1,80× < 2× (Numba/Rust önerisi §6) |
| **Seçim** | Sentetik testte: aynı aday en çok %5 terfi eder, %5 daha iyi yakıt seçilir | A5 bağımsız MC (deterministik tohumlar 910_000+/920_000+/940_000+/950_000+): aynı aday 100 tekrar (n=250) → terfi **%2** (2/100 ≤ %5), held %4, need_more %94 (hepsi `next_n=500`; 500'de 2 terfi / 92 held / 0 need_more); %5 iyi yakıt 100 tekrar → terfi **%96** (96/100 ≥ %80), need_more %4 (hepsi `next_n=500` → 500'de 4/4 terfi); yavaş aday 50 tekrar → **%100 held**; n=40 100 tekrar → **%100 need_more/250**, 0 terfi. A4 tam koşusu (200 tekrar): %3,0 / %95,0 / %100 / %100. Kanıt: `artifacts/w12_gate2/selection_mc.json`, `tests/test_w12_d2_selection.py` (26 passed, 12,5 s) | **GEÇTİ** |

**KAPI 2 sonucu: 7 satırdan 6'sı GEÇTİ; "Uçuş hızı" KISMİ** (sonuç etiketleri aynı; ≥ 2× hız
hedefi karşılanmadı — tek uçuş 1,80×, paralel kapı 1,62×).

### 2.1 Sentez, sağlam taban — ayrıntı (`default_synth_gate.json`)

| | Tohum 44 | Tohum 145 | Toplam |
|---|---|---|---|
| Full / Partial / Failure | 20 / 0 / 0 | 18 / 1 / 1 | **38 / 1 / 1 = 38/40** |
| Medyan temas hızı (kt) | 147,3 | 147,1 | — |
| Medyan \|hata\| (kt) | 3,945 | 3,44 | **3,44** (n=39) |
| Max G (uçuş max'ı, özet) | 4,6125 (ort. 3,6393) | 6,0175 (ort. 3,7169) | 6,0175 |
| Başarısızlar | — | `m145-000004` partial `goaround_abort` (maxG 2,656, temas yok); `m145-000011` failure `hard_landing` (maxG 4,9381, temas 134,8 kt, hata −15,15 kt) | |

Sentez (varsayılan uçak, seed=0): `method=structured`, `ok=True`, `elapsed_s=102,349`,
Aşama 1 `segment_calls=96` (bütçe 96), `objective=185,41245` (taban `218,88203`),
`tuning_scenario_seed=1000`, havuz `m1000-000003, m1000-000004` (descent) ve
`m1000-000004, m1000-000010` (flare); Aşama 2 `points_ok=5/5`, `margin_ok=True`, `objective=263,88692`,
`selected=False` (`"LQR aynı havuzda Aşama 1'i geçemedi (LQR 263.8869 ≥ Aşama 1 185.4125)"`),
`elapsed_s=6,899`; marjlar `worst_gain_margin_db=100,0`, `worst_phase_margin_deg=81,203`.

**Dürüst not:** Medyan temas hızı hatası hedefin çok altında (3,44 ≤ 15 kt), ancak kuyrukta
büyük bireysel hatalar var: tohum 44'te `m44-000007` +101,13 kt, `m44-000016` +75,29 kt,
`m44-000002` +68,83 kt (üçü de `full_success` — outcome kapısı temas hızını denetlemez;
A4 seçim kuralındaki `temas_hizi_hatasi` medyanı ve temas oranını veto eder; bu bireysel
uçlar D3'te aday seçiminde ayrıca izlenmeli). `m145-000017` uçuş max G 6,0175 ile
`full_success` (max_g uçuş geneli; iniş G'si değil). `m44-000013` `full_success` max_g 4,6125.
Bu değerler A1 hız optimizasyonundan önce/sonra aynıdır (etiketler D1 ile birebir).

### 2.2 Sentez, 18,6 m kanat — ayrıntı

Probe: `default_aircraft_definition().to_dict()` + `geometry.wingspan_m=18.6`,
`geometry.wing_area_m2=40.0`. Sentez `seed=5` → ayar havuzu tohumu **1005** (`m1005-000003/4`,
`m1005-000004/10`): `ok=True`, `method=structured`, `elapsed_s=106,594`, Aşama 1 96 çağrı,
amaç 224,70734 (taban 337,22456), iyileşenler `flare_sink_fps, flare_engage_agl_ft,
flare_hold_kp, flare_hold_ki, p5_speed_margin_kt, p4_theta_min_rad, fw_pitch_att_ki`;
Aşama 2 5/5, `margin_ok=True`, LQR 226,25978 ≥ 224,70734 → `structured`; marjlar GM 100 dB /
PM 87,418°. Değerlendirme havuzu `gen_mission_scenarios(20, seed=1100)` (`use_twin_commands=True`,
20 işçi):

| Otopilot | Full | Partial | Failure | Sebep dağılımı | Medyan temas (kt) | Medyan \|hata\| (kt) | Max G | Süre |
|---|---|---|---|---|---|---|---|---|
| Sentezli (seed=5) | **19/20** (%95) | 0 | 1 | `hard_landing`: 1 | 145,4 | **8,21** (n=20) | 4,3952 (iniş 3,4375) | 10,94 s |
| Taban `DEFAULT_AUTOPILOT_DEF` | **8/20** (%40) | 6 | 6 | `no_touchdown_float`: 6, `hard_landing`: 6 | 173,4 | 23,4 (n=14) | 5,0209 | 9,80 s |

Tek başarısız sentezli uçuş: `m1100-000009` `hard_landing` (`max_g_land=3,4375`, temas 140,7 kt,
hata −9,32 kt). Not: değerlendirme tohumu 1100, plan §2 tohum tablosunda "ayar/eleme
1000–1999" bandındadır; ayar havuzu 1005'in senaryoları (indeks 3,4,4,10) ile değerlendirme
havuzu 1100'ün 20 senaryosu ayrı sahnelerdir (aynı havuz kullanılmadı), ancak kabul bandı
(5000–5999) değildir — görev tanımı gereği A2 ölçümüyle aynı protokol; D3/D4 kabulünde
5000–5999 ve son denetim 9000–9099 kullanılmalıdır.

### 2.3 Lineer model ayrıntısı (`linear_probe.json`)

| Nokta (ft / kt) | ok | max_rel_diff | en kötü mod | within_10pct | trim α (°) | gaz | kısa periyot ωn |
|---|---|---|---|---|---|---|---|
| 5000 / 300 | ✓ | 6,749% | `roll_subsidence.lambda` | ✓ | 1,354 | 0,602 | 3,760 |
| 15000 / 200 | ✓ | 2,254% | `roll_subsidence.lambda` | ✓ | 5,046 | 0,488 | 2,258 |
| 15000 / 300 | ✓ | 4,989% | `roll_subsidence.lambda` | ✓ | 1,430 | 0,689 | 3,498 |
| 15000 / 450 | ✓ | 6,193% | `roll_subsidence.lambda` | ✓ | −0,191 | 0,942 | 6,281 |
| 22000 / 300 | ✓ | 2,907% | `roll_subsidence.lambda` | ✓ | 1,513 | 0,747 | 3,211 |
| 22000 / 450 | ✓ | 5,445% | `roll_subsidence.lambda` | ✓ | −0,117 | 1,107 | 7,568 |

A 12×12, B 12×4; `x_names = [Vt, Alpha, Theta, Q, Beta, Phi, P, Psi, R, Latitude, Longitude,
Alt]`, `u_names = [ThtlCmd, DaCmd, DeCmd, DrCmd]`; `fcs_states_included=False`; 6 nokta toplam
1,144 s. Hatalı noktalar (`alt=-1`, `vc=0`, `60000 ft/50 kt` trim başarısız) `ok=False + reason`;
diğer noktalar etkilenmez. `example_two_engine` (2 motor) noktası ok (`engine_count=2`,
mass 7760,78 kg); `mass_kg` 9000 ↔ 11000 trim kütlesini ve A matrisini değiştirir (α ve thrust
ağır uçakta artar). Testler: `tests/test_w12_d2_linear.py` 5 passed (2,68 s).

### 2.4 Gövde önerisi ayrıntısı (`codesign_probe.json`, `tests/test_w12_d2_codesign.py`)

| Çağrı | ok | Sonuç | Süre |
|---|---|---|---|
| Taban (soğuk) `genes={}` | True | b 10,1592 m, S 27,3126 m², boş 6399,2672 kg, yakıt 1,18046 kg/nm, drag=thrust_req 8197,66 N, 52 AeroBuildup çağrısı, IPOPT `Solve_Succeeded`, kutu uyarısı `cg_fraction alt sınırda (0.25)` | 14,36 s |
| Taban (sıcak tekrar) | True | `timing_s` dışı birebir aynı; `timing_s.total_s = 2,356` (< 6 s) | 2,36 s |
| `wingspan_m=30, max_step=0.10` | True | b 10,7369 m ∈ [0,9b0, 1,1b0]; istek 10,956'ya (1,1b0) kırpıldı | 2,84 s |
| `wingspan_m=30, max_step=0.01` | True | b 10,0596 m = 1,01b0 (bant ±%1'e ölçeklendi) | 2,90 s |
| `wingspan_m=30, max_step=10.0` | False | b **20,0 m** (kutu üst sınırı); `box_boundary.ok=False`, `blocking=False`, `"kisit eksik: wingspan_m üst sınırda (20)"`; statik marj 1,508 ve kök eğilme 652,9 kN·m ihlali | 2,31 s |
| `control_surface_scale=1.6, max_step=2.0` | True | sınırda `"kisit eksik: control_surface_scale üst sınırda (1.6)"` (engel değil) | 2,77 s |
| `tail_volume_ratio=0.0, max_step=1.0` | False | `constraints["screen"]["ok"] is False` (statik marj −0,162, trim yakınsamadı, elevator yetkisi 0), `ok=False` | 1,70 s |
| `AircraftDefinition` girdisi + `wingspan_m=10.9, wing_area_m2=29.9` | True | boş kütle 6399,27 → **6504,19 kg**, mtow 12000 → 12029,19 kg; bütçe farkı 0,000% | 2,81 s |

Bilinmeyen gen anahtarı (`foo`), yanlış tür (`"big"`, `True`, `None`, NaN/inf) → hızlı
`ok=False, aircraft_def=None, constraints["genes"]`; `max_step=0/-0.1/NaN/inf` → `ValueError`;
`max_step=True/"0.1"/None` → `TypeError`; `genes`/`aircraft_def` yanlış tür → `TypeError`.

### 2.5 Seçim Monte Carlo sonuçları (`selection_mc.json`)

| Senaryo | Tekrar | n | terfi | held | need_more | Yanlış `next_n` | 500 kademesi |
|---|---|---|---|---|---|---|---|
| (a) Aynı aday (yakıt kazancı 0) | 100 | 250 | **2 (%2)** | 4 (%4) | 94 (%94) | 0 | 94 → 2 terfi / 92 held / 0 need_more |
| (b) %5 daha iyi yakıt (güvenli) | 100 | 250 | **96 (%96)** | 0 | 4 (%4) | 0 | 4 → 4 terfi / 0 held |
| (c) Yavaş aday (yakıt −%10; hız takibi bozuk + temas 25 kt) | 50 | 250 | 0 | **50 (%100)** | 0 | 0 | — |
| (e) n=40, %5 daha iyi aday | 100 | 40 | 0 | 0 | **100 (%100, hepsi `next_n=250`)** | 0 | — |

Ayrıca deterministik testler: güvenlik vetoları tek tek + birleşik sıra (crash → hard_landing →
G → temas → hız), G 2. en yüksek kuralı (`tek uç 4,0` veto etmez; +0,15 göreli ihlal; `max_g`
yedeği; ölçüm yok → unverified), temas 15,0 sınır geçer / 15,1 ihlal, temas oranı düşüşü, hız
+%10 sınırı (11,0 geçer / 11,01 ihlal) & 25 kt tavanı (25,8 > 25, şampiyon 24), veto varken
%10 yakıt iyileşmesi bile held, yakıt çifti kuralları (20 çiftlik örnek: 2 outcome + 1 eksik
yakıt + 1 mesafe dışı → 16 çift; ±%2 sınırı 1,02 kabul / 1,0201 dışarı; türetme; eksik mesafe
kabul), Pareto 3 ölçüt `[[B,C,E],[A]]` ↔ 2 ölçüt `[[B,C],[A],[E]]`, 249↔250, 250 belirsiz →
500 (seed 7205 → promoted, 7226 → held; `max_pairs=250` ≡ `n_flights=500` ≡ 250 havuz),
500 simetrik fark → held, 500 regresyon → held, boş havuz/`max_pairs=0` → need_more/250,
sürüm uyumu, W10 satırları → held `[temas_hizi_hatasi, hiz_takibi_yetersiz]`. Toplam 26 test
12,5 s.

### 2.6 Hız ve etiket karşılaştırması (`speed_measure.json`)

| Ölçüm | D1 (HEAD) | D2 (güncel) | Oran |
|---|---|---|---|
| Tek uçuş duvar (m44-000000, 2 tekrar ort.; ısınma 7,668→4,123) | 7,562 s | 4,196 s | **1,80×** |
| Tek uçuş CPU (aynı koşular) | 7,383 s | 4,109 s | **1,80×** |
| 40 uçuş paralel kapı duvarı (`gate1.json` → `default_base_gate.json`, 20 işçi) | 32,75 s | 20,25 s | **1,62×** |
| 40 uçuş `(outcome, failure_reasons)` farkı | — | — | **0 / 40** |
| 40 uçuş `max_g`, `touchdown_vc_kt` farkı | — | — | **0 / 40** |

- Taban kapı sonucu: **39/40** (tohum 44: 19 full + 1 partial `m44-000015 no_touchdown_float`;
  tohum 145: 20/20) — D1 fallback ölçümüyle birebir.
- A1'in kendi ölçümü: CPU ~1,85–1,90×, duvar ~2,0–2,1× (tek uçuş); A5 bağımsız ölçümü aynı
  makinede 1,80× buldu (makine yüküne duyarlı; eski sürüm 9,2 s → 7,56 s bandında). Her iki
  ölçümde de **paralel 40 uçuş kapısı 2×'in altında** (1,6×): ısınma/varyant önbelleği, 20 işçi
  süreç başlangıcı, senaryo üretimi ve kalan `twin.step` (%43; A1 profili) maliyeti baskın.
  Hedef 2× karşılanmadı → **KISMİ**.

## 3. Betik arayüzü değişikliği (`scripts/baseline_gate.py`)

| Parametre / alan | Varsayılan | Açıklama |
|---|---|---|
| `--autopilot {default,synthesized}` | `default` | `synthesized`: `synthesize_autopilot(aircraft_def, DEFAULT_AUTOPILOT_DEF, seed=--synth-seed)` çıktısının `autopilot_def`'i kullanılır (gate/continuity/all; symmetry/static-thrust ile kullanım hatası → çıkış 2). |
| `--synth-seed N` | `0` | Sentez tohumu (negatif → argparse hatası 2). |
| JSON `autopilot`, `synth_seed`, `synthesis` | — | Üst düzey; `synthesis`: `ok, method, reasons, margins{...}, trim_points, objective, elapsed_s, stage1{...}, stage2{...}`. |
| JSON `td_speed_error_abs_median_kt` | — | Gate üst düzeyi (tüm uçuşların medyan \|`td_speed_error_kt`\|) + `per_seed[]` içinde aynı alan ve `td_speed_error_kt_n`; uçuş kayıtlarında `td_speed_error_kt`. |

Çıkış kodları değişmedi (0 geçti, 1 eşik altı, 2 kullanım/bağımlılık; sentez `autopilot_def`
üretmezse 2). `tests/test_baseline_gate.py`: 14 test (stub sentez, `--synth-seed`, JSON alanları,
yanlış kip/negatif tohum, medyan \|hata\|, `_dropped_summary` akışı). `scripts/README.md` güncel.

## 4. Şema sürümleri ve pin değişiklikleri

### Şemalar (additive minor — `contracts/versions.json`)

| Sözleşme | Eski → Yeni | Eklenen (opsiyonel; `required` değişmedi) |
|---|---|---|
| `flight_summary` | 1.2.0 → **1.3.0** | `fuel_used_kg` (≥0\|null), `distance_nm` (≥0\|null), `fuel_per_nm_kg` (≥0\|null), `td_speed_error_kt` (işaretli, sınırsız\|null), `speed_track_rms_kt` (≥0\|null), `alt_track_rms_ft` (≥0\|null), `control_saturation_frac` (0–1\|null), `landing_distance_m` (≥0\|null); `sink_rate_ms` (number ≥0) ve `touchdown` (1.2.0) korunur |
| `scenario` | 1.2.0 → **1.3.0** | `wind.turbulence`: kapalı nesne (`additionalProperties: false`), `required: ["intensity"]`; `model`: enum `["dryden"]`, varsayılan `"dryden"`; `intensity`: number ≥ 0; `seed`: integer ≥ 0 |

`contracts/README.md` sürüm geçmişi + kanıt testleri listesi güncellendi; donmuş
`contracts/examples/*` değişmedi (9 örnek güncel şemalarda geçerli). Yeni test dosyaları:
`tests/test_schema_flight_summary_v130.py` (yeni alan şekli, sınırlar, nullable, v1.0.0/v1.1.0
örnekleri, `summarize` çıktısı), `tests/test_schema_scenario_v130.py` (turbulence geçerli/
geçersiz, kapalı blok, varsayılanlar, v1.0.0/v1.1.0/v1.2.0 kayıtları, `gen_mission_scenarios`).

### Kırılan / güncellenen pinler (gerekçeli)

| Dosya: test | Eski pin | Yeni değer | Gerekçe |
|---|---|---|---|
| `tests/test_schema_v110.py::test_version_is_1_3_0` (eski adı `test_version_is_1_2_0`) | `x-version == "1.2.0"` | **`"1.3.0"`** | W12 D2 `scenario` 1.3.0 (`wind.turbulence` additive); v1.1.0 alanları/örnekleri hâlâ geçerli |
| `tests/test_schema_scenario_v120.py::test_version_is_1_2_0_and_versions_json_updated` | `x-version == "1.2.0"`, `versions.json scenario == 1.2.0` | **`"1.3.0"`** (ikisi de) | Aynı sürüm artışı; `engine_scope` şekli/opsiyonelliği testi değişmedi |
| `tests/test_schema_v120.py::test_version_is_1_2_0` | `x-version == "1.2.0"` | **`"1.3.0"`** | `flight_summary` 1.3.0 (8 yeni opsiyonel alan); 1.2.0 enum/touchdown testleri yeşil kaldı |
| `tests/test_contract_compat.py::test_scenario_v120_is_additive_and_optional` | `versions["scenario"] == 1.2.0` + `x-version == "1.2.0"` | sürüm iddiaları yeni **`test_scenario_v130_is_additive_and_optional`** / **`test_flight_summary_v130_is_additive_and_optional`** testlerine taşındı; eski test `engine_scope` şeklini ve `required` büyümemesini denetlemeye devam eder | `versions.json` 1.3.0; kazanımların additive kaldığı yeni testlerle kanıtlandı |
| `tests/test_baseline_gate.py` (yardımcı `_summary`, `fake_run_gate` stub imzası, çağrı iddiası) | `_summary` yeni alan yok; `fake_run_gate(..., *, workers=None)`; `calls == [{..., workers: 2}]` | `_summary` `td_speed_error_kt = vc_kt − 150` ekler; fake imza `autopilot_def/autopilot_mode/synth_seed/synthesis` kw'larını alır; çağrı sözlüğü bu alanları `None/"default"` ile taşır | `summarize_seed` medyan \|hata\| alanı + gate yeni parametreleri (davranış aynı; stub uyumu) |

Diğer tüm eski testler değişmeden yeşil (tam paket §5). `tests/test_w12_d1_*`,
`tests/test_w10_flight.py`, `tests/test_control_w9.py` vb. pinleri değişmedi.

## 5. Doğrulama

- `ruff check .` → **All checks passed** (ilk turda 8 hata — 1 `TRY004` gerekçeli `noqa`, 7 import
  düzeni/kullanılmayan import — sonrası 0).
- **Yeni/ilgili hedefli set** (`-m "not slow"`): `test_w12_d1_autopilot, test_w12_d1_multimotor,
  test_w12_d1_engine_patch, test_w12_d2_summary_fields, test_w12_d2_linear, test_w12_d2_segments,
  test_w12_d2_dryden, test_w12_d2_synthesis, test_w12_d2_controller, test_w12_d2_selection,
  test_w12_d2_codesign, test_baseline_gate, test_contract_compat, test_schema_v110,
  test_schema_scenario_v120, test_schema_scenario_v130, test_schema_v120,
  test_schema_flight_summary_v130, test_contracts, test_schema_aircraft_v110,
  test_schema_autopilot_v110` → **568 passed, 1 deselected (slow), 82,30 s**.
- **Slow test ayrı:** `tests/test_w12_d2_synthesis.py -m slow` → **1 passed, 110,62 s**
  (gerçek `synthesize_autopilot` seed=0 + flare & descent parçaları).

| Test dosyası | Test sayısı | Süre (tek başına) | Not |
|---|---|---|---|
| `tests/test_w12_d2_summary_fields.py` | 26 | 4,7 s | 1 `@sim` gerçek uçuş (m44-000000) |
| `tests/test_w12_d2_linear.py` | 5 | 2,7 s | tamamı `@sim` (6 nokta, hatalı nokta, example2, kütle, determinizm) |
| `tests/test_w12_d2_segments.py` | 4 | 7,8 s | 2 `@sim` (4 tür + descent pini), 2 hızlı |
| `tests/test_w12_d2_dryden.py` | 31 | 7,1 s | 1 `@sim` (approach D1 pini + türbülans determinizmi) |
| `tests/test_w12_d2_synthesis.py` | 15 | 4,7 s (14 hızlı/sim) + 110,6 s (1 `@slow @sim`) | sahte segment/linearize + gerçek 1 nokta marj + gerçek sentez |
| `tests/test_w12_d2_controller.py` | 19 | 0,2 s | tamamı hızlı (referans fixture, eg/flare/TECS) |
| `tests/test_w12_d2_selection.py` | 26 | 12,5 s | tamamı hızlı (sentetik MC ~11 s) |
| `tests/test_w12_d2_codesign.py` | 23 | 30,6 s | 7 `@sim` (8 pahalı çağrı; soğuk 14,4 s + 7 sıcak) + 16 hızlı |
| `tests/test_schema_scenario_v130.py` | 41 | 0,2 s (collect) | turbulence geçerli/geçersiz (parametrik) |
| `tests/test_schema_flight_summary_v130.py` | 57 | 0,2 s (collect) | yeni alanlar (parametrik sınır/ihlal) |
| `tests/test_baseline_gate.py` | 14 | 0,8 s | stub sentez + medyan \|hata\| |

- **Tam paket:** `.venv\Scripts\python -m pytest -q -o addopts=""` (sim + slow dâhil) →
  **2003 passed in 411,04 s (6 dk 51 sn)**, 0 kırık, 0 atlama (D1: 1750 passed / 384,02 s;
  +253 test). En yavaş: `test_real_synthesis_default_aircraft_seed0` 104,54 s,
  `test_w10_flight.py::..._450_vs_449_real_flight` 14,62 s, `test_w12_d2_selection.py::test_monte_carlo...`
  11,24 s. Log: `%TEMP%\ivmex\w12\d2\a5\full_pytest.log` (scratch, repoda değil).

## 6. Açık işler / ertelenenler

1. **Uçuş hızı hedefi (≥ 2×) karşılanmadı — KAPI 2 "Uçuş hızı" KISMİ.** Tek uçuş 1,80×
   duvar/CPU (A1: 1,85–1,90× CPU / 2,0–2,1× duvar); 40 uçuş paralel kapı 1,62× (32,75 → 20,25 s).
   Plan §5 D2 A1-5 gereği **Numba veya Rust ayrı iş önerisi:** kalan sıcak yol `px4_twin/controller.py::step`
   (~%43; `_gain`/`_pid`/`_check_scalar` sözlük erişimleri), `fdm.run` (~%24, JSBSim'in kendisi —
   Rust/Numba kapsamı dışı), işçi başlangıcı/varyant önbelleği/IPC (~%20+). Öneri: `PX4Twin.step`
   + `_BaselineAutopilot.step` iç döngüsünün Numba `@njit` (veya Rust/PyO3) çekirdeğine
   taşınması ve 20 işçi için varyant ön-ısıtmasının işçi başlangıcından önce yapılması;
   birebir sonuç etiketi karşılaştırması (40/40) her optimizasyonda korunmalı.
2. **Sentez çıktısındaki bireysel kuyruk hataları:** medyan temas hızı hatası 3,44 kt hedefin
   altında olsa da sentezli 40 uçuşta `m44-000007` +101,13 kt, `m44-000016` +75,29 kt,
   `m44-000002` +68,83 kt (`full_success` sayıldı — outcome kapısı temas hızına bakmaz) ve
   `m145-000017` uçuş max G 6,0175 (`full_success`, iniş G'si değil). A4 güvenlik kapısı
   medyan temas hızı + p90 iniş G'si ile bunları veto eder; D3'te aday ön elemesinde bu
   kuyruğun ayrıca izlenmesi önerilir. Sentezli taban 38/40 tam sınırda (eşik 38): tohum 145'te
   `m145-000004 goaround_abort` (GA) ve `m145-000011 hard_landing`.
3. **İki motorlu taban (D1 açık işi):** D2'de sentez/tam kapı varsayılan tanımla (1 motor fallback)
   ölçüldü; `example_two_engine` (2×76000 N) sentezli 40 uçuş kapısı D2'de koşulmadı
   (linear'de 2 motorlu nokta ok, `engine_count=2`). 38/40'a ulaşırsa
   `DEFAULT_ENGINE_COUNT_OVERRIDE=None` kararı koordinatörde.
4. **`autopilot_def` şeması:** `energy_guidance`, `flare_authority` (ve LQR'un `architecture`/
   `fcs_blocks`/`gain_schedule` alanları) `autopilot_def` 1.1.0 kökünde ek alan olarak geçerli
   (şema kökü `additionalProperties` kısıtlamıyor; `PX4Twin._extra` kayıpsız tur). D2'de
   `autopilot_def` şema sürümü artırılmadı; D3'te bu alanlar sözleşmeye bağlanmak istenirse
   additive 1.2.0 önerilir (A2/A5 kararı).
5. **Ayar/eleme tohum bandı notu:** 18,6 m kanat değerlendirmesi görev tanımı gereği tohum
   1100 × 20 (plan §2 bandı 1000–1999 = ayar/eleme). Ayar havuzu 1005 (indeks 3,4,4,10) ile
   senaryo kümesi ayrık; kabul/son denetim için 5000–5999 / 9000–9099 kullanılmalı (D4).
6. **`landing_distance_m`:** şemaya 1.3.0'da eklendi ve A1 üretiyor; A4 `_landing_distance_m`
   yalnız **pozitif** satır değerlerinin medyanını kullandığından grace'te temas edilen
   uçuşlarda 0,0 → üçüncü Pareto ölçütü çoğu uçuşta devre dışı kalabilir (2 ölçütlü Pareto).
   D3'te `landing_distance_m` ölçüm penceresi (temas→rollout) netleştirilmeli ya da 0.0
   geçerli sayılmalı (A1/A4 kararı).
7. **Dryden türbülansı:** `scenario` 1.3.0'da opsiyonel; üretici (`scenarios/` A3) varsayılan
   olarak yazmaz (opt-in). Tohumlu Dryden determinizmi ve D1 pini doğrulandı; yoğun türbülanslı
   görev kapısı ölçümü D3/D4 kapsamına bırakıldı.
8. **`weights` / `objective` varsayılanları:** sentez amaç ağırlıkları `DEFAULT_WEIGHTS`
   (bkz. §1 A2); D3'te yiyecek/performans dengesi değiştirilirse A2 sahibiyle kararlaştırılmalı.

## 7. Koordinatör / D3 için notlar

- **A2 alanları:** sentezli otopilot `autopilot_def` üst düzeyinde `energy_guidance =
  {"mode": "w12", <31 parametre>}` ve `flare_authority = "twin"` taşır; LQR seçilirse ayrıca
  `gain_schedule = {"tecs": {...}, "point_0".."point_4": {...sayısal...}}`,
  `architecture = "px4_cascaded_pid_tecs_lqr"`, `fcs_blocks` (tecs/lqr/flare). Bu alanlar
  yoksa `PX4Twin.step` bayt-eşit eski yoldur; `flight.py` `flare_authority == "twin"` iken taban
  flare servosunu yazmaz. Sentez `weights` anahtarları: `td_speed_error_kt, sink_rate_ms,
  speed_track_rms_kt, alt_track_rms_ft, control_saturation_frac, outcome_fail, no_touchdown` +
  özel anahtarlar (ör. `fuel_per_nm_kg`). `elapsed_s` dışındaki tüm alanlar deterministiktir;
  `stage1.segment_calls` bütçe 96.
- **A3 `genes` anahtarları (10):** `wingspan_m, wing_area_m2, sweep_deg, taper, tip_twist_deg,
  camber, thickness, tail_volume_ratio, cg_fraction, control_surface_scale`. `propose_airframe`
  `ok=False` dönebilir (engelleyici kısıt/ekran) — `aircraft_def` yine dolu olabilir; D3 aday
  üretiminde `ok` ve `constraints["box_boundary"]["blocking"]` ayrımına dikkat: kutu sınırı
  uyarısı (`blocking: False`) adayı elemez. `max_step` nesil başına b/S ±%10 (0.10) hedefiyle
  çağrılmalı; ilk çağrı ~14–15 s (aerosandbox import), sıcak ~2,4–3,0 s.
- **A4 `evaluate_promotion` imzası:** `evaluate_promotion(candidate_rows, incumbent_rows, *,
  candidate_meta=None, incumbent_meta=None, n_flights=None, max_pairs=None, bootstrap_seed=
  20261223, bootstrap_samples=2000, confidence=0.95)`. D3 akışı: 20 senaryoluk ön eleme
  (güvenlik vetosu yok + `fuel_delta_kg_per_nm < 0`) → 250 çiftlik onay havuzu (tohumlar
  5000–5999, CRN aday+şampiyon) → `need_more` & `next_n == 500` ise `flights_needed` (250) ek
  çift koşulup 500 çiftle tekrar çağrı; `n_flights` toplam uçuş (çift = n_flights // 2),
  `max_pairs` doğrudan çift sınırı. Kayıtlara `score_version: "w12-v1"` yazılmalı; eski/yeni
  karışımı `ensure_compatible_score_version` / meta `score_version` ile `ValueError` verir.
  Satırlar `flight_summary` 1.3.0 alanlarını taşımalıdır (`td_speed_error_kt`,
  `speed_track_rms_kt`, `max_g_land`, `fuel_per_nm_kg`/`fuel_used_kg`+`distance_nm`,
  opsiyonel `landing_distance_m`); eski W10 satırları güvenlik kanıtlanamadığından `held` olur.
  `empty_kg` meta'dan (`candidate_meta={"empty_kg": ...}` ya da `mass`/`aircraft_def.mass`)
  verilmelidir — görev kütlesi `mass_kg` boş kütle yerine kullanılmaz.
- **Baseline gate:** KAPI 2/3 ölçümleri için `scripts/baseline_gate.py --mode gate --autopilot
  synthesized --synth-seed 0 ...` kullanılabilir; JSON'da `autopilot/synth_seed/synthesis` ve
  `td_speed_error_abs_median_kt` vardır. Varsayılan kapı (KAPI 1/2 tabanı) hâlâ `--autopilot
  default` ve `DEFAULT_AUTOPILOT_DEF`'tir (D1 fallback `count=1` korunur).
- **D1 `--mode all` uyumu:** `symmetry`/`static-thrust` otopilot kullanmaz; `--autopilot
  synthesized` ile bu kipler çağrılırsa çıkış 2 (kullanım hatası). `--mode all` varsayılan
  `--autopilot default` ile D1 davranışındadır.
