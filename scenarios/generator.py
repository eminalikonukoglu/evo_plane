"""Senaryo havuzu üretici — A3 (Senaryo Üretici).

Grid + Monte Carlo hibrit üretim (plan.md §2 karar 7). Grid, kritik köşeleri
kararlı ve tekrarlanabilir biçimde kapsar; Monte Carlo, köşeler arası boşlukları
tekdüze örnekler (plan.md §6: "Kritik köşeler grid + boşluklar Monte Carlo").
Arıza çizimi (tür/faz/şiddet) ``failure_profile.FailureDistribution``'dan
gelir: faz ağırlıkları kritik-faz öncelikli, şiddet tür-bantlıdır (plan
karar 4 senaryo tarafı derinliği; gerekçe ``failure_profile`` docstring'inde).
**Determinizm kırılması (kabul):** eski MC arıza zinciri (ağırlıklı tür
40/20/15/15/10 + izinli-faz uniform seçimi + şiddet uniform 0.1-1.0)
arşivlenmiştir; aynı seed eski havuzu birebir üretemez. Yeni taban
stratified/bantlıdır ve Tier-1 filtresinin arıza kapsamasını gerçek olarak
iyileştirir — kabul, koordinatöre raporlanmıştır.

Şema v1.1.0 üretim bağlantısı (geriye-uyumlu): ürettiği her senaryo

* ``phases`` dizisini taşır (``Scenario.to_dict`` →
  ``mission.phases_to_schema``: FULL_MISSION'dan ``duration_s`` +
  ``altitude_ft``/``speed_kt`` + fazın mission rüzgâr zarf payı +
  değerlendirme kapısı; ``ALCALMA`` şema söz dağarcığında ``descent``
  olarak durur — A4'ün ``descent`` faz enjeksiyonu gerçek faz üstünde
  ifade edilebilir) ve
* MTOW ÜSTÜ aşırıyük varyantlarında ``payload.margin_kg``'i gerçek aşırıyük
  miktarından (``kütle − MTOW``) türetir; türetilemezse (kütle ≤ MTOW)
  alan hiç yazılmaz — alan yoksa tüketiciler nötr davranır.

RNG çizim sırası (hız → yön → kütle → CG → arıza) DEĞİŞMEDİ: tohum ve
çekirdek alanlar (scenario_id/seed/wind/mass_kg/cg_offset_m/failure) aynı
seed'de birebir aynıdır; v1.1.0 alanları çekirdeğin ÜZERİNE EKLENİR.

Yalnızca Python standart kütüphanesi kullanılır; havuz bellek içi
``list[Scenario]`` olarak döner, parquet serileştirme tüketici agent'ın
(A4) işidir.

Sahiplik: A3 (plan.md §14.1); yazma hakkı yalnızca ``scenarios/`` klasöründe.
"""

from __future__ import annotations

import argparse
import math
import random
from collections import Counter

from .failure_profile import DEFAULT_FAILURE_DISTRIBUTION, FailureDistribution
from .models import FAILURE_TYPES, Failure, Scenario, Wind

_GRID_DIRECTIONS_DEG: tuple[float, ...] = (0.0, 45.0, 90.0, 135.0, 180.0)
_GRID_MASS_FRACTIONS: tuple[float, ...] = (0.0, 0.5, 1.0, 1.2)
_GRID_CG_OFFSETS_M: tuple[float, ...] = (-0.05, 0.0, 0.05)

_SHEAR_MIN_SPEED_KT: float = 15.0
_SHEAR_TOP_ALT_M: float = 600.0
_MTOW_OVERLOAD_FACTOR: float = 1.2


def _modular_stride_indices(item_count: int, pick_count: int) -> list[int]:
    """Eşit dağılımlı deterministik indeks alt kümesi (modüler adım).

    Adım, liste uzunluğuyla aralarına asal seçilir; böylece ardışık seçimler
    iç boyutları (arıza türü, CG) dolaşarak alt kümeyi tüm eksenlere yayar.
    """
    if pick_count >= item_count:
        return list(range(item_count))
    step = item_count // 2 + 1
    while math.gcd(step, item_count) != 1:
        step += 1
    return [(i * step) % item_count for i in range(pick_count)]


class ScenarioGenerator:
    """Grid köşeleri + Monte Carlo örneklemesiyle senaryo havuzu üretir.

    Aynı tohumla üretilen havuzlar birebir aynıdır (determinizm şartı).
    """

    def __init__(
        self,
        base_empty_kg: float = 6400.0,
        mtow_kg: float = 12000.0,
        wind_max_kt: int = 40,
        seed: int = 42,
        failure_distribution: FailureDistribution | None = None,
    ) -> None:
        """Üreticiyi gövde kütle sınırları ve rüzgâr üst sınırıyla kurar.

        Args:
            base_empty_kg: Boş ağırlık (kg); kütle aralığının alt ucu.
            mtow_kg: Azami kalkış ağırlığı (kg); 1.2 katı aşırı yük üst ucudur.
            wind_max_kt: Rüzgâr üst sınırı (kt); plan.md §2 karar 5'te 40.
            seed: Grid köşelerinin ve varsayılan MC alt havuzunun tohumu.
            failure_distribution: Arıza profil dağılımı; ``None`` →
                ``DEFAULT_FAILURE_DISTRIBUTION`` (faz ağırlıkları kritik-
                faz öncelikli, şiddet tür-bantlı; bkz. ``failure_profile``).
        """
        if base_empty_kg <= 0.0:
            raise ValueError(f"base_empty_kg pozitif olmalı: {base_empty_kg}")
        if mtow_kg <= base_empty_kg:
            raise ValueError(
                f"mtow_kg ({mtow_kg}) base_empty_kg'den ({base_empty_kg}) büyük olmalı"
            )
        if wind_max_kt < 0:
            raise ValueError(f"wind_max_kt negatif olamaz: {wind_max_kt}")
        if failure_distribution is not None and not isinstance(
            failure_distribution, FailureDistribution
        ):
            raise TypeError(
                "failure_distribution FailureDistribution olmalı; gelen: "
                f"{type(failure_distribution).__name__}"
            )
        self.base_empty_kg = base_empty_kg
        self.mtow_kg = mtow_kg
        self.wind_max_kt = wind_max_kt
        self.seed = seed
        self.failure_distribution = (
            DEFAULT_FAILURE_DISTRIBUTION
            if failure_distribution is None
            else failure_distribution
        )

    @property
    def grid_size(self) -> int:
        """Grid köşe sayısı: n_hız × 5 yön × 4 kütle × 3 CG × 5 arıza türü."""
        return (
            len(self._grid_wind_speeds())
            * len(_GRID_DIRECTIONS_DEG)
            * len(_GRID_MASS_FRACTIONS)
            * len(_GRID_CG_OFFSETS_M)
            * len(FAILURE_TYPES)
        )

    def _grid_wind_speeds(self) -> tuple[float, ...]:
        """Grid rüzgâr hızları: {0, 10, 20, 30, wind_max} kt (sıralı, tekil)."""
        return tuple(sorted({0.0, 10.0, 20.0, 30.0, float(self.wind_max_kt)}))

    def _mass_from_fraction(self, fraction: float) -> float:
        """Kütle kesrini kg'a çevirir.

        0.0 → boş ağırlık, 1.0 → MTOW; 1.0 üstü MTOW çarpanı olarak aşırı
        yük ekler (1.2 → MTOW+%20, plan.md §2 karar 6).
        """
        if fraction <= 1.0:
            return self.base_empty_kg + fraction * (self.mtow_kg - self.base_empty_kg)
        return self.mtow_kg * fraction

    def _gust_kt(self, speed_kt: float) -> float:
        """Gust modeli: min(wind_max × 0.5, 0.15 × hız), tek ondalık."""
        return round(min(self.wind_max_kt * 0.5, 0.15 * speed_kt), 1)

    @staticmethod
    def _shear_enabled(speed_kt: float) -> bool:
        """Shear katmanı: hız ≥ 15 kt ise etkin; tepe irtifa 600 m."""
        return speed_kt >= _SHEAR_MIN_SPEED_KT

    def _make_scenario(
        self,
        seed: int,
        index: int,
        *,
        speed_kt: float,
        direction_deg: float,
        mass_kg: float,
        cg_offset_m: float,
        failure_type: str,
        severity: float,
        onset_phase: str,
    ) -> Scenario:
        """Alt bileşenleri kurup kimlikli ``Scenario`` üretir (id: s{seed}-{index:06d}).

        Şema v1.1.0 üretim dolgusunun kütle ayağı burada türetilir: kütle
        MTOW ÜSTÜNDEYSE ``payload.margin_kg = kütle − MTOW`` (aşırıyük
        miktarı, 3 ondalıkta); MTOW ve altında alan YAZILMAZ (``None``) —
        şema v1.1.0'da ``payload`` bloğu opsiyoneldir ve alan yoksa
        tüketiciler nötr davranır. MTOW tanımı bu üreticinin kurucu
        parametresidir (``airframe`` modülünün 12.000 kg varsayılanıyla
        hizalı; ``airframe/`` paralel ajan sahipliğinde olduğu için
        çalışma-zamanı bağımlılığı KURULMAZ). ``phases`` dolgusu ise
        ``Scenario.to_dict`` içinde tek noktadan yapılır (models.py).
        """
        wind = Wind(
            speed_kt=speed_kt,
            direction_deg=direction_deg,
            gust_kt=self._gust_kt(speed_kt),
            shear_enabled=self._shear_enabled(speed_kt),
            shear_top_alt_m=_SHEAR_TOP_ALT_M,
        )
        failure = Failure(type=failure_type, onset_phase=onset_phase, severity=severity)
        payload_margin_kg: float | None = None
        if mass_kg > self.mtow_kg + 1e-9:
            payload_margin_kg = round(mass_kg - self.mtow_kg, 3)
        return Scenario(
            scenario_id=f"s{seed}-{index:06d}",
            seed=seed,
            wind=wind,
            mass_kg=mass_kg,
            cg_offset_m=cg_offset_m,
            failure=failure,
            payload_margin_kg=payload_margin_kg,
        )

    def build_grid_corners(self) -> list[Scenario]:
        """Kararlı grid köşeleri: tam çarpım, varsayılan 5×5×4×3×5 = 1500.

        Boyutlar: rüzgâr hızı {0, 10, 20, 30, wind_max} kt; yön {0 baş, 45,
        90 yan, 135, 180 kuyruk} derece; kütle kesri {0.0 boş, 0.5, 1.0 MTOW,
        1.2 MTOW+%20}; CG ofseti {-0.05, 0.0, +0.05} m; beş arıza türü
        (plan.md §6 üretim yöntemi). Köşelerde arıza şiddeti tamdır (1.0;
        ``none`` için 0.0 — bantlar MC örnekleme içindir, köşeler uç nokta
        taşır); başlangıç fazı, türün ``FailureDistribution`` faz
        ağırlıklarına göre tohumlu çizimle seçilir — aynı seed aynı
        grid'i verir (**not:** eski izinli-faz uniform seçiminden geçişte
        grid fazları değişti; determinizm kırılması modül docstring'inde
        kabul edilmiştir). Şema v1.1.0 dolgusu: MTOW×1.2 aşırıyük
        köşelerinde ``payload.margin_kg`` = 0.2 × MTOW (varsayılanlarda
        2400.0 kg); 6 fazlı ``phases`` dizisi ``Scenario.to_dict`` üzerinden
        tüm köşelere yazılır (``ALCALMA`` → ``descent``).
        """
        rng = random.Random(self.seed)
        scenarios: list[Scenario] = []
        index = 0
        for speed_kt in self._grid_wind_speeds():
            for direction_deg in _GRID_DIRECTIONS_DEG:
                for fraction in _GRID_MASS_FRACTIONS:
                    mass_kg = self._mass_from_fraction(fraction)
                    for cg_offset_m in _GRID_CG_OFFSETS_M:
                        for failure_type in FAILURE_TYPES:
                            severity = 0.0 if failure_type == "none" else 1.0
                            onset_phase = (
                                self.failure_distribution.sample_phase(rng, failure_type)
                                if failure_type != "none"
                                else "cruise"
                            )
                            scenarios.append(
                                self._make_scenario(
                                    seed=self.seed,
                                    index=index,
                                    speed_kt=speed_kt,
                                    direction_deg=direction_deg,
                                    mass_kg=mass_kg,
                                    cg_offset_m=cg_offset_m,
                                    failure_type=failure_type,
                                    severity=severity,
                                    onset_phase=onset_phase,
                                )
                            )
                            index += 1
        return scenarios

    def build_monte_carlo(self, count: int, seed: int | None = None) -> list[Scenario]:
        """Tekdüze Monte Carlo örneklemesi; grid köşeleri arasını doldurur.

        Çizim sırası sabittir (tekrarlanabilirlik): hız → yön → kütle → CG
        → arıza (tür → faz → şiddet, tek ``sample_failure`` çağrısında).
        Aralıklar: hız 0..wind_max kt, yön 0..360°, kütle boş ağırlık..
        MTOW×1.2, CG ±0.05 m. Arıza çizimi ``FailureDistribution``'dan
        gelir (plan karar 4 senaryo tarafı): ``none`` payı %40, kalan 4
        tür eşit paylaşır; başlangıç fazı türün KRİTİK-FAZ ÖNCELİKLİ
        ağırlıklarıyla, şiddet türün bantından (engine 0.60-1.00, sensor
        0.25-1.00 ...) tekdüze çizilir ve 3 ondalığa yuvarlanır — şema
        ``failure`` alan seti {type, onset_phase, severity} aynen
        kullanılır. ``none`` için severity 0.0'a sabitlenir (nötr faz
        cruise; şiddet çizimi atlanır). Şema v1.1.0 dolgusu: MTOW üstü
        MC kütlelerinde ``payload.margin_kg`` = kütle − MTOW (3 ondalık;
        MTOW ve altında alan yazılmaz) ve 6 fazlı ``phases`` dizisi tüm
        kayıtlara yazılır — çizim sırası ve çekirdek alanlar değişmeden.

        **Determinizm kırılması (kabul):** eski zincir (şiddet uniform
        0.1-1.0 → tür ağırlıklı kümülatif çizim → faz uniform seçimi)
        arşivlenmiştir; aynı seed artık ESKİ havuzu birebir üretmez.
        Yeni tabanın gerekçesi ``failure_profile`` modül docstring'indedir.

        Args:
            count: Üretilecek senaryo sayısı.
            seed: MC alt havuzunun tohumu; ``None`` ise ``self.seed + 1``
                kullanılır (grid kimlikleriyle çakışmayı önler).

        Returns:
            Bellek içi senaryo listesi; parquet serileştirme A4'ün işidir.
        """
        if count < 0:
            raise ValueError(f"count negatif olamaz: {count}")
        effective_seed = self.seed + 1 if seed is None else seed
        rng = random.Random(effective_seed)
        mass_max_kg = self.mtow_kg * _MTOW_OVERLOAD_FACTOR
        scenarios: list[Scenario] = []
        for index in range(count):
            speed_kt = rng.uniform(0.0, float(self.wind_max_kt))
            direction_deg = rng.uniform(0.0, 360.0)
            mass_kg = rng.uniform(self.base_empty_kg, mass_max_kg)
            cg_offset_m = rng.uniform(-0.05, 0.05)
            failure = self.failure_distribution.sample_failure(rng)
            scenarios.append(
                self._make_scenario(
                    seed=effective_seed,
                    index=index,
                    speed_kt=speed_kt,
                    direction_deg=direction_deg,
                    mass_kg=mass_kg,
                    cg_offset_m=cg_offset_m,
                    failure_type=failure["type"],
                    severity=failure["severity"],
                    onset_phase=failure["onset_phase"],
                )
            )
        return scenarios

    def build_pool(self, total: int, *, small_ok: bool = False) -> list[Scenario]:
        """Havuz: önce tam grid köşeleri, kalan Monte Carlo (plan.md §2 karar 7).

        ``total`` grid köşe sayısının altındaysa ``ValueError`` yükseltilir;
        havuz her koşulda tam grid seti içerir. Küçük duman-testi havuzları
        için ``small_ok=True``: grid'den eşit dağılımlı alt küme + kalan
        Monte Carlo karışımı üretilir.

        Args:
            total: İstenen toplam senaryo sayısı.
            small_ok: ``total < grid boyutu`` iken küçük havuza izin verir.

        Returns:
            Grid + MC senaryolarının birleşik listesi (kimlikler tekildir).
        """
        if total < 0:
            raise ValueError(f"total negatif olamaz: {total}")
        grid = self.build_grid_corners()
        if total < len(grid):
            if not small_ok:
                raise ValueError(
                    f"total ({total}) grid köşe sayısının ({len(grid)}) altında; "
                    "havuz her zaman tam grid seti içerir. Duman testi için "
                    "build_pool(..., small_ok=True) ya da build_monte_carlo kullanın."
                )
            return self._small_pool(grid, total)
        monte_carlo = self.build_monte_carlo(total - len(grid))
        return [*grid, *monte_carlo]

    def _small_pool(self, grid: list[Scenario], total: int) -> list[Scenario]:
        """Küçük havuz: modüler adımlı grid alt kümesi + kalan Monte Carlo."""
        if total == 0:
            return []
        grid_count = max(1, total // 2)
        indices = _modular_stride_indices(len(grid), grid_count)
        picked = [grid[i] for i in indices]
        return [*picked, *self.build_monte_carlo(total - grid_count)]


def _summarize(pool: list[Scenario], grid_part: int) -> str:
    """Havuz özeti metni: grid/MC sayıları, arıza dağılımı, aralık denetimi."""
    counts = Counter(s.failure.type for s in pool)
    distribution = ", ".join(f"{name}={counts.get(name, 0)}" for name in FAILURE_TYPES)
    speeds = [s.wind.speed_kt for s in pool]
    masses = [s.mass_kg for s in pool]
    return "\n".join(
        [
            f"toplam={len(pool)} (grid={grid_part}, monte_carlo={len(pool) - grid_part})",
            f"ariza dagilimi: {distribution}",
            f"ruzgar hizi araligi: {min(speeds):.1f}..{max(speeds):.1f} kt",
            f"kutle araligi: {min(masses):.1f}..{max(masses):.1f} kg",
        ]
    )


def _print_tier2_selection(pool: list[Scenario], budget: int, seed: int) -> None:
    """Tier-2 önceliklendirme köprüsü: seçim raporu + kapsama raporu yazar.

    ``build_pool`` havuzu sözlükleşir ve ``tier2_priority.select_for_tier2``
    ile bütçe kadar sınırda senaryo seçilir (plan.md §10 risk 2 önlemi).
    Tembel import: ``tier2_priority`` → ``mission`` → ``generator`` döngüsü
    modül düzeyinde kurulmasın.
    """
    from .tier2_priority import (  # tembel import: döngüyü kırar
        coverage_report,
        format_coverage,
        select_for_tier2,
    )

    records = [scenario.to_dict() for scenario in pool]
    report = select_for_tier2(records, budget=budget, seed=seed)
    print(report.summary())
    print()
    print(format_coverage(coverage_report(list(report.selected), records)))


def main(argv: list[str] | None = None) -> int:
    """CLI giriş noktası: ``python -m scenarios.generator N`` → havuz özeti.

    ``--tier2-select N --seed S`` verilirse havuzdan N senaryo Tier-2
    önceliklendirmesiyle seçilir ve seçim + kapsama raporu yazılır
    (havuz özeti basılmaz; bkz. ``scenarios.tier2_priority``).
    """
    parser = argparse.ArgumentParser(
        prog="python -m scenarios.generator",
        description="N senaryoluk grid+MC havuzu uretir ve ozetini yazar (A3).",
    )
    parser.add_argument(
        "count",
        nargs="?",
        type=int,
        default=200,
        help="havuz buyuklugu (varsayilan: 200)",
    )
    parser.add_argument(
        "--tier2-select",
        type=int,
        default=None,
        metavar="N",
        help="havuzdan N senaryoyu Tier-2 icin onceliklendir (plan risk 2 onlemi)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="tier2 secim esitlik-bozma tohumu (varsayilan: 42)",
    )
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error("count en az 1 olmalidir")
    if args.tier2_select is not None and args.tier2_select < 1:
        parser.error("tier2-select en az 1 olmalidir")
    generator = ScenarioGenerator()
    grid_size = generator.grid_size
    pool = generator.build_pool(args.count, small_ok=True)
    if args.tier2_select is not None:
        _print_tier2_selection(pool, args.tier2_select, args.seed)
        return 0
    grid_part = grid_size if args.count >= grid_size else max(1, args.count // 2)
    if args.count < grid_size:
        print(
            f"[not] count ({args.count}) < grid boyutu ({grid_size}): "
            "moduler adimli grid alt kumesi + Monte Carlo karisimi kullanildi."
        )
    print(f"Senaryo havuzu ozeti (seed={generator.seed}, grid boyutu={grid_size})")
    print(_summarize(pool, grid_part))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
