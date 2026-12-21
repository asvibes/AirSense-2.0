(() => {
  "use strict";

  function pointDetails(reading) {
    const aggregated = reading.aggregated === true || reading.aggregated === "true";
    const hasValue = reading.value !== null && reading.value !== undefined && reading.value !== "";
    return {
      parameter: reading.metric_name || reading.metric || "Parameter unavailable",
      value: hasValue ? String(reading.value) : "Reading unavailable",
      unit: reading.unit || "Unit unavailable",
      timestamp: reading.measured_at || "Timestamp unavailable",
      sensorId: reading.sensor_id || "Unavailable",
      aggregated,
      sampleCount: reading.sample_count || ""
    };
  }

  function createInteractionState() {
    let active = null;
    let pinned = false;
    return {
      hover(point) {
        if (!pinned) active = point;
        return active;
      },
      leave() {
        if (!pinned) active = null;
        return active;
      },
      select(point) {
        active = point;
        pinned = true;
        return active;
      },
      dismiss() {
        active = null;
        pinned = false;
        return active;
      },
      get active() { return active; },
      get pinned() { return pinned; }
    };
  }

  const api = { pointDetails, createInteractionState };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof window !== "undefined") window.HistoryChartTooltip = api;
})();
