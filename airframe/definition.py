"""Gövde tanım veri modelleri — A2 (Gövde / AeroSandbox).

``contracts/schemas/aircraft_def.schema.json`` (plan.md §14.3 madde 1) alan
adlarıyla birebir eşleşen düz veri sınıfları. Bu tanım A2 tarafından üretilir
(``aircraft_def.json``) ve A4 (JSBSim Koşumcu) ile A6 (PX4 SITL Katmanı)
tarafından tüketilir (plan.md §14.1).

Yapı bilinçli olarak düzdür: AeroSandbox ara temsilleri (mesh, aero model)
buraya sızdırılmaz; onlar Faz 3 optimizasyonunun iç durumunda kalır ve yalnız
snapshot'taki ``aircraft_mesh.json`` üzerinden dışa açılır (plan.md §8).

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from typing import Any

from .limit_box import LimitBox

__all__ = ["AircraftDefinition", "Engine", "Geometry", "Mass"]

_ENGINE_TYPES: tuple[str, ...] = ("turbofan", "turbojet", "piston")
# Şema enum'u ile birebir: aircraft_def.schema.json → engine.type.


def _normalize_morph_genes(raw: Any) -> dict[str, float]:
    """Opsiyonel ``morph_genes`` sözlüğünü doğrular ve kanonik 5-gen sözlüğüne çevirir.

    Tek doğruluk kaynağı ``airframe.morphology.MorphGenes`` sınırlarıdır (kamber
    0–0.09, ``camber_pos`` 0.20–0.60, kalınlık 0.05–0.20, taper 0.25–1.0, uç
    burulma −10..5°). Eksik genler ``MorphGenes`` varsayılanlarıyla tamamlanır;
    bilinmeyen anahtar, sayısal olmayan/sonsuz değer ya da sınır ihlali
    ``ValueError`` fırlatır. Import tembel yapılır: ``morph_genes is None``
    (varsayılan) çekirdek tanımı numpy'ye bağımlı kılmaz.
    """
    if not isinstance(raw, dict):
        raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz morph_genes → ValueError
            f"morph_genes sözlük ya da None olmalı; gelen: {type(raw).__name__}"
        )
    try:
        from .morphology import MORPH_GENE_KEYS, MorphGenes
    except ImportError as exc:  # pragma: no cover — numpy/sim bağımlılığı eksikse
        raise ValueError(f"morph_genes doğrulanamadı (morphology import): {exc}") from exc
    unknown = sorted(str(key) for key in raw if key not in MORPH_GENE_KEYS)
    if unknown:
        raise ValueError(
            f"morph_genes bilinmeyen anahtar içeriyor: {unknown}; geçerli: {MORPH_GENE_KEYS}"
        )
    values: dict[str, float] = {}
    for key in MORPH_GENE_KEYS:
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz morph_genes → ValueError
                f"morph_genes.{key} sayısal olmalı: {value!r}"
            )
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"morph_genes.{key} sonlu olmalı: {value!r}")
        values[key] = number
    try:
        genes = MorphGenes(**values)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"morph_genes geçersiz: {exc}") from exc
    return {key: float(getattr(genes, key)) for key in MORPH_GENE_KEYS}


@dataclass(slots=True, kw_only=True)
class Geometry:
    """Aerodinamik geometri parametreleri (şema: ``geometry`` alt nesnesi).

    plan.md §2 karar 14: evrimleşecek geometrilerin birebir karşılığıdır.
    ``cg_fraction`` ve ``control_surface_scale`` şemada opsiyoneldir; sözleşme
    uyumu için ``None`` olduklarında serileştirmeden dışlanırlar.
    """

    wingspan_m: float
    wing_area_m2: float
    sweep_deg: float
    tail_volume_ratio: float
    gear_height_m: float
    cg_fraction: float | None = None
    control_surface_scale: float | None = None

    def __post_init__(self) -> None:
        """Şemanın pozitiflik koşullarını (exclusiveMinimum: 0) doğrular."""
        for name in ("wingspan_m", "wing_area_m2", "tail_volume_ratio", "gear_height_m"):
            value = float(getattr(self, name))
            if value <= 0.0:
                raise ValueError(f"geometry.{name} pozitif olmalı: {value}")
        if self.cg_fraction is not None and not 0.0 <= self.cg_fraction <= 1.0:
            raise ValueError(
                "geometry.cg_fraction MAC üzerinde [0, 1] aralığında olmalı: "
                f"{self.cg_fraction}"
            )
        if self.control_surface_scale is not None and self.control_surface_scale <= 0.0:
            raise ValueError(
                f"geometry.control_surface_scale pozitif olmalı: {self.control_surface_scale}"
            )


@dataclass(slots=True, kw_only=True)
class Mass:
    """Kütle modeli (şema: ``mass`` alt nesnesi).

    plan.md §2 karar 6: MTOW + %20 aşırı yük senaryoları tüketici tarafta
    (A3 senaryo havuzu) ``mass_kg`` ile bağlanır; burada yalnızca boş ağırlık
    ve MTOW saklanır.
    """

    empty_kg: float
    mtow_kg: float

    def __post_init__(self) -> None:
        """Pozitiflik ve empty ≤ MTOW koşulunu doğrular."""
        if self.empty_kg <= 0.0:
            raise ValueError(f"mass.empty_kg pozitif olmalı: {self.empty_kg}")
        if self.mtow_kg <= 0.0:
            raise ValueError(f"mass.mtow_kg pozitif olmalı: {self.mtow_kg}")
        if self.empty_kg > self.mtow_kg:
            raise ValueError(
                f"mass.empty_kg, mtow_kg'den büyük olamaz: {self.empty_kg} > {self.mtow_kg}"
            )


@dataclass(slots=True, kw_only=True)
class Engine:
    """Motor tanımı (şema: ``engine`` alt nesnesi).

    A3 arıza üreticisi, motor arızası senaryolarını bu yapıyla eşleştirir
    (plan.md §2 karar 4).

    ``spool_tau_s`` ve ``sfc_scale`` **sözleşme alanı DEĞİLDİR** (donmuş
    ``aircraft_def.schema.json`` v1.0.0'a eklenmez — plan.md §14.3): A2'nin
    itki kapısı için içsel evrim kollarıdır ve ``base_model`` gibi davranır —
    ``to_dict`` çıktısına dahil edilmez, ``from_dict`` varsa okur. ``None``
    değer "Gen 0 baseline" demektir:

    * ``spool_tau_s``: N2 spool zaman ölçeği (sn; ``None`` = stok F100
      ``bypassratio=0.4`` davranışı). ``xml_export.spool_tau_from_bypass_ratio``
      ile motor XML'inin ``<bypassratio>`` alanına çevrilir (ölçülmüş JSBSim
      1.3.3 spool yasası; ``airframe/xml_export.py`` engine-patch bölümü).
    * ``sfc_scale``: yakıt özgül tüketim ölçeği (``None`` = 1.0; motor XML'inin
      ``<tsfc>``/``<atsfc>`` değerlerine çarpan olarak yazılır).
    """

    type: str
    count: int
    max_thrust_n: float
    spool_tau_s: float | None = None
    sfc_scale: float | None = None

    def __post_init__(self) -> None:
        """Motor türü söz dağarcığını ve pozitiflik koşullarını doğrular."""
        if self.type not in _ENGINE_TYPES:
            raise ValueError(
                f"engine.type {self.type!r} değil; geçerli türler: {_ENGINE_TYPES}"
            )
        if self.count < 1:
            raise ValueError(f"engine.count en az 1 olmalı: {self.count}")
        if self.max_thrust_n <= 0.0:
            raise ValueError(f"engine.max_thrust_n pozitif olmalı: {self.max_thrust_n}")
        for name in ("spool_tau_s", "sfc_scale"):
            value = getattr(self, name)
            if value is not None and value <= 0.0:
                raise ValueError(f"engine.{name} None ya da pozitif olmalı: {value}")


@dataclass(slots=True, kw_only=True)
class AircraftDefinition:
    """Parametrik gövde tanımı (A2 → A4/A6 sözleşme kaydı).

    Alanlar ``aircraft_def.schema.json`` v1.0.0 ile birebir eşleşir;
    ``base_model`` ve ``engine.spool_tau_s`` / ``engine.sfc_scale`` sözleşmede
    tanımlı olmayan A2 içi bilgidir (geometrinin hangi JSBSim baz modelinden
    yeniden-parametreleştirildiği ve motorun evrim kolları, plan.md §4)
    ve ``to_dict`` çıktısına dahil edilmez.

    ``morph_genes`` (opsiyonel, ``None`` = eski davranış): W5 morfoloji genleri
    (``camber``, ``camber_pos``, ``thickness``, ``taper``, ``tip_twist_deg``;
    sınırlar ``airframe.morphology.MorphGenes`` kurallarıdır). Şema
    ``additionalProperties`` kısıtı taşımadığı için ek alan şemayı kırmadan
    geçer; yalnız ``None`` değilken ``to_dict`` çıktısına yazılır — böylece
    mevcut varsayılan tanım/örnek/çıktılar bayt-bayt aynı kalır. Verilen
    anahtarlar ``MorphGenes`` varsayılanlarıyla kanonik 5-gen sözlüğüne
    tamamlanır (kopya; dış sözlük mutasyonu tanımı etkilemez).

    Raises:
        ValueError: Alanlar şema koşullarını (pozitiflik, enum, empty ≤ MTOW)
            ya da ``morph_genes`` kurallarını ihlal ederse.
    """

    aircraft_id: str
    generation: int
    geometry: Geometry
    mass: Mass
    engine: Engine
    base_model: str = ""
    morph_genes: dict[str, float] | None = None

    def __post_init__(self) -> None:
        """Kimlik alanlarını ve opsiyonel morfoloji genlerini doğrular."""
        if not self.aircraft_id:
            raise ValueError("aircraft_id boş olamaz (şema minLength: 1)")
        if self.generation < 0:
            raise ValueError(f"generation 0 veya daha büyük olmalı: {self.generation}")
        if self.morph_genes is not None:
            self.morph_genes = _normalize_morph_genes(self.morph_genes)

    @classmethod
    def example(cls) -> AircraftDefinition:
        """Sözleşme örneğiyle birebir temsili F-16 sınıfı tanım döndürür.

        Değerler ``contracts/examples/aircraft_def.example.json`` ile aynıdır
        (plan.md §2 karar 1: önerilen başlangıç adayı F-16 sınıfı jet).
        """
        return cls(
            aircraft_id="jet_f16class_g000",
            generation=0,
            base_model="f16",
            geometry=Geometry(
                wingspan_m=9.96,
                wing_area_m2=27.87,
                sweep_deg=40.0,
                tail_volume_ratio=0.72,
                gear_height_m=2.05,
                cg_fraction=0.31,
                control_surface_scale=1.0,
            ),
            mass=Mass(empty_kg=6400.0, mtow_kg=12000.0),
            engine=Engine(type="turbofan", count=2, max_thrust_n=76000.0),
        )

    def to_dict(self) -> dict[str, Any]:
        """Sözleşme alan adlarıyla birebir sözlük döndürür.

        ``None`` alanlar dışlanır (jsonschema opsiyonel alan uyumu);
        ``base_model`` sözleşme alanı olmadığı için çıktıda yer almaz.
        ``morph_genes`` yalnız ``None`` değilken (kanonik 5-gen kopyası olarak)
        yazılır — ``None`` iken çıktı önceki sürümle bayt-bayt aynıdır.
        """
        payload: dict[str, Any] = {
            "aircraft_id": self.aircraft_id,
            "generation": self.generation,
            "geometry": {
                name: getattr(self.geometry, name)
                for name in ("wingspan_m", "wing_area_m2", "sweep_deg",
                             "tail_volume_ratio", "gear_height_m",
                             "cg_fraction", "control_surface_scale")
                if getattr(self.geometry, name) is not None
            },
            "mass": {
                "empty_kg": self.mass.empty_kg,
                "mtow_kg": self.mass.mtow_kg,
            },
            "engine": {
                "type": self.engine.type,
                "count": self.engine.count,
                "max_thrust_n": self.engine.max_thrust_n,
            },
        }
        if self.morph_genes is not None:
            payload["morph_genes"] = dict(self.morph_genes)
        return payload

    def __getitem__(self, key: str) -> Any:
        """Şema sözlüğü tarzı salt-okunur erişim (``d["mass"]["empty_kg"]``).

        ``to_dict()`` çıktısına delege eder; dönüşüm hattının (``conversion``)
        hızlı keşif ve demo kullanımı içindir. Kalıcı tüketim için ``to_dict``
        ya da nitelik erişimi tercih edin. ``base_model`` ``to_dict``
        çıktısında yer almadığından bu yolla da erişilemez.
        """
        return self.to_dict()[key]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AircraftDefinition:
        """Şema sözlüğünden tanım üretir; eksik alanları anlaşılır çevirir.

        Args:
            data: ``aircraft_def.schema.json`` biçiminde sözlük.

        Returns:
            Yeni ``AircraftDefinition``.

        Raises:
            KeyError: Zorunlu bir alan eksikse; mesaj alan adını ve şemayı
                gösteren Türkçe bir açıklamadır.
            ValueError: Diğer alanlar ya da opsiyonel ``morph_genes``
                doğrulaması başarısızsa (Türkçe mesaj).
        """
        try:
            geometry_data = data["geometry"]
            mass_data = data["mass"]
            engine_data = data["engine"]
        except KeyError as exc:
            raise KeyError(
                f"aircraft_def sözlüğünde zorunlu alan eksik: {exc.args[0]!r} "
                "(bkz. contracts/schemas/aircraft_def.schema.json)"
            ) from exc
        return cls(
            aircraft_id=cls._required(data, "aircraft_id"),
            generation=cls._required(data, "generation"),
            geometry=Geometry(
                wingspan_m=cls._required(geometry_data, "wingspan_m"),
                wing_area_m2=cls._required(geometry_data, "wing_area_m2"),
                sweep_deg=cls._required(geometry_data, "sweep_deg"),
                tail_volume_ratio=cls._required(geometry_data, "tail_volume_ratio"),
                gear_height_m=cls._required(geometry_data, "gear_height_m"),
                cg_fraction=geometry_data.get("cg_fraction"),
                control_surface_scale=geometry_data.get("control_surface_scale"),
            ),
            mass=Mass(
                empty_kg=cls._required(mass_data, "empty_kg"),
                mtow_kg=cls._required(mass_data, "mtow_kg"),
            ),
            engine=Engine(
                type=cls._required(engine_data, "type"),
                count=cls._required(engine_data, "count"),
                max_thrust_n=cls._required(engine_data, "max_thrust_n"),
                # A2 içi itki kapısı kolları: sözleşme sözlüğünde varsa okunur,
                # yoksa None (= Gen 0 baseline) kalır (base_model kalıbı).
                spool_tau_s=engine_data.get("spool_tau_s"),
                sfc_scale=engine_data.get("sfc_scale"),
            ),
            base_model=data.get("base_model", ""),
            # Opsiyonel W5 morfoloji genleri: yoksa None (eski davranış);
            # varsa __post_init__ MorphGenes kurallarıyla doğrular/kanonikleştirir.
            morph_genes=data.get("morph_genes"),
        )

    @staticmethod
    def _required(data: dict[str, Any], key: str) -> Any:
        """Zorunlu alanı okur; eksikse Türkçe ``KeyError`` fırlatır."""
        try:
            return data[key]
        except KeyError as exc:
            raise KeyError(
                f"aircraft_def sözlüğünde zorunlu alan eksik: {key!r} "
                "(bkz. contracts/schemas/aircraft_def.schema.json)"
            ) from exc

    def validate_limits(self, box: LimitBox) -> list[str]:
        """Geometriyi sabit limit kutusuna karşı denetler.

        plan.md §2 karar 15: kutu sabittir; ihlaller sessizce sıkıştırılmaz,
        kontrol eden tarafa raporlanır (``LimitBox.clamp`` isteyerek sıkıştırma
        içindir).

        Args:
            box: Uygulanacak limit kutusu (genelde ``DEFAULT_LIMIT_BOX``).

        Returns:
            Türkçe ihlal mesajlarının listesi; boş liste = kutu içinde.
        """
        violations: list[str] = []
        for f in dataclasses.fields(box):
            value = getattr(self.geometry, f.name)
            if value is None:
                continue
            low, high = getattr(box, f.name)
            if not low <= float(value) <= high:
                violations.append(
                    f"geometry.{f.name}={value} limit kutusu [{low}, {high}] dışında"
                )
        return violations
