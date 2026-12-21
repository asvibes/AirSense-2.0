const test = require("node:test");
const assert = require("node:assert/strict");
const {
  pointDetails,
  createInteractionState
} = require("../app/static/js/history-chart-tooltip.js");

test("tooltip shows the exact stored parameter, value, unit, timestamp, and sensor ID", () => {
  const details = pointDetails({
    metric_name: "Carbon dioxide",
    metric: "CO2",
    value: "843.125",
    unit: "ppm",
    measured_at: "2026-12-21T11:34:59.129311Z",
    sensor_id: "sensor-abc-123"
  });
  assert.deepEqual(details, {
    parameter: "Carbon dioxide",
    value: "843.125",
    unit: "ppm",
    timestamp: "2026-12-21T11:34:59.129311Z",
    sensorId: "sensor-abc-123",
    aggregated: false,
    sampleCount: ""
  });
});

test("missing values and identifiers are labeled unavailable rather than invented", () => {
  const details = pointDetails({ metric: "PM2.5", value: null, measured_at: "" });
  assert.equal(details.parameter, "PM2.5");
  assert.equal(details.value, "Reading unavailable");
  assert.equal(details.unit, "Unit unavailable");
  assert.equal(details.timestamp, "Timestamp unavailable");
  assert.equal(details.sensorId, "Unavailable");
});

test("aggregated chart points are identified as summaries, not individual readings", () => {
  const details = pointDetails({
    metric_name: "Temperature",
    value: 21.5,
    unit: "C",
    measured_at: "2026-12-21T00:00:00.000Z",
    aggregated: true,
    sample_count: 12
  });
  assert.equal(details.value, "21.5");
  assert.equal(details.aggregated, true);
  assert.equal(details.sampleCount, 12);
});

test("mouse hover details clear on leave, while a selected touch point persists until dismissed", () => {
  const interaction = createInteractionState();
  const first = { id: "reading-1" };
  const second = { id: "reading-2" };

  assert.equal(interaction.hover(first), first);
  assert.equal(interaction.leave(), null);
  assert.equal(interaction.select(first), first);
  assert.equal(interaction.pinned, true);
  assert.equal(interaction.leave(), first);
  assert.equal(interaction.select(second), second);
  assert.equal(interaction.active, second);
  assert.equal(interaction.dismiss(), null);
  assert.equal(interaction.pinned, false);
});
