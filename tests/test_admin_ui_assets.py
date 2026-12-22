"""W7 — Panel arayüzü (``admin/assets.py``) statik sözleşme testleri.

Tek büyük HTML+JS dizesinin kritik parçalarını (id'ler, ``$()`` referansları,
JS fonksiyonları, erişilebilirlik/odak işaretleri, API uçları ve düzeltme
izleri) dosyayı çalıştırmadan denetler; ``node`` varsa JS'i çıkarıp
``node --check`` ile sözdizimini doğrular (yoksa atlanır).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from admin.assets import ADMIN_HTML

#: Statik HTML'de bulunması gereken id'ler (W7 denetim düzeltmeleri + F01–F18).
REQUIRED_IDS: tuple[str, ...] = (
    # kabuk + giriş
    "head-pills", "who", "session-pill", "btn-logout", "auto-refresh", "btn-refresh", "tabs",
    "tabbtn-dash", "tabbtn-builder", "tabbtn-eval", "tabbtn-queue", "tabbtn-users", "ro-note",
    "tab-dash", "tab-builder", "tab-eval", "tab-queue", "tab-users",
    "login-overlay", "login-form", "login-fields", "login-user", "login-pass", "login-show",
    "login-caps", "login-token-row", "login-token", "login-token-btn", "login-err", "login-btn",
    "toast", "modal", "modal-title", "modal-msg", "modal-input-wrap", "modal-input",
    "modal-textarea", "modal-err", "modal-cancel", "modal-ok",
    # panel + sistem + partiler + audit
    "stat-cards", "workers-table", "w-alive", "help-worker-cmd", "btn-copy-cmd",
    "help-queue-path", "system-body", "prune-row", "prune-days", "prune-dry", "btn-prune",
    "prune-info", "batch-bulk", "batch-bulk-info", "batch-bulk-del", "batch-bulk-clear",
    "batches-table", "audit-all", "audit-table",
    # oluşturucu + CSV
    "b-label", "b-mode", "b-count", "b-seed", "b-notes", "b-def-key", "b-opt-twins",
    "b-opt-speedup", "b-def-info", "ax-speeds", "ax-dirs", "ax-mass", "ax-cg", "ax-sev",
    "ax-phases", "phase-list", "ax-note", "ax-failures", "b-weights-wrap", "b-weights",
    "b-enqueue", "b-reuse", "b-priority", "b-attempts", "b-presets", "b-estimate", "b-export",
    "b-generate", "b-estimate-out", "b-result", "u-label", "u-notes", "u-file", "u-template",
    "u-preview-info", "u-preview", "u-seed", "u-priority", "u-attempts", "u-enqueue",
    "u-reuse", "u-submit", "u-err-csv", "u-result", "csv-cols",
    # değerlendirme
    "e-batch", "e-compare-batch", "e-compare", "e-refresh", "e-csv", "e-export-menu",
    "e-export", "e-help", "e-retry-status", "e-retry", "e-cancel", "e-delete", "e-notes-edit",
    "e-clone", "e-head", "e-empty", "e-body", "e-cards", "e-rca", "e-outcomes",
    "e-compare-out", "e-breakdown", "e-filter-status", "e-filter-outcome", "e-search",
    "e-reset", "e-quick", "e-rowcount", "e-bulk", "e-bulk-info", "e-bulk-retry",
    "e-bulk-cancel", "e-bulk-clear", "e-table", "e-first", "e-prev", "e-page-info", "e-next",
    "e-last", "e-pagesize", "e-order",
    # kuyruk
    "q-status", "q-outcome", "q-batch", "q-infra", "q-reused", "q-search", "q-refresh",
    "q-retry-all", "q-count", "q-bulk", "q-bulk-info", "q-bulk-retry", "q-bulk-cancel",
    "q-bulk-clear", "q-table", "q-first", "q-prev", "q-page-info", "q-next", "q-last",
    "q-pagesize",
    # kullanıcılar
    "users-note", "users-body", "usr-new-name", "usr-new-pass", "usr-new-role", "usr-add",
    "usr-refresh", "users-msg", "users-table",
    # çekmeceler
    "e-detail-card", "d-title", "d-infra", "d-close", "d-retry", "d-cancel", "d-open-batch",
    "d-copy", "d-copy-id", "d-delete", "d-busy-msg", "d-timeline", "d-scenario", "d-summary",
    "d-tel-src", "d-telemetry-msg", "d-legend", "d-chart", "d-hover", "d-tel-reset",
    "d-tel-csv", "audit-drawer", "audit-close", "audit-action", "audit-actor", "audit-limit",
    "audit-load", "audit-actions", "audit-info", "audit-full", "glossary-drawer",
    "glossary-close",
)

#: JS'te bulunması gereken fonksiyon adları (düzeltme + özellik çapaları).
REQUIRED_FUNCTIONS: tuple[str, ...] = (
    "busyRun", "toastOnce", "trapFocus", "uiConfirm", "uiPrompt", "parseHash", "updateHash",
    "switchTab", "applyRoleUi", "requireLogin", "requireTokenLogin", "updateSessionPill",
    "refreshState", "openBatchInEval", "fillBatchSelect", "fillQueueBatchSelect",
    "parseNumList", "ambiguousComma", "renderWeights", "collectWeights", "updateEstimateLocal",
    "parseCsvLite", "previewCsvFile", "renderImportErrors", "loadEval", "loadEvalRows",
    "renderEvalRows", "renderBreakdown", "quickMatch", "toggleEvalQuick", "setEvalQuick",
    "handleExport", "applyBatchToBuilder", "runBulkJobs", "selectJob", "closeDetail",
    "renderJobDetail", "jobTimelineHtml", "setupTelemetry", "renderTelemetry", "drawTelemetry",
    "renderTelemetryLegend", "loadQueue", "renderQueueRows", "renderQueueBulk", "loadUsers",
    "renderUsers", "renderSystem", "loadStorage", "pruneSummary", "openAuditDrawer", "loadAudit",
    "afterAuth", "submitLogin", "submitTokenLogin", "initToken", "batchState", "batchProgressHtml",
)


def _page() -> str:
    """Sunucunun tarayıcıya verdiği HTML'i (token yer tutucusu boşaltılmış) döndürür."""
    return ADMIN_HTML.replace("__TOKEN__", "")


def _script() -> str:
    """``ADMIN_HTML`` içindeki ``<script>`` gövdesini döndürür."""
    match = re.search(r"<script>\n([\s\S]*?)</script>", ADMIN_HTML)
    assert match is not None, "<script> bloğu bulunamadı"
    return match.group(1)


def _static_ids(html: str) -> list[str]:
    return re.findall(r'\bid="([^"]+)"', html)


def test_index_page_core_markers_and_token_placeholder() -> None:
    """Temel sayfa işaretleri, boş token ve tek ``__TOKEN__`` yer tutucusu."""
    assert ADMIN_HTML.count("__TOKEN__") == 1
    assert 'var TOKEN = "__TOKEN__";' in ADMIN_HTML
    html = _page()
    assert 'var TOKEN = "";' in html
    for marker in (
        "KOVAN 2.0 — Yönetim Paneli", "Senaryo Listesi Oluşturucu", "CSV Yükle", "Değerlendirme",
        "engine.worker", "Giriş yap", "salt-okunur rol", 'lang="tr"',
    ):
        assert marker in html, marker


def test_static_ids_are_unique_and_dollar_refs_exist() -> None:
    """Statik id'ler tekil; JS'teki her ``$("id")`` çağrısı HTML'de tanımlı."""
    static_html = ADMIN_HTML.split("<script>", 1)[0] + ADMIN_HTML.split("</script>", 1)[-1]
    ids = _static_ids(static_html)
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    assert duplicates == [], f"yinelenen id: {duplicates}"
    refs = sorted(set(re.findall(r'\$\("([^"]+)"\)', _script())))
    missing = [ref for ref in refs if ref not in set(ids)]
    assert missing == [], f"HTML'de olmayan $() referansları: {missing}"
    for required in REQUIRED_IDS:
        assert required in set(ids), f"eksik id: {required}"


def test_dynamic_html_does_not_create_referenced_ids() -> None:
    """JS'in ürettiği HTML parçalarında ``id="..."`` tanımlanmaz (statik sözleşme)."""
    script = _script()
    dynamic = re.findall(r'id=\\?["\']([a-zA-Z0-9_-]+)', script)
    assert dynamic == [], f"dinamik id üretimi: {sorted(set(dynamic))}"


def test_required_js_functions_exist() -> None:
    """Beklenen JS fonksiyonları tanımlı."""
    script = _script()
    missing = [name for name in REQUIRED_FUNCTIONS if f"function {name}(" not in script]
    assert missing == [], f"eksik fonksiyonlar: {missing}"


def test_fix_anchors_present() -> None:
    """H10/H11/H27–H36/H43–H49 düzeltme çapaları."""
    script = _script()
    html = _page()
    anchors = (
        # H10: çift gönderim kilidi
        'btn.disabled = true; btn.setAttribute("aria-busy", "true");',
        'busyRun(btn, "b-generate"', 'busyRun(btn, "u-submit"', 'busyRun(btn, "e-retry"',
        'busyRun(btn, "e-cancel"', 'busyRun(btn, "e-delete"', 'busyRun(btn, "q-retry-all"',
        # H11: selectJob yarışı
        "if (SELECTED_JOB !== id || seq !== DETAIL_SEQ) return;",
        'if ($("d-title")) $("d-title").textContent = "yükleniyor…";',
        # H27/H28/H29/H34
        'if (ACTIVE_TAB === "eval" && EVAL_BATCH) loadEval(EVAL_BATCH, true, true);',
        "if (EVAL_BATCH && !ids[EVAL_BATCH]) {",
        "sel.value = batches[0].batch_id;",
        'sel.setAttribute("data-opts", html);',
        "/evaluation?rows_limit=1",
        # H31/H43/H48
        'role="tablist"', 'role="tab"', 'aria-selected', 'aria-live="polite"',
        'id="login-overlay" hidden role="dialog" aria-modal="true"',
        'id="modal" hidden role="dialog" aria-modal="true"',
        "function trapFocus(container, ev)",
        ". deneme)</span>",
        # H45/H46/H49
        'id="u-seed"', "return { ok: false, reason:",
        'EVAL_ROWS_ERR = "İş listesi alınamadı: "',
        "önceki satırlar korunuyor",
        # F01–F18 API sözleşmeleri
        "/api/audit?", "/api/users", "/api/storage", "/api/telemetry/prune",
        "telemetry?format=csv", "infra_failure=", "reused=", "/notes",
        'retry-failed", { status: status }', 'undefined, "DELETE"', "errors_truncated",
        "quickMatch", "rows_limit=1", "data-export=", "data-bsel",
    )
    for text in anchors:
        assert text in html or text in script, f"çapa yok: {text}"
    assert ".</span>)" not in html, "eski (2.</span>) HTML hatası geri gelmiş"
    assert "window.confirm" not in script, "tutarsız window.confirm kalmış"


def test_progress_bar_css_and_legend() -> None:
    """F02/H36: çubuk flex, hata dilimi görünür, yüzde/ETA ve durum rozetleri."""
    html = _page()
    bar_block = re.search(r"\.bar \{([^}]*)\}", html)
    assert bar_block is not None and "display: flex" in bar_block.group(1)
    for token in ("span.fail", "span.cancel", "span.run", ".badge.kismi", 'class="fail"', "% tamam"):
        assert token in html, token
    assert "kalan ≈" in _script()
    assert "engine bekleniyor" in _script()


def test_accessibility_and_login_form_markup() -> None:
    """H31/H48/F07: ARIA işaretleri, parola göster, token girişi."""
    html = _page()
    checkboxes = (
        '<div id="toast" role="status" aria-live="polite" aria-atomic="true" hidden>',
        'id="login-show"', 'aria-pressed="false"', 'id="login-caps"', 'id="login-token-row"',
        'id="session-pill"', 'id="glossary-drawer"', 'id="audit-drawer"', 'tabindex="0"',
    )
    for item in checkboxes:
        assert item in html, item


def test_export_menu_lists_package() -> None:
    """F03: dışa aktarma menüsü JSON / kırılım / işler / karşılaştırma / telemetri içerir."""
    html = _page()
    for kind in ("json", "breakdown", "jobs", "compare", "telemetry"):
        assert f'data-export="{kind}"' in html, kind


def test_script_passes_node_check(tmp_path: Path) -> None:
    """JS sözdizimi: ``node --check`` (node yoksa atlanır)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node bulunamadı")
    js_path = tmp_path / "assets.js"
    js_path.write_text(_script().replace("__TOKEN__", ""), encoding="utf-8")
    result = subprocess.run(
        [node, "--check", str(js_path)], check=False, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
