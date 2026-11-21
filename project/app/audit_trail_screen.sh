#!/usr/bin/env bash
# =============================================================================
# app/audit_trail_screen.sh — Audit Trail Query Screen (FR-19 / AC-19)
# Smart Academic Event Registration and Attendee Management System
#
# Read-only screen: search one REGISTRATION's full audit history by
# Registration ID and view who did what, when — in chronological order.
# Columns shown: Timestamp | Actor (ID, name, role) | Action |
#                Field/change (old value -> new value) | Reason
#
# READ-ONLY BY DESIGN: this script issues only SELECT statements — one call to
# sp_get_registration_audit_history() plus one REGISTRATION existence check.
# It never INSERTs, UPDATEs or DELETEs. Audit rows stay immutable (BR-12 /
# SEC-08): the underlying AUDIT_LOG is append-only and the read view is not
# updatable, so tampering through this screen is rejected by the database.
#
# Empty states:
#   * Registration exists but has no audit rows:
#         "No audit history for this Registration ID"
#   * No such registration:
#         "No registration exists with Registration ID <id>."
#
# Access: Admin only. Run as an Admin-role MySQL login (role_admin), e.g. root
# for a local demo build. The view and procedure are granted to role_admin
# only; AUDIT_LOG itself remains admin-only SELECT.
#
# Usage:
#   ./app/audit_trail_screen.sh [REGISTRATION_ID]
#   (with no argument, the script prompts for the Registration ID)
#
# Connection (same variables as build/build_database.sh):
#   DB_HOST (default 127.0.0.1), DB_PORT (default 3306),
#   DB_USER (default root), DB_PASSWORD (required), DB_NAME (default event_registration)
# =============================================================================
set -euo pipefail

: "${DB_HOST:=127.0.0.1}"
: "${DB_PORT:=3306}"
: "${DB_USER:=root}"
: "${DB_NAME:=event_registration}"
: "${DB_PASSWORD:?ERROR: Set DB_PASSWORD environment variable before running the Audit Trail screen.}"

if [[ $# -ge 1 ]]; then
    REGISTRATION_ID="$1"
else
    printf 'Registration ID: '
    read -r REGISTRATION_ID
fi

if ! [[ "$REGISTRATION_ID" =~ ^[0-9]+$ ]]; then
    echo "ERROR: Registration ID must be a number (got '${REGISTRATION_ID}')." >&2
    exit 1
fi

command -v mysql >/dev/null 2>&1 || { echo "ERROR: 'mysql' client not found on PATH. Install the MySQL client first." >&2; exit 1; }

mysql_cmd() {
    MYSQL_PWD="$DB_PASSWORD" mysql \
        --protocol=TCP \
        --host="$DB_HOST" \
        --port="$DB_PORT" \
        --user="$DB_USER" \
        --database="$DB_NAME" "$@"
}

# 1. Does the registration exist? (tells the two empty states apart)
REG_EXISTS="$(mysql_cmd --batch --skip-column-names \
    -e "SELECT COUNT(*) FROM \`REGISTRATION\` WHERE RegistrationID = ${REGISTRATION_ID};")"

if [[ "$REG_EXISTS" == "0" ]]; then
    echo "No registration exists with Registration ID ${REGISTRATION_ID}."
    exit 0
fi

# 2. How many audit rows does this registration have?
HISTORY_COUNT="$(mysql_cmd --batch --skip-column-names \
    -e "SELECT COUNT(*) FROM \`v_audit_trail_by_registration\` WHERE RecordID = '${REGISTRATION_ID}';")"

if [[ "$HISTORY_COUNT" == "0" ]]; then
    echo "No audit history for this Registration ID"
    exit 0
fi

# 3. Full history, chronological order (Timestamp | Actor | Action | Change | Reason)
echo "Audit Trail — Registration ID ${REGISTRATION_ID} (${HISTORY_COUNT} entr$( [[ "$HISTORY_COUNT" == "1" ]] && echo 'y' || echo 'ies' ))"
mysql_cmd --table \
    -e "CALL \`sp_get_registration_audit_history\`(${REGISTRATION_ID});"
