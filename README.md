# LFL Lab Manager

Reminder bot for the [Levenson-Falk Lab](https://dornsife.usc.edu/lfl/) at USC. It runs once a day on GitHub Actions (around 7 AM Pacific, often a few hours late; that's fine) and sends:

| Reminder | When | Who gets it |
|---|---|---|
| **Presentation** | 7 days before each meeting listed in the [schedule sheet](https://docs.google.com/spreadsheets/d/1kQLwEUeWv7ywb9sl01XvSfcxGhOenPjpi5FYH4eUAkw) | The speaker, by email and calendar invite |
| **Lab Citizen Day / no meeting** | 7 days before | Slack `#lfl-general-exclusive`; a Citizen Day calendar event goes to everyone |
| **Snacks** | The day before a meeting that has a talk | Next person in the rotation, excluding undergrads |
| **Lab maintenance** | Every `MAINTENANCE_DAY` (Friday) | Next PhD student or post-doc, with the checklist and a Mon–Fri calendar block |

Each reminder is logged in `duty_tracker.json`, which the bot commits back to the repo. That way nothing is sent twice, and a run that GitHub skips is caught up the next day.

**Admins** are the emails in the `ADMIN_EMAIL` secret, currently Saikat and Malida. They get an email when something breaks or the schedule needs attention.

---

## Common tasks

### Start a new semester or change the schedule

Edit the [schedule sheet](https://docs.google.com/spreadsheets/d/1kQLwEUeWv7ywb9sl01XvSfcxGhOenPjpi5FYH4eUAkw). The bot reads it every run, so no code change is needed.

- Add a block with a `Date | Speaker | Topic (optional)` header, then one row per meeting. Blank rows between blocks are fine.
- **The meeting weekday comes from the dates you type**, so Monday one semester and Tuesday the next just works. Use `1/12/27` or `1/12/2027`.
- **Speaker** can be:
  - a person's first name, full name, or a `nickname` from the roster, such as `Liz`. Several people: `Liz & Leo`.
  - `Lab Citizen Day`.
  - anything containing `Holiday`, `March Meeting`, `No meeting` or `Cancel`, which means no meeting that week.
- Leave Speaker blank for a date that isn't decided yet. The bot ignores the row.

If the sheet has no future dates, the admins get a weekly email asking for the next semester. If a speaker's name doesn't match anyone in the roster, the admins get an email and no reminder is sent. Fix the roster (below), and the reminder goes out on the next run.

### Change the meeting time, room, maintenance day, Slack channel or admins

These are GitHub secrets. Go to **Settings → Secrets and variables → Actions** in this repo and edit the value. Or use the [`gh` CLI](https://cli.github.com/):

```bash
gh secret set PRESENTATION_TIME -R LFL-Lab/lab_manager -b "1:00 PM"
gh secret set LOCATION          -R LFL-Lab/lab_manager -b "SSC 319"
gh secret set MAINTENANCE_DAY   -R LFL-Lab/lab_manager -b "Friday"
gh secret set ADMIN_EMAIL       -R LFL-Lab/lab_manager -b "a@usc.edu, b@usc.edu"
```

### Add or remove a lab member

The roster lives in `lab_members.json`. It contains emails, so only the encrypted copy `lab_members.json.enc` is committed. You need the roster key, which is the value of the `SECRET_KEY_LAB` secret; ask an admin.

```bash
git clone https://github.com/LFL-Lab/lab_manager.git && cd lab_manager
read -rs "LAB_KEY?Roster key: " && export LAB_KEY     # zsh (macOS). In bash: read -rsp "Roster key: " LAB_KEY && export LAB_KEY

# decrypt
openssl aes-256-cbc -d -a -pbkdf2 -in lab_members.json.enc -out lab_members.json -pass env:LAB_KEY

# ...edit lab_members.json...

# re-encrypt, commit, push
openssl aes-256-cbc -salt -a -e -pbkdf2 -in lab_members.json -out lab_members.json.enc -pass env:LAB_KEY
git add lab_members.json.enc && git commit -m "Update lab roster" && git push
```

Never commit `lab_members.json` itself; `.gitignore` blocks it. Optionally, run `./scripts/setup_hooks.sh` once: it adds a pre-commit hook that re-encrypts the roster for you whenever you edit it.

Entry format (the key and `id` must match and must be unique; don't reuse an old id):

```json
"11": {"id": "11", "name": "Jane Doe", "nickname": "JD", "email": "jdoe@usc.edu", "role": "PhD Student"}
```

- `role` decides the duties. `PhD Student` and `Post-Doc` do maintenance. Everyone except `Undergraduate Student` does snacks. `PI` only presents.
- `nickname` is optional. It can be a string or a list such as `["Lio", "Lionel"]`. Add one when the sheet uses a name other than the person's first name.

### Re-send a missed maintenance reminder, or test without sending anything

Go to **Actions → LFL Lab Manager → Run workflow**:

- `force_maintenance: true` sends this week's maintenance reminder now.
- `dry_run: true` prints every email, Slack post and calendar event it *would* send, without sending or saving anything. Use it after any change.

### Change the maintenance checklist or email wording

Edit `MAINTENANCE_STEPS`, `SAFETY_REMINDERS` or the message text in `main.py`, then push. Run the tests first (see below).

---

## When the bot emails "Lab Notification System Error"

Open the failed run under the **Actions** tab to see the full log. Common causes:

| Error mentions | Fix |
|---|---|
| `token.pickle` / `invalid_grant` / expired or revoked | The Google Calendar login expired. On your own computer, run `python main.py` once. A browser opens; sign in as the **lab bot Google account**. Then re-encrypt with `SECRET_KEY` and push: `openssl aes-256-cbc -salt -a -e -pbkdf2 -in token.pickle -out token.pickle.enc -pass pass:$SECRET_KEY`. You also need the decrypted `client_secret.json` (same key, `-d` instead of `-e`). |
| `The caller does not have permission` (Sheets) | The schedule sheet isn't shared with the bot. Share it (Viewer) with the `client_email` in `service_key.json` (`lfl-59@lfl-meeting-scheduler.iam.gserviceaccount.com`). |
| `SMTPAuthenticationError` | The Gmail app password changed. Make a new one for the bot Gmail account and update `GMAIL_PASSWORD`. |
| Slack `invalid_auth` / `not_in_channel` | Update `SLACK_TOKEN`, or invite the bot to the channel. |
| `bad decrypt` in the "Decrypt" step | A file was encrypted with the wrong key. Re-encrypt it with the key in `SECRET_KEY_LAB` (roster) or `SECRET_KEY` (everything else). |

A failure in one reminder doesn't block the others. The ones that did go out are still recorded.

---

## Setup reference

### Secrets

| Secret | Purpose |
|---|---|
| `SECRET_KEY` | Decrypts `client_secret.json.enc`, `token.pickle.enc` and `service_key.json.enc` |
| `SECRET_KEY_LAB` | Decrypts `lab_members.json.enc` (falls back to `SECRET_KEY`) |
| `GMAIL_USERNAME`, `GMAIL_PASSWORD` | The bot's Gmail account and its app password |
| `SLACK_TOKEN` | Slack bot token |
| `ADMIN_EMAIL` | Comma-separated emails that get error and schedule alerts |
| `ONENOTE_LCD` | Link to the Lab Citizen Day to-do list, included in the Slack notice |
| `PRESENTATION_TIME`, `LOCATION`, `MAINTENANCE_DAY` | Optional. Default `12:00 PM`, `SSC 319`, `Friday` |
| `SLACK_CHANNEL`, `SCHEDULE_SHEET_ID` | Optional. Default `#lfl-general-exclusive` and the sheet linked above |

GitHub never shows a secret's value again after it's saved, so admins should keep `SECRET_KEY` and `SECRET_KEY_LAB` in the lab's password manager.

Under **Settings → Actions → General → Workflow permissions**, "Read and write permissions" must be on so the bot can commit `duty_tracker.json`.

### Files

| File | What it is |
|---|---|
| `main.py` | All reminder logic, plus the maintenance checklist |
| `schedule_sheet.py` | Reads the schedule sheet and matches speakers to the roster |
| `calendar_manager.py`, `email_notifier.py`, `slack_notifier.py` | Google Calendar, Gmail and Slack wrappers |
| `duty_tracker.json` | Rotation position and log of sent reminders. Managed by the bot; don't hand-edit unless fixing the rotation. |
| `*.enc` | Encrypted credentials and roster |
| `tests/` | Unit tests; the workflow runs them before every run |
| `mm_calendar.py` | Separate helper, not part of the daily run. It creates calendar events from APS March Meeting talk URLs: fill in `url_list`, set `MM_calendar_ID` and `MM_TIMEZONE` in `.env`, and run it. |

### Running locally

```bash
pip install -r requirements.txt                 # Python 3.10+
python -m unittest discover -s tests            # no credentials needed
DRY_RUN=true python main.py                     # needs decrypted service_key.json and lab_members.json
```
