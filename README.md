# Lead desk: CRM workflow assistant

A small tool that helps a sales team keep a CRM clean. It flags overdue follow-ups and possible duplicate leads, gives each lead a priority with a reason, and suggests the next action. It only suggests. It never sends email and never merges, deletes or overwrites a record without a person approving it.

Live demo: [https://crmassistant-yanisa.streamlit.app/](https://crmassistant-yanisa.streamlit.app/)

## What it does

| Check               | How it works                                                                                                                                                                     |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Lead priority       | Gemini reads the note and gives a buying intent. Code then adjusts it using the follow-up date and deadlines in the note. Each lead gets High, Medium or Low and a short reason. |
| Duplicate check     | Plain code compares emails (lowercase, trimmed) and the last 10 digits of phone numbers. Matches are flagged with the reason. Nothing is merged or deleted.                      |
| Follow-up reminders | Plain code finds follow-ups before today. Leads with no date get a suggested date and next step. Existing dates are only changed when a person clicks Approve.                   |
| Note analysis       | Gemini returns a short summary, buying intent and one suggested next action for each note.                                                                                       |
| Activity log        | Every check, flag, suggestion, approval, rejection and AI error is written to `data/activity_log.csv`.                                                                           |

"Today" is fixed at 4 December 2026 in `src/config.py`, to match the assignment data.

## Setup

Requires Python 3.11 or newer.

    python -m venv venv
    source venv/Scripts/activate      # Git Bash on Windows
    # source venv/bin/activate        # macOS or Linux
    pip install -r requirements.txt
    cp .env.example .env

Then open `.env` and add your key.

## API provider and key

- Provider: Google Gemini, through the `google-genai` SDK.
- Get a free key from Google AI Studio (aistudio.google.com).
- Put it in `.env`. This file is in `.gitignore` and must never be committed.

      GEMINI_API_KEY=your_key_here
      GEMINI_MODEL=gemini-3.5-flash-lite

`GEMINI_MODEL` is read from the environment so the model can be changed without touching code. Model names change over time, so check Google AI Studio if you get a "model not found" error.

On Streamlit Community Cloud, paste the same two values into the app's Secrets box instead of using `.env`.

## Run

    streamlit run app.py

Click "Run CRM checks". The tabs show the lead table, duplicates, follow-ups and the activity log.

## Tests

    python -m pytest -v

The tests use a temporary copy of the sample data and mock the AI call, so they need no API key and make no network requests.

| Case                             | Test                                                    |
| -------------------------------- | ------------------------------------------------------- |
| Duplicate pair L-104 and L-105   | `test_duplicate_pair_is_flagged_not_removed`            |
| Overdue follow-up (L-101)        | `test_overdue_followup_is_found`                        |
| Lead with no follow-up date      | `test_missing_followups_get_suggested_dates`            |
| Future, low-urgency lead (L-103) | `test_future_low_urgency_lead_is_low`                   |
| AI rate limit                    | `test_ai_rate_limit_returns_error_and_rules_still_work` |
| Existing date not overwritten    | `test_existing_followup_is_not_overwritten`             |

## Design decisions

- **Code for rules, AI for notes.** Dates, email matching and overdue checks are exact, so they are plain code and give the same result every time. The AI is used only to read free text, which code cannot do well.
- **Nothing changes without approval.** Duplicates are flagged, not merged. Suggested dates are saved only after a person clicks Approve. The app never sends emails.
- **The AI is optional.** If the call fails (missing key, rate limit, timeout, overload, invalid reply), the app shows a clear error and keeps working. Priority then falls back to keyword rules. Temporary Gemini errors (500, 503, 504) are retried twice before giving up.
- **The AI reply is checked.** The intent must be High, Medium or Low, and the summary and next action must not be empty. Anything else is treated as an error.
- **Every priority has a reason**, so a salesperson can see why a lead ranks where it does.

## Known limits

- Data is stored in CSV files. On a hosted app the file system may reset when the app restarts, so approved dates and the log can be lost. A database would fix this.
- "Not a duplicate" and "Mark reviewed" are logged but not stored, so they reset when the app restarts.
- The free Gemini tier can be slow or rate limited. The AI is called once per lead each time checks run.
- Deadline detection in notes covers dates like "7 Dec" and phrases like "next week". It does not understand every way of writing a date.

## Project layout

    app.py               Streamlit interface
    src/config.py        Fixed date, file paths, follow-up rules
    src/storage.py       Read and write CSV files, activity log
    src/rules.py         Duplicates, overdue, suggested dates
    src/ai_assistant.py  Gemini call, validation, error handling
    src/priority.py      Combines AI intent and business rules
    data/leads.csv       Sample data (fake)
    tests/test_crm.py    Test cases
