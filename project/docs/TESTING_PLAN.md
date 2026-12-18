# Testing Plan

**Project:** Event Registration and Attendee Management System (Group 8)
**Course:** 01:198:437 Database Systems Implementation

## 1. Test strategy

Testing is layered, and every layer traces to a requirement
(see `TRACEABILITY_MATRIX_AND_PROOF_LOG.md`):

| Layer | What it proves | Where |
| :--- | :--- | :--- |
| Acceptance tests (AC-01…AC-20) | Business rules, capacity, concurrency, RBAC, audit immutability, audit-trail screen, status-change trigger | `sql/04_test_suite_and_demo.sql`, `sql/08_concurrency_and_entitlement_proofs.sql` |
| Migration proof | Schema evolution loses no data | `sql/07_schema_migration_v2.sql` |
| Scale + performance | Behaviour and index benefit at 50,000 registrations | `sql/05_scale_data_generator.sql`, `sql/06_performance_study_report.sql` |
| Warehouse reconciliation (AC-21) | Fact counts and confirmed revenue equal the ODS | `sql/09_warehouse_bi_reporting.sql` (`v_bi_reconciliation`, `etl_load_log`) |
| GUI unit tests (AC-22) | Workflow buttons are generated from `WORKFLOW_TRANSITION` metadata | `app/gui/test_app.py` (no database needed) |
| Manual GUI demo | End-to-end forms/workflow against the live database | `docs/DEMO_SCRIPT.md` |

Negative tests matter as much as positive ones: duplicate emails,
cross-event tickets, full tiers, speaker overlaps, unauthorized
cancellations/check-ins, and audit-log tampering must all be *rejected*
with the structured error taxonomy (`forbidden:` / `invalid:` /
`conflict:` / `not_found:`), and a rejected transaction must leave zero
orphan rows.

## 2. How to run everything (one command)

From the project root (the unzipped folder; `project/` in the GitHub repo), with MySQL 8.0+ running:

```bash
ALLOW_DATABASE_RECREATE=YES DB_ADMIN_PASSWORD=<mysql password> \
  ./build/build_database.sh
```

This executes `sql/manifest.txt` in dependency order
(01 → 02 → 03 → 04 → 07 → 08 → 05 → 06 → 09), fail-fast, and captures
all output in `docs/logs/build_execution.log`. It rebuilds
`event_registration` from scratch and generates
`event_registration_dw` from the final operational state.

GUI unit tests (no database):

```bash
python3 app/gui/test_app.py
```

## 3. How to run in MySQL Workbench

1. Open and execute `sql/01_schema_ddl.sql` through
   `sql/04_test_suite_and_demo.sql` in order (01 drops and recreates
   `event_registration`; 03 re-seeds, so this is a clean rebuild).
2. In the **same editor tab/session** (the test-results table is
   temporary), check the audit tests:
   `SELECT * FROM test_execution_results WHERE TestID LIKE 'AC-19%';`
   and `... LIKE 'AC-20%';`
3. Audit-trail demo: `CALL sp_get_registration_audit_history(2);`
   (IDs 3 and 4 also have history; 9999 shows the not-found state).
4. Execute `sql/09_warehouse_bi_reporting.sql`, then
   `SELECT * FROM event_registration_dw.v_bi_reconciliation;`
   — expect `ReconciliationStatus = PASS` (AC-21).
5. Optional scale/performance: execute 07, 08, then 05 (generates
   10,000 users / 50,000 registrations — takes a while) and 06, then
   re-run 09 or `CALL event_registration_dw.sp_load_warehouse();` to
   refresh the warehouse at scale.

## 4. Acceptance criteria summary

| ID | Requirement | Expected result |
| :--- | :--- | :--- |
| AC-01…AC-16 | FR-01…FR-18 | See FRD §12 and `sql/04_test_suite_and_demo.sql` |
| AC-19A–C | FR-19 audit-trail screen | Existing ID returns full history in order; unknown ID returns empty state; read view rejects `UPDATE` |
| AC-20A–C | FR-18/FR-19 status-change trigger | Direct `UPDATE` logs one `STATUS_CHANGE` row with real old → new; procedure cancellation logs exactly one row with the caller's reason; no-op `UPDATE` logs nothing |
| AC-21 | FR-20 warehouse/BI | `v_bi_reconciliation` = `PASS`: fact row count and confirmed revenue equal ODS totals; BI views return by-event / by-month / by-status summaries |
| AC-22 | FR-21 metadata GUI | `python3 app/gui/test_app.py` passes: check-in buttons come from `WORKFLOW_TRANSITION` rows (organizer vs. admin differ; attendee gets none; changing metadata changes buttons). Manual demo per `docs/DEMO_SCRIPT.md` |

## 5. Evidence

* `docs/logs/build_execution.log` — full build + test-suite output.
* `docs/logs/ac08_dual_session_proof.log` — two-session concurrency proof.
* `docs/logs/explain_analyze_scale_proof.log` — 50k-row `EXPLAIN ANALYZE`
  before/after covering-index study.
* Traceability matrix maps every requirement to its objects, test, and
  captured result; rows whose live proof is captured by the final
  one-command build are marked accordingly there.
