"""A2 — Gövde (AeroSandbox) paketi (plan.md §14.1 A2 satırı).

Jet modelinin yeniden-parametreleştirilmesi, gradyan-tabanlı optimizasyon ve
JSBSim XML + mesh üretimi. Ürettikleri: ``aircraft_def.json``, ``aircraft.xml``,
``aircraft_mesh.json``; tükettikleri: ``metrics.json``, ``rca_report.json``
(plan.md §14.1). Geometri kısıtları sabit limit kutusudur (plan.md §2
kararlar 14–15).

Modüller:

- ``definition``: sözleşme veri modelleri (``AircraftDefinition`` ve altı).
- ``limit_box``: sabit geometri limit kutusu (``LimitBox``).
- ``designer``: AeroSandbox köprüsü — ``analyze_wing`` (gerçek VLM analizi,
  iki AoA noktası: CL_α/CL0/CD0/indüklenmiş direnç) + ``sensitivity_check``
  (kanat alanı ±%2 evrim adımının VLM duyarlılık kanıtı) + ``apply_limit_box``;
  ``AirframeDesigner.optimize()`` RCA→gövde tam döngüsü (etiket → ağırlık →
  ``optimize_wing`` → ``apply_optimized``; boş/etkisiz RCA'da eski stub
  sinyali birebir korunur — W4 planı §2d).
- ``optimizer``: Faz 3 gradyan kanat optimizasyonu (plan.md §7 adım 1) —
  ``objective``/``objective_report`` (seyir verimliliği: J = CDi(CL_cruise) +
  ε·CD0), ``optimize_wing`` (VLM-in-the-loop projeksiyonlu gradyan döngüsü,
  casadi opti adım alt-problemi, sabit limit kutusu) + ``apply_optimized``
  (direkt tanım yazımı + kutu onayı).
- ``conversion``: F-16 → F-16U insansızlaştırma dönüşüm hattı (plan.md §2
  karar 29, §5 Gen 1): ``ConversionSpec``, ``convert``, ``compare``.
- ``xml_export``: Faz 1 parametrik JSBSim XML üreticisi (gerçek üretim:
  ``locate_f16_xml`` + ``export_f16_variant`` + ``verify_variant``), motor
  itki kapısı (``export_engine_patch``/``EnginePatchResult`` — Faz 2),
  stub ``export_jsbsim_xml`` + ``jsbsim_model_name`` + kütle-denge/reset
  payload XML şablonları.
- ``evolve``: Faz 2 aksiyon uygulama katmanı (plan.md §4/§7 zincirinin gövde
  tarafı): A7 ``EvolutionAction``'larını tanıma uygular (``apply_actions``),
  hedef kapsamını raporlar (``ACTION_TARGET_MAP``, ``ENGINE_TARGET_MAP``,
  ``coverage_table``) ve JSBSim XML geri-dönüşümünü kanıtlar
  (``roundtrip_verify``).
- ``mesh_export``: per-nesil gerçek geometri mesh export'u —
  ``export_aircraft_mesh`` sözleşme tanımından (ya da varyant XML'inden)
  gerçek VLM kanat planformunun + gövde omurgasının tel kafesini üretir
  (``points``/``edges`` birincil; ``nodes``/``segments`` şema-uyum takma
  adları; deterministik ``sha256``) ve ``aircraft_mesh.json`` halkasını
  gerçek üreticiye bağlar (yer tutucu ``orchestrator.run0`` yazıcısının
  yerine A2 kanıtı).
- ``_lazy``: AeroSandbox tembel import yardımcısı (kurulu olsa da olmasa da
  çekirdek modüller import edilebilir kalır).

Sahiplik: A2 (plan.md §14.2) — yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

from .conversion import ConversionSpec, compare, convert
from .definition import AircraftDefinition, Engine, Geometry, Mass
from .designer import (
    AirframeDesigner,
    RcaOptimizeResult,
    analyze_wing,
    apply_limit_box,
    sensitivity_check,
)
from .evolve import (
    ACTION_TARGET_MAP,
    ENGINE_TARGET_MAP,
    AppliedAction,
    ApplyResult,
    ClampedAction,
    SkippedAction,
    TargetSpec,
    apply_actions,
    coverage_table,
    roundtrip_verify,
)
from .limit_box import DEFAULT_LIMIT_BOX, LimitBox
from .mesh_export import MeshExport, export_aircraft_mesh
from .optimizer import (
    ApplyOptimizedResult,
    ClampedField,
    FieldChange,
    OptimizeResult,
    apply_optimized,
    objective,
    objective_report,
    optimize_wing,
)
from .xml_export import (
    EnginePatchResult,
    export_engine_patch,
    export_f16_variant,
    export_jsbsim_xml,
    jsbsim_model_name,
    locate_f16_xml,
    mass_balance_xml,
    reset_payload_xml,
    verify_variant,
)

__all__ = [
    "ACTION_TARGET_MAP",
    "DEFAULT_LIMIT_BOX",
    "ENGINE_TARGET_MAP",
    "AircraftDefinition",
    "AirframeDesigner",
    "AppliedAction",
    "ApplyOptimizedResult",
    "ApplyResult",
    "ClampedAction",
    "ClampedField",
    "ConversionSpec",
    "Engine",
    "EnginePatchResult",
    "FieldChange",
    "Geometry",
    "LimitBox",
    "Mass",
    "MeshExport",
    "OptimizeResult",
    "RcaOptimizeResult",
    "SkippedAction",
    "TargetSpec",
    "analyze_wing",
    "apply_actions",
    "apply_limit_box",
    "apply_optimized",
    "compare",
    "convert",
    "coverage_table",
    "export_aircraft_mesh",
    "export_engine_patch",
    "export_f16_variant",
    "export_jsbsim_xml",
    "jsbsim_model_name",
    "locate_f16_xml",
    "mass_balance_xml",
    "objective",
    "objective_report",
    "optimize_wing",
    "reset_payload_xml",
    "roundtrip_verify",
    "sensitivity_check",
    "verify_variant",
]
