"""Explains the Predictions page. It never produces forecasts."""

import json
import re

from flask import Blueprint, jsonify, request

from app.db import get_session
from app.models.metric import Metric
from app.routers.history import build_prediction
from app.security.rate_limit import allow_persistent
from app.security.sessions import require_home_role, require_user
from app.services.ollama import OllamaUnavailable, chat

forecast_ai = Blueprint("forecast_ai", __name__)

SYSTEM_PROMPT = (
    "You explain AirSense's Predictions page using only the JSON context. "
    "Never calculate, estimate, extrapolate or invent a number or forecast. "
    "Quote numbers only as they appear. If forecast.validated is false, say no "
    "validated forecast is available and give forecast.reason. The persistence "
    "baseline predicts that the next value equals the latest one. MAE is the "
    "average size of the error; RMSE gives large errors more weight; both use "
    "the reading's unit. The prediction interval is based on errors on held-out "
    "data and is not a guarantee. Do not call air safe or dangerous and give no "
    "health advice. Plain text, under 150 words."
)
WITHHELD = (
    "The AI reply was withheld because it contained a number that is not in "
    "your AirSense data. Use the values shown on this page."
)
_SKIP = re.compile(
    r"\d{4}-\d\d-\d\d(?:T[\d:.]+(?:Z|[+-]\d\d:\d\d)?)?|PM\s?(?:2\.5|10|1)|CO2|R2|(?m:^\s*\d+[.)]\s)"
)
_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?(?:e-?\d+)?")


def _numbers(text: str) -> list[float]:
    return [float(n.replace(",", "")) for n in _NUMBER.findall(_SKIP.sub(" ", text))]


def numbers_are_grounded(answer: str, context: str) -> bool:
    allowed = set()
    for value in _numbers(context):
        allowed.add(value)
        allowed.update(round(value, places) for places in range(5))
    return all(value in allowed for value in _numbers(answer))


def _history(readings: list[dict]) -> dict:
    if not readings:
        return {"count": 0, "note": "No real readings in the last 7 days."}
    values = [r["value"] for r in readings]
    return {
        "window": "last 7 days (at most 1000 readings)",
        "count": len(values),
        "first": readings[0],
        "latest": readings[-1],
        "minimum": min(values),
        "maximum": max(values),
        "mean": round(sum(values) / len(values), 3),
    }


def _history_count(readings: list[dict]) -> dict:
    if not readings:
        return _history(readings)
    return {"note": "Measured readings exist and are shown on the page. They are not forecasts."}


@forecast_ai.post("/api/homes/<home_id>/ai/forecast")
@require_user()
def ask_forecast(home_id: str):
    require_home_role(home_id, "owner", "member")

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Send a JSON object"), 400
    question = str(data.get("question", "")).strip()
    if not question or len(question) > 500:
        return jsonify(error="Question must be 1 to 500 characters"), 400

    args = {
        key: str(data.get(key) or "")
        for key in ("room_id", "sensor_id", "metric", "horizon_minutes")
    }
    args["horizon_minutes"] = args["horizon_minutes"] if args["horizon_minutes"] not in ("", "0") else "60"
    db = get_session()
    metric = db.get(Metric, args["metric"])
    if metric is None:
        return jsonify(error="Choose a parameter first."), 400

    result = build_prediction(home_id, args)
    response, status = result if isinstance(result, tuple) else (result, 200)
    if status != 200:
        return response, status
    prediction = response.get_json()

    if not allow_persistent(db, f"ai-forecast:{home_id}", limit=10, window_seconds=3600):
        return jsonify(error="Too many questions. Try again later."), 429

    validated = bool(prediction.get("available"))
    context = json.dumps(
        {
            "parameter": {"code": metric.code, "name": metric.name, "unit": metric.unit},
            "selection": {
                "room": "selected room" if args["room_id"] else "all rooms",
                "sensor": "selected sensor" if args["sensor_id"] else "all sensors",
                "horizon_minutes": int(args["horizon_minutes"]) if validated else None,
            },
            # Without a validated forecast, send no reading or score values,
            # so the number guard rejects any that the model presents.
            "history": _history(prediction.get("actual") or []) if validated
            else _history_count(prediction.get("actual") or []),
            "metrics": (prediction.get("metrics") if validated else None)
            or "not shared with the assistant; see Model performance on the page if shown",
            "forecast": {
                "validated": validated,
                "reason": prediction.get("reason"),
                "interval_level_percent": 90 if validated else None,
                "points": prediction.get("forecast") if validated else [],
            },
        }
    )
    try:
        answer = chat(SYSTEM_PROMPT, f"Context: {context}\n\nQuestion: {question}", {"temperature": 0})
    except OllamaUnavailable:
        return jsonify(error="AI assistant is unavailable"), 503
    if not numbers_are_grounded(answer, context):
        answer = WITHHELD
    status_text = "Validated forecast available." if validated else f"No validated forecast: {prediction.get('reason')}"
    return jsonify(answer=answer, forecast_status=status_text)
