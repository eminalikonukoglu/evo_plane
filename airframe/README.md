# airframe — A2 (Gövde / AeroSandbox)

plan.md §14.1 A2 satırı: jet modelinin yeniden-parametreleştirilmesi,
gradyan-tabanlı optimizasyon ve XML + mesh üretimi.

## Rol

| Bileşen | Durum | Açıklama |
|---|---|---|
| `definition.py` | ✅ gerçek | `aircraft_def.schema.json` v1.0.0 ile birebir `AircraftDefinition` (+ `Geometry` / `Mass` / `Engine`); `example()`, `to_dict()` (None alanları dışlar), `from_dict()` (eksik alan → Türkçe KeyError), `validate_limits()`. |
| `limit_box.py` | ✅ gerçek | Sabit geometri limit kutusu (plan.md §2 karar 15) + `clamp()` (düz/iç içe sözlük, girdiyi değiştirmez). |
| `designer.py` | ✅/ stub | `apply_limit_box()` gerçek ve bugün kullanılabilir; `AirframeDesigner.optimize()` Faz 3 stub'ı (NotImplementedError; docstring'de algoritma anahattı). |
| `xml_export.py` | ✅/ stub | `jsbsim_model_name()` gerçek; `export_jsbsim_xml()` Faz 1 stub'ı (docstring'de hedef `fdm_config` yapısı: metrics / aerodynamics / flight_control / propulsion). |
| `_lazy.py` | ✅ gerçek | `require_aerosandbox()` tembel import; aerosandbox yoksa `"pip install -e '.[sim]'"` yönlendirmeli Türkçe ImportError. |

## Sınırlar

- **Sabit limit kutusu:** Geometri alanları (`wingspan_m`, `wing_area_m2`,
  `sweep_deg`, `tail_volume_ratio`, `gear_height_m`, `cg_fraction`,
  `control_surface_scale`) plan.md §2 karar 15'teki kutudan çıkamaz. Kutu
  sınırları donmuş sözleşme niteliğindedir; değişikliği yalnızca sürüm
  artışı + A1 onayı yapabilir (plan.md §14.4 kural 2).
- **Kapsam dışı:** "Kontrol" kök neden etiketleri A5'e aittir; bu modül
  yalnızca fiziksel etiketlere tepki verir (plan.md §4).
- AeroSandbox ara temsilleri (mesh, aero model) sözleşme yapılarına sızdırılmaz;
  yalnızca snapshot'taki `aircraft_mesh.json` üzerinden dışa açılır (plan.md §8).

## Kurulum notu

`aerosandbox` **isteğe bağlıdır** ve bu depoda varsayılan olarak kurulmaz.
Çekirdek modüller (`definition`, `limit_box`, `designer.apply_limit_box`,
`jsbsim_model_name`) onsuz tam çalışır. Optimizasyon (Faz 3) gerektiğinde:

```bash
pip install -e ".[sim]"
```

Import her zaman `airframe._lazy.require_aerosandbox()` üzerinden yapılır;
modül düzeyinde aerosandbox importu yasaktır (kural 4).

## Sahiplik

- Yazma hakkı: yalnızca A2 (plan.md §14.2, `contracts/OWNERSHIP.toml` → `a2 = ["airframe/*"]`).
- Üretilen sözleşme dosyaları: `artifacts/gen_NNN/aircraft_def.json`, `aircraft.xml`, `aircraft_mesh.json`.
- Tüketilen sözleşme dosyaları: `metrics.json`, `rca_report.json` (A7 çıktısı, salt okunur).
