# airframe — A2 (Gövde / AeroSandbox)

plan.md §14.1 A2 satırı: jet modelinin yeniden-parametreleştirilmesi,
gradyan-tabanlı optimizasyon ve XML + mesh üretimi.

## Rol

| Bileşen | Durum | Açıklama |
|---|---|---|
| `definition.py` | ✅ gerçek | `aircraft_def.schema.json` v1.0.0 ile birebir `AircraftDefinition` (+ `Geometry` / `Mass` / `Engine`); `example()`, `to_dict()` (None alanları dışlar), `from_dict()` (eksik alan → Türkçe KeyError), şema-sözlük erişimi `d["mass"]["empty_kg"]`, `validate_limits()`. |
| `conversion.py` | ✅ gerçek | F-16 → F-16U insansızlaştırma hattı (plan.md §2 karar 29, §5 Gen 1): `ConversionSpec`, `validate_spec`, `convert` (kütle + CG station moment dengesi, MAC kesri), `compare`, gömülü Gen 0 F-16 referansı (`F16_GEN0_SOURCE`). |
| `limit_box.py` | ✅ gerçek | Sabit geometri limit kutusu (plan.md §2 karar 15) + `clamp()` (düz/iç içe sözlük, girdiyi değiştirmez). |
| `designer.py` | ✅/ stub | `apply_limit_box()` gerçek ve bugün kullanılabilir; `AirframeDesigner.optimize()` Faz 3 stub'ı (NotImplementedError; docstring'de algoritma anahattı). |
| `xml_export.py` | ✅/ stub | `jsbsim_model_name()`, `mass_balance_xml()` ve `reset_payload_xml()` gerçek; `export_jsbsim_xml()` Faz 1 stub'ı (docstring'de hedef `fdm_config` yapısı: metrics / aerodynamics / flight_control / propulsion). |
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
xml = mass_balance_xml(
    empty_mass_kg=f16u_p.mass.empty_kg, cg_x_m=5.0,
    inertia_ixx=21400.0, inertia_iyy=111000.0, inertia_izz=126000.0,
    inertia_ixz=-1500.0,          # örnek değerler; kesinler f16.xml'den parse
    avionics_mass_kg=45.0, payload_mass_kg=200.0,
)
print(xml)
```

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
- **Kapsam dışı:** "Kontrol" kök neden etiketleri A5'e aittir; bu modül
  yalnızca fiziksel etiketlere tepki verir (plan.md §4).
- AeroSandbox ara temsilleri (mesh, aero model) sözleşme yapılarına
  sızdırılmaz; yalnızca snapshot'taki `aircraft_mesh.json` üzerinden dışa
  açılır (plan.md §8).

## Kurulum notu

`aerosandbox` **isteğe bağlıdır** ve bu depoda varsayılan olarak kurulmaz.
Çekirdek modüller (`definition`, `limit_box`, `designer.apply_limit_box`,
`conversion`, `xml_export` şablonları, `jsbsim_model_name`) onsuz tam
çalışır. Optimizasyon (Faz 3) gerektiğinde:

```bash
pip install -e ".[sim]"
```

Import her zaman `airframe._lazy.require_aerosandbox()` üzerinden yapılır;
modül düzeyinde aerosandbox importu yasaktır (kural 4).

## Sahiplik

- Yazma hakkı: yalnızca A2 (plan.md §14.2, `contracts/OWNERSHIP.toml` → `a2 = ["airframe/*"]`).
- Üretilen sözleşme dosyaları: `artifacts/gen_NNN/aircraft_def.json`, `aircraft.xml`, `aircraft_mesh.json`.
- Tüketilen sözleşme dosyaları: `metrics.json`, `rca_report.json` (A7 çıktısı, salt okunur).
