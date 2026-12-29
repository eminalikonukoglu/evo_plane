# airframe — A2 (Gövde / AeroSandbox)

plan.md §14.1 A2 satırı: jet modelinin yeniden-parametreleştirilmesi,
gradyan-tabanlı optimizasyon ve XML + mesh üretimi.

## Rol

| Bileşen | Durum | Açıklama |
|---|---|---|
| `definition.py` | ✅ gerçek | `aircraft_def.schema.json` v1.0.0 ile birebir `AircraftDefinition` (+ `Geometry` / `Mass` / `Engine`); `example()`, `to_dict()` (None alanları dışlar), `from_dict()` (eksik alan → Türkçe KeyError), şema-sözlük erişimi `d["mass"]["empty_kg"]`, `validate_limits()`. **B5:** opsiyonel `morph_genes: dict[str, float] | None = None` — `MorphGenes` sınırlarıyla doğrulanır, `None` iken `to_dict` çıktısı bayt-bayt eskisiyle aynıdır; doluysa `"morph_genes"` kanonik 5-gen sözlüğü olarak yazılır (şema `additionalProperties` kısıtsız olduğu için geçer). |
| `morphology.py` | ✅ gerçek | **W5 3B morfoloji + B5 geri besleme:** NACA 4-haneli yerleşim/ağ/VLM/NeuralFoil, W5 optimizasyon turları (`evolve_morphology_series`). **B5 ekleri:** `MORPH_GENE_KEYS`/`genes_to_plain`, önbellekli `airfoil_polar_summary` (NeuralFoil CL0/CD0/CLmax), `wing_planform_metrics` (yalın kanat VLM: CLα, α0, k, CDi), `morph_aero_effects` (taban `BASE_GENES`'e göre deltalar) ve deterministik `morph_step(definition, budget=6)` (nesil başına küçük morfoloji adımı + rapor). |
| `conversion.py` | ✅ gerçek | F-16 → F-16U insansızlaştırma hattı (plan.md §2 karar 29, §5 Gen 1): `ConversionSpec`, `validate_spec`, `convert` (kütle + CG station moment dengesi, MAC kesri), `compare`, gömülü Gen 0 F-16 referansı (`F16_GEN0_SOURCE`). |
| `limit_box.py` | ✅ gerçek | Sabit geometri limit kutusu (plan.md §2 karar 15) + `clamp()` (düz/iç içe sözlük, girdiyi değiştirmez). |
| `designer.py` | ✅/ stub | **AeroSandbox köprüsü gerçek (Faz 3 temeli):** `analyze_wing()` — sözleşme geometrisi → yalın kanat → **gerçek VLM** (`AeroBuildup`), 2°/6° iki AoA noktasından CL_α/CL0/CD0/indüklenmiş direnç (JSON-dönüştürülebilir); `sensitivity_check()` — kanat alanı ±%2 **evrim adım boyu** iki ucunun VLM karşılaştırması + deltalar; süre ölçümü (import/VLM) solver bloğunda. `apply_limit_box()` gerçek; `AirframeDesigner.optimize()` RCA-ağırlıklı çok-amaçlı genişleme stub'ı (NotImplementedError; tek-amaçlı çekirdek `optimizer.py`'de gerçektir). |
| `optimizer.py` | ✅ gerçek | **Faz 3 gradyan kanat optimizasyonu (plan.md §7 adım 1):** `objective()`/`objective_report()` — seyir verimliliği hedefi `J = CDi(CL_cruise) + ε·CD0` (k/CD0 gerçek VLM polar fit'inden, CL_cruise seviye uçuş koşulundan W=MTOW); `optimize_wing()` — **VLM-in-the-loop projeksiyonlu gradyan** döngüsü (ileri-fark gradyan, casadi `opti` adım alt-problemi: kutu sınırları + CL_α doğrusallaştırılmış bant, Armijo line search, ceza adaptasyonu; her aday gerçek `analyze_wing`); `OptimizeResult` (en iyi tanım + J eğrisi + iyileşme % + süre) ve `apply_optimized()` (evolve.apply_actions yolu DEĞİL — direkt tanım kopyası + kutu onayı + clamp raporu). **`impose_structural=True` (Faz 3 devamı):** kütle-geribeslemeli `MTOW_est(S)` (kanat kütle kesri ~%13, Raymer kanat-grup bandı; alan çapası donmuş Gen 0 sözleşmesi) + karar 16 (G ≤ 3.0) max-G kuadratik cezası — optimum kutu üst köşeden iç bölgeye çekilir; `False` (varsayılan) yalın davranışı birebir sürer. |
| `codesign.py` | ✅ gerçek | **İki noktalı birlikte tasarım (AeroBuildup + `asb.Opti`/IPOPT):** seyir 22 000 ft / 450 kt TAS + yaklaşma 1500 ft noktalarında trim, hedef `fuel_per_nm = TSFC·D·1852/V`; kütle bütçesi tanıma yazılır. **W12.7:** `camber` Opti değişkeni DEĞİL (hedef (gen) değerinde sabit; `_OPT_SHAPE_VARS` 7); güven bölgesi yarıya indi — `_TRUST_REL` b/S ±%1 (`wingspan_m`, `wing_area_m2` 0.01), `_TRUST_ABS` taper 0.015, `tip_twist_deg` 0.25, `sweep_deg` 0.5, `tail_volume_ratio` 0.025, `cg_fraction` 0.005, `thickness` 0.0025. Etki: P0 gövdesi 17/20 → **20/20 güvenli**, yakıt 3,8813 kg/nm (−%0,66 vs taban 3,9071); ayrıntı `docs/w12_7_duzeltme_raporu.md`. |
| `xml_export.py` | ✅ gerçek | **Faz 1 parametrik üretici (scan §5 madde 2):** `locate_f16_xml()` (kurulu jsbsim paketinden gerçek f16.xml) + `export_f16_variant()` (gerçek üretim: metrics/mass_balance/ground_reactions-gear patch, self-contained dizin, reset00 türevi reset, sha256 manifest, deterministik baytlar) + `verify_variant()` (well-formed + imza + patch kanıtı). `jsbsim_model_name()`, `mass_balance_xml()` ve `reset_payload_xml()` şablonları gerçek; `export_jsbsim_xml()` (sıfırdan üretim) hâlâ Faz 1 stub'ı. **`aero_scaling=True` (Faz 3 devamı):** stok f16 aero tablolarının VLM ölçümleriyle geometrik ölçeklenmesi — LIFT α-eksenli tabloların α düğümleri `CLα_new/CLα_stock` oranının tersiyle yeniden örneklenir, polar tablo `CDDh`'ye ΔCD0 ofseti + Δk·CL² düzeltmesi yazılır; oranlar manifest `aero_scaling` bloğuna yazılır; `False` (varsayılan) tablolara dokunmaz. **B5:** `definition.morph_genes` doluysa NeuralFoil (kamber/kalınlık → ΔCD0/ΔCL0/ΔCLmax) + VLM (taper/burulma → CLα oranı, Δα0, Δk) deltaları eklenir; α düğümleri `×mult + Δα0` kaydırılır; manifest `aero_scaling.morph_genes` (üst düzey kopya `report["morph_genes"]`); `morph_genes=None` iken davranış bayt-bayt aynıdır. |
| `evolve.py` | ✅ gerçek | **Faz 2 aksiyon katmanı (RCA→aksiyon→gövde→XML zincirinin gövde tarafı):** `ACTION_TARGET_MAP` (A7 16 hedefin tam kapsam kaydı) + `apply_actions()` (ağırlıkla ölçekli küçük göreli adım, sabit limit kutusu kırpması `clamped`'e raporlu, sahiplik dışı aksiyon `skipped`'e gerekçeyle) + `ApplyResult` (applied/clamped/skipped + yeni tanım; girdi değişmez) + `coverage_table()` + `roundtrip_verify()` (export_f16_variant → verify_variant → XML alan kanıtı, gear z kontak tablosu dahil → gerçek `load_model`, `jsbsim_loaded` bayrağı). |
| `mesh_export.py` | ✅ gerçek | **Per-nesil gerçek geometri mesh export'u (`aircraft_mesh.json` A2 halkası):** `export_aircraft_mesh(definition \| variant_xml)` → `MeshExport` — kanat, `analyze_wing` VLM planformunun birebir tel kafes serileştirimidir (yarı-açıklık istasyonları: chord/burulma/süpürme düğümleri; açıklık/alan/süpürme değişince uçlar gerçek ölçüyü izler) + gövde omurgası/kuyruk F-16 referans orantılı çizim kabuğu; **`points`/`edges` birincil** (timelapse panel1 tüketimi), `nodes`/`segments` şema-uyum takma adları; deterministik `sha256` (kanonik JSON); varyant XML yolu `<metrics>`'ten ölçü okur (süpürme Gen 0 çapası, `provenance`'ta raporlu). **B5:** `definition.morph_genes` varsa kord taper'ı (`c_tip = taper·c_root`, alan korunur) ve uç burulması (uç firar kenarı `z = −c·sin(twist)` ile x–z'de döner) tel kafes noktalarına işlenir; `meta.taper_ratio`/`twist_tip_deg`/`morph_genes` ve `wing.airfoil` güncellenir; morph yoksa çıktı bayt-bayt aynıdır. Koşum kanıtı: aşağıda "aircraft_mesh.json Gerçek Üreticisi" bölümü. |
| `_lazy.py` | ✅ gerçek | `require_aerosandbox()` tembel import; aerosandbox yoksa `"pip install -e '.[sim]'"` yönlendirmeli Türkçe ImportError. |

## F-16U Dönüşüm Hattı

plan.md §2 karar 29 ve §5 Gen 1: Gen 0 insanlı F-16 referansından insansız
F-16U varyantına geçiş (QF-16 sınıfı meşru dönüşüm hattı). Kütle modeli
sabit noktalı olduğu için (docs/jet_model_scan.md §4 Risk 2: boş kütle tek
`emptywt` düğümünde) kaldırma/ekleme önce sözleşme kütlelerinde
(`AircraftDefinition`) uygulanır; JSBSim XML karşılıkları
`xml_export.mass_balance_xml` (pointmass ayrıştırımı) ve
`xml_export.reset_payload_xml` (reset00 payload eki) ile üretilir.

| İşlem | Kalem | Δ kütle | CG istasyonu (CG'ye göre, ileri-pozitif) |
|---|---|---|---|
| Kaldırılır | pilot + fırlatma koltuğu + yaşam desteği | −136 kg | 1.10 m (CG'nin önünde) |
| Eklenir | otonomi + datalink + sensör işleme paketi | +45 kg | 0.0 m (CG'ye yakın) |
| Parametrik | payload bölmesi (0–200 kg) | 0…+200 kg | 0.35 m |
| Korunur | F100-PW-229 tek turbofan, tüm geometri | — | — |

- **Varsayılan spec (payload 0):** Δkütle = −91 kg → boş kütle 7900 →
  **7809 kg**; MTOW 13900 → 13809 kg; CG ≈ 0.3100 → **0.3168** MAC (geriye
  Δ ≈ +0.0068).
- **Payload 200 kg yüklü:** Δkütle = +109 kg → boş kütle **8009 kg**,
  MTOW 14009 kg; CG ≈ **0.3136** MAC (Δ ≈ +0.0036).
- **CG işaret sözleşmesi:** istasyonlar nominal CG'den ileri-pozitif metre;
  %MAC kesri geriye-pozitif olduğu için metre→kesir çevirisi işaret
  değiştirir — böylece pilotun kaldırılması CG'yi geriye taşır (plan.md
  §2 karar 29: "CG ileri→geri kayar"). MAC ≈ `wing_area/wingspan` ortalama
  kord yaklaşımıdır ve kaynak `cg_fraction` da metre-station varsayımıyla
  tahmini sayılır — **first-pass estimate**, Faz 1 XML moment analiziyle
  rafine edilecek.
- **Geometri korunur:** kanopi/kokpit kaldırma geometrisi Faz 3 gövde
  evrimine bırakılmıştır (plan.md §11 Faz 3); limit kutusu denetimi ayrı
  adımdır (`validate_limits` / `apply_limit_box`).

### Kullanım

```python
from airframe import ConversionSpec, compare, convert

# Boş sözlük = gömülü Gen 0 F-16 referansı (docs/jet_model_scan.md §2):
f16u = convert({})
print(f16u.mass.empty_kg)        # 7809.0   (7900 − 136 + 45)
print(f16u["mass"]["empty_kg"])  # 7809.0   (şema-sözlük erişimi)
print(f16u.aircraft_id)          # f16u_g000

# 200 kg payload yüklü varyant + fark özeti:
spec = ConversionSpec(payload_used_kg=200.0)
f16u_p = convert({}, spec)
print(compare({}, f16u_p))       # Δempty=+109, Δmtow=+109, Δcg≈+0.0036

# XML karşılıkları (Faz 1 parametrik XML üreticinin ilk parçaları):
from airframe import mass_balance_xml, reset_payload_xml
print(reset_payload_xml(200.0))
# mass_balance_xml: JSBSim pointmass'lari emptywt'ye EKLER (1.3.3'te
# dogrulandi: 17400 + 230 = 17630 lb). Bu nedenle emptywt yalniz bos govde
# payini tasir (7809 - 45 - 200) ve CG dugumu telafi edilir; toplam = 7809 kg:
xml = mass_balance_xml(
    empty_mass_kg=f16u_p.mass.empty_kg, cg_x_m=5.0,
    inertia_ixx=21400.0, inertia_iyy=111000.0, inertia_izz=126000.0,
    inertia_ixz=-1500.0,          # örnek değerler; kesinler f16.xml'den parse
    avionics_mass_kg=45.0, payload_mass_kg=200.0,
)
print(xml)   # emptywt=7764.000 KG; avionics-package + payload-bay pointmass
```

## Parametrik JSBSim XML Üretimi (Faz 1)

docs/jet_model_scan.md §5 madde 2: `<metrics>`, aero tabloları,
`mass_balance`, tank/gear bloklarını AeroSandbox çıktısına bağlayan şablon
katman; Gen 0 taban çizgisi dondurma + imza. `xml_export.export_f16_variant`
kurulu jsbsim paketinin **gerçek** `f16.xml` şablonunu (PRODUCTION, rev 1.95)
okur, sözleşme değerlerini patch'ler ve *self-contained* bir model dizini
üretir — A4 `load_model` ile boş root'ta bile doğrudan yükler.

### Akış

```
AircraftDefinition (AeroSandbox def / sözleşme JSON'u)
        │
        ▼
locate_f16_xml() ─── jsbsim paketi: aircraft/f16/f16.xml
        │            (Gen 0 şablonu; sha256 ile dondurulur)
        ▼
ElementTree patch ── <metrics>:   wingarea (FT2), wingspan (FT), chord (FT,
        │                ortalama kord = alan/açıklık)
        │             <mass_balance>: emptywt (LBS) = boş gövde payı,
        │                CG konumu (IN, ankraj modeli), pointmass kırılımı
        │             <ground_reactions>: BOGEY kontak z (IN) —
        │                gear_height_m oran-ölçeklemesi (Gen 0 ankrajlı)
        │             Pilot pointmass'ı kaldırılır (kütle empty_kg'ye gömülü)
        │             motor/tank/FCS/aero/atalet: AYNEN KORUNUR
        ▼
out_dir/ ── gen_variant.xml + reset_gen_variant.xml (reset00 türevi, payload
        │     property'si) + engine/ ve Systems/ kopyaları (self-contained)
        ▼
JSBSim load ── fdm.set_root_dir(<paket>); fdm.set_aircraft_path(out_dir);
               fdm.load_model("gen_variant", False)   ✔ doğrulandı
```

### Kullanım

```python
from pathlib import Path
from airframe import (
    ConversionSpec, convert, export_f16_variant, verify_variant,
)

f16u = convert({}, ConversionSpec(payload_used_kg=200.0))
report = export_f16_variant(
    f16u, Path("artifacts/gen_000/jsbsim"),
    payload_kg=200.0, payload_station_m=0.35,
    avionics_kg=45.0, avionics_station_m=0.0,
)
print(report["patched_count"])          # 6 (wingarea, wingspan, chord,
                                        #  emptywt, CG-x, CG-z telafisi;
                                        #  gear Gen 0'da oran 1 → patch yok)
print(report["source"]["sha256"][:16])  # Gen 0 taban çizgisi imzası
assert verify_variant(report) is True   # well-formed + sha + patch kanıtı

# JSBSim tarafı (A4) — rapor, yükleme tarifini de taşır:
import jsbsim
from pathlib import Path
fdm = jsbsim.FGFDMExec(None)
fdm.set_root_dir(str(Path(jsbsim.__file__).parent))
fdm.set_aircraft_path(report["out_dir"])
fdm.load_model(report["model"], False)
```

Doğrulanmış yükleme kanıtı (bu venv, jsbsim 1.3.3, **boş root diziniyle** —
dizin gerçekten self-contained):

| Model | `inertia/weight-lbs` | Sözleşme karşılığı |
|---|---|---|
| stok f16 | 17630.0 (17400 + 230 Pilot) | — |
| F-16U varsayılan (7809 kg) | **17215.8981** | 7809 kg = 17215.898 lb ✔ |
| F-16U payload 200 + aviyonik 45 (8009 kg) | **17656.8225** | 8009 kg ✔ |

### Gen 0 dondurma + imza

- **Taban çizgisi:** kaynak `f16.xml` + `F16_GEN0_SOURCE` (`conversion.py`).
  `report["source"]["sha256"]` kaynak şablonu dondurur; aynı imza ile
  üretilen tüm varyantlar aynı tabandan türemiştir. Kaynak şablonda
  değişiklik (jsbsim sürüm değişimi vb.) imza farklılığı olarak görünür ve
  kabul/değişiklik sürecine takılır (plan.md §14.4 kural 2 ruhu).
- **İmza/manifest:** `report["sha256"]` yazılan/kopyalanan her dosyanın
  içerik imzasıdır; `json.dump(report, ...)` ile manifest olarak saklanır ve
  nesiller arası karşılaştırmada kullanılır.
- **Determinizm:** aynı tanım + aynı kwargs → birebir aynı baytlar
  (ElementTree attribute sırası korur, sayı biçimi sabittir, satır sonları
  LF'e zorlanır). İki ayrı üretimin sha manifest'leri birebir eşittir
  (doğrulandı).
- **Patch kapsamı (Faz 1):** `metrics` (wingarea/wingspan/chord),
  `mass_balance` (emptywt/CG/pointmass) ve `ground_reactions` BOGEY kontak
  z'leri (gear_height_m oran-ölçeklemesi; aşağıda). Aero tabloları, FCS,
  tanklar ve atalet değerleri aynen korunur — **istekçe** (`aero_scaling=True`)
  aero tabloları VLM ölçümleriyle geometrik ölçeklenir (aşağıda; Faz 3
  devamı). Motor itkisi uçak XML'inde değil
  `engine/F100-PW-229.xml`'de olduğu için korunur ve raporlanır; Faz 2'de
  **istekçe** (`engine_patch=True`) itki kolları motor dosyasına yazılır
  (aşağıda "Motor İtki Kapısı").

### İniş takımı z ölçeklemesi (gear_height_m)

`f16.xml`'in `<ground_reactions>` bloğunda iniş takımı, `type="BOGEY"`
tekerlek kontaklarıdır (`NOSE_LG`, `LEFT_MLG`, `RIGHT_MLG`;
`<location unit="IN">`, z = yapısal orijinin altında negatif; kanıt: paket-içi
şablon, static_friction 0.8). Kanat ucu/radom/dikey stabilizatör gibi
`type="STRUCTURE"` kontaklar (friction 0.2) takım değildir ve dokunulmaz.

`export_f16_variant` bu kontakların z'lerini **oran-ölçekleme** ile bağlar
(mutlak inch yazılmaz):

- Ölçek çarpanı Gen 0 ankrajlıdır (CG ankrajı ile aynı kalıp):
  `s = gear_height_m / Gen0_gear_height_m` (2.05 m) — **Gen 0 tanımında
  s = 1 → kimlik**, kaynak z aynen korunur.
- Her BOGEY kontakın kendi z'si ayrı ayrı `z·s` olur (burun tekeri + ana
  tekerler ayrı satırlar); kaynak burun/ana z oranı (72/71.6 in =
  1.005587) böylece aynen korunur — tek değere eşlenmez.
- `s > 1` kontak derinliğini büyütür: takım uzar, yerde duruş yüksekliği
  artar (tailstrike aksiyonunun istenen fiziksel etkisi).
- Kontak eklenmez/silinmez: toplam kontak sayısı değişmez; yay/damper/
  sürtünme değerleri de aynen kalır. Rapor `gear` anahtarıyla ölçek çarpanı,
  burun/ana gruplu eski/yeni z tablosunu (inç) ve kontak sayılarını taşır;
  `verify_variant` patch kayıtlarını `ground_reactions/contact[@name=...]/
  location/z` yolları üzerinden doğrular.

### Aero-scaling katmanı (`aero_scaling=True`, Faz 3 devamı)

Stok f16'nın 41 aero fonksiyonu sabit kalırsa geometri büyüyen varyant eski
katsayılarla uçar. Bu opt-in katman `analyze_wing` (gerçek VLM, 100 m/s)
ile yeni geometri ile donmuş Gen 0 çapa geometrisinin (`F16_GEN0_SOURCE`)
CL_α/CD0/k'sını ölçer ve **fark** mantığıyla stok tabloları düzeltir —
aynı çözücü iki tarafta olduğundan yalın-kanat solver'ının sistematik
yanlılığı oranda sönümlenir, kalan saf geometri etkisidir:

1. **LIFT α ekseni:** LIFT ekseninin α-eksenli tabloları (kanıtlı küme:
   `CLDh`, `CLDlef`, `CLDsb`, `CLq`, `CLq_Dsb`) α düğümleri
   `1/f_cl = CLα_stock_fit/CLα_new` çarpanıyla yeniden örneklenir
   (**değerler korunur**) — sabit-α CL eğimi `f_cl` ile ölçeklenir.
2. **Polar hizalaması:** poları taşıyan `CDDh`'nin α ekseni aynı çarpanla
   ölçeklenir (CL↔CD eşleniği korunur) ve her hücreye
   `ΔCD0 + Δk·CL_pair²` yazılır (`CL_pair` aynı ızgara noktasındaki stok
   CL'dir) — indüklenmiş dip VLM `k` farkıyla hizalanır. Stok tablo
   taban-çizgisi (`CLDh`/`CDDh`, δe=0 kolonu, 2°/6° ankrajları — designer
   VLM'ininkilerle aynı) fit edilir: CL_α ≈ 3.590 /rad, CD0 ≈ 0.02205,
   k ≈ 0.1286.
3. **Korunanlar:** `CDmach` (Mach etkisi), konfigürasyon artıkları
   (`CDDlef`/`CDDsb`/`CDgear`/`CLDflaps` sabiti), rotary türevler
   (`CDq`/`CDq_Dlef`), LIFT dışı eksenler, FCS, tanklar, ataletler.
   Dürüst sınır: 41 fonksiyonun tamamı yeniden yazılmaz — poları taşıyan
   tablolar **geometriyle ölçeklenir** (tam tablo yeniden yazımı Faz 3
   devamı).

**Gerçek koşum kanıtı (18 Aralık 2026, bu venv):** Gen 0 (27.87 m²) ve
40 m² varyant (`aero_scaling=True`) üretildi; her ikisi `verify_variant=True`
(manhifest örnek hücreleri üretilmiş XML'de tek tek kanılandı):

| Ölçek kalemi | Gen 0 (çapa) | 40 m² varyant |
|---|---|---|
| `cl_alpha_ratio` (VLM) | 1.000000 (kimlik) | **1.118869** |
| α eksen çarpanı | 1.0 (tablolar korunur) | **0.893760** (α düğümleri ×0.8938) |
| `ΔCD0` (VLM farkı) | 0.0 | **−1.203e-05** |
| `Δk` (VLM farkı) | 0.0 | **−0.029265** |
| `CDDh` örnek hücre (α=0.349, δe=0) | 0.347 (dokunulmaz) | **0.295455** |

JSBSim 1.3.3 kanıtı: her iki model de `load_model(..., False)` ile yüklendi
(`jsbsim_loaded=True`); aynı çalışma noktasında (α=5°, VT=328.08 fps,
h=5000 ft) `CLDh/(qbar·Sw)` normalize katsayı farkı stok→varyant
**+0.036486** — stok-tablo eğimiyle analitik beklenti +0.037241 ile tutarlı
(tablo egriliğine kadar). **Determinizm:** aynı tanım + aynı kwargs ile iki
ayrı üretim → XML sha256 birebir eşit (Gen 0 `ca645c…`, 40 m² `e0554e…`);
VLM zaman ölçümleri XML'e sızmaz. **Gen 0 kimliği:** çapa tanımda oran 1 /
deltalar 0'a çöker ve tablolara hiç dokunulmaz — aynı model adıyla
`aero_scaling=True` üretim, kapalı üretimle **bayt-birebir** eşittir.
Kanıt JSON'u: `artifacts/a2_is2_aero_scaling_evidence.json`.

### Doğrulanmış JSBSim 1.3.3 davranışları (bu venv, pip tekerleği)

Bu üç bulgu üreticinin tasarımını belirler ve dokümante edilmiştir:

1. **Pointmass'lar `emptywt`'ye EKLENİR:** stok f16 `emptywt`=17400 lb +
   230 lb Pilot pointmass = 17630 lb `inertia/weight-lbs`; Pilot satırı
   silinip yeniden yüklendiğinde 17400'e düşer. Eski `mass_balance_xml`
   varsayımı ("pointmass'lar emptywt İÇİNDEDİR") bu yüzden düzeltildi:
   `emptywt` yalnız boş gövde payını taşır, `emptywt + Σ pointmass` daima
   sözleşme `empty_kg`'dir ve CG düğümü telafi edilir (bileşke CG hedefte
   kalır). Eski şablonu kullanan testler varsa row/`emptywt` değerleri
   güncellenmelidir (ayrıntı: `mass_balance_xml` docstring).
2. **IC `<property>` çalışma anında uygulanmaz:** `load_ic` başarılı döner
   ama değer sessizce yok sayılır (elle atanan değer IC'den sonra da
   korunur). `reset_payload_xml` snippet'i bu yüzden A3→A4 **veri
   taşıyıcısıdır**; çalışma-anı uygulaması A4'te `set_property_value` ile.
3. **Motor/system dosyaları model dizininden çözümlenir:** `f16.xml`,
   `pushback`/`hook` system dosyalarını ve F100-PW-229 motor dosyasını
   kendi alt dizinlerinden ister; eksikte `load_model` başarısız olur.
   `export_f16_variant` bu yüzden `engine/` ve `Systems/` kopyaları yazar.

## Aksiyon → Gövde Uygulaması (Faz 2)

plan.md §4/§7 zincirinin gövde tarafındaki kapanışı (`evolve.py`): A7
`metrics.recommend` kök neden kanıtından `EvolutionAction` listesi üretir;
`apply_actions` bu aksiyonları **gerçekten** `AircraftDefinition` alanlarına
uygular; `roundtrip_verify` sonucu JSBSim XML geri-dönüşümüyle kanıtlar:

```
metrics.recommend (A7) ──► apply_actions (A2, evolve.py) ──► AircraftDefinition'
   root_causes               gear.height +%4.5 (w=0.90)             │
   "tailstrike"              wing.area  +%1.2 (w=0.60)              ▼
                             payload.margin → skip (alan yok)   export_f16_variant
                                                                    │
                                                                    ▼
                                              JSBsim load_model ✔ (jsbsim_loaded=True)
```

**Etki büyüklüğü kuralı:** `signed_step = yön × ağırlık × adım_boyu` ve
`yeni = current × (1 + signed_step)`. Adım boyları bilinçli **küçüktür**
(kanat alanı ±%2, iniş takımı/kuyruk hacmi/kontrol yüzeyi ±%5) — "küçük
adımlar, evrim yakınsaması": (1) Monte Carlo metrik gürültüsü aksiyon
etkisini maskelemez, (2) Faz 3 gradyan optimizasyonu güncel adaya yakın
başlar, (3) kötü aksiyon ters yönde küçük adımla düzeltilebilir. Ağırlık
(0–1) bu bandı ölçekler; `recommend` birleşmesi aynı hedefi tek aksiyonda
topladığından etkiler üst üste binmez. Sabit limit kutusu (plan.md §2
karar 15) **aşılamaz**: kutuya çarpan adım kırpılır ve istenen/applied
değer ikilisiyle `clamped`'e raporlanır.

### Kapsam tablosu — A7 tablosundaki 16 aksiyonun durumu

`coverage_table()` çıktısının insan-okur hâli (statik kapsamın makine
kaynağı modüldedir; `clamped` dinamik bir sonuçtur, yalnız istenen değer
kutu sınırının dışına taşarsa oluşur):

| # | Kök neden (A7) | Tür | Hedef (`target_param`) | w | Durum | Gövde karşılığı |
|---|---|---|---|---|---|---|
| 1 | engine_out_recovery_insufficient | autopilot_structure | `engine_out.recovery_block` | 0.90 | skip → A5 | PX4 kontrol yapı ağacı |
| 2 | engine_out_recovery_insufficient | mission_profile | `engine_out.glide_profile` | 0.60 | skip → A3/A1 | görev tanımı |
| 3 | engine_out_recovery_insufficient | autopilot_gain | `yaw_pid.kp` | 0.40 | skip → A5 | ikiz kazanç ağacı |
| 4 | late_flare | autopilot_gain | `flare_pid.kp` | 0.90 | skip → A5 | ikiz kazanç ağacı |
| 5 | late_flare | autopilot_structure | `flare.trigger_altitude_m` | 0.60 | skip → A5 | PX4 kontrol yapı ağacı |
| 6 | rudder_saturation_crosswind | airframe_geometry | `tail.volume_ratio` | 0.90 | **apply** | `geometry.tail_volume_ratio` ±%5 (0.5–1.2) |
| 7 | rudder_saturation_crosswind | airframe_geometry | `rudder.area` | 0.60 | **apply** | `geometry.control_surface_scale` ±%5 (0.6–1.6; karar 14 proxy'si) |
| 8 | rudder_saturation_crosswind | autopilot_gain | `yaw_pid.kp` | 0.40 | skip → A5 | ikiz kazanç ağacı |
| 9 | tailstrike_high_weight | airframe_geometry | `landing_gear.height` | 0.90 | **apply** | `geometry.gear_height_m` ±%5 (1.2–2.6) |
| 10 | tailstrike_high_weight | airframe_geometry | `wing.area` | 0.60 | **apply** | `geometry.wing_area_m2` ±%2 (20–40) |
| 11 | tailstrike_high_weight | weight_budget | `payload.margin_kg` | 0.40 | skip → Faz 2+ | sözleşmede alan yok; kütle bütçesi A3'te `mass_kg` ile tüketilir |
| 12 | trajectory_tracking_weakness | autopilot_gain | `roll_pid.kp` | 0.90 | skip → A5 | ikiz kazanç ağacı |
| 13 | trajectory_tracking_weakness | autopilot_gain | `heading_pid.kp` | 0.60 | skip → A5 | ikiz kazanç ağacı |
| 14 | wind_shear_energy_mgmt | mission_profile | `approach.speed_margin_kt` | 0.90 | skip → A3/A1 | görev tanımı |
| 15 | wind_shear_energy_mgmt | autopilot_gain | `throttle_pid.kp` | 0.60 | skip → A5 | ikiz kazanç ağacı |
| 16 | wind_shear_energy_mgmt | airframe_geometry | `wing.area` | 0.40 | **apply** | `geometry.wing_area_m2` ±%2 |

Özet: **5 aksiyon uygulanabilir** (4 ayrık gövde alanına; `wing.area` iki
kök nedende ortak), **10 aksiyon başka agent'ta** (8 × A5 otopilot,
2 × A3/A1 görev), **1 aksiyon sözleşme alanı bekler** (`payload.margin_kg`).
Donmuş sözleşmeye alan **eklenmez** (plan.md §14.3); A7 tablosuna yeni hedef
gelirse `_validate_map` import anında eksik kaydı yakalar.

### Örnek akış — tailstrike önerisinden XML kanıtına

```python
from airframe import (
    AircraftDefinition, apply_actions, coverage_table, roundtrip_verify,
)
from metrics.actions import explain, recommend

# Kapsamı listele (yukarıdaki tablonun makine kaynağı):
for row in coverage_table():
    print(row["status"], row["target_param"], row["detail"])

# 1) A7 kök neden -> aksiyon (metrics/actions.py):
actions = recommend({"root_causes": ["tailstrike"], "success_rate": 0.97})
print(explain(actions))    # gear.height ARTIR (0.90), wing.area ARTIR (0.60),
                           # payload.margin_kg AZALT (0.40)

# 2) Gövde uygulaması: girdi DEĞİŞMEZ, yeni tanım döner.
base = AircraftDefinition.example()
result = apply_actions(base, actions)
for a in result.applied:
    print(a.field_path, a.before, "->", a.after)   # 2.05 -> 2.14225 | 27.87 -> 28.20444
for s in result.skipped:
    print(s.target_param, "->", s.reason)          # sözleşmede alan yok (Faz 2+)

# 3) XML geri-dönüşüm kanıtı (jsbsim kuruluysa gerçek load_model dahil):
proof = roundtrip_verify(base, result.definition)
assert proof["ok"] and proof["xml_visible"]
print(proof["export"]["model"], proof["export"]["patched_count"])
```

### Doğrulanmış kanıt (bu venv, JSBSim 1.3.3, 17 Aralık 2026)

Yukarıdaki örnek akışın gerçek koşum çıktısı — RCA→aksiyon→gövde→XML
zincirinin uçuş kanıtı:

| Kanıt kalemi | Değer |
|---|---|
| `applied` | `geometry.gear_height_m` 2.05 → **2.14225** (+%4.5, w=0.90) · `geometry.wing_area_m2` 27.87 → **28.20444** (+%1.2, w=0.60) |
| `clamped` | 0 (örnek kutu içinde); sınır örneği: gear 2.55 → istenen 2.6647 → **2.6**'ya kırpılır (`bound=high`) |
| `skipped` | `payload.margin_kg` — sözleşmede payload marjı alanı yok (Faz 2+ kararı bekler) |
| `export` | model `jet_f16class_g000`, *self-contained* dizin, `patched_count=7`, `verify_variant_ok=True` |
| XML kanıtı (metrics) | `metrics/wingarea` **300 → 303.5901 ft²** (beklenti = 28.20444 m² × 10.76391, birebir) |
| XML kanıtı (gear z) | `gear_height_m` delta **görünüyor** (oran-ölçekleme): `NOSE_LG` **−72 → −75.24 in**, `LEFT_MLG`/`RIGHT_MLG` **−71.6 → −74.822 in** — kontak başına gözlenen oran 2.14225/2.05 = **1.045**, burun/ana z oranı 1.005587 korunur; `STRUCTURE` kontaklar dokunulmaz, toplam kontak sayısı **10 → 10** korunur |
| JSBSim | `FGFDMExec` + `set_aircraft_path` + `load_model("jet_f16class_g000", False)` → **`jsbsim_loaded=True`**, `ok=True` |

Bu koşumun ürettiği model dizini (`evolve_roundtrip_*`) diskte kanıt olarak
bırakılır (`cleanup=False` varsayılanı); gece koşularında `cleanup=True`
ile otomatik silinebilir.

## Motor İtki Kapısı (Faz 2 — `engine_patch=True`)

Stok varyantta motor dosyası (`engine/F100-PW-229.xml`) aynen kopyalanırdı:
itki uçak XML'inde değil motor dosyasında olduğundan evrim çizgisi F100
itkisine dokunamıyordu — oysa A4 koşumcusunun motor arıza modellemesi
(spool-down: `runner_jsbsim/flight.py`, `ENGINE_SPOOL_TAU_S = 1.8` sn) motor
itkisinin **evrilmesini** gerektiriyor. Bu kapı tanımın itki kollarını motor
dosyasına yazar (`xml_export.export_engine_patch` + `export_f16_variant`
içine entegre; metin-düzeyi regex cerrahisi — biçimlendirme/yorumlar
korunur, yalnız beş etiketin değeri değişir):

| Tanım kolu | Motor XML etiketi(leri) | Kural |
|---|---|---|
| `engine.max_thrust_n` (sözleşme alanı) | `milthrust` + `maxthrust` | toplam ölçek: `count × max_thrust_n / 129000 N` (Gen 0 ankajı); motor başına yazılan: `thrust_scale / count = max_thrust_n / 129000 N` |
| `engine.spool_tau_s` (A2 içi kol*) | `bypassratio` | ölçülmüş FGSpoolUp yasası: `BPR = 68·τ/35 − 3`; `None` = stok bypass (0.4) |
| `engine.sfc_scale` (A2 içi kol*) | `tsfc` + `atsfc` | çarpan; `None` = 1.0 |

\* `spool_tau_s`/`sfc_scale` donmuş `aircraft_def.schema.json` v1.0.0'a
**eklenmez** (plan.md §14.3); `Engine` veri sınıfında `base_model` gibi
opsiyonel A2 içi bilgidir — `to_dict()` çıktısına sızmaz, `from_dict`
varsa okur, `None` = "Gen 0 baseline".

**Ölçülmüş JSBSim 1.3.3 spool yasası (probe kanıtı):** N2'nin doğrusal
bandındaki (60%→95%) eğim `r = 68/(BPR+3) %/s` — stok F100 (BPR 0.4)
r = **20.0 %/s** ölçüldü; BPR 2.4 → 12.6 %/s, BPR 0.0 → 22.6 %/s (yasa üç
noktada oturur; FlightGear wiki'deki 90 sabiti bu tekerlekte ölçümle red
edildi). Spool zaman ölçeği tanımı: **τ = N2 60→95% geçiş süresi =
35/r sn** → Gen 0 **τ₀ = 1.75 sn**, A4'ün `ENGINE_SPOOL_TAU_S = 1.8` sn
spool-down sabitiyle aynı ölçek. `spool_tau_from_bypass_ratio` /
`bypass_ratio_from_spool_tau` dönüşümleri `xml_export`'tadır (tek kaynak:
`ENGINE_THRUST_SCALE_BAND` 0.30–1.60 (W12.1: eski 0.7–1.3 bandı W12.1
döneminin tek motor 76000 N = 0.589 tanımını dışarıda bırakıp stok 129 kN'un
uçmasına yol açıyordu; yeni bant toplam 38.7–206.4 kN; W12.6 güncel varsayılan
`default_aircraft_definition()` = `example()` 2×76000 N = 1.178295 bant içi →
motor yaması uygulanır), `ENGINE_SPOOL_TAU_BAND_S` 1.6–2.6 sn,
`ENGINE_SFC_SCALE_BAND` 0.7–1.4).

**Kimlik ve determinizm:** kimlik denetimi sayısaldır — hesaplanan beş
hedef değer stokla özdeşse (Gen 0: ölçek 1, kollar `None`) motor dosyası
**bayt-bayt** korunur (yeniden üretim bile fark yaratmaz). Aynı tanım +
aynı kwargs → birebir aynı baytlar; `export_engine_patch` tek-başına motor
dosyası üretir (turbofan dışı tanım `ValueError`).

### Kullanım

```python
from pathlib import Path
from airframe import (
    AircraftDefinition, Engine, apply_actions, export_engine_patch,
    export_f16_variant, verify_variant,
)
from airframe.conversion import F16_GEN0_SOURCE

# Tek-başına motor dosyası üretimi (Gen 0 → kimlik, bayt-bayta stok):
out = Path("artifacts/gen_001/jsbsim")
res = export_engine_patch(F16_GEN0_SOURCE, out)
print(res.identity, res.output_sha256 == res.source_sha256)   # True True

# Ya da tam varyant üretimi içinde (kopya SONRASI üzerine yazma):
report = export_f16_variant(F16_GEN0_SOURCE, out, engine_patch=True)
assert verify_variant(report)                       # engine_patch bloğunu da kanılar
print(report["engine_patch"]["values"])             # milthrust/maxthrust/tsfc/atsfc/bypassratio
```

### İtki hedefleri evrim hattında (`ENGINE_TARGET_MAP`)

`apply_actions` araması önce `ACTION_TARGET_MAP` (A7 tablosu birebir
sözleşmesi), sonra itki haritasına düşer; kırpma itki bantlarıyla yapılır
(`engine.max_thrust_n` LimitBox'ta değildir — kutu geometri alanlarıdır).
`None` baseline'lı kollarda adım baseline'dan itibaren mutlaklaştırılır
(`spool_tau_s` için 1.75 sn, `sfc_scale` için 1.0):

```python
from metrics.actions import ActionType, Direction, EvolutionAction

actions = [
    EvolutionAction(ActionType.AIRFRAME_GEOMETRY, "engine.thrust",
                    Direction.INCREASE, 0.90, "itki +%", "a2_gate_evidence"),
    EvolutionAction(ActionType.AIRFRAME_GEOMETRY, "engine.spool_tau",
                    Direction.INCREASE, 0.60, "spool +%", "a2_gate_evidence"),
    EvolutionAction(ActionType.AIRFRAME_GEOMETRY, "engine.sfc",
                    Direction.INCREASE, 0.40, "sfc +%", "a2_gate_evidence"),
]
result = apply_actions(F16_GEN0_SOURCE, actions)
print(result.definition.engine.max_thrust_n)   # 131322.0 (+%1.8)
print(result.definition.engine.spool_tau_s)    # 1.8025  (baseline 1.75'ten +%3)
print(result.definition.engine.sfc_scale)      # 1.008

proof = roundtrip_verify(F16_GEN0_SOURCE, result.definition)
print(proof["ok"], [p["visible"] for p in proof["xml_proofs"]
                    if p["field_path"].startswith("engine.")])  # True [True, True, True]
```

Kapsam raporu: `coverage_table()` varsayılan 16 satır (A7 sözleşmesi
değişmez); `coverage_table(include_engine=True)` sona 3 itki satırı ekler
(`root_cause="engine_gate"` — motor itki RCA'sı A7 tablosuna eklendiğinde
aksiyonlar `AIRFRAME_GEOMETRY` türüyle bu hedeflere akar, harita hazır
bekler).

### Doğrulanmış kanıt (bu venv, JSBSim 1.3.3, 18 Aralık 2026)

Koşum: `artifacts/a2_engine_evidence/evidence_run.py` (çıktı:
`evidence_run.json`; spool-yasa keşfi: `probe_spool.py` →
`probe_result.json`).

| Kanıt kalemi | Değer |
|---|---|
| Gen 0 kimlik | `engine/F100-PW-229.xml` sha256 **= stok şablon** (`92fd101f…27e69`), `identity=True`, `changes={}`; uçak XML `engine_patch=False` çıktısıyla **bayt-eşit** |
| Determinizm | iki kez üretim → tüm dosyalar (aircraft/reset/engine/System) **bayt-eşit** |
| `apply_actions` (itki) | `engine.thrust` +%1.8 → **129000 → 131322 N** · `engine.spool_tau` +%3 → **1.75 → 1.8025 sn** · `engine.sfc` +%0.8 → **1.0 → 1.008**; skip yok; `to_dict()` iç kol sızmıyor |
| XML kanıtları (roundtrip) | üç itki kanıtı da `visible=True`: thrust_scale beklenen **1.018 = ölçülen 1.018**, sfc **1.008 = 1.008**, bypass **0.502 = 0.502** |
| Gerçek yükleme | `roundtrip_verify` → `verify_variant_ok=True`, **`jsbsim_loaded=True`** (`load_model`, produced engine XML ile) |
| Statik SL mil çalışma noktası (JSBSim koşumu, n1=n2=100'de oturmuş) | itki oranı gen1/gen0 = **1.018058** (istenen thrust_scale 1.018 — %0.006 sapma); `tsfc` özelliği oranı = **1.008000** (istenen 1.008 — birebir); rölanti itkisi oranı **1.018015** (milthrust ölçeğini izler) |
| Spool koşumu | N2 60→95% geçişi: Gen 0 **1.75 sn** (τ₀ beklentisi 1.75), gen1 **1.80 sn** (istenen τ 1.8025; 1/120 sn çerçeve kuantizasyonu) |
| Aykırı koruma | uçak XML `engine_patch=False/True` ile **bayt-eşit** (evrilmiş tanımda bile) — itki yalnız motor dosyasında |

Kanıt satırları `F16_GEN0_SOURCE` çapasıyla (1×129000 N; motor dosyası
bayt-eşit) alınmıştır. W12.6 güncel varsayılan taban `default_aircraft_definition()`
= `example()` 2×76000 N'dir (toplam ölçek 1.178295, motor başına 0.589147;
`engine_patch` uygulanır).

### Dürüst sınırlar

* Kapı **tek turbine motor dosyasını** yazar (f16: F100-PW-229); `engine.count`
  çoğullaştırması ve jet kanat impingement gibi ikinci-mertebe etkiler kapsam
  dışıdır.
* `tsfc/atsfc` çarpanı oturmuş **itkiye** dokunmaz (ölçüm: oran 1.000);
  yakıt akışı üzerindeki etki çalışma noktasına göre doğrusal olmayan
  JSBSim off-design modelinden geçer — rölantide birebir (×s), mil
  çalışma noktasında `tsfc` özelliği birebir (×s) ölçülür.
* Bantlar sabittir (0.30–1.60 itki — W12.1; 1.6–2.6 sn spool; 0.7–1.4 SFC) ve
  `apply_actions` kırpması ile `export_engine_patch` doğrulaması aynı
  kaynaktan okur — bant dışı tanım üretimde `ValueError` ile yalanlanır.
* Motor itki RCA'sı (hangi kök neden itkiyi artırır/azaltır) A7
  sahipliğindedir; bu kapı uygulama ve kanıt tarafını bugün sağlar.

## AeroSandbox Köprüsü (Faz 3 Temeli)

plan.md §2 karar 4: gövde evrimi AeroSandbox ile **gradyan-tabanlıdır**.
`designer.py`, bunun ilk gerçek turunu bugün sağlar: sözleşme geometrisi
(``wingspan_m``/``wing_area_m2``/``sweep_deg``) yalın dikdörtgen kanada
çevrilir (kord = S/b, süpürme öncü kenar ötelemesi, NACA0012), **gerçek VLM**
(``aerosandbox.AeroBuildup``) 2° ve 6° AoA'da koşturulur ve türevler çıkarılır.

### Kurulum durumu (17 Aralık 2026, bu venv)

| Kalem | Durum |
|---|---|
| Komut | ``.venv/Scripts/pip install aerosandbox`` (ek argüman gerekmedi) |
| Python | 3.14.6 — **py3.14 wheel'leri mevcuttu**, kaynak derleme olmadı |
| Kurulan | aerosandbox 4.2.10 · casadi 3.8.2 (cp311-abi3) · neuralfoil 0.3.3 · matplotlib 3.11.2 (cp314) · pandas 3.1.2 (cp314) · scipy 1.18.1 (cp314) + yardımcılar |
| Çakışma | Yok — numpy 2.5.5 zaten kuruluydu (yükseltilmedi); ``pip check`` temiz |
| Import | ``import aerosandbox`` sorunsuz; ``AeroBuildup`` VLM koşusu doğrulandı |

API notu (4.2.10): ``AeroBuildup(...).run()`` bir **sözlük** döndürür
(``CL``, ``CD``, ``Cm``, ``D_induced``, ``D_profile``, ... — tek op noktada
1-elemanlı ndarray'ler). Profil/indüklenmiş direnç ayrımı kutudan çıkar;
deneyde ``D_profile/(q·S) + D_induced/(q·S) = CD`` **birebir** doğrulandı.

### Gerçek VLM sayıları — F-16 sınıfı Gen 0 (b=9.96 m, S=27.87 m², sweep 40°)

| Büyüklük | Değer | Not |
|---|---|---|
| CL(2°) / CL(6°) | 0.115449 / 0.346479 | ham VLM |
| CD(2°) / CD(6°) | 0.006730 / 0.019142 | ham VLM |
| CL_α | **0.057757 /deg = 3.309 /rad** | iki noktalı doğrusal fit; AR=3.56 için tutarlı |
| CL0 | −0.000066 ≈ 0 | simetrik NACA0012 bekleneni ✔ (sanity) |
| CD0 | **0.005180** | polar fit CD = CD0 + k·CL² kesiti |
| k (indüklenmiş) | 0.116300 | ≈ 1/(π·e·AR), e≈0.77 — tutarlı |
| CDi(2°) | 0.001517 | AeroBuildup'un kendi D_induced ayrımından |
| Cm(2°) | −0.105849 | ham VLM |

### Duyarlılık kanıtı — wing.area ±%2 (evrim adım boyu, evolve.ACTION_TARGET_MAP'ten)

Alan ±%2 (açıklık sabit → kord ölçeklenir): AR 3.6321 ↔ 3.4896.

| Delta (yüksek − düşük alan) | Değer |
|---|---|
| Δ k_induced | **+0.00422990** (AR düşer → indüklenmiş direnç eğimi artar) |
| Δ CL_α | −0.00091743 /deg (düşük AR → eğim hafif düşer) |
| Δ CDi(2°) | +0.00000972 |
| Δ CD(2°) | +0.00000309 |
| Δ CD0 | −0.00000498 |
| Δ CL0 | +0.00003570 (≈0; kamber yok — beklenen) |
| Δ Cm(2°) | +0.00528958 |
| Δ AR | −0.14243458 |

### Maliyet verisi (Faz 3 gradyan döngüsü planlaması için)

| Ölçüm | Değer |
|---|---|
| ``import aerosandbox`` (proses başına ilk) | 18.5–21.7 s |
| İlk VLM koşusu (casadi ısınma) | 0.22–0.36 s |
| Sonraki VLM koşuları | ~0.02 s |
| ``sensitivity_check`` (2 tam analiz, sıcak) | **0.086 s** |

Yorum: ısıtma sonrası VLM noktası başına maliyet ~0.02–0.03 s — bir nesilde
onlarca aero-değerlendirme bile önemsiz; asıl sabit maliyet proses başına
ilk import (gece koşusunda tek proses paylaşılmalı).

### Kullanım

```python
from airframe import AircraftDefinition, analyze_wing, sensitivity_check

analysis = analyze_wing(AircraftDefinition.example())
print(analysis["cl_alpha_per_rad"])   # 3.309... (gerçek VLM)
print(analysis["cd0"], analysis["k_induced"])
print(analysis["solver"]["vlm_time_s"])

sens = sensitivity_check({"aircraft_id": "x", ...})  # şema sözlüğü de kabul
print(sens["deltas"]["delta_k_induced"])             # alan +2%'nin indüklenmiş etkisi
```

Komut satırı kanıtı (bu venv, 17 Aralık 2026):

```bash
.venv/Scripts/python -c "from airframe.designer import analyze_wing; \
  import json; print(json.dumps(analyze_wing(__import__('airframe.definition',\
  fromlist=['AircraftDefinition']).AircraftDefinition.example()), indent=2))"
```

## Gradyan Kanat Optimizasyonu (Faz 3 — `optimizer.py`)

plan.md §7 adım 1: gövde evrimi **gradyan tabanlıdır**; plan.md §2 karar 15:
geometri **sabit limit kutusundan** çıkamaz. `optimizer.py` bu zincirin ilk
gerçek optimizasyon çekirdeğidir: hedef → kısıt → gradyan döngüsü → tanım
yazımı → XML/JSBSim kanıtı.

### Hedef fonksiyon — neden seyir verimliliği?

```
J(S, b) = CDi(CL_cruise) + ε·CD0 = k·CL_cruise² + ε·CD0
CL_cruise = W / (q·S)   (seviye uçuş: L = W; W = MTOW — en ağır muhafazakâr)
k, CD0   : analyze_wing'in gerçek VLM polar fit'inden (CD = CD0 + k·CL²)
q        : 0.5·ρ·V², V = 100 m/s ISA deniz seviyesi (VLM op noktasıyla aynı)
ε        : 1.0 (J = toplam seyir sürükleme katsayısı; zengin hedeflerde
           CD0 baskılanmak istenirse küçültülür)
```

plan.md §5 Gen 1: ilk gerçek hedefler **yatay tutuş** ve **sert iniş**tir;
max-G baskısı bir kontrol/kazanç sorunudur (A5 kazanç bacağı) ve kanat
geometrisine 1/CL_α gibi vekillerle yansıtılmaz (kontrol tarafını çift
sayar). Bu yüzden kanat evriminin **İLK hedefi seyir verimliliğidir**;
`CL_cruise`'un seviye uçuş koşulundan (W=MTOW) gelmesi alanı (S) hedefe
gerçek biçimde bağlar ve açıklık (b) ile alan arasında gerilim kurar:
b↑ → k↓ (AR↑), S↑ → CL_cruise↓ ama AR↓.

### Kısıtlar (plan.md §2 karar 15 + fizik bantları)

| Kısıt | Uygulama |
|---|---|
| Limit kutusu: `wingspan_m` 8–14 m, `wing_area_m2` 20–40 m² | casadi `opti.bounded` değişken sınırları + aday projeksiyonu + `apply_optimized`'da son onay |
| CL_α makul bant: 2.5–4.5 /rad | adım alt-probleminde **doğrusallaştırılmış** kısıt (gradyan aynı FD ölçümlerinden bedava) + aday feasiblity filtresi |
| `k > 0` (indüklenmiş direnç eğimi) | aday feasiblity filtresi (dejenere polar fit reddedilir) |
| Başlangıç = verilen tanım | kutu dışıysa kırpılır ve `OptimizeResult.start_clamped`'e raporlanır |

### Yöntem — VLM-in-the-loop projeksiyonlu gradyan

1. Gradyan: **ileri-fark** (%1 göreli adım; ölçüm noktası feasibl değilse
   geri-fark'a düşer) — her fark noktası gerçek `analyze_wing` koşusudur.
2. Adım alt-problemi: casadi `opti` (ipopt, sessiz) — kuadratik model
   `J + gᵀd + ρ/2‖d‖²`, kutu sınırları + CL_α doğrusallaştırılmış bant;
   ceza ρ kabul/red oranına göre uyarlanır. casadi/i̇popt hata verirse yedek
   saf en dik iniş + projeksiyon + feasiblity filtresi (döngü ölmez).
3. Kabul: **Armijo line search** (aday kutuya projeksiyonlanır; her deneme
   gerçek VLM). Yakınsama: göreli iyileşme ≤ 1e-6 (3 ardışık) ya da KKT
   (alt-problem sıfır adım) ya da bütçe/stall — `exit_reason` raporlanır.

Tasarım değişkenleri **yalnız** `wingspan_m` ve `wing_area_m2`'dir; kamber/
torsiyon/süpürme yoktur (yalın dikdörtgen kanat, `analyze_wing` modeliyle
tutarlı). aerosandbox/casadi **tembel** import edilir (`_lazy`) — çekirdek
modül çatısı stdlib-only kalır ve test paketi yavaşlamaz.

### Gerçek koşum — Gen 0 F-16 sınıfı (bu venv, 17 Aralık 2026)

`optimize_wing(AircraftDefinition.example(), 60)`:

| Kanıt kalemi | Değer |
|---|---|
| Başlangıç J | **0.060451** (CDi 0.055271 + CD0 0.005180; CL_cruise 0.6894) |
| En iyi J | **0.025248** → iyileşme **%58.23** |
| En iyi geometri | b = **13.999999 m**, S = **39.999995 m²** (kutu üst köşesi — beklenen fizik: yalın mod (`impose_structural=False`) kütle geri-beslemesi olmadığından J, b/S↑ yönünde monoton; fiziksel kapanış aşağıdaki yapısal moddadır) |
| En iyi aero | CL_α = **3.7026 /rad** (bant içinde), k = **0.087035**, CD0 = **0.005168** |
| Çıkış | `converged` — 8 iterasyon (bütçe 60'ta erken yakınsama) |
| Maliyet | **25** `analyze_wing` çağrısı (50 gerçek VLM noktası), duvar saati **1.8–3.2 s** (iki bağımsız koşum; sıcak VLM) |

J eğrisi (iterasyon başına en iyi J — monoton azalan):

| İter | J | b (m) | S (m²) |
|---|---|---|---|
| 0 | 0.060451 | 9.9600 | 27.8700 |
| 1 | 0.048842 | 10.9501 | 29.5355 |
| 2 | 0.037293 | 12.3578 | 32.0471 |
| 3 | 0.028148 | 14.0000 | 35.5044 |
| 4 | 0.025248 | 14.0000 | 39.9997 |
| 5–8 | 0.025248 | 14.0000 | 40.0000 (yakınsama platosu) |

### Gerçek koşum — yapısal/max-G ceza modu (`impose_structural=True`, 18 Aralık 2026)

`optimize_wing(AircraftDefinition.example(), 60, impose_structural=True)` —
hedefe kütle-geribeslemeli `MTOW_est(S)` (kanat kütle kesri ~%13, Raymer
kanat-grup ~%11-14 bandı; alan çapası donmuş Gen 0 sözleşmesi) ve karar 16
(G ≤ 3.0) eşiğinde yumuşak-start'lı sert kuadratik max-G cezası
(`n_limit = q·S·CL_max/W_est`, `CL_max` stok f16 tepe ≈ 1.829) eklenir:

| Kanıt kalemi | Yalın mod (köşe) | Yapısal mod (iç bölge) |
|---|---|---|
| En iyi (b, S) | 14.000 / 40.000 (kutu üst köşesi) | **14.000 / 29.651** (S iç bölgede) |
| En iyi J | 0.025248 | 0.034284 (**iyileşme %43.29**) |
| `n_limit` optimumda | tanımsız (hedefte yok) | **2.810** — 3.0 limitinin feasible tarafında |
| `MTOW_est` optimumda | 12000 (sabit) | **12053 kg** (alan büyümesinin kütle cezası) |
| Çıkış / maliyet | `converged`, 8 iter, 25 çağrı | `converged`, 9 iter, 53 çağrı |

J'nin b=14 diliminde S-yönü profili (yapısal mod; yalın mod monoton azalan —
karşılaştırma için): S = 20→0.0485, 25→0.0392, 27.87→0.0355, **30→0.0343 (iç
minimum bölgesi)**, 32→0.0366, 36→0.0558, 40→0.0761. Köşe artık minimum
değildir: ceza yüzeyi optimumu kutu üst köşeden **içeri** çeker.

**Dürüst not (açıklık):** b = 14 m kutu üst sınırında kalır — bu
indirgenmiş modelde span-bending (eğilme momenti) kütle terimi yoktur ve
CDi'nin 1/AR span avantajı her makul kanat-kütle kesrinden güçlüdür; span
cezası Faz 3 devamı işidir. Ayrıca Gen 0 alanında (27.87 m²) kütle
geri-beslemesi kimliktir: `MTOW_est = MTOW`, ceza = 0 (çapa
`F16_GEN0_SOURCE`). Kanıt JSON'u: `artifacts/a2_is1_structural_evidence.json`.

### Tanım yazımı + JSBSim zincir kanıtı (optimize değerlerle)

```python
from airframe import AircraftDefinition, apply_optimized, optimize_wing, roundtrip_verify

base = AircraftDefinition.example()
result = optimize_wing(base, 60)          # gradyan döngüsü (gerçek VLM)
applied = apply_optimized(result, base)   # direkt tanım yazımı + kutu onayı
assert applied.within_box and not applied.clamped

proof = roundtrip_verify(base, applied.definition)   # export → verify → load
assert proof["ok"] and proof["xml_visible"]
```

Doğrulanmış koşum çıktısı (bu venv, 17 Aralık 2026) — fark: alan/açıklık
artık **optimize edilmiş** değerlerdir:

| Kanıt kalemi | Değer |
|---|---|
| `apply_optimized` | `wingspan_m` 9.96 → **13.99999902** (+4.04 m) · `wing_area_m2` 27.87 → **39.99999481** (+12.13 m²); `clamped` boş, `violations` boş (`within_box=True`); süpürme/kuyruk/takım/CG/kütle/motor **korunur** |
| `roundtrip_verify` deltas | yalnız `geometry.wingspan_m` + `geometry.wing_area_m2` (optimize değerler); `patched_count=4`, `verify_variant_ok=True` |
| XML kanıtı | `metrics/wingarea` 300 → **430.5564 ft²** (beklenti 40 m² × 10.76391 birebir) · `metrics/wingspan` → **45.9318 ft** (14 m × 3.28084) — ikisi de `visible=True` |
| JSBSim | `load_model("jet_f16class_g000", False)` → **`jsbsim_loaded=True`**, `ok=True` |

Komut satırı kanıtı (tek proses: aerosandbox importu bir kez ödenir):

```bash
.venv/Scripts/python -c "from airframe.definition import AircraftDefinition; \
  from airframe.optimizer import optimize_wing, apply_optimized; \
  from airframe.evolve import roundtrip_verify; \
  b = AircraftDefinition.example(); r = optimize_wing(b, 60); \
  a = apply_optimized(r, b); p = roundtrip_verify(b, a.definition); \
  print(r.initial_objective, r.best_objective, r.improvement_pct, \
        r.exit_reason, r.analyze_calls, r.wall_time_s, p['ok'])"
```

## aircraft_mesh.json Gerçek Üreticisi — `mesh_export.py`

plan.md §14.1'de `aircraft_mesh.json` A2 ürünüdür; snapshot paketlerindeki
dosya bugüne dek `orchestrator.run0._aircraft_mesh` / `_generation_mesh`
**yer tutucusundan** geliyordu (4 düğüm, `nodes` anahtarı, `edges` yok →
`timelapse` panel1 yer tutucu rozetini gösteriyordu). `mesh_export.py` bu
eksik halkayı kapatır: `export_aircraft_mesh(definition | variant_xml)` sözleşme
tanımından (ya da Tier-2 varyant XML'inden) **gerçek VLM kanat planformunun +
gövde omurgasının** tel kafesini üretir ve `MeshExport` döner (payload +
deterministik `sha256`).

### Tüketici sözleşmesi (panel1 — `timelapse/build.py`)

`timelapse` JS'i tel kafesi **`mesh.points` + `mesh.edges`** ile çizer
(`drawWire`/`drawDots`; `makeMap` sınır kutusunu `points || nodes`'tan alır)
ve yer tutucu rozetini `source` imzası + çizilebilir geometri yokluğu
üzerine karar verir (`_mesh_is_placeholder`). Bu yüzden çıktıda
**`points`/`edges` birincil anahtardır**; `nodes`/`segments` aynı verinin
run0-şema/A8 uyum takma adlarıdır. Ek alanlar tüketicinin okumadığı kanıt
bilgisidir. Koordinatlar demo biçimiyle aynıdır: `[x, y, z]` metre — `x`
boyuna (burun +), `y` span (sağ kanat +), `z` yukarı.

### Geometri: VLM temsili birebir, çizim kabuğu dürüst sınırlı

| Bileşen | Kaynak | Dürüstlük notu |
|---|---|---|
| Kanat düğümleri/istasyonları | **Gerçek**: `designer.analyze_wing` VLM planformu ile birebir — `c = S/b`, kök `y=0`, uç `y=b/2`, uç LE ötelemesi `tan(sweep)·b/2`, NACA0012, taper 1.0 / burulma 0 (bugünkü A2 modeli) | Kord formülü geneldir (`c_root·(1−(1−t)·f)`, `c_root=2(S/b)/(1+t)`); sözleşmeye taper/burulma girerse mesh kayıpsız gösterir |
| Gövde omurgası + yatay/dikey kuyruk | F-16 referans orantıları (`L=15.03/9.96·b`, hstab ±0.28·b, fin 0.22·L) | VLM gövdeyi modellemez — **çizim kabuğu**; kanat ölçüleriyle (b, c) tutarlı ölçeklenir, fizik iddiası taşımaz |
| VLM çözücü | **Koşturulmaz** — tel kafes, çözücünün okuduğu geometrinin serileştirimidir | Ağır import yok; zaman/sürüm çıktıya sızmaz → determinizm |

Düğüm/segment sırası sabittir (determinizmin parçası): gövde omurgası 0-4,
kanat kök LE/TE 5-6, sağ kanat istasyonları 7-14 (f=0.25…1.0'da LE,TE
çiftleri), sol ayna 15-22, yatay kuyruk 23-26, fin tepe 27 → toplam 28 düğüm,
38 segment (omurga 4, kanat 2×(4 zincir+3 zincir+4 kaburga)+kök kaburga+2
bağlantı, hstab 5, fin 2). İstasyon kesirleri: `0, 0.25, 0.5, 0.75, 1.0`
(`STATION_FRACTIONS`).

### Şema (zenginleştirilmiş, geriye uyumlu)

```json
{
  "generation": 0, "aircraft_id": "...", "units": "m",
  "source": "airframe.mesh_export (VLM gerçek)",
  "wing_span_m": 9.96, "wing_area_m2": 27.87, "tail_volume_ratio": 0.72,
  "points": [[x,y,z], ...],            // birincil (28 düğüm)
  "edges":  [[i,j], ...],              // birincil (38 segment)
  "nodes":  "<= points", "segments": "<= edges",   // şema-uyum takma adları
  "meta":   {"wing_span_m", "wing_area_m2", "mean_chord_m", "aspect_ratio",
             "sweep_deg", "hstab_span_m", "fin_height_m", "fuselage_length_m",
             "node_count", "segment_count", ...},
  "wing":   {"planform", "airfoil", "half_span_m", "mean_chord_m", "sweep_deg",
             "taper_ratio", "twist_tip_deg", "tip_le_offset_m",
             "stations": [{"fraction", "y_m", "x_le_m", "x_te_m", "chord_m",
                           "twist_deg", "local_sweep_deg"}, ...]},
  "provenance": {"generator", "input", "representation", "vlm_solver_run",
                 "sweep_source", "station_fractions"},
  "sha256": "kanonik JSON (sha256'sız, sort_keys, sık ayraç) özeti"
}
```

`variant_xml` girişi (`export_f16_variant` üretimi uçak XML'i) `<metrics>`'ten
`wingspan`(FT)/`wingarea`(FT2)/`chord`(FT, opsiyonel) okur; XML süpürme
taşımadığından süpürme Gen 0 çapasından alınır ve
`provenance.sweep_source` ile raporlanır. XML 4 ondalık yazar → geri dönüş
değerleri tanımla |Δ|<5e-4 bandında tutarlıdır (koşumda doğrulandı).

### Gen 0 çapası: bilinçli kırılma

Stok F-16 tanımının gerçek export'u (28 düğüm) run0 yer tutucusuyla (4 düğüm,
span 9.45) **birebir uyuşmaz** — bu uyumsuzluk beklentinin kendisidir: yer
tutucu VLM temsilini hiç içermediğinden, "Gen 0 çapası eşleşir" gibi bir pin
anlamsız olurdu. Panellerde rozet `points`/`edges` dolu ve `source` imzası
temiz olduğu için **gerçek** tarafına düşer (koşumla doğrulandı). Yer
tutucuyu yazan `orchestrator.run0` A2 sahipliği dışındadır ve
**dokunulmamıştır**; A1'e geçiş notu: `run0._generation_mesh` bu modüle
devredilmelidir (`export_aircraft_mesh(aircraft_def, generation=...)`).

### Determinizm

Aynı girdi → birebir aynı baytlar. Tüm floatlar 6 ondalığa yuvarlanır
(`-0.0`→`0.0`), blok sırası sabittir, çıktıda zaman/çevre bilgisi yoktur;
`sha256` payload'ın `sha256`sız kanonik halinden (`sort_keys`, sık ayraç,
`allow_nan=False`) hesaplanır → dosyadan bağımsız yeniden doğrulanabilir.

### Gerçek koşum kanıtı (`artifacts/a2_mesh_evidence/`, 18 Aralık 2026)

Zincir: Gen 0 stok F-16 (`AircraftDefinition.example()`) → Gen 1
`optimize_wing(impose_structural=True)` + `apply_optimized` (A2 gerçek
gradyan zinciri) → Gen 2 `evolve.apply_actions(wing.area, INCREASE, w=1.0)`:

| Nesil | b (m) | S (m²) | uç yarı-açıklığı (m) | kök kord (m) | mesh `sha256` |
|---|---|---|---|---|---|
| Gen 0 | 9.96 | 27.87 | **4.98** | 2.798 | `6c853214…53c12f2` |
| Gen 1 | **13.999998** | **29.651038** | **6.999999** | 2.118 | `2d002d2b…4d57f` |
| Gen 2 | 13.999998 | **30.244059** | 6.999999 | **2.160** | `dea05cf3…ebac04` |

- **Yayılan açıklık:** gen 0→1'de istasyon uçları ±4.98 → ±7.0'a açılır
  (+%40.56 span; optimize kanıtı README'deki yapısal-mod koşumuyla aynı:
  J %43.29↓, `n_limit` 2.810, MTOW_est 12053 kg); gen 1→2'de açıklık
  korunur, alan +%2 (evolve aksiyonu) kordu 2.118 → 2.160 büyütür.
- **Determinizm:** üç nesilde çift-koşum bayt-eşit (`byte_equal=true`),
  disk dosyası bellek-içi üretimle bayt-aynı, `sha256` alanı dosyadan
  yeniden hesaplanabilir (`reproducible=true`); varyant XML girişi de
  bayt-deterministiktir.
- **VLM çapraz doğrulama:** mesh istasyon düğümleri AeroSandbox
  `WingXSec` kök/uç koordinatlarıyla birebir (max hata ≤ 1e-6 m = yuvarlama
  tabanı); `analyze_wing` gerçek VLM koşuları mesh `aspect_ratio` ile
  eşleşir (gen0 AR 3.55944, gen1 AR 6.610222; cdi_base 0.001517 → 0.001254
  — 1/AR span kazancı fizikte de görünür).
- **Uçtan uca tüketici:** gerçek `timelapse.build.PlayerBuilder` ile
  snapshot kökü kurulup HTML üretildi (`preview_mesh_panel.html`): 3 neslin
  `mesh.points/edges` dolu, `meta.wing_span_m` 9.96/13.999998/13.999998,
  rozet mantığının birebir kopyası üçünde de "gerçek" diyor; run0 yer
  tutucusu aynı kuramda (karşılaştırma kaydı) yer tutucu çıkıyor.
  Ayrıntı: `mesh_evidence_summary.json` + `consumer_player_summary.json`.

### Kullanım

```python
from airframe import export_aircraft_mesh

mesh = export_aircraft_mesh(definition)          # AircraftDefinition | şema sözlüğü
mesh.write_json("artifacts/gen_001/aircraft_mesh.json")
print(mesh.payload["sha256"])

# Tier-2 varyant XML'inden (ölçüler <metrics>'ten; süpürme Gen 0 çapası):
mesh = export_aircraft_mesh(variant_xml="artifacts/gen_001/jsbsim/gen_variant.xml",
                            generation=1)
```

## Morfoloji Genleri ve Geri Beslemesi (B5 — `morph_genes` + `morph_step`)

W5 morfoloji genleri (kamber `camber`/`camber_pos`, kalınlık `thickness`, taper
`taper`, uç burulma `tip_twist_deg`) artık `AircraftDefinition`'ın opsiyonel
`morph_genes` alanında taşınır, JSBSim aero scaling'e ve mesh'e gerçek
hesapla geri beslenir. `contracts/*` şemalarına **dokunulmadı**.

### `AircraftDefinition.morph_genes` (opsiyonel, geriye uyumlu)

- Alan: `morph_genes: dict[str, float] | None = None` (`slots` dataclass).
- `None` (varsayılan) → `to_dict()` çıktısında `"morph_genes"` **yoktur**;
  `AircraftDefinition.example()` / `aircraft_def.example.json` çıktıları
  bayt-bayt önceki sürümle aynıdır.
- Doluysa `to_dict()` kanonik 5-gen sözlüğünü (`camber`, `camber_pos`,
  `thickness`, `taper`, `tip_twist_deg`) yazar; `from_dict()` opsiyonel okur
  ve eksik genleri `MorphGenes` varsayılanlarıyla tamamlar (0.0 / 0.4 / 0.12 /
  1.0 / 0.0). Dış sözlük kopyalanır (mutasyon tanımı etkilemez),
  `dataclasses.replace` çalışır.
- Doğrulama tek kaynak `MorphGenes` kurallarıdır: kamber `[0, 0.09]`,
  `camber_pos [0.20, 0.60]`, kalınlık `[0.05, 0.20]`, taper `[0.25, 1.0]`,
  uç burulma `[-10, 5]`; bilinmeyen anahtar, sayısal olmayan/bool/NaN/Inf
  değer veya sınır ihlali **`ValueError`** fırlatır.
- Şema uyumu: `aircraft_def.schema.json` top-level `additionalProperties`
  kısıtı taşımadığından `"morph_genes"` ek alanı `Draft202012Validator`'dan
  geçer; zorunlu alan listesi değişmedi. `morph_genes` dolu tanımlar
  `export_f16_variant`, `export_aircraft_mesh` ve `analyze_*` tarafından
  okunur; `morph_genes=None` tüm eski yolları birebir korur.

### `morph_step(definition, *, budget=6)` — deterministik nesil adımı

`airframe/morphology.py::morph_step` bir nesilde **küçük ve güvenli** bir
morfoloji adımı atar; rastgelelik yoktur (tohum sabit = 0; aynı girdi → aynı
tanım ve aynı rapor, yalnız `wall_s` ölçülen süredir). Başlangıç:
`definition.morph_genes` (yoksa `MorphGenes()` tabanı). İki gerçek objektif,
mevcut W5 yardımcılarıyla:

1. **Airfoil — NeuralFoil L/D (`airfoil_eval`, hedef CL=0.35):** adaylar
   sırayla `camber +0.01`, `thickness −0.01`, (kamber varsa) `camber_pos
   −0.05`; `AIRFOIL_BOUNDS` içinde en iyi L/D kazanır.
2. **Planform — VLM trim CDi + μ·eğilme (`_wing_cdi_trim` + `bend_index`,
   `J = CDi(CL=0.35) + 0.0013·bend_index`):** adaylar sırayla `taper −0.10`,
   `tip_twist −1.2°`, ikisi birlikte; `PLANFORM_BOUNDS` içinde en iyi J
   kazanır.

`budget` toplam aday değerlendirme tavanıdır (varsayılan 6 → 3 airfoil + 3
planform; taban ölçümleri sayılmaz). Aday yoksa/iyileşme yoksa bile **sıfır
adım atılmaz**: en iyi farklı aday ya da deterministik yedek nudge uygulanır
(`report["fallback"]`). Dönüş: `(yeni_tanim, rapor)` —
`dataclasses.replace(definition, morph_genes=...)` (diğer alanlar aynı) ve
rapor `{"before", "after", "delta", "wall_s", "method", "changed_genes",
"budget", "evaluations", "airfoil", "planform", "fallback"}`.

**İlk adım (Gen 0 tabanı, ölçüm):** `camber 0→0.01`, `thickness 0.12→0.12`,
`camber_pos 0.4→0.4`, `taper 1.0→0.9`, `tip_twist_deg 0→−1.2°`; airfoil
L/D `62.804→66.372`, planform `J 0.011764→0.011504` (`CDi 0.010464→0.010269`).
Süre: **ilk çağrı ~0.9 s** (NeuralFoil/AeroSandbox ısınması), sonraki
çağrılar **~0.07–0.08 s** (VLM/NeuralFoil ısındıktan ve önbellekler
dolduktan sonra); 30 epokluk zincirde 29 çağrı tipik olarak birkaç saniye
toplam ek yüktür.

### JSBSim aero scaling'e morf etkisi (`_patch_aero_scaling`)

`definition.morph_genes is None` → **mevcut davranış bayt-bayt aynı** (kimlik
kısa devresi dâhil; manifest'e ek alan yazılmaz). Doluysa gerçek hesaplar
(önbellekli: aynı genes+geometri → aynı sonuç) eklenir:

| Kaynak | Ölçüm | Uygulama |
|---|---|---|
| **NeuralFoil** (profil; Re=8e6, Mach=0.3, 65 AoA) | `ΔCD0 = CD0(genes) − CD0(BASE_GENES)`, `ΔCL0 = CL(α=0) farkı`, `ΔCLmax` | `cd0_offset += ΔCD0` |
| **VLM** yalın kanat (NACA 0012 planform profili, 2°/6° iki nokta, 8×5 panel) | `r_morph = CLα(taper, twist) / CLα(taban)`, `Δα0_VLM = α0(taper, twist) − α0(taban)`, `Δk = k − k_taban`, `ΔCDi`, `Cm0` | `cl_alpha_ratio *= r_morph`; `k_correction += Δk`; α kayması |
| Geometri (mevcut `analyze_wing`) | `cl_alpha_ratio_geom`, `cd0_offset_geom`, `k_correction_geom` | önceki formüller aynen |

Toplam formüller (`BASE_GENES` = NACA 0012, dikdörtgen, burulma 0):

```
cl_alpha_ratio   = (CLα_new_geom / CLα_ref_geom) · r_morph
alpha_axis_mult  = 1 / cl_alpha_ratio
cd0_offset       = (CD0_new_geom − CD0_ref_geom) + ΔCD0_NeuralFoil
k_correction     = (k_new_geom − k_ref_geom) + Δk_VLM
Δα0_tablo_rad    = Δα0_VLM + (−ΔCL0_NeuralFoil / (CLα_new_geom · r_morph))
LIFT α düğümü    : h_new = h_old · alpha_axis_mult + Δα0_tablo_rad   (CL değerleri korunur)
CDDh α düğümü    : h_new = h_old · alpha_axis_mult + Δα0_tablo_rad
CDDh hücresi     : CD_new = CD_old + cd0_offset + k_correction · CL_stock²
```

Manifest: `report["aero_scaling"]["morph_genes"]` (üst düzey kopya
`report["morph_genes"]`) → `genes`, `airfoil_name`, `before` (taban genler +
NeuralFoil/VLM ölçümleri), `after` (uygulanan genler + ölçümler), `delta`
(`cd0_neuralfoil`, `cl0_neuralfoil`, `cl_max_neuralfoil`,
`cl_alpha_ratio_vlm`, `alpha0_shift_deg_vlm`, `k_induced_vlm`,
`cdi_trim_vlm`, `cm0_vlm`, `camber_alpha0_shift_deg`, `alpha_axis_shift_rad/deg`),
`applied`, `method`, `notes`. `scale_factors` mevcut anahtarlara ek olarak
`alpha_axis_shift_rad` taşır; `verify_variant` tablo örneklerini yine kanıtlar.

**Örnek sayısal etki (Gen 0 geometri + `camber=0.02, camber_pos=0.4,
thickness=0.12, taper=0.7, tip_twist=-2.0°`, bu venv):**

| Kalem | Değer |
|---|---|
| `cl_alpha_ratio` / `alpha_axis_multiplier` | **1.046809** / **0.955284** |
| `cd0_offset` (NeuralFoil `ΔCD0`) | **+0.000334** |
| `cl0` / `clmax` NeuralFoil değişimi | **+0.2484** / **+0.1955** |
| `k_correction` (VLM `Δk`) / `ΔCDi` | **−0.001686** / **−0.0001628** |
| `Δα0_VLM` (washout, +burun yukarı trim) | **+0.865°** |
| kamber CL0 kayması `−ΔCL0/CLα` | **−4.108°** |
| Toplam α ekseni kayması | **−0.05660 rad = −3.243°** |
| `CLDh` α ilk/son düğüm | −0.175 → **−0.2238** · 0.785 → **0.6933** (CL değerleri aynı) |
| `CDDh` örnek hücre (α=0.349, δe=0) | 0.371 → **0.368597** |
| XML sha256 | morph'suz `a8399d77…` ≠ morph'lu `9b40e479…` (deterministik) |

`_wing_fit` önbelleği `analyze_wing` fit'ini geometri anahtarıyla saklar;
referans (Gen 0 çapası) süreçte bir kez koşar. Aynı tanım + kwargs → birebir
aynı XML baytları (iki üretim sha-eşit; `verify_variant=True`).

### Mesh'e morf etkisi (`export_aircraft_mesh`)

`definition.morph_genes` yoksa çıktı **bayt-bayt aynıdır** (Gen 0 mesh
sha256 pini `6c853214…53c12f2`, 28 düğüm / 38 segment). Doluysa:

- Kanat istasyon kordu `c_root = 2(S/b)/(1+taper)`, `c(f) = c_root·(1 −
  (1−taper)·f)`; uç kirişi `c_tip = taper·c_root` (alan korunur).
- Her istasyonun firar kenarı uç burulması `θ(f) = tip_twist_deg·f` kadar
  x–z düzleminde LE etrafında döner: `x_te = x_le − c·cos θ`,
  `z_te = −c·sin θ` (negatif twist = washout → TE yukarı; `θ=0` eski değer).
- `wing.taper_ratio`, `wing.twist_tip_deg`, `wing.stations[*].chord_m/
  twist_deg` (morph'lu istasyonlarda ek olarak dönmüş `x_te_m`/`z_te_m`),
  `wing.airfoil` (ör. `naca2412`), `meta.taper_ratio`,
  `meta.twist_tip_deg`, `meta.morph_genes` (kanonik 5-gen) güncellenir;
  `provenance` morph'lu temsili belgeler. Düğüm/segment topolojisi sabit
  kalır (28/38) — kamber/kalınlık tel kafeste ayrı kesit kalınlığı olarak
  değil, `wing.airfoil` adı + `meta.morph_genes` ile taşınır.
- Örnek (yukarıdaki genler): kök kord 3.291991 m → uç kord **2.304394 m**
  (=0.7×), uç TE z = **+0.080422 m**, mesh sha256 `127dd5ce…` ≠ morph'suz
  `6c853214…`; aynı girdi iki kez → aynı `points`/`sha256`.

### Dürüst sınırlar (B5)

- VLM **yalın kanattır** (gövde/kanat-kuyruk etkileşimi, dikey kuyruk yok);
  NeuralFoil **2B ampirik** profil tahminidir (Re=8e6, Mach=0.3 sabit) —
  mutlak CD0 değil, taban NACA 0012'ye göre **fark** kullanılır.
- Aero scaling'de 41 stok tablonun tamamı yeniden yazılmaz: yalnız LIFT
  α-eksenli tablolar + `CDDh` poları ölçeklenir/kaydırılır; `CDmach`,
  konfigürasyon artıkları, rotary türevler (`Cmq`, `CLq` vb.) ve FCS
  korunur. `Δα0` kaydırması doğrusal kaldırma varsayımıdır; kamber etkisi
  CL0 farkı üzerinden α eksenine katılır (ayrı `ΔCL` ofseti yazılmaz).
- Morph etkisi ısıtılmış VLM/NeuralFoil çağrılarıyla hesaplanır; ilk çağrı
  AeroSandbox/NeuralFoil import+ısınma maliyetini (~0.9–2.7 s) taşır,
  sonrası ~0.1–0.4 s'dir. `_WING_FIT_CACHE` ve `lru_cache`'ler modül ömürlü
  süreç-içi önbelleklerdir (girdi deterministik; sonuç aynı).
- `variant_xml` mesh girişi ve `export_f16_variant` jsbsim yolu morph'suz
  tanımlarda eski davranışı birebir korur; `morph_step` `aircraft_id`/
  `generation` alanlarını değiştirmez (nesil/kimlik yönetimi çağıranındır).

## Sınırlar

- **Sabit limit kutusu:** Geometri alanları (`wingspan_m`, `wing_area_m2`,
  `sweep_deg`, `tail_volume_ratio`, `gear_height_m`, `cg_fraction`,
  `control_surface_scale`) plan.md §2 karar 15'teki kutudan çıkamaz. Kutu
  sınırları donmuş sözleşme niteliğindedir; değişikliği yalnızca sürüm
  artışı + A1 onayı yapabilir (plan.md §14.4 kural 2).
- **Dönüşüm kapsamı:** `conversion` yalnızca kütle/CG/kimlik alanlarına
  dokunur; geometri korunur ve limit kutusu denetimi ayrı adımdadır.
  Dönüşüm sayıları (136/45/200 kg ve istasyonlar) first-pass'tir; Faz 1 XML
  moment analiziyle rafine edilir (docs/jet_model_scan.md §4 Risk 2).
- **AeroSandbox köprüsü kapsamı (`analyze_wing`/`sensitivity_check`):** ilk
  tur yalın kanattır — gövde/dikey kuyruk/motor yok, profil NACA0012;
  mutlak `cd0` "temel kanat profil direnci" olarak okunmalıdır. Tüm uçağa
  genişleme RCA-ağırlıklı çok-amaçlı optimizasyona aittir
  (`AirframeDesigner.optimize` stub); tek-amaçlı kanat çekirdeği
  `optimizer.py`'de gerçektir. Katsayılar sözleşme `wing_area_m2`
  referanslıdır (`s_ref`); ara temsiller (mesh, op noktası) çıktı sözlüğüne
  sızmaz — JSON-dönüştürülebilir düz sayılar.
- **Gradyan optimizasyon kapsamı (`optimizer.py`):** tasarım değişkenleri
  yalnız kanat açıklığı/alanıdır (süpürme/kamber/kuyruk kanat DV'si değil);
  hedef tek-amaçlı seyir verimliliğidir. Yalın mod
  (`impose_structural=False`, varsayılan) kütle geri-beslemesi olmadığından
  J kutu içinde monoton eğimlidir ve çözüm kutu üst (b, S) köşesine
  yakınsar — bu davranış bayt-uyumluluk için korunur ve docstring'de
  gerekçesiyle yazılıdır. Yapısal mod (`impose_structural=True`) kütle
  geri-beslemesi + max-G cezasıyla optimumu S-yönünde iç bölgeye çeker
  (koşumda S ≈ 29.65, n_limit ≈ 2.81); **açıklık (b) her iki modda da kutu
  üst sınırında kalır** — modelde span-bending kütle terimi yoktur ve
  CDi'nin 1/AR span avantajı her makul kanat-kütle kesrinden güçlüdür;
  span cezası Faz 3 devamıdır. max-G cezası feasiblity kapısı değildir
  (ceza-guided); CL_α bant kısıtı **doğrusallaştırılmış**tır (adım
  alt-problemi); aday seviyesinde tam bant feasiblity filtresiyle
  uygulanır.
- **Kapsam dışı:** "Kontrol" kök neden etiketleri A5'e aittir; bu modül
  yalnızca fiziksel etiketlere tepki verir (plan.md §4).
- **Aksiyon kapsamı (`evolve`):** `AUTOPILOT_GAIN`/`AUTOPILOT_STRUCTURE`
  aksiyonları A5'e, `MISSION_PROFILE` aksiyonları A3/A1'e aittir —
  `apply_actions` bunları gövdeye uygulamaz, `skipped` listesine gerekçesiyle
  düşer (sayıları nesil günlüğüne taşınır). `payload.margin_kg` için
  donmuş sözleşmede alan yoktur; alan eklemek yerine Faz 2+ karar beklenir.
  XML'de alan kanıtı Faz 1 patch kapsamındakiler için verilir (`metrics` +
  `mass_balance` + `ground_reactions` BOGEY gear z); aero tabloları için
  opt-in `aero_scaling=True` katmanı vardır (yukarıda; LIFT α-eksenli
  tablolar + CDDh polar ölçeklenir, 41 fonksiyonun tamamiyle yeniden
  yazımı Faz 3 devamı) — bakınız "Aksiyon → Gövde Uygulaması"
  kanıt tablosu.
- AeroSandbox ara temsilleri (mesh, aero model) sözleşme yapılarına
  sızdırılmaz; yalnızca snapshot'taki `aircraft_mesh.json` üzerinden dışa
  açılır (plan.md §8).
- **Mesh kapsamı (`mesh_export.py`):** kanat düğümleri gerçek VLM
  planformunun serileştirimidir; gövde omurgası/yatay kuyruk/dikey kuyruk
  F-16 referans orantılı **çizim kabuğudur** (VLM gövdeyi modellemez —
  fizik iddiası yok) ve fin/hstab geometrisi sözleşme kuyruk hacmiyle
  oranlanmaz (`tail_volume_ratio` yalnız kanıt alanı olarak taşınır).
  `variant_xml` yolu süpürme açısını XML'den okuyamaz (JSBSim `<metrics>`
  süpürme taşımaz) → Gen 0 çapası + `provenance.sweep_source` raporu;
  XML sayıları 4 ondalık yazıldığından tanımdan geri okunan ölçülerde
  ≤5e-4 bant sapması vardır. VLM çözücüsü koşturulmaz (tel kafes =
  geometri temsili; determinizm için ölçüm içermeyen yol bilinçli
  seçilmiştir). `orchestrator.run0` yer tutucusu A2 sahipliği dışında
  olduğundan değiştirilmedi — A1 geçiş kararına kadar snapshot paketlerindeki
  dosya yer tutucu olarak kalır; gerçek üretim bu modüldedir.

## Kurulum notu

`aerosandbox` **isteğe bağlıdır** ve bu depoda varsayılan olarak kurulmaz.
Çekirdek modüller (`definition`, `limit_box`, `designer.apply_limit_box`,
`conversion`, `xml_export` şablonları, `jsbsim_model_name`) onsuz tam
çalışır. Optimizasyon (Faz 3) gerektiğinde:

```bash
pip install -e ".[sim]"
```

**Durum (17 Aralık 2026):** aerosandbox bu venv'e kuruldu — Python 3.14.6'da
`pip install aerosandbox` tek komutla ve yalnız wheel'lerle (py3.14 uyumlu:
matplotlib 3.11.2 / pandas 3.1.2 / scipy 1.18.1 cp314; casadi 3.8.2
cp311-abi3) kuruldu, ``pip check`` temiz; ayrıntı ve gerçek VLM sayıları
yukarıda "AeroSandbox Köprüsü (Faz 3 Temeli)" bölümündedir. `[sim]` extra'sı
bundan bağımsız olarak isteğe bağlı kalır.

Parametrik XML üretimi (`locate_f16_xml` / `export_f16_variant`) için
jsbsim zorunludur; modüller onsuz da **import edilebilir**, ilgili
fonksiyonlar yalnızca çağrı anında jsbsim'i tembel import eder ve yoksa
`pip install -e '.[sim]'` ipuçlu Türkçe `ValueError` fırlatır.

`evolve.roundtrip_verify` de jsbsim'i tembel import eder; jsbsim yoksa
sözlük dönmeye devam eder (`jsbsim_loaded=False`, ayrıntıda kurulum ipucu)
— XML üretimi ve `verify_variant` kanıtı onsuz da tamdır, yalnız gerçek
`load_model` kanıtı eksik kalır. `apply_actions` ve `coverage_table`
jsbsim'e hiç ihtiyaç duymaz.

Import her zaman `airframe._lazy.require_aerosandbox()` / `require_casadi()`
üzerinden yapılır; modül düzeyinde aerosandbox/casadi importu yasaktır
(kural 4).

## W9-A: morf öneri döngüsü (`morph_step(..., proposal=...)`)

W9 zincirinde her aday aynı `morph_step` adımını (camber 0→0,01 + taper 0,9 +
twist −1,2°) alıyordu; ölçüm (gen0, 8 senaryo, iniş ek süresi dâhil) hangi
genin etkili olduğunu ayırdı:

| Gen değişimi | 8 senaryo sonucu | Temas t aralığı |
|---|---|---|
| morph yok (taban) | 6 full / 2 partial | 758,3–775,8 sn |
| **yalnız planform** (taper 0,9 + twist −1,2°) | **7 full / 1 partial** | 744,9–761,9 sn |
| yalnız camber 0,01 (ΔCL0≈+0,12) | 6 partial / 2 failure (temas yok) | — |
| yalnız twist −1,2° | 3 full / 1 partial / 4 failure | — |
| yalnız taper 0,9 | 6 full / 2 partial | 758,2–774,8 sn |
| tam `auto` (camber + planform) | 6 partial / 2 failure (temas yok) | — |

Camber 0,01 sabit görev çizelgesinde uçağı fazla süzüyor (760 sn'de 3.434 ft
AGL); planform adımı ise inişi iyileştiriyor. Bu yüzden `morph_step` artık
`proposal: str = "auto"` alır (varsayılan **auto = eski davranış birebir**):

- `"auto"` — airfoil (NeuralFoil L/D) + planform (VLM J), eski tam adım.
- `"planform"` — yalnız planform (taper −0,10, twist −1,2°); airfoil genleri
  sabit.
- `"airfoil"` — yalnız airfoil (camber +0,01 / kalınlık); planform sabit.
- Rapor `"proposal"` alanını taşır; geçersiz öneri `ValueError`.

`MORPH_PROPOSAL_CYCLE = ("planform", "planform", "auto")` ve
`morph_proposal_for_round(round_index)` → `evolve_generation` morf turunu
`target_generation − 1` ile seçer (gen_001 planform, gen_002 planform,
gen_003 auto, ...). W9b probe: gen_001 (planform) %100 full ile şampiyon
oldu; taper 0,8 (ikinci planform adımı) ve camber'li adaylar daha kötü
çıktı (3/8 full) ve korundu → morf evrimi tek adımda optimumu bulur, sonraki
adımlar keşif olarak denenir.

## W9-B2 notu: `apply_actions(step_scale=)` ve gradyan bacağı

- `apply_actions(definition, actions, *, limit_box=..., step_scale=1.0)`:
  `signed_step = yön × weight × step_fraction × step_scale`; `step_scale`
  bandı `[0.25, 4.0]`, adım tavanı ±%40 (dışı `ValueError`).
- `GRADIENT_WING_TARGETS = {"wing.area", "wing.structural_margin"}`:
  `evolve_generation` bu hedeflerden biri gelince `optimize_wing` gradyan
  bacağını çağırır (`wing.structural_margin` → `impose_structural=True`);
  sonuç `fate="applied_gradient"` olarak raporlanır, `actions_gradient`
  sayacı ve `airframe_changed_fields` güncellenir. `apply_actions` doğrudan
  yazmadığı `wing.structural_margin` için `coverage_table` satırı "apply
  (gradyan yolu)" der; `payload.margin_kg` pending'dir.
- `apply_actions` `fate` alanı `applied` / `clamped` / `skipped` /
  `applied_gradient` değerlerini alır.

## Sahiplik

- Yazma hakkı: yalnızca A2 (plan.md §14.2, `contracts/OWNERSHIP.toml` → `a2 = ["airframe/*"]`).
- Üretilen sözleşme dosyaları: `artifacts/gen_NNN/aircraft_def.json`, `aircraft.xml`, `aircraft_mesh.json`.
- Tüketilen sözleşme dosyaları: `metrics.json`, `rca_report.json` (A7 çıktısı, salt okunur).
