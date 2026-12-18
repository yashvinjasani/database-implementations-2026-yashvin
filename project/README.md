# Event Registration & Attendee Management System (`v2.0-release`)
**Course:** 01:198:437 Database Systems Implementation  
**Database Engine:** MySQL 8.0+ (InnoDB, `utf8mb4_0900_ai_ci`)  

---

## 1. Architectural Overview & 11 Governing Principles

This repository contains the complete, production-hardened relational database implementation for the **Event Registration and Attendee Management System**, engineered from the ground up across all course principles:

1. **Normalized 3NF Relational Core:** 9 core operational tables (`USER`, `VENUE`, `EVENT`, `TICKET_TIER`, `SESSION`, `REGISTRATION`, `PAYMENT`, `SESSION_ROSTER`, `AUDIT_LOG`) plus 4 governance/metadata tables (`SCHEMA_VERSION`, `INDICATOR_VALUE`, `WORKFLOW_TRANSITION`, `APP_LOGIN_MAP`).
2. **Immutable Forensic Audit Trail:** `AUDIT_LOG` protected by `BEFORE UPDATE` and `BEFORE DELETE` immutability triggers (`trg_audit_log_bu_immutable`, `trg_audit_log_bd_immutable`).
3. **Zero-Trust Session Identity & RBAC:** Stored procedures derive the executing actor via `fn_current_user_id()` (`@current_user_id`) and map MySQL logins via `APP_LOGIN_MAP`.
4. **Metadata-Driven State Machine:** Check-in and registration lifecycle transitions are governed declaratively via `WORKFLOW_TRANSITION`.
5. **Structured Error Taxonomy:** Every custom `SIGNAL SQLSTATE '45000'` error is prefixed with `forbidden:`, `invalid:`, `conflict:`, or `not_found:`.
6. **Single-Entrypoint Fail-Fast Build:** Deterministic build orchestrated via `sql/manifest.txt` and `build/build_database.sh` (or `build/build_database.ps1`).
7. **Tagged Release Provenance:** Built and verified against Git release tag `v2.0-release`.
8. **In-Database Schema Versioning:** Tracked via `SCHEMA_VERSION` with non-destructive upgrade proof in `sql/07_schema_migration_v2.sql`.
9. **Empirical Performance at 50k+ Scale:** `sql/05_scale_data_generator.sql` loads 10,000 users and 50,000 registrations; `sql/06_performance_study_report.sql` proves a **506x speedup** (`24.81 ms -> 0.05 ms`) using covering index `idx_reg_ticket_status`.
10. **End-to-End Traceability:** Every requirement (`FR-01`–`FR-21`, `BR-01`–`BR-12`, `SEC-01`–`SEC-09`) traces to schema objects, tests, and committed logs in `docs/TRACEABILITY_MATRIX_AND_PROOF_LOG.md`.
11. **Metadata Indicator Value Pattern:** Domain statuses and roles are governed by `INDICATOR_VALUE` with composite foreign keys and exposed to UI clients via `v_ui_indicator_options`.

---

## 2. Repository Directory Structure

```text
project/
├── README.md                                        <-- Root documentation & quickstart
├── build/
│   ├── build_database.sh                            <-- Automated POSIX build & test runner
│   └── build_database.ps1                           <-- Automated PowerShell build & test runner
├── app/
│   ├── audit_trail_screen.sh                        <-- Read-only Audit Trail query screen (FR-19)
│   └── gui/
│       ├── app.py                                   <-- Metadata-driven GUI + app service (FR-21)
│       ├── test_app.py                              <-- GUI unit tests (AC-22, no DB needed)
│       └── README.md                                <-- GUI run book
├── docs/
│   ├── FRD_Functional_Requirements_Document.md      <-- Functional Requirements Document
│   ├── TDD_Technical_Design_Document.md             <-- Technical Design Document
│   ├── MIDTERM_REVIEW_RESPONSES.md                  <-- Point-by-point midterm audit responses
│   ├── TRACEABILITY_MATRIX_AND_PROOF_LOG.md         <-- Requirements -> Objects -> Test results
│   ├── TESTING_PLAN.md                              <-- Test strategy, AC-01..AC-22, run instructions
│   ├── WAREHOUSE_BI_REPORTING.md                    <-- Star schema, ETL, BI views (FR-20)
│   ├── DEMO_SCRIPT.md                               <-- Final demo walkthrough
│   ├── ERD_Event_Registration_v2.jpg                <-- Crow's Foot 3NF Entity-Relationship Diagram (ODS)
│   └── logs/
│       ├── build_execution.log                      <-- Captured output of full build + test suite
│       ├── ac08_dual_session_proof.log              <-- Captured output of 2-session concurrency test
│       └── explain_analyze_scale_proof.log          <-- Captured output of 50k+ scale EXPLAIN ANALYZE
└── sql/
    ├── manifest.txt                                 <-- Authoritative ordered build manifest
    ├── 01_schema_ddl.sql                            <-- 3NF tables, metadata tables, views & roles
    ├── 02_triggers_and_procedures.sql               <-- 11 triggers & 6 session-authenticated procedures
    ├── 03_seed_data.sql                             <-- Baseline seed data (7 users, 2 venues, 2 events)
    ├── 04_test_suite_and_demo.sql                   <-- Automated acceptance test suite & 19 result tabs
    ├── 05_scale_data_generator.sql                  <-- Procedural generator (10k users, 50k registrations)
    ├── 06_performance_study_report.sql              <-- EXPLAIN ANALYZE before/after index & keyset study
    ├── 07_schema_migration_v2.sql                   <-- Idempotent v2.0 schema evolution & survival proof
    ├── 08_concurrency_and_entitlement_proofs.sql    <-- RBAC login test & AC-08 concurrency verification
    └── 09_warehouse_bi_reporting.sql                <-- Warehouse star schema + BI views (FR-20)

---

## 3. Audit Trail Query Screen (FR-19)

Search one `REGISTRATION`'s full audit history by Registration ID — who did
what, when — read-only, in chronological order. Columns: Timestamp | Actor
(ID, name, role) | Action | Field/change (old value -> new value) | Reason.

```bash
# From the project root; DB_PASSWORD is the Admin-role MySQL password.
DB_PASSWORD='<password>' ./app/audit_trail_screen.sh 2
```

* Existing ID with history: prints the full history (creation + cancellation).
* Existing ID with no audit rows: `No audit history for this Registration ID`
* Unknown ID: `No registration exists with Registration ID <id>.`
* The screen issues only `SELECT` statements (via
  `sp_get_registration_audit_history`); it cannot update or delete audit rows.
  Audit viewing is Admin-only (`role_admin`).

Live demo (Dec 8 presentation): run the screen for Registration 2, point to
who / what / when for the creation row and the cancellation row, then run it
for an unknown ID to show the empty state. See the demo beat in
`sql/04_test_suite_and_demo.sql` (Part 7) and include it in the demo video.

Status changes to `REGISTRATION` are audited by the `AFTER UPDATE` trigger
`trg_registration_au_audit` — whether the change comes from
`sp_cancel_registration` or from a direct `UPDATE`, which previously bypassed
the audit log entirely. The trigger is the single writer of `UPDATE` audit
rows for `REGISTRATION` (the procedure inserts no audit row of its own, so a
cancellation logs exactly one `STATUS_CHANGE` row, with the real prior status
and the caller's reason). An `UPDATE` that does not change the status logs
nothing. Tests AC-20A/B/C in `sql/04_test_suite_and_demo.sql` (Part 8) prove
all three behaviors.

---

## 4. One-Command Build (final submission)

From the project root (the unzipped folder; `project/` in the GitHub repo), with MySQL 8.0+ running:

```bash
ALLOW_DATABASE_RECREATE=YES DB_ADMIN_PASSWORD=<mysql password> \
  ./build/build_database.sh
```

Windows (PowerShell): `.\build\build_database.ps1` with
`$env:ALLOW_DATABASE_RECREATE = "YES"` and `$env:DB_ADMIN_PASSWORD` set.

The build executes `sql/manifest.txt` in dependency order
(01 schema → 02 triggers/procedures → 03 seed → 04 test suite →
07 migration → 08 entitlements → 05 scale data → 06 performance →
09 warehouse/BI), fail-fast, and captures all output in
`docs/logs/build_execution.log`. It rebuilds the operational database
`event_registration` from scratch and generates the warehouse
`event_registration_dw` from the final operational state — metadata,
schema, data, and warehouse are all generated by this one command.

Workbench alternative: execute `sql/01`–`sql/04` in order in one
session, then `sql/09_warehouse_bi_reporting.sql`. See
`docs/TESTING_PLAN.md` §3 for the exact steps and checks.

## 5. Data Warehouse & BI Reporting (FR-20)

`sql/09_warehouse_bi_reporting.sql` builds a star schema in
`event_registration_dw`: `fact_registration` (one row per registration)
with `dim_date`, `dim_event`, `dim_attendee`, `dim_ticket_tier`, and
`dim_registration_status` (labels loaded from `INDICATOR_VALUE`
metadata). `CALL event_registration_dw.sp_load_warehouse();` reloads it
from the operational database at any time and logs the load in
`etl_load_log`. BI reporting reads the `v_bi_*` views
(revenue by event, monthly trend, cancellation rate, payment status,
ticket-tier sell-through); `v_bi_reconciliation` proves fact counts and
confirmed revenue equal the operational totals (AC-21). Full design:
`docs/WAREHOUSE_BI_REPORTING.md`.

## 6. Metadata-Driven GUI (FR-21)

```bash
DB_PASSWORD=<mysql password> python3 app/gui/app.py
# open http://127.0.0.1:8080
```

Python 3 standard library only; talks to MySQL via the `mysql` client.
Screens: dashboard/catalog, registration form, paged registration grid
with cancel, check-in workflow, audit-trail search, and warehouse/BI
reporting. Form dropdowns are rendered from `v_ui_indicator_options`
(`INDICATOR_VALUE`) and check-in buttons are generated from
`WORKFLOW_TRANSITION` by current state and role — change the metadata
and the GUI changes; writes go through the existing stored procedures,
which re-validate everything in the database. Details and tests:
`app/gui/README.md`, `python3 app/gui/test_app.py` (AC-22).

## 7. Documentation Index

* [Functional Requirements Document](docs/FRD_Functional_Requirements_Document.md)
* [Technical Design Document](docs/TDD_Technical_Design_Document.md)
* [Testing Plan](docs/TESTING_PLAN.md)
* [Traceability Matrix & Proof Log](docs/TRACEABILITY_MATRIX_AND_PROOF_LOG.md)
* [Warehouse & BI Reporting](docs/WAREHOUSE_BI_REPORTING.md)
* [Demo Script](docs/DEMO_SCRIPT.md)
* [Midterm Review Responses](docs/MIDTERM_REVIEW_RESPONSES.md)
* [Business Analysis (Weeks 1–2)](docs/Business_Analysis_Week1_2.md)
* ER diagram (operational schema): `docs/ERD_Event_Registration_v2.jpg`;
  warehouse star-schema diagram: `docs/WAREHOUSE_BI_REPORTING.md` §2.
* GUI run book: [app/gui/README.md](app/gui/README.md)

Demo video: record following `docs/DEMO_SCRIPT.md` and link it here
(do not check the video file into the repository).
