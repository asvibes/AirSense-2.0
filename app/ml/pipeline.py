"""Random Forest, XGBoost and ARIMA training with time-ordered evaluation.

The ML libraries are imported lazily: only training needs them.
"""

import math
from datetime import datetime, timedelta, timezone
from statistics import median

from app.ml.forecasting import _metrics
from app.timestamps import format_utc, normalize_utc

HORIZONS = (15, 60, 360, 1440)  # minutes
MIN_POINTS = 120
MAX_POINTS = 10_000
WINDOW = 12
MIN_WINDOWS = 3  # separate forecast windows needed in validation and test
MIN_IMPROVEMENT = 0.05
MAX_GAP = 2  # missing buckets that may be forward-filled
NAMES = {"random_forest": "Random Forest", "xgboost": "XGBoost", "arima": "ARIMA"}


def prepare(samples):
    """Latest continuous run on a regular grid. Returns (times, values, step)."""
    clean = {}
    for when, value in samples:
        if isinstance(when, datetime) and value is not None and math.isfinite(float(value)):
            clean[normalize_utc(when).timestamp()] = float(value)
    stamps = sorted(clean)
    if len(stamps) < 2:
        return [], [], 60
    step = max(60, round(median(b - a for a, b in zip(stamps, stamps[1:])) / 60) * 60)
    buckets = {}
    for stamp in stamps:
        buckets.setdefault(int(stamp // step), []).append(clean[stamp])
    keys = sorted(buckets)
    start = len(keys) - 1
    while start and keys[start] - keys[start - 1] <= MAX_GAP + 1:
        start -= 1
    times, values = [], []
    for key in range(keys[start], keys[-1] + 1):
        values.append(sum(buckets[key]) / len(buckets[key]) if key in buckets else values[-1])
        times.append((key + 1) * step)  # bucket end, so no value is dated early
    return times[-MAX_POINTS:], values[-MAX_POINTS:], step


def features(window, when):
    """Inputs for the value at `when`, using only the WINDOW values before it."""
    last = window[-1]
    angle = 2 * math.pi * (when % 86400) / 86400
    return [last, *(window[-lag] - last for lag in (2, 3, 6, 12)),
            sum(window[-6:]) / 6 - last, sum(window[-12:]) / 12 - last,
            math.sin(angle), math.cos(angle)]


def _regressor(kind):
    if kind == "random_forest":
        from sklearn.ensemble import RandomForestRegressor
        return RandomForestRegressor(n_estimators=100, min_samples_leaf=3, random_state=42, n_jobs=1)
    from xgboost import XGBRegressor
    return XGBRegressor(n_estimators=150, max_depth=3, learning_rate=0.05, random_state=42, n_jobs=1)


def fit(kind, times, values, step):
    """Fit on the data given. Returns f(origins, values, times, steps) -> forecasts."""
    if kind == "arima":
        import warnings
        from statsmodels.tsa.arima.model import ARIMA
        fitted = []
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for order in ((1, 0, 0), (1, 1, 0), (0, 1, 1), (1, 1, 1), (2, 1, 2)):
                try:
                    result = ARIMA(values, order=order).fit()
                    if math.isfinite(result.aic) and result.mle_retvals.get("converged", True):
                        fitted.append(result)
                except Exception:  # one order failing must not stop the others
                    continue
        if not fitted:
            raise ValueError("ARIMA did not converge for this series")
        best = min(fitted, key=lambda item: item.aic)
        return lambda origins, v, t, steps: [
            [float(x) for x in best.apply(v[:origin]).forecast(steps)] for origin in origins
        ]

    model = _regressor(kind)
    model.fit(
        [features(values[i - WINDOW:i], times[i]) for i in range(WINDOW, len(values))],
        [values[i] - values[i - 1] for i in range(WINDOW, len(values))],
    )

    def run(origins, v, t, steps):
        windows = [list(v[origin - WINDOW:origin]) for origin in origins]
        output = [[] for _ in origins]
        for index in range(steps):
            rows = [features(w, t[o - 1] + step * (index + 1)) for w, o in zip(windows, origins)]
            for w, out, change in zip(windows, output, model.predict(rows)):
                out.append(w[-1] + float(change))
                w.append(out[-1])
                del w[0]
        return output

    return run


def _origins(start, end, steps):
    found = list(range(start, end - steps + 1, steps))
    return found[::max(1, math.ceil(len(found) / 30))]


def _score(predictions, origins, values, steps):
    actual = [x for o in origins for x in values[o:o + steps]]
    predicted = [x for row in predictions for x in row]
    return _metrics(actual, predicted), [abs(a - p) for a, p in zip(actual, predicted)]


def evaluate_series(samples, kinds=tuple(NAMES)):
    times, values, step = prepare(samples)
    count = len(values)
    base = {"pipeline": "ml-v1", "available": False, "sample_count": count,
            "step_seconds": step, "horizons": {}, "tested_horizon_seconds": 0}
    if count < MIN_POINTS:
        return {**base, "reason": f"At least {MIN_POINTS} continuous time steps are required; found {count}."}
    train_end, test_start = int(count * 0.6), int(count * 0.8)
    wanted = {}
    for minutes in HORIZONS:
        steps = minutes * 60 // step
        if steps and len(_origins(train_end, test_start, steps)) >= MIN_WINDOWS:
            wanted[minutes] = steps
    if not wanted:
        return {**base, "reason": "Continuous history is too short to test any forecast horizon."}

    models, errors = {}, {}
    for kind in kinds:
        try:  # first fit sees training data only, second adds validation; neither sees test
            models[kind] = (fit(kind, times[:train_end], values[:train_end], step),
                            fit(kind, times[:test_start], values[:test_start], step))
        except ImportError:
            errors[kind] = "Required library is not installed or could not load."
        except Exception as error:
            errors[kind] = str(error)[:200]
    if not models:
        return {**base, "errors": errors, "reason": "No model could be trained for this series."}

    final = {}
    for minutes, steps in wanted.items():
        validation = _origins(train_end, test_start, steps)
        testing = _origins(test_start, count, steps)
        scores = {}
        for kind, (early, later) in models.items():
            try:
                val, residuals = _score(early(validation, values, times, steps), validation, values, steps)
                test, test_errors = _score(later(testing, values, times, steps), testing, values, steps)
                scores[kind] = (val, test, residuals, test_errors)
            except Exception as error:
                errors[kind] = str(error)[:200]
        if not scores:
            continue
        chosen = min(scores, key=lambda k: scores[k][0]["mae"])  # validation only
        _, test, residuals, test_errors = scores[chosen]
        persistence, _ = _score([[values[o - 1]] * steps for o in testing], testing, values, steps)
        passed = (persistence["mae"] > 0
                  and test["mae"] <= persistence["mae"] * (1 - MIN_IMPROVEMENT)
                  and test["rmse"] < persistence["rmse"])
        bound = sorted(residuals)[math.ceil(len(residuals) * 0.9) - 1]
        coverage = sum(e <= bound for e in test_errors) / len(test_errors)
        entry = {
            "passed": passed, "model": chosen, "model_name": NAMES[chosen],
            "test_windows": len(testing), "interval_coverage": round(coverage, 3),
            "metrics": {"selected": test, "persistence": persistence,
                        "all": {NAMES[k]: s[1] for k, s in scores.items()}},
            "forecast": [],
        }
        if passed:
            try:
                if chosen not in final:
                    final[chosen] = fit(chosen, times, values, step)
                path = final[chosen]([count], values, times, steps)[0]
                width = bound if coverage >= 0.8 else None
                entry["forecast"] = [{
                    "measured_at": format_utc(datetime.fromtimestamp(times[-1] + step * (i + 1), timezone.utc)),
                    "value": x,
                    "lower": None if width is None else x - width,
                    "upper": None if width is None else x + width,
                } for i, x in enumerate(path)]
            except Exception as error:
                entry["passed"] = False
                errors[chosen] = str(error)[:200]
        base["horizons"][str(minutes)] = entry

    passing = [int(m) for m, h in base["horizons"].items() if h["passed"]]
    base.update(available=bool(passing), errors=errors, model=bool(passing) or None,
                tested_horizon_seconds=max(passing, default=0) * 60)
    if not passing:
        base["reason"] = "No model beat the persistence baseline on unseen test data."
        if base["horizons"]:
            base["metrics"] = next(iter(base["horizons"].values()))["metrics"]
    return base


def saved_result(candidate, minutes, now):
    """Response fields for a stored evaluation. Never computes a new forecast."""
    entry = candidate.get("horizons", {}).get(str(minutes))
    if not entry:
        return {"available": False, "reason": candidate.get("reason") or
                f"The {minutes}-minute horizon could not be tested with the stored history."}
    info = {key: entry[key] for key in ("metrics", "model_name", "test_windows", "interval_coverage")}
    if not entry["passed"]:
        return {**info, "available": False,
                "reason": "No model passed validation for this horizon."}
    upcoming = [p for p in entry["forecast"]
                if datetime.fromisoformat(p["measured_at"].replace("Z", "+00:00")) > normalize_utc(now)]
    if not upcoming:
        first = datetime.fromisoformat(entry["forecast"][0]["measured_at"].replace("Z", "+00:00"))
        data_end = first - timedelta(seconds=candidate["step_seconds"])
        return {**info, "available": False, "reason":
                f"The saved forecast has expired. Its data ends at {data_end:%d %b %Y, %H:%M} UTC. "
                "Add newer sensor readings, then run the training command again."}
    return {**info, "available": True, "horizon_seconds": minutes * 60, "forecast": upcoming}
