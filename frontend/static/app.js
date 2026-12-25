async function submitLogin(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const errorBox = document.getElementById("login-error");
  errorBox.textContent = "";
  const response = await fetch("/api/v1/staff/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      username: form.username.value,
      password: form.password.value,
    }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ error: "login_failed" }));
    errorBox.textContent = body.error || "login_failed";
    return;
  }
  window.location.href = "/approvals";
}

async function decideApproval(actionId, decision) {
  const row = document.querySelector(`tr[data-action-id="${actionId}"]`);
  const note = row ? row.querySelector(".note").value : "";
  const status = document.getElementById("decision-status");
  const response = await fetch(`/api/v1/approvals/${actionId}/${decision === "approved" ? "approve" : "reject"}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    status.textContent = `${body.error || "request_failed"}: ${(body.details || []).join(", ")}`;
    return;
  }
  status.textContent = `Request ${body.id} is now ${body.status}.`;
  if (row) row.remove();
}

const chatForm = document.getElementById("chat-form");
if (chatForm) {
  chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const result = document.getElementById("chat-result");
    result.classList.add("visible");
    result.textContent = "Sending...";
    const eventId = `demo-${Date.now()}`;
    const payload = {
      event_id: eventId,
      tenant: document.getElementById("tenant").value,
      from: document.getElementById("phone").value,
      seq: 1,
      sent_at: new Date().toISOString(),
      text: document.getElementById("message").value,
    };
    const response = await fetch("/webhook", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = await response.json().catch(() => ({}));
    result.innerHTML = "";
    if (!response.ok) {
      const pre = document.createElement("pre");
      pre.textContent = JSON.stringify(body, null, 2);
      result.appendChild(pre);
      return;
    }
    const meta = document.createElement("p");
    meta.className = "muted";
    meta.innerHTML = `<span class="badge">${body.language}</span> status ${body.status}` +
      (body.policy_version ? ` · policy ${body.policy_version}` : "");
    result.appendChild(meta);
    const reply = document.createElement("p");
    reply.textContent = body.reply;
    result.appendChild(reply);
    (body.actions || []).forEach((action) => {
      const card = document.createElement("div");
      card.className = "action-card";
      card.textContent = `${action.type} · ${action.order_id || ""} · ${action.status || ""}${action.amount_bdt ? " · " + action.amount_bdt + " BDT" : ""}`;
      result.appendChild(card);
    });
  });
}

document.addEventListener("DOMContentLoaded", () => {
  const loginForm = document.getElementById("login-form");
  if (loginForm) loginForm.addEventListener("submit", submitLogin);
  document.querySelectorAll("button.approve").forEach((button) => {
    button.addEventListener("click", () => decideApproval(button.dataset.id, "approved"));
  });
  document.querySelectorAll("button.reject").forEach((button) => {
    button.addEventListener("click", () => decideApproval(button.dataset.id, "rejected"));
  });
  const analyticsRoot = document.getElementById("analytics-root");
  if (analyticsRoot) {
    fetch(analyticsRoot.dataset.endpoint)
      .then((response) => response.ok ? response.json() : Promise.reject(response))
      .then((data) => {
        analyticsRoot.textContent = JSON.stringify(data, null, 2);
      })
      .catch(() => {
        analyticsRoot.textContent = "Analytics unavailable for this session.";
      });
  }
});
