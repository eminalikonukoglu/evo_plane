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

import copy
import dataclasses
import math
from dataclasses import dataclass, field
from typing import Any

from .limit_box import LimitBox

__all__ = [
    "DEFAULT_ENGINE_COUNT_OVERRIDE",
    "AircraftDefinition",
    "Engine",
    "Geometry",
    "Mass",
    "default_aircraft_definition",
]

#: W12.6 (A1 gerçek arıza fiziği): varsayılan taban gövde **iki motorlu** hedefe
#: döner (plan kararı "Hedef iki motor"). W12 D1 KAPI 1 fallback'indeki tek
#: motorlu varsayılan (1×129000 N) yalnızca A1 arıza fiziği maskelenirken
#: seçilmişti; gerçek ``engine`` arızaları (takeoff/climb'de %5–45 kalıntı itki)
#: tek motorlu tabanda mutlak güvenlik kapılarını fiziksel olarak ulaşılamaz
#: kılıyordu (44+145 DEFAULT 27/40; en iyi eski sentezli AP 33/40; 100'lük
#: denetim havuzlarında 4–9 engine arıza senaryosu → KAPI 4 güvenlik %97/100
#: imkânsız). 2×76000 N ile ilk ölçüm (44+145, gerçek arızalarla): DEFAULT
#: 35/40 (engine-fails 1, cg-fails 3); eski seed1040 AP 36/40 (engine-fails 4,
#: cg-fails 0) — AP iyileştirmesi iki motorda da şarttır ama artık fiziksel
#: olarak mümkündür. ``None`` = varsayılan (2 motor); değer yalnız ölçüm/deney
#: amaçlı geçici geçersiz kılar (``1`` = eski tek motor 1×76000 N).
DEFAULT_ENGINE_COUNT_OVERRIDE: int | None = None

#: W12.6: varsayılan tabanın motor sayısı ve motor başına itkisi (N) —
#: ``AircraftDefinition.example()`` ile birebir aynı: 2 × 76000 N = 152 kN
#: (toplam itki ölçeği 152000/129000 = 1.178295, ``ENGINE_THRUST_SCALE_BAND``
#: 0.30–1.60 içinde → motor yaması uygulanır; çok motorlu gaz fan-out'u
#: ``flight.py``). ``AircraftDefinition.example()`` (2×76000 N) DEĞİŞMEZ.
_DEFAULT_ENGINE_COUNT: int = 2
_DEFAULT_ENGINE_MAX_THRUST_N: float = 76000.0

_ENGINE_TYPES: tuple[str, ...] = ("turbofan", "turbojet", "piston")
# Şema enum'u ile birebir: aircraft_def.schema.json → engine.type.

#: aircraft_def v1.1.0/v1.2.0 opsiyonel üst düzey sözlük blokları
#: (``AircraftDefinition`` alanı olarak taşınır; ``None`` iken ``to_dict``
#: çıktısına yazılmaz). v1.2.0 (genom v2): ``topology``, ``morphing``,
#: ``mass_balance`` eklendi.
_OPTIONAL_BLOCKS: tuple[str, ...] = (
    "planform",
    "tails",
    "propulsion",
    "fuselage",
    "topology",
    "morphing",
    "mass_balance",
)

#: aircraft_def v1.2.0 opsiyonel liste blokları: öğeleri sözlük olan dizi
#: (``control_surfaces``); ``None`` iken ``to_dict`` çıktısına yazılmaz.
_OPTIONAL_LIST_BLOCKS: tuple[str, ...] = ("control_surfaces",)

#: ``from_dict`` tarafından tipli alana/opsiyonel bloğa çözülen kök anahtarlar.
#: Bunların dışındaki kök anahtarlar ``extra`` taşıyıcısında kayıpsız korunur.
_KNOWN_ROOT_KEYS: frozenset[str] = frozenset(
    {
        "aircraft_id",
        "generation",
        "geometry",
        "mass",
        "engine",
        "base_model",
        "morph_genes",
        *_OPTIONAL_BLOCKS,
        *_OPTIONAL_LIST_BLOCKS,
    }
)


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
        """Şema koşullarını doğrular: pozitif alanlar (> 0) ve ``tail_volume_ratio`` ≥ 0.

        ``tail_volume_ratio`` v1.1.0 şemasında ``minimum: 0`` olduğundan 0
        (kuyruksuz / tailless konfigürasyon) geçerlidir; negatif reddedilir.
        """
        for name in ("wingspan_m", "wing_area_m2", "gear_height_m"):
            value = float(getattr(self, name))
            if value <= 0.0:
                raise ValueError(f"geometry.{name} pozitif olmalı: {value}")
        if float(self.tail_volume_ratio) < 0.0:
            raise ValueError(
                f"geometry.tail_volume_ratio negatif olamaz (>= 0): {self.tail_volume_ratio}"
            )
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

    ``spool_tau_s`` ve ``sfc_scale``, ``aircraft_def.schema.json`` v1.1.0'da
    opsiyonel motor alanlarıdır: set edilmişlerse ``to_dict`` çıktısında motor
    bloğuna yazılır, ``None`` iken yazılmaz (v1.0.0 örnek çıktısı bayt-eşit
    kalır). ``from_dict`` varsa okur. ``None`` değer "Gen 0 baseline" demektir:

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

    Zorunlu alanlar (``aircraft_id``, ``generation``, ``geometry``, ``mass``,
    ``engine``) ``aircraft_def.schema.json`` ile birebir eşleşir. ``base_model``
    A2 içi bilgidir (geometrinin hangi JSBSim baz modelinden
    yeniden-parametreleştirildiği) ve ``to_dict`` çıktısına dahil edilmez.
    ``engine.spool_tau_s`` / ``engine.sfc_scale`` opsiyonel motor alanlarıdır:
    ``None`` değilken ``to_dict`` çıktısında motor bloğuna yazılır.

    ``morph_genes`` (opsiyonel, ``None`` = eski davranış): W5 morfoloji genleri
    (``camber``, ``camber_pos``, ``thickness``, ``taper``, ``tip_twist_deg``;
    sınırlar ``airframe.morphology.MorphGenes`` kurallarıdır). Yalnız ``None``
    değilken ``to_dict`` çıktısına yazılır — böylece mevcut varsayılan
    tanım/örnek/çıktılar bayt-bayt aynı kalır. Verilen anahtarlar
    ``MorphGenes`` varsayılanlarıyla kanonik 5-gen sözlüğüne tamamlanır (kopya;
    dış sözlük mutasyonu tanımı etkilemez).

    v1.1.0 opsiyonel blokları ``planform``, ``tails``, ``propulsion``,
    ``fuselage`` ayrı alanlarda taşınır; ``None`` iken ``to_dict`` çıktısına
    yazılmaz. v1.2.0 (genom v2) opsiyonel blokları ``topology``, ``morphing``,
    ``mass_balance`` (dict) ve ``control_surfaces`` (dict listesi) aynı
    kuralla taşınır: ``None`` iken yazılmaz, tip yanlışsa (dict beklenen
    yerde dict değil, ``control_surfaces`` liste değil ya da öğeleri sözlük
    değil) ``ValueError`` fırlatılır. Tanınmayan diğer kök anahtarlar
    ``extra`` sözlüğünde korunur ve ``to_dict`` çıktısına geri yazılır
    (``from_dict(d.to_dict()) == d`` kayıpsız tur; yeni bloklar ``extra``
    ile çakışmaz).

    Raises:
        ValueError: Alanlar şema koşullarını (pozitiflik, enum, empty ≤ MTOW),
            ``morph_genes`` kurallarını ya da opsiyonel blok/``extra``
            taşıyıcılarını ihlal ederse.
    """

    aircraft_id: str
    generation: int
    geometry: Geometry
    mass: Mass
    engine: Engine
    base_model: str = ""
    morph_genes: dict[str, float] | None = None
    planform: dict[str, Any] | None = None
    tails: dict[str, Any] | None = None
    propulsion: dict[str, Any] | None = None
    fuselage: dict[str, Any] | None = None
    topology: dict[str, Any] | None = None
    control_surfaces: list[dict[str, Any]] | None = None
    morphing: dict[str, Any] | None = None
    mass_balance: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Kimlik alanlarını, opsiyonel morfoloji genlerini ve ek blokları doğrular."""
        if not self.aircraft_id:
            raise ValueError("aircraft_id boş olamaz (şema minLength: 1)")
        if self.generation < 0:
            raise ValueError(f"generation 0 veya daha büyük olmalı: {self.generation}")
        if self.morph_genes is not None:
            self.morph_genes = _normalize_morph_genes(self.morph_genes)
        for name in _OPTIONAL_BLOCKS:
            value = getattr(self, name)
            if value is None:
                continue
            if not isinstance(value, dict):
                raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz blok → ValueError
                    f"{name} sözlük ya da None olmalı; gelen: {type(value).__name__}"
                )
            setattr(self, name, copy.deepcopy(value))
        for name in _OPTIONAL_LIST_BLOCKS:
            value = getattr(self, name)
            if value is None:
                continue
            if not isinstance(value, list):
                raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz blok → ValueError
                    f"{name} liste ya da None olmalı; gelen: {type(value).__name__}"
                )
            for index, item in enumerate(value):
                if not isinstance(item, dict):
                    raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz öğe → ValueError
                        f"{name}[{index}] sözlük olmalı; gelen: {type(item).__name__}"
                    )
            setattr(self, name, copy.deepcopy(value))
        if self.extra is None:
            self.extra = {}
        if not isinstance(self.extra, dict):
            raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz extra → ValueError
                f"extra sözlük olmalı; gelen: {type(self.extra).__name__}"
            )
        reserved = sorted(str(key) for key in self.extra if key in _KNOWN_ROOT_KEYS)
        if reserved:
            raise ValueError(
                f"extra ayrılmış sözleşme anahtarı içeriyor: {reserved}; "
                f"ayrılmış anahtarlar: {sorted(_KNOWN_ROOT_KEYS)}"
            )
        self.extra = copy.deepcopy(self.extra)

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
        """Sözleşme alan adlarıyla birebir sözlük döndürür (kayıpsız tur).

        ``None`` alanlar dışlanır (jsonschema opsiyonel alan uyumu);
        ``base_model`` sözleşme alanı olmadığı için çıktıda yer almaz.
        ``morph_genes`` yalnız ``None`` değilken (kanonik 5-gen kopyası olarak)
        yazılır. ``engine.spool_tau_s`` / ``engine.sfc_scale`` yalnız set
        edilmişlerse motor bloğuna yazılır. v1.1.0 opsiyonel blokları
        (``planform``, ``tails``, ``propulsion``, ``fuselage``), v1.2.0
        opsiyonel blokları (``topology``, ``morphing``, ``mass_balance``,
        ``control_surfaces``) ve ``extra`` taşıyıcısındaki tanınmayan kök
        anahtarlar yalnız doluysa yazılır — hiçbiri yokken çıktı v1.0.0
        örneğiyle bayt-bayt aynıdır.
        """
        engine_payload: dict[str, Any] = {
            "type": self.engine.type,
            "count": self.engine.count,
            "max_thrust_n": self.engine.max_thrust_n,
        }
        if self.engine.spool_tau_s is not None:
            engine_payload["spool_tau_s"] = self.engine.spool_tau_s
        if self.engine.sfc_scale is not None:
            engine_payload["sfc_scale"] = self.engine.sfc_scale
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
            "engine": engine_payload,
        }
        if self.morph_genes is not None:
            payload["morph_genes"] = dict(self.morph_genes)
        for name in _OPTIONAL_BLOCKS:
            value = getattr(self, name)
            if value is not None:
                payload[name] = copy.deepcopy(value)
        for name in _OPTIONAL_LIST_BLOCKS:
            value = getattr(self, name)
            if value is not None:
                payload[name] = copy.deepcopy(value)
        for key, value in self.extra.items():
            payload[key] = copy.deepcopy(value)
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
            ValueError: Diğer alanlar, opsiyonel ``morph_genes`` ya da
                opsiyonel blok/``extra`` doğrulaması başarısızsa (Türkçe mesaj).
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
        extra = {
            key: value for key, value in data.items() if key not in _KNOWN_ROOT_KEYS
        }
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
                # Opsiyonel itki kapısı kolları (v1.1.0 motor alanları): sözlükte
                # varsa okunur, yoksa None (= Gen 0 baseline) kalır.
                spool_tau_s=engine_data.get("spool_tau_s"),
                sfc_scale=engine_data.get("sfc_scale"),
            ),
            base_model=data.get("base_model", ""),
            # Opsiyonel W5 morfoloji genleri: yoksa None (eski davranış);
            # varsa __post_init__ MorphGenes kurallarıyla doğrular/kanonikleştirir.
            morph_genes=data.get("morph_genes"),
            # v1.1.0 opsiyonel blokları: None iken çıktıya yazılmaz.
            planform=data.get("planform"),
            tails=data.get("tails"),
            propulsion=data.get("propulsion"),
            fuselage=data.get("fuselage"),
            # v1.2.0 (genom v2) opsiyonel blokları: None iken çıktıya yazılmaz.
            topology=data.get("topology"),
            control_surfaces=data.get("control_surfaces"),
            morphing=data.get("morphing"),
            mass_balance=data.get("mass_balance"),
            # Tanınmayan diğer kök anahtarlar kayıpsız tur için extra'da korunur.
            extra=extra,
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


def default_aircraft_definition() -> AircraftDefinition:
    """W12 varsayılan taban tanımı: ``example()`` ile birebir **2×76000 N** (W12.6).

    Plan kararı "Hedef iki motor"dur. W12 D1 KAPI 1 fallback'indeki tek motorlu
    varsayılan (1×129000 N) yalnızca A1 arıza fiziği maskelenirken seçilmişti;
    W12.6'da gerçek ``engine`` arızaları (takeoff/climb'de %5–45 kalıntı itki)
    tek motorlu tabanda mutlak güvenlik kapılarını fiziksel olarak ulaşılamaz
    kıldı (44+145 DEFAULT 27/40; en iyi eski sentezli AP 33/40; 100'lük denetim
    havuzlarında 4–9 engine arıza senaryosu → KAPI 4 güvenlik %97/100 imkânsız).
    Varsayılan taban bu yüzden yeniden iki motorlu hedefe döner:
    ``engine.count=2``, ``max_thrust_n=76000.0`` (motor başına 76 kN, toplam
    152 kN) — donmuş sözleşme örneği ``AircraftDefinition.example()`` ve
    ``contracts/examples/aircraft_def.example.json`` ile birebir aynıdır; tek
    fark motor bloğuydu. İlk ölçüm (44+145, gerçek arızalarla): 2×76000 DEFAULT
    35/40 (engine-fails 1, cg-fails 3); eski seed1040 AP 36/40 (engine-fails 4,
    cg-fails 0) — AP iyileştirmesi iki motorda da şarttır, ama artık fiziksel
    olarak mümkündür. Motor türü aynı ``turbofan``; ``spool_tau_s`` /
    ``sfc_scale`` örnekteki gibi ``None`` (stok bypass, ölçeksiz SFC).

    ``DEFAULT_ENGINE_COUNT_OVERRIDE`` yalnız ölçüm/deney amaçlıdır: ``None``
    (varsayılan) 2×76000 N; ``1`` eski tek motoru (1×76000 N) geri getirir.
    """
    definition = AircraftDefinition.example()
    count = (
        _DEFAULT_ENGINE_COUNT
        if DEFAULT_ENGINE_COUNT_OVERRIDE is None
        else int(DEFAULT_ENGINE_COUNT_OVERRIDE)
    )
    engine = definition.engine
    definition.engine = Engine(
        type=engine.type,
        count=count,
        max_thrust_n=_DEFAULT_ENGINE_MAX_THRUST_N,
        spool_tau_s=engine.spool_tau_s,
        sfc_scale=engine.sfc_scale,
    )
    return definition
