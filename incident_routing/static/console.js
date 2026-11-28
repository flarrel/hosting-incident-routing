const byId = (id) => document.getElementById(id);
const operatorForm = byId("access-form");
const operatorInput = byId("operator-token");
const queueFilter = byId("queue-filter");
const queueStatus = byId("queue-status");
const incidentList = byId("incidents");
const intakeForm = byId("intake-form");
const intakeStatus = byId("intake-status");

const queues = {
  manual_review: "Manual review",
  availability: "Availability",
  capacity: "Capacity",
  certificates: "Certificates",
};
const sampleAlerts = {
  availability: { failure_rate: 0.48, latency_ms: 2850, cpu_percent: 49, disk_percent: 55, certificate_days_left: 80 },
  capacity: { failure_rate: 0.15, latency_ms: 1180, cpu_percent: 69, disk_percent: 97, certificate_days_left: 55 },
  certificates: { failure_rate: 0.05, latency_ms: 940, cpu_percent: 55, disk_percent: 51, certificate_days_left: 2 },
};

let operatorToken = "";
let refreshId = 0;

async function api(path, token, options = {}) {
  const headers = { Authorization: "Bearer " + token };
  if (options.body) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { ...options, headers });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "The request failed.");
  return body;
}

function incidentCard(incident) {
  const card = document.createElement("li");
  card.className = "incident";
  const title = document.createElement("h3");
  title.textContent = incident.service + " · " + incident.event_id;
  const details = document.createElement("p");
  details.className = "incident-details";
  const current = queues[incident.operator_queue || incident.recommendation || "manual_review"];
  const proposed = queues[incident.recommendation || "manual_review"];
  const score = incident.confidence === null ? "" : " · " + Math.round(incident.confidence * 100) + "% model score";
  const version = incident.model_version ? " · model " + incident.model_version : " · inference unavailable";
  details.textContent = "Current queue: " + current + " · Model: " + proposed + score + version;
  const form = document.createElement("form");
  form.className = "incident-actions";
  const picker = document.createElement("select");
  picker.setAttribute("aria-label", "New queue for " + incident.event_id);
  for (const [value, label] of Object.entries(queues)) {
    if (value !== "manual_review") picker.add(new Option(label, value));
  }
  picker.value = incident.operator_queue || incident.recommendation || "availability";
  const save = document.createElement("button");
  save.type = "submit";
  save.textContent = "Save route";
  form.append(picker, save);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    try {
      await api("/api/incidents/" + encodeURIComponent(incident.event_id) + "/queue", operatorToken,
        { method: "PUT", body: JSON.stringify({ queue: picker.value }) });
      await refreshQueue("Route saved. ");
    } catch (error) {
      queueStatus.textContent = error.message;
      save.disabled = false;
    }
  });
  card.append(title, details, form);
  return card;
}

async function refreshQueue(prefix = "") {
  if (!operatorToken) return;
  const currentRefresh = ++refreshId;
  const value = queueFilter.value;
  const query = value ? "?queue=" + encodeURIComponent(value) : "";
  queueStatus.textContent = "Loading incidents…";
  try {
    const { incidents } = await api("/api/incidents" + query, operatorToken);
    if (currentRefresh !== refreshId) return;
    incidentList.replaceChildren(...incidents.map(incidentCard));
    queueFilter.disabled = false;
    queueStatus.textContent = prefix + (incidents.length ? incidents.length + " shown." : "No incidents in this queue.");
  } catch (error) {
    if (currentRefresh !== refreshId) return;
    queueStatus.textContent = error.message;
    incidentList.replaceChildren();
    queueFilter.disabled = true;
  }
}

operatorForm.addEventListener("submit", (event) => {
  event.preventDefault();
  operatorToken = operatorInput.value.trim();
  operatorInput.value = "";
  refreshQueue();
});
queueFilter.addEventListener("change", () => refreshQueue());
intakeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const token = byId("intake-token");
  const button = intakeForm.querySelector("button");
  button.disabled = true;
  intakeStatus.textContent = "Sending sample alert…";
  const alert = {
    event_id: "demo-" + Date.now() + "-" + Math.floor(Math.random() * 1e6),
    service: "edge-demo",
    ...sampleAlerts[byId("sample").value],
  };
  try {
    const incident = await api("/api/alerts", token.value.trim(), { method: "POST", body: JSON.stringify(alert) });
    intakeStatus.textContent = "Alert received. Queue: " + queues[incident.recommendation || "manual_review"] + ".";
    token.value = "";
    await refreshQueue();
  } catch (error) {
    intakeStatus.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
