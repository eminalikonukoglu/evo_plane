"""A1 — Orkestratör yapılandırması (plan.md §3, §4, §14.1).

``OrchestratorConfig``, nesil döngüsünün tüm eşiklerini ve paralellik
ayarlarını tek veri sınıfında toplar. JSON yükleme (``load``), kaydetme
(``save``) ve tutarlılık doğrulaması (``validate``) sağlar.

Sahiplik (plan.md §14.4): yalnızca A1 yazar; diğer agent'lar ``config.json``
üzerinden yalnızca okur. Varsayılan değerler plan.md §2'deki karar
kaydından gelir (rüzgâr 40 kt, MTOW+%20 aşırı yük, plateau %0.05/3 nesil).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, get_type_hints


@dataclass(slots=True)
class OrchestratorConfig:
    """Nesil döngüsü yapılandırması; eşikler ve paralellik ayarları.

    Attributes:
        root: Koşum kök dizini (artifacts/ ve gen_state.json bunun altındadır).
        generations: Planlanan toplam nesil sayısı.
        tier1_scenarios: Nesil başına Tier-1 senaryo havuzu büyüklüğü (~1M).
        tier2_validations: Nesil başına Tier-2 PX4 SITL doğrulama koşusu.
        tier2_sample_seed: Tier-2 örneklemesinin tohumu (yinelenebilirlik).
        max_processes: Tier-1 multiprocessing süreç sayısı (5 çekirdek).
        tier2_max_concurrent: Eşzamanlı Tier-2 PX4 SITL süreç sayısı (16 GB).
        plateau_window: Plateau kararı için ardışık nesil penceresi (3).
        plateau_threshold_pct: Pencerede iyileşme eşiği (oran; 0.05 = %5/1000
            ölçeğinde değil, oran olarak 0.05).
        target_success_rate: Hedef tam görev başarı oranı (0.99 = %99).
        target_max_g: Hedef maksimum iniş/ uçuş G sınırı (3.0).
        wind_max_kt: Senaryo rüzgâr üst sınırı (kt; karar #5: 0-40 kt).
        overload_pct: MTOW üzerindeki aşırı yük yüzdesi (karar #6: %20).
        extra: Bilinmeyen yapılandırma anahtarları (ileri uyumluluk).
    """

    root: Path = Path(".")
    generations: int = 20
    tier1_scenarios: int = 1_000_000
    tier2_validations: int = 30_000
    tier2_sample_seed: int = 42
    max_processes: int = 5
    tier2_max_concurrent: int = 3
    plateau_window: int = 3
    plateau_threshold_pct: float = 0.05
    target_success_rate: float = 0.99
    target_max_g: float = 3.0
    wind_max_kt: int = 40
    overload_pct: int = 20
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> OrchestratorConfig:
        """JSON yapılandırma dosyasını okuyup örneğe çevirir.

        Bilinen alanlar tiplerine göre eşlenir; bilinmeyen anahtarlar metne
        çevrilip ``extra`` sözlüğüne konur (ileri uyumluluk).

        Args:
            path: Yapılandırma JSON dosyasının yolu.

        Returns:
            Doldurulmuş bir ``OrchestratorConfig`` örneği.

        Raises:
            FileNotFoundError: Dosya yoksa (anlaşılır Türkçe mesajla).
            ValueError: Kök öğe bir JSON nesnesi değilse.
            json.JSONDecodeError: JSON bozuksa.
        """
        if not path.is_file():
            raise FileNotFoundError(
                f"Yapılandırma dosyası bulunamadı: {path.resolve()} "
                "(örnek anahtar listesi için orchestrator/README.md'ye bakın)"
            )
        data: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError(f"Yapılandırma bir JSON nesnesi olmalı: {path}")

        hints = get_type_hints(cls)
        kwargs: dict[str, Any] = {}
        extra: dict[str, str] = {}
        for key, raw in data.items():
            hint = hints.get(key)
            if key == "extra" and isinstance(raw, dict):
                pairs = ((str(sub_key), str(value)) for sub_key, value in raw.items())
                extra.update(pairs)
            elif hint is Path:
                kwargs[key] = Path(str(raw))
            elif hint is int:
                kwargs[key] = int(raw)
            elif hint is float:
                kwargs[key] = float(raw)
            elif hint is str:
                kwargs[key] = str(raw)
            else:
                extra[key] = str(raw)
        kwargs["extra"] = extra
        return cls(**kwargs)  # type: ignore[arg-type]

    def save(self, path: Path) -> None:
        """Yapılandırmayı JSON olarak yazar; üst klasör gerekirse oluşturulur.

        Args:
            path: Yazılacak JSON dosyasının yolu.
        """
        payload: dict[str, Any] = asdict(self)
        payload["root"] = str(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def validate(self) -> list[str]:
        """Tutarlılık kontrollerini çalıştırır; ihlalleri Türkçe döndürür.

        Kontroller plan.md §2-§4'teki kararlarla tutarlıdır: Tier-2 örneklemi
        Tier-1 havuzunu aşamaz, oranlar 0-1 aralığında kalır, fiziksel
        sınırlar pozitiftir.

        Returns:
            İhlal mesajlarının listesi; boş liste yapılandırmanın geçerli
            olduğunu gösterir.
        """
        issues: list[str] = []
        if self.generations < 1:
            issues.append(f"generations en az 1 olmalı (mevcut: {self.generations})")
        if self.tier1_scenarios < 1:
            issues.append(
                f"tier1_scenarios en az 1 olmalı (mevcut: {self.tier1_scenarios})"
            )
        if self.tier2_validations < 1:
            issues.append(
                f"tier2_validations en az 1 olmalı (mevcut: {self.tier2_validations})"
            )
        if self.tier2_validations > self.tier1_scenarios:
            issues.append(
                f"tier2_validations ({self.tier2_validations}), tier1_scenarios "
                f"({self.tier1_scenarios}) değerini aşamaz"
            )
        if self.max_processes < 1:
            issues.append(f"max_processes en az 1 olmalı (mevcut: {self.max_processes})")
        if self.tier2_max_concurrent < 1:
            issues.append(
                f"tier2_max_concurrent en az 1 olmalı "
                f"(mevcut: {self.tier2_max_concurrent})"
            )
        if self.plateau_window < 1:
            issues.append(
                f"plateau_window en az 1 olmalı (mevcut: {self.plateau_window})"
            )
        if not 0.0 <= self.plateau_threshold_pct <= 1.0:
            issues.append(
                "plateau_threshold_pct 0 ile 1 arasında olmalı "
                f"(mevcut: {self.plateau_threshold_pct})"
            )
        if not 0.0 <= self.target_success_rate <= 1.0:
            issues.append(
                "target_success_rate 0 ile 1 arasında olmalı "
                f"(mevcut: {self.target_success_rate})"
            )
        if self.target_max_g <= 0.0:
            issues.append(f"target_max_g pozitif olmalı (mevcut: {self.target_max_g})")
        if self.wind_max_kt <= 0:
            issues.append(f"wind_max_kt pozitif olmalı (mevcut: {self.wind_max_kt})")
        if self.overload_pct < 0:
            issues.append(f"overload_pct negatif olamaz (mevcut: {self.overload_pct})")
        return issues
