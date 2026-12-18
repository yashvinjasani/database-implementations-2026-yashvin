# Metadata-Driven GUI (FR-21)

One-file local web app (`app.py`, Python 3 standard library only — no pip
installs) that talks to MySQL through the `mysql` command-line client, the
same tooling as `build/build_database.sh` and `app/audit_trail_screen.sh`.

## Run

From the project root (the unzipped folder; `project/` in the GitHub repo), after the one-command build
(see the root `README.md`):

```bash
DB_PASSWORD=<mysql password> python3 app/gui/app.py
# open http://127.0.0.1:8080
```

Windows (PowerShell):

```powershell
$env:DB_PASSWORD = "<mysql password>"
python app\gui\app.py
```

Connection variables: `DB_HOST` (127.0.0.1), `DB_PORT` (3306),
`DB_USER` (root), `DB_PASSWORD` (or `DB_ADMIN_PASSWORD`),
`MYSQL_BIN` (mysql), `GUI_PORT` (8080).

## Screens

| Route | Screen | Database objects |
| :--- | :--- | :--- |
| `/` | Dashboard + event catalog | `v_public_event_catalog`, ODS counts |
| `/register` | Registration form | dropdowns from `v_ui_indicator_options` (`INDICATOR_VALUE`) + `v_public_event_catalog`; submit calls `sp_register_and_pay` |
| `/registrations` | Paged registration grid + cancel | `v_attendee_own_registrations` / `v_organizer_event_registrations`; cancel calls `sp_cancel_registration` (audit via `trg_registration_au_audit`) |
| `/checkin` | Check-in workflow | buttons generated from `WORKFLOW_TRANSITION` by current state + role; click calls `sp_record_session_checkin` |
| `/audit` | Audit Trail query screen (FR-19) | `sp_get_registration_audit_history` |
| `/bi` | Warehouse / BI reporting (FR-20) | `event_registration_dw.v_bi_*` views + `v_bi_reconciliation` |

## Why it is metadata-driven

Nothing about statuses, roles, or allowed workflow steps is hard-coded in
the markup:

* Change a `DisplayLabel` in `INDICATOR_VALUE` (or add a code) and the
  registration form dropdowns change on the next page load
  (Principle 11).
* Add/remove a `WORKFLOW_TRANSITION` row and the check-in buttons for
  that state/role change immediately (Principle 4). The database
  re-validates every click, so the GUI cannot force a transition the
  metadata does not allow.

Writes go through the existing stored procedures only, with the session
actor set as `@current_user_id` / `@current_user_role` (Principle 3).
Database errors are shown with their `forbidden:` / `invalid:` /
`conflict:` / `not_found:` taxonomy (Principle 5).

## Tests

```bash
python3 app/gui/test_app.py
```

Unit tests (no database needed) prove the workflow buttons are generated
from the metadata rows (AC-22).
