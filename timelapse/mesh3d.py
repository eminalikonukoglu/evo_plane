"""3B uçak yüzeyi türetimi — timelapse mesh paneli için deterministik sahne verisi.

``aircraft_mesh.json`` **değiştirilmez** (SHA-256 pinleri korunur); yalnızca
okunur. 28 noktalık iskelet (``points``/``edges``) düz bir tel kafestir; bu
modül iskelet + ``wing`` (istasyonlar: kord, süpürme, burulma) + ``meta``
(açıklık, gövde boyu, stabilize ölçüleri) + ``morph_genes`` (taper, kamber,
kalınlık, uç burulması) alanlarından **dolgulu bir uçak yüzeyi** türetir:
gövde (namlu + kuyruk konisi), kanat (kök→uç kirişli, hava foil kesitli iki
yarım), yatay stabilize, dikey stabilize ve kokpit camı.

Çıktı biçimi (gömülü JS'teki canvas 2D yazılım renderer'ının beklediği sıkı
biçim)::

    {"v": [[x, y, z], ...],           # yüzey köşeleri (m, 3 ondalık)
     "q": [[mat, i, j, k, l], ...],   # dörtgen yüzler
     "t": [[mat, i, j, k], ...]}      # üçgen yüzler

``mat`` malzeme kimliğidir (``MATERIAL_NAMES`` sırası; JS paleti aynı sırayı
kullanır). Türetim tamamen **deterministiktir**: rastgelelik yoktur, aynı mesh
girdisi bayt-aynı JSON'u üretir.

Koordinat sistemi (mesh JSON ile aynı): +x burun yönü, +y kanat ekseni,
+z yukarı; birim metre. Türetim yaklaşıktır: gövde profili F-16 referans
oranlarından gövde boyuna göre ölçeklenir, kanat ise gerçek ``wing.stations``
istasyonlarından (yoksa iskelet uç noktalarından) kord/burulma/kalınlık/
kamber ile kurulur. Kapalı parçaların (gövde, kanat yarımları, stabilize)
yüz normalleri işaretli hacimle dışa doğru yönlendirilir; böylece renderer
arka yüz eleme yapabilir.
"""

from __future__ import annotations

import math
import re
from typing import Any

__all__ = [
    "MATERIAL_NAMES",
    "MAT_ACCENT",
    "MAT_CANOPY",
    "MAT_FIN",
    "MAT_FUSELAGE",
    "MAT_HSTAB",
    "MAT_NOZZLE",
    "MAT_WING",
    "derive_surface",
]

# Malzeme kimlikleri — JS paleti (APP_JS içindeki MATS) bu sırayı kullanır.
MAT_FUSELAGE: int = 0
MAT_WING: int = 1
MAT_HSTAB: int = 2
MAT_FIN: int = 3
MAT_CANOPY: int = 4
MAT_NOZZLE: int = 5
MAT_ACCENT: int = 6

#: Malzeme kimliği → ad (HTML/test/teşhis okunabilirliği; sıra sabittir).
MATERIAL_NAMES: tuple[str, ...] = (
    "fuselage",
    "wing",
    "hstab",
    "fin",
    "canopy",
    "nozzle",
    "accent",
)

#: Gövde yarı-genişlik / yarı-yükseklik profili: (u, hw/L, hh/L).
#: u=0 burun ucu, u=1 kuyruk konisi ucu; değerler gövde boyu L'ye oranlıdır
#: (tüm nesiller aynı oranla ölçeklenir: gen0 L=15.03 m, gen1 L=21.13 m).
_FUSE_PROFILE: tuple[tuple[float, float, float], ...] = (
    (0.00, 0.004, 0.004),
    (0.035, 0.023, 0.021),
    (0.09, 0.037, 0.033),
    (0.16, 0.048, 0.040),
    (0.25, 0.058, 0.045),
    (0.36, 0.063, 0.047),
    (0.50, 0.063, 0.046),
    (0.64, 0.058, 0.043),
    (0.78, 0.050, 0.038),
    (0.89, 0.041, 0.033),
    (0.955, 0.033, 0.028),
    (1.00, 0.027, 0.024),
)

#: Gövde halka konumları (u; burundan kuyruğa) ve çevresel dilim sayısı.
#: Halkalar sık tutulur: painter (ressam) sıralamasında büyük dörtgenlerin
#: komşu parçaların (ör. kanopi) önüne geçmesini önler ve gövde siluetini yumuşatır.
_FUSE_RINGS: tuple[float, ...] = (
    0.035, 0.06, 0.09, 0.125, 0.16, 0.205, 0.25, 0.305, 0.36, 0.43,
    0.50, 0.57, 0.64, 0.71, 0.78, 0.835, 0.89, 0.925, 0.955,
)
_FUSE_SIDES: int = 12

#: Kanat hava foil halkası: LE → üst yüzey → TE → alt yüzey (kord oranı s).
_AIRFOIL_UPPER_S: tuple[float, ...] = (0.06, 0.18, 0.38, 0.68)
_AIRFOIL_LOWER_S: tuple[float, ...] = (0.68, 0.38, 0.18, 0.06)

#: Kök korduna göre dikey stabilize uç kord oranı ve kök kord / gövde boyu.
_FIN_TIP_CHORD_RATIO: float = 0.30
_FIN_ROOT_CHORD_PER_L: float = 0.215

#: Yatay stabilize uç kordunun kök korduna oranı (F-16 stabilator benzeri).
_HSTAB_TIP_CHORD_RATIO: float = 0.42


# ---------------------------------------------------------------- küçük matematik


def _finite(value: Any) -> float | None:
    """Sonlu sayıysa ``float``, değilse ``None`` (``bool`` sayılmaz)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _or(value: Any, default: float) -> float:
    """``_finite`` sonucu; geçersizse ``default``."""
    number = _finite(value)
    return default if number is None else number


def _round3(value: float) -> float:
    """3 ondalık (mm) yuvarlama; ``-0.0`` temizlenir (deterministik JSON)."""
    rounded = round(value, 3)
    return 0.0 if rounded == 0.0 else rounded


def _point(raw: Any) -> tuple[float, float, float] | None:
    """``[x, y, z]`` (veya ``{"x","y","z"}``) → üçlü float; geçersizse ``None``."""
    if isinstance(raw, dict):
        raw = (raw.get("x"), raw.get("y"), raw.get("z"))
    if not isinstance(raw, (list, tuple)) or len(raw) < 3:
        return None
    vals = [_finite(raw[i]) for i in range(3)]
    if any(v is None for v in vals):
        return None
    return (float(vals[0]), float(vals[1]), float(vals[2]))  # type: ignore[arg-type]


def _sub(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


# ---------------------------------------------------------------- yüzey parçaları


class _Part:
    """Tek bir katı/cisim parçasının yerel köşe + yüz listesi (malzeme etiketli)."""

    def __init__(self, material: int) -> None:
        self.material = material
        self.verts: list[tuple[float, float, float]] = []
        self.faces: list[tuple[int, list[int]]] = []

    def vertex(self, point: tuple[float, float, float]) -> int:
        self.verts.append(point)
        return len(self.verts) - 1

    def face(self, indices: tuple[int, ...] | list[int], material: int | None = None) -> None:
        self.faces.append((self.material if material is None else material, list(indices)))

    def face_normal(self, indices: list[int]) -> tuple[float, float, float]:
        """Newell yöntemiyle yüz normali (köşe sırası CCW ise dışa bakar)."""
        nx = ny = nz = 0.0
        count = len(indices)
        for i in range(count):
            a = self.verts[indices[i]]
            b = self.verts[indices[(i + 1) % count]]
            nx += (a[1] - b[1]) * (a[2] + b[2])
            ny += (a[2] - b[2]) * (a[0] + b[0])
            nz += (a[0] - b[0]) * (a[1] + b[1])
        return (nx, ny, nz)

    def signed_volume(self) -> float:
        """Kapalı parça için işaretli hacim (6V); pozitif = dışa bakan sargı."""
        total = 0.0
        for _, indices in self.faces:
            a = self.verts[indices[0]]
            for i in range(1, len(indices) - 1):
                b = self.verts[indices[i]]
                c = self.verts[indices[i + 1]]
                total += _dot(a, _cross(b, c))
        return total / 6.0


def _reverse_face(indices: list[int]) -> list[int]:
    """Yüz döngüsünü ters çevirir (ilk köşe sabit, kalanlar ters sıra)."""
    return [indices[0], *reversed(indices[1:])]


def _finalize_closed(part: _Part) -> None:
    """Kapalı parçanın tüm yüzlerini dışa bakan sargıya getirir (işaretli hacim)."""
    volume = part.signed_volume()
    if volume >= 0.0:
        return
    part.faces = [(mat, _reverse_face(indices)) for mat, indices in part.faces]


def _finalize_outward(part: _Part, center: tuple[float, float, float]) -> None:
    """Açık (kapalı olmayan) parçayı merkezden dışa bakacak biçimde yönlendirir."""
    if not part.verts:
        return
    oriented: list[tuple[int, list[int]]] = []
    for mat, indices in part.faces:
        normal = part.face_normal(indices)
        cx = sum(part.verts[i][0] for i in indices) / len(indices) - center[0]
        cy = sum(part.verts[i][1] for i in indices) / len(indices) - center[1]
        cz = sum(part.verts[i][2] for i in indices) / len(indices) - center[2]
        if normal[0] * cx + normal[1] * cy + normal[2] * cz < 0.0:
            oriented.append((mat, _reverse_face(indices)))
        else:
            oriented.append((mat, indices))
    part.faces = oriented


class _Scene:
    """Tüm parçaların birleşik köşe/yüz deposu (HTML'e gömülen ``surf``)."""

    def __init__(self) -> None:
        self.v: list[list[float]] = []
        self.q: list[list[int]] = []
        self.t: list[list[int]] = []

    def merge(self, part: _Part) -> None:
        base = len(self.v)
        for x, y, z in part.verts:
            self.v.append([_round3(x), _round3(y), _round3(z)])
        for mat, indices in part.faces:
            mapped = [base + i for i in indices]
            if len(mapped) == 3:
                self.t.append([mat, *mapped])
            elif len(mapped) == 4:
                self.q.append([mat, *mapped])
            else:  # güvenlik: yalnızca üçgen/dörtgen beklenir
                for k in range(1, len(mapped) - 1):
                    self.t.append([mat, mapped[0], mapped[k], mapped[k + 1]])


# ------------------------------------------------------------------ yardımcılar


def _cap(part: _Part, ring_indices: list[int], material: int) -> None:
    """Bir halkayı merkez köşeye üçgen yelpazesiyle kapatır (uç/kök kapağı)."""
    count = len(ring_indices)
    cx = sum(part.verts[i][0] for i in ring_indices) / count
    cy = sum(part.verts[i][1] for i in ring_indices) / count
    cz = sum(part.verts[i][2] for i in ring_indices) / count
    center = part.vertex((cx, cy, cz))
    for k in range(count):
        part.face((center, ring_indices[k], ring_indices[(k + 1) % count]), material)


def _strip_quads(part: _Part, rings: list[list[int]]) -> None:
    """Ardışık halkalar arasında dörtgen kuşaklar üretir (halkaları kapatır)."""
    sides = len(rings[0])
    for i in range(len(rings) - 1):
        a, b = rings[i], rings[i + 1]
        for k in range(sides):
            k2 = (k + 1) % sides
            part.face((a[k], a[k2], b[k2], b[k]))


# ------------------------------------------------------------------ hava foili


def _airfoil_point(s: float, thickness: float, camber: float, camber_pos: float) -> tuple[float, float]:
    """NACA 4-dijit benzeri kesit: ``(yc, yt)`` kord oranı biriminde."""
    t = max(0.02, min(0.30, thickness))
    m = max(0.0, min(0.09, camber))
    p = max(0.15, min(0.75, camber_pos))
    yt = 5.0 * t * (
        0.2969 * math.sqrt(s)
        - 0.1260 * s
        - 0.3516 * s * s
        + 0.2843 * s**3
        - 0.1036 * s**4
    )
    if m <= 0.0 or s <= 0.0 or s >= 1.0:
        yc = 0.0
    elif s < p:
        yc = (m / (p * p)) * (2.0 * p * s - s * s)
    else:
        q = 1.0 - p
        yc = (m / (q * q)) * ((1.0 - 2.0 * p) + 2.0 * p * s - s * s)
    return yc, max(yt, 0.0)


def _airfoil_ring(
    thickness: float, camber: float, camber_pos: float
) -> list[tuple[float, float]]:
    """Kesit halkası: ``[(kord_oranı, dikey_ufak_sapma)]`` (LE→üst→TE→alt)."""
    ring: list[tuple[float, float]] = [(0.0, 0.0)]
    for s in _AIRFOIL_UPPER_S:
        yc, yt = _airfoil_point(s, thickness, camber, camber_pos)
        ring.append((s, yc + yt))
    ring.append((1.0, 0.0))
    for s in _AIRFOIL_LOWER_S:
        yc, yt = _airfoil_point(s, thickness, camber, camber_pos)
        ring.append((s, yc - yt))
    return ring


def _airfoil_params(eff: dict[str, Any], wing: dict[str, Any]) -> tuple[float, float, float]:
    """``(kalınlık, kamber, kamber_konumu)`` — morph_genes > airfoil adı > varsayılan."""
    thickness, camber, camber_pos = 0.12, 0.0, 0.40
    name = str(wing.get("airfoil") or "").strip()
    match = re.match(r"(?i)^naca\s*(\d)(\d)(\d{2})$", name)
    if match:
        camber = int(match.group(1)) / 100.0
        camber_pos = max(0.15, min(0.75, int(match.group(2)) / 10.0))
        thickness = max(0.02, min(0.30, int(match.group(3)) / 100.0))
    morph = eff.get("morph_genes")
    if isinstance(morph, dict):
        value = _finite(morph.get("thickness"))
        if value is not None:
            thickness = value
        value = _finite(morph.get("camber"))
        if value is not None:
            camber = max(0.0, value)
        value = _finite(morph.get("camber_pos"))
        if value is not None:
            camber_pos = value
    return thickness, camber, camber_pos


# ---------------------------------------------------------------- istasyonlar


def _wing_stations(
    eff: dict[str, Any], wing: dict[str, Any], points: list[tuple[float, float, float] | None]
) -> list[dict[str, float]] | None:
    """Kanat istasyonları: gerçek ``wing.stations`` yoksa iskeletten türetilir."""
    raw = wing.get("stations")
    if isinstance(raw, list) and len(raw) >= 2:
        out: list[dict[str, float]] = []
        for item in raw:
            if not isinstance(item, dict):
                return None
            y = _finite(item.get("y_m"))
            x_le = _finite(item.get("x_le_m"))
            x_te = _finite(item.get("x_te_m"))
            if y is None or x_le is None or x_te is None:
                continue
            chord = _finite(item.get("chord_m"))
            if chord is None or chord <= 1e-6:
                chord = abs(x_le - x_te)
            twist = _or(item.get("twist_deg"), 0.0)
            z_te = _finite(item.get("z_te_m"))
            if z_te is None:
                # negatif burulma = washout = firar kenarı yukarı (+z)
                z_te = -chord * math.sin(math.radians(twist))
            out.append(
                {
                    "y": y,
                    "x_le": x_le,
                    "x_te": x_te,
                    "chord": chord,
                    "z": 0.0,
                    "z_te": z_te,
                }
            )
        if len(out) >= 2:
            out.sort(key=lambda st: st["y"])
            return out
    return _stations_from_points(eff, wing, points)


def _stations_from_points(
    eff: dict[str, Any], wing: dict[str, Any], points: list[tuple[float, float, float] | None]
) -> list[dict[str, float]] | None:
    """İskelet noktalarından (demo/yalın mesh) 5 doğrusal kanat istasyonu türetir."""
    if len(points) < 11:
        return None
    root_le, root_te = points[5], points[6]
    if root_le is None or root_te is None:
        return None
    chord_root = abs(root_le[0] - root_te[0])
    if chord_root <= 1e-6:
        return None
    half_span = _finite(wing.get("half_span_m"))
    if half_span is None:
        half_span = (_or(eff.get("wing_span_m"), 0.0)) / 2.0
    tip: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None
    for ia, ib in ((9, 10), (7, 8)):
        if len(points) > max(ia, ib):
            pa, pb = points[ia], points[ib]
            if pa is not None and pb is not None and abs(pa[1]) > 1e-6 and abs(pb[1]) > 1e-6:
                tip = (pa, pb)
                break
    if tip is not None:
        tip_le, tip_te = tip
        if half_span is None or half_span <= 1e-6:
            half_span = abs(tip_le[1])
        x_tip_le, x_tip_te = tip_le[0], tip_te[0]
        z_tip = tip_le[2]
        z_tip_te = tip_te[2] - tip_le[2]
    else:
        taper = _or(eff.get("taper_ratio"), 0.6)
        if taper <= 0.0:
            taper = 0.6
        sweep = _or(eff.get("sweep_deg"), 0.0)
        if half_span is None or half_span <= 1e-6:
            return None
        x_tip_le = root_le[0] - math.tan(math.radians(sweep)) * half_span
        x_tip_te = x_tip_le - chord_root * taper
        z_tip = root_le[2]
        z_tip_te = 0.0
    if half_span is None or half_span <= 1e-6:
        return None
    chord_tip = abs(x_tip_le - x_tip_te)
    z_root_te = root_te[2] - root_le[2]
    stations: list[dict[str, float]] = []
    steps = 4
    for i in range(steps + 1):
        f = i / steps
        stations.append(
            {
                "y": half_span * f,
                "x_le": root_le[0] + (x_tip_le - root_le[0]) * f,
                "x_te": root_te[0] + (x_tip_te - root_te[0]) * f,
                "chord": chord_root + (chord_tip - chord_root) * f,
                "z": root_le[2] + (z_tip - root_le[2]) * f,
                "z_te": z_root_te + (z_tip_te - z_root_te) * f,
            }
        )
    return stations


# ------------------------------------------------------------------- gövde


def _fuse_radii(u: float) -> tuple[float, float]:
    """``u`` (0 burun → 1 kuyruk) için ``(yarı_genişlik/L, yarı_yükseklik/L)``."""
    profile = _FUSE_PROFILE
    if u <= profile[0][0]:
        return profile[0][1], profile[0][2]
    for i in range(len(profile) - 1):
        u0, w0, h0 = profile[i]
        u1, w1, h1 = profile[i + 1]
        if u <= u1:
            t = (u - u0) / (u1 - u0)
            smooth = t * t * (3.0 - 2.0 * t)
            return w0 + (w1 - w0) * smooth, h0 + (h1 - h0) * smooth
    return profile[-1][1], profile[-1][2]


def _center_z(x: float, skel: list[tuple[float, float, float]]) -> float:
    """Gövde merkez hattı z'si: iskelet noktaları arasında doğrusal interpolasyon."""
    if x >= skel[0][0]:
        return skel[0][2]
    for i in range(len(skel) - 1):
        x0, _, z0 = skel[i]
        x1, _, z1 = skel[i + 1]
        if x <= x0 and x >= x1:
            if x0 == x1:
                return z1
            f = (x0 - x) / (x0 - x1)
            return z0 + (z1 - z0) * f
    return skel[-1][2]


def _fuselage_top_z(x: float, nose_x: float, tail_x: float, length: float,
                    skel: list[tuple[float, float, float]]) -> float:
    """Verilen ``x``'te gövde üst yüzeyi z'si (kanopi tabanı için)."""
    u = (nose_x - x) / (nose_x - tail_x) if nose_x != tail_x else 0.0
    u = max(0.0, min(1.0, u))
    _, hh = _fuse_radii(u)
    return _center_z(x, skel) + hh * length


def _build_fuselage(
    nose_x: float,
    tail_x: float,
    length: float,
    skel: list[tuple[float, float, float]],
    scene: _Scene,
) -> None:
    """Gövde: 10 eliptik/süper-eliptik halka + burun/kuyruk ucu; kuyruk koyu nozzle."""
    part = _Part(MAT_FUSELAGE)
    rings: list[list[int]] = []
    for u in _FUSE_RINGS:
        x = nose_x + (tail_x - nose_x) * u
        zc = _center_z(x, skel)
        hw_f, hh_f = _fuse_radii(u)
        hw, hh = hw_f * length, hh_f * length
        row: list[int] = []
        for j in range(_FUSE_SIDES):
            theta = 2.0 * math.pi * j / _FUSE_SIDES
            sy, cz = math.sin(theta), math.cos(theta)
            # hfif köşeli süper-elips (gövde yanları düz, çene hattı belirgin)
            ey = math.copysign(abs(sy) ** 0.85, sy)
            ez = math.copysign(abs(cz) ** 0.85, cz)
            row.append(part.vertex((x, hw * ey, zc + hh * ez)))
        rings.append(row)
    nose_tip = part.vertex((nose_x, 0.0, _center_z(nose_x, skel)))
    tail_center = part.vertex((tail_x, 0.0, _center_z(tail_x, skel)))
    for j in range(_FUSE_SIDES):
        j2 = (j + 1) % _FUSE_SIDES
        part.face((nose_tip, rings[0][j], rings[0][j2]))
        part.face((tail_center, rings[-1][j2], rings[-1][j]), MAT_NOZZLE)
    for i in range(len(rings) - 1):
        a, b = rings[i], rings[i + 1]
        material = MAT_NOZZLE if _FUSE_RINGS[i + 1] >= 0.88 else MAT_FUSELAGE
        for j in range(_FUSE_SIDES):
            j2 = (j + 1) % _FUSE_SIDES
            part.face((a[j], a[j2], b[j2], b[j]), material)
    _finalize_closed(part)
    scene.merge(part)


# ------------------------------------------------------------------- kanat


def _build_wing_pair(
    stations: list[dict[str, float]],
    thickness: float,
    camber: float,
    camber_pos: float,
    material: int,
    tip_material: int,
    scene: _Scene,
) -> None:
    """Kök→uç istasyonlarından iki yarım kanat (aynalı) — kapalı hacim, dışa sargı."""
    ring = _airfoil_ring(thickness, camber, camber_pos)
    for sign in (1.0, -1.0):
        part = _Part(material)
        rings: list[list[int]] = []
        for st in stations:
            dx = st["x_te"] - st["x_le"]
            dz = st["z_te"]
            chord = max(st["chord"], abs(dx), 1e-6)
            norm = math.hypot(dx, dz) or 1.0
            # kord doğrultusuna dik "yukarı" birim vektör (x–z düzleminde)
            nx, nz = dz / norm, -dx / norm
            row: list[int] = []
            for s, off in ring:
                off_m = off * chord
                x = st["x_le"] + s * dx + nx * off_m
                z = st["z"] + s * dz + nz * off_m
                row.append(part.vertex((x, sign * st["y"], z)))
            rings.append(row)
        _strip_quads(part, rings)
        _cap(part, rings[-1], tip_material)
        _cap(part, rings[0], material)
        _finalize_closed(part)
        scene.merge(part)


# ----------------------------------------------------- yatay / dikey stabilize


def _build_hstab(
    eff: dict[str, Any],
    points: list[tuple[float, float, float] | None],
    scene: _Scene,
) -> None:
    """Yatay stabilize: iskelet kök LE/TE + uç noktasından 3 istasyonlu yüzey."""
    if len(points) >= 27:
        root_le, root_te = points[23], points[24]
        tip_pts = [points[25], points[26]]
    elif len(points) >= 15:
        root_le, root_te = points[11], points[12]
        tip_pts = [points[13], points[14]]
    else:
        return
    if root_le is None or root_te is None:
        return
    root_chord = abs(root_le[0] - root_te[0])
    if root_chord <= 1e-6:
        return
    valid_tips = [p for p in tip_pts if p is not None and abs(p[1]) > 1e-6]
    if valid_tips:
        x_tip = sum(p[0] for p in valid_tips) / len(valid_tips)
        z_tip = sum(p[2] for p in valid_tips) / len(valid_tips)
        half_span = max(abs(p[1]) for p in valid_tips)
    else:
        half_span = _or(eff.get("hstab_span_m"), 0.3 * root_chord * 3.0) / 2.0
        x_tip = root_le[0] - 0.6 * root_chord
        z_tip = root_le[2]
    if half_span <= 1e-6:
        return
    tip_chord = _HSTAB_TIP_CHORD_RATIO * root_chord
    x_tip_le = x_tip + 0.5 * tip_chord
    x_tip_te = x_tip - 0.5 * tip_chord
    z_root_te = root_te[2] - root_le[2]
    stations: list[dict[str, float]] = []
    steps = 3
    for i in range(steps + 1):
        f = i / steps
        stations.append(
            {
                "y": half_span * f,
                "x_le": root_le[0] + (x_tip_le - root_le[0]) * f,
                "x_te": root_te[0] + (x_tip_te - root_te[0]) * f,
                "chord": root_chord + (tip_chord - root_chord) * f,
                "z": root_le[2] + (z_tip - root_le[2]) * f,
                "z_te": z_root_te * (1.0 - f),
            }
        )
    _build_wing_pair(stations, 0.07, 0.0, 0.4, MAT_HSTAB, MAT_HSTAB, scene)


def _build_fin(
    eff: dict[str, Any],
    points: list[tuple[float, float, float] | None],
    length: float,
    tail_x: float,
    scene: _Scene,
) -> None:
    """Dikey stabilize: kuyruk üstüne oturan süpürük düzlem (4 dikey istasyon)."""
    tip_index = 27 if len(points) >= 28 else (15 if len(points) >= 16 else -1)
    if tip_index < 0:
        return
    tip = points[tip_index]
    base_pt = points[3] if len(points) > 3 else None
    tail_pt = points[4] if len(points) > 4 else None
    if tip is None or base_pt is None:
        return
    z_base = base_pt[2]
    top_z = tip[2]
    if top_z <= z_base + 1e-6:
        height = _or(eff.get("fin_height_m"), 0.25 * length)
        if height <= 1e-6:
            return
        top_z = z_base + height
    if tail_pt is not None and abs(tail_pt[0] - tail_x) < 10.0:
        root_te_x = min(tail_pt[0], tip[0])
    else:
        root_te_x = tail_x
    root_chord = max(_FIN_ROOT_CHORD_PER_L * length, 0.0)
    if root_chord <= 1e-6:
        return
    root_le_x = root_te_x + root_chord
    tip_le_x = min(tip[0], root_le_x - 0.08 * root_chord)
    tip_chord = _FIN_TIP_CHORD_RATIO * root_chord
    tip_te_x = tip_le_x - tip_chord
    ring = _airfoil_ring(0.06, 0.0, 0.4)
    part = _Part(MAT_FIN)
    rings: list[list[int]] = []
    steps = 3
    for i in range(steps + 1):
        f = i / steps
        z = z_base + (top_z - z_base) * f
        x_le = root_le_x + (tip_le_x - root_le_x) * f
        x_te = root_te_x + (tip_te_x - root_te_x) * f
        chord = max(abs(x_le - x_te), 1e-6)
        dx = x_te - x_le
        row: list[int] = []
        for s, off in ring:
            row.append(part.vertex((x_le + s * dx, off * chord, z)))
        rings.append(row)
    _strip_quads(part, rings)
    _cap(part, rings[-1], MAT_ACCENT)
    _cap(part, rings[0], MAT_FIN)
    _finalize_closed(part)
    scene.merge(part)


# ------------------------------------------------------------------ kokpit camı


def _build_canopy(
    nose_x: float,
    tail_x: float,
    length: float,
    skel: list[tuple[float, float, float]],
    scene: _Scene,
) -> None:
    """Kokpit camı: gövde sırtına oturan yarım-elips kabarcık (açık taban)."""
    x_front = nose_x - 0.085 * length
    x_back = nose_x - 0.345 * length
    arc = 7
    inner = 5
    part = _Part(MAT_CANOPY)

    def base_z(x: float) -> float:
        top = _fuselage_top_z(x, nose_x, tail_x, length, skel)
        return top - 0.060 * _fuse_radii((nose_x - x) / max(nose_x - tail_x, 1e-6))[1] * length

    rows: list[list[int]] = []
    for i in range(1, inner + 1):
        t = i / (inner + 1)
        env = math.sin(math.pi * t) ** 0.55
        x = x_front + (x_back - x_front) * t
        bz = base_z(x)
        hw = 0.031 * length * env
        hz = 0.038 * length * env
        skirt = 0.030 * length * env   # yan kenarlar gövdeye gömülsün (boşluk olmasın)
        row: list[int] = []
        for j in range(arc):
            ang = math.pi * j / (arc - 1)
            row.append(
                part.vertex(
                    (x, hw * math.cos(ang),
                     bz + hz * math.sin(ang) - skirt * (1.0 - math.sin(ang)))
                )
            )
        rows.append(row)
    front = part.vertex((x_front, 0.0, base_z(x_front)))
    back = part.vertex((x_back, 0.0, base_z(x_back)))
    for j in range(arc - 1):
        part.face((front, rows[0][j], rows[0][j + 1]))
        part.face((back, rows[-1][j + 1], rows[-1][j]))
    _strip_quads(part, rows)
    cx = (x_front + x_back) / 2.0
    cy = 0.0
    cz = sum(v[2] for v in part.verts) / len(part.verts) - 0.04 * length
    _finalize_outward(part, (cx, cy, cz))
    scene.merge(part)


# ------------------------------------------------------------------ giriş noktası


def _skeleton(
    points: list[tuple[float, float, float] | None], nose_x: float, tail_x: float
) -> list[tuple[float, float, float]]:
    """Gövde omurgası: geçerli iskelet noktaları x azalan sırada; yoksa düz çizgi."""
    skel: list[tuple[float, float, float]] = []
    for i in range(5):
        if i < len(points) and points[i] is not None:
            skel.append(points[i])  # type: ignore[arg-type]
    skel.sort(key=lambda p: -p[0])
    xs = [p[0] for p in skel]
    if len(skel) >= 2 and all(xs[i] > xs[i + 1] for i in range(len(xs) - 1)):
        return skel
    return [(nose_x, 0.0, 0.0), ((nose_x + tail_x) / 2.0, 0.0, 0.0), (tail_x, 0.0, 0.0)]


def derive_surface(mesh: Any) -> dict[str, Any] | None:
    """``aircraft_mesh.json`` içeriğinden 3B uçak yüzeyi türetir (deterministik).

    Args:
        mesh: ``aircraft_mesh.json`` sözlüğü (28 nokta/38 kenar gerçek
            exporter çıktısı ya da demo iskeleti; 16 sayısal nokta gerekir).

    Returns:
        ``{"v": [[x, y, z], ...], "q": [[mat, i, j, k, l], ...],
        "t": [[mat, i, j, k], ...]}`` ya da iskelet sayısal değilse/eksikse
        ``None`` (yer tutucu stub, boş mesh).
    """
    if not isinstance(mesh, dict):
        return None
    meta = mesh.get("meta") if isinstance(mesh.get("meta"), dict) else {}
    wing = mesh.get("wing") if isinstance(mesh.get("wing"), dict) else {}
    raw_points = mesh.get("points") or mesh.get("nodes") or []
    if not isinstance(raw_points, list):
        return None
    points = [_point(p) for p in raw_points]
    if len(points) < 16 or any(p is None for p in points[:16]):
        return None
    nose = points[0]
    tail = points[4]
    if nose is None or tail is None:
        return None
    nose_x, tail_x = nose[0], tail[0]
    # Etkin meta: üst düzey alanlar + meta (meta önceliklidir).
    eff: dict[str, Any] = {
        k: v
        for k, v in mesh.items()
        if k not in ("points", "edges", "nodes", "segments", "wing", "meta", "provenance")
    }
    eff.update(meta)
    if not isinstance(eff.get("morph_genes"), dict) and isinstance(
        mesh.get("morph_genes"), dict
    ):
        eff["morph_genes"] = mesh["morph_genes"]
    raw_length = _finite(eff.get("fuselage_length_m"))
    length = raw_length if raw_length is not None and raw_length > 0.0 else abs(nose_x - tail_x)
    if length <= 1e-6 or nose_x <= tail_x:
        return None
    skel = _skeleton(points, nose_x, tail_x)
    scene = _Scene()
    _build_fuselage(nose_x, tail_x, length, skel, scene)
    stations = _wing_stations(eff, wing, points)
    if stations is not None:
        thickness, camber, camber_pos = _airfoil_params(eff, wing)
        _build_wing_pair(stations, thickness, camber, camber_pos, MAT_WING, MAT_ACCENT, scene)
    _build_hstab(eff, points, scene)
    _build_fin(eff, points, length, tail_x, scene)
    _build_canopy(nose_x, tail_x, length, skel, scene)
    if not scene.q and not scene.t:
        return None
    return {"v": scene.v, "q": scene.q, "t": scene.t}
