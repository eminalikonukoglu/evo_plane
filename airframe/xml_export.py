"""JSBSim XML çıktı katmanı — A2 (Gövde / AeroSandbox).

plan.md §4 adım 1: gövde optimizasyonu biter, yeni uçak fiziği **JSBSim
XML'e aktarılır**; A4 (JSBSim Koşumcu) bu XML'i ``aircraft.xml`` olarak
Tier-1 koşumlarında kullanır (plan.md §14.1 A4 satırı).

**Bugün çalışan kısım:** ``jsbsim_model_name`` — ``aircraft_id`` değerinden
geçerli ve deterministik bir JSBSim model adı üretir. JSBSim model adı aynı
zamanda ``aircraft/`` dizinindeki XML dosya adının stem'i olduğundan dosya
sistemi ve JSBSim ad kurallarına (ascii, küçük harf, ``[a-z0-9_]``, rakamla
başlamaz) uymalıdır.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import string
from pathlib import Path
from typing import Any

__all__ = ["export_jsbsim_xml", "jsbsim_model_name"]

_ASCII_SAFE: frozenset[str] = frozenset(string.ascii_lowercase + string.digits)
# Model adında korunacak tek karakter kümesi: küçük harf ascii + rakam.


def export_jsbsim_xml(definition: dict[str, Any], out_path: str | Path) -> None:
    """Gövde tanımını JSBSim aircraft XML dosyasına yazar.

    plan.md §11 Faz 1'de etkinleşir; bugün ``NotImplementedError`` fırlatır.
    Hedef JSBSim yapı anahattı (``fdm_config`` kök öğesi):

    - ``<metrics>``: ``wingspan_m`` → ``wingspan``, ``wing_area_m2`` →
      ``wingarea``, kord/iç stratı ve iniş takımı konumları (``gear_height_m``
      ile); AeroSandbox mesh'inden türetilen referans geometri.
    - ``<aerodynamics>``: eksen bazlı (lift/lateral/drag/side) türev ve tablo
      kümesi; AeroSandbox aero modelinin katsayıları buraya serileştirilir
      (CL_alpha, CD0, e, ok açısına bağlı yan kuvvet türevleri...).
    - ``<flight_control>``: kanatçık/rotter/elevatör/zayi kanalları;
      ``control_surface_scale`` etkin yüzey sınırlarını ölçekler.
    - ``<propulsion>``: ``engine.type``/``count``/``max_thrust_n`` karşılığı
      turbofan/turbojet/piston motor + thruster tanımı.

    Args:
        definition: ``aircraft_def.schema.json`` biçiminde gövde sözlüğü.
        out_path: Yazılacak XML dosyası (ör. ``artifacts/gen_000/aircraft.xml``).

    Raises:
        NotImplementedError: Faz 1'e kadar stub.
    """
    raise NotImplementedError("Faz 1'de etkinleşir: JSBSim aircraft XML üretimi")


def jsbsim_model_name(definition: dict[str, Any]) -> str:
    """``aircraft_id`` değerinden temiz bir JSBSim model adı üretir.

    Kurallar: küçük harf, yalnızca ascii harf/rakam/alt çizgi; ascii olmayan
    ve noktalama karakterleri alt çizgiye dönüşür; ardışık alt çizgiler tek
    alt çizgiye iner; baş/son alt çizgiler kırpılır; rakamla başlıyorsa
    ``aircraft_`` öneki eklenir.

    Args:
        definition: ``aircraft_id`` alanı içeren gövde sözlüğü.

    Returns:
        JSBSim model adı (aynı ``aircraft_id`` her zaman aynı adı üretir).

    Raises:
        KeyError: ``aircraft_id`` alanı yoksa.
        ValueError: ``aircraft_id`` model adına dönüştürülemeyecek kadar
            zayıfsa (ör. yalnızca simge içeriyorsa).
    """
    try:
        raw = definition["aircraft_id"]
    except KeyError as exc:
        raise KeyError(
            "definition sözlüğünde 'aircraft_id' alanı yok "
            "(contracts/schemas/aircraft_def.schema.json zorunlu alan)"
        ) from exc
    cleaned: list[str] = []
    pending_underscore = False
    for char in str(raw).lower():
        if char in _ASCII_SAFE:
            if pending_underscore and cleaned:
                cleaned.append("_")
            pending_underscore = False
            cleaned.append(char)
        elif cleaned:
            pending_underscore = True
    name = "".join(cleaned)
    if not name:
        raise ValueError(f"aircraft_id JSBSim model adına dönüştürülemedi: {raw!r}")
    if name[0].isdigit():
        name = f"aircraft_{name}"
    return name
