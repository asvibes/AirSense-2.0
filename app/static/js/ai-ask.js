(() => {
  const config = JSON.parse(document.getElementById("airsense-config").textContent);
  const page = document.querySelector("#view-overview, .view");
  if (!page) return;

  const card = document.createElement("article");
  card.className = "card subpage-card";
  card.innerHTML = `
    <h2>Ask AirSense</h2>
    <form>
      <label class="field">Your question
        <input name="question" maxlength="500" required placeholder="What do my current readings indicate?">
      </label>
      <button class="btn btn-primary" type="submit">Ask</button>
    </form>
    <p role="alert"><strong></strong></p>
    <p role="status"></p>`;
  page.append(card);

  const form = card.querySelector("form");
  const button = card.querySelector("button");
  const warning = card.querySelector("strong");
  const output = card.querySelector('[role="status"]');
  output.style.whiteSpace = "pre-line";

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    warning.textContent = "";
    output.textContent = "Thinking… this can take a minute.";
    try {
      const response = await fetch(`/api/homes/${config.homeId}/ai/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": config.csrfToken },
        body: JSON.stringify({ question: form.elements.question.value }),
      });
      const data = await response.json();
      warning.textContent = (data.warnings || []).join(" ");
      output.textContent = data.answer || data.error || "No answer received.";
    } catch {
      output.textContent = "Could not reach the AI assistant.";
    } finally {
      button.disabled = false;
    }
  });
})();