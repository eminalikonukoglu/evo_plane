"""A2 — Gövde (AeroSandbox) paketi (plan.md §14.1 A2 satırı).

Jet modelinin yeniden-parametreleştirilmesi, gradyan-tabanlı optimizasyon ve
JSBSim XML + mesh üretimi. Ürettikleri: ``aircraft_def.json``, ``aircraft.xml``,
``aircraft_mesh.json``; tükettikleri: ``metrics.json``, ``rca_report.json``
(plan.md §14.1). Geometri kısıtları sabit limit kutusudur (plan.md §2
kararlar 14–15).

Modüller:

- ``definition``: sözleşme veri modelleri (``AircraftDefinition`` ve altı).
- ``limit_box``: sabit geometri limit kutusu (``LimitBox``).
- ``designer``: optimizasyon kabuğu (Faz 3 stub) + ``apply_limit_box``.
- ``conversion``: F-16 → F-16U insansızlaştırma dönüşüm hattı (plan.md §2
  karar 29, §5 Gen 1): ``ConversionSpec``, ``convert``, ``compare``.
- ``xml_export``: Faz 1 parametrik JSBSim XML üreticisi (gerçek üretim:
  ``locate_f16_xml`` + ``export_f16_variant`` + ``verify_variant``), stub
  ``export_jsbsim_xml`` + ``jsbsim_model_name`` + kütle-denge/reset payload
  XML şablonları.
- ``_lazy``: AeroSandbox tembel import yardımcısı (kurulu olsa da olmasa da
  çekirdek modüller import edilebilir kalır).

Sahiplik: A2 (plan.md §14.2) — yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

from .conversion import ConversionSpec, compare, convert
from .definition import AircraftDefinition, Engine, Geometry, Mass
from .designer import AirframeDesigner, apply_limit_box
from .limit_box import DEFAULT_LIMIT_BOX, LimitBox
from .xml_export import (
    export_f16_variant,
    export_jsbsim_xml,
    jsbsim_model_name,
    locate_f16_xml,
    mass_balance_xml,
    reset_payload_xml,
    verify_variant,
)

__all__ = [
    "DEFAULT_LIMIT_BOX",
    "AircraftDefinition",
    "AirframeDesigner",
    "ConversionSpec",
    "Engine",
    "Geometry",
    "LimitBox",
    "Mass",
    "apply_limit_box",
    "compare",
    "convert",
    "export_f16_variant",
    "export_jsbsim_xml",
    "jsbsim_model_name",
    "locate_f16_xml",
    "mass_balance_xml",
    "reset_payload_xml",
    "verify_variant",
]
