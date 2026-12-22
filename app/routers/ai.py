import json

from flask import Blueprint, jsonify, request

from app.db import get_session
from app.repositories.alerts import list_latest_readings
from app.security.rate_limit import allow_persistent
from app.security.sessions import require_home_role, require_user
from app.services.ollama import OllamaUnavailable, chat

ai = Blueprint("ai", __name__)

CO_WARNING_PPM = 35

SYSTEM_PROMPT = (
    "You are AirSense's assistant. Use only the readings provided. A trend field "
    "compares only the last two readings. Do not call a value high or safe "
    "unless a threshold is provided. Reply in plain text, under 120 words. "
    "Do not give medical advice or safety guarantees."
)


def co_warnings(readings: list[dict]) -> list[str]:
    return [
        f"WARNING: carbon monoxide is {r['value']:g} ppm in {r['room']} "
        f"(source: {r['source']}, measured {r['measured_at']}). If this is a real "
        "sensor, get everyone into fresh air now and call 112 from outside."
        for r in readings
        if r["metric"].upper() == "CO"
        and r["unit"].lower() == "ppm"
        and r["value"] > CO_WARNING_PPM
    ]


@ai.post("/api/homes/<home_id>/ai/ask")
@require_user()
def ask(home_id: str):
    require_home_role(home_id, "owner", "member")

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Send a JSON object"), 400
    question = str(data.get("question", "")).strip()
    if not question or len(question) > 500:
        return jsonify(error="Question must be 1 to 500 characters"), 400

    db = get_session()
    readings = list_latest_readings(db, home_id)
    warnings = co_warnings(readings)

    if not allow_persistent(db, f"ai:{home_id}", limit=10, window_seconds=3600):
        return jsonify(error="Too many questions. Try again later.", warnings=warnings), 429
    if not readings:
        return jsonify(answer="There are no readings for this home yet.", warnings=warnings)

    try:
        answer = chat(
            SYSTEM_PROMPT,
            f"Readings: {json.dumps(readings, default=str)}\n\nQuestion: {question}",
        )
    except OllamaUnavailable:
        return jsonify(error="AI assistant is unavailable", warnings=warnings), 503
    return jsonify(answer=answer, warnings=warnings)
