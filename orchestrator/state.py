"""A1 — Nesil durum makinesi (plan.md §4, §14.1).

``GenState``, tek bir neslin (jenerasyonun) döngü içi ilerleyişini izler.
Faz sırası plan.md §4'teki nesil akışını izler::

    idle → designing → scenario_pool → tier1 → tier2 → rca → snapshot → done

Üretilen dosya: ``gen_state.json`` (yazma sahipliği A1, plan.md §14.1).
Durum makinesi yalnızca ileri gider; geriye dönüş ``ValueError`` ile reddedilir.

Faz makinesine ek olarak bu modül, faz geçişi olmayan orkestratör olaylarını
(``gen0_planned`` gibi) ``gen_events.jsonl`` dosyasına append-only JSONL
satırları olarak kaydeder; ``gen_state.json``'ın şeması değişmez.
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

#: Faz makinesine girmeyen orkestratör olaylarının append-only JSONL
#: günlüğü (``gen_state.json`` ile aynı kök dizinde durur).
EVENTS_FILENAME = "gen_events.jsonl"

GEN_SCREENED = "gen_screened"
#: W11 screen kapısı olayı: ``run_generation`` tanımı ``screen_definition``
#: ile elediğinde (``screened_out=True``, uçuş yok) yazılır; gerekçeler +
#: ``screening.json`` yolu ve özet taşınır.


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


def append_event(
    path: Path,
    event: str,
    payload: dict[str, str] | None = None,
) -> dict[str, str]:
    """Orkestratör olayını append-only JSONL günlüğüne tek satır olarak ekler.

    Faz makinesine girmeyen olaylar (örn. ``gen0_planned``) burada kaydedilir;
    ``gen_state.json``'ın faz şeması bilinçli olarak değiştirilmez. Her satır
    en az ``time_utc`` ve ``event`` anahtarlarını taşır; ``payload`` değerleri
    metne çevrilir (JSON güvenliği).

    Args:
        path: Olay günlüğü dosyasının yolu (genelde ``gen_events.jsonl``).
        event: Olay adı (örn. ``"gen0_planned"``).
        payload: Olaya ek anahtar-değer çiftleri; ``None`` ise boş geçilir.

    Returns:
        Günlüğe yazılan kayıt (``time_utc`` + ``event`` + payload).
    """
    record: dict[str, str] = {"time_utc": _utc_now_iso(), "event": event}
    if payload:
        record.update({str(key): str(value) for key, value in payload.items()})
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def read_events(path: Path) -> list[dict[str, str]]:
    """Olay günlüğünü satır satır okur; bozuk satırları atlar.

    Args:
        path: Okunacak ``gen_events.jsonl`` yolunun tamamı.

    Returns:
        Günlükteki kayıtlar (dosya yoksa boş liste; eksik satırlar yoksayılır).
    """
    if not path.is_file():
        return []
    events: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            events.append({str(key): str(value) for key, value in data.items()})
    return events
