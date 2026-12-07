import re
import sys
from datetime import date

from src import config, storage
from src.rules import has_date

LEVELS = ["Low", "Medium", "High"]
NEAR_DEADLINE_DAYS = 7
STALE_DAYS = 14

BUYING_SIGNALS = {
    "demo": "demo requested",
    "pricing": "asked for pricing",
    "price": "asked for pricing",
    "quote": "asked for a quote",
    "proposal": "asked for a proposal",
    "availability": "asked about availability",
    "decision-maker": "decision-maker involved",
}

NEAR_TERM_WORDS = {
    "today": "needed today",
    "tomorrow": "needed tomorrow",
    "this week": "needed this week",
    "next week": "needed next week",
    "immediately": "needed immediately",
    "asap": "marked as urgent",
    "urgent": "marked as urgent",
}

LOW_URGENCY_WORDS = {
    "next quarter": "planning for next quarter",
    "exploring": "still exploring options",
    "researching": "still researching",
    "no rush": "no rush",
    "next year": "planning for next year",
}

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
MONTH_PATTERN = "|".join(MONTHS)
DAY_FIRST = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTH_PATTERN})[a-z]*\b", re.I)
MONTH_FIRST = re.compile(rf"\b({MONTH_PATTERN})[a-z]*\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)


def shift(level: str, step: int) -> str:
    index = LEVELS.index(level) + step
    return LEVELS[max(0, min(index, len(LEVELS) - 1))]


def find_deadline(note: str, today: date) -> date | None:
    pairs = [(int(day), month) for day, month in DAY_FIRST.findall(note)]
    pairs += [(int(day), month) for month, day in MONTH_FIRST.findall(note)]

    candidates = []
    for day, month in pairs:
        try:
            found = date(today.year, MONTHS[month.lower()], day)
        except ValueError:
            continue
        if 0 <= (found - today).days <= NEAR_DEADLINE_DAYS:
            candidates.append(found)
    return min(candidates) if candidates else None


def first_match(text: str, words: dict[str, str]) -> str | None:
    for word, phrase in words.items():
        if word in text:
            return phrase
    return None


def buying_phrases(text: str) -> list[str]:
    return list(dict.fromkeys(p for w, p in BUYING_SIGNALS.items() if w in text))


def keyword_intent(text: str) -> str:
    return "High" if buying_phrases(text) else "Medium"


def days_overdue(row: dict, today: date) -> int:
    due = row["next_followup"]
    return (today - due).days if has_date(due) and due < today else 0


def days_since_contact(row: dict, today: date) -> int | None:
    last = row["last_contact"]
    return (today - last).days if has_date(last) else None


def score_lead(row: dict, ai_result: dict, today: date = config.TODAY) -> dict:
    note = row["note"]
    text = note.lower()
    reasons = []

    if "error" in ai_result:
        level, source = keyword_intent(text), "fallback"
    else:
        level, source = ai_result["intent"], "ai"

    signals = buying_phrases(text)
    reasons.extend(signals[:2])

    deadline = find_deadline(note, today)
    near_term = first_match(text, NEAR_TERM_WORDS)
    overdue = days_overdue(row, today)
    is_urgent = deadline is not None or near_term is not None

    if deadline:
        reasons.append(f"deadline {deadline.day} {deadline.strftime('%b')}")
    elif near_term:
        reasons.append(near_term)
    if overdue:
        reasons.append(f"follow-up {overdue} day{'s' if overdue != 1 else ''} overdue")

    low_urgency = first_match(text, LOW_URGENCY_WORDS)
    if is_urgent or overdue:
        level = shift(level, 1)
    elif low_urgency:
        level = shift(level, -1)
        reasons.append(f"{low_urgency}, no deadline")

    quiet_days = days_since_contact(row, today)
    if quiet_days is not None and quiet_days > STALE_DAYS:
        if not signals and not is_urgent and not overdue:
            level = "Low"
            reasons.append(f"no contact for {quiet_days} days")

    if not reasons:
        reasons.append(f"note suggests {level.lower()} buying intent")

    reason = "; ".join(reasons)
    return {"priority": level, "reason": reason[0].upper() + reason[1:] + ".", "source": source}


if __name__ == "__main__":
    offline = len(sys.argv) > 1 and sys.argv[1] == "offline"
    if not offline:
        from src.ai_assistant import analyse_note

    for row in storage.load_leads().to_dict("records"):
        ai_result = {"error": "offline run"} if offline else analyse_note(row["note"])
        result = score_lead(row, ai_result)
        print(f"{row['id']} {row['name']}: {result['priority']} ({result['source']})")
        print(f"  {result['reason']}")