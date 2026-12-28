"""W6 — Motor işçisi (``engine.worker``): kuyruktan çeker, koşar, sonucu yazar.

Kullanım::

    python -m engine.worker --queue artifacts/w6_queue/queue.sqlite3 \
        --workers 5 --chunk 10 --poll 1.0 --runs-dir artifacts/w6_runs

Akış (her döngü):

1. ``store.claim(limit=chunk, worker_id, lease_s, aging_s=aging_s)`` →
   sahiplenilen işler (yoksa poll / çıkış koşulları). Yaşlanma: etkin öncelik
   ``priority + max(0, now - created_at) / aging_s`` (``aging_s <= 0`` → eski
   ``priority DESC, id ASC``).
2. İşler partiye (``batch_id``) göre gruplanır; parti tanım paketi (``aircraft_def``
   + ``autopilot_def`` + ``options``) önbellekten alınır. ``aircraft_def`` (B1)
   yalnız ``run`` imzası ``aircraft_def`` parametresi ya da ``**kwargs`` kabul
   eden runner'a ``aircraft_def=`` ile geçirilir (eski sahte runner'lar
   etkilenmez); ``runner_jsbsim`` tarafında tanım-bazlı JSBSim varyantına
   dönüşür (``flight.prepare_aircraft_variant``; export/şema/yükleme hatası
   stok f16'ya düşmez, porsiyon hatası olarak yüzeye çıkar).
3. ``runner.run(scenarios, "", autopilot_def, telemetry_dir=…,
   use_twin_commands=…, cruise_speedup=…, aircraft_def=…)`` çağrılır. Varsayılan runner
   ``pool_mode`` ile belirlenir (madde 8): ``workers > 1`` iken
   ``_PersistentPoolRunner`` (gerçek giriş ``runner_jsbsim.runner.worker_entry``;
   tembel import), ``workers == 1`` iken ``runner_jsbsim.runner.Tier1Runner``
   (süreç içi seri; gerçek JSBSim + PX4 ikizi). Testler ``runner=`` ile sahte
   bir runner enjekte eder.
4. Dönen ``flight_summary`` kayıtları senaryo kimliğiyle eşlenir; her iş için
   ``runs/<batch_id>/summaries/<scenario_id>.json`` yazılır ve
   ``store.complete`` ile kuyruk güncellenir. Özet dönmeyen işler
   ``store.fail(retry=True, retry_delay_s=<backoff>)`` ile kapatılır (deneme
   hakkı bitince ``failed``). Tekrar gecikmesi iş başına üstel geri çekilme
   ile hesaplanır: ``min(retry_max_delay_s, retry_delay_s * 2 ** (attempts - 1))``
   (``attempts`` = claim'de artırılmış deneme numarası; ``retry_delay_s <= 0``
   → 0; ``retry_max_delay_s <= 0`` → üst sınır yok).
   Chunk-içi bisect (``isolate_runner_errors=True``, varsayılan): runner
   istisna fırlatırsa senaryo grubu ikiye bölünüp yarılar ayrı ayrı koşulur;
   zehir senaryo tekil çağrıda ``errors[scenario_id]`` olarak izole edilir,
   gruptaki diğer işler normal tamamlanır. ``isolate_runner_errors=False``
   eski davranıştır: grup istisnası tüm işleri yeniden dener.
5. Kooperatif iptal: ``cancel_requested=1`` işler runner'a verilmeden ya da
   runner döndükten sonra ``cancel_running`` ile ``canceled`` yapılır (özet
   yazılmaz; ``complete``/``fail`` çağrılmaz). İptal edilen işin telemetri ve
   ``.flight_result.json`` dosyası her kiplinde (``all`` dâhil) silinir.
   Parça-içi iptal (``cancel_poll_s > 0``, varsayılan 1.0): runner çağrısı
   sürerken daemon gözcü thread'i iptal istenen aktif işler için
   ``runs/<batch>/cancel/<işçi>-<sıra>-cancel/<safe_name(scenario_id)>.cancel``
   işaret dosyasını atomik yazar (dizin işçi/parça başına ayrıdır; biten işçi
   diğerinin işaretlerini silmez); ``cancel_dir`` kabul eden runner
   (``worker_entry``) her senaryodan önce işareti görüp o senaryoyu atlar.
   Parça bitince yalnız bu alt dizin, üst ``cancel`` boş kaldıysa o da
   temizlenir; ``cancel_poll_s <= 0`` bu gözcüyü kapatır (iptal yine runner
   dönüşünde uygulanır).
   Koşum sürerken ayrı bir daemon thread (``_worker_lease_renew``) aktif
   işlerin lease'ini ``lease_s / 3`` aralıkla ``renew_lease`` ile yeniler;
   ``heartbeat_interval_s <= 0`` olsa da çalışır.
6. Telemetri politikası (``telemetry_mode``): ``all`` hepsini, ``failed``
   yalnız başarısızların, ``first`` ilk ``telemetry_first_n`` işin dosyasını
   tutar (mevcut dosyalar restart'ta korunur), ``none`` telemetri üretmez;
   ``.csv`` / ``.csv.gz`` ile ``.flight_result.json`` birlikte hesaba katılır
   (kota senaryo başına sayılır); ``telemetry_gzip`` kalan ``.csv``
   dosyalarını ``.csv.gz`` yapar (``.flight_result.json`` sıkıştırılmaz). Otomatik
   yaş temizliği: ``telemetry_retention_days > 0`` ise worker başlarken bir kez
   ve boş döngüde her ``telemetry_retention_interval_s`` saniyede
   ``engine.tools.prune_telemetry(..., dry_run=False)`` çağrılır (hatalar
   yutulur; ``interval_s <= 0`` yalnız başlangıçtaki taramayı yapar).
7. Altyapı hatası: özet ``infra_failure: True`` taşır ya da (bayrağı taşımayan
   eski özetlerde) ``outcome == "failure"`` + ``failure_reasons`` boş +
   ``max_g == 0.0`` (watchdog/istisna düşmesi) → ``complete(infra_failure=True)``.
   Kalıcı havuzun düşürdüğü dilimler de ``infra_failure=True`` ve kısa
   ``infra_error`` metniyle kapatılır (``_dropped_summary`` eşdeğeri).
8. İşçi havuzu (``pool_mode``): ``auto`` (varsayılan) ``workers > 1`` iken
   ``_PersistentPoolRunner`` (tek kalıcı ``multiprocessing.Pool``, parça
   başına yeni havuz yok), ``workers == 1`` iken süreç içi seri
   ``Tier1Runner``; ``persistent`` kalıcı havuzu, ``per_chunk`` ise eski
   ``Tier1Runner(workers)`` davranışını zorlar. ``runner=`` /
   ``runner_factory=`` enjekte edilmişse o kullanılır ve ``pool_mode`` yok
   sayılır. ``run_worker`` çıkışında runner'ın ``close`` metodu varsa çağrılır.

İşçi kalp atışı her döngüde ``workers`` tablosuna yazılır; ayrıca uzun runner
çağrısı sürerken daemon bir thread her ``heartbeat_interval_s`` saniyede
``touch_worker`` ile kalp atışını tazeler (sayaçlara dokunmaz). Admin paneli
``alive`` bayrağını kalp atışı yaşından hesaplar (varsayılan 30 sn).

Dayanıklılık ve CLI (W7): ``store.complete``/``fail``/``cancel_running``
çağrıları geçici ``sqlite3.Error`` için kısa backoff'lu denenir (``_retry_db``);
kalıcı hatada uyarı loglanır, iş atlanır, işçi düşmez. Döngü düzeyinde SQLite
hatası ``reason="db_error"`` ile temiz raporlanır; CLI ``main`` bozuk
kuyruk/şema/dosya-yolu hatalarını ``Hata: ...`` (stderr) + rc 2 yapar, Ctrl+C
``reason="interrupted"`` ve rc 130 döner. ``--progress-interval S`` periyodik
``[worker] ilerleme: parça N · tamam X · iptal Y · hata Z · iş/dk · kuyrukta
bekleyen P`` satırı basar; ``--log-file PATH`` tüm çıktı + hata satırlarını
dosyaya da yazar; ``--stop-file PATH`` dosya belirince mevcut parçayı bitirip
``reason="stopped"`` ile çıkar. ``--queue``/``--runs-dir`` varsayılanları
``EVO_QUEUE``/``EVO_RUNS_DIR`` ortam değişkenlerinden gelir; ``--version``
kurulu paket sürümünü yazar. Açılışta ``QueueStore.migration_note`` doluysa
``Kuyruk <not> yükseltildi`` satırı basılır.
"""

from __future__ import annotations

import argparse
import contextlib
import gzip
import inspect
import json
import math
import multiprocessing
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

from engine.store import DEFAULT_AGING_S, QueueStore, normalize_def_bundle

#: Varsayılan kuyruk yolu (gitignored); ``EVO_QUEUE`` ortam değişkeniyle ezilir.
DEFAULT_QUEUE_PATH: str = "artifacts/w6_queue/queue.sqlite3"
#: Varsayılan koşum çıktı kökü (gitignored); ``EVO_RUNS_DIR`` ile ezilir.
DEFAULT_RUNS_ROOT: str = "artifacts/w6_runs"
#: Geçerli telemetri saklama kipleri.
TELEMETRY_MODES: tuple[str, ...] = ("all", "failed", "first", "none")
#: Geçerli işçi havuzu kipleri (``run_worker(pool_mode=...)`` / ``--pool-mode``).
POOL_MODES: tuple[str, ...] = ("auto", "per_chunk", "persistent")
#: Varsayılan üstel geri çekilme üst sınırı (sn); ``<= 0`` → sınırsız.
DEFAULT_RETRY_MAX_DELAY_S: float = 300.0
#: Güvenli dosya adı için izinli karakterler dışındakiler ``_`` yapılır.
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")
#: Telemetri dizinindeki senaryo çıktısı ekleri (en uzundan kısaya).
_TELEMETRY_SUFFIXES: tuple[str, ...] = (".flight_result.json", ".csv.gz", ".csv")
#: Kalıcı olmayan SQLite hatalarında yeniden deneme sayısı ve temel bekleme (sn).
_DB_RETRY_ATTEMPTS: int = 3
_DB_RETRY_BASE_DELAY_S: float = 0.05
_MISSING = object()


def safe_name(text: str) -> str:
    """Senaryo/parti kimliğini dosya adı güvenli hale getirir (yol geçişi yok)."""
    cleaned = _UNSAFE_NAME.sub("_", str(text)).strip("._") or "x"
    return cleaned[:120]


def _package_version() -> str:
    """Kurulu paket sürümü (``importlib.metadata``; bulunamazsa ``0.0.0``)."""
    try:
        from importlib import metadata

        return metadata.version("evo-plane")
    except Exception:  # noqa: BLE001 — paket kurulu değilse CLI yine çalışsın
        return "0.0.0"


def env_queue_default() -> str:
    """Kuyruk yolu varsayılanı: ``EVO_QUEUE`` ortam değişkeni ya da sabit yol."""
    try:
        from engine import env_queue_default as _engine_default

        return str(_engine_default())
    except Exception:  # noqa: BLE001 — engine yardımcısı yoksa yerel kural
        value = os.environ.get("EVO_QUEUE", "").strip()
        return value or DEFAULT_QUEUE_PATH


def env_runs_default() -> str:
    """Koşum kökü varsayılanı: ``EVO_RUNS_DIR`` ortam değişkeni ya da sabit yol."""
    try:
        from engine import env_runs_default as _engine_default

        return str(_engine_default())
    except Exception:  # noqa: BLE001 — engine yardımcısı yoksa yerel kural
        value = os.environ.get("EVO_RUNS_DIR", "").strip()
        return value or DEFAULT_RUNS_ROOT


def default_runner_factory(workers: int) -> Callable[[], Any]:
    """Gerçek ``Tier1Runner`` üreten fabrika (jsbsim tembel import edilir)."""

    def factory() -> Any:
        from runner_jsbsim.runner import Tier1Runner  # tembel: jsbsim yalnız koşumda yüklenir

        return Tier1Runner(workers=max(1, int(workers)))

    return factory


def _retry_db(
    fn: Callable[[], Any],
    *,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = _DB_RETRY_ATTEMPTS,
) -> Any:
    """Geçici ``sqlite3.Error`` (ör. ``database is locked``) için kısa backoff'lu dener.

    Son denemede de hata olursa son istisna yükseltilir; çağıran loglayıp karar verir.
    """
    last_exc: sqlite3.Error | None = None
    total = max(1, int(attempts))
    for attempt in range(total):
        try:
            return fn()
        except sqlite3.Error as exc:
            last_exc = exc
            if attempt + 1 >= total:
                break
            delay = _DB_RETRY_BASE_DELAY_S * float(2**attempt)
            with contextlib.suppress(Exception):
                sleep(delay)
    if last_exc is None:  # pragma: no cover — döngü en az bir kez çalışır
        raise RuntimeError("sqlite yeniden deneme hatası")
    raise last_exc


def _retry_backoff(retry_delay_s: float, retry_max_delay_s: float, attempts: int) -> float:
    """İş başına üstel geri çekilme gecikmesi (saniye).

    ``attempts`` claim'de artırılmış deneme numarasıdır (ilk deneme = 1):

    * ``attempts = 1`` → ``retry_delay_s``; her sonraki denemede iki katı
      (``retry_delay_s * 2 ** (attempts - 1)``).
    * ``retry_max_delay_s > 0`` → üst sınır (``min``); ``<= 0`` → üst sınır
      yok (sınırsız, yalnız üstel büyüme).
    * ``retry_delay_s <= 0`` → her denemede ``0.0``.
    """
    base = float(retry_delay_s)
    if base <= 0.0:
        return 0.0
    exponent = max(0, int(attempts) - 1)
    try:
        delay = base * float(2**exponent)
    except OverflowError:  # pragma: no cover — aşırı deneme sayısı
        delay = float("inf")
    cap = float(retry_max_delay_s)
    if cap > 0.0:
        delay = min(cap, delay)
    return delay


def _retry_delay_for(
    job: dict[str, Any], retry_delay_s: float, retry_max_delay_s: float
) -> float:
    """Kuyruktan gelen iş sözlüğü için geri çekilme gecikmesi."""
    return _retry_backoff(retry_delay_s, retry_max_delay_s, int(job.get("attempts", 1)))


def _run_isolated(
    runner: Any,
    scenarios: Sequence[dict[str, Any]],
    aircraft_xml_path: str,
    autopilot_def: dict[str, Any],
    *,
    telemetry_dir: Path | None = None,
    use_twin_commands: bool = False,
    cruise_speedup: float = 1.0,
    cancel_dir: Path | None = None,
    aircraft_def: dict[str, Any] | None = None,
    isolate: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Runner'ı çağırır; hata durumunda senaryo grubunu bisect ederek izole eder.

    Args:
        runner: ``.run(scenarios, aircraft_xml_path, autopilot_def, ...)`` nesnesi.
        scenarios: Aynı partiden senaryo sözlükleri.
        aircraft_xml_path, autopilot_def, telemetry_dir, use_twin_commands,
        cruise_speedup: Runner'a aynen geçirilir.
        cancel_dir: Verilmişse (``None`` değilse) runner'a ``cancel_dir=``
            anahtar sözcüğü olarak geçirilir; ``None`` ise hiç gönderilmez
            (``cancel_dir`` kabul etmeyen eski runner'lar etkilenmez).
        aircraft_def: Verilmişse (``None`` değilse) runner'a ``aircraft_def=``
            anahtar sözcüğü olarak geçirilir (``_process_group`` yalnız
            imzasında bu parametre/``**kwargs`` olan runner'a gönderir);
            ``None`` ise hiç gönderilmez (eski runner'lar etkilenmez).
        isolate: ``True`` (varsayılan) → runner istisna fırlatırsa grup > 1 ise
            ikiye bölünüp yarılar özyinelemeli çağrılır; tekil senaryoda istisna
            ``errors[scenario_id] = "<Tür>: <mesaj>"`` olur. ``False`` → istisna
            olduğu gibi yükselir (eski davranış: tüm grup düşer).

    Returns:
        ``(summaries, errors)``: başarılı alt çağrıların özet sözlükleri (dict
        olanlar) ve senaryo kimliğine göre hata metinleri.
    """
    items = list(scenarios)
    if not items:
        return [], {}
    kwargs: dict[str, Any] = {
        "telemetry_dir": telemetry_dir,
        "use_twin_commands": use_twin_commands,
        "cruise_speedup": cruise_speedup,
    }
    if cancel_dir is not None:
        kwargs["cancel_dir"] = cancel_dir
    if aircraft_def is not None:
        kwargs["aircraft_def"] = aircraft_def
    try:
        raw = runner.run(items, aircraft_xml_path, autopilot_def, **kwargs)
    except Exception as exc:
        if not isolate:
            raise
        if len(items) == 1:
            sid = str(items[0].get("scenario_id"))
            return [], {sid: f"{type(exc).__name__}: {exc}"}
        mid = len(items) // 2
        left = _run_isolated(
            runner, items[:mid], aircraft_xml_path, autopilot_def, isolate=True, **kwargs
        )
        right = _run_isolated(
            runner, items[mid:], aircraft_xml_path, autopilot_def, isolate=True, **kwargs
        )
        summaries = [*left[0], *right[0]]
        errors = {**left[1], **right[1]}
        return summaries, errors
    if isinstance(raw, Sequence):
        return [item for item in raw if isinstance(item, dict)], {}
    return [], {}


def _accepts_positional_aircraft_def(entry: Any) -> bool:
    """Havuz girişi 8. konumsal argümanı (``aircraft_def``) kabul ediyor mu?

    ``worker_entry`` 8 parametrelidir (8. = ``aircraft_def``). Eski 7
    parametreli sahte/özel girişler (``*args`` yok) etkilenmesin diye imza
    bir kez okunur: 8 konumsal parametre ya da ``*args`` varsa 8'li argüman
    gönderilir, değilse eski 7'li biçim korunur. İmza okunamayan
    çağrılabilirlerde güvenli taraf eski 7'li biçimdir.
    """
    try:
        signature = inspect.signature(entry)
    except (TypeError, ValueError):  # pragma: no cover — imzası okunamayan giriş
        return False
    positional = 0
    for parameter in signature.parameters.values():
        if parameter.kind is inspect.Parameter.VAR_POSITIONAL:
            return True
        if parameter.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            positional += 1
    return positional >= 8


class _PersistentPoolRunner:
    """Kalıcı işçi havuzu koşumcusu: parça başına yeni ``Pool`` yerine bir kez açılır.

    ``run()`` senaryoları ``runner_jsbsim.runner.plan_batches`` +
    ``chunked(..., batch_size)`` ile görev dilimlerine böler; her dilim
    ``pool.apply_async(entry, (chunk, aircraft_xml_path, autopilot_def,
    telemetry_dir, use_twin_commands, cruise_speedup, cancel_dir,
    aircraft_def))`` ile havuza gider (7. argüman ``cancel_dir``, 8. argüman
    ``aircraft_def``; ikisi de ``None`` olabilir). 8. argümanı kabul etmeyen
    eski 7 parametreli girişlere eski 7'li biçim gönderilir (imza bir kez
    okunur, ``_accepts_positional_aircraft_def``).
    Sonuçlar ``async_result.get(timeout=timeout_s)`` ile beklenir; zaman aşımı
    ya da başka bir istisna o dilimdeki senaryolar için düşürülmüş
    ``summarize(scenario, "failure", 0.0, infra_failure=True, infra_error=…)``
    özeti üretir (Tier1Runner'daki ``_dropped_summary`` eşdeğeri; kısa hata
    metni ``infra_error`` alanına yazılır). Özet dönmeyen senaryolar da aynı
    düşürülmüş özetle kapatılır; sonuçlar ``scenario_id`` ile eşlenip giriş
    sırasıyla döner.

    Zaman aşımında takılan görev havuzu zehirlediği için havuz ``terminate()``
    + ``join()`` ile kapatılır, bekleyen diğer dilimler düşürülür ve havuz
    ``None`` yapılır; sonraki ``run()`` çağrısı havuzu tembel olarak yeniden
    kurar (``apply_async`` hatası da aynı şekilde havuzu sıfırlar). Görev
    istisnası (``get``'in yükselttiği görev hatası) havuzu zehirlemez; yalnız o
    dilim düşürülür ve havuz açık kalır.

    Havuz ilk ``run()`` çağrısında (tembel) ``multiprocessing.get_context(
    mp_context).Pool(processes=max(1, workers))`` ile oluşturulur ve sağlıklı
    kaldıkça sonraki ``run()`` çağrılarında yeniden kullanılır; ``run()``
    sonrası AÇIK kalır, ``close()`` ile kapatılır (idempotent).

    ``entry`` / ``batch_size`` / ``timeout_s`` verilmezse ``runner_jsbsim.runner``
    içinden tembel olarak çözülür (``worker_entry``, ``DEFAULT_BATCH_SIZE``,
    ``DEFAULT_TIMEOUT_S``) — ``engine.worker`` importu runner_jsbsim'i yüklemez.
    """

    def __init__(
        self,
        workers: int,
        *,
        batch_size: int | None = None,
        timeout_s: float | None = None,
        pool: Any = None,
        entry: Any = None,
        mp_context: str = "spawn",
    ) -> None:
        self.workers = max(1, int(workers))
        self.mp_context = str(mp_context)
        if batch_size is not None and int(batch_size) < 1:
            raise ValueError(f"batch_size en az 1 olmalı: {batch_size}")
        if timeout_s is not None and float(timeout_s) <= 0.0:
            raise ValueError(f"timeout_s pozitif olmalı: {timeout_s}")
        self._batch_size = None if batch_size is None else int(batch_size)
        self._timeout_s = None if timeout_s is None else float(timeout_s)
        self._entry = entry
        self._pool = pool
        self._pending_tasks = 0

    @property
    def entry(self) -> Any:
        """Havuz görevi hedefi (varsayılan: ``runner_jsbsim.runner.worker_entry``)."""
        if self._entry is None:
            from runner_jsbsim.runner import worker_entry  # tembel import

            self._entry = worker_entry
        return self._entry

    @property
    def batch_size(self) -> int:
        """Görev dilimi başına senaryo sayısı (varsayılan: ``DEFAULT_BATCH_SIZE``)."""
        if self._batch_size is None:
            from runner_jsbsim.runner import DEFAULT_BATCH_SIZE  # tembel import

            self._batch_size = int(DEFAULT_BATCH_SIZE)
        return self._batch_size

    @property
    def timeout_s(self) -> float:
        """Dilim başına watchdog süresi (varsayılan: ``DEFAULT_TIMEOUT_S``)."""
        if self._timeout_s is None:
            from runner_jsbsim.runner import DEFAULT_TIMEOUT_S  # tembel import

            self._timeout_s = float(DEFAULT_TIMEOUT_S)
        return self._timeout_s

    def _ensure_pool(self) -> Any:
        if self._pool is None:
            context = multiprocessing.get_context(self.mp_context)
            self._pool = context.Pool(processes=self.workers)
        return self._pool

    @staticmethod
    def _terminate_and_join(pool: Any) -> None:
        """Havuzu ``terminate()`` + ``join()`` ile kapatır (takılı görevleri keser)."""
        pool.terminate()
        join = getattr(pool, "join", None)
        if callable(join):
            join()

    def _discard_pool(self, *, terminate: bool) -> None:
        """Aktif havuzu kapatıp ``None`` yapar (sonraki ``run()`` taze havuz kurar)."""
        pool = self._pool
        self._pool = None
        self._pending_tasks = 0
        if pool is None:
            return
        if terminate:
            with contextlib.suppress(Exception):
                self._terminate_and_join(pool)
            return
        with contextlib.suppress(Exception):
            pool.close()
            join = getattr(pool, "join", None)
            if callable(join):
                join()

    def run(
        self,
        scenarios: Sequence[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
        *,
        telemetry_dir: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        cancel_dir: Path | None = None,
        aircraft_def: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Senaryoları kalıcı havuza dilimler hâlinde dağıtır; sıra korunur.

        ``cancel_dir`` havuza gönderilen her dilimin 7. konumsal argümanıdır
        (``worker_entry`` her senaryodan önce işaret dosyasını kontrol eder);
        ``aircraft_def`` 8. konumsal argümandır (parametrik gövde tanımı;
        ``None`` → stok f16). Zaman aşımı/``apply_async`` hatasında havuz
        terminate+join edilir, bekleyen dilimler düşürülür ve sonraki
        ``run()`` için havuz sıfırlanır.
        """
        if not scenarios:
            return []
        from runner_jsbsim.runner import chunked, plan_batches, summarize  # tembel import

        scenario_list = list(scenarios)
        pool = self._ensure_pool()
        entry = self.entry
        batch_size = self.batch_size
        timeout_s = self.timeout_s
        tasks: list[list[dict[str, Any]]] = [
            list(chunk)
            for batch in plan_batches(scenario_list)
            for chunk in chunked(batch, batch_size)
        ]
        by_id: dict[str, dict[str, Any]] = {}
        entry_args: tuple[Any, ...] = (
            aircraft_xml_path,
            autopilot_def,
            telemetry_dir,
            use_twin_commands,
            cruise_speedup,
            cancel_dir,
        )
        if _accepts_positional_aircraft_def(entry):
            entry_args = (*entry_args, aircraft_def)

        def _drop(chunk: Sequence[dict[str, Any]], error: str | None = None) -> None:
            for scenario in chunk:
                by_id[str(scenario["scenario_id"])] = summarize(
                    scenario, "failure", 0.0, infra_failure=True, infra_error=error
                )

        pending: list[tuple[list[dict[str, Any]], Any]] = []
        broken = False
        broken_error: str | None = None
        for chunk in tasks:
            if broken:
                _drop(chunk, broken_error)
                continue
            try:
                async_result = pool.apply_async(
                    entry,
                    (chunk, *entry_args),
                )
            except Exception as exc:  # noqa: BLE001 — dilim hatası düşürülür, havuz kilitlenmez
                broken_error = f"{type(exc).__name__}: {exc}"[:500]
                _drop(chunk, broken_error)
                # Havuz görev kabul edemiyorsa (kapalı/bozuk) tazele; kalan dilimler düşer.
                self._discard_pool(terminate=True)
                pool = None
                broken = True
                continue
            pending.append((chunk, async_result))
        self._pending_tasks = len(pending)
        timeout_errors = (TimeoutError, multiprocessing.TimeoutError)
        for chunk, async_result in pending:
            if broken:
                _drop(chunk, broken_error)
                self._pending_tasks = max(0, self._pending_tasks - 1)
                continue
            try:
                raw = async_result.get(timeout=timeout_s)
            except timeout_errors as exc:
                # Takılan görev havuzu zehirler: terminate+join, sonraki run taze havuz kurar.
                broken_error = (
                    f"{type(exc).__name__}: dilim {timeout_s:g} sn içinde tamamlanmadı"
                )[:500]
                _drop(chunk, broken_error)
                self._discard_pool(terminate=True)
                pool = None
                broken = True
                continue
            except Exception as exc:  # noqa: BLE001 — görev istisnası: yalnız dilim düşer
                _drop(chunk, f"{type(exc).__name__}: {exc}"[:500])
                self._pending_tasks = max(0, self._pending_tasks - 1)
                continue
            self._pending_tasks = max(0, self._pending_tasks - 1)
            if isinstance(raw, Sequence):
                for summary in raw:
                    if isinstance(summary, dict) and isinstance(summary.get("scenario_id"), str):
                        by_id[str(summary["scenario_id"])] = summary
        if not broken:
            self._pending_tasks = 0
        out: list[dict[str, Any]] = []
        for scenario in scenario_list:
            summary = by_id.get(str(scenario["scenario_id"]))
            if summary is None:
                summary = summarize(
                    scenario,
                    "failure",
                    0.0,
                    infra_failure=True,
                    infra_error="havuz bu senaryo için flight_summary döndürmedi",
                )
            out.append(summary)
        return out

    def close(self, *, terminate: bool = False) -> None:
        """Havuzu kapatır (idempotent).

        ``terminate=True`` ya da bekleyen/takılı görev varsa (``_pending_tasks > 0``)
        ``terminate()`` + ``join()`` yapılır; sağlıklı ve boş havuzda
        ``close()`` + ``join()``. Zaman aşımında havuz zaten ``run()`` içinde
        kapatıldığı için bu çağrı anında döner. ``run()`` sonrasında sağlıklı
        havuz açık kalır.
        """
        pool = self._pool
        pending = self._pending_tasks
        self._pool = None
        self._pending_tasks = 0
        if pool is None:
            return
        if terminate or pending > 0:
            self._terminate_and_join(pool)
            return
        pool.close()
        pool.join()


def _write_summary(run_root: Path, scenario_id: str, summary: dict[str, Any]) -> Path:
    """Senaryo özetini ``runs/<batch>/summaries/<id>.json`` olarak yazar."""
    target = run_root / "summaries" / f"{safe_name(scenario_id)}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return target


def _resolve_telemetry_mode(telemetry: bool, telemetry_mode: str | None) -> str:
    """``telemetry`` (eski bayrak) + ``telemetry_mode`` → geçerli kip.

    ``telemetry_mode`` verilmişse önceliklidir; verilmemişse ``telemetry=True``
    → ``"all"``, değilse ``"none"``. Geçersiz kip ``ValueError``.
    """
    if telemetry_mode is None:
        return "all" if telemetry else "none"
    if telemetry_mode not in TELEMETRY_MODES:
        raise ValueError(
            f"geçersiz telemetry_mode: {telemetry_mode!r} (izinli: {list(TELEMETRY_MODES)})"
        )
    return telemetry_mode


def _is_infra_failure(summary: dict[str, Any]) -> bool:
    """Watchdog/istisna düşmesi (altyapı hatası) özeti mi?

    Ölçüt: ``summary["infra_failure"] is True`` (açık bayrak; ``summarize`` /
    ``_dropped_summary`` sözleşmesi) ya da bayrağı taşımayan eski özetler için
    ``outcome == "failure"``, ``failure_reasons`` boş ve ``max_g`` sayısal
    olarak ``0.0`` (``runner_jsbsim.runner._dropped_summary`` imzası).
    """
    if summary.get("infra_failure") is True:
        return True
    if summary.get("outcome") != "failure":
        return False
    reasons = summary.get("failure_reasons")
    if isinstance(reasons, list):
        if reasons:
            return False
    elif reasons:
        return False
    max_g = summary.get("max_g")
    if isinstance(max_g, bool) or not isinstance(max_g, (int, float)):
        return False
    return float(max_g) == 0.0


def _is_telemetry_file(path: Path) -> bool:
    """Telemetri dizinindeki senaryo çıktısı mı (csv/csv.gz/flight_result.json)?"""
    return path.is_file() and path.name.endswith(_TELEMETRY_SUFFIXES)


def _telemetry_base(name: str) -> str | None:
    """Dosya adından senaryo tabanını çıkarır (``sc_1.csv`` → ``sc_1``)."""
    for suffix in _TELEMETRY_SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return None


def _telemetry_snapshot(telemetry_dir: Path) -> set[Path]:
    """Telemetri dizinindeki mevcut ``.csv`` / ``.csv.gz`` / ``.flight_result.json`` dosyaları."""
    if not telemetry_dir.is_dir():
        return set()
    return {path for path in telemetry_dir.iterdir() if _is_telemetry_file(path)}


def _telemetry_candidates(telemetry_dir: Path, scenario_id: str) -> list[Path]:
    """Senaryoya ait olası telemetri dosyaları (``.csv``, ``.csv.gz``, ``.flight_result.json``)."""
    base = safe_name(scenario_id)
    return [
        path
        for path in (
            telemetry_dir / f"{base}.csv",
            telemetry_dir / f"{base}.csv.gz",
            telemetry_dir / f"{base}.flight_result.json",
        )
        if path.is_file()
    ]


def _discard_telemetry(
    telemetry_dir: Path, scenario_id: str, *, keep: set[Path] | None = None
) -> None:
    """Senaryonun telemetri + flight_result dosyalarını siler (``keep`` içindekilere dokunmaz)."""
    for path in _telemetry_candidates(telemetry_dir, scenario_id):
        if keep is not None and path in keep:
            continue
        with contextlib.suppress(OSError):
            path.unlink()


def _gzip_telemetry_files(telemetry_dir: Path) -> None:
    """Kalan ``.csv`` dosyalarını ``<ad>.csv.gz`` yapar ve orijinali siler.

    ``.flight_result.json`` dosyaları JSON olduğundan sıkıştırılmaz; yerinde kalır.
    """
    if not telemetry_dir.is_dir():
        return
    for path in sorted(telemetry_dir.iterdir()):
        if not path.is_file() or not path.name.endswith(".csv"):
            continue
        target = path.with_name(path.name + ".gz")
        tmp = path.with_name(path.name + ".gz.tmp")
        try:
            with path.open("rb") as src, gzip.open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst)
            tmp.replace(target)
            path.unlink()
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)


def _apply_telemetry_policy(
    telemetry_dir: Path | None,
    *,
    mode: str,
    first_n: int,
    compress: bool,
    outcomes: Sequence[tuple[str, str | None, bool]],
    existing: set[Path],
) -> None:
    """Koşu sonrası telemetri dosyalarına saklama politikasını uygular.

    Args:
        outcomes: Gruptaki işler sırasıyla ``(scenario_id, outcome, infra_failure)``.
        existing: Runner çağrısından ÖNCE dizinde bulunan dosyalar (``first``
            kipinde kota hesabı ve restart koruması için; ``.flight_result.json``
            dâhil tüm senaryo çıktıları korunur).
    """
    if telemetry_dir is None or mode == "none" or not telemetry_dir.is_dir():
        return
    if mode == "failed":
        for sid, outcome, infra in outcomes:
            if outcome == "full_success" and not infra:
                _discard_telemetry(telemetry_dir, sid)
    elif mode == "first":
        existing_scenarios = {
            base
            for path in existing
            if (base := _telemetry_base(path.name)) is not None
        }
        budget = max(0, int(first_n) - len(existing_scenarios))
        for index, (sid, _outcome, _infra) in enumerate(outcomes):
            if index >= budget:
                _discard_telemetry(telemetry_dir, sid, keep=existing)
    if compress:
        _gzip_telemetry_files(telemetry_dir)


@contextlib.contextmanager
def _worker_heartbeat(
    store: QueueStore,
    *,
    worker_id: str,
    current_job: str,
    interval_s: float,
) -> Iterator[None]:
    """Runner çağrısı sürerken daemon thread ile işçi kalp atışını tazeler.

    Thread her ``interval_s`` saniyede kendi SQLite bağlantısını
    (``QueueStore(store.path)``) açıp ``touch_worker`` çağırır ve kapatır;
    sayaçlara dokunmaz. Thread içi hatalar yutulur, sonraki atışta yeniden
    denenir. ``interval_s <= 0`` ya da ``:memory:`` kuyrukta thread başlamaz.
    """
    if interval_s <= 0 or str(store.path) == ":memory:":
        yield
        return
    stop = threading.Event()
    store_path = store.path

    def _loop() -> None:
        while not stop.wait(interval_s):
            # Kalp atışı hatası işçiyi düşürmez; sonraki atışta yeniden denenir.
            with contextlib.suppress(Exception), QueueStore(store_path, timeout_s=2.0) as hb_store:
                hb_store.touch_worker(
                    worker_id,
                    status="running",
                    current_job=current_job,
                    now=time.time(),
                )

    thread = threading.Thread(target=_loop, name=f"heartbeat-{worker_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def _lease_renew_interval(lease_s: float) -> float:
    """Lease yenileme aralığı: ``lease_s``'ten kesin kısa (``lease_s / 3``, en az 0,05 sn)."""
    lease = float(lease_s)
    if not math.isfinite(lease) or lease <= 0.0:
        return 0.0
    return min(max(0.05, lease / 3.0), lease * 0.5)


@contextlib.contextmanager
def _worker_lease_renew(
    store: QueueStore,
    *,
    worker_id: str,
    job_ids: Sequence[int],
    lease_token: str,
    lease_s: float,
    clock: Callable[[], float],
    interval_s: float | None = None,
) -> Iterator[None]:
    """Runner çağrısı sürerken daemon thread ile aktif işlerin lease'ini yeniler.

    Her ``interval_s`` (varsayılan ``lease_s / 3``) saniyede kendi SQLite
    bağlantısını (``QueueStore(store.path, timeout_s=2.0)``) açıp
    ``renew_lease(job_ids, lease_token=..., lease_s=..., now=clock())`` çağırır
    ve kapatır; thread içi hatalar yutulur, sonraki atışta yeniden denenir.
    Kalp atışı thread'inden bağımsızdır: ``heartbeat_interval_s <= 0`` olsa da
    çalışır. ``:memory:`` kuyrukta ya da boş hedefte thread başlamaz.
    """
    ids = [int(job_id) for job_id in job_ids]
    if not ids or not str(lease_token) or str(store.path) == ":memory:":
        yield
        return
    lease = float(lease_s)
    interval = _lease_renew_interval(lease) if interval_s is None else float(interval_s)
    if interval <= 0.0 or not math.isfinite(interval):
        yield
        return
    stop = threading.Event()
    store_path = store.path

    def _loop() -> None:
        while not stop.wait(interval):
            # Lease yenileme hatası işçiyi düşürmez; sonraki atışta yeniden denenir.
            with contextlib.suppress(Exception), QueueStore(store_path, timeout_s=2.0) as lease_store:
                lease_store.renew_lease(
                    ids, lease_token=lease_token, lease_s=lease, now=clock()
                )

    thread = threading.Thread(target=_loop, name=f"lease-renew-{worker_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def _runner_accepts_param(runner: Any, name: str) -> bool:
    """``runner.run`` imzası ``name`` parametresini ya da ``**kwargs`` kabul ediyor mu?

    Eski sahte runner'ların imzasına dokunmamak için bir kez kontrol edilir:
    yalnız kabul eden runner'a ``name=`` anahtar sözcüğü gönderilir.
    """
    run_fn = getattr(runner, "run", None)
    if not callable(run_fn):
        return False
    try:
        signature = inspect.signature(run_fn)
    except (TypeError, ValueError):  # pragma: no cover — imza okunamayan çağrılabilir
        return False
    if name in signature.parameters:
        return True
    return any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values()
    )


def _runner_accepts_cancel_dir(runner: Any) -> bool:
    """``runner.run`` imzası ``cancel_dir`` parametresi ya da ``**kwargs`` kabul ediyor mu?

    Eski sahte runner'ların imzasına dokunmamak için bir kez kontrol edilir:
    yalnız kabul eden runner'a ``cancel_dir=`` gönderilir.
    """
    return _runner_accepts_param(runner, "cancel_dir")


def _runner_accepts_aircraft_def(runner: Any) -> bool:
    """``runner.run`` imzası ``aircraft_def`` parametresi ya da ``**kwargs`` kabul ediyor mu?

    Eski (``aircraft_def`` tanımayan) sahte runner'lara gönderilmez; kabul
    eden runner'a ``_process_group`` partinin ``def_bundle.aircraft_def``
    değerini ``aircraft_def=`` anahtar sözcüğüyle geçirir.
    """
    return _runner_accepts_param(runner, "aircraft_def")


def _write_cancel_marker(cancel_dir: Path, scenario_id: str) -> Path:
    """``cancel_dir/<safe_name(scenario_id)>.cancel`` işaretini atomik yazar (tmp + replace)."""
    base = safe_name(scenario_id)
    target = cancel_dir / f"{base}.cancel"
    tmp = cancel_dir / f".{base}.{threading.get_ident()}.cancel.tmp"
    tmp.write_text("cancel\n", encoding="utf-8")
    tmp.replace(target)
    return target


@contextlib.contextmanager
def _worker_cancel_watch(
    store: QueueStore,
    *,
    worker_id: str,
    cancel_dir: Path,
    targets: dict[int, str],
    interval_s: float,
) -> Iterator[None]:
    """Runner çağrısı sürerken parça-içi kooperatif iptal gözcüsü (daemon thread).

    Her ``interval_s`` saniyede kendi SQLite bağlantısıyla
    (``QueueStore(store.path, timeout_s=2.0)``) ``targets`` içindeki aktif
    işler için ``is_cancel_requested`` sorar; istenmişse
    ``<cancel_dir>/<safe_name(scenario_id)>.cancel`` işaretini atomik yazar.
    Thread içi hatalar yutulur, sonraki atışta yeniden denenir. ``interval_s <= 0``,
    boş hedef ya da ``:memory:`` kuyrukta thread başlamaz.
    """
    if interval_s <= 0.0 or not targets or str(store.path) == ":memory:":
        yield
        return
    stop = threading.Event()
    store_path = store.path
    pending_targets = dict(targets)
    marked: set[int] = set()

    def _loop() -> None:
        while not stop.wait(interval_s):
            # Gözcü hatası işçiyi düşürmez; sonraki atışta yeniden denenir.
            with contextlib.suppress(Exception), QueueStore(store_path, timeout_s=2.0) as watch:
                for job_id, scenario_id in pending_targets.items():
                    if job_id in marked:
                        continue
                    if watch.is_cancel_requested(job_id):
                        _write_cancel_marker(cancel_dir, scenario_id)
                        marked.add(job_id)

    thread = threading.Thread(target=_loop, name=f"cancel-watch-{worker_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def _cleanup_cancel_dir(cancel_dir: Path | None) -> None:
    """Parça sonunda yalnız bu işçi/parçaya ait iptal dizinini temizler; hatalar yutulur.

    Dizin ``runs/<batch>/cancel/<işçi>-<sıra>-cancel`` biçimindedir; kendi
    dizini silindikten sonra üst ``cancel`` dizini boş kaldıysa o da kaldırılır
    (başka işçinin alt dizini varsa ``rmdir`` başarısız olur ve yutulur).
    """
    if cancel_dir is None:
        return
    try:
        if cancel_dir.is_dir():
            for entry in cancel_dir.iterdir():
                try:
                    if entry.is_dir() and not entry.is_symlink():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
                except OSError:
                    continue
        cancel_dir.rmdir()
    except OSError:
        pass
    parent = cancel_dir.parent
    if parent.name == "cancel" and parent != cancel_dir:
        with contextlib.suppress(OSError):
            parent.rmdir()


def _prune_telemetry_once(
    runs_root: Path,
    *,
    days: float,
    now: float,
    worker_id: str,
    notify: Callable[[str], None],
) -> None:
    """Otomatik telemetri yaş politikasını bir kez uygular; hatalar yutulur.

    ``engine.tools.prune_telemetry(..., dry_run=False)`` çağrılır (döngüsel
    import olmaması için tembel import). Dosya silindiyse ilerleme satırı
    basılır: ``telemetri saklama: N dosya silindi · X MB``.
    """
    try:
        from engine.tools import prune_telemetry  # tembel: engine.tools worker'ı import eder

        result = prune_telemetry(
            runs_root, older_than_days=float(days), dry_run=False, now=float(now)
        )
    except Exception:  # noqa: BLE001 — saklama hatası worker'ı düşürmez
        return
    deleted = result.get("deleted") or []
    if not deleted:
        return
    freed_mb = float(result.get("freed_bytes", 0) or 0) / (1024.0 * 1024.0)
    notify(
        f"[{worker_id}] telemetri saklama: {len(deleted)} dosya silindi · {freed_mb:.3f} MB"
    )


def _process_group(
    store: QueueStore,
    *,
    runner: Any,
    worker_id: str,
    jobs: list[dict[str, Any]],
    batch: dict[str, Any],
    runs_root: Path,
    telemetry: bool,
    lease_s: float,
    retry_delay_s: float,
    clock: Callable[[], float],
    telemetry_mode: str | None = None,
    telemetry_first_n: int = 1,
    telemetry_gzip: bool = False,
    heartbeat_interval_s: float = 0.0,
    retry_max_delay_s: float = DEFAULT_RETRY_MAX_DELAY_S,
    isolate_runner_errors: bool = True,
    cancel_poll_s: float = 0.0,
    chunk_seq: int = 0,
    notify: Callable[[str], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Aynı partiden bir iş grubunu koşar ve sonuçları kuyruğa yazar.

    Tekrar gecikmesi her iş için ``_retry_backoff(retry_delay_s,
    retry_max_delay_s, attempts)`` ile hesaplanır. ``isolate_runner_errors``
    ``True`` iken runner istisnası chunk içinde bisect edilerek zehir senaryo
    izole edilir (``_run_isolated``); ``False`` iken grup istisnası eski
    davranışla tüm işleri yeniden dener. Dönüşteki ``error`` alanı tekil
    hatalar varsa ilk hata metni (``"<Tür>: <mesaj>"``), yoksa ``None``; grup
    düzeyi istisnada (``isolate_runner_errors=False``) istisna metnidir.

    Koşum sürerken ``_worker_lease_renew`` thread'i aktif işlerin lease'ini
    ``lease_s / 3`` aralıkla yeniler (``heartbeat_interval_s <= 0`` olsa da).
    ``store.complete``/``fail``/``cancel_running`` çağrıları geçici
    ``sqlite3.Error`` için ``_retry_db`` ile kısa backoff'lu denenir; kalıcı
    hatada ``notify`` ile uyarı loglanır ve iş atlanır (işçi düşmez).

    ``cancel_poll_s > 0`` iken ``runs/<batch>/cancel/<işçi>-<sıra>-cancel``
    alt dizini oluşturulur ve runner çağrısı boyunca iptal gözcüsü thread'i
    iptal istenen işler için ``<safe_name(scenario_id)>.cancel`` işareti
    yazar; ``cancel_dir`` kabul eden runner'a bu alt dizin geçirilir. Parça
    bitince yalnız bu alt dizin (ve boş kalan üst ``cancel``) temizlenir.
    """
    mode = _resolve_telemetry_mode(telemetry, telemetry_mode)
    batch_id = str(batch["batch_id"])
    bundle = normalize_def_bundle(batch["def_bundle"])
    autopilot_def = bundle["autopilot_def"]
    options = bundle["options"]
    lease_token = str(jobs[0]["lease_token"])
    batch_run_dir = runs_root / safe_name(batch_id)
    telemetry_dir = (batch_run_dir / "telemetry") if mode != "none" else None
    pre_existing: set[Path] = set()
    if telemetry_dir is not None:
        telemetry_dir.mkdir(parents=True, exist_ok=True)
        pre_existing = _telemetry_snapshot(telemetry_dir)
    started = clock()
    done = failed = canceled = 0
    outcomes: list[tuple[str, str | None, bool]] = []

    def _log(message: str) -> None:
        if notify is not None:
            with contextlib.suppress(Exception):
                notify(message)

    def _db_warn(label: str, exc: BaseException) -> None:
        _log(f"[{worker_id}] uyarı: {label}: {type(exc).__name__}: {exc}")

    def _safe_call(label: str, fn: Callable[[], Any], default: Any = None) -> Any:
        """DB çağrısını kısa backoff'la dener; kalıcı hatada loglayıp default döner."""
        try:
            return _retry_db(fn, sleep=sleep)
        except sqlite3.Error as exc:
            _db_warn(label, exc)
            return default

    # Kooperatif iptal: runner'a girmeden önce iptal istenmiş işleri kapat.
    active_jobs: list[dict[str, Any]] = []
    for job in jobs:
        job_id = int(job["id"])
        cancel_requested = bool(
            _safe_call(
                f"iş {job_id} iptal isteği okunamadı",
                lambda jid=job_id: store.is_cancel_requested(jid),
                False,
            )
        )
        if cancel_requested:
            _safe_call(
                f"iş {job_id} iptal edilemedi",
                lambda jid=job_id: store.cancel_running(jid, lease_token=lease_token, now=clock()),
            )
            if telemetry_dir is not None:
                _discard_telemetry(telemetry_dir, str(job["scenario_id"]))
            canceled += 1
        else:
            active_jobs.append(job)
    if not active_jobs:
        _apply_telemetry_policy(
            telemetry_dir,
            mode=mode,
            first_n=telemetry_first_n,
            compress=telemetry_gzip,
            outcomes=outcomes,
            existing=pre_existing,
        )
        return {
            "done": 0,
            "failed": 0,
            "canceled": canceled,
            "elapsed_s": clock() - started,
            "error": None,
        }

    job_ids = [int(j["id"]) for j in active_jobs]
    scenarios = [j["scenario"] for j in active_jobs]
    # Uzun parça koşumunda lease dolmasın: koşumdan hemen önce uzat.
    _safe_call(
        "lease yenilenemedi",
        lambda: store.renew_lease(
            job_ids, lease_token=lease_token, lease_s=lease_s, now=clock()
        ),
    )
    current_job = f"{batch_id}:{len(jobs)} iş"
    cancel_dir: Path | None = None
    if cancel_poll_s > 0.0:
        # İşçi/parça başına ayrı alt dizin: biten işçi diğerinin işaretlerini silmez.
        cancel_dir = batch_run_dir / "cancel" / f"{safe_name(worker_id)}-{int(chunk_seq)}-cancel"
        with contextlib.suppress(OSError):
            cancel_dir.mkdir(parents=True, exist_ok=True)
    run_cancel_dir = (
        cancel_dir if cancel_dir is not None and _runner_accepts_cancel_dir(runner) else None
    )
    # Tanım-bazlı model (B1): bundle'daki aircraft_def yalnız kabul eden
    # runner'a geçer (eski sahte runner imzaları bozulmaz).
    run_aircraft_def = (
        bundle["aircraft_def"] if _runner_accepts_aircraft_def(runner) else None
    )
    cancel_targets = {int(job["id"]): str(job["scenario_id"]) for job in active_jobs}
    try:
        try:
            with contextlib.ExitStack() as stack:
                stack.enter_context(
                    _worker_heartbeat(
                        store,
                        worker_id=worker_id,
                        current_job=current_job,
                        interval_s=float(heartbeat_interval_s),
                    )
                )
                stack.enter_context(
                    _worker_lease_renew(
                        store,
                        worker_id=worker_id,
                        job_ids=job_ids,
                        lease_token=lease_token,
                        lease_s=lease_s,
                        clock=clock,
                    )
                )
                if cancel_dir is not None:
                    stack.enter_context(
                        _worker_cancel_watch(
                            store,
                            worker_id=worker_id,
                            cancel_dir=cancel_dir,
                            targets=cancel_targets,
                            interval_s=float(cancel_poll_s),
                        )
                    )
                summaries, isolated_errors = _run_isolated(
                    runner,
                    scenarios,
                    "",
                    autopilot_def,
                    telemetry_dir=telemetry_dir,
                    use_twin_commands=bool(options["use_twin_commands"]),
                    cruise_speedup=float(options["cruise_speedup"]),
                    cancel_dir=run_cancel_dir,
                    aircraft_def=run_aircraft_def,
                    isolate=bool(isolate_runner_errors),
                )
        finally:
            _cleanup_cancel_dir(cancel_dir)
    except Exception as exc:  # noqa: BLE001 — isolate=False: parça hatası işleri dener
        error_text = f"runner hatası: {type(exc).__name__}: {exc}"
        for job in active_jobs:
            job_id = int(job["id"])
            is_cancel = bool(
                _safe_call(
                    f"iş {job_id} iptal isteği okunamadı",
                    lambda jid=job_id: store.is_cancel_requested(jid),
                    False,
                )
            )
            if is_cancel:
                _safe_call(
                    f"iş {job_id} iptal edilemedi",
                    lambda jid=job_id: store.cancel_running(
                        jid, lease_token=lease_token, now=clock()
                    ),
                )
                if telemetry_dir is not None:
                    _discard_telemetry(telemetry_dir, str(job["scenario_id"]))
                canceled += 1
                continue
            _safe_call(
                f"iş {job_id} başarısız işaretlenemedi",
                lambda j=job, msg=error_text: store.fail(
                    int(j["id"]),
                    lease_token=lease_token,
                    error=msg,
                    retry=True,
                    retry_delay_s=_retry_delay_for(j, retry_delay_s, retry_max_delay_s),
                    now=clock(),
                ),
            )
            failed += 1
        _apply_telemetry_policy(
            telemetry_dir,
            mode=mode,
            first_n=telemetry_first_n,
            compress=telemetry_gzip,
            outcomes=outcomes,
            existing=pre_existing,
        )
        return {
            "done": 0,
            "failed": failed,
            "canceled": canceled,
            "elapsed_s": clock() - started,
            "error": str(exc),
        }

    elapsed = clock() - started
    by_id: dict[str, dict[str, Any]] = {}
    if isinstance(summaries, Sequence):
        for summary in summaries:
            if isinstance(summary, dict) and isinstance(summary.get("scenario_id"), str):
                by_id[str(summary["scenario_id"])] = summary
    first_error: str | None = None
    for job in active_jobs:
        job_id = int(job["id"])
        sid = str(job["scenario_id"])
        summary = by_id.get(sid)
        raw_outcome = summary.get("outcome") if isinstance(summary, dict) else None
        outcome_for_telemetry = raw_outcome if isinstance(raw_outcome, str) else None
        infra_detected = _is_infra_failure(summary) if isinstance(summary, dict) else False
        # Kooperatif iptal: runner döndüyse iptal istenen iş için özet yazılmaz.
        cancel_requested = bool(
            _safe_call(
                f"iş {job_id} iptal isteği okunamadı",
                lambda jid=job_id: store.is_cancel_requested(jid),
                False,
            )
        )
        if cancel_requested:
            _safe_call(
                f"iş {job_id} iptal edilemedi",
                lambda jid=job_id: store.cancel_running(jid, lease_token=lease_token, now=clock()),
            )
            if telemetry_dir is not None:
                _discard_telemetry(telemetry_dir, sid)
            canceled += 1
            outcomes.append((sid, outcome_for_telemetry, infra_detected))
            continue
        isolated_error = isolated_errors.get(sid)
        if isolated_error is not None:
            if first_error is None:
                first_error = isolated_error
            _safe_call(
                f"iş {job_id} başarısız işaretlenemedi",
                lambda j=job, err=isolated_error: store.fail(
                    int(j["id"]),
                    lease_token=lease_token,
                    error=f"runner hatası: {err}",
                    retry=True,
                    retry_delay_s=_retry_delay_for(j, retry_delay_s, retry_max_delay_s),
                    now=clock(),
                ),
            )
            failed += 1
            outcomes.append((sid, None, False))
            continue
        if summary is None:
            _safe_call(
                f"iş {job_id} başarısız işaretlenemedi",
                lambda j=job: store.fail(
                    int(j["id"]),
                    lease_token=lease_token,
                    error="runner bu senaryo için flight_summary döndürmedi",
                    retry=True,
                    retry_delay_s=_retry_delay_for(j, retry_delay_s, retry_max_delay_s),
                    now=clock(),
                ),
            )
            failed += 1
            outcomes.append((sid, None, False))
            continue
        try:
            _write_summary(batch_run_dir, sid, summary)
        except (OSError, ValueError, TypeError) as exc:
            _safe_call(
                f"iş {job_id} başarısız işaretlenemedi",
                lambda j=job, msg=str(exc): store.fail(
                    int(j["id"]),
                    lease_token=lease_token,
                    error=f"özet dosyası yazılamadı: {msg}",
                    retry=True,
                    retry_delay_s=_retry_delay_for(j, retry_delay_s, retry_max_delay_s),
                    now=clock(),
                ),
            )
            failed += 1
            outcomes.append((sid, outcome_for_telemetry, infra_detected))
            continue
        wall_s: float | None = None
        raw_wall = summary.get("wall_s")
        if isinstance(raw_wall, (int, float)) and not isinstance(raw_wall, bool):
            wall_s = float(raw_wall)
        elif len(active_jobs) == 1:
            wall_s = elapsed
        infra_failure = _is_infra_failure(summary)
        try:
            ok = _retry_db(
                lambda sm=summary, ws=wall_s, inf=infra_failure, jid=job_id: store.complete(
                    jid,
                    lease_token=lease_token,
                    summary=sm,
                    run_dir=str(batch_run_dir),
                    wall_s=ws,
                    now=clock(),
                    infra_failure=inf,
                ),
                sleep=sleep,
            )
        except (TypeError, ValueError) as exc:
            _safe_call(
                f"iş {job_id} başarısız işaretlenemedi",
                lambda j=job, msg=str(exc): store.fail(
                    int(j["id"]),
                    lease_token=lease_token,
                    error=f"geçersiz flight_summary: {msg}",
                    retry=False,
                    now=clock(),
                ),
            )
            failed += 1
            outcomes.append((sid, outcome_for_telemetry, infra_detected))
            continue
        except sqlite3.Error as exc:
            _db_warn(f"iş {job_id} tamamlanamadı (atlandı)", exc)
            failed += 1
            outcomes.append((sid, outcome_for_telemetry, infra_detected))
            if first_error is None:
                first_error = f"veritabanı hatası: {exc}"
            continue
        outcomes.append((sid, outcome_for_telemetry, infra_detected))
        if ok:
            done += 1
        else:
            failed += 1  # lease kaybedildi (iş başka işçiye geçmiş olabilir)
    _apply_telemetry_policy(
        telemetry_dir,
        mode=mode,
        first_n=telemetry_first_n,
        compress=telemetry_gzip,
        outcomes=outcomes,
        existing=pre_existing,
    )
    return {
        "done": done,
        "failed": failed,
        "canceled": canceled,
        "elapsed_s": elapsed,
        "error": first_error,
    }


def run_worker(
    store: QueueStore,
    *,
    worker_id: str | None = None,
    runner: Any = None,
    runner_factory: Callable[[], Any] | None = None,
    workers: int = 1,
    chunk: int = 10,
    poll_s: float = 1.0,
    once: bool = False,
    max_chunks: int = 0,
    idle_exit_s: float = 0.0,
    lease_s: float = 600.0,
    retry_delay_s: float = 5.0,
    runs_root: str | Path = DEFAULT_RUNS_ROOT,
    telemetry: bool = False,
    telemetry_mode: str | None = None,
    telemetry_first_n: int = 1,
    telemetry_gzip: bool = False,
    telemetry_retention_days: float = 0.0,
    telemetry_retention_interval_s: float = 3600.0,
    heartbeat_interval_s: float = 10.0,
    cancel_poll_s: float = 1.0,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] | None = None,
    host: str | None = None,
    aging_s: float = DEFAULT_AGING_S,
    retry_max_delay_s: float = DEFAULT_RETRY_MAX_DELAY_S,
    isolate_runner_errors: bool = True,
    pool_mode: str = "auto",
    progress_interval_s: float = 0.0,
    stop_file: str | Path | None = None,
    log_file: str | None = None,
) -> dict[str, Any]:
    """İşçi döngüsü: kuyruktan çek → koş → yaz; çıkış koşuluna kadar sürer.

    Args:
        store: Açık ``QueueStore``.
        worker_id: İşçi kimliği (varsayılan: ``w-<host>-<pid>-<4hex>``).
        runner / runner_factory: Koşumcu nesnesi (``.run(...)``) ya da onu üreten
            fabrika. Enjekte edilmişse o kullanılır ve ``pool_mode`` yok
            sayılır (testler / özel koşumcular).
        workers: Varsayılan runner'ın işçi süreç sayısı (havuz boyutu).
        chunk: Tek ``claim``'de sahiplenilecek en çok iş sayısı (parti başına
            ayrı koşulur).
        poll_s: Kuyruk boşken bekleme (saniye).
        once: Kuyruk boşalınca çık (drain-and-exit).
        max_chunks: En çok kaç parça koştuktan sonra çık (0 = sınırsız).
        idle_exit_s: Bu süre boyunca boş kalırsa çık (0 = kapalı).
        lease_s: Sahiplenilen işler için lease süresi (saniye).
        retry_delay_s: Başarısız işin ilk tekrar gecikmesi (saniye); sonraki
            denemelerde iki katına çıkar ve ``retry_max_delay_s`` ile sınırlanır
            (``<= 0`` → gecikme yok).
        runs_root: Koşum çıktı kökü (``runs_root/<batch_id>/summaries/…``).
        telemetry: Eski bayrak; ``telemetry_mode`` verilmezse ``True`` → ``"all"``,
            ``False`` → ``"none"``.
        telemetry_mode: ``"all" | "failed" | "first" | "none"`` (``None`` →
            ``telemetry`` bayrağından türetilir; geçersiz değer ``ValueError``).
        telemetry_first_n: ``"first"`` kipinde saklanacak ilk iş sayısı.
        telemetry_gzip: ``True`` → kalan telemetri ``.csv`` dosyaları
            ``<ad>.csv.gz`` yapılır (orijinal ``.csv`` silinir).
        telemetry_retention_days: ``> 0`` ise worker başlarken bir kez ve
            boş döngüde her ``telemetry_retention_interval_s`` saniyede
            ``engine.tools.prune_telemetry(runs_root, older_than_days=…,
            dry_run=False, now=clock())`` çağrılır (``0`` = kapalı).
        telemetry_retention_interval_s: Otomatik telemetri temizliği aralığı
            (saniye, varsayılan 3600); ``<= 0`` → yalnız başlangıçta bir kez.
        heartbeat_interval_s: Uzun runner çağrısı sırasında daemon kalp atışı
            thread'inin aralığı (saniye); ``<= 0`` kapatır.
        cancel_poll_s: Parça-içi kooperatif iptal gözcüsü yoklama aralığı
            (saniye, varsayılan 1.0); ``<= 0`` → gözcü kapalı (iptal yalnız
            runner dönünce uygulanır).
        clock, sleep, progress, host: Test/gözlem enjeksiyonu.
        aging_s: ``claim`` yaşlanma penceresi (saniye): yaşlı iş her
            ``aging_s`` saniyede +1 etkin öncelik kazanır; ``<= 0`` → eski sıra
            (``priority DESC, id ASC``).
        retry_max_delay_s: Üstel geri çekilme üst sınırı (saniye): iş başına
            gecikme ``min(retry_max_delay_s, retry_delay_s * 2 ** (attempts - 1))``;
            ``<= 0`` → üst sınır yok (sınırsız).
        isolate_runner_errors: ``True`` (varsayılan) → chunk-içi bisect: runner
            istisnası gruptaki diğer senaryoları düşürmez, zehir senaryo tekil
            çağrıda izole edilip yeniden denenir. ``False`` → eski davranış
            (grup istisnası tüm işleri yeniden dener).
        pool_mode: ``"auto"`` (varsayılan: ``workers > 1`` → kalıcı
            ``_PersistentPoolRunner``, ``workers == 1`` → süreç içi seri
            ``Tier1Runner``) | ``"persistent"`` (kalıcı havuz) |
            ``"per_chunk"`` (eski ``Tier1Runner(workers)``). Geçersiz değer
            ``ValueError``. ``runner``/``runner_factory`` enjekte edilmişse yok
            sayılır.
        progress_interval_s: ``> 0`` ise daemon thread her bu kadar saniyede
            ``[worker] ilerleme: parça N · tamam X · iptal Y · hata Z · iş/dk ·
            kuyrukta bekleyen P`` satırı basar (parça içinde ve boş beklemede;
            ``0`` = kapalı).
        stop_file: Dosya yolu; dosya belirdiğinde mevcut parça bitirilir ve
            döngü ``reason="stopped"`` ile temiz çıkar (boş beklemede de kontrol).
        log_file: İşçi bilgi amaçlı ``info`` alanına yazılır (dosyaya yazma
            CLI'da ``--log-file`` ile yapılır).

    Returns:
        ``{"worker_id", "chunks", "jobs_done", "jobs_canceled", "jobs_failed",
        "reason", "started_at", "finished_at"}``. ``reason``: ``drained``,
        ``max_chunks``, ``idle_exit``, ``stopped``, ``interrupted``, ``db_error``.
    """
    if chunk < 1:
        raise ValueError("chunk ≥ 1 olmalı")
    if runner is not None and runner_factory is not None:
        raise ValueError("runner ile runner_factory birlikte verilemez")
    if pool_mode not in POOL_MODES:
        raise ValueError(f"geçersiz pool_mode: {pool_mode!r} (izinli: {list(POOL_MODES)})")
    if not math.isfinite(float(lease_s)) or float(lease_s) <= 0.0:
        raise ValueError(f"lease_s sonlu ve > 0 olmalı: {lease_s}")
    if not math.isfinite(float(progress_interval_s)) or float(progress_interval_s) < 0.0:
        raise ValueError(f"progress_interval_s sonlu ve >= 0 olmalı: {progress_interval_s}")
    mode = _resolve_telemetry_mode(telemetry, telemetry_mode)
    if runner is not None:
        pass  # enjekte runner kullanılır; pool_mode yok sayılır
    elif runner_factory is not None:
        runner = runner_factory()
    elif pool_mode == "persistent" or (pool_mode == "auto" and int(workers) > 1):
        runner = _PersistentPoolRunner(workers=workers)
    else:
        runner = default_runner_factory(workers)()
    runs_root_path = Path(runs_root)
    runs_root_path.mkdir(parents=True, exist_ok=True)
    host_name = host or socket.gethostname()
    started_at = clock()
    if worker_id is None:
        worker_id = f"w-{safe_name(host_name)}-{os.getpid()}-{secrets.token_hex(2)}"
    notify = progress if callable(progress) else (lambda _msg: None)
    retention_days = float(telemetry_retention_days)
    retention_interval = float(telemetry_retention_interval_s)
    store.register_worker(
        worker_id,
        pid=os.getpid(),
        host=host_name,
        info={
            "workers": int(workers),
            "chunk": int(chunk),
            "runs_root": str(runs_root_path),
            "telemetry": bool(telemetry),
            "telemetry_mode": mode,
            "telemetry_retention_days": retention_days,
            "telemetry_retention_interval_s": retention_interval,
            "heartbeat_interval_s": float(heartbeat_interval_s),
            "cancel_poll_s": float(cancel_poll_s),
            "aging_s": float(aging_s),
            "retry_max_delay_s": float(retry_max_delay_s),
            "isolate_runner_errors": bool(isolate_runner_errors),
            "pool_mode": pool_mode,
            "progress_interval_s": float(progress_interval_s),
            "stop_file": None if stop_file is None else str(stop_file),
            "log_file": None if log_file is None else str(log_file),
            "pid": os.getpid(),
        },
        now=started_at,
    )
    chunks = 0
    jobs_done = 0
    jobs_canceled = 0
    jobs_failed = 0
    reason = "max_chunks"
    idle_since: float | None = None
    batch_cache: dict[str, dict[str, Any]] = {}
    migration_note = getattr(store, "migration_note", None)
    if migration_note:
        notify(f"[{worker_id}] Kuyruk {migration_note} yükseltildi")
    notify(
        f"[{worker_id}] motor başladı · kuyruk={store.path} · workers={workers} · "
        f"chunk={chunk} · once={once} · telemetri={mode}"
    )
    # Otomatik telemetri yaş politikası: başlangıçta bir kez, sonra boş döngüde.
    last_retention: float | None = None
    if retention_days > 0.0:
        last_retention = clock()
        _prune_telemetry_once(
            runs_root_path,
            days=retention_days,
            now=last_retention,
            worker_id=worker_id,
            notify=notify,
        )
    stop_path = Path(stop_file) if stop_file else None
    progress_every = float(progress_interval_s)
    progress_stop = threading.Event()
    progress_thread: threading.Thread | None = None

    def _stop_requested() -> bool:
        if stop_path is None:
            return False
        try:
            return stop_path.exists()
        except OSError:
            return False

    def _pending_count() -> int | None:
        """Salt-okur kısa bağlantıyla bekleyen iş sayısı (yazıcıyı kilitlemeden)."""
        if str(store.path) == ":memory:":
            return None
        try:
            uri = store.path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=0.2)
            try:
                row = conn.execute(
                    "SELECT COUNT(*) FROM jobs WHERE status = 'pending'"
                ).fetchone()
                return int(row[0]) if row is not None else None
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 — ilerleme satırı işçiyi düşürmez
            return None

    def _emit_progress() -> None:
        try:
            # Sayaçları önce yakala: bekleyen sayısı sorgusu gecikse bile satır o anki
            # parça/sayaç değerlerini gösterir.
            chunks_now = chunks
            done_now = jobs_done
            canceled_now = jobs_canceled
            failed_now = jobs_failed
            processed = done_now + canceled_now + failed_now
            elapsed_min = max(0.0, (clock() - started_at) / 60.0)
            rate = processed / elapsed_min if processed and elapsed_min > 0.0 else 0.0
            pending = _pending_count()
            pending_text = "?" if pending is None else str(pending)
            notify(
                f"[{worker_id}] ilerleme: parça {chunks_now} · tamam {done_now} · "
                f"iptal {canceled_now} · hata {failed_now} · {rate:.1f} iş/dk · "
                f"kuyrukta bekleyen {pending_text}"
            )
        except Exception:  # noqa: BLE001 — ilerleme satırı işçiyi düşürmez
            return

    if progress_every > 0.0:

        def _progress_loop() -> None:
            while not progress_stop.wait(progress_every):
                _emit_progress()

        progress_thread = threading.Thread(
            target=_progress_loop, name=f"progress-{worker_id}", daemon=True
        )
        progress_thread.start()

    def _db_quiet(label: str, fn: Callable[[], Any]) -> Any:
        """Kalp atışı gibi yardımcı DB çağrıları: kısa retry, kalıcı hatada uyarı logla."""
        try:
            return _retry_db(fn, sleep=sleep)
        except sqlite3.Error as exc:
            notify(f"[{worker_id}] uyarı: {label}: {type(exc).__name__}: {exc}")
            return None

    try:
        try:
            while True:
                if _stop_requested():
                    reason = "stopped"
                    break
                if max_chunks and chunks >= max_chunks:
                    reason = "max_chunks"
                    break
                jobs = _retry_db(
                    lambda: store.claim(
                        limit=chunk, worker_id=worker_id, lease_s=lease_s, now=clock(),
                        aging_s=aging_s,
                    ),
                    sleep=sleep,
                )
                if not jobs:
                    _db_quiet(
                        "kalp atışı yazılamadı (boşta)",
                        lambda c=chunks, d=jobs_done, f=jobs_failed: store.heartbeat_worker(
                            worker_id,
                            status="idle",
                            chunks_done=c,
                            jobs_done=d,
                            jobs_failed=f,
                            now=clock(),
                        ),
                    )
                    now = clock()
                    if (
                        retention_days > 0.0
                        and last_retention is not None
                        and retention_interval > 0.0
                        and (now - last_retention) >= retention_interval
                    ):
                        last_retention = now
                        _prune_telemetry_once(
                            runs_root_path,
                            days=retention_days,
                            now=now,
                            worker_id=worker_id,
                            notify=notify,
                        )
                    if once:
                        # Gecikmeli (retry_delay) bekleyen işler varsa kuyruk boş değildir.
                        pending = _retry_db(
                            lambda ts=now: store.stats(now=ts)["counts"]["pending"], sleep=sleep
                        )
                        if pending == 0:
                            reason = "drained"
                            break
                    else:
                        if idle_since is None:
                            idle_since = now
                        if idle_exit_s > 0 and (now - idle_since) >= idle_exit_s:
                            reason = "idle_exit"
                            break
                    sleep(max(0.0, float(poll_s)))
                    if _stop_requested():
                        reason = "stopped"
                        break
                    continue
                idle_since = None
                # Partiye göre grupla (tanımlar parti başınadır; sıra korunur).
                groups: dict[str, list[dict[str, Any]]] = {}
                for job in jobs:
                    groups.setdefault(str(job["batch_id"]), []).append(job)
                current_job_text = f"{jobs[0]['batch_id']}:{len(jobs)} iş"
                _db_quiet(
                    "kalp atışı yazılamadı (çalışıyor)",
                    lambda c=chunks, d=jobs_done, f=jobs_failed, cur=current_job_text: (
                        store.heartbeat_worker(
                            worker_id,
                            status="running",
                            current_job=cur,
                            chunks_done=c,
                            jobs_done=d,
                            jobs_failed=f,
                            now=clock(),
                        )
                    ),
                )
                chunk_started = clock()
                for batch_id, group in groups.items():
                    batch = batch_cache.get(batch_id)
                    if batch is None:
                        batch = _retry_db(
                            lambda bid=batch_id: store.get_batch(bid), sleep=sleep
                        )
                        if batch is None:
                            for job in group:
                                _db_quiet(
                                    "parti bulunamadı işi başarısız işaretlenemedi",
                                    lambda j=job, bid=batch_id: store.fail(
                                        int(j["id"]),
                                        lease_token=str(j["lease_token"]),
                                        error=f"parti bulunamadı: {bid}",
                                        retry=False,
                                        now=clock(),
                                    ),
                                )
                                jobs_failed += 1
                            continue
                        batch_cache[batch_id] = batch
                    result = _process_group(
                        store,
                        runner=runner,
                        worker_id=worker_id,
                        jobs=group,
                        batch=batch,
                        runs_root=runs_root_path,
                        telemetry=telemetry,
                        lease_s=lease_s,
                        retry_delay_s=retry_delay_s,
                        clock=clock,
                        telemetry_mode=mode,
                        telemetry_first_n=int(telemetry_first_n),
                        telemetry_gzip=bool(telemetry_gzip),
                        heartbeat_interval_s=float(heartbeat_interval_s),
                        retry_max_delay_s=float(retry_max_delay_s),
                        isolate_runner_errors=bool(isolate_runner_errors),
                        cancel_poll_s=float(cancel_poll_s),
                        chunk_seq=chunks + 1,
                        notify=notify,
                        sleep=sleep,
                    )
                    jobs_done += int(result["done"])
                    jobs_canceled += int(result["canceled"])
                    jobs_failed += int(result["failed"])
                    note = f" · HATA: {result['error']}" if result["error"] else ""
                    notify(
                        f"[{worker_id}] parti {batch_id}: {len(group)} iş → "
                        f"{result['done']} tamam, {result['canceled']} iptal, "
                        f"{result['failed']} hata·tekrar ({result['elapsed_s']:.1f} sn){note}"
                    )
                chunks += 1
                _db_quiet(
                    "kalp atışı yazılamadı (parça sonu)",
                    lambda c=chunks, d=jobs_done, f=jobs_failed: store.heartbeat_worker(
                        worker_id,
                        status="idle",
                        chunks_done=c,
                        jobs_done=d,
                        jobs_failed=f,
                        now=clock(),
                    ),
                )
                notify(
                    f"[{worker_id}] parça #{chunks}: {len(jobs)} iş · "
                    f"{clock() - chunk_started:.1f} sn · "
                    f"toplam {jobs_done} tamam / {jobs_canceled} iptal / {jobs_failed} hata"
                )
        except sqlite3.Error as exc:
            reason = "db_error"
            notify(
                f"[{worker_id}] uyarı: kuyruk hatası: {type(exc).__name__}: {exc} · "
                "işçi durduruluyor"
            )
    except KeyboardInterrupt:  # pragma: no cover — CLI kullanıcı kesmesi
        reason = "interrupted"
    finally:
        progress_stop.set()
        if progress_thread is not None:
            progress_thread.join(timeout=2.0)
        try:
            _retry_db(lambda: store.stop_worker(worker_id, now=clock()), sleep=sleep)
        except sqlite3.Error as exc:
            notify(
                f"[{worker_id}] uyarı: işçi durumu yazılamadı: {type(exc).__name__}: {exc}"
            )
        close_runner = getattr(runner, "close", None)
        if callable(close_runner):
            close_runner()
    finished_at = clock()
    notify(
        f"[{worker_id}] motor durdu ({reason}) · parça {chunks} · tamam {jobs_done} · "
        f"iptal {jobs_canceled} · hata {jobs_failed}"
    )
    return {
        "worker_id": worker_id,
        "chunks": chunks,
        "jobs_done": jobs_done,
        "jobs_canceled": jobs_canceled,
        "jobs_failed": jobs_failed,
        "reason": reason,
        "started_at": started_at,
        "finished_at": finished_at,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m engine.worker",
        description="W6 motor işçisi: tek kuyruktan senaryo çekip gerçek JSBSim uçuşuyla koşar.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_package_version()}")
    parser.add_argument(
        "--queue",
        default=env_queue_default(),
        help=(
            "kuyruk SQLite dosyası (varsayılan: EVO_QUEUE ortam değişkeni ya da "
            f"{DEFAULT_QUEUE_PATH})"
        ),
    )
    parser.add_argument("--workers", type=int, default=5, help="Tier-1 işçi süreç sayısı (varsayılan 5)")
    parser.add_argument("--chunk", type=int, default=10, help="tek claim'de iş sayısı (varsayılan 10)")
    parser.add_argument("--poll", type=float, default=1.0, help="kuyruk boşken bekleme sn (varsayılan 1.0)")
    parser.add_argument("--lease", type=float, default=600.0, help="iş lease süresi sn (varsayılan 600)")
    parser.add_argument(
        "--retry-delay",
        type=float,
        default=5.0,
        help="başarısız işin ilk tekrar beklemesi sn (her denemede iki katı, --retry-max-delay sınırı)",
    )
    parser.add_argument(
        "--retry-max-delay",
        type=float,
        default=DEFAULT_RETRY_MAX_DELAY_S,
        metavar="S",
        help="üstel geri çekilme üst sınırı sn (varsayılan 300; <=0 sınırsız)",
    )
    parser.add_argument(
        "--aging",
        type=float,
        default=DEFAULT_AGING_S,
        metavar="S",
        help="adalet/yaşlanma penceresi sn: her S sn'de +1 etkin öncelik (varsayılan 3600; <=0 kapalı)",
    )
    parser.add_argument(
        "--no-isolate",
        action="store_true",
        help="chunk-içi bisect retry kapalı: runner istisnası gruptaki tüm işleri yeniden dener",
    )
    parser.add_argument(
        "--pool-mode",
        choices=POOL_MODES,
        default="auto",
        help="işçi havuzu: auto (workers>1 kalıcı havuz) / persistent / per_chunk (varsayılan auto)",
    )
    parser.add_argument(
        "--runs-dir",
        default=env_runs_default(),
        help=(
            "koşum çıktı kökü (varsayılan: EVO_RUNS_DIR ortam değişkeni ya da "
            f"{DEFAULT_RUNS_ROOT})"
        ),
    )
    parser.add_argument(
        "--telemetry", action="store_true", help="100 Hz telemetri CSV'lerini de yaz (mode=all)"
    )
    parser.add_argument(
        "--telemetry-mode",
        choices=TELEMETRY_MODES,
        default="none",
        help="telemetri saklama kipi: all/failed/first/none (varsayılan none)",
    )
    parser.add_argument(
        "--telemetry-first",
        type=int,
        default=1,
        metavar="N",
        help="--telemetry-mode first için saklanacak ilk iş sayısı (varsayılan 1)",
    )
    parser.add_argument(
        "--telemetry-gzip", action="store_true", help="kalan telemetri CSV'lerini .csv.gz yap"
    )
    parser.add_argument(
        "--telemetry-retention-days",
        type=float,
        default=0.0,
        metavar="N",
        help="otomatik telemetri yaş temizliği: bu günden eski telemetriyi sil (varsayılan 0 = kapalı)",
    )
    parser.add_argument(
        "--telemetry-retention-interval",
        type=float,
        default=3600.0,
        metavar="S",
        help="otomatik telemetri temizliği aralığı sn (varsayılan 3600; <=0 yalnız başlangıçta)",
    )
    parser.add_argument(
        "--heartbeat-interval",
        type=float,
        default=10.0,
        metavar="S",
        help="uzun koşumda işçi kalp atışı aralığı sn (varsayılan 10; <=0 kapalı)",
    )
    parser.add_argument(
        "--cancel-poll",
        type=float,
        default=1.0,
        metavar="S",
        help="parça-içi iptal gözcüsü yoklama aralığı sn (varsayılan 1.0; <=0 kapalı)",
    )
    parser.add_argument(
        "--progress-interval",
        type=float,
        default=0.0,
        metavar="S",
        help=(
            "periyodik ilerleme satırı aralığı sn (varsayılan 0 = kapalı; parça içinde ve"
            " beklemede basılır)"
        ),
    )
    parser.add_argument(
        "--log-file",
        default=None,
        metavar="PATH",
        help="tüm işçi çıktılarını ve hata satırlarını bu dosyaya da yaz (ekran aynen sürer)",
    )
    parser.add_argument(
        "--stop-file",
        default=None,
        metavar="PATH",
        help="dosya belirdiğinde mevcut parçayı bitirip temiz çık (reason=stopped, çıkış 0)",
    )
    parser.add_argument("--once", action="store_true", help="kuyruk boşalınca çık (drain-and-exit)")
    parser.add_argument(
        "--max-chunks",
        type=int,
        default=None,
        help="en çok parça sayısı (verilmezse sınırsız; verilirse en az 1)",
    )
    parser.add_argument("--idle-exit", type=float, default=0.0, help="sn cinsinden boşta kalma sonrası çık (0 = kapalı)")
    parser.add_argument("--worker-id", default=None, help="işçi kimliği (varsayılan otomatik)")
    parser.add_argument("--quiet", action="store_true", help="ilerleme satırlarını basma (log dosyası yine yazılır)")
    return parser


def _validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Worker CLI argümanlarını doğrular; geçersizse ``parser.error`` (rc 2)."""

    def _finite(value: float) -> bool:
        return math.isfinite(float(value))

    if args.workers < 1:
        parser.error("--workers en az 1 olmalı")
    if args.chunk < 1:
        parser.error("--chunk en az 1 olmalı")
    if not _finite(args.lease) or args.lease <= 0.0:
        parser.error("--lease sonlu ve > 0 olmalı")
    if not _finite(args.poll) or args.poll < 0.0:
        parser.error("--poll sonlu ve >= 0 olmalı")
    if not _finite(args.retry_delay) or args.retry_delay < 0.0:
        parser.error("--retry-delay sonlu ve >= 0 olmalı")
    if args.max_chunks is not None and args.max_chunks < 1:
        parser.error("--max-chunks en az 1 olmalı (verilmezse sınırsız)")
    if not _finite(args.retry_max_delay):
        parser.error("--retry-max-delay sonlu olmalı")
    if not _finite(args.aging):
        parser.error("--aging sonlu olmalı")
    if not _finite(args.idle_exit) or args.idle_exit < 0.0:
        parser.error("--idle-exit sonlu ve >= 0 olmalı")
    if not _finite(args.cancel_poll) or args.cancel_poll < 0.0:
        parser.error("--cancel-poll sonlu ve >= 0 olmalı")
    if not _finite(args.heartbeat_interval) or args.heartbeat_interval < 0.0:
        parser.error("--heartbeat-interval sonlu ve >= 0 olmalı")
    if not _finite(args.progress_interval) or args.progress_interval < 0.0:
        parser.error("--progress-interval sonlu ve >= 0 olmalı")
    if not _finite(args.telemetry_retention_days) or args.telemetry_retention_days < 0.0:
        parser.error("--telemetry-retention-days sonlu ve >= 0 olmalı")
    if not _finite(args.telemetry_retention_interval):
        parser.error("--telemetry-retention-interval sonlu olmalı")
    if args.telemetry_first < 0:
        parser.error("--telemetry-first >= 0 olmalı")


def main(argv: Sequence[str] | None = None) -> int:
    """CLI giriş noktası.

    Çıkış kodları: ``0`` başarı (``stopped``/``drained``/``max_chunks``/``idle_exit``
    dâhil), ``2`` kullanım/kuyruk/dosya hatası (``Hata: ...`` stderr), ``130``
    Ctrl+C (``KeyboardInterrupt``; ``run_worker`` ``reason="interrupted"`` döner).
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = _build_parser()
    args = parser.parse_args(argv)
    _validate_args(parser, args)

    log_handle: Any = None
    if args.log_file:
        try:
            log_path = Path(args.log_file)
            if str(log_path.parent) not in ("", "."):
                log_path.parent.mkdir(parents=True, exist_ok=True)
            log_handle = log_path.open("a", encoding="utf-8")
        except OSError as exc:
            print(f"Hata: günlük dosyası açılamadı: {exc}", file=sys.stderr)
            return 2

    def _write_log(line: str) -> None:
        if log_handle is not None:
            with contextlib.suppress(OSError):
                log_handle.write(line + "\n")
                log_handle.flush()

    def emit(line: str) -> None:
        _write_log(line)
        if not args.quiet:
            print(line, flush=True)

    def fail(message: str) -> int:
        print(message, file=sys.stderr)
        _write_log(message)
        return 2

    # Eski --telemetry bayrağı verilirse --telemetry-mode ne olursa olsun all kabul edilir.
    telemetry_mode = "all" if args.telemetry else str(args.telemetry_mode)
    max_chunks = 0 if args.max_chunks is None else int(args.max_chunks)
    store: QueueStore | None = None
    try:
        try:
            store = QueueStore(args.queue)
            result = run_worker(
                store,
                worker_id=args.worker_id,
                workers=int(args.workers),
                chunk=int(args.chunk),
                poll_s=float(args.poll),
                once=bool(args.once),
                max_chunks=max_chunks,
                idle_exit_s=float(args.idle_exit),
                lease_s=float(args.lease),
                retry_delay_s=float(args.retry_delay),
                runs_root=args.runs_dir,
                telemetry=bool(args.telemetry),
                telemetry_mode=telemetry_mode,
                telemetry_first_n=int(args.telemetry_first),
                telemetry_gzip=bool(args.telemetry_gzip),
                telemetry_retention_days=float(args.telemetry_retention_days),
                telemetry_retention_interval_s=float(args.telemetry_retention_interval),
                heartbeat_interval_s=float(args.heartbeat_interval),
                cancel_poll_s=float(args.cancel_poll),
                aging_s=float(args.aging),
                retry_max_delay_s=float(args.retry_max_delay),
                isolate_runner_errors=not bool(args.no_isolate),
                pool_mode=str(args.pool_mode),
                progress_interval_s=float(args.progress_interval),
                stop_file=args.stop_file,
                log_file=args.log_file,
                progress=emit,
            )
        except KeyboardInterrupt:
            return 130
        finally:
            if store is not None:
                with contextlib.suppress(Exception):
                    store.close()
        summary_line = (
            f"Özet: işçi {result['worker_id']} · parça {result['chunks']} · "
            f"tamam {result['jobs_done']} · iptal {result['jobs_canceled']} · "
            f"hata {result['jobs_failed']} · çıkış nedeni {result['reason']}"
        )
        _write_log(summary_line)
        if not args.quiet:
            print(summary_line)
        return 130 if result["reason"] == "interrupted" else 0
    except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
        return fail(f"Hata: {exc}")
    finally:
        if log_handle is not None:
            with contextlib.suppress(OSError):
                log_handle.close()


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
