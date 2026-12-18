# W4-A10 Teslim Notu — Şema 1.2.0 + Test Güvencesi + Kanıt-Tier (2026-12-18)

Kaynak plan: `docs/w4_five_agent_plan.md` §2f. Sahiplik: `contracts/` +
`tests/` + `scripts/` + `docs/` + `.github/` (`contracts/OWNERSHIP.toml`
a10 satırı). Paralel ajan modüllerine (`runner_jsbsim/`, `px4_twin/`,
`metrics/`, `airframe/`, `px4_sitl/`) yazılmamıştır; `tests/test_schema_v110.py`
ve conftest paylaşımı korunmuştur.

## 1. Sürüm notu: `flight_summary` 1.0.0 → 1.2.0

Detaylı gerekçe ve tablo: `contracts/README.md` ("flight_summary 1.0.0 →
1.2.0" bölümü). Özet:

* `failure_reasons` enum'una üç kalıntı etiketi eklendi:
  `no_touchdown_float`, `goaround_abort`, `shear_energy_unmanaged`
  (W4 plan §3 tek kaynak tablosu; adlar A4 üretimiyle birebir — tüketiciler
  şemadan okur, kopya sabit yasak).
* Opsiyonel `touchdown` bloğu: `agl_ft ≥0`, `sink_ms ≥0`, `vc_kt >0`,
  `timestamp ≥0`; blok görünürse 4 alan zorunlu (W2-E `payload` deseni).
* İki ekleme de opsiyoneldir; v1.0.0/v1.1.0-era üretimleri değişmeden
  geçerlidir (çift-şema koşumuyla kanıtlandı — bkz. §3 tablo).

## 2. Rozet matrisi (kod karşılığı pelenmiş; A9 modülü değiştirilmedi)

| Girdi | `_mesh_is_placeholder` | `_mmd_is_placeholder` | Test |
|---|---|---|---|
| gerçek exporter (28 nokta + 38 kesim; `airframe.mesh_export`) | `False` (rozet gizli) | — | `test_real_mesh_28_nodes_38_edges_is_not_placeholder` |
| eski run0 `nodes`-only stub (4 düğüm) | `True` (rozet DURUR) | — | `test_nodes_only_stub_below_threshold_is_placeholder` |
| geometri eşiği sınırı (11 → rozetli, 12 → gerçek) | sınır birebir | — | `test_mesh_geometry_threshold_boundary_is_exact` |
| açık `source` imzası (`yer tutucu`/`placeholder`) | `True` (her koşulda) | `True` (her koşulda) | `test_mesh_explicit_source_marker_always_badges` |
| gerçek PX4 yapı zinciri (≥5 Mermaid bağı) | — | `False` | `test_real_mmd_with_min_edges_or_more_is_not_placeholder` |
| dejenere metin (<5 bağ) | — | `True` | `test_mmd_explicit_marker_and_degenerate_text_badged` |

Sabitler: `_MESH_MIN_GEOMETRY = 12`, `_GRAPH_MIN_EDGES = 5`
(`timelapse/build.py`); kanıt bağlantısı: 28/38 değerleri
`tests/data/proof/a2_mesh_evidence_summary.json` özetinden gelir.

## 3. Çift-şema kanıt tablosu (koordinatör kapısı)

| Örnek | 1.2.0 | donmuş 1.0.0 |
|---|---|---|
| `contracts/examples/flight_summary.example.json` | VALID | VALID |
| `tests/data/flight_summaries_v110_samples.json` ×3 (gen4_run gerçek üretimi) | VALID | VALID |
| canlı `artifacts/gen4_run/flight_summaries.json` (varsa) | VALID | — |
| sentetik `SUMMARY_V120` (yeni enum + touchdown) | VALID | enum RED (değişiklik kanıtı) |

Koşum komutu (lokal kanıt):
`python -m pytest tests/test_schema_v120.py -q` → 23 passed.

## 4. Yeni test adları (226 → 274; hedef ≥241, +48 yeni)

**`tests/test_schema_v120.py` (23)** — `test_version_is_1_2_0`,
`test_v100_failure_reason_values_still_accepted[×4]`,
`test_v110_artifact_samples_still_valid[×3]`,
`test_v110_live_artifact_summaries_still_valid`,
`test_v120_new_failure_reasons_accepted[×3]`,
`test_v120_example_with_new_fields_valid`,
`test_committed_example_valid_in_both_schemas`,
`test_touchdown_block_absent_still_valid`,
`test_touchdown_block_requires_all_fields`,
`test_touchdown_field_bounds_rejected[×4]`,
`test_touchdown_partial_field_set_rejected`,
`test_failure_reasons_rejects_duplicates`,
`test_failure_reasons_mixed_old_and_new_valid`.

**`tests/test_multigen.py` (10)** — `test_champion_promoted_when_candidate_beats_threshold`,
`test_promotion_event_score_formatting`,
`test_hold_rewraps_from_champion_and_boost_resets_to_one`,
`test_plateau_insufficient_keeps_chain_running`,
`test_completed_cycle_reports_final_champion`,
`test_boost_ladder_climbs_and_stops_at_ceiling`,
`test_pool_count_and_seed_chain_per_generation`,
`test_events_log_written_under_artifacts`,
`test_mid_chain_failure_records_and_continues_from_last_good`,
`test_base_generation_failure_stops_chain_honestly`.

**`tests/test_cli.py` (9)** — `test_parser_traces_every_subcommand`,
`test_unknown_command_and_missing_command_exit_2`, `test_help_smoke_lists_all_subcommands`,
`test_status_without_state_prints_no_run_message`, `test_status_with_state_file_prints_summary`,
`test_status_blank_fields_render_dash`, `test_timelapse_from_run_flag_appends_roots`,
`test_timelapse_demo_flag_beats_from_run`, `test_state_file_is_json_object_roundtrip`.

**`tests/test_timelapse_build.py` (6)** — `test_real_mesh_28_nodes_38_edges_is_not_placeholder`,
`test_nodes_only_stub_below_threshold_is_placeholder`,
`test_mesh_geometry_threshold_boundary_is_exact`,
`test_mesh_explicit_source_marker_always_badges`,
`test_real_mmd_with_min_edges_or_more_is_not_placeholder`,
`test_mmd_explicit_marker_and_degenerate_text_badged`.

## 5. CI diff özeti (`.github/workflows/ci.yml`)

* `test` job'ının SONUNA tek adım eklendi: **"Fresh-clone import dumanı"** —
  `python -c "import orchestrator, airframe, runner_jsbsim, px4_twin, px4_sitl,
  scenarios, metrics, snapshots, timelapse"`. Temiz checkout'ta bozuk
  `__init__`/lazy-import zincirini yakalar.
* `[sim]` job'ı bilinçli EKLENMEDİ (plan K-listesi: ağırlık; pymavlink K3
  CI'ya girmez). Gerekçe adım yorumunda.

## 6. Kanıt-tier

`tests/data/proof/` içeriği ve kaynakları: `contracts/README.md`
"Kanıt-Tier Kuralı" bölümündeki tabloda (a6 bridge keyline'ları, A2 mesh
evidence özeti, A4 flare-fix m42 özeti). Ham loglar (ör.
`artifacts/a6_bridge_smoke_full.log`) git dışında kalmaya devam eder.
