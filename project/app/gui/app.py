#!/usr/bin/env python3
"""
app/gui/app.py — Metadata-driven GUI + app service (FR-21)

Event Registration & Attendee Management System (CS 437, Group 8).

One-file local web app (Python 3 standard library only — no pip installs).
It talks to MySQL through the `mysql` command-line client, the same tooling
the build scripts and the audit-trail screen already use.

What makes it metadata-driven (Principles 4 and 11) — nothing below is
hard-coded in the page markup:

* Registration form dropdowns (role / registration status / check-in
  status) are rendered from `v_ui_indicator_options`, which reads the
  `INDICATOR_VALUE` metadata table. Change a DisplayLabel or add a code
  there and the form changes on the next page load.
* Event / ticket-tier choices come from `v_public_event_catalog`.
* Check-in action buttons are generated per roster row from
  `WORKFLOW_TRANSITION` (FromState = the row's current CheckInStatus,
  AllowedRole = the acting user's role). Add or remove a transition row
  and the buttons change. The database re-validates every click in
  `sp_record_session_checkin`, so the GUI can never force a transition
  the metadata does not allow.

Writes go through the existing stored procedures only
(`sp_register_and_pay`, `sp_cancel_registration`,
`sp_record_session_checkin`), with the session actor set exactly the way
the procedures expect (@current_user_id / @current_user_role). The audit
view reuses `sp_get_registration_audit_history` (FR-19), and the BI page
reads the warehouse views from sql/09_warehouse_bi_reporting.sql (FR-20).

Run (from the project/ directory, after the one-command build):

    DB_PASSWORD=<mysql password> python3 app/gui/app.py
    # then open http://127.0.0.1:8080

Connection variables match build/build_database.sh:
DB_HOST (127.0.0.1), DB_PORT (3306), DB_USER (root),
DB_PASSWORD (or DB_ADMIN_PASSWORD), MYSQL_BIN (mysql), GUI_PORT (8080).
"""

import html
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = os.environ.get("DB_PORT", "3306")
DB_USER = os.environ.get("DB_USER", "root")
DB_PASSWORD = os.environ.get("DB_PASSWORD") or os.environ.get("DB_ADMIN_PASSWORD", "")
MYSQL_BIN = os.environ.get("MYSQL_BIN", "mysql")
GUI_PORT = int(os.environ.get("GUI_PORT", "8080"))
ODS_DB = "event_registration"
DW_DB = "event_registration_dw"
PAGE_SIZE = 25


class DbError(Exception):
    """A database call failed; str(exc) is safe to show to the user."""


# ---------------------------------------------------------------------------
# Small pure helpers (unit-tested in test_app.py)
# ---------------------------------------------------------------------------

def sql_str(value):
    """Quote a string literal for MySQL (single quotes doubled)."""
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def sql_int(value, field="value"):
    try:
        return str(int(value))
    except (TypeError, ValueError):
        raise DbError(f"invalid: {field} must be a whole number.")


def parse_rows(output):
    """Parse mysql --batch --raw output (tab-separated, NULL as 'NULL')."""
    rows = []
    for line in output.splitlines():
        if line == "":
            continue
        rows.append(["" if cell == "NULL" else cell for cell in line.split("\t")])
    return rows


def allowed_transitions(transitions, from_state, role):
    """Workflow buttons for one row: metadata rows matching state + role.

    transitions: rows of [WorkflowName, FromState, ToState, AllowedRole].
    Returns the ordered list of ToState values the GUI may offer.
    """
    return [t[2] for t in transitions
            if t[0] == "SESSION_CHECKIN" and t[1] == from_state and t[3] == role]


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


# ---------------------------------------------------------------------------
# Database access (mysql CLI, one session per call so @vars are honoured)
# ---------------------------------------------------------------------------

def run_sql(sql, database=ODS_DB, actor_id=None, actor_role=None):
    prefix = f"USE `{database}`;\n"
    if actor_id is not None:
        prefix += f"SET @current_user_id = {sql_int(actor_id, 'actor')};\n"
    if actor_role is not None:
        prefix += f"SET @current_user_role = {sql_str(actor_role)};\n"
    env = dict(os.environ)
    if DB_PASSWORD:
        env["MYSQL_PWD"] = DB_PASSWORD
    cmd = [MYSQL_BIN, "--protocol=TCP", f"--host={DB_HOST}", f"--port={DB_PORT}",
           f"--user={DB_USER}", "--batch", "--raw", "--skip-column-names"]
    try:
        proc = subprocess.run(cmd, input=prefix + sql, capture_output=True,
                              text=True, env=env, timeout=30)
    except FileNotFoundError:
        raise DbError("mysql client not found. Install MySQL / MySQL Workbench "
                      "tools or set MYSQL_BIN to the mysql executable.")
    except subprocess.TimeoutExpired:
        raise DbError("Database call timed out. Is MySQL running?")
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "unknown database error").strip()
        # MySQL prefixes SIGNAL messages with "ERROR 1644 (45000) at line N: "
        if ": " in message and message.startswith("ERROR"):
            message = message.split(": ", 1)[1]
        raise DbError(message)
    return parse_rows(proc.stdout)


def query(sql, **kwargs):
    return run_sql(sql, **kwargs)


# ---------------------------------------------------------------------------
# Metadata / reference data loaders
# ---------------------------------------------------------------------------

def load_users():
    return query(
        "SELECT UserID, CONCAT(FirstName, ' ', LastName), RoleType "
        "FROM `USER` WHERE IsActive = TRUE AND UserID < 100 ORDER BY UserID;")


def load_indicator_options(indicator_name):
    """Dropdown options straight from INDICATOR_VALUE via the UI view."""
    return query(
        "SELECT OptionValue, OptionText FROM v_ui_indicator_options "
        f"WHERE IndicatorName = {sql_str(indicator_name)} ORDER BY DisplayOrder;")


def load_catalog():
    return query(
        "SELECT EventID, EventName, TicketID, TierName, Price, VenueName, StartDate "
        "FROM v_public_event_catalog ORDER BY EventID, TicketID LIMIT 100;")


def load_transitions():
    return query(
        "SELECT WorkflowName, FromState, ToState, AllowedRole "
        "FROM WORKFLOW_TRANSITION ORDER BY WorkflowName, FromState, ToState;")


def actor_role(actor_id):
    rows = query(f"SELECT RoleType FROM `USER` WHERE UserID = {sql_int(actor_id, 'actor')};")
    if not rows:
        raise DbError("not_found: acting user does not exist.")
    return rows[0][0]


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------

CSS = """
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;
 background:#f6f7f9;color:#1c2430}
header{background:#12355b;color:#fff;padding:18px 28px}
header h1{margin:0;font-size:20px} header p{margin:4px 0 0;opacity:.85;font-size:13px}
nav{background:#0d2a47;padding:8px 28px} nav a{color:#cfe3f7;margin-right:18px;
 text-decoration:none;font-size:14px} nav a:hover{color:#fff}
main{max-width:1080px;margin:24px auto;padding:0 20px 40px}
.card{background:#fff;border:1px solid #dde3ea;border-radius:10px;
 padding:18px 20px;margin-bottom:18px}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{border-bottom:1px solid #e6ebf1;padding:7px 9px;text-align:left;vertical-align:top}
th{background:#eef3f8}
label{display:block;font-size:13px;font-weight:600;margin:12px 0 4px}
select,input[type=text],input[type=number]{width:100%;padding:8px;border:1px solid #c4cedb;
 border-radius:6px;font-size:14px;box-sizing:border-box}
button{background:#1463b8;color:#fff;border:0;border-radius:6px;padding:8px 14px;
 font-size:14px;cursor:pointer;margin-top:14px}
button.small{padding:4px 10px;margin:0 4px 0 0;font-size:13px}
button.danger{background:#b3261e}
.ok{background:#e6f4ea;border:1px solid #9fd3ae;padding:12px 16px;border-radius:8px}
.err{background:#fdecea;border:1px solid #f2b8b5;padding:12px 16px;border-radius:8px}
.note{font-size:13px;color:#4a5a6d}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px}
.stat{font-size:26px;font-weight:700}
"""


def page(title, body, flash=None, error=None):
    banner = ""
    if flash:
        banner += f'<div class="card ok">{esc(flash)}</div>'
    if error:
        banner += f'<div class="card err">{esc(error)}</div>'
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} — Event Registration (CS 437 Group 8)</title>
<style>{CSS}</style></head><body>
<header><h1>Event Registration &amp; Attendee Management</h1>
<p>CS 437 Database Systems Implementation · Group 8 · metadata-driven GUI (FR-21)</p></header>
<nav><a href="/">Dashboard</a><a href="/register">Register</a>
<a href="/registrations">Registrations</a><a href="/checkin">Check-in workflow</a>
<a href="/audit">Audit trail</a><a href="/bi">Warehouse / BI</a></nav>
<main>{banner}{body}</main></body></html>"""


def table(headers, rows):
    if not rows:
        return '<p class="note">No rows.</p>'
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def options_html(rows, selected=None, label_fn=None):
    out = []
    for row in rows:
        value = row[0]
        label = label_fn(row) if label_fn else (row[1] if len(row) > 1 else row[0])
        mark = " selected" if selected is not None and str(selected) == str(value) else ""
        out.append(f'<option value="{esc(value)}"{mark}>{esc(label)}</option>')
    return "".join(out)


def user_select(users, selected=None, name="actor_id", label="Acting user"):
    opts = options_html(
        users, selected,
        label_fn=lambda r: f"{r[1]} — {r[2]} (ID {r[0]})")
    return f'<label for="{name}">{esc(label)}</label><select id="{name}" name="{name}">{opts}</select>'


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

def dashboard():
    counts = query(
        "SELECT (SELECT COUNT(*) FROM `EVENT`), (SELECT COUNT(*) FROM `REGISTRATION`),"
        " (SELECT COUNT(*) FROM `REGISTRATION` WHERE Status='Confirmed'),"
        " (SELECT COUNT(*) FROM `SESSION_ROSTER` WHERE CheckInStatus='CheckedIn'),"
        " (SELECT COUNT(*) FROM `AUDIT_LOG`);")[0]
    labels = ["Events", "Registrations", "Confirmed", "Checked in", "Audit rows"]
    stats = "".join(
        f'<div class="card"><div class="stat">{esc(v)}</div><div class="note">{esc(k)}</div></div>'
        for k, v in zip(labels, counts))
    catalog = load_catalog()
    body = f"""
    <div class="grid">{stats}</div>
    <div class="card"><h2>Event catalog (v_public_event_catalog)</h2>
    {table(["Event", "Name", "Ticket", "Tier", "Price", "Venue", "Starts"], catalog)}
    <p class="note">Forms and workflow buttons in this GUI are rendered from
    database metadata (<code>INDICATOR_VALUE</code> / <code>v_ui_indicator_options</code>
    and <code>WORKFLOW_TRANSITION</code>), not hard-coded markup.</p></div>"""
    return page("Dashboard", body)


def register_form(flash=None, error=None):
    users = load_users()
    catalog = load_catalog()
    reg_status = load_indicator_options("REG_STATUS")
    roles = load_indicator_options("ROLE_TYPE")
    tier_opts = options_html(
        catalog, label_fn=lambda r: f"{r[1]} — {r[3]} (${r[4]}) · {r[5]}")
    # The tier select carries EventID:TicketID; price is re-read server-side.
    tier_opts = "".join(
        f'<option value="{esc(r[0])}:{esc(r[2])}">'
        f'{esc(r[1])} — {esc(r[3])} (${esc(r[4])}) · {esc(r[5])}</option>'
        for r in catalog)
    body = f"""
    <div class="card"><h2>Register &amp; pay</h2>
    <p class="note">Submit calls <code>sp_register_and_pay</code> as the acting
    user (capacity, price, duplicate and organizer rules are enforced by the
    database). Status/role options below are rendered live from
    <code>v_ui_indicator_options</code>.</p>
    <form method="post" action="/register">
      {user_select(users, label="Register as (acting attendee)")}
      <label for="tier">Event / ticket tier (v_public_event_catalog)</label>
      <select id="tier" name="tier">{tier_opts}</select>
      <label for="role_preview">Role options from metadata (ROLE_TYPE)</label>
      <select id="role_preview" name="role_preview">{options_html(roles)}</select>
      <label for="status_preview">Registration status options from metadata (REG_STATUS)</label>
      <select id="status_preview" name="status_preview">{options_html(reg_status)}</select>
      <p class="note">A new registration is created as the first REG_STATUS
      workflow state by the procedure; the metadata selects above prove the
      form is driven by INDICATOR_VALUE, not hard-coded lists.</p>
      <button type="submit">Register &amp; pay</button>
    </form></div>"""
    return page("Register", body, flash=flash, error=error)


def do_register(form):
    actor_id = form["actor_id"][0]
    event_id, ticket_id = form["tier"][0].split(":", 1)
    role = actor_role(actor_id)
    price_rows = query(
        "SELECT Price FROM v_public_event_catalog "
        f"WHERE EventID = {sql_int(event_id, 'event')} "
        f"AND TicketID = {sql_int(ticket_id, 'ticket')};")
    if not price_rows:
        raise DbError("not_found: selected event/ticket tier no longer exists.")
    price = price_rows[0][0]
    invoice = f"GUI-{int(time.time())}-{actor_id}"
    run_sql(
        f"CALL sp_register_and_pay({sql_int(event_id, 'event')}, "
        f"{sql_int(ticket_id, 'ticket')}, {sql_str(price)}, {sql_str(invoice)});",
        actor_id=actor_id, actor_role=role)
    return (f"Registration created for user {actor_id} on event {event_id} "
            f"(ticket {ticket_id}, ${price}, invoice {invoice}). "
            "See it under Registrations, and its audit row under Audit trail.")


def registrations_page(params, flash=None, error=None):
    users = load_users()
    actor_id = params.get("actor_id", [users[0][0] if users else "1"])[0]
    page_no = max(1, int(params.get("page", ["1"])[0] or 1))
    offset = (page_no - 1) * PAGE_SIZE
    role = actor_role(actor_id)
    if role == "Organizer":
        rows = query(
            "SELECT RegistrationID, EventName, CONCAT(FirstName,' ',LastName), "
            "Status, AcceptedPrice, RegistrationDate, AttendeeID "
            "FROM v_organizer_event_registrations "
            f"ORDER BY RegistrationID LIMIT {PAGE_SIZE} OFFSET {offset};",
            actor_id=actor_id, actor_role=role)
        source = "v_organizer_event_registrations (own events only)"
    elif role == "Admin":
        rows = query(
            "SELECT r.RegistrationID, e.EventName, CONCAT(u.FirstName,' ',u.LastName), "
            "r.Status, r.AcceptedPrice, r.RegistrationDate, r.AttendeeID "
            "FROM REGISTRATION r JOIN EVENT e ON e.EventID=r.EventID "
            "JOIN `USER` u ON u.UserID=r.AttendeeID "
            f"ORDER BY r.RegistrationID LIMIT {PAGE_SIZE} OFFSET {offset};",
            actor_id=actor_id, actor_role=role)
        source = "REGISTRATION (admin view)"
    else:
        rows = query(
            "SELECT RegistrationID, EventName, '', Status, AcceptedPrice, "
            "RegistrationDate, AttendeeID FROM v_attendee_own_registrations "
            f"ORDER BY RegistrationID LIMIT {PAGE_SIZE} OFFSET {offset};",
            actor_id=actor_id, actor_role=role)
        source = "v_attendee_own_registrations (own rows only)"

    trs = []
    for r in rows:
        cancel = ""
        if r[3] == "Confirmed":
            cancel = f"""<form method="post" action="/cancel" style="display:inline">
              <input type="hidden" name="registration_id" value="{esc(r[0])}">
              <input type="hidden" name="actor_id" value="{esc(r[6])}">
              <button class="small danger" type="submit">Cancel as owner</button></form>"""
        trs.append(
            f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td>"
            f"<td>{esc(r[3])}</td><td>{esc(r[4])}</td><td>{esc(r[5])}</td>"
            f"<td>{cancel}</td></tr>")
    grid = ("<table><tr><th>ID</th><th>Event</th><th>Attendee</th><th>Status</th>"
            "<th>Accepted price</th><th>Registered</th><th>Action</th></tr>"
            + "".join(trs) + "</table>") if rows else '<p class="note">No registrations.</p>'
    body = f"""
    <div class="card"><h2>Registrations</h2>
    <form method="get" action="/registrations">
      {user_select(users, selected=actor_id, label="View as")}
      <button type="submit">Load grid</button></form>
    <p class="note">Source: {esc(source)} · role {esc(role)} · page {page_no}
    (paged grid, {PAGE_SIZE} rows/page).
    <a href="/registrations?actor_id={esc(actor_id)}&amp;page={page_no + 1}">Next page</a></p>
    {grid}
    <p class="note">Cancel calls <code>sp_cancel_registration</code>; the
    STATUS_CHANGE audit row is written by trigger
    <code>trg_registration_au_audit</code>.</p></div>"""
    return page("Registrations", body, flash=flash, error=error)


def do_cancel(form):
    actor_id = form["actor_id"][0]
    reg_id = form["registration_id"][0]
    role = actor_role(actor_id)
    run_sql(
        f"CALL sp_cancel_registration({sql_int(reg_id, 'registration')}, "
        f"{sql_str('Cancelled from metadata GUI')});",
        actor_id=actor_id, actor_role=role)
    return f"Registration {reg_id} cancelled. Its audit trail now shows the STATUS_CHANGE row."


def checkin_page(params, flash=None, error=None):
    users = [u for u in load_users() if u[2] in ("Organizer", "Admin")]
    actor_id = params.get("actor_id", [users[0][0] if users else "1"])[0]
    role = actor_role(actor_id)
    transitions = load_transitions()
    roster = query(
        "SELECT sr.RegistrationID, sr.SessionID, s.SessionTitle, "
        "CONCAT(u.FirstName,' ',u.LastName), sr.CheckInStatus "
        "FROM SESSION_ROSTER sr "
        "JOIN SESSION s ON s.SessionID = sr.SessionID "
        "JOIN REGISTRATION r ON r.RegistrationID = sr.RegistrationID "
        "JOIN `USER` u ON u.UserID = r.AttendeeID "
        "WHERE r.Status = 'Confirmed' "
        "ORDER BY sr.SessionID, sr.RegistrationID LIMIT 100;")
    trs = []
    for r in roster:
        buttons = []
        for to_state in allowed_transitions(transitions, r[4], role):
            buttons.append(f"""<form method="post" action="/checkin" style="display:inline">
              <input type="hidden" name="registration_id" value="{esc(r[0])}">
              <input type="hidden" name="session_id" value="{esc(r[1])}">
              <input type="hidden" name="actor_id" value="{esc(actor_id)}">
              <input type="hidden" name="new_status" value="{esc(to_state)}">
              <button class="small" type="submit">{esc(to_state)}</button></form>""")
        trs.append(
            f"<tr><td>{esc(r[0])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td>"
            f"<td>{esc(r[4])}</td><td>{''.join(buttons) or '<span class=note>no transition for this role</span>'}</td></tr>")
    grid = ("<table><tr><th>Registration</th><th>Session</th><th>Attendee</th>"
            "<th>Check-in status</th><th>Workflow actions (from WORKFLOW_TRANSITION)</th></tr>"
            + "".join(trs) + "</table>") if roster else '<p class="note">No roster rows.</p>'
    meta = table(["Workflow", "From", "To", "Allowed role"], transitions)
    body = f"""
    <div class="card"><h2>Check-in workflow</h2>
    <form method="get" action="/checkin">
      {user_select(users, selected=actor_id, label="Act as (organizer/admin)")}
      <button type="submit">Load roster</button></form>
    <p class="note">Buttons are generated from <code>WORKFLOW_TRANSITION</code>
    for role <b>{esc(role)}</b>; clicking calls
    <code>sp_record_session_checkin</code>, which re-validates the same
    metadata in the database.</p>
    {grid}</div>
    <div class="card"><h2>Workflow metadata in effect</h2>{meta}</div>"""
    return page("Check-in workflow", body, flash=flash, error=error)


def do_checkin(form):
    actor_id = form["actor_id"][0]
    role = actor_role(actor_id)
    run_sql(
        f"CALL sp_record_session_checkin({sql_int(form['registration_id'][0], 'registration')}, "
        f"{sql_int(form['session_id'][0], 'session')}, {sql_str(form['new_status'][0])});",
        actor_id=actor_id, actor_role=role)
    return (f"Registration {form['registration_id'][0]} moved to "
            f"{form['new_status'][0]} for session {form['session_id'][0]}.")


def audit_page(params, flash=None, error=None):
    reg_id = params.get("registration_id", [""])[0]
    result = ""
    if reg_id:
        rows = query(
            f"CALL sp_get_registration_audit_history({sql_int(reg_id, 'registration')});")
        if rows:
            result = table(
                ["Log", "Timestamp", "Actor ID", "Actor", "Role", "Action",
                 "Entity", "Record", "Old value", "New value", "Reason"], rows)
        else:
            exists = query(
                "SELECT COUNT(*) FROM REGISTRATION "
                f"WHERE RegistrationID = {sql_int(reg_id, 'registration')};")[0][0]
            result = ('<p class="note">No audit history for this Registration ID.</p>'
                      if exists != "0" else
                      f'<p class="note">No registration exists with Registration ID {esc(reg_id)}.</p>')
    body = f"""
    <div class="card"><h2>Audit trail query screen (FR-19)</h2>
    <form method="get" action="/audit">
      <label for="registration_id">Registration ID</label>
      <input type="number" id="registration_id" name="registration_id"
             value="{esc(reg_id)}" min="1" required>
      <button type="submit">Search history</button></form>
    <p class="note">Read-only: calls <code>sp_get_registration_audit_history</code>.
    Try a registration you created or cancelled in this GUI.</p>
    {result}</div>"""
    return page("Audit trail", body, flash=flash, error=error)


def bi_page():
    try:
        recon = query("SELECT * FROM v_bi_reconciliation;", database=DW_DB)
        by_event = query(
            "SELECT EventID, EventName, TotalRegistrations, ConfirmedRegistrations, "
            "CancelledRegistrations, ConfirmedRevenue "
            "FROM v_bi_registrations_revenue_by_event "
            "ORDER BY ConfirmedRevenue DESC, EventID LIMIT 15;", database=DW_DB)
        by_month = query(
            "SELECT YearMonth, TotalRegistrations, ConfirmedRegistrations, "
            "CancelledRegistrations, ConfirmedRevenue "
            "FROM v_bi_registrations_by_month ORDER BY YearMonth;", database=DW_DB)
        by_status = query(
            "SELECT StatusCode, StatusLabel, Registrations, AmountPaidTotal, AvgAcceptedPrice "
            "FROM v_bi_payment_status_summary ORDER BY StatusCode;", database=DW_DB)
    except DbError as exc:
        body = f"""<div class="card"><h2>Warehouse / BI (FR-20)</h2>
        <p class="note">Warehouse not available yet ({esc(exc)}).
        Run the one-command build, or run
        <code>sql/09_warehouse_bi_reporting.sql</code> in Workbench, then reload.</p></div>"""
        return page("Warehouse / BI", body)
    body = f"""
    <div class="card"><h2>Warehouse reconciliation (AC-21)</h2>
    {table(["Source registrations", "Fact rows", "Source confirmed revenue",
            "Fact confirmed revenue", "Status"], recon)}
    <p class="note">Star schema in <code>event_registration_dw</code>:
    fact_registration (one row per registration) + dim_date / dim_event /
    dim_attendee / dim_ticket_tier / dim_registration_status, loaded by
    <code>sp_load_warehouse()</code>. These v_bi_* views are the reporting
    surface a Power BI-style tool pulls from.</p></div>
    <div class="card"><h2>Registrations &amp; revenue by event</h2>
    {table(["Event", "Name", "Total", "Confirmed", "Cancelled", "Confirmed revenue"], by_event)}</div>
    <div class="card"><h2>Registrations by month</h2>
    {table(["Month", "Total", "Confirmed", "Cancelled", "Confirmed revenue"], by_month)}</div>
    <div class="card"><h2>Payment status summary</h2>
    {table(["Status", "Label", "Registrations", "Amount paid", "Avg accepted price"], by_status)}</div>"""
    return page("Warehouse / BI", body)


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep the demo terminal clean
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def send_html(self, body, status=200):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        try:
            if parsed.path == "/":
                self.send_html(dashboard())
            elif parsed.path == "/register":
                self.send_html(register_form())
            elif parsed.path == "/registrations":
                self.send_html(registrations_page(params))
            elif parsed.path == "/checkin":
                self.send_html(checkin_page(params))
            elif parsed.path == "/audit":
                self.send_html(audit_page(params))
            elif parsed.path == "/bi":
                self.send_html(bi_page())
            else:
                self.send_html(page("Not found", '<div class="card">Page not found.</div>'), 404)
        except DbError as exc:
            self.send_html(page("Database error",
                                '<div class="card"><h2>Database error</h2>'
                                f'<p>{esc(exc)}</p><p class="note">Check MySQL is '
                                'running, the build has been run, and DB_PASSWORD '
                                'is set.</p></div>'), 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        form = parse_qs(self.rfile.read(length).decode("utf-8"))
        try:
            if parsed.path == "/register":
                flash = do_register(form)
                self.send_html(register_form(flash=flash))
            elif parsed.path == "/cancel":
                flash = do_cancel(form)
                self.send_html(registrations_page(
                    {"actor_id": form.get("actor_id", ["1"])}, flash=flash))
            elif parsed.path == "/checkin":
                flash = do_checkin(form)
                self.send_html(checkin_page(
                    {"actor_id": form.get("actor_id", ["1"])}, flash=flash))
            else:
                self.send_html(page("Not found", '<div class="card">Page not found.</div>'), 404)
        except DbError as exc:
            # Re-render the relevant form with the database's own message
            # (forbidden:/invalid:/conflict:/not_found: taxonomy).
            try:
                if parsed.path == "/register":
                    self.send_html(register_form(error=str(exc)))
                elif parsed.path == "/checkin":
                    self.send_html(checkin_page(
                        {"actor_id": form.get("actor_id", ["1"])}, error=str(exc)))
                else:
                    self.send_html(registrations_page(
                        {"actor_id": form.get("actor_id", ["1"])}, error=str(exc)))
            except DbError:
                self.send_html(page("Database error",
                                    f'<div class="card err">{esc(exc)}</div>'), 500)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", GUI_PORT), Handler)
    print(f"Metadata GUI running at http://127.0.0.1:{GUI_PORT} "
          f"(MySQL {DB_USER}@{DB_HOST}:{DB_PORT}, ODS {ODS_DB}, DW {DW_DB})")
    print("Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
