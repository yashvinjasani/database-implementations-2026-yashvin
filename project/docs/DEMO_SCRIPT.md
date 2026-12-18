# Demo Script (final submission walkthrough)

**Project:** Event Registration and Attendee Management System (Group 8)
A ~4-minute path that shows the operational app, the metadata-driven
workflow, the audit trail, and the warehouse/BI layer. Use it for the
demo video (link the video from the README; do not check the video
file into the repository).

## Setup (before recording)

1. One-command build from the project root:
   `ALLOW_DATABASE_RECREATE=YES DB_ADMIN_PASSWORD=<pw> ./build/build_database.sh`
2. Start the GUI: `DB_PASSWORD=<pw> python3 app/gui/app.py`
   and open http://127.0.0.1:8080

## Beat 1 — Dashboard & catalog (30s)

Dashboard counts and the event catalog from `v_public_event_catalog`.
Point out: this is the operational side (ODS → app service → GUI).

## Beat 2 — Metadata-driven registration form (45s)

`/register`: the event/ticket choices come from
`v_public_event_catalog`; the role and status dropdowns are rendered
live from `v_ui_indicator_options` (`INDICATOR_VALUE`) — no hard-coded
lists. Register an attendee for an event they don't organize; submit
calls `sp_register_and_pay` (capacity/price/duplicate rules enforced by
the database). Show the success message with the invoice number.

Optional proof: in Workbench, update a `DisplayLabel` in
`INDICATOR_VALUE`, reload the form, and show the dropdown text changed.

## Beat 3 — Registration grid & cancellation (45s)

`/registrations`: switch "View as" between an attendee (own rows only,
`v_attendee_own_registrations`), an organizer (own events,
`v_organizer_event_registrations`), and admin. Cancel a confirmed
registration; note the seat is released and the audit row is written by
trigger `trg_registration_au_audit`, not by the GUI.

## Beat 4 — Check-in workflow from metadata (60s)

`/checkin` as the organizer: each roster row's buttons are generated
from `WORKFLOW_TRANSITION` for the row's current state and the acting
role (Enrolled → CheckedIn / NoShow). Check someone in. Switch the
actor to Admin and show the extra reset transition
(CheckedIn → Enrolled) that the organizer does not get. Point out the
metadata table printed on the page — change a row there and the
buttons change; `sp_record_session_checkin` re-validates in the
database either way.

## Beat 5 — Audit trail (45s)

`/audit`: search the registration you created/cancelled and show
who/what/when in order (creation + `STATUS_CHANGE` cancellation).
Search an unknown ID (e.g. 9999) for the empty state. The screen is
read-only (`sp_get_registration_audit_history`); `AUDIT_LOG` itself is
immutable.

## Beat 6 — Warehouse & BI reporting (45s)

`/bi`: reconciliation first — fact rows and confirmed revenue equal
the ODS (`PASS`, AC-21) — then registrations/revenue by event, the
monthly trend, and the payment-status summary from the `v_bi_*` views
in `event_registration_dw`. Mention the star schema
(`fact_registration` + five dimensions, `docs/WAREHOUSE_BI_REPORTING.md`)
and that `CALL event_registration_dw.sp_load_warehouse();` refreshes it
after new operational data.
