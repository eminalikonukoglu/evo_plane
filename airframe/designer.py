"""Gövde tasarımcısı (optimizasyon kabuğu) — A2 (Gövde / AeroSandbox).

plan.md §4 adım 1 ve §6: gövde yeniden-parametreleştirme + gradyan-tabanlı
optimizasyon, AeroSandbox ile yapılır ve çıktı JSBSim XML'e aktarılır
(``xml_export``). Kök neden analizinin (A7) "fiziksel" etiketleri, hangi
geometri alanlarının objective/kısıtlara gireceğini belirler.

**Bugün çalışan kısım:** ``apply_limit_box`` — sabit limit kutusunu (plan.md
§2 karar 15) düz/iç içe sözleşme sözlüğüne uygular; nesil döngüsünün Faz 3
öncesi adımlarında da kullanılabilir.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

from typing import Any

from .limit_box import DEFAULT_LIMIT_BOX, LimitBox

__all__ = ["AirframeDesigner", "apply_limit_box"]


class AirframeDesigner:
    """AeroSandbox tabanlı gövde yeniden-parametreleştirme ve optimizasyon.

    plan.md §2 karar 13: optimizasyon **gradyan tabanlıdır** (AeroSandbox);
    plan.md §2 karar 15: geometri **sabit limit kutusu** içine hapsolur.
    Araç bağımlılığı tembel yüklenir (``airframe._lazy.require_aerosandbox``);
    aerosandbox kurulu olmasa da bu sınıf içe aktarılabilir kalır.
    """

    def optimize(
        self, base_definition: dict[str, Any], rca_report: dict[str, Any]
    ) -> dict[str, Any]:
        """Baz gövdeyi RCA etiketlerine göre gradyan-tabanlı yeniden-optimize eder.

        plan.md §11 Faz 3'te etkinleşir; bugün ``NotImplementedError`` fırlatır.
        Faz 3 algoritma anahattı:

        1. **Etiket ayrıştırma:** ``rca_report`` (A7, metrics.schema.json)
           içinden "fiziksel" kök neden etiketleri ve frekansları çıkarılır;
           "kontrol" etiketleri bu modülün kapsamı dışıdır (A5'e aittir).
           Etiket → geometri kolu eşlemesi:
        2. **Problem kurulumu:** ``aerosandbox.OptimizationProblem`` kurulur;
           tasarım değişkenleri ``LimitBox`` sınırlarıyla bağlanır:
        3. **Amaç fonksiyonu:** ağırlıklı görev metriklerinin (kaza oranı,
           max G, sink rate, tailstrike, pist sapması) aero-surrogate tahmini
           minimize edilir; ağırlıklar etiket frekansından gelir:
        4. **Kısıtlar:** trim (denge uçuşu), yakıt/kütle tutarlılığı ve
           ``validate_limits`` kutusu.
        5. **Çözüm:** gradyan tabanlı çözücü (``optim.optimize``) koşturulur;
           başarısızlıkta son geçerli aday geri çekilir.
        6. **Çıkış:** yeni tanım ``apply_limit_box`` ile kutuya son kez
           sıkıştırılır, ``AircraftDefinition.validate_limits`` ile doğrulanır,
           ``generation`` bir artırılır ve şema sözlüğü döndürülür.

        Args:
            base_definition: Şema biçiminde baz gövde sözlüğü (önceki nesil
                şampiyonu ya da Gen 0 taban çizgisi).
            rca_report: A7 kök neden raporu (fiziksel/kontrol etiketleri).

        Returns:
            Şema biçiminde yeni gövde sözlüğü (``aircraft_def.json``).

        Raises:
            NotImplementedError: Faz 3'e kadar stub.
        """
        raise NotImplementedError(
            "Faz 3'te etkinleşir: AeroSandbox gradyan optimizasyonu (plan.md §11 Faz 3)"
        )


def apply_limit_box(
    definition: dict[str, Any],
    box: LimitBox | None,
) -> dict[str, Any]:
    """Sözleşme sözlüğündeki geometriyi sabit limit kutusuna sıkıştırır.

    ``LimitBox.clamp`` ince sarmalayıcısıdır: hem düz (geometri alanları kök
    sözlükte) hem iç içe (``definition["geometry"]`` altında) yapıyı kabul
    eder ve girdiyle aynı yapıyı döndürür; girdi değiştirilmez.

    Args:
        definition: Şema biçiminde gövde sözlüğü (düz ya da iç içe).
        box: Uygulanacak kutu; ``None`` ise ``DEFAULT_LIMIT_BOX`` kullanılır
            (plan.md §2 karar 15: kutu nesiller arası sabittir).

    Returns:
        Geometrisi kutu sınırlarına sıkıştırılmış yeni sözlük.

    Examples:
        >>> apply_limit_box({"geometry": {"wingspan_m": 99.0}}, None)
        {'geometry': {'wingspan_m': 14.0}}
    """
    return (box if box is not None else DEFAULT_LIMIT_BOX).clamp(definition)
