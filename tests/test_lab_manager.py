import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from main import LabNotificationSystem  # noqa: E402
from schedule_sheet import CITIZEN, NO_MEETING, TALK, UNKNOWN, parse_schedule  # noqa: E402

MEMBERS = {
    "1": {"id": "1", "name": "Elizabeth Kunz", "nickname": "Liz", "email": "liz@x", "role": "Undergraduate Student"},
    "2": {"id": "2", "name": "Leo", "nickname": ["Lio", "Lionel"], "email": "leo@x", "role": "PhD Student"},
    "3": {"id": "3", "name": "Professor Eli Levenson-Falk", "email": "eli@x", "role": "PI"},
    "4": {"id": "4", "name": "Dr. Daria Kowsari", "email": "daria@x", "role": "Post-Doc"},
    "5": {"id": "5", "name": "Malida Hecht", "email": "malida@x", "role": "PhD Student"},
}

ROWS = [
    ["", "", ""],
    ["Date", "Speaker", "Topic (optional)"],
    ["1/12/27", "Liz", "Quasiparticles (20 min)"],
    ["1/19/27", "Lab Citizen Day"],
    ["1/26/27", "Holiday", "Eli out"],
    ["2/2/27", "Lio & Daria"],
    ["2/9/27", "Sacha"],
    ["2/16/27", "March Meeting", "MM prep talk"],
    ["2/23/27", ""],
    [],
    ["Date", "Speaker", "Topic (optional)"],
    ["3/2/27", "Professor Eli Levenson-Falk"],
]


class ScheduleParsingTest(unittest.TestCase):
    def setUp(self):
        self.schedule = parse_schedule(ROWS, list(MEMBERS.values()))

    def test_skips_headers_blanks_and_empty_speakers(self):
        self.assertNotIn(date(2027, 2, 23), self.schedule)
        self.assertEqual(len(self.schedule), 7)

    def test_matches_nickname_and_keeps_topic(self):
        talk = self.schedule[date(2027, 1, 12)]
        self.assertEqual(talk.kind, TALK)
        self.assertEqual([m["id"] for m in talk.presenters], ["1"])
        self.assertEqual(talk.topic, "Quasiparticles (20 min)")

    def test_multiple_presenters_and_titles(self):
        self.assertEqual([m["id"] for m in self.schedule[date(2027, 2, 2)].presenters], ["2", "4"])
        self.assertEqual([m["id"] for m in self.schedule[date(2027, 3, 2)].presenters], ["3"])

    def test_non_talk_rows(self):
        self.assertEqual(self.schedule[date(2027, 1, 19)].kind, CITIZEN)
        self.assertEqual(self.schedule[date(2027, 1, 26)].kind, NO_MEETING)
        self.assertEqual(self.schedule[date(2027, 2, 16)].kind, NO_MEETING)

    def test_unknown_speaker(self):
        meeting = self.schedule[date(2027, 2, 9)]
        self.assertEqual(meeting.kind, UNKNOWN)
        self.assertEqual(meeting.unmatched, ["Sacha"])


class ReminderTest(unittest.TestCase):
    def setUp(self):
        self.cwd = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)
        Path("lab_members.json").write_text(json.dumps(MEMBERS))
        Path("duty_tracker.json").write_text(json.dumps({"presentation": "8", "maintenance": "5", "snacks": "9"}))
        os.environ["ADMIN_EMAIL"] = "admin1@x, admin2@x"
        os.environ["MAINTENANCE_DAY"] = "Friday"
        self.system = LabNotificationSystem(dry_run=True)
        self.system._schedule = parse_schedule(ROWS, list(MEMBERS.values()))
        self.sent = []
        self.system.email = lambda to, subject, body: self.sent.append(("email", tuple(to), subject))
        self.system.slack = lambda msg: self.sent.append(("slack", msg))
        self.system.calendar_event = lambda title, day, attendees, description="": self.sent.append(("event", title, day))

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def run_on(self, day):
        self.system.today = day
        self.sent.clear()
        self.assertEqual(self.system.run(), [])
        return list(self.sent)

    def test_talk_reminder_sent_exactly_once_a_week_ahead(self):
        sent = self.run_on(date(2027, 1, 5))
        self.assertIn(("email", ("liz@x",), "LFL Lab Meeting Presentation"), sent)
        self.assertIn(("event", "Group Meeting Presentation by Elizabeth Kunz", date(2027, 1, 12)), sent)
        again = self.run_on(date(2027, 1, 5))
        self.assertFalse([s for s in again if s[0] == "email" and s[2] == "LFL Lab Meeting Presentation"])

    def test_missed_day_is_caught_up_within_window(self):
        sent = self.run_on(date(2027, 1, 7))
        self.assertIn(("email", ("liz@x",), "LFL Lab Meeting Presentation"), sent)

    def test_unknown_speaker_alerts_admins_once(self):
        first = self.run_on(date(2027, 2, 2))
        self.assertIn(("email", ("admin1@x", "admin2@x"), "LFL Bot: unknown speaker in presentation schedule"), first)
        second = self.run_on(date(2027, 2, 3))
        self.assertNotIn(("email", ("admin1@x", "admin2@x"), "LFL Bot: unknown speaker in presentation schedule"), second)

    def test_snacks_only_before_real_talks(self):
        self.assertTrue(any(s[2] == "Lab Snacks Reminder" for s in self.run_on(date(2027, 1, 11)) if s[0] == "email"))
        self.assertFalse(any(s[0] == "email" and s[2] == "Lab Snacks Reminder" for s in self.run_on(date(2027, 1, 25))))

    def test_maintenance_rotates_once_on_maintenance_day(self):
        sent = self.run_on(date(2027, 1, 8))  # Friday
        self.assertIn(("email", ("leo@x",), "Lab Maintenance Reminder"), sent)
        self.assertEqual(self.system.tracker["maintenance"], "2")
        self.assertFalse([s for s in self.run_on(date(2027, 1, 8)) if s[0] == "email" and s[2] == "Lab Maintenance Reminder"])

    def test_empty_schedule_alerts_admins(self):
        sent = self.run_on(date(2027, 6, 1))
        self.assertIn(("email", ("admin1@x", "admin2@x"), "LFL Bot: presentation schedule has no upcoming dates"), sent)

    def test_dry_run_leaves_tracker_file_untouched(self):
        self.run_on(date(2027, 1, 8))
        self.assertIn("presentation", json.loads(Path("duty_tracker.json").read_text()))


if __name__ == "__main__":
    unittest.main()
