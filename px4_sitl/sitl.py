"""A6 — Tier-2 PX4 SITL koşum yöneticisi (plan.md §2 karar 11/19/26, §4, §14.1).

``Tier2Runner``, evrim hunisinin ikinci kademesindeki (Tier-2) gerçek PX4 SITL
doğrulama koşumlarını yönetir: nesil başına 30–50k+ koşu (karar 19), 16 GB
RAM'de 2–3 eşzamanlı PX4 süreci (karar 26). Faz 0'da yalnızca kurulum denetimi
(``check_px4_install``) etkindir; toplu koşum (``run``) Faz 1 kalibrasyonunda
etkinleşecek şekilde iskelet (stub) bırakılmıştır.

Sahiplik (plan.md §14.2): yalnızca ``px4_sitl/`` klasörü A6'ya aittir.
Tüketilen girdiler: ``aircraft.xml`` (A2), ``scenario_pool`` (A3), aday
``autopilot_def`` kayıtları (A5). Üretilen çıktılar: ``flight_result*.parquet``
ve ``flight_summary.json`` (plan.md §14.3 sözleşmeleri 4 ve 5; A7 tüketir).
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["Tier2Runner"]


def _as_bool(value: Any, default: bool) -> bool:
    """Sözlükten gelen değeri gevşek biçimde bool'a çevirir.

    ``bool("false")`` tuzaklarına karşı metin değerlerinde duyarlıdır: doğru
    sayılan metinler "1", "true", "yes", "on", "evet"; kalan her metin
    ``False`` sayılır. ``None`` gelirse varsayılan kullanılır; diğer
    tiplerde standart ``bool(value)`` uygulanır.

    Args:
        value: Yapılandımadan gelen ham değer.
        default: ``value`` ``None`` ise kullanılacak varsayılan.

    Returns:
        Çevrilmiş bool değeri.
    """
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "evet"}
    return bool(value)


@dataclass(slots=True)
class Tier2Runner:
    """Tier-2 gerçek PX4 SITL doğrulama koşumcusu (plan.md §4, adım 4).

    Attributes:
        concurrency: Eşzamanlı PX4 SITL süreç sayısı. 16 GB RAM'de bellek
            güvenliği için varsayılan 3'tür (plan.md §2 karar 26: 2–3 süreç);
            orkestratör yapılandırmasındaki karşılığı ``tier2_max_concurrent``.
        timeout_s: Tek bir SITL koşumunun sert zamanaşımı (saniye). Zamanaşan
            koşum kuyruğu kilitlemeden ``failure`` olarak kaydedilir.
        px4_dir: PX4-Autopilot deposunun kök dizini (``Makefile`` ve
            ``Platforms/PX4-SITL`` bunun altında beklenir). Boşsa
            ``check_px4_install`` eksikliği raporlar.
        use_wsl: Tier-2 süreçlerinin WSL2 içinde koşturulacağı (plan.md §10
            risk 1). ``True`` iken ``check_px4_install`` ana makinedeki
            ``make`` denetimini atlar; denetim WSL tarafına devredilir.
    """

    concurrency: int = 3
    timeout_s: float = 600.0
    px4_dir: str = ""
    use_wsl: bool = False

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Tier2Runner:
        """Orkestratör tarzı düz sözlükten koşumcu örneği kurar.

        Bilinen anahtarlar tiplerine zorlanır; eksikler varsayılan kalır.
        Orkestratör (A1) ``config.json``'ında eşzamanlılığı
        ``tier2_max_concurrent`` anahtarıyla taşır; bu adaş da kabul edilir
        (entegrasyon uyumluluğu için). Bilinmeyen anahtarlar yok sayılır.

        Args:
            config: Düz yapılandırma sözlüğü. Tanınan anahtarlar:
                ``concurrency`` / ``tier2_max_concurrent`` (int),
                ``timeout_s`` (float), ``px4_dir`` (str),
                ``use_wsl`` (bool; "1"/"true"/"evet" metinleri de doğrudur).

        Returns:
            Doldurulmuş bir ``Tier2Runner`` örneği.
        """
        base = cls()
        concurrency_raw = config.get(
            "concurrency", config.get("tier2_max_concurrent", base.concurrency)
        )
        return cls(
            concurrency=int(concurrency_raw),
            timeout_s=float(config.get("timeout_s", base.timeout_s)),
            px4_dir=str(config.get("px4_dir", base.px4_dir)),
            use_wsl=_as_bool(config.get("use_wsl"), base.use_wsl),
        )

    def run(
        self,
        scenarios: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_candidates: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Tier-2 toplu PX4 SITL doğrulamasını çalıştırır (Faz 1'de etkinleşir).

        Planlanan akışın anahattı (bu sürümde stub; plan.md §4 adım 4,
        §2 kararlar 11/19/26 ve §10 risk 2 ile uyumlu):

        1. **Sıra kuyruğu (en kötü önce):** Senaryolar, makine başına "en kötü
           senaryo" önceliğiyle sıralanır; tahmini en uzun/en kritik koşumlar
           (MTOW+%20, sınır rüzgâr, arıza enjeksiyonu) her eşzamanlı sürecin
           ilk işi olur (LPT benzeri dengeleme). Böylece toplam duvar süresi
           dengelenir ve en kötü sonuçlar en erken elde edilir.
        2. **Eşzamanlılık:** ``concurrency`` kadar (16 GB'da 2–3) PX4 SITL
           süreci açılır; her süreç kendi izole çalışma dizininde, JSBSim
           köprüsü üzerinden uçar (plan.md §7: PX4 SITL + JSBSim köprüsü).
        3. **Watchdog:** Süreç başına ``timeout_s`` zamanaşımı uygulanır;
           zamanaşan ya da çöken koşum kuyruğu kilitlemeden ``failure``
           olarak kaydedilir.
        4. **Sonuç eşleme:** Her koşum için iki sözleşme kaydı üretilir:
           * ``flight_result`` (sözleşme 4): ``scenario_id``, ``tier="tier2"``,
             ``aircraft_id``, ``autopilot``, ``telemetry_ref`` (yalnızca
             ``artifacts/`` altı), ``sample_rate_hz=100``.
           * ``flight_summary`` (sözleşme 5): ``outcome`` üçlüsünden biri —
             go-around => ``partial_success`` (karar 9); ``max_g`` zorunlu;
             ``failure_reasons`` enum'u: crash / hard_landing /
             runway_exit / mission_target_missed; opsiyonel ``sink_rate_ms``,
             ``tailstrike``, ``runway_deviation_m``, ``recovery_time_s``.
        5. **Çıktı:** Kayıt listesi döner; A7 (Metrik & Kök Neden) tüketir.

        Args:
            scenarios: Senaryo kayıtları (scenario sözleşmesi, A3 çıktısı).
            aircraft_xml_path: JSBSim gövde XML'inin yolu (A2 çıktısı;
                PX4 SITL ↔ JSBSim köprüsüne girdi).
            autopilot_candidates: Aday otopilot tanımları (autopilot_def
                sözleşmesi, A5 çıktısı); her aday ayrı bir koşum turunda
                uçurulur.

        Returns:
            (Faz 1'de) koşum başına ``flight_summary`` + ``flight_result``
            alanlarını taşıyan sözlüklerin listesi.

        Raises:
            NotImplementedError: Toplu SITL koşumu Faz 1 kalibrasyonuna
                ertelendiği için her çağrıda.
        """
        raise NotImplementedError(
            "Faz 1 kalibrasyonunda etkinleşir: PX4 SITL toplu doğrulama"
        )

    def check_px4_install(self) -> list[str]:
        """PX4-Autopilot kurulum ön koşullarını denetler; eksikleri listeler.

        Gerçek dosya sistemi denetimi yapılır (plan.md §10 risk 1, Faz 0
        erken doğrulaması):

        * ``px4_dir`` boş mu / mevcut bir dizin mi?
        * Kökünde ``Makefile`` var mı?
        * ``Platforms/PX4-SITL`` klasörü var mı?
        * ``use_wsl=False`` ise ana makinede ``make`` var mı
          (``shutil.which``)? WSL2 modunda bu denetim WSL tarafına
          devredilir (derleme araçları WSL dağıtımının içindedir).

        Returns:
            Türkçe eksiklik mesajlarının listesi; boş liste "temel kurulum
            hazır" anlamına gelir (JSBSim köprüsünün kurulması Faz 1'de ayrı
            bir adımdır).
        """
        issues: list[str] = []
        trimmed = self.px4_dir.strip()
        if not trimmed:
            issues.append(
                "px4_dir boş: PX4-Autopilot kök dizini yapılandırılmamış "
                "(Tier2Runner.from_config ile 'px4_dir' anahtarını verin)"
            )
            return issues
        px4_root = Path(trimmed)
        if not px4_root.is_dir():
            issues.append(f"px4_dir mevcut bir dizin değil: {px4_root}")
            return issues
        makefile = px4_root / "Makefile"
        if not makefile.is_file():
            issues.append(f"PX4 Makefile bulunamadı: {makefile}")
        sitl_dir = px4_root / "Platforms" / "PX4-SITL"
        if not sitl_dir.is_dir():
            issues.append(f"PX4-SITL platform klasörü bulunamadı: {sitl_dir}")
        if not self.use_wsl and shutil.which("make") is None:
            issues.append(
                "Ana makinede 'make' bulunamadı (PATH); PX4 derlemesi için gerekli "
                "(use_wsl=True ise bu denetim WSL tarafına devredilir)"
            )
        return issues
