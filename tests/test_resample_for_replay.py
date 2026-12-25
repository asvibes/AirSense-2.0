"""CSV import -> training -> forecast retrieval, for second-level sensor data."""

import io
import math
from datetime import datetime, timedelta, timezone

from app.ml import train as trainer
from app.sources.dalton_replay import parse_environmental_csv
from tools.resample_for_replay import resample

HEADER = "ts,CO2,Valid_CO2,T,H,PMS1,PMS2_5,PMS10,NO2,C2H5OH,CO,VOC\n"


def second_level_csv(seconds):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    lines = [HEADER]
    for s in range(seconds):
        wave = 100 * math.sin(2 * math.pi * s / 2400)  # 40-minute cycle
        lines.append(f"{(start + timedelta(seconds=s)).isoformat()},{600 + wave},1,"
                     "22,45,5,8,12,20,100,1,200\n")
    return "".join(lines)


def test_units_and_values_survive_resampling(tmp_path):
    source = second_level_csv(180)
    [out] = resample(io.StringIO(source), tmp_path)
    before = parse_environmental_csv(io.StringIO(source))["readings"]
    after = parse_environmental_csv(out["path"])["readings"]
    assert {(r["metric"], r["unit"]) for r in after} == {(r["metric"], r["unit"]) for r in before}
    first_minute = [r["value"] for r in before if r["metric"] == "CO2"][:60]
    assert math.isclose(next(r["value"] for r in after if r["metric"] == "CO2"), sum(first_minute) / 60)
    assert out["rows"] == 3


def test_import_train_and_retrieve(app, owner, room, tmp_path, monkeypatch):
    app.instance_path = str(tmp_path)
    monkeypatch.setattr(trainer, "create_app", lambda: app)
    source = second_level_csv(4 * 3600)
    # One model keeps the result independent of the time of day the test runs.
    evaluate = trainer.evaluate_series
    monkeypatch.setattr(trainer, "evaluate_series",
                        lambda samples: evaluate(samples, kinds=("random_forest",)))

    def upload(target, text):
        response = owner.client.post(
            f"/api/homes/{owner.home_id}/demo/replay",
            headers={"X-CSRF-Token": owner.csrf_token},
            data={"room_id": target["id"], "limit": "1000" if text != source else "250",
                  "csv_file": (io.BytesIO(text.encode()), "d.csv")},
        )
        assert response.status_code == 201

    # Importing the raw file takes only the first 250 seconds.
    upload(room, source)
    assert {m["sample_count"] for m in trainer.train()} == {5}

    other = owner.client.post(
        f"/api/homes/{owner.home_id}/rooms", json={"name": "Per minute"},
        headers={"X-CSRF-Token": owner.csrf_token},
    ).get_json()
    other = other.get("room", other)
    [out] = resample(io.StringIO(source), tmp_path / "out", end_now=True)
    upload(other, out["path"].read_text(encoding="utf-8"))
    results = [m for m in trainer.train() if m["room_id"] == other["id"]]
    assert {m["sample_count"] for m in results} == {240}

    body = owner.client.get(
        f"/api/homes/{owner.home_id}/predictions?room_id={other['id']}&metric=CO2&horizon_minutes=15"
    ).get_json()
    assert body["available"], body.get("reason")
    assert body["forecast"] and body["model_name"]
