#!/usr/bin/env python3
"""Unit tests for the GUI's pure helpers (no database needed).

Run:  python3 -m unittest app/gui/test_app.py   (from project/)
  or: python3 app/gui/test_app.py
Covers AC-22 (metadata-driven GUI): workflow buttons are generated from
WORKFLOW_TRANSITION rows, so changing the metadata changes the buttons.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app  # noqa: E402

TRANSITIONS = [
    ["SESSION_CHECKIN", "Enrolled", "CheckedIn", "Organizer"],
    ["SESSION_CHECKIN", "Enrolled", "CheckedIn", "Admin"],
    ["SESSION_CHECKIN", "Enrolled", "NoShow", "Organizer"],
    ["SESSION_CHECKIN", "Enrolled", "NoShow", "Admin"],
    ["SESSION_CHECKIN", "CheckedIn", "Enrolled", "Admin"],
    ["SESSION_CHECKIN", "NoShow", "Enrolled", "Admin"],
]


class TestMetadataWorkflowButtons(unittest.TestCase):
    def test_organizer_buttons_from_enrolled(self):
        self.assertEqual(
            app.allowed_transitions(TRANSITIONS, "Enrolled", "Organizer"),
            ["CheckedIn", "NoShow"])

    def test_only_admin_can_reset_checked_in(self):
        self.assertEqual(
            app.allowed_transitions(TRANSITIONS, "CheckedIn", "Organizer"), [])
        self.assertEqual(
            app.allowed_transitions(TRANSITIONS, "CheckedIn", "Admin"),
            ["Enrolled"])

    def test_attendee_gets_no_workflow_buttons(self):
        self.assertEqual(
            app.allowed_transitions(TRANSITIONS, "Enrolled", "Attendee"), [])

    def test_changing_metadata_changes_buttons(self):
        changed = TRANSITIONS + [
            ["SESSION_CHECKIN", "Enrolled", "Cancelled", "Admin"]]
        self.assertEqual(
            app.allowed_transitions(changed, "Enrolled", "Admin"),
            ["CheckedIn", "NoShow", "Cancelled"])


class TestSqlHelpers(unittest.TestCase):
    def test_sql_str_escapes_quotes(self):
        self.assertEqual(app.sql_str("O'Brien"), "'O''Brien'")

    def test_sql_int_rejects_non_numbers(self):
        with self.assertRaises(app.DbError):
            app.sql_int("1; DROP TABLE USER")

    def test_parse_rows_handles_null(self):
        self.assertEqual(app.parse_rows("1\tNULL\tConfirmed\n"),
                         [["1", "", "Confirmed"]])


if __name__ == "__main__":
    unittest.main()
