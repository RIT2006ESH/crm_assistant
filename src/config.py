from datetime import date
from pathlib import Path

TODAY = date(2026, 12, 4)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
LEADS_FILE = DATA_DIR / "leads.csv"
LOG_FILE = DATA_DIR / "activity_log.csv"

# priority -> (days until follow-up, suggested next step)
FOLLOWUP_RULES = {
    "High": (1, "Call the lead and confirm the next step"),
    "Medium": (3, "Send the details they asked for and propose a time to talk"),
    "Low": (7, "Send a short check-in and keep the lead warm"),
}