"""Tembel (lazy) import yardımcıları — A4 (JSBSim Koşumcu).

``jsbsim`` isteğe bağlı bir bağımlılıktır (pyproject.toml ``[sim]`` extra);
çekirdek modüllerin yüklenmesini simülasyon kütüphanesine bağlamamak için
tüm ``jsbsim`` içe aktarımları bu modüldeki ``require_jsbsim`` üzerinden
yapılır. Böylece ``import runner_jsbsim`` jsbsim kurulu olmasa da çalışır.

Sahiplik: A4 (plan.md §14.2) — yazma hakkı yalnızca ``runner_jsbsim/``
klasöründedir.
"""

from __future__ import annotations

from types import ModuleType

__all__ = ["require_jsbsim"]


def require_jsbsim() -> ModuleType:
    """``jsbsim`` modülünü tembel yükler; kuruluysa modülü döndürür.

    jsbsim kurulu değilse Türkçe ``ImportError`` fırlatır; kurulum komutu
    mesajın içinde yer alır. Tier-1 headless koşum (plan.md §11 Faz 1) ve
    işçi süreçleri bu ön koşulun arkasından geçer.
    """
    try:
        import jsbsim
    except ImportError as exc:
        msg = (
            "jsbsim paketi kurulu değil; Tier-1 JSBSim koşumu bunu gerektirir. "
            "Simülasyon bağımlılıklarını kurmak için: pip install -e '.[sim]'"
        )
        raise ImportError(msg) from exc
    return jsbsim
