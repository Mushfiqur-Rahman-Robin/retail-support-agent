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

async function requeueRefund(actionId) {
  const row = document.querySelector(`tr[data-action-id="${actionId}"]`);
  const note = row ? row.querySelector(".note").value : "";
  const status = document.getElementById("decision-status");
  const response = await fetch(`/api/v1/approvals/${actionId}/requeue`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    status.textContent = `${body.error || "request_failed"}: ${(body.details || []).join(", ")}`;
    return;
  }
  status.textContent = `Request ${body.id} requeued with the same key.`;
  if (row) row.remove();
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
  const submitButton = chatForm.querySelector('button[type="submit"]');
  chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const result = document.getElementById("chat-result");
    result.classList.add("visible");
    result.replaceChildren();
    result.textContent = "Sending...";
    if (submitButton) submitButton.disabled = true;
    try {
      const eventId = `demo-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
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
      result.replaceChildren();
      if (!response.ok) {
        const pre = document.createElement("pre");
        pre.textContent = JSON.stringify(body, null, 2);
        result.appendChild(pre);
        return;
      }
      const meta = document.createElement("p");
      meta.className = "muted";
      const languageBadge = document.createElement("span");
      languageBadge.className = "badge";
      languageBadge.textContent = String(body.language || "unknown");
      meta.appendChild(languageBadge);
      const parts = [`status ${body.status}`];
      if (body.duplicate) parts.push("duplicate replay");
      if (body.policy_version) parts.push(`policy ${body.policy_version}`);
      if (body.decision_id) parts.push(`decision ${body.decision_id}`);
      meta.appendChild(document.createTextNode(" " + parts.join(" · ")));
      result.appendChild(meta);
      const reply = document.createElement("p");
      reply.textContent = String(body.reply || "");
      result.appendChild(reply);
      (body.actions || []).forEach((action) => {
        const card = document.createElement("div");
        card.className = "action-card";
        const labels = [action.type, action.order_id, action.status, action.amount_bdt ? `${action.amount_bdt} BDT` : "", action.reason].filter(Boolean);
        card.textContent = labels.join(" · ");
        result.appendChild(card);
      });
    } catch (error) {
      result.replaceChildren();
      const failure = document.createElement("p");
      failure.className = "error";
      failure.textContent = "The service could not be reached. Try again.";
      result.appendChild(failure);
    } finally {
      if (submitButton) submitButton.disabled = false;
    }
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
  document.querySelectorAll("button.requeue").forEach((button) => {
    button.addEventListener("click", () => requeueRefund(button.dataset.id));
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
