"""Tohumlu Dryden türbülansı — W12 D2 A1 (plan §5 D2 madde 4).

Eski sinüs rüzgâr/gust modeli (``wind.speed_kt`` + ``wind.direction_deg`` +
``wind.gust_kt`` + ``wind.shear``) aynen korunur. Senaryo ``wind`` bloğuna
opsiyonel ``turbulence`` nesnesi eklenirse ortalama rüzgârın ÜZERİNE
tohumlu Dryden türbülansı (MIL-F-8785C / MIL-HDBK-1797 biçimi) eklenir:

    "wind": {
        ...,
        "turbulence": {
            "model": "dryden",   # desteklenen tek model (varsayılan "dryden")
            "intensity": 3.0,    # σ_w: dikey türbülans RMS'i (kt; >= 0, zorunlu)
            "seed": 12345        # RNG tohumu (tam sayı >= 0; opsiyonel,
                                 # verilmezse senaryo "seed" alanı kullanılır)
        }
    }

``turbulence`` yoksa/eski senaryolarda hiçbir kod yolu değişmez (çıktı D1
ile bayt-eşit). ``intensity`` = dikey rüzgâr bileşeninin standart sapması
σ_w (kt). Yatay bileşenler MIL-F-8785C ölçeklemesiyle türetilir:

* 1000 ft AGL altı: L_u = L_v = h / (0.177 + 0.000823·h)^1.2, L_w = h,
  σ_u = σ_v = σ_w / (0.177 + 0.000823·h)^0.4
* 1000 ft AGL üstü: L_u = L_v = L_w = 1750 ft, σ_u = σ_v = σ_w

Zaman sabitleri T_i = L_i / V (V = gerçek hava hızı, ft/s). Transfer
fonksiyonları (beyaz gürültü → hız):

* u: H_u(s) = σ_u √(2T_u/π) / (1 + T_u s) → ayrık AR(1)
  (y_k = a y_{k−1} + b n_k, a = e^{−dt/T_u}, b = σ_u √(1−a²); durağan
  varyans birebir σ_u², otokorelasyon e^{−k·dt/T_u})
* v, w: H(s) = σ √(T/π) (1 + √3 T s) / (1 + T s)² → 2 durumlu ayrık
  gerçekleme: x1' = −λ x1 + w, x2' = (1−√3)λ x1 − λ x2 + √3 w (λ = 1/T),
  tam üstel ayrıklaştırma F = e^{−λ dt}[[1,0],[(1−√3)λ dt, 1]] ve ayrık
  Lyapunov denklemi P = F P Fᵀ + Q (Q = [1,√3]ᵀ[1,√3]·dt) ile çıkış
  varyansı tam σ²'ye ölçeklenir.

Gürültü kaynağı ``random.Random(seed)`` (Python stdlib, Box-Muller
``gauss``); aynı tohum → aynı rüzgâr dizisi, farklı tohum → farklı dizi.
Bileşenler başlık açısıyla (``psi``) NED'e döndürülür: kuzey = u·cosψ −
v·sinψ, doğu = u·sinψ + v·cosψ, aşağı = w (aşağı pozitif). Çıkışlar
``flight.run_flight`` içinde ``atmosphere/wind-north-fps`` /
``wind-east-fps`` / ``wind-down-fps`` üzerine eklenir.

Sahiplik: A1 (plan §3) — ``runner_jsbsim/*``.
"""

from __future__ import annotations

import math
import random

__all__ = [
    "DT_TURB",
    "DrydenTurbulence",
    "turbulence_from_scenario",
]

DT_TURB: float = 1.0 / 120.0
#: Filtre adımı (sn; uçuş döngüsüyle aynı 120 Hz).

KT2FPS: float = 1.68781
#: Knot → ft/s (flight.KT2FPS ile aynı sabit; döngüsel import olmasın).

_SQRT3: float = math.sqrt(3.0)


def _changed_5pct(old: float, new: float) -> bool:
    """Zaman sabiti değişimi %5'i aştı mı (katsayı tazeleme kararı)?"""
    if old <= 0.0 or new <= 0.0:
        return True
    return abs(new - old) > 0.05 * old


def _scale_lengths(agl_ft: float) -> tuple[float, float, float, float]:
    """(L_u, L_v, L_w, sigma_orani) döner: σ_u = σ_v = σ_w · sigma_orani."""
    h = max(float(agl_ft), 10.0)
    if h < 1000.0:
        base = 0.177 + 0.000823 * h
        l_u = h / (base**1.2)
        return l_u, l_u, h, base**-0.4
    return 1750.0, 1750.0, 1750.0, 1.0


class DrydenTurbulence:
    """Tohumlu ayrık Dryden türbülans üreteci (NED hız bileşenleri, ft/s).

    Args:
        intensity_kt: Dikey türbülans σ_w (kt; >= 0).
        seed: RNG tohumu (tam sayı >= 0).
        dt: Filtre adımı (sn; varsayılan 1/120).
    """

    def __init__(self, intensity_kt: float, seed: int, dt: float = DT_TURB) -> None:
        self.intensity_kt = float(intensity_kt)
        self.seed = int(seed)
        self.dt = float(dt)
        self._rng = random.Random(self.seed)
        self._x_u = 0.0
        self._x_v = [0.0, 0.0]
        self._x_w = [0.0, 0.0]
        self._coeffs: dict[str, float] | None = None
        self._t_u = 0.0
        self._t_v = 0.0
        self._t_w = 0.0
        self._np: object | None = None
        self.steps = 0

    def _get_numpy(self) -> object:
        """numpy'yi yalnız katsayı hesabında tembel yükler."""
        if self._np is None:
            import numpy as np

            self._np = np
        return self._np

    def _second_order_coeffs(
        self, sigma_fps: float, time_const: float
    ) -> tuple[list[list[float]], list[float]]:
        """2. derece Dryden filtresi için ayrık (F, g) katsayıları."""
        np = self._get_numpy()
        dt = self.dt
        lam = 1.0 / time_const
        a = math.exp(-lam * dt)
        f = np.array(
            [[a, 0.0], [a * (1.0 - _SQRT3) * lam * dt, a]], dtype=float
        )
        b = np.array([1.0, _SQRT3], dtype=float)
        q = np.outer(b, b) * dt
        k = np.eye(4) - np.kron(f, f)
        p = np.linalg.solve(k, q.reshape(-1)).reshape(2, 2)
        var_unit = max(1e-12, float(p[1, 1]))
        scale = sigma_fps / math.sqrt(var_unit)
        g = scale * b * math.sqrt(dt)
        return f.tolist(), [float(g[0]), float(g[1])]

    def _refresh(self, vt_fps: float, agl_ft: float) -> None:
        """Zaman sabitleri/σ'ları ve ayrık katsayıları yeniden kurar."""
        v = max(float(vt_fps), 30.0)
        l_u, l_v, l_w, ratio = _scale_lengths(agl_ft)
        sigma_w = self.intensity_kt * KT2FPS
        sigma_u = sigma_w * ratio
        t_u = l_u / v
        t_v = l_v / v
        t_w = l_w / v
        self._t_u, self._t_v, self._t_w = t_u, t_v, t_w
        a_u = math.exp(-self.dt / t_u)
        b_u = sigma_u * math.sqrt(max(0.0, 1.0 - a_u * a_u))
        f_v, g_v = self._second_order_coeffs(sigma_u, t_v)
        f_w, g_w = self._second_order_coeffs(sigma_w, t_w)
        self._coeffs = {
            "a_u": a_u,
            "b_u": b_u,
            "f_v00": f_v[0][0],
            "f_v10": f_v[1][0],
            "f_v11": f_v[1][1],
            "g_v0": g_v[0],
            "g_v1": g_v[1],
            "f_w00": f_w[0][0],
            "f_w10": f_w[1][0],
            "f_w11": f_w[1][1],
            "g_w0": g_w[0],
            "g_w1": g_w[1],
        }

    def _stale(self, vt_fps: float, agl_ft: float) -> bool:
        """Katsayılar bu (V, h) için tazelenmeli mi?"""
        if self._coeffs is None:
            return True
        v = max(float(vt_fps), 30.0)
        l_u, l_v, l_w, _ratio = _scale_lengths(agl_ft)
        if _changed_5pct(self._t_w, l_w / v):
            return True
        if _changed_5pct(self._t_u, l_u / v):
            return True
        return _changed_5pct(self._t_v, l_v / v)

    def step(
        self,
        vt_fps: float,
        agl_ft: float,
        heading_rad: float,
    ) -> tuple[float, float, float]:
        """Bir filtre adımı ilerletir; (kuzey, doğu, aşağı) hızı döner (ft/s).

        Args:
            vt_fps: Gerçek hava hızı (ft/s; zaman sabitleri T = L/V).
            agl_ft: Yerden yükseklik (ft; ölçek uzunlukları/σ oranları).
            heading_rad: Uçağın başlık açısı ψ (rad; gövde→NED dönüşü).
        """
        if self.intensity_kt <= 0.0:
            self.steps += 1
            return 0.0, 0.0, 0.0
        if self._stale(vt_fps, agl_ft):
            self._refresh(vt_fps, agl_ft)
        coeffs = self._coeffs
        assert coeffs is not None
        rng = self._rng
        n_u = rng.gauss(0.0, 1.0)
        n_v = rng.gauss(0.0, 1.0)
        n_w = rng.gauss(0.0, 1.0)
        self._x_u = coeffs["a_u"] * self._x_u + coeffs["b_u"] * n_u
        xv0, xv1 = self._x_v
        self._x_v = [
            coeffs["f_v00"] * xv0 + coeffs["g_v0"] * n_v,
            coeffs["f_v10"] * xv0 + coeffs["f_v11"] * xv1 + coeffs["g_v1"] * n_v,
        ]
        xw0, xw1 = self._x_w
        self._x_w = [
            coeffs["f_w00"] * xw0 + coeffs["g_w0"] * n_w,
            coeffs["f_w10"] * xw0 + coeffs["f_w11"] * xw1 + coeffs["g_w1"] * n_w,
        ]
        self.steps += 1
        u = self._x_u
        v = self._x_v[1]
        w = self._x_w[1]
        c = math.cos(heading_rad)
        s = math.sin(heading_rad)
        return (u * c - v * s, u * s + v * c, w)


def turbulence_from_scenario(scenario: dict) -> DrydenTurbulence | None:
    """Senaryo ``wind.turbulence`` bloğunu doğrular ve üreteci kurar.

    Blok yoksa/None ise ``None`` döner (eski sinüs modeli yolu — davranış
    bayt-eşit). Blok varsa: ``model`` (varsayılan ``"dryden"``; yalnız
    ``"dryden"``), ``intensity`` (sonlu sayı ≥ 0, σ_w kt; zorunlu), ``seed``
    (tam sayı ≥ 0; opsiyonel, varsayılan senaryo ``seed`` alanı). Geçersiz
    değer Türkçe ``ValueError`` fırlatır (sessiz maskeleme yok).
    """
    if not isinstance(scenario, dict):
        return None
    wind = scenario.get("wind")
    if not isinstance(wind, dict):
        return None
    cfg = wind.get("turbulence")
    if cfg is None:
        return None
    if not isinstance(cfg, dict):
        raise ValueError(  # noqa: TRY004 — sözleşme: doğrulama hatası ValueError
            f"wind.turbulence bir nesne olmalı: {type(cfg).__name__}"
        )
    model = cfg.get("model", "dryden")
    if not isinstance(model, str):
        raise ValueError(  # noqa: TRY004 — sözleşme: doğrulama hatası ValueError
            f"wind.turbulence.model metin olmalı: {model!r}"
        )
    if model.strip().lower() != "dryden":
        raise ValueError(
            f"wind.turbulence.model desteklenmiyor: {model!r} (izinli: 'dryden')"
        )
    raw_intensity = cfg.get("intensity")
    if (
        isinstance(raw_intensity, bool)
        or not isinstance(raw_intensity, (int, float))
        or not math.isfinite(float(raw_intensity))
        or float(raw_intensity) < 0.0
    ):
        raise ValueError(
            f"wind.turbulence.intensity sonlu ve >= 0 olmalı: {raw_intensity!r}"
        )
    seed_raw = cfg.get("seed", scenario.get("seed", 0))
    if isinstance(seed_raw, bool) or not isinstance(seed_raw, int) or seed_raw < 0:
        raise ValueError(
            f"wind.turbulence.seed negatif olmayan tam sayı olmalı: {seed_raw!r}"
        )
    return DrydenTurbulence(float(raw_intensity), int(seed_raw))
