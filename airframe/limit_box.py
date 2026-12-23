"""Sabit geometri limit kutusu — A2 (Gövde / AeroSandbox).

plan.md §2 karar 15: geometri kısıtları **sabit limit kutusu** olarak uygulanır
(jet için cömert tutulur; hedef "efsane jet"). Optimize edici hangi fazda
olursa olsun geometri alanları bu kutunun dışına çıkamaz; kutu sınırları
donmuş sözleşmedir ve ancak plan.md §14.3 kuralına uygun sürüm artışıyla
değişebilir.

plan.md §2 karar 14: evrimleşecek geometriler kanat açıklığı/alanı, kuyruk
hacmi/alanı, iniş takımı boyu, ok açısı, CG ve kontrol yüzeyi boyutlarıdır;
kutunun alanları bu kararın birebir karşılığıdır.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any

__all__ = ["DEFAULT_LIMIT_BOX", "LimitBox"]


@dataclass(frozen=True, slots=True)
class LimitBox:
    """Geometri alanları için sabit alt/üst sınır kutusu (plan.md §2 karar 15).

    Her alan bir ``(alt_sınır, üst_sınır)`` ikilisidir ve adları
    ``aircraft_def.schema.json`` içindeki ``geometry`` alan adlarıyla birebir
    eşleşir. Sınırlar rasyonel jet ölçeği için cömert tutulmuştur:

    - ``wingspan_m`` 8–20 m ve ``wing_area_m2`` 20–40 m²: F-16 sınıfı (≈10 m /
      ≈28 m²) etrafında her iki yöne evrim payı bırakan aralık (W10: span üst
      sınırı 14→20 m — gradyan 14 m duvarına yapışmaz; span-bending kütle
      terimi ``airframe.optimizer`` içinde optimumu iç bölgede dengeler).
    - ``sweep_deg`` 0–45°: düz kanattan deri süpürmeye kadar.
    - ``tail_volume_ratio`` 0.0–1.2: kuyruk hacim oranı; 0.0 kuyruksuz
      (tailless / uçan kanat) tanımlar için geçerlidir (W11: alt sınır
      0.5 → 0.0; tailless tanımlar ``validate_limits``'i ihlal etmez); üst
      sınır 1.2, rudder doyumu ve pitch kontrol sorunlarına karşı kuyruk
      büyütme payıdır.
    - ``gear_height_m`` 1.2–2.6 m: tailstrike riskine karşı iniş takımı boyu.
    - ``cg_fraction`` 0.25–0.40: MAC üzerinde CG konumu (ileri/geri bant).
    - ``control_surface_scale`` 0.6–1.6: kontrol yüzeyi boyut ölçeği.
    """

    wingspan_m: tuple[float, float] = (8.0, 20.0)
    wing_area_m2: tuple[float, float] = (20.0, 40.0)
    sweep_deg: tuple[float, float] = (0.0, 45.0)
    tail_volume_ratio: tuple[float, float] = (0.0, 1.2)
    gear_height_m: tuple[float, float] = (1.2, 2.6)
    cg_fraction: tuple[float, float] = (0.25, 0.40)
    control_surface_scale: tuple[float, float] = (0.6, 1.6)

    def __post_init__(self) -> None:
        """Sınırların düzenini doğrular (alt ≤ üst, her kutu ikili)."""
        for f in dataclasses.fields(self):
            bounds = getattr(self, f.name)
            if len(bounds) != 2 or bounds[0] > bounds[1]:
                raise ValueError(
                    f"LimitBox.{f.name} alt/üst sınır ikilisi olmalı "
                    f"(alt ≤ üst): {bounds!r}"
                )

    def field_names(self) -> tuple[str, ...]:
        """Kutunun kapsadığı geometry alan adlarını döndürür."""
        return tuple(f.name for f in dataclasses.fields(self))

    def _clamp_scalar(self, name: str, value: Any) -> float:
        """Tek bir değeri ilgili kutu aralığına sıkıştırır."""
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise TypeError(
                f"geometry.{name} sayısal olmalı (aldığı değer: {value!r})"
            ) from exc
        low, high = getattr(self, name)
        return min(max(number, low), high)

    def clamp(self, d: dict[str, Any]) -> dict[str, Any]:
        """Sözlükteki geometry alanlarını kutuya sıkıştırır (yapı değişmez).

        Hem düz (flat: alan adları kök sözlükte) hem iç içe (nested:
        ``d["geometry"]`` altında) sözleşme sözlükleriyle çalışır; girdinin
        yapısını aynen korur ve **girdiyi değiştirmez**, sıkıştırılmış bir
        kopya döndürür. Kutu alanlarından sözlükte bulunmayanlar olduğu gibi
        bırakılır (alan eklenmez).

        Args:
            d: Sözleşme biçiminde gövde sözlüğü (düz ya da iç içe).

        Returns:
            ``geometry`` alanları kutu sınırlarına sıkıştırılmış yeni sözlük.

        Raises:
            TypeError: ``geometry`` alt sözlüğü var ama bir sözlük değilse ya
                da sıkıştırılan bir değer sayıya çevrilemiyorsa.
        """
        out = dict(d)
        if "geometry" in out:
            geometry = out["geometry"]
            if not isinstance(geometry, dict):
                raise TypeError(
                    f"'geometry' alanı sözlük olmalı; aldığı tür: {type(geometry).__name__}"
                )
            clamped_geometry = dict(geometry)
            for f in dataclasses.fields(self):
                if f.name in clamped_geometry:
                    clamped_geometry[f.name] = self._clamp_scalar(
                        f.name, clamped_geometry[f.name]
                    )
            out["geometry"] = clamped_geometry
            return out
        for f in dataclasses.fields(self):
            if f.name in out:
                out[f.name] = self._clamp_scalar(f.name, out[f.name])
        return out


DEFAULT_LIMIT_BOX: LimitBox = LimitBox()
# Proje standardı sabit kutu (plan.md §2 karar 15); her nesilde aynıdır.
