import re
from datetime import date, timedelta

import pandas as pd

from src import config, storage


def has_date(value) -> bool:
    return not pd.isna(value)


def normalise_email(email: str) -> str:
    return str(email).strip().lower()


def normalise_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone))
    # shorter numbers are ignored so they cannot cause false matches
    return digits[-10:] if len(digits) >= 10 else ""


def build_reason(id_a: str, id_b: str, matched: dict[str, str]) -> str:
    parts = [f"{field} ({value})" for field, value in matched.items()]
    return f"{id_a} and {id_b} have the same " + " and ".join(parts) + "."


def find_duplicates(df: pd.DataFrame) -> list[dict]:
    rows = df.to_dict("records")
    found = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a, b = rows[i], rows[j]
            matched = {}

            email_a = normalise_email(a["email"])
            if email_a and email_a == normalise_email(b["email"]):
                matched["email"] = email_a

            phone_a = normalise_phone(a["phone"])
            if phone_a and phone_a == normalise_phone(b["phone"]):
                matched["phone"] = phone_a

            if matched:
                found.append({
                    "ids": [a["id"], b["id"]],
                    "matched_on": list(matched),
                    "reason": build_reason(a["id"], b["id"], matched),
                })
    return found


def find_overdue(df: pd.DataFrame, today: date = config.TODAY) -> list[dict]:
    overdue = []
    for row in df.to_dict("records"):
        due = row["next_followup"]
        if has_date(due) and due < today:
            overdue.append({
                "id": row["id"],
                "name": row["name"],
                "next_followup": due,
                "days_overdue": (today - due).days,
            })
    return sorted(overdue, key=lambda item: item["days_overdue"], reverse=True)


def find_missing_followups(df: pd.DataFrame) -> list[dict]:
    return [
        {"id": row["id"], "name": row["name"]}
        for row in df.to_dict("records")
        if not has_date(row["next_followup"])
    ]


def suggest_followup(priority: str, today: date = config.TODAY) -> tuple[date, str]:
    days, step = config.FOLLOWUP_RULES[priority]
    return today + timedelta(days=days), step


if __name__ == "__main__":
    leads = storage.load_leads()

    print("Duplicates")
    for item in find_duplicates(leads):
        print(f"  {item['reason']}")

    print("\nOverdue follow-ups")
    for item in find_overdue(leads):
        print(f"  {item['id']} {item['name']}: due {item['next_followup']}, "
              f"{item['days_overdue']} days overdue")

    print("\nSuggested follow-ups (placeholder priorities until priority.py exists)")
    demo_priority = {"L-102": "High", "L-103": "Low", "L-105": "Medium"}
    for item in find_missing_followups(leads):
        priority = demo_priority.get(item["id"], "Medium")
        due, step = suggest_followup(priority)
        print(f"  {item['id']} {item['name']}: {priority}, {due} - {step}")

    print("\nExisting follow-up dates (left unchanged)")
    for row in leads.to_dict("records"):
        if has_date(row["next_followup"]):
            print(f"  {row['id']}: {row['next_followup']}")