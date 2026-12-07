import html

import pandas as pd
import streamlit as st

from src import config, storage
from src.ai_assistant import analyse_note
from src.priority import score_lead
from src.rules import (
    find_duplicates,
    find_missing_followups,
    find_overdue,
    has_date,
    suggest_followup,
)

st.set_page_config(page_title="Lead desk", layout="wide")

CSS = """
header[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"], #MainMenu, footer {display: none;}
.block-container {padding-top: 1.5rem; max-width: 1200px;}
.stApp, .stApp p, .stApp label, .stApp button, .stApp [data-baseweb="tab"],
.stApp [data-testid="stMarkdownContainer"] {
    font-family: -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
}
.stApp button {border-radius: 6px; box-shadow: none;}
div[data-testid="stVerticalBlockBorderWrapper"] {border-radius: 6px;}
.topbar-title {font-size: 22px; font-weight: 600;}
.topbar-date {font-size: 14px; color: #5E6366; text-align: right;}
.stats {display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 12px 0 18px;}
.stat {background: #FFFFFF; border: 1px solid #DCDCD8; border-radius: 6px; padding: 12px 16px;}
.stat-value {font-size: 24px; font-weight: 600; line-height: 1.2;}
.stat-label {font-size: 13px; color: #5E6366;}
.pill {display: inline-block; padding: 1px 8px; border-radius: 4px; font-size: 12px; font-weight: 600;}
.pill-high {color: #8A2E2E; background: #F7E4E4;}
.pill-medium {color: #7A5412; background: #F8EDD3;}
.pill-low {color: #55595C; background: #EDEEEF;}
.section {font-size: 15px; font-weight: 600; margin: 18px 0 8px;}
.row-title {font-size: 14px; font-weight: 600;}
.field-label {font-size: 12px; color: #5E6366; margin-top: 10px;}
.field-value {font-size: 14px;}
.muted {font-size: 14px; color: #5E6366;}
"""
st.markdown("<style>" + CSS + "</style>", unsafe_allow_html=True)

PRIORITY_RANK = {"High": 0, "Medium": 1, "Low": 2}
PRIORITY_STYLE = {
    "High": "color: #8A2E2E; background-color: #F7E4E4",
    "Medium": "color: #7A5412; background-color: #F8EDD3",
    "Low": "color: #55595C; background-color: #EDEEEF",
}
CLOSED_STATUSES = ("Won", "Lost")
DUP_STATUS_TEXT = {
    "reviewed": "Reviewed. No change made to either record.",
    "not_duplicate": "Marked as not a duplicate.",
}


def esc(value) -> str:
    return html.escape(str(value))


def fmt_date(value, empty: str = "") -> str:
    if not has_date(value):
        return empty
    return f"{value.day} {value.strftime('%b %Y')}"


def pill(priority: str) -> str:
    return f'<span class="pill pill-{priority.lower()}">{esc(priority)}</span>'


def field_html(label: str, value) -> str:
    return f'<div class="field-label">{esc(label)}</div><div class="field-value">{esc(value)}</div>'


def section(title: str) -> None:
    st.markdown(f'<div class="section">{esc(title)}</div>', unsafe_allow_html=True)


def muted(text: str) -> None:
    st.markdown(f'<div class="muted">{esc(text)}</div>', unsafe_allow_html=True)


def init_state() -> None:
    st.session_state.setdefault("ran", False)
    st.session_state.setdefault("analysis", {})
    st.session_state.setdefault("rejected", set())
    st.session_state.setdefault("dup_status", {})


def dup_key(ids: list[str]) -> str:
    return "|".join(ids)


def score_all(leads: pd.DataFrame) -> dict[str, dict]:
    analysis = st.session_state["analysis"]
    return {
        row["id"]: score_lead(row, analysis.get(row["id"], {"error": "Not analysed"}))
        for row in leads.to_dict("records")
    }


def run_checks() -> None:
    leads = storage.load_leads()
    analysis = {row["id"]: analyse_note(row["note"]) for row in leads.to_dict("records")}
    st.session_state["analysis"] = analysis
    st.session_state["rejected"] = set()
    st.session_state["ran"] = True

    scored = score_all(leads)
    storage.append_log("ALL", "checks run", f"{len(leads)} leads checked")

    for lead_id, result in analysis.items():
        if "error" in result:
            storage.append_log(lead_id, "ai error", result["error"])

    for dup in find_duplicates(leads):
        if dup_key(dup["ids"]) not in st.session_state["dup_status"]:
            storage.append_log("/".join(dup["ids"]), "duplicate flagged", dup["reason"])

    for item in find_missing_followups(leads):
        due, step = suggest_followup(scored[item["id"]]["priority"])
        storage.append_log(item["id"], "date suggested", f"{due.isoformat()}: {step}")


def approve_followup(lead_id: str, due, kind: str) -> None:
    leads = storage.load_leads()
    mask = leads["id"] == lead_id
    current = leads.loc[mask, "next_followup"].iloc[0]

    if kind == "missing" and has_date(current):
        return
    if kind == "overdue" and not (has_date(current) and current < config.TODAY):
        return

    leads.loc[mask, "next_followup"] = due
    storage.save_leads(leads)
    was = fmt_date(current, "not set")
    storage.append_log(lead_id, "approved", f"Next follow-up set to {due.isoformat()} (was {was})")


def reject_followup(lead_id: str, due, kind: str) -> None:
    st.session_state["rejected"].add(f"{kind}:{lead_id}")
    storage.append_log(lead_id, "rejected", f"Suggested date {due.isoformat()} not applied")


def set_dup_status(ids: list[str], status: str) -> None:
    st.session_state["dup_status"][dup_key(ids)] = status
    action = "marked reviewed" if status == "reviewed" else "marked not duplicate"
    storage.append_log("/".join(ids), action, "No records changed")


def show_ai_errors() -> None:
    failed = {k: v["error"] for k, v in st.session_state["analysis"].items() if "error" in v}
    if not failed:
        return
    groups: dict[str, list[str]] = {}
    for lead_id, message in failed.items():
        groups.setdefault(message, []).append(lead_id)
    lines = [f"Note analysis failed for {', '.join(ids)}: {message}" for message, ids in groups.items()]
    lines.append("Priorities for these leads use keyword rules. All other checks ran normally.")
    st.error("\n\n".join(lines))


def stats_html(items: list[tuple[str, int]]) -> str:
    boxes = "".join(
        f'<div class="stat"><div class="stat-value">{value}</div>'
        f'<div class="stat-label">{esc(label)}</div></div>'
        for label, value in items
    )
    return f'<div class="stats">{boxes}</div>'


def build_table(leads: pd.DataFrame, scored: dict[str, dict]) -> pd.DataFrame:
    analysis = st.session_state["analysis"]
    rows = []
    for row in leads.to_dict("records"):
        result = scored[row["id"]]
        ai = analysis.get(row["id"], {})
        action = ai.get("next_action") or config.FOLLOWUP_RULES[result["priority"]][1]
        rows.append({
            "ID": row["id"],
            "Name": row["name"],
            "Company": row["company"],
            "Status": row["status"],
            "Priority": result["priority"],
            "Last contact": fmt_date(row["last_contact"]),
            "Next follow-up": fmt_date(row["next_followup"], "Not set"),
            "Suggested action": action,
        })
    table = pd.DataFrame(rows)
    table["rank"] = table["Priority"].map(PRIORITY_RANK)
    return table.sort_values(["rank", "ID"]).drop(columns="rank").reset_index(drop=True)


def render_detail(row: dict, ai: dict, result: dict) -> None:
    st.markdown(
        f'<div class="section">{esc(row["id"])} {esc(row["name"])}, {esc(row["company"])} '
        f'{pill(result["priority"])}</div>',
        unsafe_allow_html=True,
    )
    left, right = st.columns(2)
    with left:
        st.markdown(field_html("Latest note", row["note"]), unsafe_allow_html=True)
        if "error" in ai:
            note_analysis = f"Not available for this lead. {ai['error']}"
            st.markdown(field_html("Note analysis", note_analysis), unsafe_allow_html=True)
        else:
            st.markdown(field_html("Note analysis", ai["summary"]), unsafe_allow_html=True)
            st.markdown(field_html("Buying intent from note", ai["intent"]), unsafe_allow_html=True)
    with right:
        st.markdown(field_html("Priority and reason", f"{result['priority']}. {result['reason']}"), unsafe_allow_html=True)
        based_on = "Note analysis and business rules" if result["source"] == "ai" else "Keyword rules and business rules"
        st.markdown(field_html("Priority based on", based_on), unsafe_allow_html=True)
        action = ai.get("next_action") or config.FOLLOWUP_RULES[result["priority"]][1]
        st.markdown(field_html("Suggested next action", action), unsafe_allow_html=True)


def render_leads(leads: pd.DataFrame, scored: dict[str, dict]) -> None:
    table = build_table(leads, scored)
    styled = table.style.map(lambda value: PRIORITY_STYLE.get(value, ""), subset=["Priority"])
    event = st.dataframe(
        styled,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="leads_table",
        column_config={"Suggested action": st.column_config.TextColumn(width="large")},
    )
    selected = event.selection.rows
    lead_id = table.iloc[selected[0] if selected else 0]["ID"]
    row = next(r for r in leads.to_dict("records") if r["id"] == lead_id)
    render_detail(row, st.session_state["analysis"].get(lead_id, {}), scored[lead_id])


def record_html(row: dict) -> str:
    return "".join([
        field_html("Name", row["name"]),
        field_html("Company", row["company"]),
        field_html("Email", row["email"] or "None"),
        field_html("Phone", row["phone"] or "None"),
        field_html("Status", row["status"]),
        field_html("Last contact", fmt_date(row["last_contact"])),
        field_html("Note", row["note"]),
    ])


def render_duplicates(by_id: dict[str, dict], dups: list[dict]) -> None:
    muted("Flagged for review. Nothing is merged or deleted by the app.")
    if not dups:
        muted("No possible duplicates.")
        return
    for dup in dups:
        key = dup_key(dup["ids"])
        status = st.session_state["dup_status"].get(key)
        first, second = dup["ids"]
        with st.container(border=True):
            st.markdown(
                f'<div class="row-title">{esc(first)} and {esc(second)}</div>'
                f'<div class="muted">{esc(dup["reason"])}</div>',
                unsafe_allow_html=True,
            )
            left, right = st.columns(2)
            left.markdown(record_html(by_id[first]), unsafe_allow_html=True)
            right.markdown(record_html(by_id[second]), unsafe_allow_html=True)
            if status:
                muted(DUP_STATUS_TEXT[status])
            else:
                a, b, _ = st.columns([1, 1, 4])
                a.button("Not a duplicate", key=f"nd_{key}", on_click=set_dup_status, args=(dup["ids"], "not_duplicate"))
                b.button("Mark reviewed", key=f"rv_{key}", on_click=set_dup_status, args=(dup["ids"], "reviewed"))


def suggestion_row(kind: str, row: dict, priority: str, detail: str) -> None:
    key = f"{kind}:{row['id']}"
    if key in st.session_state["rejected"]:
        return
    due, step = suggest_followup(priority)
    with st.container(border=True):
        info, when, approve, reject = st.columns([5, 2, 1, 1], vertical_alignment="center")
        info.markdown(
            f'<div class="row-title">{esc(row["id"])} {esc(row["name"])}, {esc(row["company"])} {pill(priority)}</div>'
            f'<div class="muted">{esc(detail)}</div>',
            unsafe_allow_html=True,
        )
        when.markdown(field_html("Suggested date", fmt_date(due)), unsafe_allow_html=True)
        approve.button("Approve", key=f"approve_{key}", type="primary",
                       on_click=approve_followup, args=(row["id"], due, kind))
        reject.button("Reject", key=f"reject_{key}",
                      on_click=reject_followup, args=(row["id"], due, kind))


def render_followups(by_id: dict[str, dict], scored: dict[str, dict], overdue: list[dict], missing: list[dict]) -> None:
    section("Overdue")
    if not overdue:
        muted("No overdue follow-ups.")
    for item in overdue:
        row = by_id[item["id"]]
        detail = f"Due {fmt_date(item['next_followup'])}, {item['days_overdue']} days late. {suggest_followup(scored[item['id']]['priority'])[1]}."
        suggestion_row("overdue", row, scored[item["id"]]["priority"], detail)

    section("No follow-up date")
    if not missing:
        muted("Every lead has a follow-up date.")
    for item in missing:
        row = by_id[item["id"]]
        detail = f"{suggest_followup(scored[item['id']]['priority'])[1]}."
        suggestion_row("missing", row, scored[item["id"]]["priority"], detail)


def render_activity() -> None:
    log = storage.read_log(20)
    if log.empty:
        muted("No activity yet.")
        return
    log = log.rename(columns={"timestamp": "Time", "lead_id": "Lead", "action": "Action", "details": "Details"})
    st.dataframe(log, hide_index=True)


def pending() -> None:
    muted("Run CRM checks to load priorities, flags and suggested actions.")


init_state()

title_col, date_col, button_col = st.columns([7, 1.5, 1.5], vertical_alignment="center")
title_col.markdown('<div class="topbar-title">Lead desk</div>', unsafe_allow_html=True)
date_col.markdown(f'<div class="topbar-date">{fmt_date(config.TODAY)}</div>', unsafe_allow_html=True)
run_clicked = button_col.button("Run CRM checks", type="primary")

if run_clicked:
    with st.spinner("Reading notes and running checks..."):
        run_checks()

leads = storage.load_leads()
by_id = {row["id"]: row for row in leads.to_dict("records")}
ran = st.session_state["ran"]

if ran:
    scored = score_all(leads)
    dups = find_duplicates(leads)
    overdue = find_overdue(leads)
    missing = find_missing_followups(leads)
    pending_dups = [d for d in dups if dup_key(d["ids"]) not in st.session_state["dup_status"]]
    open_leads = sum(1 for row in by_id.values() if row["status"] not in CLOSED_STATUSES)

    show_ai_errors()
    st.markdown(
        stats_html([
            ("Open leads", open_leads),
            ("Overdue", len(overdue)),
            ("Possible duplicates", len(pending_dups)),
            ("Need a date", len(missing)),
        ]),
        unsafe_allow_html=True,
    )

leads_tab, dup_tab, follow_tab, log_tab = st.tabs(["Leads", "Duplicates", "Follow-ups", "Activity"])

with leads_tab:
    render_leads(leads, scored) if ran else pending()
with dup_tab:
    render_duplicates(by_id, dups) if ran else pending()
with follow_tab:
    render_followups(by_id, scored, overdue, missing) if ran else pending()
with log_tab:
    render_activity()