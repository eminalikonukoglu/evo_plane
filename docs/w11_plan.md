# W11 — Fütüristik Formlar İçin Fizik: Genom v2, Tam Uçak Aero, Gerçek JSBSim XML, Kütle Bütçesi, `screen_definition`, İlk Aileler

Tarih: 2026-12-23 · Taban: `v0.18.0` (`0b1a8dd`, 1171 test) · Kaynak: `docs/w10_full_analysis.md` §5.3 madde 1–6 (madde 7 = W12) · Yöntem: ayrık dosya sahipliğiyle paralel ajanlar + koordinatör entegrasyonu (`git add/commit` ajanlar yapmaz).

> **Uygulama durumu (2026-12-23, v0.19.0):** Dalga 1 (CONTRACTS, AERO, MASS, XML) + dalga 2 (SCREEN, FAMILIES, EVOL) tamamlandı ve `v0.19.0` ile kapatıldı; ayrıntı, ölçümler, dürüst sınırlar ve ertelenenler: [`docs/w11_implementation_report.md`](w11_implementation_report.md) ve `plan.md` §22. W12 (düzeltme planı) `docs/w12_duzeltme_plani_5_ajan.md` ile bu commit'ten başlar.

**Amaç:** F-16 sınıfı konvansiyonel tek şablonun dışına çıkabilen (uçan kanat/elevon, V-kuyruk/ruddervator, canard, tandem, BWB…) tanımların (a) şemada/`definition.py`'de yaşaması, (b) AeroSandbox 4.2.10 ile tam uçak aerodinamiğinin çıkarılması, (c) stok şablondan bağımsız gerçek JSBSim XML üretimi + FCS mixer, (d) kütle/atalet bütçesi, (e) uçurmadan hızlı doğrulama kapısı `screen_definition`, (f) ilk aile presetleri ve (g) bunların evrim/CLI/uçuş hattına bağlanması.

**Kapsam dışı (W12):** çok motorlu uçuş + per-engine gaz (`fcs/throttle-cmd-norm[i]`), TVC'nin uçuşta kullanımı (mixer'da tanımlı), dinamik morfing (uçuşta şekil değişimi; W11'de `morphing` yalnız genom alanı), BWB/tandem/kutu kanadın uçuşla doğrulanması, Tier-2 (PX4 SITL), 500 epokluk koşu.

---

## 1. Sözleşme: `aircraft_def` v1.2.0 (genom v2) — additive

Mevcut v1.1.0 blokları geriye uyumlu genişletilir; **yeni kök bloklar opsiyoneldir**, v1.0/v1.1 örnekleri ve `contracts/examples/*` DONMUŞ kalır. `x-version: "1.2.0"`.

### 1.1 Yeni kök bloklar

| Blok | Zorunlu | Alanlar |
|---|---|---|
| `topology` | `layout` | `layout`: enum `conventional, flying_wing, canard, tandem, v_tail, bwb, boxwing, lifting_body` |
| `control_surfaces` | — (dizi) | Aşağıya bkz. |
| `morphing` | — | `enabled` bool, `axis` enum `twist, camber, sweep, span, dihedral`, `range_deg` 0–45, `mode` enum `static, quasi_static` (hepsi opsiyonel) |
| `mass_balance` | — | `cg_fraction` 0–1, `ixx_slug_ft2`/`iyy_slug_ft2`/`izz_slug_ft2` >0, `ixz_slug_ft2` sayı, `items`[{`name` str, `mass_kg` ≥0, `x_m`, `y_m`, `z_m` sayı}], `wing_kg_m2` >0, `fixed_systems_kg` ≥0 |

`control_surfaces[]` öğesi (`additionalProperties: false`):
`name` (str, zorunlu), `kind` enum `elevator, aileron, rudder, elevon, ruddervator, canard, flaperon, speedbrake, flap, tvc` (zorunlu), `surface` enum `wing, htail, vtail, canard, engine` (zorunlu), `side` enum `both, left, right, center` (varsayılan `both`), `span_frac` [2 sayı, 0–1, varsayılan [0.55, 1.0]], `chord_frac` [2 sayı, 0–1, varsayılan [0.70, 1.0]], `deflection_max_deg` 1–45 (varsayılan 20), `mix` {`elevator`?, `aileron`?, `rudder`? her biri −2…2} (`additionalProperties: false`).

### 1.2 Genişletilen v1.1 blokları

- **`planform`**: `stations[].airfoil` artık `string` **veya** nesne: `{"kind": "naca4", "m": 0–0.09, "p": 0.2–0.6, "t": 0.05–0.2}` ya da `{"kind": "kulfan", "upper": [8 sayı], "lower": [8 sayı], "trailing_edge_thickness": 0–0.03, "name"?: str}` (`kind` zorunlu). Yeni opsiyonel `winglet`: `{height_m 0–3, cant_deg 0–90, toe_deg −15…15, sweep_deg −10…60}` (hepsi opsiyonel, `additionalProperties: false`).
- **`tails`**: mevcut alanlara ek `arm_m` ≥0, `sweep_deg`, `dihedral_deg`, `taper` 0.1–1.0, `thickness_ratio` 0.03–0.18, `fin_cant_deg` 0–45.
- **`fuselage`**: `sections` (minItems 2, maxItems 16): `{x_frac 0–1, width_m >0, height_m >0, z_offset_m?}`.
- **`propulsion`**: `units[].vector_deg` ([pitch_deg, yaw_deg], 2 sayı) ve `units[].name` (str) opsiyonel.

**Koordinat kuralı (genom v2):** gövde ekseni — **x ileri, y sağa, z yukarı**; `planform.stations[].le_x_m` kanat kök hücum kenarına göre (x=0 kök LE; geriye süpürme → uçta negatif `le_x_m`), `y_frac` 0 kök → 1 uç (yarı açıklık), `z_m` yukarı pozitif (dihedral). `fuselage.sections[].x_frac` burundan kuyruğa 0→1. AeroSandbox x-ekseni **geriye** pozitiftir (`asb_x = −x_ileri`); dönüşüm ilgili modülde tek yerde yapılır. `tails.arm_m` CG'den kuyruk AÇ'ına pozitif mesafe (kuyruk arkada).

`airframe/limit_box.py`: `tail_volume_ratio` alt sınırı 0.5 → **0.0** (tailless tanımlar `validate_limits`'i ihlal etmez); diğer kutular değişmez.

`airframe/definition.py`: `AircraftDefinition` alanlarına `topology`, `control_surfaces`, `morphing`, `mass_balance` eklenir (sırasıyla dict, list, dict, dict | None), `_OPTIONAL_BLOCKS` genişler, `to_dict`/`from_dict` kayıpsız tur (yokken çıktı bayt-eşit), tip doğrulaması (`ValueError`).

---

## 2. Modül sözleşmeleri (ajanlar bunlara göre yazar)

### 2.1 `airframe/aero_model.py` — W11-AERO

```python
def estimate_aircraft_aero(
    definition: AircraftDefinition | dict[str, Any], *,
    alpha_deg: Sequence[float] | None = None,   # None → varsayılan ızgara (ör. −8…18, 14 nokta)
    beta_deg: Sequence[float] | None = None,    # varsayılan −10…10 (7 nokta) yanal tablolar için
    delta_deg: Sequence[float] | None = None,   # varsayılan −20…20 (9 nokta) kontrol tabloları
    altitude_m: float = 3000.0, mach: float | None = None,
    with_grid: bool = True, with_stability: bool = True,
) -> dict[str, Any]
```

Dönüş (anahtarlar sabit; ek anahtar serbest):

```
{
 "ok": True, "aircraft_id": str, "layout": str,
 "timing_s": {"geometry": s, "buildup": s, "grid": s, "total": s},
 "reference": {"area_m2": S, "span_m": b, "mac_m": c, "aspect_ratio": AR,
               "root_chord_m": cr, "tip_chord_m": ct, "cg_x_m": x_cg_asb,
               "aero_origin_x_m": x_asb_orijin},
 "geometry_summary": {...} (serializable: wing/tails/fuselage/control_surfaces),
 "stability": {"CLa", "CDa", "Cma", "CYb", "Clb", "Cnb", "Clp", "Cmq", "Cnr", "Cyp", "Cnp", "Cyr",
               "CL0", "CD0", "Cm0", "x_np_m", "x_cg_m", "static_margin", "alpha_trim_deg",
               "CL_trim", "LD_trim", "CL_approach", "CL_max_ll", "alpha_stall_ll_deg", ...},
 "control": {"elevator": {"dCL_ddelta_deg", "dCm_ddelta_deg", "dCD_ddelta_deg", "delta_max_deg"},
             "aileron":  {"dCl_ddelta_deg", "dCn_ddelta_deg", "dCY_ddelta_deg", "delta_max_deg"},
             "rudder":   {"dCn_ddelta_deg", "dCY_ddelta_deg", "dCl_ddelta_deg", "delta_max_deg"}},
 "grid": {"alpha_deg": [...], "beta_deg": [...], "delta_deg": [...],
          "CL_alpha": [...], "CD_alpha": [...], "Cm_alpha": [...],
          "elevator": {"CL": [[na][nd]], "Cm": [[na][nd]], "CD": [[na][nd]]},   # [alpha][delta]
          "lateral": {"Cl_beta": [...], "Cn_beta": [...], "CY_beta": [...]}},
 "vlm_crosscheck": {"CL_buildup": .., "CL_vlm": .., "rel_diff": ..},
 "warnings": [str, ...]
}
```

- Türevler **derece başına / radyan başına tutarlı** etiketlenir (`_deg` soneki derece girdi başına).
- Motor: AeroSandbox 4.2.10 `AeroBuildup` + `run_with_stability_derivatives` (gövde `Fuselage`/`FuselageXSec`, kanat `Wing`/`WingXSec` çok istasyon, kuyruk/canard, `ControlSurface`), `KulfanAirfoil` (CST 8+8) desteği, `LiftingLine` ile CLmax/stall (hızlı; `NonlinearLiftingLine` kullanılmaz), `VortexLatticeMethod` ile kanat çapraz kontrolü. `lru_cache` ile süreç-içi önbellek (aynı geometri tekrarında hızlı).
- **Konvansiyonel olmayan hatırlatma:** AeroBuildup tam uçak türevleri stok JSBSim tablolarından 4–15× farklı çıkabilir (analiz A5) — bu modül mutlak doğruluk değil, geometri-duyarlı türev seti üretir; XML üreticisi bunları `screen_definition` ve JSBSim uçuşu için kullanır.
- Fallback: `planform.stations` yoksa mevcut `geometry` + `morph_genes` (taper/twist/kamber/kalınlık) ile 2+ istasyonlu kanat üretilir; `fuselage` yoksa `geometry.wingspan_m`'den makul gövde (mevcut `morphology` oranları); `tails` yoksa `geometry.tail_volume_ratio`'dan konvansiyonel kuyruk. `topology.layout == "tailless"/"flying_wing"` iken kuyruk yok sayılır.

### 2.2 `airframe/mass_budget.py` — W11-MASS

```python
def estimate_mass_budget(definition: AircraftDefinition | dict[str, Any], *,
                         payload_kg: float = 0.0) -> dict[str, Any]
```
Dönüş: `{"ok", "empty_kg", "mtow_kg", "cg_fraction", "cg_x_m", "mac_m", "inertia": {"ixx","iyy","izz","ixz"} (kg·m²), "inertia_slug_ft2": {...}, "components": [{"name","mass_kg","x_m","y_m","z_m"}], "wetted_area_m2", "wing_kg_m2", "method", "warnings"}`.
- Bileşen kütleleri: kanat (kg/m²; AR + kalınlık fonksiyonu), gövde (ıslak alan / `Fuselage` veya `fuselage` bölümleri), kuyruk/canard, motor (`engine.count` × motor kütlesi; itki/sınıf), sabit sistemler (aviyonik+donanım; `mass_balance.fixed_systems_kg` ya da `mass_balance.items` varsa onlar), payload/margin. `mass_balance.wing_kg_m2` verilmişse o kullanılır.
- AeroSandbox `MassProperties` (`mass_properties_wing`, `mass_properties_fuselage` vb. — API'yi venv'de doğrula) + paralel eksen teoremi; mümkün değilse açık mühendislik formülü ve `method` alanında hangisi olduğu yazılır. Deterministik.
- `def mass_balance_block(definition, *, payload_kg: float = 0.0) -> dict`: tanıma/XML'e yazılacak `mass_balance` bloğu (`cg_fraction`, `ixx_slug_ft2` … `ixz_slug_ft2`).
- Tutarlılık: `empty_kg` hesaplanır; `definition.mass.empty_kg`/`mtow_kg` ile karşılaştırılıp `warnings`'e fark yazılır (hata değil).

### 2.3 `airframe/fcs_mixer.py` — W11-XML

```python
def mixer_kind_for_layout(layout: str | None, control_surfaces: Sequence[dict] | None = None) -> str
def layout_mixer(definition: AircraftDefinition | dict[str, Any]) -> dict[str, Any]
def mixed_deflections(mixer: dict[str, Any], *, elevator_deg: float = 0.0,
                      aileron_deg: float = 0.0, rudder_deg: float = 0.0) -> dict[str, float]
```
- `layout_mixer` dönüşü: `{"mixer": "conventional"|"tailless_elevon"|"canard_elevon"|"ruddervator"|"tvc"|"custom", "channels": {"elevator": {"max_deg", "surfaces": [{"name", "kind", "side", "sign", "delta_max_deg"}]}, "aileron": {...}, "rudder": {...}}, "physical": [...], "notes": [...]}`.
- Beş mixer türü: `conventional` (elevator/aileron/rudder ayrı yüzeyler), `tailless_elevon` (sağ/sol elevon: elevator = ikisi aynı yön, aileron = zıt), `canard_elevon` (kanat elevonu + canard; elevator canard+kanat paylaşımlı), `ruddervator` (V-kuyruk iki yüzey: elevator = ikisi aynı, rudder = zıt), `tvc` (itki vektörü kanalları; W11'de yalnız mixer tanımı + doğrusal karışım, uçuş W12).
- `mixed_deflections` her fiziksel yüzeyin derece cinsinden sapmasını döndürür (doygunluk `delta_max_deg` ile kırpılır, `sum` ağırlıklar `mix` sözlüğünden ya da tür varsayılanından).
- `control_surfaces` bloğu yoksa `topology.layout`'a göre varsayılan yüzey seti türetilir (ör. `flying_wing` → 2 elevon; `v_tail` → 2 ruddervator; `canard` → canard + aileron + rudder; `conventional` → elevator/aileron/rudder).

### 2.4 `airframe/aircraft_xml.py` — W11-XML

```python
def export_jsbsim_aircraft(
    definition: AircraftDefinition | dict[str, Any], out_dir: str | Path, *,
    reset_name: str = "gen_variant", aero: dict[str, Any] | None = None,
    mass: dict[str, Any] | None = None, payload_kg: float = 0.0,
    payload_station_m: float = 0.0,
) -> dict[str, Any]
```
- **Tam `fdm_config`** yazar: `<fileheader>`, `<metrics>` (wingarea/wingspan/chord/htailarea/htailarm/vtailarea/vtailarm + AERORP/EYEPOINT/VRP), `<mass_balance>` (ixx/iyy/izz/ixz slug·ft², emptywt lbs = `empty_kg` − payload, CG, pointmass'ler; `mass`/`mass_balance` bloğu ya da `estimate_mass_budget`), `<ground_reactions>` (3 BOGEY: burun + 2 ana teker; `gear_height_m` ve CG'den türetilmiş konum; `max_steer`, brake_group; + birkaç STRUCTURE kontağı), `<propulsion>` (stok `F100-PW-229` motor dosyası **kopyalanır**; `engine.count` adet `<engine>/<thruster>`; 4 yakıt tankı — `flight.py` tank[0..3] yazar; kapasiteler toplam yakıt bandına uygun), `<flight_control name="…">` (sade doğrudan kanallar: `fcs/elevator-cmd-norm` → `aerosurface_scale` → `fcs/elevator-pos-rad`, aileron, rudder, `fcs/speedbrake-cmd-norm` → `fcs/speedbrake-pos-rad`, `gear/gear-cmd-norm` → `gear/gear-pos-norm`, `fcs/steer-cmd-norm`, `fcs/brake-cmd`; kanal sınırları mixer `max_deg`'den radyana), `<aerodynamics>` (eksenler: LIFT, DRAG, SIDE, ROLL, PITCH, YAW; fonksiyonlar `aero/qbar-psf * metrics/Sw-sqft * …`; **α×δe** `CL`, `Cm`, `CD` tabloları; `β` yanal tabloları (`Clb`, `Cnb`, `CYb`); `p/q/r` sönümleme türevleri sabit çarpan (α eksenli 2B tablo ya da sabit); `Clda`, `Cndr`, `CYda`, `CYdr`, `Cldr`, `Cnda` kontrol türevleri; `CDsb`/`CLsb`/`Cmsb`; `aero/alpha-rad`, `aero/beta-rad`, `aero/bi2vel`, `aero/ci2vel`, `velocities/p-aero-rad_sec`, `q-aero-rad_sec`, `r-aero-rad_sec`, `fcs/*-pos-rad`, `gear/gear-pos-norm` adları stokla aynı; α ızgarası rad).
- `reset_name` için `reset_<reset_name>.xml` yazar (stok `reset00` emsali: ubody/vbody/wbody 0, lat 47, lon 122, psi 180, alt 5.5 ft — `_build_reset_text` yaklaşımı; payload gerekirse `<property>` satırı).
- Motor/thruster dosyaları out_dir içine kopyalanır (`_copy_dependencies` vb. `xml_export` yardımcıları kullanılabilir); dönüş raporu `prepare_aircraft_variant`'ın beklediği alanları taşır: `aircraft_id`, `model`, `out_dir`, `paths: {"aircraft", "reset"}`, `reset_ic`, `source: {"path", "sha256"}`, `sha256`, `mass_balance` bilgi bloğu, `aero_model` özeti (türevler + mixer), `mixer`, `kind: "generated"`, `notes`, `verification` / `verify_variant(report)` uyumu.
- `airframe/xml_export.py::export_jsbsim_xml(definition, out_path)` gerçek implementasyona delege eder (stub kaldırılır); `verify_variant(report)` `kind == "generated"` raporları doğrular (XSD/parse + metrics/mass/aero kanıtı).
- **JSBSim kanıtı zorunlu:** üretilen model `jsbsim.FGFDMExec` ile yüklenir, `run_ic()` sonrası `inertia/weight-lbs` beklenen kütleyle uyuşur, 3–5 s açık döngü (gaz 0.6, elevator trimi) NaN'siz uçar ve `aero/clsq`–`aero/qbar-psf` oranı `CL` tablosuyla makul uyuşur (birim testte `@pytest.mark.sim`).

### 2.5 `airframe/screening.py` — W11-SCREEN

```python
def screen_definition(definition: AircraftDefinition | dict[str, Any], *,
                      box: LimitBox | None = None) -> dict[str, Any]
```
Dönüş: `{"ok": bool, "reasons": [str], "checks": {"schema", "limits", "mass", "aero", "stability", "control", "modes"}, "metrics": {...}, "timing_s": float, "summary": str}`.
- Sıra: (1) şema/tip (`AircraftDefinition.from_dict` + blok doğrulama), (2) `validate_limits` (v1.2 kuralı: `topology.layout` tailless ise `tail_volume_ratio==0` uyumlu; kutu denetimi), (3) kütle: `empty ≤ mtow`, kanat yüklemesi 80–650 kg/m², itki/ağırlık (MTOW, toplam itki `count·max_thrust_n`) ≥ 0.18, (4) aero: `estimate_aircraft_aero(..., with_grid=False)` → trim çözümü (α, δe: `Cm(α,δe)=0`, `CL(α,δe)=CL_gerekli`; |δe_trim| ≤ 0.85·δe_max), `CL_yaklaşma` (Vref: analizdeki yaklaşma sınıfı ~1.3 Vs ya da sabit 140 kt sınıfı — sabitleri modülde belgele), `L/D ≥ 5`, `static_margin ∈ [0.02, 0.40]` (uçan kanat alt sınırı dahil), (5) kontrol otoritesi: `|dCm_dδe|·δe_max ≥ 0.05`, tahmini roll hızı (Cl_δa·δa_max / Clp'den) ≥ 25 °/s, `|dCn_dδr|·δr_max ≥ 0.015`, (6) doğrusallaştırılmış modlar: kısa periyot (ωn ≥ 0.3 rad/s, ζ ≥ 0.05), phugoid (ζ ≥ −0.05), holland roll (ζ ≥ 0), spiral (en az biri kararlı: spiral T2 ≤ 200 s veya holland roll kararlı — gevşek ama belgeli), (7) sonuç: her ret gerekçesi `reasons`'a Türkçe kod+değer (`"static_margin:-0.02<0.02"` gibi).
- Deterministik; hedef süre **≤ 0.5 s/aday** (ağır AeroBuildup çağrısı `with_grid=False` ile ~0.2–0.3 s). `metrics` alanları: `static_margin, alpha_trim_deg, delta_e_trim_deg, cl_approach, ld_trim, cl_max, roll_rate_dps, yaw_authority, empty_kg, wing_loading_kg_m2, thrust_to_weight, modes{...}`.

### 2.6 `airframe/families.py` — W11-FAMILIES

```python
FAMILIES: dict[str, dict[str, Any]]            # layout adı → aircraft_def sözlüğü (v1.2 tam bloklu)
def family_definition(layout: str, *, generation: int = 0, aircraft_id: str | None = None) -> dict[str, Any]
def list_families() -> list[dict[str, Any]]    # [{"layout", "description", "mixer", "ok_screen"?}]
def next_family(layout: str) -> str
```
- En az: `conventional` (v1.1 örnekten türetilmiş v2 bloklu; legacy ile ekran karşılaştırması), `flying_wing` (elevon; analizdeki tarif: sweep ~40°, taper ~0.6, twist −3°, camber 0.02, cg 0.25, SM pozitif), `v_tail` (ruddervator), `canard` (canard elevator + aileron/rudder). İkincil (screen hedefli, uçuşu garanti edilmez): `tandem`, `bwb`, `boxwing` mümkünse `lifting_body`. Her preset: `topology`, `geometry` (tutarlı span/area/sweep/tail_volume_ratio/gear_height/cg_fraction/control_surface_scale), `planform` (3–6 istasyon: y_frac/chord_m/le_x_m/z_m/twist_deg/airfoil), `tails`, `fuselage`, `control_surfaces`, `propulsion` (`units[0].vector_deg` [0,0]), `mass` (boş/MTOW makul), `engine`.
- Kulfan: en az bir ailede (ör. `flying_wing`) `{"kind": "kulfan", ...}` profili ya da `airframe/kulfan.py` (AERO sahibi) ile üretilmiş CST katsayıları; `familes` Kulfan profilini kullanır.
- `family_definition` derin kopya + `aircraft_id`/`generation` günceller; `next_family` deterministik döngü: conventional → flying_wing → v_tail → canard → (tandem → bwb → boxwing varsa) → conventional.

---

## 3. Entegrasyon (W11-EVOL + koordinatör)

1. **Varyant seçici (`runner_jsbsim/flight.py::prepare_aircraft_variant`):** `definition.topology is not None` → **yeni yol**: `estimate_aircraft_aero` (+ `mass_balance` yoksa `mass_balance_block`) → `aircraft_xml.export_jsbsim_aircraft` → `verify_variant` → manifest (`kind: "generated"`, `genome_version: 2`). `topology` yoksa eski `export_f16_variant` yolu **bayt-eşit** kalır. `variant_cache_key` yeni yolda `export_kind="generated"` + modül sürümü içerir (eski anahtarlar çakışmasın). `_engine_patch_blocker`/`engine_patch` yalnız eski yolda. Manifest'te `engine_patch` yoktur (kod opsiyonel okumalı).
2. **Screen kapısı (`orchestrator/run0.py::run_generation`, yeni kwarg `screen: bool | None = None`):** `screen=True` (varsayılan `None` → `definition.topology is not None` ise etkin) → `runner.run` öncesi `screen_definition`; `run_dir/screening.json` yazılır; `not ok` ise uçuş yok: `run_generation` `summary` döndürür `{"screened_out": True, "screen_reasons": [...], "success_rate": 0.0, "partial_success_rate": 0.0, "crash_rate": 0.0, "max_g_p99": 0.0, "tailstrike_rate": 0.0, "max_g_peak": 0.0, "count": effective_count, "generation": generation, "run_dir": str(run_dir), ...}` ve `events.jsonl`'a `GEN_SCREENED` olayı; `orchestrator/multigen.py`: `screened_out` özeti → `decide` çağrılmadan **held**, `promotion.veto_reasons=["screen_reddi"]`, `promotion.screen_reasons=[...]`, paired/incumbent uçuşu yok, `errors` sayılmaz, `morph_attempt += 1`, rapor/olay `screened_out: true`. Legacy tanımlar (topology yok) etkilenmez (tüm eski testler yeşil kalır).
3. **CLI (`orchestrator/cli.py`):** `run-gens --layout <ad>` → `gen_000` (veya `--init-from` yoksa zincir başlangıcı) `family_definition(layout, generation=0)` taban tanımıyla koşar; rapor/olay `layout` alanı. Bilinmeyen layout → açık hata.
4. **Topoloji evrimi (`airframe/morphology.py` + `orchestrator/run0.py::_morph_leg`):** v2 tanımlarda (`topology` bloklu) morf öneri döngüsü `V2_MORPH_PROPOSAL_CYCLE = ("planform", "airfoil", "topology", "auto")`; `morph_step(definition, proposal="topology")` `next_family` ile aile değiştirir (`topology.layout` + tüm v2 bloklar preset'ten; `morph_genes` korunur; `report["family_switch"]`). Legacy tanımlarda (v2 bloksuz) mevcut `MORPH_PROPOSAL_CYCLE` ve davranış **birebir aynı**. `morph_proposal_for_round` v2 için ayrı fonksiyon (`morph_proposal_for_round_v2`) — run0 tanımın v2 olup olmadığına göre seçer.
5. **Gerçek uçuş doğrulaması (koordinatör + W11-EVOL):** her uçuş ailesi (`conventional` v2, `flying_wing`, `v_tail`, `canard`) için `artifacts/w11_probe/<layout>` altında kısa `run-gens --layout <ad> --n 1..2 --count 3..4 --seed 43 --max-minutes 10 --no-early-stop` ya da `run_flight` doğrudan; gerçek twin-real sonuçları (full/partial/failure, G, temas) raporlanır — başarısız aileler dürüstçe "henüz uçmuyor / tuning gerek" olarak işaretlenir.

---

## 4. Dosya sahipliği

| Ajan | Dosyalar (yazma hakkı) | Okuma |
|---|---|---|
| W11-CONTRACTS | `contracts/schemas/aircraft_def.schema.json`, `contracts/versions.json`, `contracts/README.md`, `airframe/definition.py`, `airframe/limit_box.py`, `tests/test_schema_aircraft_v120.py` (yeni), `tests/test_contract_compat.py`, `tests/data/aircraft_def_v120_sample.json` (yeni), `tests/test_limit_box.py`* | her yer |
| W11-AERO | `airframe/aero_model.py` (yeni), `airframe/kulfan.py` (yeni, isteğe bağlı), `tests/test_w11_aero_model.py` (yeni) | `airframe/*`, `tests/*` |
| W11-MASS | `airframe/mass_budget.py` (yeni), `tests/test_w11_mass_budget.py` (yeni) | `airframe/*` |
| W11-XML | `airframe/fcs_mixer.py` (yeni), `airframe/aircraft_xml.py` (yeni), `airframe/xml_export.py` (yalnız `export_jsbsim_xml` delegasyonu + `verify_variant` generated dalı), `tests/test_w11_fcs_mixer.py`, `tests/test_w11_aircraft_xml.py` (yeni) | `airframe/*`, `runner_jsbsim/flight.py` |
| W11-SCREEN | `airframe/screening.py` (yeni), `tests/test_w11_screening.py` (yeni) | `airframe/*` |
| W11-FAMILIES | `airframe/families.py` (yeni), `tests/test_w11_families.py` (yeni) | `airframe/*` |
| W11-EVOL | `runner_jsbsim/flight.py` (yalnız `prepare_aircraft_variant` + `variant_cache_key` generated dalı + yardımcılar), `orchestrator/run0.py`, `orchestrator/multigen.py`, `orchestrator/cli.py`, `airframe/morphology.py` (yalnız v2 morf önerisi/morph_step topology dalı), `tests/test_w11_integration.py` (yeni) + ilgili eski test pinleri | her yer |
| Koordinatör | Dokümanlar (`docs/w11_implementation_report.md`, README/CHANGELOG/plan §22), sürüm 0.19.0, entegrasyon düzeltmeleri, gerçek uçuş probları, commit/tag/push | her yer |

\* `tests/test_limit_box.py` yoksa dokunulmaz; `tail_volume_ratio` (0.5,1.2) pinleyen test varsa CONTRACTS günceller.

**Genel kurallar:** `git add/commit` YOK; `contracts/examples/*` DONMUZ; ruff line-length 100; testler `pytest -q -o addopts=""`; ağır sim testleri `@pytest.mark.sim`; rastgelelik tohumlu/deterministik; Türkçe docstring ve hata mesajları; iş bitince kısa rapor (dosyalar, test sayıları, ölçümler, bilinen sınırlar).

---

## 5. Hedefler / kabul ölçütleri

- `aircraft_def` v1.2.0 şeması: v1.0/v1.1 örnek ve testleri geçerli; v1.2 örnek (uçan kanat ya da canard) şema doğrulamalı.
- `estimate_aircraft_aero`: konvansiyonel örnek + `flying_wing` preset için makul türevler (CLa > 0, Cma < 0, Clp < 0, Cnb > 0, Cn_r < 0); `flying_wing` için statik marj > 0; tam çağrı ≤ ~0,5 s (önbellekli tekrar ≤ 0,05 s); AeroSandbox çağrıları gerçek (mock değil).
- `export_jsbsim_aircraft`: en az `conventional`, `flying_wing`, `v_tail`, `canard` için JSBSim yükleme + `run_ic` + 5 s açık döngü NaN'siz; `inertia/weight-lbs` beklenen kütleyle ±%0,1; üretilen XML deterministik (iki çağrı bayt-eşit).
- `screen_definition`: iyi tanım `ok=True`, bozuk varyantlar (SM negatif, aşırı CG, küçük kontrol yüzeyi, kutu ihlali, kütle/itki yetersiz) ilgili gerekçe koduyla `ok=False`; süre ≤ 0,5 s.
- `families`: en az 4 birincil aile (`conventional`, `flying_wing`, `v_tail`, `canard`) şema + screen geçer.
- Entegrasyon: `run-gens --layout flying_wing --n 1 --count 2` gerçek koşuda 0 istisna (uçuş sonucu full/partial/failure dürüstçe raporlanır); `screened_out` aday uçuşsuz held; eski 1171 test yeşil.
- Tam paket yeşil, `ruff check .` temiz, sürüm 0.19.0, tag `v0.19.0`.
