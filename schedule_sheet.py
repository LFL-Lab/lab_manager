"""Reads the group meeting schedule from the LFL Google Sheet.

The sheet stacks one block per semester, each with a `Date, Speaker, Topic`
header. Only rows whose first cell parses as a date are kept, so the block
layout and blank spacer rows don't matter.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime

SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
CITIZEN_DAY = "lab citizen day"
NO_MEETING_KEYWORDS = ("holiday", "march meeting", "no meeting", "cancel")
TITLES = {"dr", "dr.", "prof", "prof.", "professor"}

TALK, CITIZEN, NO_MEETING, UNKNOWN = "talk", "citizen", "no_meeting", "unknown"


@dataclass
class Meeting:
    day: date
    speaker: str
    topic: str = ""
    kind: str = UNKNOWN
    presenters: list = field(default_factory=list)
    unmatched: list = field(default_factory=list)


def fetch_rows(sheet_id, service_key, cell_range="A:C"):
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_info(service_key, scopes=SCOPES)
    service = build("sheets", "v4", credentials=creds, cache_discovery=False)
    result = service.spreadsheets().values().get(spreadsheetId=sheet_id, range=cell_range).execute()
    return result.get("values", [])


def parse_date(text):
    for fmt in ("%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    return None


def member_aliases(member):
    words = [w for w in member["name"].split() if w.lower() not in TITLES]
    aliases = {member["name"].lower(), " ".join(words).lower()}
    if words:
        aliases.add(words[0].lower())
    nicknames = member.get("nickname", [])
    if isinstance(nicknames, str):
        nicknames = [nicknames]
    aliases.update(n.lower() for n in nicknames)
    return aliases


def classify(meeting, members):
    speaker = meeting.speaker.lower()
    if speaker == CITIZEN_DAY:
        meeting.kind = CITIZEN
        return meeting
    if any(k in speaker for k in NO_MEETING_KEYWORDS):
        meeting.kind = NO_MEETING
        return meeting

    lookup = {alias: m for m in members for alias in member_aliases(m)}
    names = [n.strip() for n in re.split(r",|&|/|\band\b", meeting.speaker) if n.strip()]
    for name in names:
        member = lookup.get(name.lower())
        if member:
            meeting.presenters.append(member)
        else:
            meeting.unmatched.append(name)
    meeting.kind = TALK if meeting.presenters and not meeting.unmatched else UNKNOWN
    return meeting


def parse_schedule(rows, members):
    """Return {date: Meeting} for every dated row with a speaker."""
    schedule = {}
    for row in rows:
        cells = [c.strip() for c in row] + ["", "", ""]
        day = parse_date(cells[0]) if cells[0] else None
        if not day or not cells[1]:
            continue
        schedule[day] = classify(Meeting(day, cells[1], cells[2]), members)
    return schedule
