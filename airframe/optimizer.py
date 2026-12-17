"""Gradyan tabanlı kanat optimizasyonu — A2 (Faz 3 ana gövdesi).

plan.md §7 adım 1 ve §2 karar 4/13: gövde evrimi AeroSandbox ile **gradyan
tabanlıdır** ve geometri **sabit limit kutusu** (plan.md §2 karar 15)
içinde kalır. Bu modül, ``designer.analyze_wing`` (gerçek VLM) üzerine
kurulu ilk gerçek optimizasyon çekirdeğidir:

- ``objective`` / ``objective_report`` — seyir verimliliği hedef fonksiyonu
  ``J = CDi(CL_cruise) + ε·CD0`` (gerekçe aşağıda ve docstring'lerde).
- ``optimize_wing`` — VLM-in-the-loop projeksiyonlu gradyan döngüsü: gradyan
  ileri-fark (adım noktası feasibl değilse geri-fark), adım alt-problemi
  casadi ``opti`` ile (kutu sınırları + CL_α doğrusallaştırılmış bant
  kısıtı), her aday **gerçek** ``analyze_wing`` ile değerlendirilir (sıcak
  VLM ~0,02 sn/nokta → 60 iterasyon saniyeler mertebesinde).
- ``apply_optimized`` — optimize sonucunu tanıma yazar: ``evolve.apply_actions``
  aksiyon katmanı **kullanılmaz**; direkt tanım kopyası + limit kutu onayı +
  clamp raporu (``ApplyOptimizedResult``).

**Neden İLK hedef seyir verimliliği?** plan.md §5 Gen 1: ilk gerçek hedefler
"yatay tutuş" ve "sert iniş"tir; max-G baskısı bir kontrol/kazanç sorunudur
(A5 kazanç bacağına aittir) ve kanat geometrisine tek başına yansıtılamaz
(1/CL_α "ödülü" gibi vekiller kontrol tarafını çift sayar). Bu aşamada kanat
için savunulabilir ilk skaler, seyir çalışma noktasındaki indüklenmiş
direnç baskınlığıdır::

    J(S, b) = k·CL_cruise² + ε·CD0 ,   CL_cruise = W / (q·S)

``CL_cruise`` seviye uçuş koşulundan gelir (``L = W``; W = MTOW — en ağır
muhafazakâr koşul) ve alanı (S) hedefe gerçek biçimde bağlar; ``k`` ve
``CD0`` gerçek VLM polar fit'inden gelir (``analyze_wing``: CD = CD0 + k·CL²,
iki AoA noktası 2°/6°). Böylece açıklık (b) ile alan (S) arasında gerçek bir
gerilim kurulur: b↑ → k↓ (AR↑), S↑ → CL_cruise↓ ama AR↓. ``ε`` ile CD0
payının ağırlığı ayrı sabittir (``_CD0_WEIGHT``; 1.0 → J, toplam seyir
sürükleme katsayısıdır).

**Dürüst sınırlar:** yalın kanat modeli kütle modeliyle henüz bağlanmadığı
için J, kutu içinde b/S↑ yönünde monoton eğimli çıkar — bu ilk sorunun
optimumu kutunun üst (b, S) köşesine yaklaşır ve döngü bunu KKT ölçütüyle
raporlar. Faz 3'ün ilerleyen adımları (yapısal ağırlık cezası, max-G ve
gövde-kuyruk dengesi kısıtları) optimumu iç bölgeye çekecektir; gradyan
makinesi (kutu + bant kısıtları, Armijo kabul/ret, yakınsama kanıtı) bugün
tam ve gerçektir.

Zincir bağlantısı (Faz 3 kanıt zinciri): ``optimize_wing`` → ``apply_optimized``
→ ``evolve.roundtrip_verify`` → ``export_f16_variant`` → JSBSim
``load_model`` — alan/açıklık artık **optimize edilmiş** değerlerdir.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from typing import Any

from ._lazy import require_casadi
from .definition import AircraftDefinition
from .designer import analyze_wing
from .limit_box import DEFAULT_LIMIT_BOX, LimitBox

__all__ = [
    "ApplyOptimizedResult",
    "ClampedField",
    "FieldChange",
    "OptimizeResult",
    "apply_optimized",
    "objective",
    "objective_report",
    "optimize_wing",
]

#: Seyir çalışma noktası hızı (m/s) — ``analyze_wing`` varsayılanıyla aynı;
#: katsayılar boyutsuz olduğundan VLM ile aynı op noktası kullanılır.
_CRUISE_VELOCITY_MPS: float = 100.0

#: ISA deniz seviyesi yoğunluğu (kg/m³) — aerosandbox ISA (yükseklik 0)
#: ile aynı sabit; ``CL_cruise = W/(q·S)`` buradan hesaplanır.
_ISA_DENSITY_SL: float = 1.225

#: Standart yerçekimi (m/s²) — MTOW → ağırlık çevirisi.
_G0: float = 9.80665

#: CD0 teriminin ağırlığı (ε): ``J = CDi(CL_cruise) + ε·CD0``. ε = 1.0 →
#: J, toplam seyir sürükleme katsayısıdır (CD0 + k·CL²); daha zengin
#: gelecek hedeflerde CD0 baskılanmak istenirse bu sabit küçültülür.
_CD0_WEIGHT: float = 1.0

#: CL_α makul bant (/rad) — optimizasyon kısıtı. Alt sınır: kontrol
#: otoritesine pay bırakan kaldırma eğimi tabanı; üst sınır: ince-kanat
#: teorisine (2π) makul marj. ``analyze_wing`` iki noktalı fit'iyle ölçülür.
_CL_ALPHA_MIN_PER_RAD: float = 2.5
_CL_ALPHA_MAX_PER_RAD: float = 4.5

#: Tasarım değişkenleri (``limit_box`` alan adlarıyla birebir): yalnız
#: kanat açıklığı ve alanı (plan.md §2 karar 14'ün kanat kolları).
_DV_NAMES: tuple[str, str] = ("wingspan_m", "wing_area_m2")

#: Gradyan için ileri-fark adımı: başlangıç değerine göreli (z-uzayında
#: birim adım). VLM deterministiktir; %1 adım gürültüye karşı sağlamdır.
_FD_REL_STEP: float = 0.01

#: Armijo yeterli düşüş katsayısı (klasik c1).
_ARMIJO_C1: float = 1e-4

#: Adım alt-probleminin kuadratik ceza (güven bölgesi) katsayısı sınırları
#: ve başlangıcı; z-uzayı (başlangıca göre ölçeklenmiş) koordinatlarında.
_RHO_INIT: float = 1.0
_RHO_MIN: float = 1e-2
_RHO_MAX: float = 1e6
_RHO_SHRINK: float = 0.5  # kabul: alpha=1 → ceza küçülür (adım büyür)
_RHO_GROW_ACCEPT: float = 2.0  # kabul: alpha<1 → ceza büyür
_RHO_GROW_FAIL: float = 4.0  # ret: tüm denemeler başarısız → ceza büyür

#: Line search deneme sayısı tavanı (alpha 0.5^k).
_MAX_LINE_TRIALS: int = 6

#: Yakınsama: göreli iyileşme eşiği ve art arda zayıf iterasyon sayısı.
_CONV_TOL_REL: float = 1e-6
_CONV_STREAK: int = 3

#: Art arda "hiç kabul" tavanı → duruş (stalled).
_STALL_STREAK: int = 3

#: Yöntem etiketi (OptimizeResult.method; kanıt/provenance için).
_METHOD: str = (
    "projected-gradient (VLM-in-loop) + casadi opti adım alt-problemi; "
    "gradyan ileri-fark (feasibl değilse geri-fark), Armijo line search"
)


@dataclass(frozen=True, slots=True)
class FieldChange:
    """Optimize edilen tek alanın eski/yeni kaydı (``apply_optimized``).

    Attributes:
        field_path: Sözleşme alan yolu (ör. ``"geometry.wingspan_m"``).
        before: Kaynak tanımdaki değer.
        after: Optimize edilmiş (kutu onaylı) değer.
        delta: ``after − before``.
    """

    field_path: str
    before: float
    after: float
    delta: float


@dataclass(frozen=True, slots=True)
class ClampedField:
    """Limit kutusuna kırpılan tek alanın kaydı (evolve ``ClampedAction``
    kalıbıyla aynı ruh: kırpma sessiz değildir, istenen/uygulanan çiftiyle
    raporlanır).

    Attributes:
        field_path: Sözleşme alan yolu.
        requested: Kutu öncesi istenen değer (kutu dışı olabilir).
        applied: Kutu sınırına kırpılan uygulanan değer.
        bound: Vurulan sınır: ``"low"`` ya da ``"high"``.
    """

    field_path: str
    requested: float
    applied: float
    bound: str


@dataclass(frozen=True, slots=True)
class OptimizeResult:
    """``optimize_wing`` çıktısı: en iyi tanım + J eğrisi + maliyet verisi.

    Attributes:
        best_definition: En iyi noktadaki tanım (kutu içinde; ``generation``
            ve kimlik alanları girdiyle aynıdır — nesil artışı çağırana
            aittir).
        best_objective: En iyi J değeri.
        initial_objective: Başlangıç (girdi) tanımının J değeri.
        improvement_pct: ``(J0 − J_best)/J0 × 100`` (pozitif = iyileşme).
        iterations: Çalıştırılan döngü iterasyonu sayısı (kabul edilen
            adımlar + redler dahil).
        j_history: Iterasyon başına **bugüne kadarki en iyi** J (monoton
            azalan; uzunluk ``iterations + 1`` — başlangıç dahil).
        x_history: Iterasyon başına en iyi nokta ``(wingspan_m,
            wing_area_m2)``; ``j_history`` ile aynı uzunlukta.
        exit_reason: ``"converged"`` (KKT/yakınsama), ``"budget"`` (iterasyon
            bütçesi doldu) ya da ``"stalled"`` (art arda kabul/red duruşu).
        analyze_calls: Döngü boyunca yapılan ``analyze_wing`` çağrı sayısı
            (her biri 2 gerçek VLM noktasıdır).
        wall_time_s: Toplam duvar-saati süresi (s).
        cl_alpha_at_best: En iyi noktadaki CL_α (/rad; VLM fit).
        k_induced_at_best: En iyi noktadaki indüklenmiş direnç eğimi k.
        cd0_at_best: En iyi noktadaki polar-fit CD0.
        start_clamped: Başlangıç noktası kutu dışıysa kırpma kayıtları;
            kutu içindeyse boş demet.
        objective_spec: Hedef formülünün dizge imzası (provenance).
        method: Yöntem etiketi (``_METHOD``).
    """

    best_definition: AircraftDefinition
    best_objective: float
    initial_objective: float
    improvement_pct: float
    iterations: int
    j_history: tuple[float, ...]
    x_history: tuple[tuple[float, float], ...]
    exit_reason: str
    analyze_calls: int
    wall_time_s: float
    cl_alpha_at_best: float
    k_induced_at_best: float
    cd0_at_best: float
    start_clamped: tuple[ClampedField, ...]
    objective_spec: str
    method: str


@dataclass(frozen=True, slots=True)
class ApplyOptimizedResult:
    """``apply_optimized`` çıktısı (``evolve.ApplyResult`` ruhu, optimize yolu).

    ``evolve.apply_actions`` aksiyon katmanı (A7 ağırlıklı küçük adımlar)
    **kullanılmaz**; optimizasyon sonucu doğrudan tanıma yazılır ve sabit
    limit kutusu ayrıca onaylanır.

    Attributes:
        definition: Optimize değerlerin yazıldığı **yeni** tanım; kaynak
            tanım değiştirilmez (hiçbir alt nesne paylaşılmaz).
        source_definition: Yazımın yapıldığı kaynak tanım (girdideki hâli).
        changes: Yazılan alan deltaları (yalnız değişenler).
        clamped: Kutu kırpma raporu (normalde boş: optimizer zaten kutuda
            çözüm üretir; savunmacı son kırpma burada görünür).
        violations: ``AircraftDefinition.validate_limits`` çıktısı; boş =
            kutu onaylı.
        within_box: ``violations`` boş mu (kapı bayrağı).
    """

    definition: AircraftDefinition
    source_definition: AircraftDefinition
    changes: tuple[FieldChange, ...]
    clamped: tuple[ClampedField, ...]
    violations: tuple[str, ...]
    within_box: bool


def _as_definition(value: AircraftDefinition | dict[str, Any], arg: str) -> AircraftDefinition:
    """Tanım girdisini normalleştirir: sözlükse katı biçimde ayrıştırır."""
    if isinstance(value, AircraftDefinition):
        return value
    if isinstance(value, dict):
        return AircraftDefinition.from_dict(value)
    raise TypeError(
        f"{arg} AircraftDefinition ya da şema sözlüğü olmalı; gelen: {type(value).__name__}"
    )


def objective_report(
    definition: AircraftDefinition | dict[str, Any],
    *,
    velocity_mps: float = _CRUISE_VELOCITY_MPS,
    cd0_weight: float = _CD0_WEIGHT,
) -> dict[str, Any]:
    """Seyir verimliliği hedefinin tam bileşen raporunu üretir.

    Zincir: ``analyze_wing`` (gerçek VLM, 2°/6°) → ``k``/``CD0``/``CL_α`` →
    seviye uçuş seyir kalkışı ``CL_cruise = W/(q·S)`` (W = MTOW, ISA deniz
    seviyesi) → ``CDi = k·CL_cruise²`` → ``J = CDi + ε·CD0``.

    Args:
        definition: Sözleşme tanımı ya da şema sözlüğü; değiştirilmez.
        velocity_mps: Seyir hızı (m/s); ``analyze_wing`` op noktasıyla aynı.
        cd0_weight: CD0 terim ağırlığı (ε; bkz. modül docstring).

    Returns:
        JSON-dönüştürülebilir rapor: kimlik, geometri, seyir koşulu
        (``q``, ``weight_n``, ``cl_cruise``), VLM türevleri (``cl_alpha_per_rad``,
        ``cd0``, ``k_induced``), hedef bileşenleri (``cdi_cruise``,
        ``cd0_term``, ``j``) ve solver süre bloğu.

    Raises:
        TypeError: ``definition`` tanım/sözlük değilse.
        ImportError: AeroSandbox kurulu değilse.
        ValueError: Dejenere VLM noktası durumunda.
    """
    defn = _as_definition(definition, "definition")
    if velocity_mps <= 0.0:
        raise ValueError(f"velocity_mps pozitif olmalı: {velocity_mps}")
    analysis = analyze_wing(defn, velocity_mps=velocity_mps)
    area = float(analysis["geometry"]["wing_area_m2"])
    weight_n = float(defn.mass.mtow_kg) * _G0
    q = 0.5 * _ISA_DENSITY_SL * float(velocity_mps) ** 2
    cl_cruise = weight_n / (q * area)
    k_induced = float(analysis["k_induced"])
    cd0 = float(analysis["cd0"])
    cdi_cruise = k_induced * cl_cruise**2
    cd0_term = cd0_weight * cd0
    return {
        "aircraft_id": defn.aircraft_id,
        "generation": defn.generation,
        "geometry": {
            "wingspan_m": float(analysis["geometry"]["wingspan_m"]),
            "wing_area_m2": area,
            "sweep_deg": float(analysis["geometry"]["sweep_deg"]),
            "mean_chord_m": float(analysis["geometry"]["mean_chord_m"]),
            "aspect_ratio": float(analysis["geometry"]["aspect_ratio"]),
        },
        "cruise": {
            "velocity_mps": float(velocity_mps),
            "density_isa_sl": _ISA_DENSITY_SL,
            "dynamic_pressure_pa": q,
            "mtow_kg": float(defn.mass.mtow_kg),
            "weight_n": weight_n,
            "cl_cruise": cl_cruise,
        },
        "aero": {
            "cl_alpha_per_rad": float(analysis["cl_alpha_per_rad"]),
            "cl0": float(analysis["cl0"]),
            "cd0": cd0,
            "k_induced": k_induced,
        },
        "objective": {
            "cdi_cruise": cdi_cruise,
            "cd0_weight": float(cd0_weight),
            "cd0_term": cd0_term,
            "j": cdi_cruise + cd0_term,
        },
        "solver": {
            "tool": analysis["solver"]["tool"],
            "version": analysis["solver"]["version"],
            "method": analysis["solver"]["method"],
            "vlm_time_s": float(analysis["solver"]["vlm_time_s"]),
            "import_time_s": float(analysis["solver"]["import_time_s"]),
        },
    }


def objective(
    definition: AircraftDefinition | dict[str, Any],
    *,
    velocity_mps: float = _CRUISE_VELOCITY_MPS,
    cd0_weight: float = _CD0_WEIGHT,
) -> float:
    """Seyir verimliliği hedef fonksiyonu: ``J = CDi(CL_cruise) + ε·CD0``.

    plan.md §7 adım 1 (gövde optimizasyonu gradyan tabanlı) ve plan.md §5
    Gen 1 gerekçesiyle kanat evriminin **İLK** hedefi seyir
    verimliliğidir: Gen 1'in ilk gerçek hedefleri yatay tutuş ve sert
    iniştir; max-G baskısı kazanç bacağına (A5) aittir ve kanat geometrisine
    vekil edilmez. Seyir kalkışı seviye uçuş koşulundan (``W = MTOW``)
    alınır — en ağır koşul, indüklenmiş direnç tahminini muhafazakâr kılar.

    Args:
        definition: Sözleşme tanımı ya da şema sözlüğü; değiştirilmez.
        velocity_mps: Seyir hızı (m/s); ``analyze_wing`` ile aynı op nokta.
        cd0_weight: CD0 terim ağırlığı (ε).

    Returns:
        Skalar J (daha küçük = daha verimli seyir kanadı).

    Raises:
        TypeError / ImportError / ValueError: ``objective_report`` ile aynı.
    """
    return float(
        objective_report(definition, velocity_mps=velocity_mps, cd0_weight=cd0_weight)[
            "objective"
        ]["j"]
    )


def _dv_bounds(
    box: LimitBox,
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Tasarım değişkenlerinin (span, alan) kutu (alt, üst) ikililerini döndürür."""
    lows: list[float] = []
    highs: list[float] = []
    for name in _DV_NAMES:
        low, high = getattr(box, name)
        lows.append(float(low))
        highs.append(float(high))
    return (lows[0], lows[1]), (highs[0], highs[1])


def _is_feasible(report: dict[str, Any]) -> bool:
    """Aday raporunu kısıtlara göre denetler: CL_α bantı ve k > 0 (+sonluluk)."""
    j = float(report["objective"]["j"])
    cla = float(report["aero"]["cl_alpha_per_rad"])
    k = float(report["aero"]["k_induced"])
    return (
        math.isfinite(j)
        and math.isfinite(cla)
        and math.isfinite(k)
        and k > 0.0
        and _CL_ALPHA_MIN_PER_RAD <= cla <= _CL_ALPHA_MAX_PER_RAD
    )


def _qp_step(
    z: tuple[float, float],
    gradient: tuple[float, float],
    cl_alpha0: float,
    cl_alpha_grad: tuple[float, float],
    bounds_z: tuple[tuple[float, float], tuple[float, float]],
    rho: float,
) -> tuple[float, float]:
    """Adım alt-problemini casadi ``opti`` ile çözer.

    Kuadratik model ``J(z+d) ≈ J(z) + gᵀd + ρ/2·‖d‖`` minimize edilir;
    kısıtlar: kutu (``l ≤ z+d ≤ u``) ve **doğrusallaştırılmış** CL_α bantı
    (``CL_α_min ≤ CL_α(z) + ∇CL_αᵀd ≤ CL_α_max``). Çözücü ipopt'tur (sessiz);
    casadi/adım hatasında saf en dik iniş yönüne düşülür (line search'ün
    projeksiyonu + feasiblity filtresi güvencedir).
    """
    g0, g1 = float(gradient[0]), float(gradient[1])
    if not (math.isfinite(g0) and math.isfinite(g1)):
        return (-g0 if math.isfinite(g0) else 0.0, -g1 if math.isfinite(g1) else 0.0)
    try:
        casadi = require_casadi()
        opti = casadi.Opti()
        d = opti.variable(2)
        opti.minimize(g0 * d[0] + g1 * d[1] + 0.5 * rho * (d[0] * d[0] + d[1] * d[1]))
        (lz0, lz1), (uz0, uz1) = bounds_z
        opti.subject_to(opti.bounded(lz0 - z[0], d[0], uz0 - z[0]))
        opti.subject_to(opti.bounded(lz1 - z[1], d[1], uz1 - z[1]))
        cla_lin = cl_alpha0 + float(cl_alpha_grad[0]) * d[0] + float(cl_alpha_grad[1]) * d[1]
        opti.subject_to(opti.bounded(_CL_ALPHA_MIN_PER_RAD, cla_lin, _CL_ALPHA_MAX_PER_RAD))
        opti.solver(
            "ipopt",
            {"ipopt.print_level": 0, "ipopt.sb": "yes", "print_time": False},
        )
        solution = opti.solve()
        d0 = float(solution.value(d[0]))
        d1 = float(solution.value(d[1]))
        if math.isfinite(d0) and math.isfinite(d1):
            return (d0, d1)
    except Exception:  # noqa: BLE001 — alt-problem her hata türünde güvenli inişe düşer
        # Kasıtlı geniş yakalama: casadi/opti/ipopt her hata türünde döngü
        # ölmemeli; yedek en dik iniş yönü + projeksiyon + feasibility filtresi.
        return (-g0, -g1)


def optimize_wing(
    definition: AircraftDefinition | dict[str, Any],
    budget_iters: int = 60,
    *,
    limit_box: LimitBox | None = None,
    velocity_mps: float = _CRUISE_VELOCITY_MPS,
) -> OptimizeResult:
    """Kanat geometrisini seyir verimliliği hedefiyle gradyan-tabanlı optimize eder.

    plan.md §7 adım 1: gövde evrimi **gradyan tabanlıdır**; plan.md §2 karar
    15: geometri **sabit limit kutusundan** çıkamaz. Tasarım
    değişkenleri yalnızca ``wingspan_m`` ve ``wing_area_m2``'dir (kutu
    alanlarıyla birebir; kamber/yük dağılımı gibi ek değişken yoktur —
    yalın dikdörtgen kanat, ``analyze_wing`` modeliyle tutarlı).

    Döngü (VLM-in-the-loop):

    1. Başlangıç = verilen tanım (kutu dışıysa kutuya kırpılır, raporlanır).
    2. Her iterasyonda J ve CL_α gradyanları **ileri-fark** ile ölçülür — her
       fark noktası gerçek ``analyze_wing`` koşusudur (sıcak VLM ~0,02-0,05
       sn; ölçüm noktası feasibl değilse geri-fark'a düşülür).
    3. Adım alt-problemi casadi ``opti`` (ipopt, sessiz) ile çözülür: kutu
       sınırları değişken sınırları olarak bağlanır (``opti.bounded``), CL_α
       bantı doğrusallaştırılmış kısıttır; ceza katsayısı ρ kabul/red
       oranına göre uyarlanır.
    4. Aday nokta kutuya **projeksiyonlanır**, Armijo line search ile kabul
       edilir; her kabul/ret değerlendirmesi yine gerçek VLM'dir.
    5. Çıkış: göreli iyileşme ``_CONV_TOL_REL`` altına inince ("converged"),
       KKT (alt-problem sıfır adım) ya da bütçe/stall ile; çıktı en iyi
       tanım + J eğrisi + iyileşme yüzdesi.

    Args:
        definition: Başlangıç tanımı (``AircraftDefinition`` ya da şema
            sözlüğü); **değiştirilmez**.
        budget_iters: Iterasyon bütçesi (en az 1; varsayılan 60 — sıcak VLM
            ile saniyeler mertebesinde koşum).
        limit_box: Kullanılacak kutu; ``None`` → ``DEFAULT_LIMIT_BOX`` (kutu
            nesiller arası sabittir).
        velocity_mps: Seyir/VLM çalışma noktası hızı (m/s).

    Returns:
        ``OptimizeResult``: en iyi tanım, J eğrisi (iterasyon geçmişi),
        iyileşme yüzdesi, süre/maliyet verisi ve çıkış gerekçesi.

    Raises:
        TypeError: Girdi tanım/sözlük değilse; kutu ``LimitBox`` değilse.
        ValueError: ``budget_iters < 1`` ya da ``velocity_mps ≤ 0``.
        ImportError: AeroSandbox/casadi kurulu değilse (tembel import,
            Türkçe kurulum ipucuyla).
    """
    base = _as_definition(definition, "definition")
    box = limit_box if limit_box is not None else DEFAULT_LIMIT_BOX
    if not isinstance(box, LimitBox):
        raise TypeError(f"limit_box LimitBox olmalı; gelen: {type(box).__name__}")
    if budget_iters < 1:
        raise ValueError(f"budget_iters en az 1 olmalı: {budget_iters}")
    if velocity_mps <= 0.0:
        raise ValueError(f"velocity_mps pozitif olmalı: {velocity_mps}")

    (low_b, low_s), (high_b, high_s) = _dv_bounds(box)
    span0 = float(base.geometry.wingspan_m)
    area0 = float(base.geometry.wing_area_m2)
    # Başlangıç kutu dışına taşıyorsa kutuya kırp (raporla) — optimizer
    # yalnız kutu içinde çalışır (plan.md §2 karar 15).
    start_clamped: list[ClampedField] = []
    span_start = min(max(span0, low_b), high_b)
    if span_start != span0:
        start_clamped.append(
            ClampedField(
                field_path=f"geometry.{_DV_NAMES[0]}",
                requested=span0,
                applied=span_start,
                bound="low" if span0 < low_b else "high",
            )
        )
    area_start = min(max(area0, low_s), high_s)
    if area_start != area0:
        start_clamped.append(
            ClampedField(
                field_path=f"geometry.{_DV_NAMES[1]}",
                requested=area0,
                applied=area_start,
                bound="low" if area0 < low_s else "high",
            )
        )

    ref = (span_start, area_start)  # z-uzayı referansı (ölçekleme)
    calls = {"n": 0}

    def eval_z(z: tuple[float, float]) -> tuple[float, bool, dict[str, Any]]:
        """z noktasını gerçek VLM ile değerlendirir: (J, feasibl, rapor)."""
        trial = _definition_at(base, z[0] * ref[0], z[1] * ref[1])
        calls["n"] += 1
        report = objective_report(trial, velocity_mps=velocity_mps)
        return float(report["objective"]["j"]), _is_feasible(report), report

    t0 = time.perf_counter()
    z_cur = (1.0, 1.0)
    j_cur, _feasible_start, report_cur = eval_z(z_cur)
    best = (j_cur, z_cur[0] * ref[0], z_cur[1] * ref[1], report_cur)
    j_history: list[float] = [j_cur]
    x_history: list[tuple[float, float]] = [(z_cur[0] * ref[0], z_cur[1] * ref[1])]
    rho = _RHO_INIT
    conv_streak = 0
    fail_streak = 0
    iterations = 0
    exit_reason = "budget"

    while iterations < budget_iters:
        iterations += 1
        # --- 1) Gradyan: ileri-fark (feasibl değilse geri-fark) ----------
        cla0 = float(report_cur["aero"]["cl_alpha_per_rad"])
        gradient = [0.0, 0.0]
        cl_alpha_grad = [0.0, 0.0]
        fd_ok = True
        for axis in (0, 1):
            h = _FD_REL_STEP
            z_plus = list(z_cur)
            z_plus[axis] += h
            j_plus, feasible_plus, report_plus = eval_z(tuple(z_plus))
            if feasible_plus:
                gradient[axis] = (j_plus - j_cur) / h
                cl_alpha_grad[axis] = (
                    float(report_plus["aero"]["cl_alpha_per_rad"]) - cla0
                ) / h
                continue
            z_minus = list(z_cur)
            z_minus[axis] -= h
            j_minus, feasible_minus, report_minus = eval_z(tuple(z_minus))
            if feasible_minus:
                gradient[axis] = (j_cur - j_minus) / h
                cl_alpha_grad[axis] = (
                    cla0 - float(report_minus["aero"]["cl_alpha_per_rad"])
                ) / h
            else:
                fd_ok = False  # her iki yönde de ölçüm yok — bileşen 0 kalır

        if not fd_ok:
            # Gradyan ölçülemedi: konumfeasibility sorunu — dürüst duruş.
            exit_reason = "stalled"
            break

        # --- 2) Adım alt-problemi (casadi opti: kutu + CL_α bantı) -------
        bounds_z = ((low_b / ref[0], low_s / ref[1]), (high_b / ref[0], high_s / ref[1]))
        d_step = _qp_step(z_cur, (gradient[0], gradient[1]), cla0,
                          (cl_alpha_grad[0], cl_alpha_grad[1]), bounds_z, rho)
        if max(abs(d_step[0]), abs(d_step[1])) < 1e-9:
            exit_reason = "converged"  # kutu-kısıtlı durağan nokta (KKT)
            break

        # --- 3) Projeksiyon + Armijo line search (her deneme gerçek VLM) --
        accepted = False
        alpha = 1.0
        for _ in range(_MAX_LINE_TRIALS):
            z_try = (
                min(max(z_cur[0] + alpha * d_step[0], bounds_z[0][0]), bounds_z[1][0]),
                min(max(z_cur[1] + alpha * d_step[1], bounds_z[0][1]), bounds_z[1][1]),
            )
            dz = (z_try[0] - z_cur[0], z_try[1] - z_cur[1])
            if max(abs(dz[0]), abs(dz[1])) < 1e-12:
                break  # projeksiyon adımı sıfırladı (bant/kutu tıkadı)
            j_try, feasible_try, report_try = eval_z(z_try)
            slope = gradient[0] * dz[0] + gradient[1] * dz[1]
            if slope < -1e-12:
                ok = feasible_try and j_try <= j_cur + _ARMIJO_C1 * slope
            else:  # projeksiyon iniş yönünü tüketti: katı düşüş iste
                ok = feasible_try and j_try < j_cur
            if ok:
                z_cur, j_cur, report_cur = z_try, j_try, report_try
                accepted = True
                break
            alpha *= 0.5

        if accepted:
            fail_streak = 0
            if best[0] > j_cur:
                best = (j_cur, z_cur[0] * ref[0], z_cur[1] * ref[1], report_cur)
            rho = max(_RHO_MIN, rho * (_RHO_SHRINK if alpha == 1.0 else _RHO_GROW_ACCEPT))
        else:
            rho = min(_RHO_MAX, rho * _RHO_GROW_FAIL)
            fail_streak += 1

        # --- 4) Geçmiş + yakınsama ---------------------------------------
        best_j = best[0]
        j_history.append(best_j)
        x_history.append((best[1], best[2]))
        improvement = (j_history[-2] - best_j) / max(abs(best_j), 1e-300)
        if accepted and improvement <= _CONV_TOL_REL:
            conv_streak += 1
            if conv_streak >= _CONV_STREAK:
                exit_reason = "converged"
                break
        elif accepted:
            conv_streak = 0
        if fail_streak >= _STALL_STREAK:
            exit_reason = "stalled"
            break

    best_j, best_span, best_area, best_report = best
    initial_j = j_history[0]
    improvement_pct = (initial_j - best_j) / abs(initial_j) * 100.0 if initial_j != 0.0 else 0.0
    return OptimizeResult(
        best_definition=_definition_at(base, best_span, best_area),
        best_objective=best_j,
        initial_objective=initial_j,
        improvement_pct=improvement_pct,
        iterations=iterations,
        j_history=tuple(j_history),
        x_history=tuple(x_history),
        exit_reason=exit_reason,
        analyze_calls=calls["n"],
        wall_time_s=time.perf_counter() - t0,
        cl_alpha_at_best=float(best_report["aero"]["cl_alpha_per_rad"]),
        k_induced_at_best=float(best_report["aero"]["k_induced"]),
        cd0_at_best=float(best_report["aero"]["cd0"]),
        start_clamped=tuple(start_clamped),
        objective_spec=f"J = CDi(CL_cruise) + {_CD0_WEIGHT:g}·CD0; "
        f"CL_cruise = W_MTOW/(q·S), V={velocity_mps:g} m/s ISA-SL",
        method=_METHOD,
    )


def _definition_at(
    base: AircraftDefinition, span: float, area: float
) -> AircraftDefinition:
    """Baz tanımın yalnız DV alanlarını (span, alan) değiştirilmiş kopyası."""
    return replace(
        base,
        geometry=replace(base.geometry, wingspan_m=float(span), wing_area_m2=float(area)),
    )


def apply_optimized(
    result: OptimizeResult,
    source_definition: AircraftDefinition | dict[str, Any],
    *,
    limit_box: LimitBox | None = None,
) -> ApplyOptimizedResult:
    """Optimize sonucunu kaynak tanıma yazar (direkt kopya + kutu onayı).

    ``evolve.apply_actions`` aksiyon katmanı **kullanılmaz**: optimizasyon
    zaten geometriyi üretmiştir; burada yalnız (1) kaynak tanıma DV alanlarının
    yazımı (kimlik/kütle/motor/base_model korunur), (2) savunmacı son kutu
    sıkıştırması + clamp raporu ve (3) ``validate_limits`` onayı yapılır.
    ``generation`` değişmez — nesil artışı çağırana (A1) aittir.

    Args:
        result: ``optimize_wing`` çıktısı.
        source_definition: Yazılacak baz tanım (sözlük kabul edilir);
            genelde ``optimize_wing``'e verilen girdinin kendisidir.
        limit_box: Onay kutusu; ``None`` → ``DEFAULT_LIMIT_BOX``.

    Returns:
        ``ApplyOptimizedResult``: yeni tanım + delta/clamp/onay kayıtları.

    Raises:
        TypeError: ``result`` ``OptimizeResult`` değilse, girdi tanım/sözlük
            değilse ya da kutu ``LimitBox`` değilse.
        KeyError: Kaynak sözlükte zorunlu alan eksikse (``from_dict``).
    """
    if not isinstance(result, OptimizeResult):
        raise TypeError(f"result OptimizeResult olmalı; gelen: {type(result).__name__}")
    source = _as_definition(source_definition, "source_definition")
    box = limit_box if limit_box is not None else DEFAULT_LIMIT_BOX
    if not isinstance(box, LimitBox):
        raise TypeError(f"limit_box LimitBox olmalı; gelen: {type(box).__name__}")

    best_values = {
        "wingspan_m": float(result.best_definition.geometry.wingspan_m),
        "wing_area_m2": float(result.best_definition.geometry.wing_area_m2),
    }
    clamped: list[ClampedField] = []
    final_values: dict[str, float] = {}
    for name, requested in best_values.items():
        low, high = getattr(box, name)
        applied = min(max(requested, low), high)
        final_values[name] = applied
        if applied != requested:
            clamped.append(
                ClampedField(
                    field_path=f"geometry.{name}",
                    requested=requested,
                    applied=applied,
                    bound="low" if requested < low else "high",
                )
            )
    optimized = _definition_at(source, final_values["wingspan_m"], final_values["wing_area_m2"])

    changes: list[FieldChange] = []
    for name in ("wingspan_m", "wing_area_m2"):
        before = float(getattr(source.geometry, name))
        after = final_values[name]
        if before != after:
            changes.append(
                FieldChange(
                    field_path=f"geometry.{name}",
                    before=before,
                    after=after,
                    delta=after - before,
                )
            )
    violations = tuple(optimized.validate_limits(box))
    return ApplyOptimizedResult(
        definition=optimized,
        source_definition=source,
        changes=tuple(changes),
        clamped=tuple(clamped),
        violations=violations,
        within_box=not violations,
    )
