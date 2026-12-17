"""OWNERSHIP.toml sahiplik linti testleri (A10 QA & Entegrasyon).

Tek yazar kuralının veri kaynağı olan ``contracts/OWNERSHIP.toml`` dosyasını
``tomllib`` ile okuyup üç kuralı denetler:

1. ``[agents]`` tablosu tam olarak a1..a10 anahtarlarını içerir.
2. Glob desenleri arasında çakışma yoktur (aynı desen iki agent'ta geçemez).
3. plan.md §14.2'deki 10 modül klasörünün tamamı en az bir agent tarafından
   kapsanır.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
OWNERSHIP_PATH: Path = REPO_ROOT / "contracts" / "OWNERSHIP.toml"

#: Beklenen agent anahtarları: a1..a10 (tam 10 tane).
EXPECTED_AGENT_KEYS: frozenset[str] = frozenset(f"a{i}" for i in range(1, 11))

#: plan.md §14.2 klasör haritasındaki 10 modül klasörü.
REQUIRED_MODULE_FOLDERS: frozenset[str] = frozenset(
    {
        "orchestrator",
        "airframe",
        "scenarios",
        "runner_jsbsim",
        "px4_twin",
        "px4_sitl",
        "metrics",
        "snapshots",
        "timelapse",
        "tests",
    }
)

#: Her şeyi kapsayan yakalama desenleri (tüm modülleri kapatır).
CATCH_ALL_PATTERNS: frozenset[str] = frozenset({"*", "**"})


def _load_agents() -> dict[str, list[str]]:
    """OWNERSHIP.toml içindeki ``[agents]`` tablosunu okur ve temel tip denetimi yapar."""
    with OWNERSHIP_PATH.open("rb") as handle:
        data: dict[str, object] = tomllib.load(handle)

    agents: object = data.get("agents")
    assert isinstance(agents, dict), "[agents] tablosu OWNERSHIP.toml içinde eksik."

    parsed: dict[str, list[str]] = {}
    for agent_id, patterns in agents.items():
        assert isinstance(agent_id, str), f"geçersiz agent anahtarı: {agent_id!r}"
        assert isinstance(patterns, list), f"{agent_id} desen listesi değil: {patterns!r}"
        for pattern in patterns:
            assert isinstance(pattern, str) and pattern.strip(), (
                f"{agent_id} içinde boş/geçersiz desen: {pattern!r}"
            )
        parsed[agent_id] = patterns
    return parsed


def _pattern_root(pattern: str) -> str:
    """Glob deseninin kapsadığı kök yolu döndürür (ör. ``airframe/*`` -> ``airframe``)."""
    for trailing in ("/**", "/*", "/"):
        if pattern.endswith(trailing):
            return pattern[: -len(trailing)]
    return pattern


def _covers(pattern: str, module_folder: str) -> bool:
    """Desenin modül klasörünü (veya alt klasörlerini) kapsayıp kapsamadığını söyler."""
    if pattern in CATCH_ALL_PATTERNS:
        return True
    root: str = _pattern_root(pattern)
    return root == module_folder or module_folder.startswith(root + "/")


def test_agents_exactly_a1_to_a10() -> None:
    """[agents] tablosu tam olarak a1..a10 anahtarlarını (10 agent) içermelidir."""
    agents: dict[str, list[str]] = _load_agents()
    assert set(agents) == EXPECTED_AGENT_KEYS, (
        f"agent anahtarları a1..a10 olmalı; bulunan: {sorted(agents)}"
    )


def test_no_glob_pattern_conflicts() -> None:
    """Aynı glob deseni iki farklı agent'ta geçemez (tek yazar kuralı)."""
    owners: dict[str, set[str]] = {}
    for agent_id, patterns in _load_agents().items():
        for pattern in patterns:
            owners.setdefault(pattern, set()).add(agent_id)

    conflicts: list[str] = [
        f"{pattern!r}: {sorted(owner_ids)}"
        for pattern, owner_ids in owners.items()
        if len(owner_ids) > 1
    ]
    assert not conflicts, "birden fazla agent'a ait desenler:\n" + "\n".join(conflicts)


def test_all_module_folders_covered() -> None:
    """10 modül klasörünün tamamı en az bir agent deseni tarafından kapsanmalıdır."""
    agents: dict[str, list[str]] = _load_agents()
    uncovered: list[str] = sorted(
        module_folder
        for module_folder in REQUIRED_MODULE_FOLDERS
        if not any(
            _covers(pattern, module_folder)
            for patterns in agents.values()
            for pattern in patterns
        )
    )
    assert not uncovered, f"kapsanmayan modül klasörleri: {uncovered}"
