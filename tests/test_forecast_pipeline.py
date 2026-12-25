import math
import random
import sys
from datetime import datetime, timedelta, timezone

from app.ml import pipeline
from app.routers import history
from test_forecast_ai import add_reading, outsider  # noqa: F401

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def series(values):
    return [(START + timedelta(minutes=i), v) for i, v in enumerate(values)]


def wave(count=600):
    noise = random.Random(1)
    return series([500 + 100 * math.sin(i / 20) + noise.random() for i in range(count)])


def test_all_three_models_train_and_forecast_reproducibly():
    result = pipeline.evaluate_series(wave())
    entry = result["horizons"]["15"]
    assert result["available"] and entry["passed"], result
    assert set(entry["metrics"]["all"]) == {"Random Forest", "XGBoost", "ARIMA"}
    assert len(entry["forecast"]) == 15
    assert entry["forecast"][0]["measured_at"] > "2026-01-01T09:59"
    assert pipeline.evaluate_series(wave())["horizons"]["15"] == entry


def test_insufficient_flat_and_random_data_are_not_validated():
    assert "required" in pipeline.evaluate_series(series([400] * 20))["reason"]
    assert not pipeline.evaluate_series(series([400] * 300))["available"]


def test_missing_dependency(monkeypatch):
    monkeypatch.setitem(sys.modules, "xgboost", None)
    result = pipeline.evaluate_series(wave())
    assert "XGBoost" not in result["horizons"]["15"]["metrics"]["all"]
    assert "not installed" in result["errors"]["xgboost"]


def test_no_leakage_from_test_data(monkeypatch):
    seen = []
    real = pipeline.fit

    def spy(kind, times, values, step):
        seen.append(len(values))
        return real(kind, times, values, step)

    monkeypatch.setattr(pipeline, "fit", spy)
    changed = wave()[:480] + [(t, 9000) for t, _ in wave()[480:]]
    result = pipeline.evaluate_series(changed, kinds=("random_forest",))
    assert seen[:2] == [360, 480]
    assert not result["available"]


def test_gap_keeps_only_latest_run():
    data = series([1] * 50) + [(START + timedelta(days=1, minutes=i), 2) for i in range(30)]
    assert pipeline.prepare(data)[1] == [2] * 30


def test_saved_forecast_served_expired_and_isolated(owner, outsider, room, monkeypatch):
    sensor_id = add_reading(owner, room)
    saved = pipeline.evaluate_series(wave(), kinds=("random_forest",))
    saved.update(home_id=owner.home_id, room_id=room["id"], sensor_id=sensor_id, metric="CO2")
    monkeypatch.setattr(history, "load_saved_models", lambda path: [saved])
    url = f"/api/homes/{owner.home_id}/predictions?metric=CO2&horizon_minutes=15"
    reason = owner.client.get(url).get_json()["reason"]
    assert "expired" in reason
    assert "newer sensor readings" in reason
    soon = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    saved["horizons"]["15"]["forecast"][0]["measured_at"] = soon
    body = owner.client.get(url).get_json()
    assert body["available"] and body["model_name"] == "Random Forest"
    assert outsider.client.get(url).status_code == 404
