"""W11-XML — FCS mixer üreticisi (gövde tanımı → kontrol kanalı/yüzey karışımı).

Plan ``docs/w11_plan.md`` §2.3: fütüristik gövde düzenleri (uçan kanat/elevon,
V-kuyruk/ruddervator, canard, TVC) için kanal → fiziksel yüzey karışımını
tanımlar ve doğrusal karışımı derece cinsinden hesaplar. Modül tamamen
deterministiktir; rastgelelik, zaman veya ortam bağımlılığı yoktur.

Kanal ve işaret sözleşmesi (``aircraft_xml`` FCS'i ve stok F-16 koşumcusu ile
uyumlu):

* ``elevator_deg > 0`` → **burun-aşağı** komutu (stok F-16 ``fcs/elevator-cmd-norm``
  işareti; ``runner_jsbsim/flight.py`` otopilotu bu işarete göre akortludur),
* ``aileron_deg > 0`` → **sağa yatış** (roll right) komutu,
* ``rudder_deg > 0`` → **burnu sağa çevir** (yaw right) komutu.

Fiziksel yüzey sapması pozitif yönü (yüzey katkı işareti ``sign`` bu yönü
kanal komutuna bağlar):

* kanat/kuyruk yatay yüzeyleri (elevator, elevon, aileron, flaperon): pozitif
  = firar kenarı **aşağı** (TE-down, kaldırmayı artıran yön),
* dikey dümen (rudder): pozitif = firar kenarı **sola** (burun sağa),
* V-kuyruk panelleri (ruddervator): sağ panel pozitif = TE-down; sol panel
  aynı fiziksel yönde (TE-down) tanımlıdır — bu yüzden rudder kanalı
  diferansiyel (sağ ``+1``, sol ``−1``), elevator kanalı ortak (ikisi ``+1``),
* canard: yüzey ön tarafta olduğundan burun-aşağı komutu için TE-**yukarı**
  (``−1``) gerekir; ``elevon`` (kanat) ise TE-aşağı (``+1``) ile aynı yönde
  burun-aşağı üretir (``canard_elevon`` karışımı: canard ``−1`` + elevon ``+1``),
* TVC: nozül pitch kanalı ``elevator``, yaw kanalı ``rudder`` (varsayılan
  ağırlık ``+1``; W11'de yalnız mixer tanımı + doğrusal karışım).

``control_surfaces`` bloğu varsa yüzeyler buradan (``kind``/``surface``/
``side``/``mix``/``deflection_max_deg``) kurulur; ``mix`` verilmişse varsayılan
yan-ofset işaretleri **ezilir** (ağırlıklar yazıldığı gibi kullanılır). Blok
yoksa ``topology.layout``'a göre varsayılan yüzey seti türetilir:
``flying_wing``/``bwb``/``lifting_body`` → 2 elevon; ``v_tail`` → 2
ruddervator; ``canard`` → canard + 2 aileron + rudder; diğerleri (conventional,
tandem, boxwing, bilinmeyen) → elevator + 2 aileron + rudder.

Doğrusal karışım (``mixed_deflections``): her kanal komutu önce
``[-max_deg, +max_deg]`` aralığına kırpılır; her yüzeye katkı
``(cmd / max_deg) · weight · sign · delta_max_deg`` olarak eklenir ve fiziksel
yüzeyin toplamı kendi ``delta_max_deg`` sınırına kırpılır (doygunluk).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

__all__ = [
    "CHANNEL_NAMES",
    "DEFAULT_DEFLECTION_DEG",
    "MIXER_KINDS",
    "layout_mixer",
    "mixed_deflections",
    "mixer_kind_for_layout",
]

#: Beş standart mixer türü (plan §2.3); ``layout_mixer`` çıktısındaki
#: ``mixer`` alanı her zaman bu kümeden biridir (özel ``control_surfaces``
#: listeleri de türden birine sınıflanır; bilinmeyen layout → ``conventional``).
MIXER_KINDS: tuple[str, ...] = (
    "conventional",
    "tailless_elevon",
    "canard_elevon",
    "ruddervator",
    "tvc",
)
#: Mixer'ın taşıdığı komut kanalları (sıra sabit ve deterministiktir).
CHANNEL_NAMES: tuple[str, ...] = ("elevator", "aileron", "rudder")
#: Şema ``control_surfaces[].deflection_max_deg`` varsayılanı (derece).
DEFAULT_DEFLECTION_DEG: float = 20.0

_SURFACE_KINDS: frozenset[str] = frozenset(
    {
        "elevator",
        "aileron",
        "rudder",
        "elevon",
        "ruddervator",
        "canard",
        "flaperon",
        "speedbrake",
        "flap",
        "tvc",
    }
)
_SIDES: frozenset[str] = frozenset({"both", "left", "right", "center"})
_DEFAULT_SURFACE: dict[str, str] = {
    "elevator": "htail",
    "aileron": "wing",
    "elevon": "wing",
    "ruddervator": "vtail",
    "canard": "canard",
    "flaperon": "wing",
    "speedbrake": "wing",
    "flap": "wing",
    "rudder": "vtail",
    "tvc": "engine",
}
_LAYOUT_TO_MIXER: dict[str, str] = {
    "conventional": "conventional",
    "tandem": "conventional",
    "boxwing": "conventional",
    "flying_wing": "tailless_elevon",
    "bwb": "tailless_elevon",
    "lifting_body": "tailless_elevon",
    "canard": "canard_elevon",
    "v_tail": "ruddervator",
}
_TAILLESS_LAYOUTS: frozenset[str] = frozenset({"flying_wing", "bwb", "lifting_body"})
_SIGN_NOTES: tuple[str, ...] = (
    (
        "kanal işaretleri: elevator + = burun-aşağı, aileron + = sağa yatış, "
        "rudder + = burnu sağa"
    ),
    (
        "yüzey işareti: TE-down pozitif (kanat/kuyruk yatay yüzeyleri); canard "
        "burun-aşağı için TE-yukarı (sign=-1); V-kuyruk rudder kanalı diferansiyel"
    ),
)


def _definition_dict(definition: Any) -> dict[str, Any]:
    """``AircraftDefinition`` ya da sözleşme sözlüğünü düz sözlüğe çevirir.

    Raises:
        TypeError: Girdi ne sözlük ne de ``to_dict`` sunan bir tanım nesnesiyse.
    """
    if isinstance(definition, dict):
        return definition
    to_dict = getattr(definition, "to_dict", None)
    if callable(to_dict):
        data = to_dict()
        if isinstance(data, dict):
            return data
    raise TypeError(
        f"definition AircraftDefinition ya da sözlük olmalı; gelen: {type(definition).__name__}"
    )


def _finite_number(value: Any, where: str) -> float:
    """Sayısal ve sonlu değeri ``float`` olarak döndürür; değilse ``ValueError``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{where} sayısal olmalı: {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{where} sonlu olmalı: {value!r}")
    return number


def mixer_kind_for_layout(
    layout: str | None, control_surfaces: Sequence[dict[str, Any]] | None = None
) -> str:
    """Düzen ve (varsa) kontrol yüzeylerinden mixer türünü seçer.

    Öncelik: ``control_surfaces`` içindeki ``kind`` değerleri (ruddervator >
    elevon/canard > canard > yalnız tvc > elevator/aileron/rudder/flaperon >
    conventional); yüzey listesi yoksa ya da karar vermiyorsa ``layout``
    eşlemesi (``flying_wing``/``bwb``/``lifting_body`` → ``tailless_elevon``,
    ``v_tail`` → ``ruddervator``, ``canard`` → ``canard_elevon``, diğerleri →
    ``conventional``).

    Args:
        layout: ``topology.layout`` değeri (``None`` ya da bilinmeyen → conventional).
        control_surfaces: ``control_surfaces`` bloğu (ya da ``None``).

    Returns:
        ``MIXER_KINDS`` içindeki mixer türü (deterministik).
    """
    layout_key = str(layout).strip().lower() if layout is not None else ""
    kinds: set[str] = set()
    for item in control_surfaces or ():
        if isinstance(item, dict):
            kind = str(item.get("kind", "")).strip().lower()
            if kind:
                kinds.add(kind)
    if kinds:
        if "ruddervator" in kinds:
            return "ruddervator"
        if "elevon" in kinds:
            if layout_key == "canard" or "canard" in kinds:
                return "canard_elevon"
            return "tailless_elevon"
        if kinds <= {"tvc"}:
            return "tvc"
        if layout_key == "canard" or "canard" in kinds:
            return "canard_elevon"
        if kinds & {"elevator", "aileron", "rudder", "flaperon"}:
            return "conventional"
    return _LAYOUT_TO_MIXER.get(layout_key, "conventional")


def _default_mix(kind: str, side: str) -> dict[str, float]:
    """Yüzey türü + yan bilgisinden varsayılan kanal ağırlıkları.

    İşaretler modül docstring'indeki fiziksel sözleşmeyi taşır: aileron/elevon
    diferansiyeli (sol ``+1``, sağ ``−1``; pozitif aileron = sağa yatış),
    ruddervator rudder diferansiyeli (sağ ``+1``, sol ``−1``), canard elevator
    ``−1`` (TE-yukarı = burun-aşağı), TVC elevator+rudder ``+1``.
    """
    aileron_sign = -1.0 if side == "right" else 1.0
    if kind == "elevator":
        return {"elevator": 1.0}
    if kind == "aileron":
        return {"aileron": aileron_sign}
    if kind == "rudder":
        return {"rudder": 1.0}
    if kind == "elevon":
        return {"elevator": 1.0, "aileron": aileron_sign}
    if kind == "ruddervator":
        return {"elevator": 1.0, "rudder": 1.0 if side != "left" else -1.0}
    if kind == "canard":
        return {"elevator": -1.0}
    if kind == "flaperon":
        return {"aileron": aileron_sign}
    if kind == "tvc":
        return {"elevator": 1.0, "rudder": 1.0}
    return {}


def _default_surfaces(layout: str) -> list[dict[str, Any]]:
    """``control_surfaces`` yokken layout'a göre varsayılan yüzey seti."""

    def surface(name: str, kind: str, side: str) -> dict[str, Any]:
        return {
            "name": name,
            "kind": kind,
            "surface": _DEFAULT_SURFACE.get(kind, "wing"),
            "side": side,
            "deflection_max_deg": DEFAULT_DEFLECTION_DEG,
            "mix": _default_mix(kind, side),
        }

    if layout in _TAILLESS_LAYOUTS:
        return [
            surface("left_elevon", "elevon", "left"),
            surface("right_elevon", "elevon", "right"),
        ]
    if layout == "v_tail":
        return [
            surface("left_ruddervator", "ruddervator", "left"),
            surface("right_ruddervator", "ruddervator", "right"),
        ]
    if layout == "canard":
        return [
            surface("canard", "canard", "both"),
            surface("aileron_left", "aileron", "left"),
            surface("aileron_right", "aileron", "right"),
            surface("rudder", "rudder", "center"),
        ]
    return [
        surface("elevator", "elevator", "both"),
        surface("aileron_left", "aileron", "left"),
        surface("aileron_right", "aileron", "right"),
        surface("rudder", "rudder", "center"),
    ]


def _normalize_surface(raw: Any, index: int) -> dict[str, Any]:
    """Tek ``control_surfaces`` öğesini doğrular ve kanonik sözlüğe çevirir.

    Raises:
        ValueError: Türkçe açıklamayla (eksik/geçersiz ad, tür, yan, açı, mix).
    """
    where = f"control_surfaces[{index}]"
    if not isinstance(raw, dict):
        raise TypeError(f"{where} sözlük olmalı; gelen: {type(raw).__name__}")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{where}.name boş olmayan metin olmalı: {name!r}")
    name = name.strip()
    kind = str(raw.get("kind", "")).strip().lower()
    if kind not in _SURFACE_KINDS:
        raise ValueError(
            f"{where}.kind geçersiz: {raw.get('kind')!r}; geçerli: {sorted(_SURFACE_KINDS)}"
        )
    surface = str(raw.get("surface") or _DEFAULT_SURFACE.get(kind, "wing")).strip().lower()
    side = str(raw.get("side", "both")).strip().lower()
    if side not in _SIDES:
        raise ValueError(f"{where}.side geçersiz: {side!r}; geçerli: {sorted(_SIDES)}")
    delta_raw = raw.get("deflection_max_deg", DEFAULT_DEFLECTION_DEG)
    delta_max = _finite_number(delta_raw, f"{where}.deflection_max_deg")
    if not 1.0 <= delta_max <= 45.0:
        raise ValueError(
            f"{where}.deflection_max_deg [1, 45] aralığında olmalı: {delta_max}"
        )
    mix_raw = raw.get("mix")
    if mix_raw is None or (isinstance(mix_raw, dict) and not mix_raw):
        mix = _default_mix(kind, side)
    else:
        if not isinstance(mix_raw, dict):
            raise ValueError(f"{where}.mix sözlük ya da None olmalı: {type(mix_raw).__name__}")
        mix = {}
        for channel, weight_raw in mix_raw.items():
            channel_key = str(channel).strip().lower()
            if channel_key not in CHANNEL_NAMES:
                raise ValueError(
                    f"{where}.mix bilinmeyen kanal: {channel!r}; geçerli: {list(CHANNEL_NAMES)}"
                )
            weight = _finite_number(weight_raw, f"{where}.mix.{channel_key}")
            if not -2.0 <= weight <= 2.0:
                raise ValueError(
                    f"{where}.mix.{channel_key} [-2, 2] aralığında olmalı: {weight}"
                )
            if weight != 0.0:
                mix[channel_key] = weight
    return {
        "name": name,
        "kind": kind,
        "surface": surface,
        "side": side,
        "deflection_max_deg": delta_max,
        "mix": mix,
    }


def layout_mixer(definition: Any) -> dict[str, Any]:
    """Gövde tanımından FCS mixer sözlüğünü üretir (plan §2.3).

    Args:
        definition: ``AircraftDefinition`` ya da sözleşme sözlüğü (v2 kök
            blokları ``topology`` ve ``control_surfaces`` okunur; ikisi de
            yoksa ``conventional`` varsayılan seti döner).

    Returns:
        ``{"mixer", "layout", "channels", "physical", "notes"}``:

        * ``mixer``: ``conventional`` | ``tailless_elevon`` | ``canard_elevon``
          | ``ruddervator`` | ``tvc``,
        * ``channels``: her biri ``{"max_deg": float, "surfaces": [{"name",
          "kind", "side", "sign", "weight", "delta_max_deg"}]}`` (kanal
          ``max_deg`` = o kanaldaki yüzeylerin en büyük ``delta_max_deg``
          değeri; boş kanalda ``0.0``),
        * ``physical``: fiziksel yüzey adları (tanım sırası, deterministik),
        * ``notes``: Türkçe bilgi notları.

    Raises:
        TypeError: ``definition`` sözlük ya da ``to_dict`` sunmuyorsa.
        ValueError: ``control_surfaces`` öğeleri şema kurallarını ihlal
            ederse (Türkçe mesaj) ya da yüzey adları benzersiz değilse.
    """
    data = _definition_dict(definition)
    topology = data.get("topology")
    layout = ""
    if isinstance(topology, dict) and topology.get("layout") is not None:
        layout = str(topology.get("layout")).strip().lower()
    if not layout:
        layout = "conventional"
    notes: list[str] = []
    surfaces_raw = data.get("control_surfaces")
    if surfaces_raw is not None and not isinstance(surfaces_raw, (list, tuple)):
        raise TypeError(
            f"control_surfaces liste olmalı; gelen: {type(surfaces_raw).__name__}"
        )
    surfaces_in = list(surfaces_raw or [])
    if surfaces_in:
        surfaces = [_normalize_surface(item, index) for index, item in enumerate(surfaces_in)]
        seen: set[str] = set()
        for surf in surfaces:
            if surf["name"] in seen:
                raise ValueError(f"control_surfaces yüzey adı tekrar ediyor: {surf['name']!r}")
            seen.add(surf["name"])
        mixer_name = mixer_kind_for_layout(layout, surfaces_in)
        notes.append(
            f"control_surfaces bloğu kullanıldı ({len(surfaces)} yüzey); mixer={mixer_name}"
        )
    else:
        surfaces = _default_surfaces(layout)
        mixer_name = mixer_kind_for_layout(layout, None)
        notes.append(
            f"control_surfaces bloğu yok: layout={layout!r} için varsayılan yüzey seti "
            f"türetildi ({len(surfaces)} yüzey, mixer={mixer_name})"
        )

    channel_entries: dict[str, list[dict[str, Any]]] = {name: [] for name in CHANNEL_NAMES}
    for surf in surfaces:
        for channel in CHANNEL_NAMES:
            weight = surf["mix"].get(channel)
            if weight is None or abs(weight) < 1e-12:
                continue
            channel_entries[channel].append(
                {
                    "name": surf["name"],
                    "kind": surf["kind"],
                    "side": surf["side"],
                    "sign": 1.0 if weight > 0.0 else -1.0,
                    "weight": abs(float(weight)),
                    "delta_max_deg": float(surf["deflection_max_deg"]),
                }
            )
    channels: dict[str, dict[str, Any]] = {}
    for channel in CHANNEL_NAMES:
        entries = channel_entries[channel]
        channels[channel] = {
            "max_deg": max((entry["delta_max_deg"] for entry in entries), default=0.0),
            "surfaces": entries,
        }
    physical = [surf["name"] for surf in surfaces]
    notes.extend(_SIGN_NOTES)
    empty = [name for name in CHANNEL_NAMES if not channels[name]["surfaces"]]
    if empty:
        notes.append(
            "boş kanal(lar): "
            + ", ".join(empty)
            + " (yüzey listesine ilgili tür eklenerek doldurulabilir)"
        )
    if mixer_name == "tvc":
        notes.append("tvc: itki vektörü kanalları yalnız mixer/karışım tanımı; uçuş W12")
    return {
        "mixer": mixer_name,
        "layout": layout,
        "channels": channels,
        "physical": physical,
        "notes": notes,
    }


def mixed_deflections(
    mixer: dict[str, Any],
    *,
    elevator_deg: float = 0.0,
    aileron_deg: float = 0.0,
    rudder_deg: float = 0.0,
) -> dict[str, float]:
    """Kanal komutlarını fiziksel yüzey sapmalarına (derece) karıştırır.

    Her kanal komutu önce ``[-max_deg, +max_deg]`` aralığına kırpılır, sonra
    her bağlı yüzeye ``(cmd / max_deg) · weight · sign · delta_max_deg`` katkısı
    eklenir; fiziksel yüzeyin toplamı kendi ``delta_max_deg`` değerine
    kırpılır (doygunluk). Çıktı sözlüğü ``mixer["physical"]`` sırasındadır ve
    her fiziksel yüzey için bir değer içerir (kanala bağlı olmayan yüzey 0.0).

    Args:
        mixer: ``layout_mixer`` çıktısı (ya da aynı yapıda sözlük).
        elevator_deg: Burun-aşağı (+) elevator kanal komutu (derece).
        aileron_deg: Sağa yatış (+) aileron kanal komutu (derece).
        rudder_deg: Burnu sağa (+) rudder kanal komutu (derece).

    Returns:
        ``{yüzey_adı: sapma_derece}`` (tümü sonlu ``float``).

    Raises:
        ValueError: ``mixer`` yapısı eksik/bozuksa ya da komut sonlu değilse
            (Türkçe mesaj).
    """
    if not isinstance(mixer, dict):
        raise TypeError(f"mixer sözlük olmalı; gelen: {type(mixer).__name__}")
    channels = mixer.get("channels")
    physical = mixer.get("physical")
    if not isinstance(channels, dict) or not isinstance(physical, list):
        raise TypeError(
            "mixer sözlüğü geçersiz: 'channels' sözlüğü ve 'physical' listesi gerekli"
        )
    commands = {
        "elevator": _finite_number(elevator_deg, "elevator_deg"),
        "aileron": _finite_number(aileron_deg, "aileron_deg"),
        "rudder": _finite_number(rudder_deg, "rudder_deg"),
    }
    out: dict[str, float] = {str(name): 0.0 for name in physical}
    limits: dict[str, float] = {str(name): 0.0 for name in physical}
    for channel in CHANNEL_NAMES:
        channel_def = channels.get(channel)
        if not isinstance(channel_def, dict):
            continue
        surfaces = channel_def.get("surfaces") or []
        max_deg = channel_def.get("max_deg", 0.0)
        max_deg = _finite_number(max_deg, f"channels.{channel}.max_deg")
        if max_deg <= 0.0 or not surfaces:
            continue
        command = commands[channel]
        norm = max(-1.0, min(1.0, command / max_deg))
        for surf in surfaces:
            if not isinstance(surf, dict) or "name" not in surf:
                raise ValueError(f"channels.{channel}.surfaces öğesi geçersiz: {surf!r}")
            name = str(surf["name"])
            sign = _finite_number(surf.get("sign", 1.0), f"channels.{channel}.sign")
            weight = _finite_number(surf.get("weight", 1.0), f"channels.{channel}.weight")
            delta_max = _finite_number(
                surf.get("delta_max_deg", max_deg), f"channels.{channel}.delta_max_deg"
            )
            if delta_max <= 0.0:
                raise ValueError(
                    f"channels.{channel}/{name}: delta_max_deg pozitif olmalı: {delta_max}"
                )
            out[name] = out.get(name, 0.0) + norm * weight * sign * delta_max
            limits[name] = max(limits.get(name, 0.0), delta_max)
    for name, value in list(out.items()):
        limit = limits.get(name, 0.0)
        clipped = max(-limit, min(limit, value)) if limit > 0.0 else 0.0
        out[name] = clipped + 0.0  # -0.0 → 0.0 normalizasyonu
    return out
