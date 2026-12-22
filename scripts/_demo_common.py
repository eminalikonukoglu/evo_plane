"""W6/W6.3/W7 demo ve toplu koşu betiklerinin ortak yardımcıları.

``scripts/w6_demo.py``, ``scripts/w63_demo.py`` ve ``scripts/w7_batch.py``
arasında kopyalanan HTTP istemcisi, bekleme döngüleri, motor komut satırı
kurucusu, biçimleme ve özet adı yardımcılarını tek yerde toplar. Yalnız
stdlib kullanır; jsbsim import etmez (jsbsim yalnız motor sürecinde yüklenir).

Test edilebilirlik için saf yardımcılar (``slugify``, ``unique_summary_path``,
``fmt_num``, ``fmt_rate``, ``worker_command``) ağ açmaz; ``http_json`` ve
``PanelClient`` yalnız çağrıldıklarında HTTP isteği atar.
"""

from __future__ import annotations

import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

#: Depo kökü (``scripts/`` klasörünün bir üstü).
REPO_ROOT: Path = Path(__file__).resolve().parents[1]
#: Bu modülün bulunduğu ``scripts/`` klasörü.
SCRIPT_DIR: Path = Path(__file__).resolve().parent
for _path in (str(REPO_ROOT), str(SCRIPT_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)


# ------------------------------------------------------------------ HTTP istemcisi


def _send(
    request: urllib.request.Request,
    *,
    opener: Any = None,
    timeout: float = 120.0,
) -> Any:
    """İsteği gönderir: ``opener`` verilmişse onunla, değilse ``urlopen`` ile.

    Tek dolaylama noktası: birim testler ağ açmadan ``urllib.request.urlopen``
    ya da ``PanelClient.opener`` üzerinden bu çağrıyı taklit edebilir.
    """
    if opener is not None:
        return opener.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout)


def _request(
    url: str,
    method: str,
    body: Any = None,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 120.0,
    opener: Any = None,
) -> tuple[int, bytes, dict[str, str]]:
    """JSON gövdesi (varsa) kodlayıp isteği atar.

    Returns:
        ``(durum kodu, ham gövde baytları, küçük harfli yanıt başlıkları)``;
        HTTP hata yanıtları da (``HTTPError``) istisna yükseltmeden döner.
    """
    data: bytes | None = None
    request_headers: dict[str, str] = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with _send(request, opener=opener, timeout=timeout) as response:
            raw = response.read()
            status = int(response.status)
            response_headers = {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = int(exc.code)
        response_headers = {k.lower(): v for k, v in exc.headers.items()}
    return status, raw, response_headers


def _parse_json(raw: bytes, content_type: str) -> Any:
    """Gövde JSON içerik tipindeyse çözer; değilse/boşsa ``None`` döner."""
    if raw and "application/json" in content_type:
        return json.loads(raw.decode("utf-8"))
    return None


class PanelClient:
    """Kendi çerez kavanozuyla panel API'sine istek atan küçük istemci."""

    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 120.0,
    ) -> tuple[int, Any, dict[str, str]]:
        """İstek atar → ``(durum, JSON gövde ya da None, küçük harfli yanıt başlıkları)``."""
        status, raw, response_headers = _request(
            self.base + path,
            method,
            body,
            headers=headers,
            timeout=timeout,
            opener=self.opener,
        )
        parsed = _parse_json(raw, response_headers.get("content-type", ""))
        return status, parsed, response_headers


def http_json(
    base: str,
    method: str,
    path: str,
    body: Any = None,
    *,
    timeout: float = 120.0,
    headers: dict[str, str] | None = None,
) -> tuple[int, Any]:
    """``base + path`` ucuna istek atar → ``(durum, JSON gövde ya da None)``."""
    status, raw, response_headers = _request(
        base + path, method, body, headers=headers, timeout=timeout
    )
    return status, _parse_json(raw, response_headers.get("content-type", ""))


# ------------------------------------------------------------------ bekleme döngüleri


def wait_settled(
    target: str | PanelClient,
    batch_id: str,
    *,
    timeout_s: float = 20.0,
    rows_limit: int | None = None,
    poll_s: float = 0.1,
    request_timeout: float = 120.0,
) -> dict[str, Any]:
    """Partide bekleyen/koşan iş kalmayana dek değerlendirme ucunu yoklar.

    Args:
        target: Panel taban adresi (``str``) ya da çerezli ``PanelClient``.
        batch_id: Parti kimliği.
        timeout_s: Toplam bekleme sınırı (sn); dolunca son yanıt döner.
        rows_limit: Verilirse ``?rows_limit=N`` eklenir.
        poll_s: Ardışık yoklamalar arası bekleme (sn).
        request_timeout: Tek HTTP isteğinin zaman aşımı (sn).
    """
    path = f"/api/batches/{batch_id}/evaluation"
    if rows_limit is not None:
        path += f"?rows_limit={int(rows_limit)}"
    deadline = time.monotonic() + timeout_s
    payload: dict[str, Any] = {}
    while True:
        if isinstance(target, PanelClient):
            status, data, _ = target.call("GET", path, timeout=request_timeout)
        else:
            status, data = http_json(target, "GET", path, timeout=request_timeout)
        if status == 200 and isinstance(data, dict):
            payload = data
            counts = data.get("counts") or {}
            if counts.get("pending", 0) == 0 and counts.get("running", 0) == 0:
                return payload
        if time.monotonic() >= deadline:
            return payload
        time.sleep(poll_s)


def wait_all_running(
    client: PanelClient,
    batch_id: str,
    count: int,
    proc: Any,
    *,
    timeout_s: float = 90.0,
    poll_s: float = 0.05,
) -> tuple[bool, list[dict[str, Any]]]:
    """Partideki tüm işler ``running`` olana dek (ya da motor çıkana dek) bekler.

    ``proc``: ``poll()`` metodu olan süreç nesnesi (ör. ``subprocess.Popen``).
    """
    deadline = time.monotonic() + timeout_s
    jobs: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        status, data, _ = client.call(
            "GET", f"/api/batches/{batch_id}/jobs?order=asc&limit=200"
        )
        if status == 200 and isinstance(data, dict):
            jobs = list(data.get("jobs") or [])
            if len(jobs) == count and all(job.get("status") == "running" for job in jobs):
                return True, jobs
        if proc.poll() is not None:
            break
        time.sleep(poll_s)
    return False, jobs


# ------------------------------------------------------------------ motor komutu


def worker_command(
    *,
    queue_path: Path,
    runs_root: Path,
    chunk: int,
    worker_id: str,
    workers: int = 1,
    poll: float = 0.25,
    once: bool = True,
    telemetry_mode: str = "all",
    pool_mode: str = "auto",
    extra_args: Sequence[str] = (),
) -> list[str]:
    """Tek motor sürecinin komut satırını (``python -m engine.worker ...``) kurar.

    ``extra_args`` ``--pool-mode`` değerinden sonra, ``--worker-id`` öncesine
    eklenir (ör. ``--cancel-poll``, ``--telemetry-retention-days``).
    """
    command: list[str] = [
        sys.executable,
        "-m",
        "engine.worker",
        "--queue",
        str(queue_path),
        "--runs-dir",
        str(runs_root),
        "--workers",
        str(workers),
        "--chunk",
        str(chunk),
        "--poll",
        str(poll),
    ]
    if once:
        command.append("--once")
    command += [
        "--telemetry-mode",
        telemetry_mode,
        "--pool-mode",
        pool_mode,
    ]
    command += [str(item) for item in extra_args]
    command += ["--worker-id", worker_id]
    return command


# ------------------------------------------------------------------ biçimleme + ad üretimi


def fmt_num(value: Any, digits: int = 3, *, text: bool = True) -> str:
    """Sayıyı sabit ondalıkla biçimler.

    ``bool``/``None`` → ``"-"``; sayı → ``f"{float(value):.{digits}f}"``;
    sayı değilse ``text=True`` ise ``str(value)``, değilse ``"-"``.
    """
    if isinstance(value, bool) or value is None:
        return "-"
    if isinstance(value, (int, float)):
        return f"{float(value):.{digits}f}"
    return str(value) if text else "-"


def fmt_rate(value: Any) -> str:
    """Oranı 3 ondalıkla biçimler; sayı değilse/bool ise ``"-"``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "-"
    return f"{float(value):.3f}"


def slugify(label: str, fallback: str = "kosu") -> str:
    """Etiketi dosya adına uygun slug'a çevirir (harf/rakam/``-``/``_`` dışı ``_``)."""
    slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(label)).strip("_")
    return slug or fallback


def unique_summary_path(
    out_dir: Path,
    stem: str,
    *,
    suffix: str = ".json",
    now: datetime | None = None,
) -> Path:
    """Çakışmayan özet dosya yolu üretir: ``out_dir/<stem><suffix>``.

    Dosya zaten varsa zaman damgası eklenir (``<stem>_<YYYYmmdd-HHMMSS><suffix>``);
    o da doluysa (aynı saniyede ikinci koşu) ``-2``, ``-3`` … son eki eklenir.
    """
    candidate = out_dir / f"{stem}{suffix}"
    if not candidate.exists():
        return candidate
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    candidate = out_dir / f"{stem}_{stamp}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = out_dir / f"{stem}_{stamp}-{counter}{suffix}"
        counter += 1
    return candidate
