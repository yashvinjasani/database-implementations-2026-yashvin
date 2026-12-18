# Technical Design Document (TDD)

## 1. Document Identification & Architecture

| Item | Information |
| :--- | :--- |
| **Project title** | Event Registration and Attendee Management System |
| **Document type** | Technical Design Document (TDD) |
| **Prepared by** | Yashvin Jasani |
| **Course** | CS 437 Database Implementation |

**Architecture Summary:** Implemented on MySQL 8.0+ (InnoDB) to ensure ACID transactions, referential integrity, and crash recovery. Enforces `REPEATABLE READ` isolation with pessimistic row-level locking where required.

*(Note: Complete table schemas, constraints, triggers, and stored procedures are located in the dedicated Schema Build File, as per project requirements. The schema is normalized to 3NF.)*

---

## 2. Requirements Traceability Matrix

| FR / Rule ID | Requirement Summary | Schema Objects | Enforcement Method | Test Case |
| :--- | :--- | :--- | :--- | :--- |
| **FR-01** | Unique user accounts with role | `USER` | `PK`, `UNIQUE (Email)`, `ENUM RoleType` | `AC-02` |
| **FR-02** | Role + ownership permissions | `USER`, `EVENT`, `SESSION`, `REGISTRATION` | Role-based validation in procedures | `AC-12` |
| **FR-03** | Venue capacity > 0 | `VENUE` | `CHECK (MaxCapacity > 0)` | `TC-02` |
| **FR-04** | Valid event date range | `EVENT` | `CHECK (StartDate <= EndDate)` | `AC-11` |
| **FR-05** | Tier capacity <= venue capacity | `TICKET_TIER`, `VENUE` | Trigger validation | `TC-03` |
| **FR-06, BR-10** | Atomic registration + 1:1 payment | `REGISTRATION`, `PAYMENT` | `START TRANSACTION` / `ROLLBACK` | `AC-01`, `AC-09` |
| **FR-09, BR-03** | Cross-event ticket mismatch | `REGISTRATION`, `TICKET_TIER` | Composite `FK (EventID, TicketID)` | `AC-03` |
| **FR-10, BR-05** | Concurrency-safe capacity | `TICKET_TIER`, `REGISTRATION` | `FOR UPDATE` lock in registration procedure | `AC-08` |
| **FR-11** | Cancel releases capacity | `REGISTRATION`, `SESSION_ROSTER` | cancellation procedure | `AC-05` |
| **FR-14, BR-09** | No speaker overlap | `SESSION` | overlap validation trigger | `AC-10` |
| **FR-15, BR-04** | Same-event roster rule | `SESSION_ROSTER` | roster validation procedure | `AC-04` |
| **FR-18, BR-12** | Immutable audit logging | `AUDIT_LOG` | `AFTER` triggers and blocked `UPDATE`/`DELETE`; `REGISTRATION` status changes logged by `trg_registration_au_audit` (single writer — see §6) | `AC-16`, `AC-20` |
| **FR-19, BR-12** | Read-only Audit Trail query screen for `REGISTRATION` | `v_audit_trail_by_registration`, `sp_get_registration_audit_history`, `app/audit_trail_screen.sh` | `SELECT`-only read path; Admin-only grants | `AC-19`, `AC-20` |
| **FR-20** | Warehouse star schema + BI views | `event_registration_dw.fact_registration`, `dim_*`, `sp_load_warehouse()`, `v_bi_*` | Full-reload ETL in one-command build; reconciliation view | `AC-21` |
| **FR-21** | Metadata-driven GUI forms/workflow | `app/gui/app.py`, `v_ui_indicator_options`, `WORKFLOW_TRANSITION` | Dropdowns/buttons rendered from metadata; writes via stored procedures | `AC-22` |

---

## 3. Roles, Entitlements, and Data Access

**Enforcement Mechanism:** Access is governed via MySQL database roles (`role_admin`, `role_organizer`, `role_speaker`, `role_attendee`) and row-filtered security views where appropriate.

| Protected Data Area | Admin | Organizer | Speaker | Attendee | Row-Level Ownership Rules |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`EVENT` / `SESSION` / `TICKET_TIER`** | View All | Create, Update own events | View All | View All | Writes strictly require ownership checks |
| **`REGISTRATION` / `PAYMENT`** | View All, Override Cancel | View/Cancel for own events | Register | Create, View, Cancel own | Attendees isolated to their own records |
| **`SESSION_ROSTER` (Enroll)** | View All | View for own events | View assigned | Join/Leave own | Requires confirmed registration and matching event |
| **`SESSION_ROSTER` (Check-In)** | Update | Update own events | Read-Only | Read-Only | Only organizer or admin can transition attendance status |
| **`AUDIT_LOG`** | Read-Only (query history via `sp_get_registration_audit_history`) | No Access | No Access | No Access | Immutable: `UPDATE`/`DELETE` blocked; read view is not updatable |

---

## 4. Performance and Index Design

| Index Name | Indexed Columns | Query Pattern / Rule Supported | Expected Benefit |
| :--- | :--- | :--- | :--- |
| `idx_event_startdate_org` | `(StartDate, OrganizerID)` | Date filtering and reporting | Range scan, reduced sort cost |
| `uq_event_ticket` | `(EventID, TicketID)` | Composite FK checks | Efficient lookups |
| `idx_session_speaker_interval` | `(SpeakerID, StartDateTime, EndDateTime)` | Speaker double-booking check | Efficient overlap validation |
| `idx_reg_ticket_status` | `(TicketID, Status)` | Capacity counting | Reduced locking scope |
| `uq_reg_active_attendee_event` | `(AttendeeID, EventID, Status)` | Single active registration rule | Prevents duplicate active rows |
| `idx_roster_session_status` | `(SessionID, CheckInStatus, RegistrationID)` | Session roster reporting | Efficient roster retrieval |

**EXPLAIN Analysis Summary:** Core reporting views utilize indexed lookups and aggregate scans to minimize full table scans.

---

## 5. Resiliency, Recovery, and Data Integrity

* **Atomic Transactions & Rollback:** Registration flows use `START TRANSACTION` and an error handler to rollback on invalid conditions.
* **Concurrency & Phantom Protection:** To prevent two users from claiming the final seat, registration procedures lock the target `TICKET_TIER` row with `SELECT ... FOR UPDATE`.
* **Soft Deletion & History Preservation:** Records are never hard-deleted; cancellations update status to `'Cancelled'` or mark the corresponding roster as withdrawn.

---

## 6. Audit and Traceability Design

* **Events Audited:** Insertions, status changes, administrative overrides, and price/capacity modifications.
* **Audit Content:** `AUDIT_LOG` captures `ActorUserID`, `ActorRole`, `ActionTimestamp`, `ActionType`, `EntityName`, `RecordID`, `OldValue`, `NewValue`, and `Reason`.
* **Immutability Protection:** Triggers intercept and reject any `UPDATE` or `DELETE` statement targeting `AUDIT_LOG`.
* **History Reconstruction:** The system traces an attendee's lifecycle by querying `AUDIT_LOG` for matching `RecordID` values across registration, payment, and roster activity.

* **Query Screen (FR-19 / A1):** `app/audit_trail_screen.sh` is the read-only Audit Trail query screen. It prompts for (or takes as an argument) an exact-match Registration ID and prints that registration's full history in chronological order with columns Timestamp | Actor (ID, name, role) | Action | Field/change (`OldValue` -> `NewValue`) | Reason. The screen issues only `SELECT` statements and offers no editing. Empty states: an existing Registration ID with no audit rows prints `No audit history for this Registration ID`; an ID with no registration prints that no registration exists with that ID. Technology: a small Bash script using the `mysql` client — the same tooling as the `build/` scripts, so the screen needs no additional dependency. No application/GUI layer existed in the repo before this addition; the screen is deliberately minimal and self-contained.
* **Read Object (FR-19 / A3):** `v_audit_trail_by_registration` exposes `AUDIT_LOG` rows for the `REGISTRATION` entity joined to `USER` for the actor's display name, and `sp_get_registration_audit_history(p_registration_id)` returns one registration's history ordered by `ActionTimestamp, LogID`, using `idx_audit_entity_record (EntityName, RecordID)`. `SELECT` on the view and `EXECUTE` on the procedure are granted to `role_admin` only, matching FR-18 / SEC-08 (audit viewing is Admin-only). `AUDIT_LOG` itself remains admin-only `SELECT` and immutable.
* **Entity-Naming Rule (FR-19 / A2):** Registration creation is recorded with `EntityName = 'REGISTRATION'` (the payment detail stays in `NewValue`/`Reason`), so one exact-match search returns the complete trail. `SESSION_ROSTER` rows are kept separate: they carry `EntityName = 'SESSION_ROSTER'` with a composite `RecordID` (`<RegistrationID>-<SessionID>`) and are not shown in a registration's trail; a roster entry's own history is queried by its composite `RecordID`.
* **REGISTRATION UPDATE trigger (FR-18 / follow-ups 1–2):** `trg_registration_au_audit` (`AFTER UPDATE` on `REGISTRATION`) is the single writer of UPDATE audit rows for `REGISTRATION`. It fires only when the status actually changes (`OLD.Status <> NEW.Status` — MySQL fires `UPDATE` triggers even for same-value assignments, so the guard is what keeps no-op updates silent; `Status` is `NOT NULL`, so the comparison is NULL-safe). It writes `ActionType = 'STATUS_CHANGE'`, `EntityName = 'REGISTRATION'`, `OldValue = 'Status=<old>'`, `NewValue = 'Status=<new>'`, with the actor resolved exactly as in `trg_tickettier_au_audit`: `fn_current_user_id()` and `COALESCE(@current_user_role, 'Organizer')`. `sp_cancel_registration` inserts no audit row of its own — its `UPDATE` fires the trigger, so a cancellation logs exactly one `STATUS_CHANGE` row. That also fixes the old hard-coded `OldValue = 'Status=Confirmed'` in the procedure, which was wrong whenever the prior status was `Waitlisted`: the trigger reads the real `OLD.Status`. The caller's cancellation reason reaches the trigger through the session variable `@audit_reason` (Principle 3 session context, the same mechanism as the actor variables); the procedure sets it before its `UPDATE` and clears it immediately after and in its error handler, so a stale reason can never leak into a later direct `UPDATE`. A bare direct `UPDATE` with no session reason gets `Reason = 'REGISTRATION Status changed'`.
* **ERD Alignment (A8):** The DDL is authoritative for `AUDIT_LOG`. The ERD v2 diagram labels `AUDIT_LOG.LogID` as `BIGINT` (DDL: `INT`) and `ActionType` as `ENUM` (DDL: `VARCHAR(30)`, governed by `INDICATOR_VALUE`). No editable ERD source exists in the repo (the diagram is a JPG only), so the alignment is recorded here until the diagram is redrawn; the DDL values above are the correct ones.

---

## 7. Testing and Test Evidence

| Test ID | Category | Rule Tested | Test Execution Summary | Expected Result |
| :--- | :--- | :--- | :--- | :--- |
| **AC-01** | Positive | Atomic Transaction | Call registration procedure with valid data. | `REGISTRATION`, `PAYMENT`, and `AUDIT_LOG` rows created; capacity reduced by 1. |
| **AC-03** | Negative | Cross-Event FK | Register with `TicketID` belonging to a different `EventID`. | Rejected by composite FK; 0 rows inserted. |
| **AC-05** | Lifecycle | Re-Registration | Attempt duplicate active reg, cancel it, register again. | Duplicate active rejected; success after cancel. |
| **AC-08** | Concurrency | Last-Seat Contention | Execute registration twice simultaneously for the final seat. | `FOR UPDATE` lock forces one commit and one rollback. |
| **AC-09** | Resiliency | Atomic Rollback | Trigger payment failure during registration. | Full rollback leaves no partial registration. |
| **AC-10** | Negative | Speaker Overlap | Schedule a session overlapping an existing speaker assignment. | Rejected by overlap validation. |
| **AC-12** | Security | Entitlement | Attendee attempts to cancel another attendee's registration. | Rejected by ownership validation. |
| **AC-13** | Integrity | Historical Price | Organizer raises price; new user registers. | Old registration keeps original price; new one captures new value. |
| **AC-16** | Governance | Audit Immutability | Admin attempts `UPDATE` and `DELETE` on `AUDIT_LOG`. | Both blocked by triggers. |
| **AC-19** | Governance | Audit Trail Query Screen | Search by existing Registration ID; unknown ID; attempted `UPDATE` on the read view. | Full history in order incl. creation and cancellation; empty state for unknown ID; `UPDATE` blocked. |
| **AC-20** | Governance | `REGISTRATION` UPDATE audit trigger | Direct `UPDATE` on a registration; cancellation via `sp_cancel_registration`; no-op `UPDATE` with the same status. | Direct `UPDATE` logs exactly one `STATUS_CHANGE` row with the real old → new status; cancellation logs exactly one row carrying the caller's reason; no-op `UPDATE` logs nothing. |

## 8. Warehouse & BI Design (FR-20)

Separate schema `event_registration_dw`, generated by
`sql/09_warehouse_bi_reporting.sql` as the last step of the one-command
build (manifest order), so it loads from the final operational state
including the scale dataset. Star schema: `fact_registration` at
one-row-per-registration grain (degenerate `RegistrationID`, additive
measures `RegistrationCount`, `IsConfirmed`, `IsCancelled`,
`AmountPaid`, historical `AcceptedPrice`) with surrogate-key dimensions
`dim_date` (YYYYMMDD smart key), `dim_event` (venue flattened),
`dim_attendee`, `dim_ticket_tier`, and `dim_registration_status`
(labels loaded from `INDICATOR_VALUE`, Principle 11).
`sp_load_warehouse()` performs a transactional full reload
(FK-safe delete order, dimension reload, fact insert-select joining
dimensions on natural keys) and writes an `etl_load_log` row marked
PASS only when source/fact counts and confirmed revenue reconcile.
BI reads only the `v_bi_*` views (granted to `role_admin` /
`role_organizer`); `v_bi_reconciliation` is the AC-21 proof. Full
design and example queries: `docs/WAREHOUSE_BI_REPORTING.md`.

## 9. GUI / App Service Design (FR-21)

`app/gui/app.py` is a one-file local web app (Python 3 standard library
only) that reaches MySQL through the `mysql` client — the same tooling
as the build scripts, so there is no extra dependency to install. It is
metadata-driven against the schema that actually exists: form
dropdowns render from `v_ui_indicator_options` (`INDICATOR_VALUE`),
event/tier choices from `v_public_event_catalog`, registration grids
from the role-filtered views (`v_attendee_own_registrations` /
`v_organizer_event_registrations`, paged), and check-in buttons are
generated per roster row from `WORKFLOW_TRANSITION`
(FromState = current `CheckInStatus`, AllowedRole = acting role).
Writes call only the existing procedures (`sp_register_and_pay`,
`sp_cancel_registration`, `sp_record_session_checkin`) with
`@current_user_id` / `@current_user_role` session context
(Principle 3); the database re-validates capacity, ownership, and
workflow transitions, and its `forbidden:`/`invalid:`/`conflict:`/
`not_found:` errors are surfaced unchanged (Principle 5). The audit
screen reuses `sp_get_registration_audit_history` (FR-19) and the BI
page reads `event_registration_dw.v_bi_*` (FR-20). Unit tests in
`app/gui/test_app.py` prove buttons follow the metadata (AC-22).
