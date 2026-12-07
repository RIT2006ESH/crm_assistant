import csv
from datetime import datetime
from pathlib import Path

import pandas as pd

from src import config

DATE_COLUMNS = ["last_contact", "next_followup"]
LOG_COLUMNS = ["timestamp", "lead_id", "action", "details"]


def load_leads(path: Path | None = None) -> pd.DataFrame:
    path = path or config.LEADS_FILE
    df = pd.read_csv(path, dtype=str).fillna("")
    for col in DATE_COLUMNS:
        df[col] = pd.to_datetime(df[col], errors="coerce").dt.date
    return df


def save_leads(df: pd.DataFrame, path: Path | None = None) -> None:
    path = path or config.LEADS_FILE
    out = df.copy()
    for col in DATE_COLUMNS:
        out[col] = out[col].apply(lambda d: "" if pd.isna(d) else d.isoformat())
    out.to_csv(path, index=False)


def append_log(lead_id: str, action: str, details: str = "", path: Path | None = None) -> None:
    path = path or config.LOG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(LOG_COLUMNS)
        timestamp = datetime.now().isoformat(timespec="seconds")
        writer.writerow([timestamp, lead_id, action, details])


def read_log(n: int = 20, path: Path | None = None) -> pd.DataFrame:
    path = path or config.LOG_FILE
    if not path.exists():
        return pd.DataFrame(columns=LOG_COLUMNS)
    df = pd.read_csv(path, dtype=str).fillna("")
    return df.tail(n).iloc[::-1].reset_index(drop=True)