import json
import os
import re
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

from src import config, storage

load_dotenv(config.BASE_DIR / ".env")

TIMEOUT_SECONDS = 15
RETRY_CODES = (500, 503, 504)
MAX_RETRIES = 2
RETRY_WAIT_SECONDS = 2
VALID_INTENTS = ("High", "Medium", "Low")

SYSTEM_PROMPT = (
    "You help a sales team read CRM notes. Judge buying intent from the note only "
    "and do not invent facts. Reply with JSON only, using exactly these keys: "
    '"summary" (one or two short sentences), '
    '"intent" (High, Medium or Low), '
    '"next_action" (one concrete action for the salesperson). '
    "High means a clear need or a near deadline. "
    "Low means early research or no urgency."
)


def error_result(kind: str, message: str) -> dict:
    return {"error": message, "kind": kind}


def parse_response(text: str) -> dict:
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("response is not a JSON object")

    summary = str(data.get("summary", "")).strip()
    next_action = str(data.get("next_action", "")).strip()
    intent = str(data.get("intent", "")).strip().capitalize()

    if not summary or not next_action:
        raise ValueError("summary or next_action is missing")
    if intent not in VALID_INTENTS:
        raise ValueError(f"unexpected intent {intent!r}")
    return {"summary": summary, "intent": intent, "next_action": next_action}


def api_error_result(exc: errors.APIError) -> dict:
    code = getattr(exc, "code", None)
    if code == 429:
        return error_result("rate_limit", "Gemini rate limit reached. Wait a minute and try again.")
    if code == 404:
        return error_result("api_error", "Model not found. Check GEMINI_MODEL in .env.")
    if code in (400, 401, 403):
        return error_result("api_error", "Gemini rejected the request. Check GEMINI_API_KEY and GEMINI_MODEL.")
    if code == 504:
        return error_result("timeout", "Gemini took too long to respond. Try again in a moment.")
    if code in (500, 503):
        return error_result("api_error", "Gemini is temporarily overloaded. Try again in a moment.")
    return error_result("api_error", f"Gemini API error (code {code}).")


def is_timeout(exc: Exception) -> bool:
    # the SDK's HTTP layer raises different timeout classes, so match on the name
    return "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower()


def request_analysis(client: genai.Client, model: str, note: str) -> str:
    response = client.models.generate_content(
        model=model,
        contents=f"Note: {note}",
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            response_mime_type="application/json",
        ),
    )
    return response.text or ""


def request_with_retry(client: genai.Client, model: str, note: str) -> str:
    for attempt in range(MAX_RETRIES + 1):
        try:
            return request_analysis(client, model, note)
        except errors.APIError as exc:
            retryable = getattr(exc, "code", None) in RETRY_CODES
            if not retryable or attempt == MAX_RETRIES:
                raise
            time.sleep(RETRY_WAIT_SECONDS * (attempt + 1))
    return ""


def analyse_note(note: str) -> dict:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "").strip()

    if not api_key:
        return error_result("missing_key", "GEMINI_API_KEY is not set. Add it to .env.")
    if not model:
        return error_result("api_error", "GEMINI_MODEL is not set. Add it to .env.")
    if not note.strip():
        return error_result("bad_response", "The note is empty, nothing to analyse.")

    try:
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=TIMEOUT_SECONDS * 1000),
        )
        return parse_response(request_with_retry(client, model, note))
    except errors.APIError as exc:
        return api_error_result(exc)
    except ValueError as exc:
        return error_result("bad_response", f"Could not read the AI reply: {exc}")
    except Exception as exc:
        if is_timeout(exc):
            return error_result("timeout", f"Gemini did not answer within {TIMEOUT_SECONDS} seconds.")
        return error_result("api_error", f"AI call failed ({type(exc).__name__}).")


if __name__ == "__main__":
    for row in storage.load_leads().to_dict("records"):
        result = analyse_note(row["note"])
        print(f"{row['id']} {row['name']}")
        if "error" in result:
            print(f"  error ({result['kind']}): {result['error']}")
        else:
            print(f"  intent: {result['intent']}")
            print(f"  summary: {result['summary']}")
            print(f"  next action: {result['next_action']}")
        print()