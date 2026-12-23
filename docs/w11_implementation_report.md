# W11 — Fütüristik Formlar İçin Fizik: Genom v2, Tam Uçak Aero, Gerçek JSBSim XML, Kütle Bütçesi, `screen_definition`, İlk Aileler (v0.19.0)

Tarih: 2026-12-23 · Taban: `v0.18.0` (`0b1a8dd`, 1171 test) · Kaynak plan: `docs/w11_plan.md` (W10 analizi §5.3 madde 1–6; madde 7 = W12) · Yöntem: ayrık dosya sahipliğiyle 2 dalga × paralel ajan (dalga 1: CONTRACTS, AERO, MASS, XML; dalga 2: SCREEN, FAMILIES, EVOL) + koordinatör entegrasyonu.

**Sonuç:** Genom v2 (`aircraft_def` **v1.2.0**) şemada ve `definition.py`'de yaşıyor; AeroSandbox 4.2.10 ile tam uçak aerodinamiği (AeroBuildup + stabilite türevleri + Kulfan + LiftingLine + VLM) çalışıyor; stok şablondan bağımsız **gerçek JSBSim XML üretici** 8 düzen için JSBSim'de yüklenip açık döngüde doğrulandı; kütle/atalet bütçesi AeroSandbox `MassProperties` ile; `screen_definition` uçurmadan 0,54 s/aday; **8 aile** presetinin tamamı şema + kutu + ekran geçiyor (birincil 4: conventional, flying_wing, v_tail, canard); evrim hattı `topology` bloğu olan tanımlarda üretilmiş varyant + ekran kapısı + `--layout` + topoloji geçişi kullanıyor; `topology` bloğu olmayan eski tanımlar **birebir** eski yoldan gidiyor.

---

## 1. İş paketi → öz

### 1.1 W11-CONTRACTS — `aircraft_def` v1.2.0 (genom v2)

- Yeni kök bloklar (hepsi opsiyonel, `additionalProperties: false`): `topology` (`layout`: conventional, flying_wing, canard, tandem, v_tail, bwb, boxwing, lifting_body), `control_surfaces[]` (`name`, `kind`, `surface`, `side`, `span_frac`, `chord_frac`, `deflection_max_deg`, `mix`), `morphing` (`enabled/axis/range_deg/mode`), `mass_balance` (`cg_fraction`, `ixx…ixz_slug_ft2`, `items[]`, `wing_kg_m2`, `fixed_systems_kg`).
- Genişletmeler: `planform.stations[].airfoil` → string | `{kind:"naca4",m,p,t}` | `{kind:"kulfan",upper[8],lower[8],trailing_edge_thickness,name}`; `planform.winglet`; `tails` + `arm_m/sweep_deg/dihedral_deg/taper/thickness_ratio/fin_cant_deg`; `fuselage.sections` (2–16 kesit); `propulsion.units[].vector_deg/name`.
- `contracts/versions.json` aircraft_def `1.2.0` (min_accepted `1.0.0`); `contracts/README.md` geçmiş; `contracts/examples/*` DONMUZ (v1.0/v1.1 örnekleri v1.2.0'dan geçer).
- `airframe/definition.py`: `topology`, `control_surfaces`, `morphing`, `mass_balance` tipli alanlar, kayıpsız tur, `example()` çıktısı bayt-eşit. `airframe/limit_box.py`: `tail_volume_ratio` alt sınırı `0.5 → 0.0` (tailless 0 artık `validate_limits`'ten geçer).
- Testler: `tests/test_schema_aircraft_v120.py` (247), `tests/test_contract_compat.py` (34), `tests/data/aircraft_def_v120_sample.json` (uçan kanat v2 örneği). Koordinatör düzeltmesi: örnekte `le_x_m` uçta negatif (x ileri + kuralı), Kulfan uç profili `KULFAN_CAMBERED_2` katsayıları, elevon `mix` işaretleri varsayılanla uyumlu (sol aileron +0.6 / sağ −0.6); `tests/test_schema_aircraft_v110.py`'de 3 v1.1 pininin güncellenmesi (sürüm pinini `versions.json`'a bağlama; v1.2 bloklarını tipli alanlarda bekleme; `extra` örneğini `future_block` yapma).

### 1.2 W11-AERO — `airframe/aero_model.py`, `airframe/kulfan.py`

- `estimate_aircraft_aero(definition, *, alpha_deg=None, beta_deg=None, delta_deg=None, altitude_m=3000.0, mach=None, with_grid=True, with_stability=True)` → `stability` (CLa, Cma, CYb, Clb, Cnb, Clp, Cmq, Cnr, Cyp, Cnp, Cyr, CL0, CD0, Cm0, x_np_m, x_cg_m, static_margin, alpha_trim_deg, CL_trim, LD_trim, CL_approach, CL_max_ll…), `control` (elevator/aileron/rudder türevleri 1/° + `delta_max_deg` + `available`), `grid` (`CL_alpha`, `CD_alpha`, `Cm_alpha`, `elevator.{CL,Cm,CD}` [α][δe] 2B, `lateral` + `lateral_2d`), `reference`, `timing_s`, `vlm_crosscheck`, `warnings`.
- AeroSandbox 4.2.10: `AeroBuildup.run_with_stability_derivatives`, `Fuselage`/`FuselageXSec`, çok istasyonlu `Wing`/`WingXSec` + winglet, `ControlSurface` + `with_control_deflections` (sanal kanal türevleri `fcs_mixer` karışımıyla), `KulfanAirfoil` (CST 8+8; `airframe/kulfan.py`: `KULFAN_CAMBERED_2`, `KULFAN_SYMMETRIC_12`, `kulfan_airfoil`, `kulfan_polar_summary`), `LiftingLine` (CLmax/stall), `VortexLatticeMethod` (izole kanat çapraz kontrolü).
- Koordinat: genome x ileri + (uçta `le_x_m` negatif) → AeroSandbox x geriye; eski x-geriye-pozitif örnekler için `compat_aft_positive` uyum yolu + uyarı.
- Ölçümler (sıcak, gerçek):

| | `example()` (v1.1 fallback) | v2 uçan kanat (sweep 40, taper 0.6, twist −3, camber 0.02, cg 0.25) |
|---|---|---|
| CLa / Cma | 4.043 / −1.083 | 4.087 / −0.0724 |
| Clb, Cnb, CYb | −0.087, +0.125, −0.386 | +0.027, +0.001, −0.004 |
| Clp, Cmq, Cnr | −0.534, −7.61, −0.177 | −0.589, −6.38, −0.0015 |
| static_margin | +0.268 | +0.0177 |
| trim α / δe, CL_trim, L/D | 7.44° / −4.48°, 0.458, 12.9 | 4.69° / −0.33°, 0.442, 29.5 |
| CL_max_ll / α_stall | 0.677 / 15.7° | 0.842 / 16.0° |
| VLM çapraz (rel_diff) | −1.2% | −21.3% (kamber; belgeli) |
| süre `with_grid=False` / `True` | 0.45–0.53 s / 0.72–0.86 s | 0.50–0.60 s / 0.80–0.91 s |
| önbellekli tekrar | 0.0003 s | aynı |

  Not: yeni süreçte ilk çağrı AeroSandbox/NeuralFoil ısınmasıyla 5–9 s; hedef 0.15–0.35 s aşıldı çünkü 4 gerçek motor çağrılıyor (stabilite 11 koşum + 3 kontrol + trim + LL + VLM). `grid.elevator` δ ekseni 5 çapadan (Lagrange) — α ≤ 8°'de ≲0.012 CL hatası, stall köşesinde ~0.07.
- Testler: `tests/test_w11_aero_model.py` **66** (hepsi `sim`).

### 1.3 W11-MASS — `airframe/mass_budget.py`

- `estimate_mass_budget(definition, *, payload_kg=0.0)` → `empty_kg, mtow_kg, cg_fraction, cg_x_m, mac_m, inertia{ixx,iyy,izz,ixz} kg·m², inertia_slug_ft2, components[], wetted_area_m2, wing_kg_m2, method, warnings`; `mass_balance_block(definition, *, payload_kg=0.0)` → `{cg_fraction, ixx…ixz_slug_ft2, items}`; `wetted_area(definition)`.
- Bileşenler: kanat kg/m² `62·(AR/4)^0.35·(0.12/t)^0.5` (30–160 kırpma; `mass_balance.wing_kg_m2` override), gövde 22 kg/m² (Ramanujan ıslak alan), kuyruk 0.55×kanat (canard 0.60), motor `max_thrust/(75|55|20 N/kg)`, sabit sistemler/items/payload.
- AeroSandbox 4.2.10'da `mass_properties_wing/fuselage` **yok** (venv'de doğrulandı): `mass_properties_of_rectangular_prism` (kanat şeritleri, kuyruk), `mass_properties_of_ellipsoid` (gövde), `MassProperties` + `__add__` + `get_inertia_tensor_about_point` (paralel eksen) kullanıldı; nokta kütleler `MassProperties(mass, x, y, z)`. `method` alanı bunu belgeler.
- Ölçüm: `example()` empty 6400,0 kg (CG 0.3203, mac 2.798 m, inertia kg·m² 15 654 / 33 515 / 48 471 / 893 → slug·ft² 11 546 / 24 719 / 35 751 / 659), süre **0.105 ms** ısınmış (ilk çağrı import ~0.7–0.9 s); v2 uçan kanat 7667,3 kg (tanım 7500 → uyarı +%2,2), 0.18 ms; span 10→14→18 m → Ixx 16 255→39 254→76 487 kg·m².
- Payload semantiği: `estimate_mass_budget(defn, payload_kg=P).empty_kg = boş + P` (XML'de `emptywt = empty_kg − payload_kg`).
- Testler: `tests/test_w11_mass_budget.py` **14**.

### 1.4 W11-XML — `airframe/fcs_mixer.py`, `airframe/aircraft_xml.py`, `airframe/xml_export.py` (2 nokta)

- `fcs_mixer.py`: `mixer_kind_for_layout`, `layout_mixer`, `mixed_deflections`. 5 tür: `conventional`, `tailless_elevon`, `canard_elevon`, `ruddervator`, `tvc`. Kanal sözleşmesi: elevator + = burun-aşağı, aileron + = sağa yatış, rudder + = burnu sağa; fiziksel yüzey + = TE-aşağı (dümen: TE-sol; V-kuyruk sol panel aynalı; canard −1). `control_surfaces` bloğu varsa ondan, yoksa layout varsayılanı.
- `aircraft_xml.py`: `export_jsbsim_aircraft(definition, out_dir, *, reset_name="gen_variant", aero=None, mass=None, payload_kg=0.0, payload_station_m=0.0)` → tam `fdm_config`: `fileheader`, `metrics` (wingarea/wingspan/chord/htail/vtail + AERORP/EYEPOINT/VRP), `mass_balance` (ixx…ixz, emptywt, CG, pointmass), `ground_reactions` (NOSE/LEFT/RIGHT BOGEY + 3 STRUCTURE; yay/sönüm kütleye ölçekli, oturma ~5.78 ft), `propulsion` (F100-PW-229 + `direct` thruster kopyası `out_dir/engine/`, `engine.count` klonu, 4 tank), `flight_control` (sade doğrudan kanallar: elevator/aileron/rudder → `fcs/*-pos-rad` ±mixer `max_deg`; speedbrake 45°; gear kinematic; steer; brake), `aerodynamics` (LIFT/DRAG/SIDE/ROLL/PITCH/YAW: `CLtb/Cmtb/CDtb` α(rad)×δe(rad) tabloları; `CLq/Cmq/Clp/Clr/Cnr/Cnp/Cyp/Cyr`; `CYb/Clb/Cnb` β; `Clda/Cnda/CYda/Cndr/CYdr/Cldr`; `CDDsb/CmDsb/CLDsb`; `CDgear=0.027`; stok property adları). Deterministik, `reset_<ad>.xml` ve rapor (`kind="generated"`, `paths`, `files`, `sha256`, `mass_balance`, `aero_model`, `mixer`, `fcs`, `notes`, `load_recipe`).
- `xml_export.py`: `export_jsbsim_xml` stub'ı gerçek delegasyona çevrildi; `verify_variant(report)` `kind=="generated"` → `aircraft_xml.verify_generated_variant`. Başka değişiklik yok; legacy 65 test yeşil.
- JSBSim kanıtı (gerçek `aero_model` + `mass_budget`, 4 düzen + sentetik 4 düzen, 5 s açık döngü dt=1/120, gaz 0.6): hepsi load/ic True, `inertia/weight-lbs` beklenen/gerçek Δ=0.000 (ör. 17109.58 / 17109.58); 5 s sonunda durum sonlu, zeminde oturuyor (alt 5.78 ft, vc 36–41 kt); `aero/coefficient/CLtb/(qbar·Sw)` tablo interp ile birebir (−0.0448 / −0.0448). Çift motorda iki motor ≈ %5 içinde eşit itki. +elevator-cmd → +pos-rad → `Cmtb` düşüyor (burun-aşağı).
- Not: JSBSim 1.3.3'te `aero/clsq` her zaman 0 (stok f16'da da) → CL kanıtı `aero/coefficient/CLtb/(aero/qbar-psf·metrics/Sw-sqft)` üzerinden. JSBSim `<location>` çerçevesi X geriye (+), Y sağ, Z yukarı (+); kuvvet/moment gövde eksenleri X ileri, Z aşağı.
- **Dürüst sınır (W12 A3 düzeltecek):** üretilen XML stok `F100-PW-229` motor dosyasını **olduğu gibi** kopyalar — `engine.max_thrust_n`/`count` itki ölçeklemesi yapmaz (tank kapasitesi ve rapor için kullanılır). `count>1` klonları FCS'te `fcs/throttle-pos-norm[i]` üretir; per-engine gaz komutu W12 D1.
- Testler: `tests/test_w11_fcs_mixer.py` **27**, `tests/test_w11_aircraft_xml.py` **25** (9 `sim`).

### 1.5 W11-SCREEN — `airframe/screening.py`

- `screen_definition(definition, *, box=None)` → `{ok, reasons[], checks{schema,limits,mass,aero,stability,control,modes}, metrics{...}, timing_s, summary}` (+ `layout`, `screening_version`, `timing_note`).
- Eşikler: `validate_limits( DEFAULT_LIMIT_BOX)`; boş ≤ MTOW; kanat yüklemesi 80–650 kg/m²; T/W ≥ 0.18; trim yakınsamış, `|δe_trim| ≤ 0.85·δe_max`, `LD_trim ≥ 5`, `CL_approach ∈ [0.15, 0.95]`; `static_margin ∈ [0.02, 0.40]`, `Cma < 0`, `|−Cma/CLa − SM| ≤ 0.02`; elevator `|dCm/dδe|·δe_max ≥ 0.05`; aileron `|dCl/dδa| ≥ 0.002 1/°` ve tahmini sürekli yatış ≥ 25 °/s; yaw `|dCn/dδr|·δr_max ≥ 0.015` (tailless + yüzey yoksa muaf); modlar (kısa periyot ωn ≥ 0.3, ζ ≥ 0.05; phugoid ζ ≥ −0.05; holland roll ζ ≥ 0; spiral T2 ≤ 200 s veya holland roll kararlı).
- Ölçüm: sıcak **0.538 s**/aday (aero içi 0.418 + LL 0.059 + VLM 0.059 + trim 0.055), önbellekli ~0.001 s; ilk hazırlık çağrısı 1.35 s. `example()` → ok (SM 0.2678, L/D 12.91, roll 603.9 °/s); ret kodları: `static_margin:-0.197<0.02`, `limits:geometry.wingspan_m=25.0 ... dışında`, `thrust_to_weight:0.034<0.18`, `wing_loading:2152.9>650.0`, `elevator_authority:0.0494<0.05`, `schema:topology.layout geçersiz: 'biplane'`, `empty_kg:14836.2>12000.0`.
- Mod formülleri yaklaşık (belgeli): SP `ωn²≈−(qSc/Iyy)Cma`, sönüm `Cmq`; phugoid `ζ≈CD/(√2 CL)`; holland roll `Cnb/Cnr`; spiral 4 durumlu yanal sistemden.
- Testler: `tests/test_w11_screening.py` **18** (`sim`, 6.5 s).

### 1.6 W11-FAMILIES — `airframe/families.py`

- `FAMILIES` (8 aile, tam v1.2 sözlüğü), `FAMILY_ORDER`, `PRIMARY_FAMILIES`, `SECONDARY_FAMILIES`, `family_definition(layout, *, generation=0, aircraft_id=None)`, `list_families()`, `next_family(layout)` (döngü: conventional → flying_wing → v_tail → canard → tandem → bwb → boxwing → lifting_body → conventional).
- Tüm 8 aile `screen_definition` → `ok=True, reasons=[]`:

| layout | mixer | SM | trim α / δe | L/D | CL_app | boş/MTOW kg | T/W |
|---|---|---|---|---|---|---|---|
| conventional | conventional | 0.241 | 4.75° / −3.48° | 14.1 | 0.487 | 6400/12000 | 0.65 |
| flying_wing | tailless_elevon | 0.245 | 7.39° / −5.49° | 32.0 | 0.449 | 2900/4200 | 0.29 |
| v_tail | ruddervator | 0.167 | 4.75° / −2.03° | 14.1 | 0.487 | 6400/12000 | 0.65 |
| canard | canard_elevon | 0.060 | 3.73° / −4.29° | 29.5 | 0.461 | 5200/9500 | 0.82 |
| tandem | conventional | 0.333 | 4.05° / −5.97° | 14.2 | 0.561 | 6400/12000 | 1.29 |
| bwb | tailless_elevon | 0.055 | 6.64° / −4.55° | 22.7 | 0.487 | 6800/11500 | 0.67 |
| boxwing | conventional | 0.315 | 3.88° / −5.99° | 14.3 | 0.592 | 6200/11500 | 1.35 |
| lifting_body | tailless_elevon | 0.052 | 6.65° / −3.88° | 20.4 | 0.426 | 5600/10000 | 0.77 |

- Seçimler: `flying_wing` b=13, S=21, sweep 45°, taper 0.55, twist −3°, camber 0.02, cg 0.25, 5 istasyon, uçta Kulfan `kulfan_cambered_2`, gövde bloğu yok, elevon span [0.45,0.98] / chord [0.62,0.98] δmax 28°, winglet 0.5 m / 75° (winglet'siz Cnb ≈ −0.0003 → holland roll reddi; winglet ile Cnb +0.0013). `v_tail`: 12 m² eğik fin (6+6, span 7, cant 45°, kol 4.8, taper 0.42) + 2 ruddervator + 2 aileron. `canard`: b=18, S=28 (AR 11.6), sweep 44°, taper 0.3, canard 1.2 m² (span 1.2, mix elevator −1, δmax 30°), fin 4.5 m², gövde 14.4×0.7×0.65 m — kutu içinde (cg ≥ 0.25) düşük AR delta kanatla SM negatif kalıyor; yüksek AR + küçük canard + kısa ince gövde ile SM +0.060.
- Testler: `tests/test_w11_families.py` **67**; 8 preset `prepare_aircraft_variant` (üretilmiş XML) ile sorunsuz.

### 1.7 W11-EVOL — entegrasyon (`runner_jsbsim/flight.py`, `orchestrator/*`, `airframe/morphology.py`)

- **Varyant seçici:** `definition.topology is not None` → `_prepare_generated_aircraft_variant`: `aircraft_xml.export_jsbsim_aircraft` → `verify_variant` → manifest (`kind="generated"`, `genome_version=2`, `variant_cache.export_kind="generated"`, `engine_patch_requested/applied=False`) → atomik yayın. `variant_cache_key(..., export_kind="legacy")`: legacy anahtar **bayt-eşit**; generated anahtarı `export_kind="generated"` + `generated_export_schema=1` + modül imzaları içerir. Legacy `export_f16_variant` yolu dokunulmadan kaldı. Ölçüm: soğuk generated export 1.27–3.03 s (aile başına; conventional 3.03, flying_wing 2.21, v_tail 1.74, canard 1.27), sıcak önbellek 0.056–0.088 s.
- **Ekran kapısı:** `run_generation(..., screen=None)` (`None` → `topology` varsa etkin); `screen_definition` `runner.run` öncesi; `run_dir/screening.json`; ret → uçuş yok (Tier1Runner kurulmaz, `run_flight`/CSV/snapshot yok), özet `screened_out=True`, `screen_reasons`, sıfır alanlar, `GEN_SCREENED` olayı; `evolve_generation(..., screen=None)` erken dönüş.
- **multigen:** `run_generations(..., layout=None)`; gen_000 tabanı `family_definition(layout, generation=0)`; `screened_out` aday → uçuşsuz `held` (`VETO_SCREEN="screen_reddi"`, `veto_reasons=["screen_reddi"]`, `screen_reasons`, `screened_out=True`), paired/incumbent/onay/audit yok, `errors` temiz, `morph_attempt += 1`; `layout` state/rapor/olayda; resume'da state'teki layout üstün; `--layout` + `--init-from` → `init_from` kazanır; bilinmeyen layout `ValueError`/CLI çıkış 2.
- **CLI:** `run-gens --layout <ad>`.
- **morphology:** `V2_MORPH_PROPOSAL_CYCLE = ("planform","airfoil","topology","auto")`, `morph_proposal_for_round_v2`; `morph_step(proposal="topology")` → `next_family` ile aile değişimi (tüm v2 bloklar yeni preset'ten, `morph_genes` korunur, `report["family_switch"]`, legacy tanımda `ran=False`); legacy döngü/davranış aynı; `_morph_leg` v2'de v2 döngüsünü kullanır.
- Testler: `tests/test_w11_integration.py` **23**; eski setler (10 dosya) 140/140 yeşil; eski pin değişikliği yok.

---

## 2. Doğrulama

| Adım | Sonuç |
|---|---|
| Tam paket | **1661 passed** (375,92 s; W10 sonu 1171 → **+490 test**), `ruff check .` temiz |
| ruff | `ruff check .` temiz |
| Dalga-1 testleri | aero 66, mass 14, mixer 27, xml 25 (52'si birlikte 12,0 s), schema v1.2 247, contract compat 34, schema v1.1 76 |
| Dalga-2 testleri | screening 18, families 67, integration 23 |
| Gerçek uçuş probu | W11 kapanışında `artifacts/w11_probe/*` (aşağıda §4) |

---

## 3. Davranış değişiklikleri / geriye uyum

1. `aircraft_def` şeması 1.2.0; v1.0/v1.1 tanımlar aynen geçerli. Legacy tanımlar (`topology` yok) evrim/uçuş hattında **tümüyle eski yoldan** gider (stok-patch varyant, ekran kapısı yok, eski morf döngüsü).
2. `LimitBox.tail_volume_ratio` (0.0, 1.2) — tailless tanımlar kutu denetiminden geçer.
3. `variant_cache`: generated girdiler farklı anahtar şemasında (`export_kind="generated"`); eski önbellek anahtarları değişmedi.
4. `run-gens --layout` yeni; `run_generations` yeni `layout` kwarg'ı; `run_generation`/`evolve_generation` yeni `screen` kwarg'ı; `run_state.json`'a `layout`.
5. Olay dosyası: yeni `gen_screened` olayı.

---

## 4. Gerçek uçuş probu (dürüst durum)

W11 kapanışında `run-gens --layout <aile> --n 1 --count 2 --seed 43 --max-minutes 10 --no-early-stop --root artifacts/w11_probe/<aile>` ile üretilmiş XML yolunun gerçek twin-real uçuşu sınandı:

| Aile (`artifacts/w11_probe/<aile>`) | Nesil | Süre | Sonuç (2 senaryo) | Skor / G | Hata |
|---|---|---|---|---|---|
| conventional (v2) | gen_000 | 20,8 s | `m43-000000` failure [crash] max_g 5,90; `m43-000001` partial [no_touchdown_float] max_g 1,54 | skor 0,0000; p99 5,898; robust 3,720 | 0 |
| flying_wing | gen_000 | 45,1 s | `m43-000000` partial [no_touchdown_float] max_g 1,90; `m43-000001` partial [no_touchdown_float] max_g 1,51 | skor 0,1613; p99 1,896; robust 1,704 | 0 |

**Dürüst yorum:** üretilmiş XML varyantı ekran kapısından geçip gerçek twin-real görev hattında **0 altyapı hatasıyla** uçuyor (boru hattı + JSBSim modeli + FCS kanalları çalışıyor); ancak **2/2 ve 0/2 tam başarı yok** — beklenen: (1) üretilen XML stok F100 itkisiyle uçar (motor ölçeklemesi W11'de yok — W12 D1 A3 düzeltiyor), (2) otopilot eski F-16 tabanına göre ayarlı, yeni gövdeye uyarlanmıyor (W12 D2 A2 sentezi), (3) iniş/flare hattı bu gövdeler için ayarsız. Bu, W12 düzeltme planının S1/S6 maddeleriyle birebir tutarlıdır; W11'in iddiası "füzyon hattı çalışır + ekran/XML/fizik doğrulanmıştır", "aileler tam görev iner" değildir.

---

## 5. Ertelenenler / bilinen sınırlar (dürüst)

| Konu | Durum |
|---|---|
| Üretilmiş XML'de motor itki ölçeklemesi (`engine.max_thrust_n`/`count` → motor dosyası) | W11'de **yok** (stok F100-PW-229 kopyası); W12 D1 A3 düzeltir |
| Çok motorlu uçuşta per-engine gaz (`fcs/throttle-cmd-norm[i]`) | W12 D1 A1 |
| Uçan kanat / V-kuyruk / canard / ikincil ailelerin gerçek kapalı döngü uçuşu | W11'de ekran + XML + JSBSim açık döngü; kapalı döngü W12 D3 sonrası (yalnız konvansiyonel aile D3'te uçar) |
| `mass_balance.items` çift sayım semantiği | MASS notu: items yalnız motor/payload için; v1.2 örneğindeki `wing_structure/avionics/engine` item'ları uyarı üretir (örnek test verisi) |
| AeroBuildup mutlak doğruluğu | Yarı ampirik; stok JSBSim tablolarından kat kat farklı olabilir; ekran tutarlılık kapısıdır, mutlak doğruluk iddiası değil |
| VLM kamber kaybı | Kamberli uçan kanatta rel_diff −%21 (belgeli; yalnız çapraz kontrol) |
| `screening` mod formülleri | Doğrusallaştırılmış yaklaşık (SP/phugoid/holland roll/spiral); tam doğrusallaştırma W12 A1 `runner_jsbsim/linear.py` işi |
| Dinamik morfing, TVC uçuşu, BWB/tandem/kutu kanat uçuş doğrulaması, Tier-2 | W12+ kapsamı |

---

## 6. Değişen/eklenen dosyalar

- **Şema/sözleşme:** `contracts/schemas/aircraft_def.schema.json` (1.2.0), `contracts/versions.json`, `contracts/README.md`.
- **Kaynak (yeni):** `airframe/aero_model.py`, `airframe/kulfan.py`, `airframe/mass_budget.py`, `airframe/fcs_mixer.py`, `airframe/aircraft_xml.py`, `airframe/screening.py`, `airframe/families.py`.
- **Kaynak (değişen):** `airframe/definition.py`, `airframe/limit_box.py`, `airframe/xml_export.py` (yalnız `export_jsbsim_xml` + `verify_variant` generated dalı), `airframe/morphology.py` (v2 öneri döngüsü + topology dalı), `runner_jsbsim/flight.py` (generated varyant yolu + `variant_cache_key(export_kind=)`), `orchestrator/run0.py` (screen kapısı + `screened_out` + v2 morf döngüsü), `orchestrator/multigen.py` (`layout`, `screened_out` → held), `orchestrator/cli.py` (`--layout`), `orchestrator/state.py` (`GEN_SCREENED`).
- **Testler (yeni):** `tests/test_schema_aircraft_v120.py`, `tests/test_w11_aero_model.py`, `tests/test_w11_mass_budget.py`, `tests/test_w11_fcs_mixer.py`, `tests/test_w11_aircraft_xml.py`, `tests/test_w11_screening.py`, `tests/test_w11_families.py`, `tests/test_w11_integration.py`, `tests/data/aircraft_def_v120_sample.json`.
- **Testler (güncellenen):** `tests/test_schema_aircraft_v110.py` (3 pin), `tests/test_contract_compat.py`.
- **Doküman:** `docs/w11_plan.md`, `docs/w11_implementation_report.md` (bu dosya), `README.md`, `CHANGELOG.md`, `plan.md` §22.
- **Sürüm:** 0.18.0 → **0.19.0**; tag `v0.19.0`.
