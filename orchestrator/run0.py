"""A1 — Uçtan uca mini-nesil koşumu (plan.md §5-§8 döngüsünün ilk gerçek turu).

``run_mini_generation``; plan.md §5-§8'in tarif ettiği nesil döngüsünün ilk
GERÇEK turunu tek çağrıda koşar::

    plan (gen0.build_plan) → senaryo havuzu (A3 gen_mission_scenarios) →
    gerçek koşum (A4 Tier1Runner, JSBSim 120 Hz) → metrik (A7 evaluate) →
    snapshot paketi (A8 SnapshotWriter) → olay günlüğü (gen_events.jsonl)

Orkestrasyon bu modülde kalır; A3/A4/A7/A8 kodları değiştirilmez, yalnızca
import edilir (plan.md §14.2 tek yazar kuralı). Snapshot paketinin
``aircraft_mesh`` ve ``autopilot_graph`` girdileri bugün A2/A5 üreticileri
devrede olmadığından, koşum tanımından türetilen AÇIK yer tutucularla
doldurulur; üreticiler devreye girdiğinde bu çağrılar onlara bağlanır.

Şampiyon görev kaydı: koşum bittikten sonra en zorlu uçuş (önce ``failure``,
sonra ``partial_success``; eşitlikte en yüksek ``max_g``) seçilir ve
``run_flight`` deterministik olduğu için (RNG = scenario_id + seed) o
senaryo 100 Hz telemetriyle TEK SEFER yeniden koşularak kayda alınır.

Otomatik evrim turu (``evolve_generation``, ``run-gen0 --evolve``): döngünün
TAM bir turu, ilk kez otomatik. Kaynak nesil paketinin (``gen_000``) GERÇEK
``metrics.json`` sonuçları kanıt olur (``evidence``); A7 ``recommend`` kök
nedenleri ``EvolutionAction`` listesine çevirir; A2 ``apply_actions`` gövde
hedeflerini (sabit limit kutusuyla) ve A5 ``apply_gain_actions`` otopilot
kazanç/yapı hedeflerini uygular; evrilmiş tanım/otopilotla ``run_generation``
ile yeni nesil GERÇEK koşulur; ``gen_N+1`` paketi yazılır ve
gen_N↔gen_N+1 defter/fark özeti üretilir. A2/A5 kodları değiştirilmez,
yalnızca import edilir. Dürüstlük ilkesi: hiçbir aksiyon uygulanmasa bile tur
tamamlanır ve durum raporlanır — ilk turun amacı MEKANİZMANIN döndüğünün
kanıtıdır; ölçüm değişimi bonustur.

Gradyan kanat bacağı (``use_gradient=True``, A2 ``airframe.optimizer`` zinciri):
kanat hedefi (``wing.area`` ya da ``wing.structural_margin`` —
``airframe.evolve.GRADIENT_WING_TARGETS``) aksiyonlarda VARSA kanat yazımı
artık kör ±%2 küçük adımı değildir — ``optimize_wing`` (VLM-in-the-loop gradyan
döngüsü, ``budget_iters=20``, **yapısal mod** ``impose_structural=True`` —
karar 35; ``wing.structural_margin`` için açıkça ``True``) koşulur ve
``apply_optimized`` sonucu sabit limit kutusu onayıyla tanıma yazar;
açıklık/alan deltaları ``gradient_optimizer`` fark bloğuna (iterasyon,
iyileşme %, süre, clamp raporu, yapısal mod notu) taşınır. Gradyan bacağı
çalıştıysa kanat hedeflerinin kaderi ``fate="applied_gradient"`` olur
(``apply_actions``'ta skip görünen ``wing.structural_margin`` dahil) ve
``airframe_changed_fields`` gradyan deltalarını da taşır. Optimizer patlarsa
(casadi/ipopt sorunları) Türkçe ``gen_gradient_fallback`` olayı yazılır ve tur
eski küçük-adım yoluyla sürer (gerileme yok); aerosandbox/casadi kurulu
değilse (``ImportError``, ``[sim]`` extra'sı olmadan) düşüş sessizdir ve
nedeni diff bloğunda raporlanır.
``use_gradient=False`` bugünkü davranışı birebir sürer (bayt-uyumluluk).

Morf gen aktarımı (``use_morph=True``, B5 ``airframe.morphology.morph_step``):
turda bir kez evrilmiş tanım üzerinde çağrılır; dönen tanım (``morph_genes``
güncel) kullanılır, rapor ``summary["morph_optimizer"]`` +
``evolution_diff["morph_optimizer"]`` alanlarına yazılır. Fonksiyon/modül
yoksa çökmez: ``{"ran": False, "reason": "morph_step yok"}``.

Uyarlanabilir strateji bacağı (``strategy_input``, A7 ``metrics.strategy``
bağlantısı): ``recommend`` her tur aynı statik tablo ağırlıklarını ürettiği
için durgunluk yanıtı ÇAĞIRAN katmandadır — ``adapt_actions`` ağırlıkları
override eder (adım boost merdiveni ×1/×2/×3/×4; iniş baskınlığında
landing-lehine/seyir-aleyhine eğim) ve uyarlanmış aksiyonlar o turun
apply bacaklarına geçer; ``strategy_applied`` olayı (boost, durgun tur,
rescale sayısı) her tur kanıtı yazar, bloktaki ``action_weights`` çok-
nesilli sürücüde zincir hafızası olur (sonraki turun
``current_action_weights``'i). ``strategy_input=None`` (varsayılan)
bugünkü davranışı birebir sürer (bayt-uyumluluk).

Çıktı düzeni (``out_root`` varsayılanı: geçerli çalışma dizini)::

    artifacts/gen0_run/               — gen 0 mini koşumu (run_mini_generation)
      plan.json                     — bu koşuma göre daraltılmış Gen 0 planı
      scenarios.json                — koşulan senaryo havuzu (sözleşme kayıtları)
      flight_summaries.json         — A4 flight_summary kayıtları
      champion_flight_<id>.csv      — şampiyon uçuşun 100 Hz telemetrisi
      champion_flight_result.json   — şampiyon uçuşun flight_result kaydı
      gen_000/                      — A8 paketi (4 dosya + snapshot_manifest.json)

    artifacts/gen1_run/               — evrim turu (evolve_generation)
      plan.json / scenarios.json / flight_summaries.json / champion_*  — yeni neslin iz dosyaları
      evolution_ledger.txt          — gen_000↔gen_001 A8 defter tablosu + plateau kararı
      evolution_diff.json           — iki neslin metrik/aksiyon fark özeti
      gen_001/                      — A8 paketi (4 dosya + snapshot_manifest.json)

Olay günlüğü ``<out_root>/gen_events.jsonl``: mini koşumda ``gen0_run_complete``
/ ``gen0_run_failed``; evrim turunda ``gen_evolved`` (aksiyonlar dahil) /
``gen_evolve_failed`` satırları eklenir ve Türkçe ``RuntimeError`` fırlatılır
(CLI çıkış kodu 2).

Kod sahipliği: A1 (plan.md §14.2) — ``orchestrator/`` dışına KOD yazılmaz;
``artifacts/`` klasörü koşum çıktı alanıdır (koşum ürünleri oraya yazılır).
"""

from __future__ import annotations

import copy
import csv
import json
import re
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from airframe.definition import AircraftDefinition, default_aircraft_definition
from airframe.evolve import GRADIENT_WING_TARGETS, ApplyResult, apply_actions
from airframe.limit_box import DEFAULT_LIMIT_BOX
from airframe.optimizer import ApplyOptimizedResult, apply_optimized, optimize_wing
from metrics.actions import ActionType, EvolutionAction, explain, recommend
from metrics.engine import evaluate
from metrics.strategy import (
    EXPLORATION_START_GENERATION,
    AdaptiveActions,
    StrategyInput,
    adapt_actions,
    exploration_actions,
)
from orchestrator.gen0 import Gen0Plan, build_plan, to_json, validate_plan
from orchestrator.state import EVENTS_FILENAME, GEN_SCREENED, append_event
from orchestrator.workers import resolve_workers
from px4_twin.evolve import GainApplyResult, apply_gain_actions
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF, run_flight
from runner_jsbsim.runner import Tier1Runner
from scenarios.mission import (
    MissionPhase,
    ProfileActionResult,
    apply_profile_actions,
    gen_mission_scenarios,
    mission_total_s,
)
from snapshots.ledger import (
    GenerationRow,
    PlateauVerdict,
    build_ledger,
    ledger_table,
    plateau_check,
)
from snapshots.writer import MANIFEST_FILENAME, SnapshotWriter

__all__ = [
    "AIRCRAFT_DEF_FILENAME",
    "AUTOPILOT_DEF_FILENAME",
    "EVOLVED_AIRCRAFT_ID_TEMPLATE",
    "EVOLVED_AUTOPILOT_NAME_TEMPLATE",
    "EVOLVE_EVENT",
    "EVOLVE_FAILED_EVENT",
    "GEN0_RUN_DIRNAME",
    "GEN_SCREENED",
    "GRADIENT_BUDGET_ITERS",
    "GRADIENT_FALLBACK_EVENT",
    "PROFILE_TRACE_FILENAME",
    "STRATEGY_APPLIED_EVENT",
    "WORKERS_CEILING",
    "evolution_preview",
    "evolve_generation",
    "gradient_line",
    "run_generation",
    "run_mini_generation",
]

GEN0_RUN_DIRNAME = "gen0_run"
#: Mini koşum paket kökü: ``<out_root>/artifacts/gen0_run/``.

WORKERS_CEILING = 5
#: Tarihsel sabit (plan.md §2 karar 24; D1/D2 pinleri için korunur). W12 D3'ten
#: itibaren varsayılan işçi sayısı ``orchestrator.workers.resolve_workers()`` ile
#: çözülür (EVO_WORKERS ya da ``max(1, cpu − 4)``); bu sabit artık üst sınır değildir.

MINI_GENERATION = 0
#: Mini koşum her zaman Gen 0 taban çizgisini temsil eder (plan.md §11 Faz 1).

EVOLVE_EVENT = "gen_evolved"
#: Evrim turunun başarı olayı: aksiyonlar ve iki neslin ölçüleri dahildir.

EVOLVE_FAILED_EVENT = "gen_evolve_failed"
#: Evrim turunun hata olayı (kanıttan koşuma herhangi bir katmanda hata).

EVOLVE_ERROR_LABEL = "Evrim turu"
#: Evrim turu hatalarında ``RuntimeError`` mesaj öneki.

EVOLVED_AIRCRAFT_ID_TEMPLATE = "jet_f16class_g{generation:03d}"
#: Evrilmiş gövde kimliği deseni (taban: ``AircraftDefinition.example()``).

EVOLVED_AUTOPILOT_NAME_TEMPLATE = "gen{generation:03d}-evolved"
#: Evrilmiş otopilot adı deseni (taban: ``DEFAULT_AUTOPILOT_DEF``).

PROFILE_TRACE_FILENAME = "profile.json"
#: Evrilmiş görev profilinin run dizinine yazılan iz dosyası (A3 → A4/A6
#: zincirinin sözleşme taşıyıcısı; ``gen_mission_scenarios(profile=...)``
#: girdisinin kalıcı kanıtı; zincirde bir sonraki turun tabanı).

AIRCRAFT_DEF_FILENAME = "aircraft_def.json"
#: Koşumda GERÇEKTE kullanılan gövde tanımının run dizinine yazılan izi (W5):
#: ``evolve_generation`` sonraki turun tabanını buradan okur (nesiller arası
#: geometri birikimi). Snapshot paketine (``gen_NNN/``) GİRMEZ — manifest
#: hash'i değişmez; dosya yoksa evrim eski davranışla ``example()`` tabanına düşer.

AUTOPILOT_DEF_FILENAME = "autopilot_def.json"
#: Koşumda GERÇEKTE kullanılan otopilot tanımının run dizinine yazılan izi
#: (W5): kazanç/yapı birikimi bir sonraki evrim turunun tabanıdır
#: (``DEFAULT_AUTOPILOT_DEF`` yerine kaynak run dizinindeki tanım okunur).

_WING_TARGET_PARAM = "wing.area"
#: (Geriye uyum sabiti) birincil kanat hedefi; gradyan tetikleyici küme artık
#: ``airframe.evolve.GRADIENT_WING_TARGETS`` = {``wing.area``,
#: ``wing.structural_margin``} (W9-B2). A2 ``optimize_wing`` tasarımsal olarak
#: (wingspan_m, wing_area_m2) ikilisini yönetir (``airframe.optimizer._DV_NAMES``).

_STRUCTURAL_MARGIN_TARGET = "wing.structural_margin"
#: W5/W4 yapısal marj hedefi: gradyan bacağı ``impose_structural=True`` ile
#: koşar (kütle geri-beslemesi + max-G cezası); sözleşme alanı olmadığından
#: ``apply_actions`` doğrudan yazmaz, canlı yol gradyan bacağıdır.

GRADIENT_BUDGET_ITERS = 20
#: Evrim turu gradyan bacağına verilen iterasyon bütçesi (sıcak VLM ile
#: saniyeler mertebesinde koşum; A1 zincir bağlama kararı).

GRADIENT_IMPOSE_STRUCTURAL = True
#: Kanat gradyanında kütle geri-beslemesi + max-G cezası bayrağı (plan karar
#: 35): ``optimize_wing(..., impose_structural=True)`` — optimum artık kutu
#: üst köşesinden iç bölgeye çekilir (ölçüm: S 39.999→29.651 m², n_limit
#: 2.81 ≤ 3.0). Gece zinciri yayınındaki taban çizgileri yalın mod
#: (``False``) ile arşivlendi; yalın mod bayt-uyumluluk için optimizer'da
#: varsayılan kalır, zincirin kendisi yapısal modu seçer.

GRADIENT_FALLBACK_EVENT = "gen_gradient_fallback"
#: Gradyan optimizer patladığında yazılan olay: Türkçe gerekçe + eski
#: küçük-adım yola güvenli düşüş (gerileme yok) kanıtı.

STRATEGY_APPLIED_EVENT = "strategy_applied"
#: A7 uyarlanabilir stratejinin tur başına uygulama olayı (boost çarpanı,
#: durgun tur sayısı, rescale sayısı) — çok-nesilli zincirde her evrim turu
#: için yazılır; ``strategy_input=None`` turlarda yazılmaz (bayt-uyumluluk).

_GRADIENT_NOTE: str = (
    "Yapısal mod (karar 35): kütle geri-beslemesi (alan + W10 span-bending "
    "b^2.5) + max-G cezası optimumu kutu üst köşesinden iç bölgeye çeker "
    "(ölçümlü: S 39.999→29.651 m², J %43.29, n_limit 2.81 ≤ 3.0; W10: "
    "wingspan üst sınırı 14→20 m, span-bending kütle terimi açıklığı da "
    "iç bölgede dengeler — airframe/optimizer.py docstring)."
)
#: ``gradient_optimizer`` bloğuna taşınan dürüstlük notu (yapısal mod).

_SOURCE_DIR_PATTERN = re.compile(r"^gen_(\d{3,})$")
#: Kaynak nesil paketi dizin adı deseni (yazıcı ``gen_{generation:03d}``).

_OUTCOME_SEVERITY: dict[str, int] = {
    "failure": 0,
    "partial_success": 1,
    "full_success": 2,
}
#: Şampiyon seçiminde "en zorlu" sıralaması: kaza < yarı başarı < tam başarı.

_TELEMETRY_FLOAT_COLUMNS: tuple[str, ...] = (
    "t_s",
    "alt_ft",
    "agl_ft",
    "vc_kt",
    "vt_fps",
    "hdot_fps",
    "theta_rad",
    "phi_rad",
    "psi_rad",
    "nz",
    "cross_m",
)
#: ``run_flight`` 100 Hz telemetri CSV'sinin float sütunları (``phase`` int).


def _generation_mesh(
    plan: Gen0Plan,
    aircraft_def: dict[str, Any] | None,
    generation: int,
) -> dict[str, Any]:
    """Nesil snapshot'ının ``aircraft_mesh`` sözlüğünü üretir (GERÇEK ÜRETİCİ).

    W3-A'dan itibaren gerçek üretici ``airframe.mesh_export.export_aircraft_mesh``
    devrede (A2 sahipliği; plan.md §14.1): kanat VLM planform istasyonları,
    gövde omurgası ve kuyruk kabuğundan wireframe (``points``/``edges``) —
    açıklık/alan/süpürme değiştiğinde düğümler gerçek ölçüyü izler
    (kanıt: gen0 ±4,98 m → gen1 ±7,0 m, %40,6 açıklık artışı, sha256
    deterministik). ``aircraft_def`` verilmezse (Gen 0 yolu) taban tanım
    (``AircraftDefinition.example()``) gerçek exporter'a verilir — 4-düğümlük
    yer tutucu dönemi kapandı (bilinçli kırılma: Gen 0 çapı artık VLM gerçek).

    Args:
        plan: Koşum planı (yedek ``aircraft_id`` kaynağı).
        aircraft_def: ``aircraft_def`` sözleşme sözlüğü ya da ``None``.
        generation: Snapshot'ın nesil numarası.

    Returns:
        ``aircraft_mesh.json`` içeriği olarak yazılacak sözlük.
    """
    from airframe.mesh_export import export_aircraft_mesh  # lazy import

    if aircraft_def is None:
        aircraft_def = default_aircraft_definition().to_dict()
    aircraft_id = str(aircraft_def.get("aircraft_id", plan.aircraft_id))
    export = export_aircraft_mesh(
        aircraft_def,
        generation=generation,
        aircraft_id=aircraft_id,
    )
    return export.to_dict()


def _autopilot_graph_mmd(autopilot_def: dict[str, Any]) -> str:
    """``autopilot_def`` sözlüğünden Mermaid blok şeması türetir (A5 bekleniyor).

    Gerçek şema üreticisi A5'tir; A5'in grafik çıktısı devreye girene kadar
    otopilot tanımının ``structure.blocks`` zinciri ve ``gains`` özeti
    okunabilir bir ``flowchart`` metnine çevrilir (Gen-0: px4_default
    kazanç seviyesine denk taban otopilot, plan.md §5).

    Args:
        autopilot_def: autopilot_def sözleşme sözlüğü (koşumda kullanılan).

    Returns:
        ``autopilot_graph.mmd`` dosyasına yazılacak Mermaid metni.
    """
    structure = autopilot_def.get("structure")
    blocks = [str(block) for block in (structure or {}).get("blocks", [])]
    gains = autopilot_def.get("gains")
    gain_note = ", ".join(
        f"{key}={value}" for key, value in sorted((gains or {}).items())
    )
    name = str(autopilot_def.get("name", "autopilot"))
    lines = ["flowchart LR", "    RC[RC/Telemetri] --> MUX[Mode Mux]"]
    previous = "MUX"
    for block in blocks:
        node = block.upper()
        lines.append(f"    {previous} --> {node}[{block}]")
        previous = node
    lines.append(f"    {previous} --> ACT[Aktüatörler]")
    target = blocks[0].upper() if blocks else "MUX"
    lines.append(f'    GAINS["{name} kazançları: {gain_note}"] --> {target}')
    return "\n".join(lines) + "\n"


def _select_champion(summaries: list[dict[str, Any]]) -> dict[str, Any]:
    """En zorlu uçuşun ``flight_summary`` kaydını seçer (snapshot şampiyonu).

    Sıralama: outcome ağırlığı (failure < partial_success < full_success),
    eşitlikte en yüksek ``max_g``, o da eşitlikte ``scenario_id``
    (determinizm; aynı havuz her zaman aynı şampiyonu verir).

    Args:
        summaries: A4 üretimi ``flight_summary`` sözlükleri (boş olamaz).

    Returns:
        Şampiyon olarak seçilen uçuş özeti sözlüğü.
    """
    return min(
        summaries,
        key=lambda item: (
            _OUTCOME_SEVERITY.get(str(item.get("outcome")), len(_OUTCOME_SEVERITY)),
            -float(item.get("max_g", 0.0)),
            str(item.get("scenario_id", "")),
        ),
    )


def _telemetry_rows(path: Path) -> list[dict[str, Any]]:
    """100 Hz telemetri CSV'sini snapshot ``champion_flight`` satırlarına çevirir.

    ``runner_jsbsim.flight.run_flight`` telemetri başlık düzeni okunur;
    ``phase`` sütunu tam sayıya, diğer sütunlar ``float``'a çevrilir
    (JSONL/parquet satır uyumu). Yazıcı tüm sütunları ``%.4f`` biçiminde
    döktüğü için ``phase`` de "0.0000" gibi bir metin gelebilir; bu yüzden
    ``float`` üzerinden sarılır. Yazıcının dosya SONUNA eklediği
    ``# meta twin_mode=...`` kanıt satırı (``_TelemetryWriter.finalize``)
    yorum satırı olarak atlanır — aksi halde float'a çevrim patlar.
    """
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        data_lines = (line for line in handle if not line.lstrip().startswith("#"))
        for record in csv.DictReader(data_lines):
            row: dict[str, Any] = {}
            for column, value in record.items():
                if column == "phase":
                    row[column] = int(float(value))
                elif column in _TELEMETRY_FLOAT_COLUMNS:
                    row[column] = float(value)
            rows.append(row)
    return rows


def _write_json(path: Path, payload: Any) -> None:
    """Sözlüğü/listeyi UTF-8, ``indent=2`` JSON olarak yazar (A1 JSON üslubu)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _definition_is_v2(definition: Any) -> bool:
    """Tanım genom-v2 mi (``topology`` bloğu taşıyor mu)?

    ``AircraftDefinition`` (tipli ``topology`` alanı) ya da sözleşme sözlüğü
    (``topology`` anahtarı; ``extra`` taşıyıcısı dâhil) kabul edilir. Legacy
    tanımlarda (topology yok) ``False`` döner — W11 öncesi davranış birebir.
    """
    if isinstance(definition, dict):
        return definition.get("topology") is not None
    if getattr(definition, "topology", None) is not None:
        return True
    extra = getattr(definition, "extra", None)
    return isinstance(extra, dict) and extra.get("topology") is not None


def run_generation(
    count: int = 3,
    seed: int = 42,
    out_root: Path | None = None,
    *,
    generation: int = MINI_GENERATION,
    aircraft_def: dict[str, Any] | None = None,
    autopilot_def: dict[str, Any] | None = None,
    profile: Sequence[MissionPhase] | None = None,
    use_twin_commands: bool = False,
    plan_overrides: dict[str, Any] | None = None,
    complete_event: str | None = "gen0_run_complete",
    failed_event: str = "gen0_run_failed",
    error_label: str = "Mini-nesil koşumu",
    scenarios: Sequence[dict[str, Any]] | None = None,
    write_telemetry: bool = True,
    write_snapshot: bool = True,
    cruise_speedup: float = 1.0,
    screen: bool | None = None,
    workers: int | None = None,
) -> dict[str, Any]:
    """Uçtan uca tek nesil koşumunu yürütür ve özet sözlük döndürür (çekirdek).

    ``run_mini_generation`` ile aynı boru hattı — plan → senaryo →
    ``Tier1Runner`` GERÇEK koşum → ``metrics.evaluate`` → şampiyon telemetrisi
    → ``SnapshotWriter`` paketi → olay günlüğü — fakat evrim turunun
    ihtiyaçları için parametreli:

    * ``generation``: paket numarası (``gen_{generation:03d}``) ve koşum
      dizini (``gen0`` için ``gen0_run``, diğerlerinde ``genN_run``).
    * ``aircraft_def`` / ``autopilot_def``: evrilmiş tanım/otopilot
      sözlükleri; ``None`` Gen-0 varsayıllarına (paket-içi f16 /
      ``DEFAULT_AUTOPILOT_DEF``) düşer. ``aircraft_def`` sözlüğü (morph_genes
      dâhil) olduğu gibi snapshot izine yazılır ve hem ``Tier1Runner.run``
      hem şampiyon ``run_flight`` çağrısına ``aircraft_def=`` olarak geçirilir
      (W9-B2 + B1).
    * ``profile``: görev profili demeti (A3 ``apply_profile_actions``
      çıktısı gibi); ``None`` (varsayılan) ``FULL_MISSION``'a düşer ve
      v1 davranışı birebir sürer. ``None`` dışında bir profil verilirse
      havuz ``gen_mission_scenarios(profile=...)`` ile o profilden üretilir
      ve faz detayı ``profile.json`` iz dosyasına yazılır (kanıt + zincir).
    * ``use_twin_commands``: ``True`` → PX4 ikiz komutları TÜKETİLİR
      (twin real mod); ``False`` (varsayılan) Gen-0 tabanı sürer.
    * ``complete_event``: başarı olayı adı; ``None`` olay yazmaz (evrim
      turu kendi zengin olayını yazar). ``failed_event`` / ``error_label``
      hata olayını ve Türkçe ``RuntimeError`` önekini seçer.
    * ``scenarios`` (W10): verilmişse senaryo havuzu **yeniden üretilmez**;
      verilen kayıtlar kullanılır ve ``scenarios.json``'a aynen yazılır
      (eşleştirilmiş/paired koşular aynı havuzu paylaşır; ``count`` yerine
      havuz uzunluğu geçerlidir).
    * ``write_telemetry`` (W10): ``False`` → şampiyon telemetri uçuşu
      (``run_flight``) koşulmaz; ``champion_flight_*.csv`` ve
      ``champion_flight_result.json`` yazılmaz (slim koşu).
      ``flight_summaries.json`` ve metrikler yine üretilir.
    * ``write_snapshot`` (W10): ``False`` → ``SnapshotWriter`` paketi
      yazılmaz (``gen_NNN/`` ve manifest yok); özette ``snapshot_dir=None``,
      manifest/metric yolları ve ``manifest_sha256`` boş dizgedir (slim koşu).
    * ``cruise_speedup`` (W10): SEYIR fazı sim-süre sıkıştırma çarpanı;
      ``Tier1Runner.run`` ve (``write_telemetry=True`` iken) şampiyon
      ``run_flight`` çağrısına geçirilir (varsayılan 1.0 → eski davranış
      birebir; 1.0 iken stub uyumu için kwarg gönderilmez).
    * ``screen`` (W11): ``True`` → ``runner.run`` öncesi ``screen_definition``
      kapısı (``screening.json`` yazılır); ret → uçuş yok, ``screened_out``
      özeti + ``GEN_SCREENED`` olayı. ``None`` (varsayılan) → yalnız v2
      (``topology`` bloklu) tanımlarda etkin; ``False`` kapatır. Legacy
      tanımlar (topology yok) varsayılanda etkilenmez.
    * ``workers`` (W12 D3): işçi (süreç) sayısı; ``None`` (varsayılan) →
      ``resolve_workers()`` (``EVO_WORKERS`` ya da ``max(1, cpu − 4)``).
      Açık değer verilirse aynen kullanılır; işçi sayısı yine senaryo sayısını
      aşmaz (``min(count, workers)``). Eski davranış ``min(count, 5)`` idi.

    Args:
        count: Koşulacak senaryo (uçuş) sayısı; en az 1 (``scenarios``
            verilmediğinde; verilmişse havuz uzunluğu kullanılır).
        seed: Senaryo üretim tohumu (tekrarlanabilirlik).
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini.
        generation: Nesil numarası (paket/dizin adlandırması + metrikler).
        aircraft_def: ``aircraft_def`` sözleşme sözlüğü; ``None`` = taban.
        autopilot_def: ``autopilot_def`` sözleşme sözlüğü; ``None`` = taban.
        profile: Görev profili demeti; ``None`` = ``FULL_MISSION``.
        use_twin_commands: İkiz komutlarının tüketilmesi (twin real mod).
        plan_overrides: ``build_plan``'a ek geçersiz kılmalar (ör. ``notes``).
        complete_event: Başarı olayı adı; ``None`` olay yazmaz.
        failed_event: Hata olayı adı.
        error_label: ``RuntimeError`` mesaj öneki.
        scenarios: Hazır senaryo havuzu (W10); verilirse yeniden üretilmez.
        write_telemetry: Şampiyon telemetri uçuşu/CSV/result yazımı (W10).
        write_snapshot: ``SnapshotWriter`` paket yazımı (W10).
        cruise_speedup: SEYIR fizik adımı sıkıştırma çarpanı (W10; ≥ 1.0).
        screen: W11 screen kapısı (``None`` → v2 tanımlarda etkin, ``True``
            zorla aç, ``False`` kapat).
        workers: İşçi sayısı (``None`` → ``resolve_workers()``; açık değer
            aynen, ``min(count, workers)``).

    Returns:
        Özet sözlüğü: ``generation``, ``success_rate``, ``partial_success_rate``,
        ``crash_rate``, ``max_g_p99``, ``max_g_peak``, ``outcomes``,
        ``champion_scenario_id``, ``wall_s`` ve tüm çıktı dosya yolları
        (slim koşuda telemetri/snapshot yolları boş ya da ``None``).

    Raises:
        ValueError: ``count`` 1'den küçükse, ``scenarios`` boşsa, profil
            kanonik 6 fazı taşımıyorsa veya plan doğrulaması ihlal edilirse.
        RuntimeError: Herhangi bir katman hata verirse; özgün hata ``from``
            ile korunur.
    """
    if count < 1 and scenarios is None:
        raise ValueError(f"count en az 1 olmalı (mevcut: {count})")
    root = Path.cwd() if out_root is None else Path(out_root)
    run_name = GEN0_RUN_DIRNAME if generation == MINI_GENERATION else f"gen{generation}_run"
    run_dir = root / "artifacts" / run_name
    events_path = root / EVENTS_FILENAME
    autopilot = (
        dict(autopilot_def) if autopilot_def is not None else dict(DEFAULT_AUTOPILOT_DEF)
    )
    t0 = time.perf_counter()
    try:
        # W10: verilmiş havuz yeniden üretilmez; verilen kayıtlar kullanılır.
        if scenarios is not None:
            scenario_list = [dict(item) for item in scenarios]
            if not scenario_list:
                raise ValueError("scenarios boş olamaz (en az 1 senaryo)")
        else:
            scenario_list = None
        effective_count = int(count) if scenario_list is None else len(scenario_list)
        workers = min(effective_count, resolve_workers(workers))
        overrides: dict[str, Any] = {
            "scenario_pool_size": effective_count,
            "workers": workers,
        }
        if plan_overrides:
            overrides.update(plan_overrides)
        plan = build_plan(overrides)
        issues = validate_plan(plan)
        if issues:
            raise ValueError(f"Gen {generation} planı geçersiz: {'; '.join(issues)}")
        if scenario_list is None:
            scenario_list = gen_mission_scenarios(int(count), int(seed), profile=profile)
        run_dir.mkdir(parents=True, exist_ok=True)
        plan_path = run_dir / "plan.json"
        plan_path.write_text(to_json(plan), encoding="utf-8")
        # W5 birikim izleri: koşumda GERÇEKTE kullanılan tanımlar run dizinine
        # yazılır (snapshot paketinin dışında — manifest hash'i değişmez);
        # ``evolve_generation`` sonraki turun tabanını buradan okur.
        effective_aircraft_def = (
            dict(aircraft_def)
            if aircraft_def is not None
            else default_aircraft_definition().to_dict()
        )
        aircraft_def_path = run_dir / AIRCRAFT_DEF_FILENAME
        _write_json(aircraft_def_path, effective_aircraft_def)
        autopilot_def_path = run_dir / AUTOPILOT_DEF_FILENAME
        _write_json(autopilot_def_path, autopilot)
        _write_json(run_dir / "scenarios.json", scenario_list)
        profile_trace_path = run_dir / PROFILE_TRACE_FILENAME
        if profile is not None:
            _write_json(profile_trace_path, _profile_trace(profile))

        # W11 screen kapısı: v2 (topology) tanımlarda varsayılan etkin; legacy
        # tanımlar etkilenmez. Uçuştan önce hızlı doğrulama; ret → uçuşsuz özet.
        screening_active = (
            _definition_is_v2(effective_aircraft_def) if screen is None else bool(screen)
        )
        screening_path: Path | None = None
        if screening_active:
            from airframe.screening import screen_definition  # tembel: W11-SCREEN

            screen_report = screen_definition(effective_aircraft_def)
            if not isinstance(screen_report, dict):
                raise TypeError(
                    "screen_definition sözlük döndürmeli: "
                    f"{type(screen_report).__name__}"
                )
            screening_path = run_dir / "screening.json"
            _write_json(screening_path, screen_report)
            if not bool(screen_report.get("ok")):
                wall = round(time.perf_counter() - t0, 3)
                reasons = [
                    str(reason) for reason in (screen_report.get("reasons") or [])
                ]
                screened_summary: dict[str, Any] = {
                    "generation": generation,
                    "count": int(effective_count),
                    "seed": int(seed),
                    "workers": workers,
                    "use_twin_commands": bool(use_twin_commands),
                    "success_rate": 0.0,
                    "partial_success_rate": 0.0,
                    "crash_rate": 0.0,
                    "max_g_p99": 0.0,
                    "tailstrike_rate": 0.0,
                    "max_g_peak": 0.0,
                    "outcomes": {},
                    "champion_scenario_id": "",
                    "wall_s": wall,
                    "run_dir": str(run_dir),
                    "plan_path": str(plan_path),
                    "aircraft_def_path": str(aircraft_def_path),
                    "autopilot_def_path": str(autopilot_def_path),
                    "scenarios_path": str(run_dir / "scenarios.json"),
                    "flight_summaries_path": "",
                    "champion_csv_path": "",
                    "champion_result_path": "",
                    "profile_trace_path": (
                        str(profile_trace_path) if profile is not None else ""
                    ),
                    "snapshot_dir": None,
                    "manifest_path": "",
                    "metrics_path": "",
                    "manifest_sha256": "",
                    "events_path": str(events_path),
                    "screened_out": True,
                    "screen_reasons": reasons,
                    "screening_path": str(screening_path),
                    "screened": screen_report.get("checks", {}),
                    "screen_summary": str(screen_report.get("summary", "")),
                    "screen_metrics": screen_report.get("metrics", {}),
                }
                append_event(
                    events_path,
                    GEN_SCREENED,
                    {
                        "generation": generation,
                        "seed": seed,
                        "count": effective_count,
                        "reasons": "; ".join(reasons) or "-",
                        "screening_path": str(screening_path),
                        "summary": str(screen_report.get("summary", "")),
                        "wall_s": f"{wall:.2f}",
                    },
                )
                return screened_summary

        runner = Tier1Runner(workers=workers)
        # W9-B2 + B1: evrilmiş aircraft_def (morph_genes dâhil) Tier-1 koşumuna
        # geçirilir — B1 tanımdan türetilen JSBSim varyantını kullanır.
        # W10: cruise_speedup yalnız varsayılan dışındayken kwarg olarak
        # geçirilir (1.0 = eski davranış birebir; eski stub imzaları uyumlu).
        run_kwargs: dict[str, Any] = {"aircraft_def": effective_aircraft_def}
        if use_twin_commands:
            run_kwargs["use_twin_commands"] = True
        if cruise_speedup != 1.0:
            run_kwargs["cruise_speedup"] = float(cruise_speedup)
        summaries = runner.run(scenario_list, "", autopilot, **run_kwargs)
        _write_json(run_dir / "flight_summaries.json", summaries)

        scenario_map = {str(item["scenario_id"]): item for item in scenario_list}
        metrics = evaluate(summaries, generation, scenarios=scenario_map)

        champion = _select_champion(summaries)
        champion_id = str(champion["scenario_id"])
        csv_path: Path | None = None
        result_path: Path | None = None
        rows: list[dict[str, Any]] = []
        if write_telemetry:
            csv_path = run_dir / f"champion_flight_{champion_id}.csv"
            flight_kwargs: dict[str, Any] = {
                "telemetry_path": csv_path,
                "aircraft_def": effective_aircraft_def,
            }
            if use_twin_commands:
                flight_kwargs["use_twin_commands"] = True
            if cruise_speedup != 1.0:
                flight_kwargs["cruise_speedup"] = float(cruise_speedup)
            raw = run_flight(
                scenario_map[champion_id],
                autopilot,
                **flight_kwargs,
            )
            result_path = run_dir / "champion_flight_result.json"
            _write_json(result_path, raw.get("flight_result", raw))
            rows = _telemetry_rows(csv_path)

        manifest: dict[str, Any] | None = None
        gen_dirname = f"gen_{generation:03d}"
        if write_snapshot:
            writer = SnapshotWriter(root=run_dir)
            manifest = writer.write_generation_snapshot(
                generation=generation,
                metrics=metrics,
                aircraft_mesh=_generation_mesh(plan, aircraft_def, generation),
                autopilot_graph_mmd=_autopilot_graph_mmd(autopilot),
                champion_flight_rows=rows,
            )
        wall = round(time.perf_counter() - t0, 3)
        outcome_counts = Counter(str(item.get("outcome")) for item in summaries)
        summary: dict[str, Any] = {
            "generation": generation,
            "count": int(effective_count),
            "seed": int(seed),
            "workers": workers,
            "use_twin_commands": bool(use_twin_commands),
            "success_rate": float(metrics["full_success_rate"]),
            "partial_success_rate": float(metrics["partial_success_rate"]),
            "crash_rate": float(metrics["crash_rate"]),
            "max_g_p99": float(metrics["max_g_p99"]),
            # A5 seçim kuralının dördüncü bileşeni (tailstrike ters, ×0.2):
            # özet artık kuyruk vuruşu oranını da taşır; multigen şampiyon
            # zinciri bu alanı CompositeScore'a besler.
            "tailstrike_rate": float(metrics["tailstrike_rate"]),
            "max_g_peak": max(float(item.get("max_g", 0.0)) for item in summaries),
            "outcomes": dict(sorted(outcome_counts.items())),
            "champion_scenario_id": champion_id,
            "wall_s": wall,
            "run_dir": str(run_dir),
            "plan_path": str(plan_path),
            "aircraft_def_path": str(aircraft_def_path),
            "autopilot_def_path": str(autopilot_def_path),
            "scenarios_path": str(run_dir / "scenarios.json"),
            "flight_summaries_path": str(run_dir / "flight_summaries.json"),
            "champion_csv_path": str(csv_path) if csv_path is not None else "",
            "champion_result_path": str(result_path) if result_path is not None else "",
            "profile_trace_path": str(profile_trace_path) if profile is not None else "",
            "snapshot_dir": str(run_dir / gen_dirname) if write_snapshot else None,
            "manifest_path": (
                str(run_dir / gen_dirname / MANIFEST_FILENAME) if write_snapshot else ""
            ),
            "metrics_path": (
                str(run_dir / gen_dirname / "metrics.json") if write_snapshot else ""
            ),
            "manifest_sha256": (
                str(manifest["sha256"]) if manifest is not None else ""
            ),
            "events_path": str(events_path),
        }
        if screening_path is not None:
            summary["screening_path"] = str(screening_path)
        if complete_event is not None:
            append_event(
                events_path,
                complete_event,
                {
                    "count": effective_count,
                    "seed": seed,
                    "workers": workers,
                    "full_success_rate": f"{metrics['full_success_rate']:.4f}",
                    "max_g_p99": f"{metrics['max_g_p99']:.3f}",
                    "wall_s": f"{wall:.2f}",
                    "manifest": summary["manifest_path"],
                    "sha256": summary["manifest_sha256"],
                },
            )
        return summary
    except Exception as exc:
        try:
            append_event(
                events_path,
                failed_event,
                {
                    "count": count,
                    "seed": seed,
                    "generation": generation,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
            )
        except OSError:
            pass  # olay günlüğü yazılamazsa özgün hata kaybolmasın
        msg = f"{error_label} başarısız ({type(exc).__name__}): {exc}"
        raise RuntimeError(msg) from exc


def run_mini_generation(
    count: int = 3,
    seed: int = 42,
    out_root: Path | None = None,
) -> dict[str, Any]:
    """Uçtan uca mini-nesil koşumunu yürütür ve özet sözlük döndürür.

    Akış: ``build_plan`` → ``gen_mission_scenarios`` → ``Tier1Runner`` ile
    GERÇEK JSBSim koşumu (işçi sayısı ``min(count, resolve_workers())``) → ``metrics.evaluate``
    → şampiyon uçuşun 100 Hz telemetrisi → ``SnapshotWriter`` paketi
    (``gen_000``) → ``gen0_run_complete`` olayı. Hata durumunda olay günlüğüne
    ``gen0_run_failed`` yazılır ve Türkçe ``RuntimeError`` fırlatılır.

    Bu fonksiyon ``run_generation``'ın Gen 0 varsayıllı ince sarmalayıcısıdır
    (imza ve davranış v1'den birebir korunur); evrim turu
    ``evolve_generation`` parametreli çekirdeği kullanır.

    Args:
        count: Koşulacak senaryo (uçuş) sayısı; en az 1.
        seed: Senaryo üretim tohumu (tekrarlanabilirlik).
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini. Paket
            ``<out_root>/artifacts/gen0_run/`` altına, olay günlüğü
            ``<out_root>/gen_events.jsonl`` yoluna yazılır.

    Returns:
        Özet sözlüğü: ``success_rate``, ``partial_success_rate``, ``crash_rate``,
        ``max_g_p99``, ``max_g_peak``, ``wall_s``, sonuç sayaçları, şampiyon
        kimliği ve tüm çıktı dosya yolları.

    Raises:
        ValueError: ``count`` 1'den küçükse veya plan doğrulaması ihlal edilirse.
        RuntimeError: Herhangi bir katman (senaryo/koşum/metrik/snapshot) hata
            verirse; özgün hata ``from`` ile korunur.
    """
    return run_generation(count, seed, out_root)


def _load_source_metrics(source_run_dir: Path) -> dict[str, Any]:
    """Kaynak nesil paketinden kanıt (``metrics.json``) okur ve denetler.

    Args:
        source_run_dir: Kaynak nesil paketi (``.../gen0_run/gen_000``).

    Returns:
        ``metrics.json`` içeriği (``rca`` alanı kanıt kök nedenlerini taşır).

    Raises:
        FileNotFoundError: Paket ya da ``metrics.json`` yoksa.
        TypeError: İçerik JSON nesnesi (dict) değilse.
        ValueError: Kök neden alanı yoksa (A7 ``recommend`` için kanıt boş
            olamaz; sessiz varsayım YOKTUR).
    """
    metrics_path = source_run_dir / "metrics.json"
    if not source_run_dir.is_dir():
        raise FileNotFoundError(
            f"kaynak nesil paketi bulunamadı: {source_run_dir} "
            "(önce 'python -m orchestrator.cli run-gen0' koşun)"
        )
    if not metrics_path.is_file():
        raise FileNotFoundError(f"kaynak pakette metrics.json yok: {metrics_path}")
    payload: Any = json.loads(metrics_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"metrics.json JSON kökü nesne (dict) olmalı: {metrics_path}")
    if "rca" not in payload and "root_causes" not in payload:
        raise ValueError(
            f"metrics.json'da kök neden alanı yok ('rca'): {metrics_path} "
            "(A7 recommend kanıtsız aksiyon üretmez; varsayım YOKTUR)"
        )
    return payload


def _source_generation(source_run_dir: Path, metrics: dict[str, Any]) -> int:
    """Kaynak paketin nesil numarasını dizin adından (``gen_NNN``) çözer.

    Args:
        source_run_dir: Kaynak paket dizini.
        metrics: Yedek kaynak (``metrics.json`` → ``generation`` alanı).

    Returns:
        Nesil numarası (0 ve üstü).

    Raises:
        ValueError: Ne dizin adı desene uyduğunda ne de ``metrics.json``
            sayısal bir ``generation`` alanı taşıdığında.
    """
    match = _SOURCE_DIR_PATTERN.fullmatch(source_run_dir.name)
    if match:
        return int(match.group(1))
    value = metrics.get("generation")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return int(value)
    raise ValueError(
        f"kaynak paketin nesil numarası çözümlenemedi: {source_run_dir.name!r} "
        "(dizin adı gen_NNN deseni değil ve metrics.json'da generation alanı yok)"
    )


def _profile_trace(profile: Sequence[MissionPhase]) -> dict[str, Any]:
    """Evrilmiş görev profilinin iz sözlüğünü üretir (``profile.json`` içeriği).

    Faz detayları ``MissionPhase.to_dict`` ile birebir serileştirilir; donmuş
    ``scenario.schema.json`` faz-detay alanı taşımadığından (``PROFILE_
    CONTRACT_NOTE``) bu dosya evrilmiş profelin kanıt ve zincir taşıyıcısıdır:
    A4/A6 tüketicileri ve bir sonraki evrim turunun tabanı buradan okur.

    Args:
        profile: Görev profili demeti (``apply_profile_actions`` çıktısı).

    Returns:
        ``source``/``total_s``/``phases`` anahtarlı sözlük.
    """
    return {
        "source": (
            "apply_profile_actions (A3) — evrilmiş görev profili; "
            "run_generation profile.json izi"
        ),
        "total_s": mission_total_s(tuple(profile)),
        "phases": [phase.to_dict() for phase in profile],
    }


def _load_source_profile(source_run_dir: Path) -> tuple[MissionPhase, ...] | None:
    """Kaynak run dizinindeki ``profile.json`` izini okur (profil zinciri).

    Zincir kuralı: kaynak paketin run dizininde iz varsa EVRİLMİŞ profil
    taban alınır (nesiller arası birikim); iz YOKSA ``None`` döner ve A3
    ``FULL_MISSION`` tabanıyla çalışır (Gen-0 taban çizgisi; varsayım yok).
    Var olan izin bozuk olması sessizce tabana düşürülMEZ: ``ValueError``
    fırlatılır — evrim birikimini kaybetmek sessizce olur olmaz.

    Args:
        source_run_dir: Kaynak nesil paketi (``.../genN_run/gen_NNN``).

    Returns:
        Kaynak profili demeti ya da iz yoksa ``None``.

    Raises:
        TypeError: İz JSON kökü nesne değilse.
        ValueError: İçerik bozuksa (kanonik 6 faz taşımıyor) — A3 doğrulaması.
    """
    trace_path = source_run_dir.parent / PROFILE_TRACE_FILENAME
    if not trace_path.is_file():
        return None
    payload = _load_json_object(trace_path)
    phases = payload.get("phases")
    if not isinstance(phases, list):
        raise TypeError(f"profile izi 'phases' listesi taşımalı: {trace_path}")
    return _profile_from_dicts(phases, trace_path)


def _load_source_aircraft_def(
    source_run_dir: Path,
) -> tuple[AircraftDefinition, dict[str, Any]]:
    """Kaynak run dizinindeki ``aircraft_def.json`` izini okur (gövde birikimi).

    W5 zincir kuralı (``profile.json`` deseniyle aynı): kaynak paketin run
    dizininde iz varsa EVRİLMİŞ tanım taban alınır — ``evolve_generation``
    aksiyonları ``AircraftDefinition.example()`` üzerine değil, önceki neslin
    gerçek tanımı üzerine uygular (açıklık/alan/süpürme/kuyruk hacmi nesiller
    boyunca birikir). İz YOKSA (eski paketler — geriye uyum) ``example()``
    tabanı döner ve bu ``bilgi`` sözlüğünde açıkça raporlanır. Var olan iz
    bozuksa sessizce tabana düşülmez: ``ValueError`` fırlatılır.

    Returns:
        ``(tanım, bilgi)``; ``bilgi`` = ``{"source": ..., "path": ...}``.
    """
    path = source_run_dir.parent / AIRCRAFT_DEF_FILENAME
    if not path.is_file():
        return default_aircraft_definition(), {
            "source": (
                "default: default_aircraft_definition() (W12 D1 KAPI 1 fallback: "
                "example() + geçici engine.count=1; kaynak run dizininde "
                "aircraft_def.json yok — geriye uyum)"
            ),
            "path": "",
        }
    payload = _load_json_object(path)
    try:
        definition = AircraftDefinition.from_dict(payload)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"kaynak aircraft_def izi okunamadı ({path}): {exc}"
        ) from exc
    return definition, {
        "source": "previous_generation: kaynak run dizini aircraft_def.json",
        "path": str(path),
    }


def _load_source_autopilot_def(
    source_run_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Kaynak run dizinindeki ``autopilot_def.json`` izini okur (kazanç birikimi).

    İz varsa kazançlar/yapı blokları önceki nesilden devralınır; yoksa
    ``DEFAULT_AUTOPILOT_DEF`` tabanı (geriye uyum) döner. Bozuk iz sessizce
    yutulmaz: ``gains`` sözlüğü yoksa ``ValueError`` fırlatılır.
    """
    path = source_run_dir.parent / AUTOPILOT_DEF_FILENAME
    if not path.is_file():
        return copy.deepcopy(dict(DEFAULT_AUTOPILOT_DEF)), {
            "source": "default: DEFAULT_AUTOPILOT_DEF (kaynak run dizininde autopilot_def.json yok — geriye uyum)",
            "path": "",
        }
    payload = _load_json_object(path)
    if not isinstance(payload.get("gains"), dict):
        raise TypeError(
            f"kaynak autopilot_def izi 'gains' sözlüğü taşımalı: {path}"
        )
    return copy.deepcopy(payload), {
        "source": "previous_generation: kaynak run dizini autopilot_def.json",
        "path": str(path),
    }


def _profile_from_dicts(
    phase_dicts: list[Any], origin: Path
) -> tuple[MissionPhase, ...]:
    """İz sözlüklerini ``MissionPhase`` demetine çevirip A3 doğrulamasına verir.

    Args:
        phase_dicts: ``MissionPhase.to_dict`` biçiminde sözlük listesi.
        origin: Hata mesajlarında gösterilecek iz dosyası.

    Returns:
        Doğrulanmış profil demeti (kanonik 6 faz; ``gen_mission_scenarios``
        ve ``apply_profile_actions``'ın kabul ettiği biçim).

    Raises:
        (KeyError/TypeError/ValueError): Alan eksik/tip yanlış/kanonik sıra
            bozuk — mesaj iz dosyasını gösterir.
    """
    try:
        return tuple(
            MissionPhase(
                name=str(item["name"]),
                duration_s=float(item["duration_s"]),
                altitude_ft=float(item["altitude_ft"]),
                speed_kt=float(item["speed_kt"]),
                evaluation_gate=str(item["evaluation_gate"]),
                wind_envelope_kt=float(item["wind_envelope_kt"]),
                effective_wind_kt=float(item.get("effective_wind_kt", 0.0)),
            )
            for item in phase_dicts
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"profile izi okunamadı: {origin} ({exc})") from exc


def _profile_changes(
    base_profile: tuple[MissionPhase, ...] | None,
    result: ProfileActionResult,
) -> dict[str, Any]:
    """Profil bacağının değişim özetini üretir ("hangi faz ne kadar").

    Args:
        base_profile: Uygulama tabanı (``None`` = ``FULL_MISSION``).
        result: A3 ``apply_profile_actions`` sonucu.

    Returns:
        ``base`` (taban kaynağı), ``changed_phases`` (faz/hedef/önce/sonra/
        adım/kırpım kayıtları), ``applied_actions`` ve ``skipped_actions``
        anahtarlı sözlük.
    """
    return {
        "base": "FULL_MISSION" if base_profile is None else "kaynak profilden devralındı",
        "changed_phases": [
            {
                "phase": item.phase_name,
                "target_param": item.target_param,
                "before_kt": item.before_kt,
                "after_kt": item.after_kt,
                "step_kt": item.signed_step_kt,
                "bound": item.bound,
            }
            for item in result.applied
        ],
        "applied_actions": len(result.applied),
        "skipped_actions": len(result.skipped),
    }


def _profile_changes_line(changes: dict[str, Any]) -> str:
    """Profil değişim özetini olay günlüğü için tek satıra indirger."""
    entries = changes.get("changed_phases") or []
    if not entries:
        return "-"
    return "; ".join(
        f"{item['phase']} {item['before_kt']:.4g}→{item['after_kt']:.4g} kt"
        for item in entries
    )


def _clamp_rows(records: Sequence[Any]) -> list[dict[str, Any]]:
    """``ClampedField`` kayıtlarını JSON-dönüştürülebilir satırlara çevirir."""
    return [
        {
            "field_path": str(item.field_path),
            "requested": float(item.requested),
            "applied": float(item.applied),
            "bound": str(item.bound),
        }
        for item in records
    ]


def _change_rows(changes: Sequence[Any]) -> list[dict[str, Any]]:
    """``FieldChange`` kayıtlarını JSON-dönüştürülebilir satırlara çevirir."""
    return [
        {
            "field_path": str(item.field_path),
            "before": float(item.before),
            "after": float(item.after),
            "delta": float(item.delta),
        }
        for item in changes
    ]


def _has_wing_target(actions: Sequence[EvolutionAction]) -> bool:
    """Aksiyon listesinde gradyan tetikleyen kanat hedefi var mı?

    W9-B2: tetikleyici küme ``GRADIENT_WING_TARGETS`` — ``wing.area`` VE
    ``wing.structural_margin``. Yapısal marj aksiyonu ``apply_actions``'ta
    skip görünse bile gradyan bacağı (``optimize_wing(impose_structural=True)``
    → ``apply_optimized``) burada canlanır.
    """
    return any(action.target_param in GRADIENT_WING_TARGETS for action in actions)


def _wing_gradient_leg(
    source_definition: AircraftDefinition,
    events_path: Path,
    source_generation: int,
    target_generation: int,
    *,
    impose_structural: bool = GRADIENT_IMPOSE_STRUCTURAL,
) -> tuple[dict[str, Any], ApplyOptimizedResult | None]:
    """Gradyan kanat bacağını koşar: ``optimize_wing`` → ``apply_optimized``.

    A2 çekirdeği (``airframe.optimizer``) import edilir, DEĞİŞTİRİLMEZ
    (plan.md §14.2); iterasyon bütçesi ``GRADIENT_BUDGET_ITERS``. Optimizer
    patlarsa (casadi/ipopt sorunları) Türkçe ``gen_gradient_fallback`` olayı
    yazılır ve ``(düşüş bloğu, None)`` döndürülür — çağıran küçük-adım
    ``apply_actions`` sonucuyla sürer (gerileme yok). Aerosandbox/casadi
    kurulu değilse (``ImportError``, ``[sim]`` extra'sı yok) ortam durumu
    Crash değildir: olay satırı yazılmaz, düşüş yalnız blokta raporlanır
    (bağımlılıksız CI ortamları bugünkü tek olay düzenini korur).

    Args:
        source_definition: Optimizer başlangıcı (küçük-adım sonrası tanım;
            ``optimize_wing`` girdiyi değiştirmez).
        events_path: Olay günlüğü (``gen_events.jsonl``).
        source_generation: Kaynak nesil numarası (olay kaydı için).
        target_generation: Hedef nesil numarası (olay kaydı için).
        impose_structural: Yapısal/max-G ceza modu (W9-B2: ``wing.structural_margin``
            hedefinde açıkça ``True``; varsayılan ``GRADIENT_IMPOSE_STRUCTURAL``).

    Returns:
        ``(gradient_optimizer bloğu, apply_optimized sonucu)``; sonuç
        ``None`` = düşüş modu (blok ``ran: False`` taşır).
    """
    t0 = time.perf_counter()
    try:
        result = optimize_wing(
            source_definition,
            budget_iters=GRADIENT_BUDGET_ITERS,
            impose_structural=impose_structural,
        )
        applied = apply_optimized(result, source_definition)
    except Exception as exc:  # noqa: BLE001 — her hata türünde güvenli eski yola düşüş
        wall_failed = round(time.perf_counter() - t0, 3)
        if not isinstance(exc, ImportError):  # bağımlılık yokluğu ortam durumu, crash değil
            try:
                append_event(
                    events_path,
                    GRADIENT_FALLBACK_EVENT,
                    {
                        "source_generation": f"{source_generation:03d}",
                        "target_generation": f"{target_generation:03d}",
                        "budget_iters": str(GRADIENT_BUDGET_ITERS),
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                        "fallback": (
                            "apply_actions küçük-adım kanat yoluna düşüldü (gerileme yok)"
                        ),
                    },
                )
            except OSError:
                pass  # olay günlüğü yazılamazsa düşüş yine de blokla raporlanır
        return (
            {
                "enabled": True,
                "ran": False,
                "budget_iters": GRADIENT_BUDGET_ITERS,
                "impose_structural": bool(impose_structural),
                "wall_time_s": wall_failed,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "fallback": "apply_actions küçük-adım kanat yolu (gerileme yok)",
            },
            None,
        )

    wall = round(time.perf_counter() - t0, 3)
    deltas: dict[str, dict[str, float]] = {}
    for change in applied.changes:
        deltas[str(change.field_path).removeprefix("geometry.")] = {
            "before": float(change.before),
            "after": float(change.after),
            "delta": float(change.delta),
        }
    return (
        {
            "enabled": True,
            "ran": True,
            "budget_iters": GRADIENT_BUDGET_ITERS,
            "impose_structural": bool(impose_structural),
            "iterations": int(result.iterations),
            "exit_reason": str(result.exit_reason),
            "improvement_pct": float(result.improvement_pct),
            "initial_objective": float(result.initial_objective),
            "best_objective": float(result.best_objective),
            "wall_time_s": wall,
            "analyze_calls": int(result.analyze_calls),
            "objective_spec": str(result.objective_spec),
            "method": str(result.method),
            "changes": _change_rows(applied.changes),
            "clamped": _clamp_rows(applied.clamped),
            "start_clamped": _clamp_rows(result.start_clamped),
            "wingspan_m": deltas.get("wingspan_m"),
            "wing_area_m2": deltas.get("wing_area_m2"),
            "within_box": bool(applied.within_box),
            "note": _GRADIENT_NOTE,
        },
        applied,
    )


def gradient_line(block: dict[str, Any] | None) -> str:
    """``gradient_optimizer`` bloğunu tek satırlık Türkçe özete indirger.

    Olay günlüğü (``gen_evolved.gradient``), CLI özeti ve çok-nesilli zincir
    raporu aynı kaynağı kullanır; ``None``/boş blok ``-`` döner (bacak o
    turda devrede değildi) ve düşüş modunda eski yola dönüş gerekçesiyle
    birlikte raporlanır.
    """
    if not isinstance(block, dict) or not block:
        return "-"

    def _move(delta: dict[str, Any] | None, unit: str) -> str:
        if not isinstance(delta, dict):
            return "değişim yok"
        return (
            f"{float(delta.get('before', 0.0)):.4g}→"
            f"{float(delta.get('after', 0.0)):.4g} {unit}"
        )

    if not block.get("ran", False):
        return (
            f"optimize_wing patladı → küçük-adım yolu "
            f"({block.get('error_type', '?')}: {block.get('error', '?')})"
        )
    return (
        f"optimize_wing iter={block.get('iterations', '?')}, "
        f"J %{float(block.get('improvement_pct', 0.0)):.1f} iyileşme, "
        f"{float(block.get('wall_time_s', 0.0)):.2f} sn; "
        f"açıklık {_move(block.get('wingspan_m'), 'm')}, "
        f"alan {_move(block.get('wing_area_m2'), 'm²')}"
    )


def _patch_wing_fate(
    fates: list[dict[str, Any]],
    applied: ApplyOptimizedResult,
    block: dict[str, Any],
) -> None:
    """Gradyan bacağı devredeyken kanat hedeflerinin kader kaydını gerçek sonuçla günceller.

    W9-B2: ``wing.area`` ve ``wing.structural_margin`` (``GRADIENT_WING_TARGETS``)
    için ``apply_actions`` kaydındaki küçük-adım / skip durumu yerine gradyan
    bacağının gerçek sonucu yazılır: ``fate = "applied_gradient"``, ``detail``
    ``optimize_wing`` iterasyon/iyileşme/süre + alan geçişleri. ``wing.structural_margin``
    ``apply_actions``'ta skip görünse bile gerçekte gradyanla uygulanmıştır —
    özet sayaçları (``actions_applied`` / ``actions_skipped``) bu kaydı
    "uygulandı" sayar, atlandı saymaz (yanıltıcı skipped sayısı oluşmaz).
    """
    changes = {str(item.field_path): item for item in applied.changes}
    if changes:
        moves = "; ".join(
            f"{path} {item.before:.4g}→{item.after:.4g}" for path, item in sorted(changes.items())
        )
        detail = (
            f"gradyan optimize_wing (iter={block.get('iterations', '?')}, "
            f"J %{float(block.get('improvement_pct', 0.0)):.1f}, "
            f"{float(block.get('wall_time_s', 0.0)):.2f} sn): {moves}"
        )
    else:
        detail = "gradyan optimize_wing: değişim yok (başlangıç zaten optimum)"
    for record in fates:
        if record.get("target_param") not in GRADIENT_WING_TARGETS:
            continue
        record["fate"] = "applied_gradient"
        record["owner"] = "a2-airframe"
        record["detail"] = detail


def _weights_line(weights: dict[str, float]) -> str:
    """Etkin ağırlık sözlüğünü olay günlüğü için tek satıra indirger."""
    if not weights:
        return "-"
    return "; ".join(
        f"{target}={weight:.3g}" for target, weight in sorted(weights.items())
    )


def _apply_strategy(
    actions: list[EvolutionAction],
    strategy_input: StrategyInput,
) -> tuple[list[EvolutionAction], dict[str, Any]]:
    """A7 uyarlanabilir stratejisini ``recommend`` çıktısına uygular (boost'u çağıran yazar).

    ``recommend`` her tur aynı statik tablo ağırlıklarını üretir; durgunluk
    yanıtı (adım boost merdiveni + iniş eğimi) çağıran katmanda devreye
    girer: ``adapt_actions`` ağırlıkları nesil durumuna göre override eder ve
    dönen aksiyonlar O turun apply bacaklarına (A2/A5/A3) geçer. Bloktaki
    ``action_weights`` zincir hafızasıdır: çok-nesilli sürücü bunu bir
    sonraki turun ``StrategyInput.current_action_weights``'ine taşır
    (durgunlukta boost temeli; iyileşmede tabloya geri adım).

    Args:
        actions: ``recommend`` çıktısı (statik tablo ağırlıkları).
        strategy_input: A7 ``StrategyInput`` (defter/plateau/hafıza girdisi).

    Returns:
        ``(uyarlanmış aksiyon listesi, strategy bloğu)``; blok olay günlüğü,
        özet ve fark akışına taşınmak üzere hazırdır.
    """
    adapted: AdaptiveActions = adapt_actions(actions, strategy_input)
    base_weights = {action.target_param: float(action.weight) for action in actions}
    rescaled = sum(
        1
        for action in adapted.actions
        if float(action.weight) != base_weights.get(action.target_param, action.weight)
    )
    block: dict[str, Any] = {
        "applied": True,
        "boost_factor": float(adapted.boost_factor),
        "step_scale": float(adapted.step_scale),
        "stagnant_rounds": int(adapted.stagnant_rounds),
        "plateau_state": str(strategy_input.plateau_state),
        "landing_dominant": bool(adapted.landing_dominant),
        "rescale_factor": float(adapted.rescale_factor),
        "rescaled_actions": int(rescaled),
        "diversity_flips": [str(target) for target in adapted.diversity_flips],
        "action_weights": {
            str(action.target_param): float(action.weight) for action in adapted.actions
        },
        "notes": [str(note) for note in adapted.notes],
    }
    return list(adapted.actions), block


def _morph_leg(
    definition: AircraftDefinition,
    round_index: int = 0,
) -> tuple[AircraftDefinition, dict[str, Any]]:
    """W5 morf gen aktarımı: ``airframe.morphology.morph_step`` (tembel; W9-B2).

    ``morph_step`` B5 tarafından eklenir
    (``morph_step(definition, *, budget=10, proposal="auto")
    -> (AircraftDefinition, dict)``; deterministik, ``definition.morph_genes``
    alanını günceller, rapor ``before/after/delta/wall_s/yontem/proposal``
    taşır). Modül/fonksiyon henüz yoksa tur çökmez: tanım değişmeden
    ``{"ran": False, "reason": "morph_step yok"}`` döner (dürüst rapor).
    Fonksiyon hata verirse yine güvenli: tanım korunur, hata raporlanır.

    W9 morf öneri döngüsü: ``round_index`` (durgun tur) →
    ``morph_proposal_for_round`` → ``proposal`` (planform/planform/auto).
    W10: ``evolve_generation(morph_round=...)`` bu ``round_index``'i açıkça
    verebilir (varsayılan ``target_generation−1``); adaylar iki yönlüdür.
    W11: tanım v2 (``topology`` bloklu) ise ``morph_proposal_for_round_v2``
    döngüsü kullanılır (planform/airfoil/topology/auto); ``topology`` önerisi
    ``families.next_family`` ile aile değiştirir (``report["family_switch"]``).
    Legacy tanımlarda döngü ve davranış birebir aynıdır. Eski imzalı
    (``proposal`` kabul etmeyen) ``morph_step`` varsa varsayılan çağrıya
    düşülür (geriye uyum).
    """
    proposal = "auto"
    proposal_fn: Any = None
    is_v2 = _definition_is_v2(definition)
    try:
        from airframe.morphology import morph_proposal_for_round, morph_step
    except ImportError:
        try:
            from airframe.morphology import morph_step
        except ImportError:
            return definition, {"ran": False, "reason": "morph_step yok"}
    if not callable(morph_step):
        return definition, {"ran": False, "reason": "morph_step yok"}
    if is_v2:
        try:
            from airframe.morphology import morph_proposal_for_round_v2
        except ImportError:
            morph_proposal_for_round_v2 = None
        proposal_fn = morph_proposal_for_round_v2 or morph_proposal_for_round
    else:
        proposal_fn = morph_proposal_for_round
    if callable(proposal_fn):
        try:
            proposal = str(proposal_fn(int(round_index)))
        except (TypeError, ValueError):
            proposal = "auto"
    t0 = time.perf_counter()
    try:
        try:
            evolved, report = morph_step(definition, proposal=proposal)
        except TypeError as exc:
            if "proposal" not in str(exc):
                raise
            proposal = "auto"
            evolved, report = morph_step(definition)
    except Exception as exc:  # noqa: BLE001 — morf hatası turu düşürmez, raporlanır
        return definition, {
            "ran": False,
            "reason": f"morph_step hata: {type(exc).__name__}: {exc}",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "wall_time_s": round(time.perf_counter() - t0, 3),
        }
    if not isinstance(evolved, AircraftDefinition):
        return definition, {
            "ran": False,
            "reason": (
                "morph_step dönüşü AircraftDefinition değil: "
                f"{type(evolved).__name__}"
            ),
        }
    payload: dict[str, Any] = dict(report) if isinstance(report, dict) else {
        "report": report
    }
    payload.setdefault("ran", True)
    payload.setdefault("proposal", proposal)
    return evolved, payload


def _action_fates(
    actions: list[EvolutionAction],
    air: ApplyResult,
    ap: GainApplyResult,
    profile: ProfileActionResult | None = None,
) -> list[dict[str, Any]]:
    """Aksiyon başına kader kaydı üretir: uygulandı/kırpıldı/atlandı + gerekçe.

    Üç uygulayıcının (A2 gövde, A5 otopilot, A3 görev profili) kayıtları
    ``target_param`` üzerinden birleştirilir; aksiyon listesi çağıran
    (``evolve_generation``) tarafından sahipliklerine göre AYRIŞTIRILDIĞI
    için kayıtlar çakışmaz: her hedef yalnız sahibinin kaydını taşır.
    Hiçbir yerde uygulanmayan aksiyon ``fate="skipped"`` olur ve gerekçesi
    Türkçe taşınır (sessiz kayıp yok). Sıralama A7 ``recommend`` sırasını
    izler.

    Args:
        actions: A7 aksiyon listesi (sıra korunur).
        air: A2 ``apply_actions`` sonucu (mission_profile dışı hedefler).
        ap: A5 ``apply_gain_actions`` sonucu (mission_profile dışı hedefler).
        profile: A3 ``apply_profile_actions`` sonucu (mission_profile
            hedefler); ``None`` = profil bacağı yok (eski davranış).

    Returns:
        Sözlük listesi: ``target_param``, ``action_type``, ``direction``,
        ``weight``, ``fate`` (``applied``/``clamped``/``skipped``), ``owner``
        ve ``detail`` (değer geçişi ya da skip gerekçesi).
    """
    records: dict[str, dict[str, Any]] = {}

    def _put(target: str, update: dict[str, Any]) -> None:
        record = records.setdefault(target, {})
        incoming, current = update["fate"], record.get("fate")
        if current in {"applied", "clamped"} and incoming == "skipped":
            return  # uygulanan aksiyonun üstüne sahiplik dışı skip yazılmaz
        if current == "skipped" and incoming == "skipped":
            return  # ilk gerekçe kazanır
        record.update(update)

    if profile is not None:
        for item in profile.applied:
            clamp_note = "" if item.bound is None else f" ({item.bound} banda kırpıldı)"
            _put(
                item.target_param,
                {
                    "fate": "applied",
                    "owner": "a3-mission",
                    "detail": (
                        f"profile.{item.phase_name}: {item.before_kt:.4g} → "
                        f"{item.after_kt:.4g} kt (adım {item.signed_step_kt:+.4g})"
                        f"{clamp_note}"
                    ),
                },
            )
        for item in profile.skipped:
            _put(
                item.target_param,
                {"fate": "skipped", "owner": "-", "detail": item.reason},
            )
    for item in (*air.applied, *air.clamped):
        if getattr(item, "bound", None):  # ClampedAction: kutu sınırına kırpıldı
            detail = (
                f"{item.field_path}: {item.before:.4g} istenen {item.requested:.4g} "
                f"→ kırpıldı {item.applied:.4g} ({item.bound} sınırı)"
            )
            fate = "clamped"
        else:
            detail = f"{item.field_path}: {item.before:.4g} → {item.after:.4g}"
            fate = "applied"
        _put(item.target_param, {"fate": fate, "owner": "a2-airframe", "detail": detail})
    for item in ap.applied_gains:
        materialized = " (varsayılandan malzendi)" if item.from_default else ""
        _put(
            item.target_param,
            {
                "fate": "applied",
                "owner": "a5-autopilot",
                "detail": (
                    f"gains.{item.gain_key}: {item.before:.4g} → {item.after:.4g}"
                    f"{materialized}"
                ),
            },
        )
    for item in ap.applied_blocks:
        _put(
            item.target_param,
            {
                "fate": "applied",
                "owner": "a5-autopilot",
                "detail": f"structure.blocks += {item.block}",
            },
        )
    for item in (*air.skipped, *ap.skipped):
        _put(item.target_param, {"fate": "skipped", "owner": "-", "detail": item.reason})

    ordered: list[dict[str, Any]] = []
    for action in actions:
        record = records.get(
            action.target_param, {"fate": "skipped", "owner": "-", "detail": "kayıt yok"}
        )
        ordered.append(
            {
                "target_param": action.target_param,
                "action_type": str(action.action_type),
                "direction": str(action.direction),
                "weight": float(action.weight),
                **record,
            }
        )
    return ordered


def _fates_line(records: list[dict[str, Any]]) -> str:
    """Kader kayıtlarını olay günlüğü için tek satır özete indirger."""
    return "; ".join(f"{record['target_param']}:{record['fate']}" for record in records)


def _metrics_brief(generation: int, package_dir: Path, metrics: dict[str, Any]) -> dict[str, Any]:
    """Fark özeti için bir neslin kırpılmış metrik görünümünü üretir.

    Args:
        generation: Nesil numarası.
        package_dir: Paket dizini (iz için).
        metrics: ``metrics.json`` içeriği (eksik alanlar 0.0 dolgulanır).

    Returns:
        ``full_success_rate``/``partial_success_rate``/``crash_rate``/
        ``max_g_p99``/``tailstrike_rate``/``rca`` anahtarlı kısa sözlük.
    """
    rca = metrics.get("rca") or {}
    return {
        "generation": generation,
        "package_dir": str(package_dir),
        "full_success_rate": float(metrics.get("full_success_rate", 0.0)),
        "partial_success_rate": float(metrics.get("partial_success_rate", 0.0)),
        "crash_rate": float(metrics.get("crash_rate", 0.0)),
        "max_g_p99": float(metrics.get("max_g_p99", 0.0)),
        "tailstrike_rate": float(metrics.get("tailstrike_rate", 0.0)),
        "rca": {
            "physical": [str(item) for item in rca.get("physical", [])],
            "control": [str(item) for item in rca.get("control", [])],
        },
    }


def _peak_max_g(summaries_path: Path) -> float | None:
    """``flight_summaries.json``'daki en yüksek ``max_g``'yi döndürür.

    Args:
        summaries_path: Kaynak neslin uçuş özeti dosyası.

    Returns:
        En yüksek ``max_g``; dosya okunamıyorsa veya kayıt yoksa ``None``
        (varsayım yok — ölçülemeyen değer raporlanamaz).
    """
    try:
        payload: Any = json.loads(summaries_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, list):
        return None
    peaks = [
        float(item["max_g"])
        for item in payload
        if isinstance(item, dict) and "max_g" in item
    ]
    return max(peaks) if peaks else None


def _ledger_text(
    source_root: Path,
    target_root: Path,
    rows: list[GenerationRow],
    verdict: PlateauVerdict,
) -> str:
    """Evrim turunun defter + plateau özet metnini kurar.

    Args:
        source_root: Kaynak nesillerin run kökü (``artifacts/gen0_run``).
        target_root: Yeni neslin run kökü (``artifacts/gen1_run``).
        rows: İki kökten birleştirilmiş ``build_ledger`` satırları.
        verdict: ``plateau_check`` kararı.

    Returns:
        ``evolution_ledger.txt`` içeriği (A8 tablo üslubu, Türkçe).
    """
    lines = [
        "== A8 Nesil Defteri — otomatik evrim turu ==",
        f"Kökler: {source_root} + {target_root}",
        ledger_table(rows),
        "",
        "== Plateau Kararı ==",
        f"Durum   : {verdict.status}",
    ]
    if verdict.improvement_pct is not None:
        lines.append(f"İyileşme: {verdict.improvement_pct:.4f} pp")
    if verdict.evaluated:
        lines.append(
            "Nesiller: " + ", ".join(f"gen_{gen:03d}" for gen in verdict.evaluated)
        )
    lines.append(f"Not     : {verdict.note}")
    return "\n".join(lines) + "\n"


def evolution_preview(source_run_dir: str | Path) -> dict[str, Any]:
    """Evrim turunu koşmadan önizler: kaynak kanıtı + A7 aksiyon özeti.

    ``run-gen0 --evolve --dry-run``'ın veri kaynağıdır: kaynak
    ``metrics.json`` okunur, A7 ``recommend`` koşulur ve aksiyonlar
    ``explain`` ile Türkçeleştirilir; mission_profile hedefleri (A3
    ``apply_profile_actions`` bacağı) ayrıca sayılır ve hedefleri listelenir.
    Hiçbir dosya yazmaz, olay kaydetmez.

    Args:
        source_run_dir: Kaynak nesil paketi (``.../gen0_run/gen_000``).

    Returns:
        Önizleme sözlüğü: ``source_run_dir``, ``source_generation``,
        ``target_generation``, ``root_causes``, ``actions_total``,
        ``profile_actions_total``, ``profile_targets``, ``gradient_planned``
        (``use_gradient=True`` iken ``optimize_wing`` bacağı devreye girecek
        mi — ``wing.area`` ya da ``wing.structural_margin`` hedefi var mı) ve
        ``actions_text``
        (Türkçe aksiyon özeti).

    Raises:
        FileNotFoundError: Kaynak paket/metrics.json yoksa.
        ValueError: Kanıt kök neden alanı yoksa veya etiket bilinmiyorsa.
    """
    source = Path(source_run_dir)
    evidence = _load_source_metrics(source)
    generation = _source_generation(source, evidence)
    rca = evidence.get("rca") or {}
    actions = recommend(evidence)
    profile_actions = [
        action for action in actions if action.action_type == ActionType.MISSION_PROFILE
    ]
    wing_planned = _has_wing_target(actions)
    return {
        "source_run_dir": str(source),
        "source_generation": generation,
        "target_generation": generation + 1,
        "root_causes": {
            "physical": [str(item) for item in rca.get("physical", [])],
            "control": [str(item) for item in rca.get("control", [])],
        },
        "actions_total": len(actions),
        "profile_actions_total": len(profile_actions),
        "profile_targets": sorted({item.target_param for item in profile_actions}),
        "gradient_planned": wing_planned,
        "actions_text": explain(actions),
    }


def evolve_generation(
    source_run_dir: str | Path,
    count: int = 3,
    seed: int = 43,
    use_twin: bool = True,
    out_root: Path | None = None,
    *,
    use_gradient: bool = True,
    strategy_input: StrategyInput | None = None,
    target_generation: int | None = None,
    use_morph: bool = True,
    exploration_round: int | None = None,
    morph_round: int | None = None,
    cruise_speedup: float = 1.0,
    screen: bool | None = None,
    workers: int | None = None,
) -> dict[str, Any]:
    """Kaynak neslin gerçek sonuçlarından bir sonraki nesli üretir (evrim turu).

    plan.md §5-§8 döngüsünün TAM bir turu, ilk kez otomatik::

        kaynak metrics.json (evidence) → A7 recommend → aksiyon listesi →
        [strategy_input verilmişse: A7 adapt_actions ile ağırlık override —
        boost merdiveni + iniş eğimi; strategy_applied olayı] →
        A2 apply_actions (sabit limit kutusu) + A5 apply_gain_actions +
        A3 apply_profile_actions (mission_profile bacağı; profil zinciri
        tabanı kaynak ``profile.json`` izinden devralınır) →
        [W5 birikim: gövde tabanı kaynak run dizinindeki ``aircraft_def.json``
        izinden, otopilot tabanı ``autopilot_def.json`` izinden devralınır;
        iz yoksa eski davranış birebir ``example()`` / ``DEFAULT_AUTOPILOT_DEF``] →
        [use_gradient ve kanat hedefi (wing.area / wing.structural_margin)
        varsa: A2 optimize_wing → apply_optimized — kanat hedefi artık
        gradyanla yön bulur; wing.structural_margin için impose_structural=True] →
        [use_morph: W5 morph_step varsa morf genleri (morph_genes) bir kez
        güncellenir; yoksa rapor {"ran": False, "reason": "morph_step yok"}] →
        evrilmiş tanım/otopilot/profille GERÇEK koşum (run_generation,
        twin real; aircraft_def Tier-1 runner'a geçirilir) → gen_N+1 paketi
        (SnapshotWriter) → gen_N↔gen_N+1 defter + fark özeti → ``gen_evolved``
        olayı

    W9-B2 adaptasyon: ``adapt_actions`` durgunluk boost merdivenini (×1..×4)
    ağırlık normalizasyonuna takmadan ``step_scale`` alanıyla taşır; apply
    bacakları (``apply_actions`` / ``apply_gain_actions`` /
    ``apply_profile_actions``) adım büyüklüğünü bu çarpanla ölçekler ve durgun
    tur ≥ 2'de deterministik yön çeşitlendirmesi adayı farklılaştırır.

    Dürüstlük ilkesi: hiçbir aksiyon uygulanamasa bile tur tamamlanır ve
    durum (apply/skip sayıları, gerekçeler) raporlanır — ilk turun amacı
    MEKANİZMANIN döndüğünün kanıtıdır; ölçüm değişimi bonustur. Kapsam notu
    (W9-B2 + B1): Tier-1 koşumuna evrilmiş ``aircraft_def`` (geometri + morf
    genleri) ``Tier1Runner.run(..., aircraft_def=...)`` ve şampiyon telemetri
    uçuşu ``run_flight(..., aircraft_def=...)`` ile geçirilir; B1 tanımdan
    türetilen JSBSim varyantını kullanır. Kazanç aksiyonları ``use_twin=True``
    modda gerçekten uçuşu değiştirir.
    Profil aksiyonu evrilmiş profili ``profile.json`` izine yazar ve havuz
    tabanına verir; donmuş ``scenario.schema.json`` faz detayı taşımadığı
    için senaryo kayıtları profil sürümünden bağımsızdır — fizik etkisi
    A4/A6 tüketicisinin sahipliğidir.
    Yeni nesil kendi senaryo havuzuyla (``count``/``seed``) koşar; kaynak
    havuzdan farklı tohum, oran kıyasını mutlak değil göstergesel kılar.

    Args:
        source_run_dir: Kaynak nesil paketi (``.../artifacts/gen0_run/gen_000``).
        count: Yeni nesilde koşulacak senaryo sayısı; en az 1.
        seed: Yeni senaryo havuzu tohumu.
        use_twin: ``True`` → PX4 ikiz komutları tüketilir (twin real mod).
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini. Yeni
            nesil ``<out_root>/artifacts/genN_run/`` altına yazılır.
        use_gradient: ``True`` (varsayılan) → kanat hedefi (``wing.area``)
            aksiyonlarda varsa A2 ``optimize_wing`` (``budget_iters=20``)
            koşulur ve ``apply_optimized`` sonucu tanıma yazar; açıklık/
            alan deltaları ``gradient_optimizer`` diff bloğuna taşınır.
            Optimizer patlarsa Türkçe ``gen_gradient_fallback`` olayı
            yazılır ve küçük-adım yola düşülür (gerileme yok).
            ``False`` → bugünkü davranış birebir (bayt-uyumluluk).
        strategy_input: A7 ``StrategyInput`` (``metrics.strategy``); çok-
            nesilli sürücü her turdan önce defter + plateau kararı + zincir
            hafızasıyla kurar. Verilirse ``recommend``'ın statik tablo
            ağırlıkları ``adapt_actions`` ile override edilir (durgunlukta
            adım boost merdiveni: ×2/×3/×4; iniş baskınlığında eğim) ve
            uyarlanmış aksiyonlar o turun apply bacaklarına geçer; blok
            ``strategy_applied`` olayına ve özetin ``strategy`` alanına
            taşınır. ``None`` (varsayılan) → tablo ağırlıkları aynen.
        target_generation: Hedef nesil numarası override'ı; ``None``
            (varsayılan) → kaynak + 1 (bayt-uyumluluk). Çok-nesilli
            sürücünün şampiyon kuralı HOLD'da sonraki turu ŞAMPİYON
            tanımından tekrar türetir (tekrar-sarma): kaynak gen_N iken tur
            numarası kaynak+1'den ileride olabilir; override bu numarayı
            taşır ki her deneme kendi ``gen_M`` paketini unique dizine yazsın
            (reddedilen adayın kanıtı üstüne yazılmaz, tohum zinciri
            ``base_seed + tur`` ile hizalı kalır).
        use_morph: ``True`` (varsayılan) → turda bir kez W5
            ``airframe.morphology.morph_step`` (tembel import) çağrılır;
            dönen tanım (``morph_genes`` güncel) kullanılır ve rapor
            ``morph_optimizer`` alanına (özet + diff) yazılır. Modül/fonksiyon
            yoksa çökmez: ``{"ran": False, "reason": "morph_step yok"}``.
            ``False`` → atlanır, ``{"ran": False, "reason": "use_morph=False"}``.
        morph_round: W10 — morf öneri döngüsü tur indeksi; verilmişse
            ``_morph_leg(evolved_aircraft, round_index=morph_round)`` çağrılır
            (``morph_proposal_for_round(morph_round)`` uygulanır). ``None``
            (varsayılan) → eski davranış ``target_generation−1``.
        cruise_speedup: W10 — SEYIR fazı sim-süre sıkıştırma çarpanı; kendi
            ``run_generation`` çağrısına aynen geçirilir (varsayılan 1.0 →
            eski davranış birebir).
        screen: W11 — ``run_generation`` screen kapısı ayarı (``None`` → v2
            tanımlarda etkin, ``True`` zorla aç, ``False`` kapat); aynen
            geçirilir. Aday screen'de ret alırsa ``screened_out`` özeti
            (uçuşsuz) döner; ledger/diff metrik hesabı yapılmaz.

    Returns:
        Evrim turu özeti: aksiyon sayıları (``actions_applied`` /
        ``actions_clamped`` / ``actions_skipped`` ve aksiyon başına ``fate``
        kayıtları; ``owner`` alanı ``a2-airframe``/``a5-autopilot``/
        ``a3-mission``), profil bacağı (``profile_applied``/
        ``profile_skipped``/``profile_changes``/``profile_trace_path``),
        iki neslin ``success_rate`` / ``max_g_p99`` değerleri ve deltaları,
        evrilmiş tanım/otopilot izleri, defter/fark dosya yolları ve
        plateau kararı. Gradyan bacağı devredeyse ek olarak
        ``gradient_optimizer`` (iter, iyileşme %, süre, deltalar, clamp
        raporu) ve ``gradient_wall_s``; strateji bacağı devredeyse
        ``strategy`` (boost_factor, stagnant_rounds, plateau_state,
        landing_dominant, rescale_factor, rescaled_actions, action_weights —
        zincir hafızası — ve Türkçe notlar) anahtarları taşınır.

    Raises:
        FileNotFoundError: Kaynak paket/metrics.json yoksa.
        ValueError: ``target_generation`` kaynağın nesil numarasından büyük
            değilse (evrim geriye/ileri-atlamasız ilerler).
        RuntimeError: Herhangi bir katman (kanıt/uygulama/koşum/özet) hata
            verirse; olay günlüğüne ``gen_evolve_failed`` yazılır, özgün
            hata ``from`` ile korunur.
    """
    source = Path(source_run_dir)
    root = Path.cwd() if out_root is None else Path(out_root)
    events_path = root / EVENTS_FILENAME
    t0 = time.perf_counter()
    try:
        evidence = _load_source_metrics(source)
        source_generation = _source_generation(source, evidence)
        target_generation = (
            source_generation + 1
            if target_generation is None
            else int(target_generation)
        )
        if target_generation <= source_generation:
            raise ValueError(
                f"hedef nesil kaynaktan büyük olmalı: hedef {target_generation}, "
                f"kaynak {source_generation} (evrim geriye dönmez)"
            )
        actions = recommend(evidence)
        # A7 uyarlanabilir strateji (boost'u çağıran uygular): recommend her
        # tur aynı statik tabloyu üretir; durgunluk yanıtı ağırlık override
        # ile çağıran katmandadır. Uyarlanmış aksiyonlar o turun apply
        # bacaklarına geçer; action_weights zincir hafızasına (sonraki turun
        # current_action_weights'i) sürücü tarafından taşınır.
        strategy_block: dict[str, Any] | None = None
        if strategy_input is not None:
            actions, strategy_block = _apply_strategy(actions, strategy_input)
            # W9-C2 keşif rotasyonu: durgunlukta (>= EXPLORATION_START_ROUND)
            # aynı 4 aksiyonun yön döngüsü periyoda giriyordu (birebir kopya
            # adaylar). Her durgun turda havuzdan sıradaki canlı hedef eklenir
            # (yaw/roll/heading/flare kazançları, wing.area, landing_gear.height);
            # ağırlık/yön ziyaretle değişir → aday tanımları tekrar etmez.
            explore_slot = (
                int(exploration_round)
                if exploration_round is not None
                else int(strategy_block["stagnant_rounds"]) - EXPLORATION_START_GENERATION
            )
            explore = exploration_actions(
                explore_slot,
                [action.target_param for action in actions],
            )
            if explore:
                actions = [*actions, *explore]
                for action in explore:
                    strategy_block["action_weights"][action.target_param] = float(
                        action.weight
                    )
                strategy_block["notes"].append(
                    "keşif rotasyonu: "
                    + ", ".join(
                        f"{action.target_param} ({action.direction}, "
                        f"w={action.weight:.2f})"
                        for action in explore
                    )
                )
            strategy_block["exploration"] = [
                {
                    "target_param": action.target_param,
                    "action_type": str(action.action_type),
                    "direction": str(action.direction),
                    "weight": float(action.weight),
                    "source_cause": action.source_cause,
                }
                for action in explore
            ]
            try:
                append_event(
                    events_path,
                    STRATEGY_APPLIED_EVENT,
                    {
                        "source_generation": f"{source_generation:03d}",
                        "target_generation": f"{target_generation:03d}",
                        "boost_factor": f"{strategy_block['boost_factor']:.1f}",
                        "step_scale": f"{strategy_block['step_scale']:.1f}",
                        "stagnant_rounds": str(strategy_block["stagnant_rounds"]),
                        "plateau_state": str(strategy_block["plateau_state"]),
                        "landing_dominant": str(strategy_block["landing_dominant"]),
                        "rescale_factor": f"{strategy_block['rescale_factor']:.4f}",
                        "rescaled_actions": str(strategy_block["rescaled_actions"]),
                        "diversity_flips": ",".join(strategy_block["diversity_flips"]) or "-",
                        "exploration": (
                            ",".join(action.target_param for action in explore) or "-"
                        ),
                        "weights": _weights_line(strategy_block["action_weights"]),
                        "notes": " | ".join(strategy_block["notes"]),
                    },
                )
            except OSError:
                pass  # olay günlüğü yazılamazsa tur kendi hata katmanıyla raporlanır
        # W9-B2: etkin adım çarpanı (boost merdiveni) apply bacaklarına geçer;
        # strateji bacağı yoksa 1.0 (geriye uyum — tablo ağırlıkları aynen).
        step_scale = (
            float(strategy_block["step_scale"]) if strategy_block is not None else 1.0
        )
        # Sahiplik ayrıştırması: mission_profile hedefleri A3'e, kalanlar
        # A2/A5'e gider — kayıtlar çakışmaz, sessiz kayıp oluşmaz.
        profile_actions = [
            action for action in actions if action.action_type == ActionType.MISSION_PROFILE
        ]
        other_actions = [
            action for action in actions if action.action_type != ActionType.MISSION_PROFILE
        ]
        source_profile = _load_source_profile(source)  # profil zinciri tabanı
        # W5 birikim: gövde ve otopilot tabanı kaynak run dizinindeki izlerden
        # (aircraft_def.json / autopilot_def.json) devralınır; iz yoksa eski
        # davranış birebir (example() / DEFAULT_AUTOPILOT_DEF — geriye uyum).
        base_aircraft, base_aircraft_info = _load_source_aircraft_def(source)
        base_autopilot, base_autopilot_info = _load_source_autopilot_def(source)
        evolution_base: dict[str, Any] = {
            "aircraft_def": base_aircraft_info,
            "autopilot_def": base_autopilot_info,
            "aircraft_id_before": base_aircraft.aircraft_id,
            "geometry_before": {
                name: getattr(base_aircraft.geometry, name)
                for name in (
                    "wingspan_m",
                    "wing_area_m2",
                    "sweep_deg",
                    "tail_volume_ratio",
                    "gear_height_m",
                    "cg_fraction",
                    "control_surface_scale",
                )
            },
        }

        air_result = apply_actions(
            base_aircraft,
            other_actions,
            limit_box=DEFAULT_LIMIT_BOX,
            step_scale=step_scale,
        )
        # Gradyan kanat bacağı: kanat hedefi (wing.area ya da wing.structural_margin
        # — GRADIENT_WING_TARGETS) varsa ve gradyan açıksa kanat yazımı kör ±%2
        # küçük adımı değil, A2 optimize_wing gradyanıyla yön bulur; sonuç
        # apply_optimized ile (kutu onayı + clamp raporu) tanıma yazılır ve
        # air_result.definition üzerine bindirilir. wing.structural_margin için
        # impose_structural=True açıktır (kütle geri-beslemesi + max-G cezası).
        # Optimizer patlarsa _wing_gradient_leg eski yola düşer (gerileme yok).
        gradient_block: dict[str, Any] | None = None
        gradient_wall_s: float | None = None
        wing_applied: ApplyOptimizedResult | None = None
        wing_targets = {
            action.target_param
            for action in other_actions
            if action.target_param in GRADIENT_WING_TARGETS
        }
        if use_gradient and wing_targets:
            impose_structural = (
                True
                if _STRUCTURAL_MARGIN_TARGET in wing_targets
                else GRADIENT_IMPOSE_STRUCTURAL
            )
            gradient_block, wing_applied = _wing_gradient_leg(
                air_result.definition,
                events_path,
                source_generation,
                target_generation,
                impose_structural=impose_structural,
            )
            gradient_wall_s = float(gradient_block["wall_time_s"])
            if wing_applied is not None:
                air_result = replace(air_result, definition=wing_applied.definition)
        evolved_aircraft = replace(
            air_result.definition,
            generation=target_generation,
            aircraft_id=EVOLVED_AIRCRAFT_ID_TEMPLATE.format(generation=target_generation),
        )
        # W5 morf gen aktarımı (B5 sözleşmesi): morph_step varsa tanımın
        # morph_genes alanı güncellenir; yoksa tanım değişmez ve rapor dürüst
        # "ran: False, reason: morph_step yok" taşır (çökme yok).
        if use_morph:
            # W9 morf öneri döngüsü nesil sayacına bağlıdır (deterministik):
            # gen_001 → planform, gen_002 → planform, gen_003 → auto, ...
            # W10: morph_round verilmişse açık tur indeksi kullanılır (morf
            # aday sayacı); None → eski davranış (target_generation−1).
            resolved_morph_round = (
                int(morph_round)
                if morph_round is not None
                else max(0, int(target_generation) - 1)
            )
            evolved_aircraft, morph_report = _morph_leg(
                evolved_aircraft, round_index=resolved_morph_round
            )
        else:
            morph_report = {"ran": False, "reason": "use_morph=False"}
        ap_result = apply_gain_actions(
            base_autopilot, other_actions, step_scale=step_scale
        )
        profile_result = apply_profile_actions(
            profile_actions, profile=source_profile, step_scale=step_scale
        )
        evolved_autopilot = dict(ap_result.definition)
        evolved_autopilot["name"] = EVOLVED_AUTOPILOT_NAME_TEMPLATE.format(
            generation=target_generation
        )
        evolved_autopilot["generation"] = target_generation
        fates = _action_fates(actions, air_result, ap_result, profile_result)
        if wing_applied is not None and gradient_block is not None:
            _patch_wing_fate(fates, wing_applied, gradient_block)
        # Gradyan bacağı çalıştıysa değişen geometri alanları (wing_area_m2,
        # wingspan_m ...) airframe_changed_fields'a girer — yalnız küçük-adım
        # kayıtları değil, gerçek gradyan sonucu da raporlanır.
        gradient_changed_fields = (
            {
                str(change.field_path)
                for change in wing_applied.changes
                if str(change.field_path)
            }
            if wing_applied is not None
            else set()
        )
        # Profil zinciri: devralınan ya da bu turda evrilen profil koşuma
        # verilir ve ``profile.json`` izine yazılır; ne devralma ne uygulama
        # varsa ``None`` — ``run_generation`` FULL_MISSION'a düşer (Gen-0
        # davranışı birebir; gereksiz iz dosyası yazılmaz).
        profile_for_run = (
            profile_result.profile
            if (source_profile is not None or profile_result.applied)
            else None
        )
    except Exception as exc:
        try:
            append_event(
                events_path,
                EVOLVE_FAILED_EVENT,
                {
                    "source": str(source),
                    "stage": "evidence_or_apply",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
            )
        except OSError:
            pass  # olay günlüğü yazılamazsa özgün hata kaybolmasın
        msg = f"{EVOLVE_ERROR_LABEL} başarısız ({type(exc).__name__}): {exc}"
        raise RuntimeError(msg) from exc

    core = run_generation(
        count=count,
        seed=seed,
        out_root=out_root,
        generation=target_generation,
        aircraft_def=evolved_aircraft.to_dict(),
        autopilot_def=evolved_autopilot,
        profile=profile_for_run,
        use_twin_commands=use_twin,
        plan_overrides={
            "aircraft_id": evolved_aircraft.aircraft_id,
            "autopilot": str(evolved_autopilot["name"]),
            "notes": (
                f"Gen {target_generation}: gen_{source_generation:03d} RCA "
                "aksiyonları uygulanmış tanım/otopilotla evrim turu koşumu."
            ),
        },
        complete_event=None,  # evrim turu kendi zengin olayını sonda yazar
        failed_event=EVOLVE_FAILED_EVENT,
        error_label=EVOLVE_ERROR_LABEL,
        cruise_speedup=cruise_speedup,
        screen=screen,
        workers=workers,
    )

    if core.get("screened_out"):
        # W11: screen kapısı adayı eledi (uçuş yok, snapshot/metrics yok) —
        # ledger/diff metrik okuması yapılmaz; karar multigen tarafında
        # uçuşsuz "held" (veto_reasons=["screen_reddi"]) olarak kaydedilir.
        screened_applied = sum(
            1 for r in fates if r["fate"] in {"applied", "clamped", "applied_gradient"}
        )
        screened_clamped = sum(1 for r in fates if r["fate"] == "clamped")
        screened_gradient = sum(1 for r in fates if r["fate"] == "applied_gradient")
        screened_skipped = sum(1 for r in fates if r["fate"] == "skipped")
        screened_changed = sorted(
            {
                str(getattr(item, "field_path", ""))
                for item in (*air_result.applied, *air_result.clamped)
                if getattr(item, "field_path", "")
            }
            | gradient_changed_fields
        )
        wall_total = round(time.perf_counter() - t0, 3)
        screened_summary: dict[str, Any] = dict(core)
        screened_summary.update(
            {
                "run_wall_s": core.get("wall_s", 0.0),
                "wall_s": wall_total,
                "mode": "evolve",
                "source_run_dir": str(source),
                "source_generation": source_generation,
                "target_generation": target_generation,
                "aircraft_id": evolved_aircraft.aircraft_id,
                "autopilot_name": str(evolved_autopilot["name"]),
                "actions_total": len(fates),
                "actions_applied": screened_applied,
                "actions_clamped": screened_clamped,
                "actions_gradient": screened_gradient,
                "actions_skipped": screened_skipped,
                "actions": fates,
                "airframe_changed_fields": screened_changed,
                "evolution_base": evolution_base,
                "morph_optimizer": morph_report,
                "screened_out": True,
                "screen_reasons": list(core.get("screen_reasons") or []),
                "screening_path": str(core.get("screening_path", "")),
            }
        )
        if gradient_block is not None:
            screened_summary["gradient_optimizer"] = gradient_block
            screened_summary["gradient_wall_s"] = gradient_wall_s
        if strategy_block is not None:
            screened_summary["strategy"] = strategy_block
        if isinstance(morph_report, dict) and morph_report.get("family_switch"):
            screened_summary["family_switch"] = morph_report["family_switch"]
        return screened_summary

    try:
        target_root = Path(core["run_dir"])
        source_root = source.parent
        rows = sorted(
            [*build_ledger(source_root), *build_ledger(target_root)],
            key=lambda row: row.generation,
        )
        verdict = plateau_check(rows)
        ledger_path = target_root / "evolution_ledger.txt"
        ledger_path.write_text(
            _ledger_text(source_root, target_root, rows, verdict), encoding="utf-8"
        )

        target_metrics = _load_json_object(Path(core["metrics_path"]))
        source_rate = float(evidence.get("full_success_rate", 0.0))
        target_rate = float(target_metrics.get("full_success_rate", 0.0))
        source_p99 = float(evidence.get("max_g_p99", 0.0))
        target_p99 = float(target_metrics.get("max_g_p99", 0.0))
        source_peak = _peak_max_g(source_root / "flight_summaries.json")
        changed_fields = sorted(
            {
                str(getattr(item, "field_path", ""))
                for item in (*air_result.applied, *air_result.clamped)
                if getattr(item, "field_path", "")
            }
            | gradient_changed_fields
        )
        gains_delta = {
            item.gain_key: {
                "before": item.before,
                "after": item.after,
                "from_default": item.from_default,
            }
            for item in ap_result.applied_gains
        }
        blocks_added = [item.block for item in ap_result.applied_blocks]
        profile_changes = _profile_changes(source_profile, profile_result)
        diff: dict[str, Any] = {
            "mode": "evolve",
            "source": _metrics_brief(
                source_generation, source, evidence
            ),
            "target": _metrics_brief(
                target_generation,
                target_root / f"gen_{target_generation:03d}",
                target_metrics,
            ),
            "deltas": {
                "success_rate": round(target_rate - source_rate, 6),
                "max_g_p99": round(target_p99 - source_p99, 6),
                "max_g_peak": (
                    None
                    if source_peak is None
                    else round(core["max_g_peak"] - source_peak, 6)
                ),
                "success_rate_source": source_rate,
                "success_rate_target": target_rate,
                "max_g_p99_source": source_p99,
                "max_g_p99_target": target_p99,
                "max_g_peak_source": source_peak,
                "max_g_peak_target": core["max_g_peak"],
            },
            "actions": fates,
            "airframe_changed_fields": changed_fields,
            "gains_delta": gains_delta,
            "blocks_added": blocks_added,
            "profile_changes": profile_changes,
            "evolution_base": evolution_base,
            "scenario_pool": {
                "count": int(count),
                "seed": int(seed),
                "note": (
                    "yeni nesil kendi havuzuyla koştu (kaynak havuz tohumu "
                    "farklı olabilir); oran kıyası göstergeseldir"
                ),
            },
            "tier1_note": (
                "Tier-1 koşumu evrilmiş aircraft_def varyantını kullanır (B1): "
                "Tier1Runner.run ve şampiyon run_flight çağrıları aircraft_def= "
                "alır (geometri + morph_genes + motor); gövde/morf değişiklikleri "
                "tanım varyantıyla Tier-1 fiziğine yansır, snapshot mesh'i de "
                "aynı tanımı izler; kazanç aksiyonları twin real modda uçuşu "
                "değiştirir; profil aksiyonu evrilmiş profili profile.json izine "
                "ve havuz tabanına taşır — donmuş scenario.schema.json faz detayı "
                "taşımadığından senaryo kayıtları profil sürümünden bağımsızdır, "
                "fizik etkisi A4/A6 tüketicisinin sahipliğidir"
            ),
            "morph_optimizer": morph_report,
            "plateau": {
                "status": verdict.status,
                "detected": verdict.detected,
                "improvement_pct": verdict.improvement_pct,
                "note": verdict.note,
            },
        }
        if gradient_block is not None:
            # Gradyan bacağı bu turda devreye girdi: açıklık/alan deltaları,
            # iter/iyileşme/süre ve clamp raporu fark özetine ayrı blokla
            # taşınır (RCA'nın wing hedefi artık gradyanla yön buldu).
            diff["gradient_optimizer"] = gradient_block
        if strategy_block is not None:
            # A7 strateji bacağı bu turda devreye girdi: boost/durgunluk/
            # eğim kararı, step_scale, çeşitlendirme ve ETKİN ağırlıklar
            # (zincir hafızasının paket-içi kanıtı) fark özetine taşınır.
            diff["strategy"] = strategy_block
        diff_path = target_root / "evolution_diff.json"
        _write_json(diff_path, diff)

        applied = sum(
            1 for r in fates if r["fate"] in {"applied", "clamped", "applied_gradient"}
        )
        clamped = sum(1 for r in fates if r["fate"] == "clamped")
        gradient_count = sum(1 for r in fates if r["fate"] == "applied_gradient")
        skipped = sum(1 for r in fates if r["fate"] == "skipped")
        wall_total = round(time.perf_counter() - t0, 3)
        summary: dict[str, Any] = dict(core)
        summary["run_wall_s"] = core["wall_s"]
        summary["wall_s"] = wall_total
        summary.update(
            {
                "mode": "evolve",
                "source_run_dir": str(source),
                "source_generation": source_generation,
                "target_generation": target_generation,
                "aircraft_id": evolved_aircraft.aircraft_id,
                "autopilot_name": str(evolved_autopilot["name"]),
                "evidence_root_causes": diff["source"]["rca"],
                "actions_total": len(fates),
                "actions_applied": applied,
                "actions_clamped": clamped,
                "actions_gradient": gradient_count,
                "actions_skipped": skipped,
                "actions": fates,
                "airframe_changed_fields": changed_fields,
                "gains_delta": gains_delta,
                "blocks_added": blocks_added,
                "profile_applied": len(profile_result.applied),
                "profile_skipped": len(profile_result.skipped),
                "profile_changes": profile_changes,
                "evolution_base": evolution_base,
                "profile_line": _profile_changes_line(profile_changes),
                "profile_trace_path": str(core.get("profile_trace_path", "")),
                "source_success_rate": source_rate,
                "target_success_rate": target_rate,
                "success_rate_delta": diff["deltas"]["success_rate"],
                "source_max_g_p99": source_p99,
                "target_max_g_p99": target_p99,
                "max_g_p99_delta": diff["deltas"]["max_g_p99"],
                "source_max_g_peak": source_peak,
                "ledger_path": str(ledger_path),
                "diff_path": str(diff_path),
                "plateau": diff["plateau"],
                "morph_optimizer": morph_report,
            }
        )
        if gradient_block is not None:
            summary["gradient_optimizer"] = gradient_block
            summary["gradient_wall_s"] = gradient_wall_s
        if strategy_block is not None:
            summary["strategy"] = strategy_block
        if isinstance(morph_report, dict) and morph_report.get("family_switch"):
            summary["family_switch"] = morph_report["family_switch"]
        event_payload: dict[str, Any] = {
            "source": str(source),
            "target_package": str(core["snapshot_dir"]),
            "source_generation": f"{source_generation:03d}",
            "target_generation": f"{target_generation:03d}",
            "actions_total": (
                f"{len(fates)} ({applied} uygulandı, {clamped} kırpıldı, "
                f"{skipped} atlandı)"
            ),
            "actions": _fates_line(fates),
            "profile": _profile_changes_line(profile_changes),
            "source_success_rate": f"{source_rate:.4f}",
            "target_success_rate": f"{target_rate:.4f}",
            "success_rate_delta": f"{target_rate - source_rate:+.4f}",
            "max_g_p99": f"{source_p99:.3f} → {target_p99:.3f}",
            "twin_mode": "real" if use_twin else "fallback",
            "manifest": str(core["manifest_path"]),
            "sha256": str(core["manifest_sha256"]),
            "wall_s": f"{wall_total:.2f}",
            "diff": str(diff_path),
        }
        if gradient_block is not None:
            event_payload["gradient"] = gradient_line(gradient_block)
        append_event(events_path, EVOLVE_EVENT, event_payload)
        return summary
    except Exception as exc:
        try:
            append_event(
                events_path,
                EVOLVE_FAILED_EVENT,
                {
                    "source": str(source),
                    "stage": "ledger_or_diff",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
            )
        except OSError:
            pass  # olay günlüğü yazılamazsa özgün hata kaybolmasın
        msg = f"{EVOLVE_ERROR_LABEL} başarısız ({type(exc).__name__}): {exc}"
        raise RuntimeError(msg) from exc


def _load_json_object(path: Path) -> dict[str, Any]:
    """JSON dosyasını okur; kök nesne (dict) değilse ``TypeError`` fırlatır."""
    payload: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"JSON kökü nesne (dict) olmalı: {path}")
    return payload
