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
| `xml_export.py` | ✅ gerçek | **Faz 1 parametrik üretici (scan §5 madde 2):** `locate_f16_xml()` (kurulu jsbsim paketinden gerçek f16.xml) + `export_f16_variant()` (gerçek üretim: metrics/mass_balance patch, self-contained dizin, reset00 türevi reset, sha256 manifest, deterministik baytlar) + `verify_variant()` (well-formed + imza + patch kanıtı). `jsbsim_model_name()`, `mass_balance_xml()` ve `reset_payload_xml()` şablonları gerçek; `export_jsbsim_xml()` (sıfırdan üretim) hâlâ Faz 1 stub'ı. |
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
        │             Pilot pointmass'ı kaldırılır (kütle empty_kg'ye gömülü)
        │             motor/tank/gear/FCS/aero/atalet: AYNEN KORUNUR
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
                                        #  emptywt, CG-x, CG-z telafisi)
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
- **Patch kapsamı (Faz 1):** yalnız `metrics` (wingarea/wingspan/chord) ve
  `mass_balance` (emptywt/CG/pointmass). Aero tabloları, FCS, iniş takımı,
  tanklar ve atalet değerleri aynen korunur — parametrik bağlanmaları
  Faz 2'de (scan §5 madde 2'nin devamı). Motor itkisi uçak XML'inde değil
  `engine/F100-PW-229.xml`'de olduğu için korunur ve raporlanır.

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

Parametrik XML üretimi (`locate_f16_xml` / `export_f16_variant`) için
jsbsim zorunludur; modüller onsuz da **import edilebilir**, ilgili
fonksiyonlar yalnızca çağrı anında jsbsim'i tembel import eder ve yoksa
`pip install -e '.[sim]'` ipuçlu Türkçe `ValueError` fırlatır.

Import her zaman `airframe._lazy.require_aerosandbox()` üzerinden yapılır;
modül düzeyinde aerosandbox importu yasaktır (kural 4).

## Sahiplik

- Yazma hakkı: yalnızca A2 (plan.md §14.2, `contracts/OWNERSHIP.toml` → `a2 = ["airframe/*"]`).
- Üretilen sözleşme dosyaları: `artifacts/gen_NNN/aircraft_def.json`, `aircraft.xml`, `aircraft_mesh.json`.
- Tüketilen sözleşme dosyaları: `metrics.json`, `rca_report.json` (A7 çıktısı, salt okunur).
