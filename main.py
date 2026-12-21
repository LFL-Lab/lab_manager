"""
Sends LFL lab reminders: group meeting presentations (from the schedule
Google Sheet), weekly lab maintenance, and snacks. Runs once a day from
GitHub Actions; every reminder is recorded in duty_tracker.json so a late
or repeated run never sends twice.
"""
import json
import os
import sys
import traceback
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from config_loader import ConfigLoader
from email_notifier import EmailNotifier
from schedule_sheet import CITIZEN, NO_MEETING, TALK, UNKNOWN, fetch_rows, parse_schedule
from slack_notifier import SlackNotifier

__author__ = "Sadman Ahmed Shanto"

LA = ZoneInfo("America/Los_Angeles")
TRACKER_FILE = "duty_tracker.json"
DEFAULT_SHEET_ID = "1kQLwEUeWv7ywb9sl01XvSfcxGhOenPjpi5FYH4eUAkw"
REMINDER_LEAD_DAYS = 7
SENT_RETENTION_DAYS = 60
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

MEETING_SIGNATURE = "\n\nLooking Forward to it 🤩,\nLFL Bot."
SERVICE_SIGNATURE = "\n\nThank you for your service 🫡,\nLFL Bot."

MAINTENANCE_STEPS = [
    "Please schedule a Liquid Nitrogen Fill Up with Jivin (jseward@usc.edu) and refill our tank",
    "Purchase any outstanding item left on the Purchasing Wish list",
    "After you purchase something put it on the #purchasing channel",
    "Check Lab Inventory: napkins, water filters, gloves, masks, printing supply, compressed air",
    "Check Chemical Inventory",
    "Assess Water Filter Status",
    "Check cooling water temperature and pressure",
    "Fill up traps and dewars with LN2",
    "General Cleanup of the Lab (call people out if needed)",
    "Monitor waste labels and complete them if they are missing any information",
    "Issue a Waste Pick Up Request with EH&S if Accumulation Date on a label is almost 9 months or if you need to dispose of the waste ASAP",
    "Version Control and Back Up Code Base on GitHub",
]

SAFETY_REMINDERS = [
    "🌳 Wear O2 monitor while doing LN2 fill up",
    "🚪 Keep Back Room Door open while doing LN2 fill up",
    "🪤 Don't position yourself such that you are trapped by the dewar",
    "👖 Wear full pants on Lab Maintenance Day",
    "🚫 Don't reuse gloves",
    "🦠 Don't touch non-contaminated items with gloves",
    "🧤 Wear thermal gloves when working with LN2",
    "🥼🥽 Wear safety coat and goggles",
    "👥 Use the buddy system if not comfortable doing a task alone",
]


def maintenance_email(name):
    steps = "".join(f"☐ {s}\n" for s in MAINTENANCE_STEPS)
    safety = "".join(f"- {s}\n" for s in SAFETY_REMINDERS)
    return (
        f"Hi {name},\n\nThis is a reminder that next week it is your turn to do the LFL Lab Maintenance. "
        f"Please refer to the following checklist.\n\n{steps}"
        f"\n\nSome safety considerations from EH&S:\n{safety}" + SERVICE_SIGNATURE
    )


def first_name(member):
    words = [w for w in member["name"].split() if w.lower().rstrip(".") not in ("dr", "prof", "professor")]
    return words[0] if words else member["name"]


def admin_emails():
    return [e.strip() for e in os.environ.get("ADMIN_EMAIL", "").split(",") if e.strip()]


def env_flag(name):
    return os.environ.get(name, "false").strip().lower() == "true"


class LabNotificationSystem:
    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        self.today = datetime.now(LA).date()
        self.lab_members = ConfigLoader("lab_members.json").load_config()
        self.tracker = self.load_tracker()
        self.errors = []
        self._schedule = None

        self.presentation_time = os.environ.get("PRESENTATION_TIME") or "12:00 PM"
        self.location = os.environ.get("LOCATION") or "SSC 319"
        self.slack_channel = os.environ.get("SLACK_CHANNEL") or "#lfl-general-exclusive"
        self.sheet_id = os.environ.get("SCHEDULE_SHEET_ID") or DEFAULT_SHEET_ID
        self.sheet_range = os.environ.get("SCHEDULE_SHEET_RANGE") or "A:C"
        self.force_maintenance = env_flag("FORCE_MAINTENANCE_REMINDER")
        maintenance_day = os.environ.get("MAINTENANCE_DAY") or "Friday"
        if maintenance_day not in WEEKDAYS:
            raise ValueError(f"MAINTENANCE_DAY must be one of {WEEKDAYS}, got {maintenance_day!r}")
        self.maintenance_day = WEEKDAYS.index(maintenance_day)

        self.email_notifier = EmailNotifier(os.environ.get("GMAIL_USERNAME"), os.environ.get("GMAIL_PASSWORD"))
        self.slack_notifier = SlackNotifier(os.environ.get("SLACK_TOKEN"))
        self.calendar_manager = None
        if not dry_run:
            from calendar_manager import CalendarManager
            self.calendar_manager = CalendarManager()

    # ---------- plumbing ----------

    def run(self):
        print("=====================================")
        print(f"Lab notification system | {self.today} (America/Los_Angeles) | dry_run={self.dry_run}")
        print("=====================================")
        self.step("presentation", self.send_presentation_reminders)
        self.step("maintenance", self.send_lab_maintenance_reminders)
        self.step("snacks", self.send_lab_snacks_reminders)
        self.save_tracker()
        return self.errors

    def step(self, name, func):
        print(f"Handling {name} reminders...")
        try:
            func()
        except Exception:
            print(f"Error in {name} step:\n{traceback.format_exc()}")
            self.errors.append(f"[{name}]\n{traceback.format_exc()}")

    def load_tracker(self):
        with open(TRACKER_FILE) as f:
            tracker = json.load(f)
        tracker.pop("presentation", None)  # presenters now come from the schedule sheet
        tracker.setdefault("sent", [])
        return tracker

    def save_tracker(self):
        cutoff = self.today - timedelta(days=SENT_RETENTION_DAYS)
        self.tracker["sent"] = sorted(
            k for k in set(self.tracker["sent"]) if date.fromisoformat(k.split(":", 1)[1]) >= cutoff
        )
        if self.dry_run:
            print(f"[dry run] tracker would be: {self.tracker}")
            return
        with open(TRACKER_FILE, "w") as f:
            json.dump(self.tracker, f, indent=4)
            f.write("\n")

    def already_sent(self, key):
        return key in self.tracker["sent"]

    def mark_sent(self, key):
        self.tracker["sent"].append(key)

    def email(self, recipients, subject, message):
        if self.dry_run:
            print(f"[dry run] email to {recipients}: {subject}\n{message}\n")
            return
        self.email_notifier.send_email(recipients, subject, message)

    def slack(self, message):
        if self.dry_run:
            print(f"[dry run] slack {self.slack_channel}: {message}")
            return
        self.slack_notifier.send_message(self.slack_channel, message)

    def calendar_event(self, title, day, attendees, description=""):
        if self.dry_run:
            print(f"[dry run] calendar event '{title}' on {day} at {self.presentation_time} for {attendees}")
            return
        self.calendar_manager.create_timed_event(
            title=title, date=day, start_time_str=self.presentation_time,
            attendees=attendees, location=self.location, description=description,
        )

    def alert_admins(self, subject, message):
        admins = admin_emails()
        if not admins:
            print(f"ADMIN_EMAIL not set; would have sent '{subject}':\n{message}")
            return
        self.email(admins, subject, message)

    def schedule(self):
        if self._schedule is None:
            with open("service_key.json") as f:
                service_key = json.load(f)
            rows = fetch_rows(self.sheet_id, service_key, self.sheet_range)
            self._schedule = parse_schedule(rows, list(self.lab_members.values()))
        return self._schedule

    # ---------- presentations ----------

    def send_presentation_reminders(self):
        schedule = self.schedule()
        horizon = self.today + timedelta(days=REMINDER_LEAD_DAYS)
        for day in sorted(d for d in schedule if self.today < d <= horizon):
            meeting = schedule[day]
            key = f"meeting:{day}"
            if meeting.kind == UNKNOWN:
                self.alert_unknown_speaker(meeting)
                continue
            if self.already_sent(key):
                continue
            {TALK: self.remind_talk, CITIZEN: self.announce_citizen_day, NO_MEETING: self.announce_no_meeting}[meeting.kind](meeting)
            self.mark_sent(key)

        if not any(d > self.today for d in schedule):
            week = self.today - timedelta(days=self.today.weekday())
            key = f"schedule-empty:{week}"
            if not self.already_sent(key):
                self.alert_admins(
                    "LFL Bot: presentation schedule has no upcoming dates",
                    "The group meeting schedule sheet has no dates after today, so no presentation reminders "
                    f"will go out. Please add the next semester's block:\n"
                    f"https://docs.google.com/spreadsheets/d/{self.sheet_id}\n\nLFL Bot.",
                )
                self.mark_sent(key)

    def remind_talk(self, meeting):
        when = f"{meeting.day:%A, %B %d} at {self.presentation_time} in {self.location}"
        topic = f"\nTopic: {meeting.topic}" if meeting.topic else ""
        names = [m["name"] for m in meeting.presenters]
        print(f"Presentation on {meeting.day} by {', '.join(names)}")
        for presenter in meeting.presenters:
            others = [first_name(m) for m in meeting.presenters if m is not presenter]
            together = f" together with {', '.join(others)}" if others else ""
            self.email(
                [presenter["email"]],
                "LFL Lab Meeting Presentation",
                f"Hello {first_name(presenter)},\n\nYou are scheduled to present{together} at next week's lab meeting "
                f"on {when}.{topic}" + MEETING_SIGNATURE,
            )
        self.calendar_event(
            "Group Meeting Presentation by " + ", ".join(names),
            meeting.day,
            [m["email"] for m in meeting.presenters],
            description=meeting.topic,
        )

    def announce_citizen_day(self, meeting):
        print(f"Lab Citizen Day on {meeting.day}")
        link = os.environ.get("ONENOTE_LCD")
        guide = f" Don't know what to do?\nRefer to\n{link}" if link else ""
        self.slack(f"Reminder: No lab meeting next week, we will have a Lab Citizen Day on {meeting.day:%A, %B %d}.{guide}")
        self.calendar_event("Lab Citizen Day", meeting.day, [m["email"] for m in self.lab_members.values()])

    def announce_no_meeting(self, meeting):
        reason = meeting.speaker + (f" ({meeting.topic})" if meeting.topic else "")
        print(f"No meeting on {meeting.day}: {reason}")
        self.slack(f"Reminder: No lab meeting on {meeting.day:%A, %B %d} - {reason}")

    def alert_unknown_speaker(self, meeting):
        key = f"unknown-speaker:{meeting.day}"
        if self.already_sent(key):
            return
        print(f"Unknown speaker(s) on {meeting.day}: {meeting.unmatched}")
        self.alert_admins(
            "LFL Bot: unknown speaker in presentation schedule",
            f"The schedule lists '{meeting.speaker}' for {meeting.day:%A, %B %d}, but I can't match "
            f"{', '.join(repr(n) for n in meeting.unmatched)} to anyone in lab_members.json, so no reminder was sent.\n\n"
            "Fix: add the person to lab_members.json (or add a \"nickname\" to an existing member), re-encrypt it, "
            "and push. The reminder goes out on the next run.\n\nLFL Bot.",
        )
        self.mark_sent(key)

    # ---------- duties ----------

    def next_member(self, members, current_id):
        ids = [m["id"] for m in members]
        if not ids:
            return None
        if current_id not in ids:
            return members[0]
        return members[(ids.index(current_id) + 1) % len(ids)]

    def send_lab_maintenance_reminders(self):
        key = f"maintenance:{self.today}"
        if not self.force_maintenance and (self.today.weekday() != self.maintenance_day or self.already_sent(key)):
            return
        eligible = [m for m in self.lab_members.values() if m["role"] in ("PhD Student", "Post-Doc")]
        maintainer = self.next_member(eligible, self.tracker.get("maintenance"))
        if not maintainer:
            raise RuntimeError("No PhD students or post-docs in lab_members.json for maintenance duty")

        print(f"Maintenance week by - {maintainer['name']}")
        message = maintenance_email(maintainer["name"])
        self.email([maintainer["email"]], "Lab Maintenance Reminder", message)

        start = self.today + timedelta(days=7 - self.today.weekday())  # next Monday
        if self.dry_run:
            print(f"[dry run] all-day maintenance event {start} to {start + timedelta(days=4)}")
        else:
            self.calendar_manager.create_event(
                title=f"Lab Maintenance by {maintainer['name']}",
                description=message,
                start_date=start.isoformat(),
                end_date=(start + timedelta(days=5)).isoformat(),  # end is exclusive -> through Friday
                attendees=[maintainer["email"]],
                location=self.location,
                all_day=True,
            )
        self.tracker["maintenance"] = maintainer["id"]
        self.mark_sent(key)

    def send_lab_snacks_reminders(self):
        tomorrow = self.today + timedelta(days=1)
        meeting = self.schedule().get(tomorrow)
        key = f"snacks:{tomorrow}"
        if not meeting or meeting.kind != TALK or self.already_sent(key):
            return
        eligible = [m for m in self.lab_members.values() if m["role"] != "Undergraduate Student"]
        person = self.next_member(eligible, self.tracker.get("snacks"))
        if not person:
            return
        print(f"Snacks bought by - {person['name']}")
        self.email(
            [person["email"]],
            "Lab Snacks Reminder",
            f"Hello {first_name(person)},\n\nThis is a reminder for you to bring snacks for the lab meeting "
            f"tomorrow ({tomorrow:%A, %B %d})." + SERVICE_SIGNATURE,
        )
        self.tracker["snacks"] = person["id"]
        self.mark_sent(key)


def report_failure(errors, dry_run=False):
    body = (
        "System Generated Error Message:\n" + "=" * 30 + "\n\n" + "\n\n".join(errors) +
        "\n\nCommon fix:\n" + "=" * 30 + "\n\n"
        "If the error mentions an expired or revoked Google token: run `python main.py` locally once "
        "(it opens a browser to re-authenticate and rewrites token.pickle), re-encrypt token.pickle into "
        "token.pickle.enc, and push.\n"
    )
    admins = admin_emails()
    if dry_run or not admins:
        print(body)
        return
    try:
        EmailNotifier(os.environ.get("GMAIL_USERNAME"), os.environ.get("GMAIL_PASSWORD")).send_email(
            admins, "Lab Notification System Error", body
        )
    except Exception as e:
        print(f"Could not email admins about the failure: {e}")


if __name__ == "__main__":
    dry_run = env_flag("DRY_RUN")
    try:
        errors = LabNotificationSystem(dry_run=dry_run).run()
    except Exception:
        errors = [f"[startup]\n{traceback.format_exc()}"]
        print(errors[0])
    if errors:
        report_failure(errors, dry_run)
        sys.exit(1)
