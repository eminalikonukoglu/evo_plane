"""Tembel (lazy) import yardımcıları — A2 (Gövde / AeroSandbox).

AeroSandbox ve diğer simülasyon bağımlılıkları (plan.md §7) isteğe bağlıdır
(``pyproject.toml`` içinde ``[sim]`` extra'sı); çekirdek sözleşme modülleri
(``definition``, ``limit_box``, ``designer`` yardımcıları) bu bağımlılıklar
kurulu olmadan da içe aktarılabilir ve test edilebilir olmalıdır. Bu nedenle
aerosandbox yalnızca ihtiyaç anında, bu modüldeki ``require_aerosandbox``
yardımcısıyla içe aktarılır; asla modül düzeyinde import edilmez.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

from types import ModuleType

__all__ = ["require_aerosandbox", "require_casadi"]


def require_aerosandbox() -> ModuleType:
    """AeroSandbox'ı tembel olarak içe aktarır ve modülü döndürür.

    plan.md §2 karar 13 (gradyan tabanlı gövde optimizasyonu) ancak Faz 3'te
    devreye girdiğinden, aerosandbox kurulu olmayan ortamlarda çekirdek iş
    akışının kırılmaması için import çağrısı burada geciktirilir.

    Returns:
        İçe aktarılmış ``aerosandbox`` modülü.

    Raises:
        ImportError: AeroSandbox kurulu değilse; mesajda kurulum komutu
            açıkça yazılıdır.
    """
    try:
        # Tembel import kasıtlıdır; aerosandbox yalnızca gerektiğinde yüklenir.
        import aerosandbox
    except ImportError as exc:
        raise ImportError(
            "AeroSandbox kurulu değil; gövde optimizasyonu bu bağımlılığı "
            "gerektirir. Depo kökünden şununla kurun: "
            '"pip install -e \'.[sim]\'" (plan.md §7, pyproject.toml [sim] extra).'
        ) from exc
    return aerosandbox


def require_casadi() -> ModuleType:
    """casadi'yı tembel olarak içe aktarır ve modülü döndürür.

    Gradyan optimizasyonun adım alt-problemi (``optimizer.optimize_wing``)
    casadi ``opti`` yığınıyla kurulur; casadi ``[sim]`` extra'sının bir
    parçasıdır (aerosandbox ile birlikte kurulur) ve asla modül düzeyinde
    import edilmez — çekirdek iş akışı casadi kurulu olmayan ortamlarda da
    içe aktarılabilir kalmalıdır.

    Returns:
        İçe aktarılmış ``casadi`` modülü.

    Raises:
        ImportError: casadi kurulu değilse; mesajda kurulum komutu açıkça
            yazılıdır.
    """
    try:
        # Tembel import kasıtlıdır; casadi yalnızca gerektiğinde yüklenir.
        import casadi
    except ImportError as exc:
        raise ImportError(
            "casadi kurulu değil; gradyan adım alt-problemi bu bağımlılığı "
            "gerektirir. Depo kökünden şununla kurun: "
            '"pip install -e \'.[sim]\'" (plan.md §7, pyproject.toml [sim] extra).'
        ) from exc
    return casadi
