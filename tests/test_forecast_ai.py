from datetime import datetime, timezone

import pytest
import requests

from app.routers import history
from conftest import AuthenticatedUser
from app.routers.forecast_ai import numbers_are_grounded


class Reply:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass

    def json(self):
        return {"message": {"content": self.text}}


@pytest.fixture
def ollama(monkeypatch):
    state = {"reply": "Explanation.", "sent": []}

    def post(url, **kwargs):
        if isinstance(state["reply"], Exception):
            raise state["reply"]
        state["sent"].append(kwargs["json"]["messages"][1]["content"])
        return Reply(state["reply"])

    monkeypatch.setattr(requests, "post", post)
    return state


def ask(user, home_id=None, **fields):
    body = {"question": "Why?", "metric": "CO2", **fields}
    return user.client.post(
        f"/api/homes/{home_id or user.home_id}/ai/forecast",
        json=body,
        headers={"X-CSRF-Token": user.csrf_token},
    )


def add_reading(owner, room, value=640):
    sensor = owner.client.post(
        f"/api/homes/{owner.home_id}/sensors",
        json={"name": "S", "room_id": room["id"]},
        headers={"X-CSRF-Token": owner.csrf_token},
    ).get_json()
    sensor_id = sensor["sensor"]["id"]
    response = owner.client.post(
        f"/api/sensors/{sensor_id}/readings",
        json={"rco2": value, "timestamp": datetime.now(timezone.utc).isoformat()},
        headers={"X-Device-Key": sensor["device_key"]},
    )
    assert response.status_code == 201
    return sensor_id


def test_no_model_and_no_history(owner, room, ollama):
    response = ask(owner)
    assert response.status_code == 200
    assert response.get_json()["forecast_status"].startswith("No validated forecast")
    assert '"count": 0' in ollama["sent"][0]
    assert '"points": []' in ollama["sent"][0]


def test_validated_forecast_and_selection(owner, room, ollama, monkeypatch):
    sensor_id = add_reading(owner, room)
    model = {
        "home_id": owner.home_id, "room_id": room["id"], "sensor_id": sensor_id,
        "metric": "CO2", "available": True, "sample_count": 50,
        "tested_horizon_seconds": 3600,
        "metrics": {"trend": {"mae": 1.25, "rmse": 2.5, "r2": None}},
        "model": {"anchor": datetime.now(timezone.utc).isoformat(),
                  "intercept": 700, "slope_per_second": 0, "residual_p90": 5},
    }
    monkeypatch.setattr(history, "load_saved_models", lambda path: [model])
    ollama["reply"] = "MAE is 1.25 ppm and the forecast is 700."
    response = ask(owner, room_id=room["id"], sensor_id=sensor_id, horizon_minutes=60)
    assert response.get_json()["answer"] == ollama["reply"]
    assert '"latest"' in ollama["sent"][0] and "695" in ollama["sent"][0]

    ollama["reply"] = "Tomorrow it will be 912 ppm."
    assert "withheld" in ask(owner).get_json()["answer"]


def test_unavailable_and_bad_input(owner, room, ollama):
    assert ask(owner, metric="").status_code == 400
    assert ask(owner, room_id="nope").status_code == 400
    ollama["reply"] = requests.ConnectionError("down")
    assert ask(owner).status_code == 503


def test_isolation(owner, outsider, room, ollama):
    assert ask(outsider, home_id=owner.home_id).status_code == 404
    assert ask(outsider, room_id=room["id"]).status_code == 400
    assert not ollama["sent"]


def test_number_guard():
    context = '{"mae": 1.23456, "at": "2026-12-23T10:00:00Z"}'
    assert numbers_are_grounded("1. MAE is 1.23 for PM2.5 and CO2.", context)
    assert not numbers_are_grounded("Expect 23 next.", context)


@pytest.fixture
def outsider(app):
    client = app.test_client()
    page = client.get("/register").get_data(as_text=True)
    token = page.split('name="csrf_token" value="')[1].split('"')[0]
    response = client.post(
        "/api/auth/register",
        json={"email": "other@example.test", "display_name": "Other", "password": "secure-password-123"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 201
    with client.session_transaction() as session:
        token = session["csrf_token"]
    return AuthenticatedUser(client, token, response.get_json()["user"]["id"], response.get_json()["home"]["id"])


def test_reading_is_not_passed_off_as_forecast(owner, room, ollama):
    add_reading(owner, room, value=640)
    ollama["reply"] = "The forecast is 640 ppm."
    response = ask(owner).get_json()
    assert response["forecast_status"].startswith("No validated forecast")
    assert "640" not in ollama["sent"][0]
    assert "withheld" in response["answer"]
