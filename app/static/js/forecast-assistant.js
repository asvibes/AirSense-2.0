(() => {
  "use strict";
  const config = JSON.parse(document.getElementById("predictions-config").textContent);
  const card = document.getElementById("forecast-assistant");
  const form = card.querySelector("form");
  const input = card.querySelector("input");
  const button = card.querySelector("button");
  const output = card.querySelector('[role="status"]');
  const value = id => document.getElementById(id).value;
  let pending = null;

  function show(text, state = "") {
    output.textContent = text;
    output.dataset.state = state;
  }

  ["household", "room", "sensor", "metric", "horizon"].forEach(id =>
    document.getElementById(id).addEventListener("change", () => {
      pending?.abort();
      pending = null;
      button.disabled = false;
      show("Selection changed. Ask again for this selection.");
    })
  );

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!value("metric")) return show("Choose a parameter first.");
    const controller = pending = new AbortController();
    button.disabled = true;
    show("Thinking… this can take a minute.");
    try {
      const response = await fetch(`/api/homes/${encodeURIComponent(value("household"))}/ai/forecast`, {
        method: "POST",
        signal: controller.signal,
        headers: { "Content-Type": "application/json", "X-CSRF-Token": config.csrfToken },
        body: JSON.stringify({
          question: input.value,
          room_id: value("room"),
          sensor_id: value("sensor"),
          metric: value("metric"),
          horizon_minutes: Number(value("horizon")) * 60
        })
      });
      const data = await response.json();
      if (controller !== pending) return;
      if (!response.ok) show(data.error || "The request failed.", "error");
      else show(`${data.forecast_status}\n\n${data.answer}`);
    } catch {
      if (controller === pending) show("Could not reach the AI assistant.", "error");
    } finally {
      if (controller === pending) button.disabled = false;
    }
  });
})();
