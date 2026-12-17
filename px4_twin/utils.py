"""Küçük kontrol yardımcıları — A5 (PX4 İkizi).

Tier-1 hızlı elemede (plan.md §4, §2 karar 18) ikizin PX4 blok
replikalarının kullanacağı saf matematik yardımcıları: doygunluk, slew
limiter, PID adımı ve açı sarma. Tümü stdlib ``math`` ile yazıldı;
numpy/casadi yasağı bu paket için tasarım gereğidir — saf Python sayı
döngüleri ~1M koşu hızını Tier-1'de korur ve bağımlılık yüzeyi küçük
kalır (plan.md §10 bütçe tablosu).

Tüm fonksiyonlar yan etkisizdir (saf): girdileri değiştirmez, yalnızca
değer döndürür; ``pid_step`` durumunu dönüş üçlüsüyle çağırana taşır.

Sahiplik: A5 (plan.md §14.2) — yazma hakkı yalnızca ``px4_twin/``.
"""

from __future__ import annotations

import math

__all__ = ["pid_step", "saturation", "slew_limiter", "wrap_angle_deg"]


def saturation(value: float, lo: float, hi: float) -> float:
    """``value``'yu [lo, hi] aralığına kıskatır (doygunluk bloğu).

    PX4 kontrol bloklarındaki aktüatör/komut doygunluklarının ortak yapı
    taşıdır; ``pid_step`` anti-windup integral kıskacı da bunu kullanır.

    Args:
        value: Kıskanılacak değer.
        lo: Alt sınır (``hi``'den büyük olamaz).
        hi: Üst sınır.

    Returns:
        float: [lo, hi] aralığına indirgenmiş değer.

    Raises:
        ValueError: ``lo > hi`` ise (anlamsız aralık).

    Examples:
        >>> saturation(1.7, -1.0, 1.0)
        1.0
        >>> saturation(0.25, -1.0, 1.0)
        0.25
    """
    if lo > hi:
        raise ValueError(f"saturation: lo > hi olamaz (lo={lo!r}, hi={hi!r})")
    if value > hi:
        return hi
    if value < lo:
        return lo
    return value


def slew_limiter(value_prev: float, target: float, rate: float, dt: float) -> float:
    """Slew limiter: ``value_prev``'den ``target``'a en fazla ``rate * dt`` adım.

    Fabrika (callable döndüren) desen yerine düz fonksiyon olarak yazıldı:
    adım büyüklüğü çağrı başına ``rate * dt`` ile sınırlıdır ve yeni değer
    doğrudan döner. Fark adımdan küçükse hedefe ulaşılır (aşım yok); yön
    farkın işaretinden gelir. Tier-1 ikizinde aktüatör ve komut yükseliş
    sınırlarının (rate limit) replikası bunun üzerinedir.

    Args:
        value_prev: Bir önceki adımın değeri.
        target: Ulaşılmak istenen değer.
        rate: Birim zaman başına maksimum değişim hızı (negatif olamaz).
        dt: Adım süresi (saniye; negatif olamaz, 0'da değer değişmez).

    Returns:
        float: ``value_prev``'e en yakın, hız sınırlı yeni değer.

    Raises:
        ValueError: ``rate < 0`` veya ``dt < 0`` ise.

    Examples:
        >>> slew_limiter(0.0, 10.0, 2.0, 1.0)   # rate*dt = 2.0 tavan adım
        2.0
        >>> slew_limiter(0.0, 1.0, 2.0, 1.0)    # fark adımdan küçük → hedef
        1.0
        >>> slew_limiter(2.0, 1.0, 2.0, 1.0)    # ini yönü simetriktir
        1.0
    """
    if rate < 0.0:
        raise ValueError(f"slew_limiter: rate negatif olamaz; gelen: {rate!r}")
    if dt < 0.0:
        raise ValueError(f"slew_limiter: dt negatif olamaz; gelen: {dt!r}")
    delta = target - value_prev
    max_step = rate * dt
    if abs(delta) <= max_step:
        return target
    return value_prev + math.copysign(max_step, delta)


def pid_step(
    setpoint: float,
    measured: float,
    prev_error: float,
    integral: float,
    kp: float,
    ki: float,
    kd: float,
    dt: float,
    integral_limit: float = 1e6,
) -> tuple[float, float, float]:
    """Tek PID adımı; ``(u, yeni_error, yeni_integral)`` üçlüsü döndürür.

    Hata tanımı PX4 hizalıdır: ``error = setpoint - measured``. İntegral
    ``error * dt`` ile birikir ve ``[-integral_limit, +integral_limit]``
    aralığına kıskanılır (anti-windup); türev ``dt`` üzerinden geriye
    bakar. ``u`` doygunluk uygulanmamış ham çıkıştır — aktüatör sınırları
    senaryoya bağlı olduğundan çağıran ``saturation`` ile kısar.

    Args:
        setpoint: Hedef değer.
        measured: Ölçülen değer.
        prev_error: Bir önceki adımın hatası (türev için).
        integral: Bir önceki adımın integral bileşeni.
        kp: Oransal kazanç.
        ki: İntegral kazancı.
        kd: Türev kazancı.
        dt: Adım süresi (saniye; pozitif olmalı).
        integral_limit: İntegral kıskacı (anti-windup); varsayılan 1e6,
            pratikte sınırsız. PX4 benzeri I-term sınırı Faz 4'te kazanç
            setiyle bağlanacaktır (plan.md §11 Faz 4).

    Returns:
        tuple[float, float, float]: ``(u, yeni_error, yeni_integral)``;
        çağıran bu durumu bir sonraki adıma taşır.

    Raises:
        ValueError: ``dt <= 0`` (türev tanımsız) veya ``integral_limit < 0``
            ise.

    Examples:
        >>> pid_step(1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.1)
        (1.0, 1.0, 0.1)
    """
    if dt <= 0.0:
        raise ValueError(f"pid_step: dt pozitif olmalı; gelen: {dt!r}")
    if integral_limit < 0.0:
        raise ValueError(f"pid_step: integral_limit negatif olamaz; gelen: {integral_limit!r}")
    error = setpoint - measured
    new_integral = saturation(integral + error * dt, -integral_limit, integral_limit)
    derivative = (error - prev_error) / dt
    u = kp * error + ki * new_integral + kd * derivative
    return u, error, new_integral


def wrap_angle_deg(angle: float) -> float:
    """Açıyı derecede [-180, 180) aralığına sarar (+180 → -180'e döner).

    PX4 tutum/rate bloklarındaki açı farklarının kısa yoldan alınması için
    kullanılır; sonucun mutlak değeri 180'i aşamaz.

    Args:
        angle: Derece cinsinden açı (sınırsız büyüklükte olabilir).

    Returns:
        float: [-180, 180) aralığına sarılmış açı.

    Examples:
        >>> wrap_angle_deg(190.0)
        -170.0
        >>> wrap_angle_deg(-190.0)
        170.0
        >>> wrap_angle_deg(370.0)
        10.0
        >>> wrap_angle_deg(180.0)
        -180.0
    """
    return angle - 360.0 * math.floor((angle + 180.0) / 360.0)
