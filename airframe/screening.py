"""W11-SCREEN — uçurmadan hızlı doğrulama kapısı (``screen_definition``).

Plan ``docs/w11_plan.md`` §2.5 + §5: bir ``aircraft_def`` tanımını (v1.1
zorunlu blokları + v1.2 ``topology`` / ``control_surfaces`` / ``morphing`` /
``mass_balance``) JSBSim uçuşuna sokmadan önce deterministik olarak eler ya da
geçirir. Girdi **mutasyona uğratılmaz** (``AircraftDefinition`` ya da ``dict``);
çıktı ``timing_s`` dışında iki çağrıda birebir aynıdır ve NaN/Inf taşımaz
(sonlu olmayan her değer ``None`` olur, ilgili kontrol ret nedeni üretir).

Dönüş sözleşmesi
----------------
``{"ok": bool, "reasons": [str, ...], "checks": {"schema", "limits", "mass",
"aero", "stability", "control", "modes"}, "metrics": {...}, "timing_s": float,
"summary": str}`` (+ ek alanlar: ``layout``, ``screening_version``,
``timing_note``; her ``checks[p]`` sözlüğünde ``ok`` ve ``reasons`` vardır,
alt kontrollerde ``detail`` bulunabilir).

Kontroller, eşikler ve gerekçeler
---------------------------------
1. ``schema`` — ``AircraftDefinition.from_dict`` hatasız çalışmalı; varsa
   ``topology.layout`` şema enum'undan (``conventional, flying_wing, canard,
   tandem, v_tail, bwb, boxwing, lifting_body``) olmalı; ``control_surfaces``
   (ad/kinds/surface/side/span_frac/chord_frac/deflection_max_deg/mix),
   ``morphing`` ve ``mass_balance`` blokları v1.2 şema aralıklarında olmalı.
   Ret kodları ``"schema:..."``. Şema geçmezse diğer kontroller atlanır
   (``ok=False, skipped=True``) — anlamsız ikincil nedenler üretilmez.
2. ``limits`` — ``definition.validate_limits(box)`` (varsayılan
   ``DEFAULT_LIMIT_BOX``; ``box=`` özel kutu) boş dönmeli. Her ihlal
   ``"limits:<validate_limits mesajı>"`` olur; kutu sabittir, sessiz kırpma
   yoktur (plan §2 karar 15). Yalnız tasarım uzayı (geometri) denetlenir.
3. ``mass`` — ``estimate_mass_budget(definition)``:
   * ``0 < empty_kg <= mtow_kg`` (bütçe boş kütlesi; tanımın kendi
     ``mass.empty_kg <= mass.mtow_kg`` koşulu şemada zaten zorunlu),
     atalet ``ixx, iyy, izz > 0`` ve sonlu (tüm değerler pozitif olmalı;
     negatif/sıfır/NaN ret);
   * kanat yüklemesi ``mtow_kg / S ∈ [80, 650] kg/m²`` (``S`` =
     ``geometry.wing_area_m2`` = aero referans alanı): 80 altı hafif/oyuncak
     sınıf, 650 üstü taşınamaz yük (F-16 sınıfı ≈ 430 kg/m²);
   * itki/ağırlık ``engine.count · max_thrust_n / (mtow_kg · 9.80665) ≥ 0.18``:
     F-16 sınıfı ≈ 1.0–1.2; 0.18 altı tırmanış/trim payı olmayan adaydır.
   Ret kodları: ``"empty_kg:..."``, ``"wing_loading:..."``,
   ``"thrust_to_weight:..."``, ``"mass:hesaplanamadı:..."``.
4. ``aero`` — ``estimate_aircraft_aero(defn, with_grid=False)`` (plan §2.5:
   ~0.45–0.60 s ısınmış; ilk çağrı süreçte AeroSandbox ısınmasıyla ~5–9 s):
   * ``aero["ok"] is True`` ve trim yakınsamış (``trim_converged is True``);
   * ``CL_trim ∈ [0.15, 0.95]`` (CL_TRIM_TARGET = 0.45 ± Newton toleransı;
     aralık fiziksel taşıma bandı) ve ``L/D_trim ≥ 5.0`` (plan §5 alt sınırı;
     5 altı sürüklemesi aşırı, menzil/trim güvenilmez);
   * ``CL_approach ∈ [0.15, 0.95]`` ve ``> 0`` (LiftingLine CLmax/1.3²;
     yaklaşma sınıfı ~1.3 Vs);
   * trim elevator sapması ``|delta_e_trim| ≤ 0.85 · delta_max_deg`` (plan
     §2.5: trim çözümü doygunluk payında kalmalı).
   Ret kodları: ``"aero:..."``, ``"trim_converged:false"``, ``"cl_trim:..."``,
   ``"ld_trim:..."``, ``"cl_approach:..."``, ``"delta_e_trim:..."``.
5. ``stability`` — AeroBuildup türevleri (1/rad):
   * ``static_margin = (x_np − x_cg)/MAC ∈ [0.02, 0.65]`` (plan §2.5; uçan
     kanat alt sınırı dahil; 0.02 altı kararsıza yakın, 0.65 üstü uçuşta
     denenmemiş);
   * ``Cma < 0`` (boyuna statik kararlılık işareti);
   * tutarlılık: ``−Cma/CLa`` ile ``static_margin`` arasındaki fark
     ``≤ 0.02`` MAC olmalı ve ``CLa > 0`` (kanat-gövde karışımı çelişkisi).
   Ret kodları: ``"static_margin:..."``, ``"cma:..."``, ``"cla:..."``,
   ``"static_margin_consistency:..."``.
6. ``control`` — kanal türevleri derece girdi başına (``*_ddelta_deg``):
   * elevator: ``|dCm/dδe| · δe_max ≥ 0.05`` (mutlak değer: canard'da
     ``dCm/dδe < 0`` ve ``dCL/dδe < 0`` fizikseldir, otorite büyüklükle
     ölçülür);
   * aileron: kanal açık, ``|dCl/dδa| ≥ 0.002 1/°`` ve sürekli yatış hızı
     ``p_ss = |dCl/dδa| · δa_max / |Clp| · (2·V/b) ≥ 25 °/s`` (dönüşüm rad→derece;
     türev 1/derece, δa_max derece → çarpım boyutsuz ΔCl);
   * referans hız: ``V = sqrt(2 · mtow · g / (ρ0 · S · CL_approach))``,
     ``ρ0 = 1.225 kg/m³``; ``CL_approach`` geçersiz/NaN ise ``60.0 m/s``
     varsayılır — bu **ret nedeni değildir**, ``detail`` alanına not düşülür;
   * yaw: ``rudder.available is False`` iken tailless düzenlerde
     (``flying_wing, bwb, lifting_body``) muaf:
     ``checks.control.yaw = {"ok": True, "waived": True, "reason": "yaw
     yüzeyi yok (tailless)"}``; diğer düzenlerde kanal açık olmalı,
     ``|dCn/dδr| · δr_max ≥ 0.015`` ve ``dCn/dδr > 0`` (negatif işaret ret).
   Ret kodları: ``"elevator_authority:..."``, ``"aileron:kanal_yok"``,
   ``"aileron_cl_delta:..."``, ``"roll_rate:..."``, ``"yaw_authority:..."``,
   ``"yaw_sign:..."``.
7. ``modes`` — doğrusallaştırılmış yaklaşık modlar (Etkin/Lo-Flug kanat-gövde
   türevleri; tüm türevler 1/rad, atalet ``mass_budget.inertia`` kg·m²):

   Uçuş koşulu (yaklaşma sınıfı): ``V = V_ref`` (yukarıdaki formül; geçersizse
   60 m/s), ``q = 0.5 · ρ0 · V²``, ``S, b, c`` = aero referans alanı, açıklık,
   MAC; ``m = mtow_kg``, ``g = 9.80665``; ``Ixx, Iyy, Izz`` bütçeden.

   * **Kısa periyot** (α ≈ θ, hız değişimi ve ``Z_α/(mV)`` terimi ihmal;
     ``M_α = q·S·c·Cma``, ``M_q = q·S·c·Cmq·c/(2V)``):
     ``ωn_sp² = −(q·S·c / Iyy) · Cma``
     ``2ζ_sp·ωn_sp = −(q·S·c² / (2·Iyy·V)) · Cmq``
     Eşikler: ``ωn_sp ≥ 0.3 rad/s`` (yeterli boyuna çeviklik/geri besleme
     bandı), ``ζ_sp ≥ 0.05`` (en az hafif sönüm).
   * **Phugoid** (enerji formülü; sabit CL, itki = direnç):
     ``ωn_ph = sqrt(2) · g / V``
     ``ζ_ph = CD_trim / (sqrt(2) · CL_trim)`` (``CD_trim`` yoksa
     ``CD0 + CL_trim² / (π · AR · 0.8)``).
     Eşik: ``ζ_ph ≥ −0.05`` (hafif negatif tolerans; klasik yaklaşım
     sönümü küçük pozitif verir).
   * **Holland roll** (β kaynaklı yaw kütlesi + yaw sönümü; ``Y_β/(mV)``
     terimi ihmal):
     ``ωn_dr² = (q·S·b / Izz) · Cnb``
     ``2ζ_dr·ωn_dr = −(q·S·b² / (2·Izz·V)) · Cnr``
     Eşik: ``ζ_dr ≥ 0`` (holland roll kararlı; ``ωn_dr > 0`` gerekir).
   * **Spiral** (4 durumlu yanal sistem β, p, r, φ'de hızlı köklerin
     ayrılmasıyla; ``L_β = (qSb/Ixx)·Clb``, ``L_p = (qSb²/(2IxxV))·Clp``,
     ``L_r = (qSb²/(2IxxV))·Clr``, ``N_β = (qSb/Izz)·Cnb``,
     ``N_p = (qSb²/(2IzzV))·Cnp``, ``N_r = (qSb²/(2IzzV))·Cnr``,
     ``Y_β = (qS/(mV))·CYb``):
     ``a0 = (g/V)·(L_β·N_r − L_r·N_β)``  [∝ ``Clb·Cnr − Clr·Cnb``]
     ``a1 = (−Y_β)·(L_p·N_r − L_r·N_p) + L_β·N_p − L_p·N_β − (g/V)·L_β``
     ``λ_s ≈ −a0 / a1``, ``T2 = ln(2) / |λ_s|`` (kararlıda yarılanma,
     kararsızda ikiye katlanma süresi).
     Kural (gevşek ama belgeli): ``T2 ≤ 200 s`` **veya** holland roll
     kararlı (``ζ_dr ≥ 0`` ve ``ωn_dr > 0``); ikisinden biri sağlanırsa
     spiral geçer, hiçbiri sağlanmazsa ret.
   Sayısal güvenlik: sıfır/negatif ayırıcı (``ωn² ≤ 0``, ``|a1| ≈ 0``,
   ``|λ_s| ≈ 0``) ya da sonlu olmayan sonuç → ``NaN``/``inf`` üretilmez,
   ilgili metrik ``None`` olur ve mod kontrolü
   ``"modes:hesaplanamadı:<mod>"`` nedeniyle başarısız sayılır. Eşik altı
   değerler ``"modes:short_period_wn:0.250<0.30"`` biçiminde raporlanır.

``metrics`` alanları: ``layout, mixer, static_margin, alpha_trim_deg,
delta_e_trim_deg, cl_trim, cl_approach, ld_trim, cl_max, roll_rate_dps,
yaw_authority, elevator_authority, empty_kg, wing_loading_kg_m2,
thrust_to_weight, modes{short_period{wn,zeta}, phugoid{wn,zeta},
dutch_roll{wn,zeta}, spiral{t2_s}}``.

Bilinen sınırlar
----------------
* AeroBuildup yarı ampirik bir yöntemdir (plan §2.1 notu); türevler stok
  JSBSim tablolarından 4–15× farklı olabilir — ekran mutlak doğruluk değil
  geometri-duyarlı tutarlılık kapısıdır. ``Cma`` / ``static_margin``
  tutarlılığı AeroBuildup içinde aynı çalışma noktasından gelir.
* Modlar yaklaşık doğrusallaştırılmıştır (hesaplanmış türevler + kavramsal
  atalet); PX4/JSBSim uçuş kalitesi garantisi değildir, yalnız kaba ön elemedir.
* Kütle bütçesi kavramsal sınıf katsayılarıdır (±%20–30 bant); bütçe boş
  kütlesi tanımınkinden farklıysa yalnız bütçe değeri kullanılır.
* Tailless muafiyeti yalnız ``rudder.available is False`` iken geçerlidir;
  kanat üzerinde dikey yüzey tanımlanmışsa yaw kontrolü normal denetlenir.
* Süre: ``timing_s`` gerçek ölçümdür (``perf_counter``); süreç başına ilk
  çağrı AeroSandbox/NeuralFoil ısınması (~5–9 s) içerebilir, sıcak çağrı
  hedefi ≤ 0.6 s'dir (aero ``with_grid=False`` ~0.45–0.60 s + kütle ~ms).

Sahiplik: W11-SCREEN (docs/w11_plan.md §2.5, §4).
"""

from __future__ import annotations

import math
import time
from typing import Any

from .aero_model import estimate_aircraft_aero
from .definition import AircraftDefinition
from .limit_box import DEFAULT_LIMIT_BOX, LimitBox
from .mass_budget import estimate_mass_budget

__all__ = [
    "SCREENING_VERSION",
    "TAILLESS_LAYOUTS",
    "VALID_LAYOUTS",
    "screen_definition",
]

#: Sonuç sözlüğü sürümü (``result["screening_version"]``).
SCREENING_VERSION: str = "w11_screening/1.0"

#: Yerçekimi ivmesi (m/s²; JSBSim/plan birim sözleşmesi).
G0: float = 9.80665

#: Deniz seviyesi standart hava yoğunluğu (kg/m³; referans hız formülü).
RHO0_KG_M3: float = 1.225

#: ``topology.layout`` şema enum'u (plan §1.1 / contracts v1.2.0).
VALID_LAYOUTS: tuple[str, ...] = (
    "conventional",
    "flying_wing",
    "canard",
    "tandem",
    "v_tail",
    "bwb",
    "boxwing",
    "lifting_body",
)

#: Yaw yüzeyi olmayan (tailless) düzenler — yaw kontrolü muafiyeti (plan §2.5).
#: ``bwb`` ve ``lifting_body`` de kanat-gövde bütünleşik tailless ailelerdir.
TAILLESS_LAYOUTS: frozenset[str] = frozenset({"flying_wing", "bwb", "lifting_body"})

#: ``control_surfaces[]`` şema enum'ları (plan §1.1).
SURFACE_KINDS: tuple[str, ...] = (
    "elevator", "aileron", "rudder", "elevon", "ruddervator", "canard",
    "flaperon", "speedbrake", "flap", "tvc",
)
SURFACE_MOUNTS: tuple[str, ...] = ("wing", "htail", "vtail", "canard", "engine")
SURFACE_SIDES: tuple[str, ...] = ("both", "left", "right", "center")
MIX_CHANNELS: tuple[str, ...] = ("elevator", "aileron", "rudder")
MORPH_AXES: tuple[str, ...] = ("twist", "camber", "sweep", "span", "dihedral")
MORPH_MODES: tuple[str, ...] = ("static", "quasi_static")

#: Kontrol adları — ``checks`` sözlüğünün sabit anahtar sırası.
CHECK_NAMES: tuple[str, ...] = (
    "schema", "limits", "mass", "aero", "stability", "control", "modes",
)

# --- Kütle eşikleri ---------------------------------------------------------
#: Kanat yüklemesi bandı (kg/m²): 80 altı hafif/oyuncak sınıf, 650 üstü aşırı
#: yük (F-16 sınıfı 12000/27.87 ≈ 430 kg/m²).
MIN_WING_LOADING_KG_M2: float = 80.0
MAX_WING_LOADING_KG_M2: float = 650.0

#: İtki/ağırlık alt sınırı (MTOW, toplam itki count·max_thrust_n): F-16 sınıfı
#: ≈ 1.0–1.2; 0.18 altı tırmanış/trim payı olmayan adaydır.
MIN_THRUST_TO_WEIGHT: float = 0.18

# --- Aero eşikleri ----------------------------------------------------------
#: Trim L/D alt sınırı (plan §5: L/D ≥ 5; altı sürüklemesi aşırı).
MIN_LD_TRIM: float = 5.0

#: CL_trim fiziksel bandı (CL_TRIM_TARGET = 0.45 ± Newton toleransı).
MIN_CL_TRIM: float = 0.15
MAX_CL_TRIM: float = 0.95

#: CL_approach bandı (LiftingLine CLmax / 1.3²; pozitif ve taşıma bandında).
MIN_CL_APPROACH: float = 0.15
MAX_CL_APPROACH: float = 0.95

#: Trim elevator sapması doygunluk payı (plan §2.5: |δe_trim| ≤ 0.85·δe_max).
TRIM_DEFLECTION_MARGIN: float = 0.85

# --- Kararlılık eşikleri ----------------------------------------------------
#: Statik marj bandı (plan §2.5; uçan kanat alt sınırı dahil). W12.12: üst sınır
#: 0,40 → 0,65. AeroSandbox marjı JSBSim'dekinden ~0,45 yüksektir ve 0,40
#: uçabilen uzun kanatları eliyordu; 0,65 uçuşta denenmiş aralığın sonudur.
#: Asıl kararlılık eleği ``runner_jsbsim.stability`` ölçümüdür.
MIN_STATIC_MARGIN: float = 0.02
MAX_STATIC_MARGIN: float = 0.65

#: ``static_margin`` ile ``−Cma/CLa`` arasındaki izin verilen MAC farkı.
STABILITY_CONSISTENCY_TOL: float = 0.02

# --- Kontrol otoritesi eşikleri ---------------------------------------------
#: Elevator otoritesi: |dCm/dδe|·δe_max (boyutsuz; plan §2.5 ≥ 0.05).
MIN_ELEVATOR_AUTHORITY: float = 0.05

#: Aileron yatış türevi alt sınırı (1/°; ölçülen sınıf ~0.010, 0.002 = %20).
MIN_AILERON_CL_DELTA_DEG: float = 0.002

#: Sürekli yatış hızı alt sınırı (°/s; plan §2.5 ≥ 25 °/s).
MIN_ROLL_RATE_DPS: float = 25.0

#: CL_approach geçersizse kullanılan referans hız (m/s; plan sözleşmesi).
FALLBACK_REFERENCE_SPEED_MS: float = 60.0

#: Yaw otoritesi: |dCn/dδr|·δr_max alt sınırı (plan §2.5 ≥ 0.015).
MIN_YAW_AUTHORITY: float = 0.015

# --- Mod eşikleri -----------------------------------------------------------
#: Kısa periyot doğal frekansı (rad/s) ve sönüm oranı alt sınırları.
MIN_SP_WN_RAD_S: float = 0.3
MIN_SP_ZETA: float = 0.05

#: Phugoid sönüm alt sınırı (hafif negatif tolerans; plan §2.5 ≥ −0.05).
MIN_PHUGOID_ZETA: float = -0.05

#: Phugoid direnç kestiriminde CD_trim yoksa kullanılan Oswald verimi.
PHUGOID_OSWALD_E: float = 0.8

#: Holland roll sönüm alt sınırı (ζ_dr ≥ 0; plan §2.5).
MIN_DUTCH_ROLL_ZETA: float = 0.0

#: Spiral T2 üst sınırı (s; plan §2.5 ≤ 200 s veya holland roll kararlı).
MAX_SPIRAL_T2_S: float = 200.0

#: ``screening.json``'a düşülecek süre notu (ilk çağrı ısınması).
TIMING_NOTE: str = (
    "timing_s gerçek ölçümdür; süreç başına ilk çağrı AeroSandbox/NeuralFoil "
    "ısınması (~5–9 s) içerebilir, sıcak çağrı hedefi ≤ 0.6 s "
    "(aero with_grid=False ~0.45–0.60 s + kütle ~ms)"
)


# =============================================================================
# 1) Sayısal yardımcılar
# =============================================================================


def _is_number(value: Any) -> bool:
    """``bool`` hariç sonlu gerçek sayı mı?"""
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _finite(value: Any) -> float | None:
    """Sonluysa ``float``, değilse ``None`` (sonuçlarda NaN/Inf taşınmaz)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _clean(value: float) -> float:
    """``-0.0`` ve 1e-12 altı gürültüyü 0.0'a normalize eder (deterministik)."""
    number = float(value)
    if abs(number) < 1e-12:
        return 0.0
    return number


def _one_line(text: Any) -> str:
    """Metni tek satıra indirger (özet ve neden kodları tek satır kalır)."""
    return " ".join(str(text).split())


def _fmt_number(value: float) -> str:
    """Kısa, okunabilir sayı biçimi (neden kodlarında)."""
    number = _clean(value)
    if abs(number) >= 100.0:
        return f"{number:.1f}"
    if abs(number) >= 1.0:
        return f"{number:.2f}"
    return f"{number:.3f}"


# =============================================================================
# 2) Şema / blok doğrulama (v1.2 kuralları; Türkçe hata metinleri)
# =============================================================================


def _validate_topology(topology: Any) -> list[str]:
    """``topology`` bloğu: yalnız ``layout`` (zorunlu, şema enum'u)."""
    if topology is None:
        return []
    if not isinstance(topology, dict):
        return [f"topology sözlük olmalı: {type(topology).__name__}"]
    errors: list[str] = []
    extra = sorted(str(key) for key in topology if key != "layout")
    if extra:
        errors.append(f"topology bilinmeyen anahtar: {extra}")
    if "layout" not in topology or topology.get("layout") is None:
        errors.append("topology.layout zorunlu")
    elif not isinstance(topology["layout"], str):
        errors.append(f"topology.layout dizge olmalı: {topology['layout']!r}")
    elif topology["layout"] not in VALID_LAYOUTS:
        errors.append(
            f"topology.layout geçersiz: {topology['layout']!r} "
            f"(geçerli: {', '.join(VALID_LAYOUTS)})"
        )
    return errors


def _validate_frac_pair(value: Any, where: str) -> list[str]:
    """``[a, b]`` kesir çifti: 2 sayı, ikisi de [0, 1] içinde."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return [f"{where} 2 sayılık liste olmalı: {value!r}"]
    errors: list[str] = []
    for index, item in enumerate(value):
        if not _is_number(item):
            errors.append(f"{where}[{index}] sonlu sayı olmalı: {item!r}")
        elif not 0.0 <= float(item) <= 1.0:
            errors.append(f"{where}[{index}] [0, 1] aralığında olmalı: {item!r}")
    return errors


def _validate_control_surfaces(control_surfaces: Any) -> list[str]:
    """``control_surfaces`` dizisi: öğe alanları, enum'lar, aralıklar, ad tekliği."""
    if control_surfaces is None:
        return []
    if not isinstance(control_surfaces, list):
        return [f"control_surfaces liste olmalı: {type(control_surfaces).__name__}"]
    allowed = {
        "name", "kind", "surface", "side", "span_frac", "chord_frac",
        "deflection_max_deg", "mix",
    }
    errors: list[str] = []
    names: list[str] = []
    for index, item in enumerate(control_surfaces):
        where = f"control_surfaces[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{where} sözlük olmalı: {type(item).__name__}")
            continue
        extra = sorted(str(key) for key in item if key not in allowed)
        if extra:
            errors.append(f"{where} bilinmeyen anahtar: {extra}")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{where}.name boş olmayan dizge olmalı: {name!r}")
        else:
            names.append(name.strip())
        kind = item.get("kind")
        if kind not in SURFACE_KINDS:
            errors.append(f"{where}.kind geçersiz: {kind!r}")
        surface = item.get("surface")
        if surface not in SURFACE_MOUNTS:
            errors.append(f"{where}.surface geçersiz: {surface!r}")
        if "side" in item and item["side"] not in SURFACE_SIDES:
            errors.append(f"{where}.side geçersiz: {item['side']!r}")
        for key in ("span_frac", "chord_frac"):
            if key in item:
                errors.extend(_validate_frac_pair(item[key], f"{where}.{key}"))
        if "deflection_max_deg" in item:
            dmax = item["deflection_max_deg"]
            if not _is_number(dmax) or not 1.0 <= float(dmax) <= 45.0:
                errors.append(
                    f"{where}.deflection_max_deg [1, 45] aralığında olmalı: {dmax!r}"
                )
        if "mix" in item:
            mix = item["mix"]
            if not isinstance(mix, dict):
                errors.append(f"{where}.mix sözlük olmalı: {type(mix).__name__}")
            else:
                for key, val in mix.items():
                    if key not in MIX_CHANNELS:
                        errors.append(f"{where}.mix bilinmeyen kanal: {key!r}")
                    elif not _is_number(val) or not -2.0 <= float(val) <= 2.0:
                        errors.append(f"{where}.mix.{key} [-2, 2] aralığında olmalı: {val!r}")
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        errors.append(f"control_surfaces adları benzersiz olmalı: {duplicates}")
    return errors


def _validate_morphing(morphing: Any) -> list[str]:
    """``morphing`` bloğu (tüm alanlar opsiyonel; şema aralıkları)."""
    if morphing is None:
        return []
    if not isinstance(morphing, dict):
        return [f"morphing sözlük olmalı: {type(morphing).__name__}"]
    allowed = {"enabled", "axis", "range_deg", "mode"}
    errors: list[str] = []
    extra = sorted(str(key) for key in morphing if key not in allowed)
    if extra:
        errors.append(f"morphing bilinmeyen anahtar: {extra}")
    if "enabled" in morphing and not isinstance(morphing["enabled"], bool):
        errors.append(f"morphing.enabled bool olmalı: {morphing['enabled']!r}")
    if "axis" in morphing and morphing["axis"] not in MORPH_AXES:
        errors.append(f"morphing.axis geçersiz: {morphing['axis']!r}")
    if "mode" in morphing and morphing["mode"] not in MORPH_MODES:
        errors.append(f"morphing.mode geçersiz: {morphing['mode']!r}")
    if "range_deg" in morphing:
        value = morphing["range_deg"]
        if not _is_number(value) or not 0.0 <= float(value) <= 45.0:
            errors.append(f"morphing.range_deg [0, 45] aralığında olmalı: {value!r}")
    return errors


def _validate_mass_balance(mass_balance: Any) -> list[str]:
    """``mass_balance`` bloğu (tüm alanlar opsiyonel; şema aralıkları)."""
    if mass_balance is None:
        return []
    if not isinstance(mass_balance, dict):
        return [f"mass_balance sözlük olmalı: {type(mass_balance).__name__}"]
    allowed = {
        "cg_fraction", "ixx_slug_ft2", "iyy_slug_ft2", "izz_slug_ft2",
        "ixz_slug_ft2", "items", "wing_kg_m2", "fixed_systems_kg",
    }
    errors: list[str] = []
    extra = sorted(str(key) for key in mass_balance if key not in allowed)
    if extra:
        errors.append(f"mass_balance bilinmeyen anahtar: {extra}")

    def _range(key: str, lo: float | None, hi: float | None, *, lo_open: bool = False) -> None:
        if key not in mass_balance:
            return
        value = mass_balance[key]
        if not _is_number(value):
            errors.append(f"mass_balance.{key} sonlu sayı olmalı: {value!r}")
            return
        number = float(value)
        if lo is not None and (number <= lo if lo_open else number < lo):
            errors.append(f"mass_balance.{key} alt sınırı ihlal ediyor: {value!r}")
        if hi is not None and number > hi:
            errors.append(f"mass_balance.{key} üst sınırı ihlal ediyor: {value!r}")

    _range("cg_fraction", 0.0, 1.0)
    _range("ixx_slug_ft2", 0.0, None, lo_open=True)
    _range("iyy_slug_ft2", 0.0, None, lo_open=True)
    _range("izz_slug_ft2", 0.0, None, lo_open=True)
    _range("ixz_slug_ft2", None, None)
    _range("wing_kg_m2", 0.0, None, lo_open=True)
    _range("fixed_systems_kg", 0.0, None)
    if "items" in mass_balance:
        items = mass_balance["items"]
        if not isinstance(items, list):
            errors.append(f"mass_balance.items liste olmalı: {type(items).__name__}")
        else:
            item_keys = {"name", "mass_kg", "x_m", "y_m", "z_m"}
            for index, item in enumerate(items):
                where = f"mass_balance.items[{index}]"
                if not isinstance(item, dict):
                    errors.append(f"{where} sözlük olmalı: {type(item).__name__}")
                    continue
                item_extra = sorted(str(key) for key in item if key not in item_keys)
                if item_extra:
                    errors.append(f"{where} bilinmeyen anahtar: {item_extra}")
                name = item.get("name")
                if not isinstance(name, str) or not name.strip():
                    errors.append(f"{where}.name boş olmayan dizge olmalı: {name!r}")
                for key in ("mass_kg", "x_m", "y_m", "z_m"):
                    if key not in item:
                        errors.append(f"{where}.{key} zorunlu")
                    elif not _is_number(item[key]):
                        errors.append(f"{where}.{key} sonlu sayı olmalı: {item[key]!r}")
                if _is_number(item.get("mass_kg")) and float(item["mass_kg"]) < 0.0:
                    errors.append(f"{where}.mass_kg negatif olamaz: {item['mass_kg']!r}")
    return errors


def _run_schema(
    definition: Any,
) -> tuple[AircraftDefinition | None, str | None, list[str]]:
    """Şema adımı: tanımı ``AircraftDefinition``'a çözer ve v1.2 bloklarını denetler.

    Returns:
        ``(definition, layout, reasons)``; şema hatasında ``definition=None``
        ve nedenler ``"schema:..."`` önekli olur.
    """
    if isinstance(definition, AircraftDefinition):
        raw: Any = definition.to_dict()
    elif isinstance(definition, dict):
        raw = definition
    else:
        message = (
            "schema:tanım AircraftDefinition ya da sözlük olmalı; "
            f"gelen: {type(definition).__name__}"
        )
        return None, None, [message]
    try:
        defn = AircraftDefinition.from_dict(raw)
    except (KeyError, ValueError, TypeError) as exc:
        if isinstance(exc, KeyError) and exc.args:
            message = exc.args[0]
        else:
            message = str(exc)
        return None, None, [f"schema:{_one_line(message)}"]

    errors: list[str] = []
    errors.extend(_validate_topology(defn.topology))
    errors.extend(_validate_control_surfaces(defn.control_surfaces))
    errors.extend(_validate_morphing(defn.morphing))
    errors.extend(_validate_mass_balance(defn.mass_balance))
    reasons = [f"schema:{_one_line(error)}" for error in errors]
    layout = _resolve_layout_name(defn)
    if reasons:
        return None, layout, reasons
    return defn, layout, []


def _resolve_layout_name(defn: AircraftDefinition) -> str:
    """Etkin düzen adı: ``topology.layout`` öncelikli, yoksa ``tails.kind``/varsayılan."""
    topology = defn.topology if isinstance(defn.topology, dict) else {}
    layout = topology.get("layout")
    if isinstance(layout, str) and layout:
        return layout
    tails = defn.tails if isinstance(defn.tails, dict) else {}
    kind = tails.get("kind")
    if isinstance(kind, str):
        mapping = {
            "conventional": "conventional",
            "t_tail": "conventional",
            "three_surface": "conventional",
            "v_tail": "v_tail",
            "canard": "canard",
            "tailless": "flying_wing",
        }
        if kind in mapping:
            return mapping[kind]
    return "conventional"


# =============================================================================
# 3) Metrikler ve kontrol hesaplayıcıları
# =============================================================================


def _empty_mode_metrics() -> dict[str, Any]:
    """Mod metriklerinin boş (hesaplanamadı) iskeleti."""
    return {
        "short_period": {"wn": None, "zeta": None},
        "phugoid": {"wn": None, "zeta": None},
        "dutch_roll": {"wn": None, "zeta": None},
        "spiral": {"t2_s": None},
    }


def _empty_metrics() -> dict[str, Any]:
    """Şema hatası/atlanan kontrollerde dönen tam metrik iskeleti."""
    return {
        "layout": None,
        "mixer": None,
        "static_margin": None,
        "alpha_trim_deg": None,
        "delta_e_trim_deg": None,
        "cl_trim": None,
        "cl_approach": None,
        "ld_trim": None,
        "cl_max": None,
        "roll_rate_dps": None,
        "yaw_authority": None,
        "elevator_authority": None,
        "empty_kg": None,
        "wing_loading_kg_m2": None,
        "thrust_to_weight": None,
        "modes": _empty_mode_metrics(),
    }


def _safe_inertia(inertia: Any) -> dict[str, float] | None:
    """Bütçe atalet bloğunu doğrular: tüm bileşenler sonlu, Ixx/Iyy/Izz > 0."""
    if not isinstance(inertia, dict):
        return None
    out: dict[str, float] = {}
    for key in ("ixx", "iyy", "izz", "ixz"):
        value = _finite(inertia.get(key))
        if value is None:
            return None
        out[key] = value
    if out["ixx"] <= 0.0 or out["iyy"] <= 0.0 or out["izz"] <= 0.0:
        return None
    return out


def _reference_speed(
    cl_approach: float | None,
    mtow_kg: float | None,
    area_m2: float | None,
    notes: list[str],
) -> float:
    """Yaklaşma referans hızı ``V = sqrt(2·m·g/(ρ0·S·CL_approach))``.

    ``CL_approach`` geçersiz/NaN ise ret nedeni üretmeden ``60.0 m/s``
    varsayılır ve not ``notes`` listesine (``detail`` alanına) yazılır.
    """
    cl = _finite(cl_approach)
    mtow = _finite(mtow_kg)
    area = _finite(area_m2)
    if (
        cl is not None and cl > 0.0
        and mtow is not None and mtow > 0.0
        and area is not None and area > 0.0
    ):
        v2 = 2.0 * mtow * G0 / (RHO0_KG_M3 * area * cl)
        if math.isfinite(v2) and v2 > 0.0:
            return math.sqrt(v2)
    notes.append(
        f"yaklaşma hızı hesaplanamadı (CL_approach={cl!r}, mtow={mtow!r}, "
        f"S={area!r}); {FALLBACK_REFERENCE_SPEED_MS:.1f} m/s varsayıldı"
    )
    return FALLBACK_REFERENCE_SPEED_MS


def _roll_rate_dps(
    dcl_ddelta_deg: float | None,
    delta_max_deg: float | None,
    clp: float | None,
    span_m: float | None,
    v_ref: float | None,
) -> float | None:
    """Sürekli yatış hızı (°/s): ``|dCl/dδa|·δa_max/|Clp|·(2V/b)`` (rad → °)."""
    dcl = _finite(dcl_ddelta_deg)
    dmax = _finite(delta_max_deg)
    clp_v = _finite(clp)
    span = _finite(span_m)
    v_v = _finite(v_ref)
    if (
        dcl is None or dmax is None or clp_v is None
        or span is None or v_v is None
        or dmax <= 0.0 or span <= 0.0 or v_v <= 0.0
        or abs(clp_v) < 1e-12
    ):
        return None
    p_rad = abs(dcl) * dmax / abs(clp_v) * (2.0 * v_v / span)
    if not math.isfinite(p_rad):
        return None
    return math.degrees(p_rad)


def _elevator_control(ctrl_raw: dict[str, Any]) -> tuple[dict[str, Any], list[str], float | None]:
    """Pitch (elevator) otoritesi: ``|dCm/dδe|·δe_max ≥ 0.05`` (mutlak değer)."""
    elev = ctrl_raw.get("elevator") if isinstance(ctrl_raw.get("elevator"), dict) else {}
    available = elev.get("available") is True
    dmax = _finite(elev.get("delta_max_deg")) or 0.0
    dcm = _finite(elev.get("dCm_ddelta_deg"))
    dcl = _finite(elev.get("dCL_ddelta_deg"))
    authority = abs(dcm) * dmax if (available and dcm is not None) else 0.0
    if not math.isfinite(authority):
        authority = 0.0
    reasons: list[str] = []
    if authority < MIN_ELEVATOR_AUTHORITY:
        reasons.append(
            f"elevator_authority:{authority:.4f}<{MIN_ELEVATOR_AUTHORITY:.2f}"
        )
    check = {
        "ok": not reasons,
        "reasons": reasons,
        "available": available,
        "delta_max_deg": dmax,
        "dCm_ddelta_deg": dcm,
        "dCL_ddelta_deg": dcl,
        "authority": _finite(authority),
    }
    return check, reasons, _finite(authority)


def _aileron_control(
    ctrl_raw: dict[str, Any],
    stability: dict[str, Any],
    ref_raw: dict[str, Any],
    *,
    v_ref: float,
    v_notes: list[str],
) -> tuple[dict[str, Any], list[str], float | None]:
    """Roll (aileron) otoritesi: türev alt sınırı + sürekli yatış hızı ≥ 25 °/s."""
    ail = ctrl_raw.get("aileron") if isinstance(ctrl_raw.get("aileron"), dict) else {}
    available = ail.get("available") is True
    dmax = _finite(ail.get("delta_max_deg")) or 0.0
    dcl = _finite(ail.get("dCl_ddelta_deg"))
    abs_dcl = abs(dcl) if (dcl is not None and available) else 0.0
    clp = _finite(stability.get("Clp"))
    span = _finite(ref_raw.get("span_m"))
    reasons: list[str] = []
    rate: float | None = None
    if not available:
        reasons.append("aileron:kanal_yok")
    else:
        if dcl is None or abs_dcl < MIN_AILERON_CL_DELTA_DEG:
            reasons.append(
                f"aileron_cl_delta:{abs_dcl:.4f}<{MIN_AILERON_CL_DELTA_DEG:.4f}"
            )
        rate = _roll_rate_dps(dcl, dmax, clp, span, v_ref)
        if rate is None:
            reasons.append("roll_rate:hesaplanamadı")
        elif rate < MIN_ROLL_RATE_DPS:
            reasons.append(f"roll_rate:{rate:.1f}<{MIN_ROLL_RATE_DPS:.1f}")
    detail = " | ".join(_one_line(note) for note in v_notes)
    check = {
        "ok": not reasons,
        "reasons": reasons,
        "available": available,
        "delta_max_deg": dmax,
        "dCl_ddelta_deg": dcl,
        "Clp": clp,
        "reference_speed_ms": _finite(v_ref),
        "roll_rate_dps": _finite(rate),
        "detail": detail,
    }
    return check, reasons, _finite(rate)


def _yaw_control(ctrl_raw: dict[str, Any], *, layout: str) -> tuple[dict[str, Any], list[str], float]:
    """Yaw (rudder) otoritesi; tailless düzenlerde yüzey yoksa muaf."""
    rud = ctrl_raw.get("rudder") if isinstance(ctrl_raw.get("rudder"), dict) else {}
    available = rud.get("available") is True
    dmax = _finite(rud.get("delta_max_deg")) or 0.0
    dcn = _finite(rud.get("dCn_ddelta_deg"))
    if layout in TAILLESS_LAYOUTS and not available:
        check = {"ok": True, "waived": True, "reason": "yaw yüzeyi yok (tailless)"}
        return check, [], 0.0
    dcn_value = dcn if dcn is not None else 0.0
    authority = abs(dcn_value) * dmax if available else 0.0
    reasons: list[str] = []
    if not available:
        reasons.append(f"yaw_authority:{0.0:.4f}<{MIN_YAW_AUTHORITY:.3f}")
    else:
        if dcn is None or not math.isfinite(authority) or authority < MIN_YAW_AUTHORITY:
            reasons.append(f"yaw_authority:{authority:.4f}<{MIN_YAW_AUTHORITY:.3f}")
        if dcn is not None and dcn < 0.0:
            reasons.append(f"yaw_sign:{dcn:+.5f}<0")
    check = {
        "ok": not reasons,
        "waived": False,
        "reasons": reasons,
        "available": available,
        "delta_max_deg": dmax,
        "dCn_ddelta_deg": dcn,
        "authority": _finite(authority),
    }
    return check, reasons, _finite(authority) or 0.0


# =============================================================================
# 4) Doğrusallaştırılmış modlar (formüller modül docstring'inde açık)
# =============================================================================


def _evaluate_modes(
    stability: dict[str, Any],
    inertia: dict[str, Any] | None,
    reference: dict[str, Any],
    *,
    mtow_kg: float | None,
    v_ref: float | None,
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Yaklaşık kısa periyot, phugoid, holland roll ve spiral modlarını değerlendirir.

    Formüller ve gerekçeler modül docstring'i §7'dedir. Sayısal güvenlik: sıfır
    ya da negatif ayırıcı, eksik türev/atalet veya sonlu olmayan sonuç → ilgili
    metrik ``None`` ve ``"modes:hesaplanamadı:<mod>"`` nedeni.

    Returns:
        ``(metrics_modes, modes_check, reasons)``.
    """
    stab = stability if isinstance(stability, dict) else {}
    ref = reference if isinstance(reference, dict) else {}
    S = _finite(ref.get("area_m2"))
    b = _finite(ref.get("span_m"))
    c = _finite(ref.get("mac_m"))
    V = _finite(v_ref)
    if V is None or V <= 0.0:
        V = FALLBACK_REFERENCE_SPEED_MS
    mtow = _finite(mtow_kg)
    q = 0.5 * RHO0_KG_M3 * V * V
    ref_ok = (
        S is not None and S > 0.0
        and b is not None and b > 0.0
        and c is not None and c > 0.0
    )
    inert = _safe_inertia(inertia)

    # --- Kısa periyot -------------------------------------------------------
    sp_wn: float | None = None
    sp_zeta: float | None = None
    sp_note = ""
    if not ref_ok or inert is None:
        sp_note = "referans alan/açıklık/MAC ya da atalet eksik"
    else:
        cma = _finite(stab.get("Cma"))
        cmq = _finite(stab.get("Cmq"))
        if cma is None or cmq is None:
            sp_note = "Cma/Cmq eksik"
        else:
            wn2 = -(q * S * c / inert["iyy"]) * cma
            if not math.isfinite(wn2) or wn2 <= 0.0:
                sp_note = f"ωn²={_fmt_number(wn2) if math.isfinite(wn2) else 'sonlu değil'}<=0"
            else:
                sp_wn = math.sqrt(wn2)
                damp = -(q * S * c * c / (2.0 * inert["iyy"] * V)) * cmq
                if math.isfinite(damp):
                    zeta_val = damp / (2.0 * sp_wn)
                    if math.isfinite(zeta_val):
                        sp_zeta = zeta_val
                if sp_zeta is None:
                    sp_note = "sönüm sonlu değil"
    sp_reasons: list[str] = []
    if sp_wn is None or sp_zeta is None:
        sp_reasons.append("modes:hesaplanamadı:short_period")
    else:
        if sp_wn < MIN_SP_WN_RAD_S:
            sp_reasons.append(f"modes:short_period_wn:{sp_wn:.3f}<{MIN_SP_WN_RAD_S:.2f}")
        if sp_zeta < MIN_SP_ZETA:
            sp_reasons.append(f"modes:short_period_zeta:{sp_zeta:.3f}<{MIN_SP_ZETA:.2f}")

    # --- Phugoid ------------------------------------------------------------
    ph_wn: float | None = None
    ph_zeta: float | None = None
    ph_note = ""
    if math.isfinite(V) and V > 0.0:
        ph_wn = math.sqrt(2.0) * G0 / V
    cl_trim = _finite(stab.get("CL_trim"))
    cd_trim = _finite(stab.get("CD_trim"))
    ar = _finite(ref.get("aspect_ratio"))
    cd_eff = cd_trim
    if cd_eff is None and cl_trim is not None and cl_trim > 0.0 and ar is not None and ar > 0.0:
        cd0 = _finite(stab.get("CD0"))
        if cd0 is not None:
            cd_eff = cd0 + cl_trim * cl_trim / (math.pi * ar * PHUGOID_OSWALD_E)
    if cl_trim is None or cl_trim <= 0.0 or cd_eff is None:
        ph_note = "CL_trim/CD_trim eksik"
    else:
        zeta_ph = cd_eff / (math.sqrt(2.0) * cl_trim)
        if math.isfinite(zeta_ph):
            ph_zeta = zeta_ph
        else:
            ph_note = "ζ_ph sonlu değil"
    ph_reasons: list[str] = []
    if ph_wn is None or not math.isfinite(ph_wn) or ph_wn <= 0.0 or ph_zeta is None:
        ph_reasons.append("modes:hesaplanamadı:phugoid")
    elif ph_zeta < MIN_PHUGOID_ZETA:
        ph_reasons.append(f"modes:phugoid_zeta:{ph_zeta:.3f}<{MIN_PHUGOID_ZETA:.2f}")

    # --- Holland roll -------------------------------------------------------
    dr_wn: float | None = None
    dr_zeta: float | None = None
    dr_note = ""
    if not ref_ok or inert is None:
        dr_note = "referans alan/açıklık/MAC ya da atalet eksik"
    else:
        cnb = _finite(stab.get("Cnb"))
        cnr = _finite(stab.get("Cnr"))
        if cnb is None or cnr is None:
            dr_note = "Cnb/Cnr eksik"
        else:
            wn2 = (q * S * b / inert["izz"]) * cnb
            if not math.isfinite(wn2) or wn2 <= 0.0:
                dr_note = f"ωn²={_fmt_number(wn2) if math.isfinite(wn2) else 'sonlu değil'}<=0"
            else:
                dr_wn = math.sqrt(wn2)
                damp = -(q * S * b * b / (2.0 * inert["izz"] * V)) * cnr
                if math.isfinite(damp):
                    zeta_val = damp / (2.0 * dr_wn)
                    if math.isfinite(zeta_val):
                        dr_zeta = zeta_val
                if dr_zeta is None:
                    dr_note = "sönüm sonlu değil"
    dr_reasons: list[str] = []
    dr_stable = False
    if dr_wn is None or dr_zeta is None:
        dr_reasons.append("modes:hesaplanamadı:dutch_roll")
    else:
        dr_stable = dr_wn > 0.0 and dr_zeta >= MIN_DUTCH_ROLL_ZETA
        if dr_zeta < MIN_DUTCH_ROLL_ZETA:
            dr_reasons.append(f"modes:dutch_roll_zeta:{dr_zeta:.3f}<{MIN_DUTCH_ROLL_ZETA:.2f}")

    # --- Spiral -------------------------------------------------------------
    sp_t2: float | None = None
    spiral_note = ""
    if not ref_ok or inert is None or mtow is None or mtow <= 0.0:
        spiral_note = "referans/atalet/kütle eksik"
    else:
        clb = _finite(stab.get("Clb"))
        cnb = _finite(stab.get("Cnb"))
        cnr = _finite(stab.get("Cnr"))
        clr = _finite(stab.get("Clr"))
        clp = _finite(stab.get("Clp"))
        cnp = _finite(stab.get("Cnp"))
        cyb = _finite(stab.get("CYb"))
        if any(value is None for value in (clb, cnb, cnr, clr, clp)):
            spiral_note = "yanal türev eksik"
        else:
            qsb = q * S * b
            qsb2_v = q * S * b * b / (2.0 * V)
            l_beta = (qsb / inert["ixx"]) * clb
            n_beta = (qsb / inert["izz"]) * cnb
            l_p = (qsb2_v / inert["ixx"]) * clp
            l_r = (qsb2_v / inert["ixx"]) * clr
            n_p = (qsb2_v / inert["izz"]) * (cnp if cnp is not None else 0.0)
            n_r = (qsb2_v / inert["izz"]) * cnr
            y_beta = (q * S / (mtow * V)) * (cyb if cyb is not None else 0.0)
            g_v = G0 / V
            a0 = g_v * (l_beta * n_r - l_r * n_beta)
            a1 = (
                (-y_beta) * (l_p * n_r - l_r * n_p)
                + l_beta * n_p - l_p * n_beta - g_v * l_beta
            )
            if not (math.isfinite(a0) and math.isfinite(a1)) or abs(a1) < 1e-12:
                spiral_note = "a1≈0 (sıfır ayırıcı)"
            else:
                lam = -a0 / a1
                if not math.isfinite(lam) or abs(lam) < 1e-12:
                    spiral_note = "λ≈0 (sıfır ayırıcı)"
                else:
                    t2 = math.log(2.0) / abs(lam)
                    if math.isfinite(t2):
                        sp_t2 = t2
                    else:
                        spiral_note = "T2 sonlu değil"
    spiral_reasons: list[str] = []
    if sp_t2 is not None and sp_t2 <= MAX_SPIRAL_T2_S:
        spiral_ok = True
        spiral_criterion = "spiral_t2<=200"
    elif dr_stable:
        spiral_ok = True
        spiral_criterion = "holland_roll_kararlı"
    else:
        spiral_ok = False
        spiral_criterion = "yok"
        if sp_t2 is None:
            spiral_reasons.append("modes:hesaplanamadı:spiral")
        else:
            spiral_reasons.append(f"modes:spiral_t2:{sp_t2:.1f}>{MAX_SPIRAL_T2_S:.1f}")

    reasons = sp_reasons + ph_reasons + dr_reasons + spiral_reasons
    metrics_modes = {
        "short_period": {"wn": _finite(sp_wn), "zeta": _finite(sp_zeta)},
        "phugoid": {"wn": _finite(ph_wn), "zeta": _finite(ph_zeta)},
        "dutch_roll": {"wn": _finite(dr_wn), "zeta": _finite(dr_zeta)},
        "spiral": {"t2_s": _finite(sp_t2)},
    }
    modes_check = {
        "ok": not reasons,
        "reasons": reasons,
        "flight_condition": {
            "reference_speed_ms": _finite(V),
            "rho_kg_m3": RHO0_KG_M3,
            "q_pa": _finite(q),
            "mtow_kg": _finite(mtow),
        },
        "short_period": {
            "ok": not sp_reasons,
            "reasons": sp_reasons,
            "wn": _finite(sp_wn),
            "zeta": _finite(sp_zeta),
            "wn_min": MIN_SP_WN_RAD_S,
            "zeta_min": MIN_SP_ZETA,
            "detail": sp_note,
        },
        "phugoid": {
            "ok": not ph_reasons,
            "reasons": ph_reasons,
            "wn": _finite(ph_wn),
            "zeta": _finite(ph_zeta),
            "zeta_min": MIN_PHUGOID_ZETA,
            "detail": ph_note,
        },
        "dutch_roll": {
            "ok": not dr_reasons,
            "reasons": dr_reasons,
            "wn": _finite(dr_wn),
            "zeta": _finite(dr_zeta),
            "zeta_min": MIN_DUTCH_ROLL_ZETA,
            "stable": dr_stable,
            "detail": dr_note,
        },
        "spiral": {
            "ok": spiral_ok,
            "reasons": spiral_reasons,
            "t2_s": _finite(sp_t2),
            "t2_max_s": MAX_SPIRAL_T2_S,
            "dutch_roll_stable": dr_stable,
            "criterion": spiral_criterion,
            "detail": spiral_note,
        },
    }
    return metrics_modes, modes_check, reasons


# =============================================================================
# 5) Özet ve ana kapı
# =============================================================================


def _pass_summary(metrics: dict[str, Any]) -> str:
    """Geçen aday için tek satır Türkçe özet."""
    parts: list[str] = [str(metrics.get("layout"))]
    static_margin = _finite(metrics.get("static_margin"))
    if static_margin is not None:
        parts.append(f"SM={static_margin:.3f}")
    ld_trim = _finite(metrics.get("ld_trim"))
    if ld_trim is not None:
        parts.append(f"L/D={ld_trim:.1f}")
    alpha_trim = _finite(metrics.get("alpha_trim_deg"))
    if alpha_trim is not None:
        parts.append(f"alpha_trim={alpha_trim:.1f}°")
    roll_rate = _finite(metrics.get("roll_rate_dps"))
    if roll_rate is not None:
        parts.append(f"roll={roll_rate:.0f}°/s")
    return "GEÇTİ: " + ", ".join(parts)


def _skipped_check(reason: str) -> dict[str, Any]:
    """Önceki bir kontrol çökünce atlanan kontrol kaydı."""
    return {"ok": False, "skipped": True, "reasons": [], "detail": reason}


def screen_definition(
    definition: AircraftDefinition | dict[str, Any],
    *,
    box: LimitBox | None = None,
) -> dict[str, Any]:
    """Bir uçak tanımını uçurmadan hızlı ön kontrolden geçirir (plan §2.5).

    Args:
        definition: ``AircraftDefinition`` ya da ``aircraft_def`` sözlüğü
            (v1.1 + v1.2 blokları). Girdi mutasyona uğratılmaz.
        box: Geometri limit kutusu; ``None`` → ``DEFAULT_LIMIT_BOX``.

    Returns:
        ``{"ok": bool, "reasons": [str, ...], "checks": {"schema", "limits",
        "mass", "aero", "stability", "control", "modes"}, "metrics": {...},
        "timing_s": float, "summary": str}`` (+ ``layout``,
        ``screening_version``, ``timing_note``).
        Her ``checks[p]`` sözlüğünde ``ok`` ve ``reasons`` bulunur; alt
        kontrollerde ek alanlar (``detail``, ``waived``, eşikler) yer alır.
        ``ok = not reasons``; ``summary`` tek satırdır (``"GEÇTİ: ..."`` /
        ``"RET: ..."``). Sonuç NaN/Inf taşımaz; ``timing_s`` dışında iki
        çağrı birebir aynıdır.

    Raises:
        TypeError: ``box`` bir ``LimitBox`` ya da ``None`` değilse (çağıran
            hatası; aday hatası değildir, ekran reddine dönüştürülmez).
    """
    t_start = time.perf_counter()
    if box is not None and not isinstance(box, LimitBox):
        raise TypeError(f"box LimitBox ya da None olmalı; gelen: {type(box).__name__}")
    effective_box = DEFAULT_LIMIT_BOX if box is None else box
    checks: dict[str, dict[str, Any]] = {}
    reasons: list[str] = []
    metrics = _empty_metrics()

    # ---- 1) Şema / tip -----------------------------------------------------
    defn, layout, schema_reasons = _run_schema(definition)
    checks["schema"] = {
        "ok": not schema_reasons,
        "reasons": list(schema_reasons),
        "layout": layout,
    }
    if defn is None or schema_reasons:
        reasons.extend(schema_reasons)
        for name in CHECK_NAMES[1:]:
            checks[name] = _skipped_check("şema hatası nedeniyle atlandı")
        elapsed = max(time.perf_counter() - t_start, 1e-9)
        summary = _one_line("RET: " + "; ".join(reasons))
        return {
            "ok": False,
            "reasons": list(reasons),
            "checks": checks,
            "metrics": metrics,
            "timing_s": float(elapsed),
            "summary": summary,
            "layout": None,
            "screening_version": SCREENING_VERSION,
            "timing_note": TIMING_NOTE,
        }
    metrics["layout"] = layout

    # ---- 2) Limit kutusu ---------------------------------------------------
    violations = defn.validate_limits(effective_box)
    limit_reasons = [f"limits:{_one_line(v)}" for v in violations]
    checks["limits"] = {
        "ok": not limit_reasons,
        "reasons": limit_reasons,
        "box": "default" if box is None else "custom",
    }
    reasons.extend(limit_reasons)

    # ---- 3) Kütle ----------------------------------------------------------
    budget: dict[str, Any] | None = None
    mass_reasons: list[str] = []
    try:
        budget = estimate_mass_budget(defn)
    except Exception as exc:  # noqa: BLE001 — aday hatası ekran reddine dönüşür
        mass_reasons.append(
            f"mass:hesaplanamadı:{type(exc).__name__}: {_one_line(exc)}"
        )

    mtow = float(defn.mass.mtow_kg)
    area_m2 = float(defn.geometry.wing_area_m2)
    defined_empty = float(defn.mass.empty_kg)
    total_thrust_n = float(defn.engine.count) * float(defn.engine.max_thrust_n)
    weight_n = mtow * G0
    thrust_to_weight = total_thrust_n / weight_n if weight_n > 0.0 else None
    wing_loading = mtow / area_m2 if area_m2 > 0.0 else None
    empty_kg: float | None = None
    inertia: dict[str, float] | None = None
    if budget is not None:
        empty_kg = _finite(budget.get("empty_kg"))
        inertia = _safe_inertia(budget.get("inertia"))
        budget_mtow = _finite(budget.get("mtow_kg"))
        if empty_kg is None or empty_kg <= 0.0:
            mass_reasons.append(f"mass:empty_kg_geçersiz:{empty_kg!r}")
        if budget_mtow is None or budget_mtow <= 0.0:
            mass_reasons.append(f"mass:mtow_kg_geçersiz:{budget_mtow!r}")
        if empty_kg is not None and empty_kg > mtow:
            mass_reasons.append(f"empty_kg:{empty_kg:.1f}>{mtow:.1f}")
        if inertia is None:
            mass_reasons.append("mass:inertia_geçersiz (ixx/iyy/izz pozitif ve sonlu olmalı)")
    if defined_empty <= 0.0 or mtow <= 0.0:
        mass_reasons.append(
            f"mass:tanım_kütlesi_geçersiz:empty_kg={defined_empty},mtow_kg={mtow}"
        )
    if wing_loading is None or not math.isfinite(wing_loading) or wing_loading <= 0.0:
        mass_reasons.append(f"wing_loading:geçersiz:{wing_loading!r}")
    elif wing_loading < MIN_WING_LOADING_KG_M2:
        mass_reasons.append(
            f"wing_loading:{wing_loading:.1f}<{MIN_WING_LOADING_KG_M2:.1f}"
        )
    elif wing_loading > MAX_WING_LOADING_KG_M2:
        mass_reasons.append(
            f"wing_loading:{wing_loading:.1f}>{MAX_WING_LOADING_KG_M2:.1f}"
        )
    if (
        thrust_to_weight is None
        or not math.isfinite(thrust_to_weight)
        or thrust_to_weight <= 0.0
    ):
        mass_reasons.append(f"thrust_to_weight:geçersiz:{thrust_to_weight!r}")
    elif thrust_to_weight < MIN_THRUST_TO_WEIGHT:
        mass_reasons.append(
            f"thrust_to_weight:{thrust_to_weight:.3f}<{MIN_THRUST_TO_WEIGHT:.2f}"
        )
    checks["mass"] = {
        "ok": not mass_reasons,
        "reasons": mass_reasons,
        "empty_kg": _finite(empty_kg),
        "defined_empty_kg": _finite(defined_empty),
        "mtow_kg": _finite(mtow),
        "wing_loading_kg_m2": _finite(wing_loading),
        "thrust_to_weight": _finite(thrust_to_weight),
        "total_thrust_n": _finite(total_thrust_n),
        "inertia": inertia,
        "budget_warnings": list(budget.get("warnings") or []) if budget is not None else [],
    }
    reasons.extend(mass_reasons)
    metrics["empty_kg"] = _finite(empty_kg)
    metrics["wing_loading_kg_m2"] = _finite(wing_loading)
    metrics["thrust_to_weight"] = _finite(thrust_to_weight)

    # ---- 4) Aero -----------------------------------------------------------
    aero: dict[str, Any] | None = None
    aero_reasons: list[str] = []
    try:
        aero = estimate_aircraft_aero(defn, with_grid=False)
    except Exception as exc:  # noqa: BLE001 — aday hatası ekran reddine dönüşür
        aero_reasons.append(
            f"aero:hesaplanamadı:{type(exc).__name__}: {_one_line(exc)}"
        )
    aero_ok = aero is not None and aero.get("ok") is True
    if aero is not None and not aero_ok:
        aero_reasons.append(f"aero:ok={aero.get('ok')!r}")

    if not aero_ok:
        checks["aero"] = {"ok": False, "reasons": aero_reasons, "timing_s": {}}
        reasons.extend(aero_reasons)
        for name in CHECK_NAMES[4:]:
            checks[name] = _skipped_check("aero hesabı yapılamadığı için atlandı")
        elapsed = max(time.perf_counter() - t_start, 1e-9)
        summary = _one_line("RET: " + "; ".join(reasons))
        return {
            "ok": False,
            "reasons": list(reasons),
            "checks": checks,
            "metrics": metrics,
            "timing_s": float(elapsed),
            "summary": summary,
            "layout": layout,
            "screening_version": SCREENING_VERSION,
            "timing_note": TIMING_NOTE,
        }

    assert aero is not None
    stab_raw = aero.get("stability") if isinstance(aero.get("stability"), dict) else {}
    ctrl_raw = aero.get("control") if isinstance(aero.get("control"), dict) else {}
    ref_raw = aero.get("reference") if isinstance(aero.get("reference"), dict) else {}
    mixer_raw = aero.get("mixer") if isinstance(aero.get("mixer"), dict) else {}
    mixer_name = mixer_raw.get("mixer")
    if isinstance(mixer_name, str):
        metrics["mixer"] = mixer_name
    aero_layout = aero.get("layout")
    if isinstance(aero_layout, str) and aero_layout:
        layout = aero_layout
        metrics["layout"] = layout

    trim_converged = stab_raw.get("trim_converged") is True
    alpha_trim = _finite(stab_raw.get("alpha_trim_deg"))
    delta_e_trim = _finite(stab_raw.get("delta_e_trim_deg"))
    cl_trim = _finite(stab_raw.get("CL_trim"))
    ld_trim = _finite(stab_raw.get("LD_trim"))
    cl_approach = _finite(stab_raw.get("CL_approach"))
    cl_max = _finite(stab_raw.get("CL_max_ll"))
    elev_raw = ctrl_raw.get("elevator") if isinstance(ctrl_raw.get("elevator"), dict) else {}
    elev_dmax = _finite(elev_raw.get("delta_max_deg"))
    if not trim_converged:
        aero_reasons.append("trim_converged:false")
    if cl_trim is None:
        aero_reasons.append("cl_trim:hesaplanamadı")
    elif cl_trim < MIN_CL_TRIM:
        aero_reasons.append(f"cl_trim:{cl_trim:.3f}<{MIN_CL_TRIM:.2f}")
    elif cl_trim > MAX_CL_TRIM:
        aero_reasons.append(f"cl_trim:{cl_trim:.3f}>{MAX_CL_TRIM:.2f}")
    if ld_trim is None:
        aero_reasons.append("ld_trim:hesaplanamadı")
    elif ld_trim < MIN_LD_TRIM:
        aero_reasons.append(f"ld_trim:{ld_trim:.2f}<{MIN_LD_TRIM:.2f}")
    if cl_approach is None:
        aero_reasons.append("cl_approach:hesaplanamadı")
    elif cl_approach <= 0.0:
        aero_reasons.append(f"cl_approach:{cl_approach:.3f}<=0")
    elif cl_approach < MIN_CL_APPROACH:
        aero_reasons.append(f"cl_approach:{cl_approach:.3f}<{MIN_CL_APPROACH:.2f}")
    elif cl_approach > MAX_CL_APPROACH:
        aero_reasons.append(f"cl_approach:{cl_approach:.3f}>{MAX_CL_APPROACH:.2f}")
    if elev_dmax is not None and elev_dmax > 0.0 and delta_e_trim is not None:
        trim_limit = TRIM_DEFLECTION_MARGIN * elev_dmax
        if abs(delta_e_trim) > trim_limit:
            aero_reasons.append(f"delta_e_trim:{abs(delta_e_trim):.2f}>{trim_limit:.2f}")
    checks["aero"] = {
        "ok": not aero_reasons,
        "reasons": aero_reasons,
        "trim_converged": trim_converged,
        "alpha_trim_deg": alpha_trim,
        "delta_e_trim_deg": delta_e_trim,
        "cl_trim": cl_trim,
        "ld_trim": ld_trim,
        "cl_approach": cl_approach,
        "cl_max": cl_max,
        "warnings": list(aero.get("warnings") or []),
        "timing_s": aero.get("timing_s") if isinstance(aero.get("timing_s"), dict) else {},
    }
    reasons.extend(aero_reasons)
    metrics["alpha_trim_deg"] = alpha_trim
    metrics["delta_e_trim_deg"] = delta_e_trim
    metrics["cl_trim"] = cl_trim
    metrics["ld_trim"] = ld_trim
    metrics["cl_approach"] = cl_approach
    metrics["cl_max"] = cl_max

    # ---- 5) Kararlılık -----------------------------------------------------
    static_margin = _finite(stab_raw.get("static_margin"))
    cma = _finite(stab_raw.get("Cma"))
    cla = _finite(stab_raw.get("CLa"))
    stability_reasons: list[str] = []
    if static_margin is None:
        stability_reasons.append("static_margin:hesaplanamadı")
    elif static_margin < MIN_STATIC_MARGIN:
        stability_reasons.append(
            f"static_margin:{static_margin:.3f}<{MIN_STATIC_MARGIN:.2f}"
        )
    elif static_margin > MAX_STATIC_MARGIN:
        stability_reasons.append(
            f"static_margin:{static_margin:.3f}>{MAX_STATIC_MARGIN:.2f}"
        )
    if cma is None:
        stability_reasons.append("cma:hesaplanamadı")
    elif cma >= 0.0:
        stability_reasons.append(f"cma:{cma:+.3f}>=0")
    consistency_sm: float | None = None
    if cla is None:
        stability_reasons.append("cla:hesaplanamadı")
    elif cla <= 0.0:
        stability_reasons.append(f"cla:{cla:+.3f}<=0")
    elif cma is not None and static_margin is not None:
        consistency_sm = -cma / cla
        if abs(consistency_sm - static_margin) > STABILITY_CONSISTENCY_TOL:
            stability_reasons.append(
                f"static_margin_consistency:{consistency_sm:+.3f}"
                f"!={static_margin:+.3f} (fark>{STABILITY_CONSISTENCY_TOL:.2f})"
            )
    checks["stability"] = {
        "ok": not stability_reasons,
        "reasons": stability_reasons,
        "static_margin": static_margin,
        "cma": cma,
        "cla": cla,
        "consistency_sm": _finite(consistency_sm),
        "static_margin_band": [MIN_STATIC_MARGIN, MAX_STATIC_MARGIN],
    }
    reasons.extend(stability_reasons)
    metrics["static_margin"] = static_margin

    # ---- 6) Kontrol otoritesi ---------------------------------------------
    ref_area = _finite(ref_raw.get("area_m2"))
    area_for_v = ref_area if (ref_area is not None and ref_area > 0.0) else area_m2
    v_notes: list[str] = []
    v_ref = _reference_speed(cl_approach, mtow, area_for_v, v_notes)
    elev_check, elev_reasons, elev_authority = _elevator_control(ctrl_raw)
    ail_check, ail_reasons, roll_rate = _aileron_control(
        ctrl_raw, stab_raw, ref_raw, v_ref=v_ref, v_notes=v_notes
    )
    yaw_check, yaw_reasons, yaw_authority = _yaw_control(ctrl_raw, layout=layout)
    control_reasons = elev_reasons + ail_reasons + yaw_reasons
    checks["control"] = {
        "ok": not control_reasons,
        "reasons": control_reasons,
        "elevator": elev_check,
        "aileron": ail_check,
        "yaw": yaw_check,
    }
    reasons.extend(control_reasons)
    metrics["elevator_authority"] = elev_authority
    metrics["roll_rate_dps"] = _finite(roll_rate)
    metrics["yaw_authority"] = _finite(yaw_authority)

    # ---- 7) Doğrusallaştırılmış modlar ------------------------------------
    modes_metrics, modes_check, modes_reasons = _evaluate_modes(
        stab_raw, inertia, ref_raw, mtow_kg=mtow, v_ref=v_ref
    )
    if v_notes:
        modes_check["detail"] = " | ".join(_one_line(note) for note in v_notes)
    checks["modes"] = modes_check
    reasons.extend(modes_reasons)
    metrics["modes"] = modes_metrics

    # ---- Sonuç -------------------------------------------------------------
    elapsed = max(time.perf_counter() - t_start, 1e-9)
    ok = not reasons
    summary = _pass_summary(metrics) if ok else "RET: " + "; ".join(reasons)
    return {
        "ok": ok,
        "reasons": list(reasons),
        "checks": checks,
        "metrics": metrics,
        "timing_s": float(elapsed),
        "summary": _one_line(summary),
        "layout": layout,
        "screening_version": SCREENING_VERSION,
        "timing_note": TIMING_NOTE,
    }
