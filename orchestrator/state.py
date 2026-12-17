"""A1 — Nesil durum makinesi (plan.md §4, §14.1).

``GenState``, tek bir neslin (jenerasyonun) döngü içi ilerleyişini izler.
Faz sırası plan.md §4'teki nesil akışını izler::

    idle → designing → scenario_pool → tier1 → tier2 → rca → snapshot → done

Üretilen dosya: ``gen_state.json`` (yazma sahipliği A1, plan.md §14.1).
Durum makinesi yalnızca ileri gider; geriye dönüş ``ValueError`` ile reddedilir.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

#: plan.md §4'teki nesil akışından gelen, sıraya göre geçerli fazlar.
PHASES: tuple[str, ...] = (
    "idle",
    "designing",
    "scenario_pool",
    "tier1",
    "tier2",
    "rca",
    "snapshot",
    "done",
)


def _utc_now_iso() -> str:
    """Geçerli UTC zamanını ISO-8601 metni olarak döndürür."""
    return datetime.now(UTC).isoformat()


@dataclass(slots=True)
class GenState:
    """Tek bir neslin durum makinesi kaydı.

    Attributes:
        generation: Nesil numarası (Gen 0 taban çizgisinden başlar).
        phase: Güncel faz; ``PHASES`` içinde tanımlı olmalıdır.
        champion_aircraft_id: Güncel şampiyon gövdenin tanımı (boşsa yok).
        champion_autopilot: Güncel şampiyon otopilotun tanımı (boşsa yok).
        started_utc: Koşumun başlama zamanı (ISO-8601, UTC).
        updated_utc: Son güncelleme zamanı (ISO-8601, UTC).
    """

    generation: int = 0
    phase: str = "idle"
    champion_aircraft_id: str = ""
    champion_autopilot: str = ""
    started_utc: str = ""
    updated_utc: str = ""

    def advance(self, phase: str) -> None:
        """Durumu verilen faza ilerletir ve zaman damgalarını günceller.

        Tanımsız faz adı ve geriye doğru geçiş (örn. ``done``'dan önceki bir
        faza dönüş) ``ValueError`` yükseltir. Aynı faza tekrar ilerleme
        kabul edilir (faz içi yeniden deneme senaryosu).

        Args:
            phase: Hedef faz adı; ``PHASES`` içinde tanımlı olmalıdır.

        Raises:
            ValueError: Faz tanımsızsa veya geçiş geriye doğruysa.
        """
        if phase not in PHASES:
            raise ValueError(
                f"Tanımsız faz: {phase!r}. Geçerli fazlar: {', '.join(PHASES)}"
            )
        current_index = PHASES.index(self.phase)
        target_index = PHASES.index(phase)
        if target_index < current_index:
            raise ValueError(
                f"Geriye dönük faz geçişi geçersiz: {self.phase!r} → {phase!r} "
                "(durum makinesi yalnızca ileri gider; yeni nesil için yeni "
                "bir GenState örneği oluşturun)"
            )
        now = _utc_now_iso()
        if not self.started_utc:
            self.started_utc = now
        self.phase = phase
        self.updated_utc = now

    def save(self, path: Path) -> None:
        """Durumu JSON olarak yazar; UTC alanlarını isoformat ile günceller.

        Args:
            path: Yazılacak ``gen_state.json`` yolunun tamamı.
        """
        self.updated_utc = _utc_now_iso()
        if not self.started_utc:
            self.started_utc = self.updated_utc
        payload: dict[str, object] = asdict(self)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: Path) -> GenState:
        """Durumu JSON dosyasından okur.

        Args:
            path: Okunacak ``gen_state.json`` yolunun tamamı.

        Returns:
            Dosyadaki alanlardan kurulan ``GenState`` örneği.

        Raises:
            FileNotFoundError: Dosya yoksa (anlaşılır Türkçe mesajla).
            ValueError: İçerik bir JSON nesnesi değilse veya faz tanımsızsa.
        """
        if not path.is_file():
            raise FileNotFoundError(
                f"Durum dosyası bulunamadı: {path.resolve()} "
                "(henüz koşum başlatılmamış olabilir)"
            )
        data: object = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError(f"Durum dosyası bir JSON nesnesi olmalı: {path}")
        state = cls(
            generation=int(data.get("generation", 0)),
            phase=str(data.get("phase", "idle")),
            champion_aircraft_id=str(data.get("champion_aircraft_id", "")),
            champion_autopilot=str(data.get("champion_autopilot", "")),
            started_utc=str(data.get("started_utc", "")),
            updated_utc=str(data.get("updated_utc", "")),
        )
        if state.phase not in PHASES:
            raise ValueError(f"Durum dosyasında tanımsız faz: {state.phase!r}")
        return state
