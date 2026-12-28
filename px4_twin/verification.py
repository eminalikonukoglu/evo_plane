"""PX4Twin sentetik bitki doğrulaması — A5 (repo içi koşabilir kanıt).

``step`` gerçek kontrol hukukunun doğrulanması: 1. derece roll/pitch/yaw/hız
dinamikleri simüle eden minik bitki döngüsünde adım cevabı ölçülür. Bitki
polariteleri 2026-12-17 JSBSim f16 probundan kopyalanır (elevator + = burun
aşağı; aileron + = sağa yatış; havada rudder + = sola yaw; yerde steer + =
sağa dönüş) — böylece sentetik sonuçlar ikizin gerçek uçakta kullanacağı
işaret düzeniyle aynen geçerlidir.

Ölçütler: kalıcı hata (yerleşme), aşım, slew ihlali sayısı, NaN/inf sayısı,
kanal sınır ihlali sayısı. Tüm sayılar tablo halinde yazdırılır; eşik
aşımı varsa süreç 1 ile çıkar (CI dostu).

Lateral vaka ailesi (2026-12-18, runway_exit RCA'sı): M rota-PI kalıcı yaw
sapmasını nil'ler; N enine-iz PD (``cross_m`` beslemeli) L1-benzeri kapama
kanıtı; O yedek-hat (girdi yokken bilinçli sınır) dokümantasyonu; P bozuk
``cross_m`` sessiz düşüşü; Q yerde merkez-hat (``steer_kcross``).

Koşum: ``python -m px4_twin.verification`` (repo kökünden; çekirdek yalnız
stdlib; Gen-0 sözleşme tanımı ``runner_jsbsim.flight.DEFAULT_AUTOPILOT_DEF``
tek kaynağından tembel okunur, jsbsim yüklenmez).

Sahiplik: A5 (plan.md §14.2) — yazma hakkı yalnızca ``px4_twin/``.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable

from px4_twin.channel_map import F16_CHANNEL_MAP, validate_mapping
from px4_twin.controller import _SLEW_RATES, DEFAULT_GAINS, PX4Twin

__all__ = ["main"]

_DT: float = 0.01
#: Doğrulama adım süresi (sn) — A4'ün 120/100 Hz zinciriyle uyumlu mertebe.

PlantFn = Callable[[dict[str, float], dict[str, float], float], None]


def _base_state(**overrides: float) -> dict[str, float]:
    """Ortak seyir durumu üretir; anahtarlar ``STATE_KEYS`` kümesini kapsar."""
    state: dict[str, float] = {
        "t": 5.0,
        "alt": 22000.0,
        "agl": 20000.0,
        "vt": 506.0,
        "vc": 480.0,
        "hdot": 0.0,
        "phi": 0.0,
        "theta": 0.02,
        "psi": 0.3,
        "phase": 2.0,
    }
    state.update(overrides)
    return state


def _default_def() -> dict:
    """Gen-0 tanımını tek kaynaktan döndürür (sözleşme kanıtı).

    Tek kaynak ``runner_jsbsim/flight.py`` içindeki ``DEFAULT_AUTOPILOT_DEF``
    (kazançlar orada ``px4_twin.controller.DEFAULT_GAINS``'in tamamından gelir).
    Tembel import: ``px4_twin.verification`` importu jsbsim'e dokunmaz; derin
    kopya döndürülür ki çağıran tek kaynağı değiştiremesin.
    """
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF  # tembel: jsbsim yüklemez

    return copy.deepcopy(DEFAULT_AUTOPILOT_DEF)


def _full_vocabulary_def() -> dict:
    """İkizin tam kazanç dağarcığını taşıyan örnek tanım üretir."""
    return {
        "name": "vocab-check",
        "generation": 0,
        "family": "pid",
        "source": "candidate",
        "gains": dict(DEFAULT_GAINS),
        "structure": {
            "blocks": ["position_ctrl", "attitude_ctrl", "rate_ctrl", "mixer"],
        },
    }


class _Audit:
    """Koşum boyunca slew/sınır/NaN denetimini toplayan yardımcı."""

    def __init__(self) -> None:
        self.slew_violations = 0
        self.nan_count = 0
        self.bound_violations = 0
        self.max_step_delta = 0.0

    def check(self, commands: dict[str, float], previous: dict[str, float]) -> None:
        """Tek adım komutlarını denetler; ihlalleri sayar."""
        for channel, value in commands.items():
            if not math.isfinite(value):
                self.nan_count += 1
            if channel == "fcs/throttle-cmd-norm" or channel == "fcs/speedbrake-cmd-norm":
                lo, hi = 0.0, 1.0
            else:
                lo, hi = -1.0, 1.0
            if value < lo or value > hi:
                self.bound_violations += 1
            prev = previous.get(channel, 0.0)
            delta = abs(value - prev)
            limit = _SLEW_RATES[channel] * _DT
            self.max_step_delta = max(self.max_step_delta, delta)
            if delta > limit + 1e-9:
                self.slew_violations += 1


def _simulate(
    twin: PX4Twin,
    steps: int,
    state: dict[str, float],
    plant: PlantFn,
    audit: _Audit,
    watch: str,
) -> dict[str, float]:
    """Kapalı döngü koşturur; izlenen değişkenin yolunu döndürür.

    Args:
        twin: Denenen ikiz.
        steps: Adım sayısı (``_DT`` ile çarpılır).
        state: Başlangıç durumu (kopyalanır, bitki tarafından güncellenir).
        plant: Bitki fonksiyonu (durumu ve komutları alıp durumu ilerletir).
        audit: Denetim kaydedici.
        watch: Trajektorisi izlenecek durum anahtarı.

    Returns:
        dict: ``final`` (son değer), ``max`` (tepe), ``min`` (dip) alanları.
    """
    working = dict(state)
    previous: dict[str, float] = {}
    trace: list[float] = []
    for _ in range(steps):
        commands = twin.step(working, _DT)
        audit.check(commands, previous)
        previous = commands
        plant(working, commands, _DT)
        trace.append(working[watch])
    return {"final": trace[-1], "max": max(trace), "min": min(trace)}


def _roll_plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
    """1. derece roll bitkisi: phi_dot = 3.0 * aileron (sağa yatış pozitif)."""
    state["phi"] += 3.0 * commands["fcs/aileron-cmd-norm"] * dt


def _pitch_plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
    """1. derece pitch bitkisi: theta_dot = -2.5 * elevator (+ = burun aşağı)."""
    state["theta"] += -2.5 * commands["fcs/elevator-cmd-norm"] * dt


def _heading_plant_factory(turn_gain: float, rudder_gain: float) -> PlantFn:
    """Havada rota bitkisi üretir: psi_dot = turn*phi + rudder_gain*(-rudder)."""

    def plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
        state["phi"] += 3.0 * commands["fcs/aileron-cmd-norm"] * dt
        state["psi"] += turn_gain * state["phi"] * dt
        state["psi"] += rudder_gain * commands["fcs/rudder-cmd-norm"] * dt

    return plant


def _ground_plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
    """Yerde yönlendirme bitkisi: psi_dot = 2.0*steer - 0.8*rudder (+ steer = sağa)."""
    state["psi"] += 2.0 * commands["fcs/steer-cmd-norm"] * dt
    state["psi"] -= 0.8 * commands["fcs/rudder-cmd-norm"] * dt


def _heading_bias_plant_factory(turn_gain: float, bias: float) -> PlantFn:
    """Kalıcı yaw momenti bitkisi: psi_dot = turn*phi + bias (trim dengesizliği).

    Motor arızası / aileron trim sapmasının havada ürettiği SÜREKLİ rota
    sürüklenmesinin sentetik karşılığıdır: P-only dış döngü bu sapmayı
    kalıcı rota hatası olarak taşır (P-only leaves bias); PI integrali
    nil'ler.
    """

    def plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
        state["phi"] += 3.0 * commands["fcs/aileron-cmd-norm"] * dt
        state["psi"] += turn_gain * state["phi"] * dt + bias * dt

    return plant


def _cross_track_plant_factory(
    drift: float, track_rate_per_rad: float, cross_key: str = "cross_m"
) -> PlantFn:
    """Enine-iz bitkisi: ``cross_key``_dot = drift + track_rate*(psi - psi0).

    ``psi0`` ilk adımdaki rota (pist uzantısı) olarak yakalanır; bitki,
    rota ofsetinin iz açısına ve sabit yanal sürüklenmeye (rüzgâr/trim)
    dönüştüğü 1. mertebeli kinematiktir. ``cross_key`` varsayılanı
    ``cross_m``'dir (A4 tarafı beslediğinde devreye giren L1-benzeri PD'nin
    kanıtı); yedek-hat vakası ikizin OKUMADIĞI bir anahtarla koşar.
    """

    def plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
        if "_psi0" not in state:
            state["_psi0"] = state["psi"]
        state["phi"] += 3.0 * commands["fcs/aileron-cmd-norm"] * dt
        state["psi"] += 1.2 * state["phi"] * dt
        state[cross_key] += (
            drift * dt + track_rate_per_rad * (state["psi"] - state["_psi0"]) * dt
        )

    return plant


def _ground_cross_plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
    """Yerde merkez-hat bitkisi: iz açısı burnu izler, rüzgâr iteler.

    psi_dot = 2.0*steer (steer + = sağa); cross_dot = 0.15 + 8.0*(psi-psi0):
    taksi hızındaki iz kinematiği (iz açısı rota yönünü izler) + sabit yanal
    itki. ``cross_m`` durumdadır (``steer_kcross`` kanıtının girdisi).
    """
    if "_psi0" not in state:
        state["_psi0"] = state["psi"]
    state["psi"] += 2.0 * commands["fcs/steer-cmd-norm"] * dt
    state["cross_m"] += (0.15 + 8.0 * (state["psi"] - state["_psi0"])) * dt


def _speed_plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
    """1. derece hız bitkisi: vt_dot = 28*throttle - 3.0 - 0.05*(vt-400)."""
    drag = 3.0 + 0.05 * (state["vt"] - 400.0)
    state["vt"] += (28.0 * commands["fcs/throttle-cmd-norm"] - drag) * dt
    state["vc"] = state["vt"] - 20.0


def _altitude_plant(state: dict[str, float], commands: dict[str, float], dt: float) -> None:
    """Alçak-göğe bağlı bitki: theta 1. derece, h_dot = 250*theta - 8, alt bütünlenir."""
    state["theta"] += -2.5 * commands["fcs/elevator-cmd-norm"] * dt
    state["hdot"] = 250.0 * state["theta"] - 8.0
    state["alt"] += state["hdot"] * dt
    state["agl"] = state["alt"] - 2000.0


def _overshoot(trace: dict[str, float], target: float) -> float:
    """Tek yönlü aşımı döndürür: hedefin üzerine çıkılmışsa tepe - hedef."""
    return max(0.0, trace["max"] - target)


def _new_twin(gains: dict[str, float] | None = None) -> PX4Twin:
    """Doğrulama ikizi kurar (faz 1: gerçek step, kalibrasyonsuz)."""
    definition = {
        "name": "verify-twin",
        "generation": 0,
        "family": "pid",
        "source": "twin",
        "gains": {} if gains is None else dict(gains),
    }
    return PX4Twin.from_definition(definition)


def _run_dynamic_cases() -> list[tuple[str, str, float, float, bool, str]]:
    """A-F dinamik vakalarını koşturur; (vaka, ölçüt, değer, eşik, geçti, birim) döndürür."""
    rows: list[tuple[str, str, float, float, bool, str]] = []
    audit = _Audit()

    # A) ROLL TUTUŞ: 0.25 rad hedef; kalıcı hata + aşım.
    twin = _new_twin()
    twin.set_targets(roll_rad=0.25)
    trace = _simulate(twin, 3000, _base_state(), _roll_plant, audit, "phi")
    rows.append(("A-roll", "kalici hata", abs(trace["final"] - 0.25), 0.005, "rad"))
    rows.append(("A-roll", "asim", _overshoot(trace, 0.25), 0.080, "rad"))

    # B) PITCH TUTUŞ: 0.10 rad hedef.
    twin = _new_twin()
    twin.set_targets(pitch_rad=0.10)
    trace = _simulate(twin, 3000, _base_state(), _pitch_plant, audit, "theta")
    rows.append(("B-pitch", "kalici hata", abs(trace["final"] - 0.10), 0.005, "rad"))
    rows.append(("B-pitch", "asim", _overshoot(trace, 0.10), 0.050, "rad"))

    # C) ROTA TUTUŞ (havada): +0.3 rad hedef; bank->donus koordinasyonu.
    twin = _new_twin()
    twin.set_targets(heading_rad=0.6)
    plant = _heading_plant_factory(turn_gain=1.2, rudder_gain=-0.6)
    trace = _simulate(twin, 3000, _base_state(psi=0.3), plant, audit, "psi")
    rows.append(("C-rota", "kalici hata", abs(trace["final"] - 0.6), 0.020, "rad"))
    rows.append(("C-rota", "asim", max(0.0, trace["max"] - 0.6), 0.050, "rad"))

    # D) HIZ TUTUŞ: 460 fps hedef; PI integral kalıcı hatayı siler.
    # Döngü yavaş modlu (wn≈0.106 rad/s): integral silmesi için 120 sn ufuk.
    twin = _new_twin()
    twin.set_targets(speed_fps=460.0)
    trace = _simulate(twin, 12000, _base_state(vt=400.0, vc=380.0), _speed_plant, audit, "vt")
    rows.append(("D-hiz", "kalici hata", abs(trace["final"] - 460.0), 2.0, "fps"))

    # E) IRTIYA YAKALAMA: 9000 -> 12000 ft; faz-2 sıkıştırma aktif.
    # Kalıcı hata YAPISALDIR: seviye uçuş trim pitch'i (≈0.032 rad) P-guidance
    # tarafından hata olarak telafi edilir → kalıntı ≈ 0.032/0.00045 ≈ 71 ft
    # (ölçülen değerle birebir; Gen-0 alt_dev kapısı ±200 ft bunu kapsar).
    twin = _new_twin()
    twin.set_targets(altitude_ft=12000.0)
    start = _base_state(alt=9000.0, agl=7000.0)
    trace = _simulate(twin, 25000, start, _altitude_plant, audit, "alt")
    rows.append(("E-irtifa", "kalici hata", abs(trace["final"] - 12000.0), 100.0, "ft"))
    rows.append(("E-irtifa", "asim", max(0.0, trace["max"] - 12000.0), 150.0, "ft"))

    # F) YERDE YONLENDIRME: +0.1 rad rota hatası; burun tekeri PD.
    twin = _new_twin()
    twin.set_targets(heading_rad=0.4)
    ground = _base_state(agl=2.0, vt=200.0, vc=180.0, psi=0.3, phase=0.0, alt=100.0)
    trace = _simulate(twin, 2000, ground, _ground_plant, audit, "psi")
    rows.append(("F-steer", "kalici hata", abs(trace["final"] - 0.4), 0.005, "rad"))

    # M) ROTA PI + KALICI YAW SAPMASI: P-only dengede hata birakir; integral
    # nil'ler (runway_exit RCA'sinin havadaki kok nedeni — P-only leaves bias).
    twin = _new_twin()
    twin.set_targets(heading_rad=0.6)
    plant = _heading_bias_plant_factory(turn_gain=1.2, bias=0.010)
    trace = _simulate(twin, 6000, _base_state(psi=0.3), plant, audit, "psi")
    rows.append(("M-rota-bias", "kalici hata", abs(trace["final"] - 0.6), 0.005, "rad"))
    rows.append(("M-rota-bias", "asim", max(0.0, trace["max"] - 0.6), 0.050, "rad"))

    # N) ENINE-IZ PD (cross_m beslemeli): +30 m ofset + 0.5 m/s surunklenme;
    # L1-benzeri PD ofseti kapali-crab ile tasir, cross nil'lenir.
    twin = _new_twin()
    start = _base_state(psi=0.3, cross_m=30.0)
    plant = _cross_track_plant_factory(drift=0.5, track_rate_per_rad=51.8)
    trace = _simulate(twin, 18000, start, plant, audit, "cross_m")
    rows.append(("N-enine-iz", "cross kalinti", abs(trace["final"]), 2.0, "m"))

    # O) YEDEK HAT (cross_m YOK): ayni bitki ikizin OKUMADIGI bir anahtar
    # ("cross_shadow") uzerinde kosar — girdi gelmezse yasa rota-hattina
    # duser ve kalici suruklenme devam eder (bilinen sinir, dokumante; A4
    # cross_m'yi _twin_state'e eklediginde N vakasi devreye girer).
    twin = _new_twin()
    start = _base_state(psi=0.3, cross_shadow=0.0)
    plant = _cross_track_plant_factory(
        drift=0.5, track_rate_per_rad=51.8, cross_key="cross_shadow"
    )
    trace = _simulate(twin, 12000, start, plant, audit, "cross_shadow")
    # Metrik yönü: sürüklenme ≥ 20 m BEKLENİR (bilinçli sınırla kanıtı) —
    # beklenildiği gibi büyüdüyse 0.0 (geçti), büyümediyse 1.0 (kaldı).
    unmarked = 0.0 if abs(trace["final"]) >= 20.0 else 1.0
    rows.append(
        (
            "O-yedek",
            "suruklenme bekleniyor (>=20m)",
            unmarked,
            0.5,
            "bool",
        )
    )

    # Q) YERDE MERKEZ-HAT (steer_kcross): +10 m ofset + 0.15 m/s itki; burun
    # tekeri PI + merkez-hat duzeltmesi cross'u tasir.
    twin = _new_twin()
    start = _base_state(
        agl=2.0, vt=200.0, vc=180.0, psi=0.3, phase=0.0, alt=100.0, cross_m=10.0
    )
    trace = _simulate(twin, 6000, start, _ground_cross_plant, audit, "cross_m")
    rows.append(("Q-yerde-merkez", "cross kalinti", abs(trace["final"]), 1.5, "m"))

    # Denetim ölçütleri (tüm vakaların ortak kaydı).
    rows.append(("I-denetime", "slew ihlali", float(audit.slew_violations), 0.0, "adet"))
    rows.append(("I-denetime", "NaN/inf", float(audit.nan_count), 0.0, "adet"))
    rows.append(("I-denetime", "sinir ihlali", float(audit.bound_violations), 0.0, "adet"))
    rows.append(
        ("I-denetime", "max adim deltasi", audit.max_step_delta, 0.061, "cmd/adim")
    )
    return [(name, metric, value, limit, value <= limit, unit) for name, metric, value, limit, unit in rows]


def _run_contract_cases() -> list[tuple[str, str, float, float, bool, str]]:
    """Geriye dönüklük vakaları: gidiş-dönüş + validate_mapping boşluğu."""
    rows: list[tuple[str, str, float, float, bool, str]] = []
    definition = _default_def()
    twin = PX4Twin.from_definition(definition)
    ok_roundtrip = twin.to_definition() == definition
    issues_default = validate_mapping(F16_CHANNEL_MAP, definition)
    issues_vocab = validate_mapping(F16_CHANNEL_MAP, _full_vocabulary_def())
    rows.append(
        ("J-sozlesme", "from->to gidis-donus", 0.0 if ok_roundtrip else 1.0, 0.0, ok_roundtrip, "bool")
    )
    rows.append(
        ("J-sozlesme", "validate_mapping(Gen-0)", float(len(issues_default)), 0.0, not issues_default, "adet")
    )
    rows.append(
        ("J-sozlesme", "validate_mapping(vocabulary)", float(len(issues_vocab)), 0.0, not issues_vocab, "adet")
    )

    # Kazanç tüketimi kanıtı: throttle kazancı 8 kat artınca farklı davranış
    # (iki bitki AYNI başlangıçtan koşturulur; hız trayektorileri ayrışır).
    slow = _new_twin()
    slow.set_targets(speed_fps=460.0)
    fast = _new_twin(gains={"fw_throttle_kp": 0.008})
    fast.set_targets(speed_fps=460.0)
    state_slow = _base_state(vt=400.0, vc=380.0)
    state_fast = dict(state_slow)
    for _ in range(200):
        slow_cmds = slow.step(state_slow, _DT)
        fast_cmds = fast.step(state_fast, _DT)
        _speed_plant(state_slow, slow_cmds, _DT)
        _speed_plant(state_fast, fast_cmds, _DT)
    differs = abs(state_slow["vt"] - state_fast["vt"]) > 1.0
    rows.append(("K-kazanc", "def kazanci etkin", 0.0 if differs else 1.0, 0.0, differs, "bool"))

    # L) Takma ad (aliasing) koruması: step'in döndürdüğü sözlük dahili durumla
    # AYNI nesne olmamalı; reset() dahili sözlüğü temizlese bile çağıranın
    # elindeki son komut sözlüğü bozulmamalı (A10 hata kaydı).
    twin_alias = _new_twin()
    returned = twin_alias.step(_base_state(), _DT)
    size_before = len(returned)
    twin_alias.reset()
    ok_alias = (
        len(returned) == size_before
        and len(returned) == sum(1 for channel in F16_CHANNEL_MAP if channel.drivable)
        and not twin_alias.last_commands
        and returned is not twin_alias.last_commands
    )
    rows.append(
        (
            "L-alias",
            "reset sonrasi donen sozluk korunur",
            0.0 if ok_alias else 1.0,
            0.0,
            ok_alias,
            "bool",
        )
    )

    # P) OPSIYONEL cross_m SAVUNMASI: bozuk tipler (dizge/bool/NaN/1e9)
    # step'i ASLA patlatmaz ve temiz koşumla birebir aynı komutu üretir —
    # kötü isteğe bağlı alan twin koşumunu twin_fault kilidine itmez
    # (A4 ValueError kilidi sözleşmesi; sessiz düşüş tasarım kararı).
    sequence = [_base_state(psi=0.3 + 0.001 * i) for i in range(40)]
    clean = _new_twin()
    clean_out = [dict(clean.step(state, _DT)) for state in sequence]
    ok_defense = True
    for bad in ("patates", True, float("nan"), 1e9, float("inf"), False):
        guarded = _new_twin()
        try:
            guarded_out = [
                dict(guarded.step({**state, "cross_m": bad}, _DT)) for state in sequence
            ]
        except (TypeError, ValueError):
            ok_defense = False
            break
        if guarded_out != clean_out:
            ok_defense = False
            break
    rows.append(
        (
            "P-savunma",
            "bozuk cross_m sessiz dusus",
            0.0 if ok_defense else 1.0,
            0.0,
            ok_defense,
            "bool",
        )
    )
    return rows


def _run_guard_cases() -> list[tuple[str, str, float, float, bool, str]]:
    """NaN/inf ve dt koruma vakaları: ValueError beklentisi."""
    rows: list[tuple[str, str, float, float, bool, str]] = []
    twin = _new_twin()
    nan_state = _base_state(theta=float("nan"))
    try:
        twin.step(nan_state, _DT)
        raised_nan = False
    except ValueError:
        raised_nan = True
    rows.append(("G-koruma", "NaN state -> ValueError", 0.0 if raised_nan else 1.0, 0.0, raised_nan, "bool"))

    inf_state = _base_state(alt=float("inf"))
    try:
        twin.step(inf_state, _DT)
        raised_inf = False
    except ValueError:
        raised_inf = True
    rows.append(("G-koruma", "inf state -> ValueError", 0.0 if raised_inf else 1.0, 0.0, raised_inf, "bool"))

    for bad_dt in (0.0, -0.01):
        try:
            twin.step(_base_state(), bad_dt)
            raised = False
        except ValueError:
            raised = True
        rows.append(
            ("H-koruma", f"dt={bad_dt} -> ValueError", 0.0 if raised else 1.0, 0.0, raised, "bool")
        )
    return rows


def main() -> int:
    """Tüm doğrulama vakalarını koşturur; tablo yazdırır ve durum kodu döndürür."""
    rows = _run_dynamic_cases() + _run_contract_cases() + _run_guard_cases()
    print("PX4Twin gercek step() - sentetik bitki dogrulama raporu")
    print("=" * 78)
    header = f"{'DURUM':<7} {'VAKA':<12} {'OLCUT':<26} {'DEGER':>10} {'ESIK':>10}  BIRIM"
    print(header)
    print("-" * 78)
    failures = 0
    for name, metric, value, limit, passed, unit in rows:
        status = "PASS" if passed else "FAIL"
        if not passed:
            failures += 1
        print(f"{status:<7} {name:<12} {metric:<26} {value:>10.4f} {limit:>10.4f}  {unit}")
    print("-" * 78)
    total = len(rows)
    print(f"ozet: {total - failures}/{total} vakalik olcut PASS; failures={failures}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
