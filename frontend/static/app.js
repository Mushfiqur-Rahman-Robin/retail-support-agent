/** Client behavior for the server rendered operations pages. */

const ERROR_MESSAGES = {
  unauthorized: "Invalid username or password.",
  rate_limited: "Too many attempts. Wait a moment and try again.",
  validation_failed: "Please check the submitted values.",
  conflict_stale: "This request changed while you were working. Refresh to see the latest state.",
  not_found_in_scope: "That item is not in your scope.",
  forbidden: "Your role does not allow this action.",
  internal_error: "Something went wrong on the server. Try again.",
};

function byId(id) {
  return document.getElementById(id);
}

function makeElement(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function showToast(message, kind = "info") {
  const region = byId("toast-region");
  if (!region) return;
  const toast = makeElement("div", `toast toast--${kind}`, message);
  region.appendChild(toast);
  window.setTimeout(() => toast.remove(), 4500);
}

function errorText(body, fallback) {
  const code = body && body.error ? body.error : fallback;
  const details = body && Array.isArray(body.details) ? body.details : [];
  const friendly = ERROR_MESSAGES[code] || code || fallback;
  return details.length ? `${friendly} (${details.join("; ")})` : friendly;
}

function setButtonBusy(button, busy, label) {
  if (!button) return;
  if (busy) {
    if (!button.dataset.originalLabel) {
      button.dataset.originalLabel = button.textContent || "";
    }
    button.disabled = true;
    if (label) button.textContent = label;
  } else {
    button.disabled = false;
    if (button.dataset.originalLabel) {
      button.textContent = button.dataset.originalLabel;
      delete button.dataset.originalLabel;
    }
  }
}

function setupNavigation() {
  const sidebar = byId("sidebar");
  const openButton = byId("nav-open");
  const closeButton = byId("nav-close");
  const backdrop = byId("sidebar-backdrop");
  if (!sidebar || !openButton) return;
  const isMobile = () => window.innerWidth <= 960;

  const syncClosedState = () => {
    const mobileClosed = isMobile() && !sidebar.classList.contains("is-open");
    sidebar.inert = mobileClosed;
    sidebar.setAttribute("aria-hidden", mobileClosed ? "true" : "false");
  };

  const setOpen = (open, restoreFocus = false) => {
    sidebar.classList.toggle("is-open", open);
    openButton.setAttribute("aria-expanded", open ? "true" : "false");
    if (backdrop) backdrop.hidden = !open;
    document.body.style.overflow = open ? "hidden" : "";
    syncClosedState();
    if (open && isMobile()) {
      const firstLink = sidebar.querySelector("a, button");
      if (firstLink) firstLink.focus();
    } else if (!open && restoreFocus) {
      openButton.focus();
    }
  };

  openButton.addEventListener("click", () => setOpen(true));
  if (closeButton) closeButton.addEventListener("click", () => setOpen(false, true));
  if (backdrop) backdrop.addEventListener("click", () => setOpen(false, true));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && sidebar.classList.contains("is-open")) {
      setOpen(false, true);
    }
  });
  sidebar.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", () => setOpen(false));
  });
  window.addEventListener("resize", () => {
    if (!isMobile()) {
      sidebar.classList.remove("is-open");
      openButton.setAttribute("aria-expanded", "false");
      if (backdrop) backdrop.hidden = true;
      document.body.style.overflow = "";
    }
    syncClosedState();
  });
  syncClosedState();
}

function setupLogout() {
  const button = byId("logout-button");
  if (!button) return;
  button.addEventListener("click", async () => {
    setButtonBusy(button, true, "Signing out...");
    try {
      const response = await fetch("/api/v1/staff/session", { method: "DELETE" });
      if (!response.ok) {
        throw new Error("logout_failed");
      }
      window.location.href = "/login";
    } catch (_error) {
      setButtonBusy(button, false);
      showToast("Could not sign out. Try again.", "error");
    }
  });
}

async function submitLogin(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const errorBox = byId("login-error");
  const submitButton = form.querySelector('button[type="submit"]');
  if (errorBox) errorBox.textContent = "";
  setButtonBusy(submitButton, true, "Signing in...");
  try {
    const response = await fetch("/api/v1/staff/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: form.username.value.trim(),
        password: form.password.value,
      }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (errorBox) errorBox.textContent = errorText(body, "Login failed.");
      return;
    }
    const role = body.role || "viewer";
    window.location.href = role === "viewer" ? "/analytics" : "/approvals";
  } catch (_error) {
    if (errorBox) errorBox.textContent = "The service could not be reached. Try again.";
  } finally {
    setButtonBusy(submitButton, false);
  }
}

function formatAge(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  if (total < 60) return `${total}s`;
  if (total < 3600) {
    const minutes = Math.floor(total / 60);
    const remainder = total % 60;
    return `${minutes}m ${remainder}s`;
  }
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  return `${hours}h ${minutes}m`;
}

function setupAges() {
  document.querySelectorAll(".age[data-seconds]").forEach((node) => {
    const seconds = Number(node.dataset.seconds || 0);
    node.title = `${seconds} seconds`;
    node.textContent = formatAge(seconds);
  });
}

function setDecisionStatus(message, kind) {
  const status = byId("decision-status");
  if (!status) return;
  status.textContent = message;
  status.classList.remove("status-message--error", "status-message--success");
  if (kind) status.classList.add(`status-message--${kind}`);
}

async function requeueRefund(actionId, button) {
  const row = document.querySelector(`tr[data-action-id="${actionId}"]`);
  const noteInput = row ? row.querySelector(".note") : null;
  const note = noteInput ? noteInput.value.trim() : "";
  setButtonBusy(button, true, "Requeuing...");
  try {
    const response = await fetch(`/api/v1/approvals/${actionId}/requeue`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = errorText(body, "request_failed");
      setDecisionStatus(message, "error");
      showToast(message, "error");
      return;
    }
    const message = `Request ${body.id} requeued with the same key.`;
    setDecisionStatus(message, "success");
    showToast("Refund requeued for the provider pipeline.", "success");
    if (row) row.remove();
  } catch (_error) {
    setDecisionStatus("The service could not be reached. Try again.", "error");
  } finally {
    setButtonBusy(button, false);
  }
}

async function decideApproval(actionId, decision, button) {
  const row = document.querySelector(`tr[data-action-id="${actionId}"]`);
  const noteInput = row ? row.querySelector(".note") : null;
  const note = noteInput ? noteInput.value.trim() : "";
  const endpoint = decision === "approved" ? "approve" : "reject";
  setButtonBusy(button, true, decision === "approved" ? "Approving..." : "Rejecting...");
  try {
    const response = await fetch(`/api/v1/approvals/${actionId}/${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = errorText(body, "request_failed");
      setDecisionStatus(message, "error");
      showToast(message, "error");
      return;
    }
    const message = `Request ${body.id} is now ${body.status}.`;
    setDecisionStatus(message, "success");
    showToast(
      decision === "approved" ? "Refund approved and queued for payment." : "Refund rejected.",
      "success",
    );
    if (row) row.remove();
  } catch (_error) {
    setDecisionStatus("The service could not be reached. Try again.", "error");
  } finally {
    setButtonBusy(button, false);
  }
}

function setupApprovals() {
  document.querySelectorAll("button.approve").forEach((button) => {
    button.addEventListener("click", () =>
      decideApproval(button.dataset.id, "approved", button),
    );
  });
  document.querySelectorAll("button.reject").forEach((button) => {
    button.addEventListener("click", () =>
      decideApproval(button.dataset.id, "rejected", button),
    );
  });
  document.querySelectorAll("button.requeue").forEach((button) => {
    button.addEventListener("click", () => requeueRefund(button.dataset.id, button));
  });
}

const conversationSequences = new Map();

function nextSequence(tenant, phone) {
  const key = `${tenant}:${phone}`;
  const next = (conversationSequences.get(key) || 0) + 1;
  conversationSequences.set(key, next);
  return next;
}

function appendChatBubble(stream, role, content) {
  const empty = byId("chat-empty");
  if (empty) empty.remove();
  const bubble = makeElement("div", `chat-bubble chat-bubble--${role}`);
  const label = makeElement(
    "div",
    "chat-bubble-label",
    role === "user" ? "Customer" : "Support agent",
  );
  bubble.appendChild(label);
  const body = makeElement("p", "", content);
  bubble.appendChild(body);
  stream.appendChild(bubble);
  stream.scrollTop = stream.scrollHeight;
  return bubble;
}

function appendTypingBubble(stream) {
  const empty = byId("chat-empty");
  if (empty) empty.remove();
  const bubble = makeElement("div", "chat-bubble chat-bubble--assistant");
  const label = makeElement("div", "chat-bubble-label", "Support agent");
  bubble.appendChild(label);
  const typing = makeElement("div", "chat-typing");
  typing.appendChild(makeElement("span"));
  typing.appendChild(makeElement("span"));
  typing.appendChild(makeElement("span"));
  bubble.appendChild(typing);
  stream.appendChild(bubble);
  stream.scrollTop = stream.scrollHeight;
  return bubble;
}

function renderResponseActions(actions) {
  const fragment = document.createDocumentFragment();
  actions.forEach((action) => {
    const card = makeElement("div", "action-card");
    const head = makeElement("div", "action-card-head");
    head.appendChild(makeElement("span", "action-card-title", String(action.type || "action")));
    const status = makeElement("span", "badge badge--brand", String(action.status || "recorded"));
    head.appendChild(status);
    card.appendChild(head);

    const fields = [
      ["Order", action.order_id],
      ["Amount", action.amount_bdt ? `${action.amount_bdt} BDT` : ""],
      ["Action id", action.action_id],
      ["Reason", action.reason],
    ].filter(([, value]) => value !== undefined && value !== null && value !== "");

    if (fields.length) {
      const grid = makeElement("div", "action-card-grid");
      fields.forEach(([label, value]) => {
        const cell = makeElement("div");
        cell.appendChild(makeElement("span", "", label));
        cell.appendChild(makeElement("strong", "", String(value)));
        grid.appendChild(cell);
      });
      card.appendChild(grid);
    }
    fragment.appendChild(card);
  });
  return fragment;
}

function renderChatResult(result, body) {
  result.replaceChildren();
  const meta = makeElement("div", "response-meta");
  meta.appendChild(makeElement("span", "badge badge--neutral", `status ${body.status}`));
  meta.appendChild(makeElement("span", "badge badge--brand", String(body.language || "unknown")));
  if (body.duplicate) meta.appendChild(makeElement("span", "badge badge--warning", "duplicate replay"));
  if (body.policy_version) meta.appendChild(makeElement("span", "badge badge--neutral", `policy ${body.policy_version}`));
  if (body.decision_id) meta.appendChild(makeElement("span", "badge badge--neutral", String(body.decision_id)));
  result.appendChild(meta);

  result.appendChild(makeElement("p", "response-reply", String(body.reply || "")));
  const actions = Array.isArray(body.actions) ? body.actions : [];
  if (actions.length) {
    result.appendChild(renderResponseActions(actions));
  }

  const details = makeElement("details", "raw-details");
  details.appendChild(makeElement("summary", "", "Inspect response JSON"));
  details.appendChild(makeElement("pre", "code-block", JSON.stringify(body, null, 2)));
  result.appendChild(details);

  const badge = byId("result-status-badge");
  if (badge) {
    badge.textContent = body.duplicate ? "Duplicate" : String(body.status || "Processed");
    badge.className = body.duplicate ? "badge badge--warning" : "badge badge--success";
  }
}

function setupChat() {
  const chatForm = byId("chat-form");
  if (!chatForm) return;
  const stream = byId("chat-stream");
  const result = byId("chat-result");
  const submitButton = chatForm.querySelector('button[type="submit"]');
  const tenantSelect = byId("tenant");
  const phoneInput = byId("phone");
  const messageInput = byId("message");

  chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!stream || !result) return;
    const tenant = tenantSelect.value;
    const phone = phoneInput.value.trim();
    const message = messageInput.value.trim();
    if (!message) return;

    appendChatBubble(stream, "user", message);
    const typingBubble = appendTypingBubble(stream);
    setButtonBusy(submitButton, true, "Sending...");
    try {
      const eventId = `demo-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
      const payload = {
        event_id: eventId,
        tenant,
        from: phone,
        seq: nextSequence(tenant, phone),
        sent_at: new Date().toISOString(),
        text: message,
      };
      const response = await fetch("/webhook", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => ({}));
      typingBubble.remove();
      if (!response.ok) {
        const detail = errorText(body, "The message was rejected.");
        appendChatBubble(stream, "error", detail);
        result.replaceChildren();
        result.appendChild(makeElement("div", "chat-bubble chat-bubble--error", detail));
        const badge = byId("result-status-badge");
        if (badge) {
          badge.textContent = "Rejected";
          badge.className = "badge badge--danger";
        }
        return;
      }
      appendChatBubble(stream, "assistant", String(body.reply || ""));
      renderChatResult(result, body);
      messageInput.value = "";
    } catch (_error) {
      typingBubble.remove();
      const failure = "The service could not be reached. Try again.";
      appendChatBubble(stream, "error", failure);
      result.replaceChildren();
      result.appendChild(makeElement("div", "chat-bubble chat-bubble--error", failure));
      const badge = byId("result-status-badge");
      if (badge) {
        badge.textContent = "Offline";
        badge.className = "badge badge--danger";
      }
    } finally {
      setButtonBusy(submitButton, false);
    }
  });

  messageInput.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      chatForm.requestSubmit();
    }
  });

  document.querySelectorAll(".chip-button").forEach((button) => {
    button.addEventListener("click", () => {
      if (button.dataset.tenant) tenantSelect.value = button.dataset.tenant;
      if (button.dataset.phone) phoneInput.value = button.dataset.phone;
      if (button.dataset.message) messageInput.value = button.dataset.message;
      chatForm.requestSubmit();
    });
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setupNavigation();
  setupLogout();
  setupAges();
  setupApprovals();
  setupChat();
  const loginForm = byId("login-form");
  if (loginForm) loginForm.addEventListener("submit", submitLogin);
});
