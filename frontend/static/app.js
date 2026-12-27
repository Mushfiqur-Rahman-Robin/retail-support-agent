/** Client behavior for the AI agent chat and operations pages. */

const ERROR_MESSAGES = {
  unauthorized: "Your session is missing or invalid. Sign in again.",
  rate_limited: "Too many attempts. Wait a moment and try again.",
  validation_failed: "Please check the submitted values.",
  payload_too_large: "That file is larger than the upload limit.",
  bad_phone: "Enter a valid Bangladeshi mobile number.",
  unknown_tenant: "Choose one of the supported brands.",
  provider_error: "The media provider is unavailable right now. Try again later.",
  conflict_stale: "This request changed while you were working. Refresh to see the latest state.",
  conflict_photo_required: "A damage photo with a damaged vision verdict is required before this refund can be approved.",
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

let storedTheme = null;
try {
  storedTheme = window.localStorage.getItem("rsa-theme");
} catch (_error) {
  storedTheme = null;
}

function applyTheme(theme, persist = false) {
  const resolved = theme === "dark" ? "dark" : "light";
  document.documentElement.dataset.theme = resolved;
  document.querySelectorAll(".theme-label").forEach((label) => {
    label.textContent = resolved === "dark" ? "Light mode" : "Dark mode";
  });
  document
    .querySelectorAll("[data-theme-toggle]")
    .forEach((button) =>
      button.setAttribute(
        "aria-label",
        resolved === "dark" ? "Switch to light mode" : "Switch to dark mode",
      ),
    );
  if (persist) {
    try {
      window.localStorage.setItem("rsa-theme", resolved);
    } catch (_error) {
      storedTheme = null;
    }
  }
}

function setupTheme() {
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  const initial = storedTheme || (media.matches ? "dark" : "light");
  applyTheme(initial);
  document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
    button.addEventListener("click", () => {
      const next =
        document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      applyTheme(next, true);
    });
  });
  if (typeof media.addEventListener === "function") {
    media.addEventListener("change", (event) => {
      let preference = null;
      try {
        preference = window.localStorage.getItem("rsa-theme");
      } catch (_error) {
        preference = null;
      }
      if (!preference) {
        applyTheme(event.matches ? "dark" : "light");
      }
    });
  }
}

function setupNavigation() {
  const sidebar = byId("sidebar");
  const openButton = byId("nav-open");
  const closeButton = byId("nav-close");
  const backdrop = byId("sidebar-backdrop");
  if (!sidebar || !openButton) return;
  const isMobile = () => window.innerWidth <= 1024;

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
      const firstControl = sidebar.querySelector("a, button");
      if (firstControl) firstControl.focus();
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
      if (!response.ok) throw new Error("logout_failed");
      window.location.href = "/login";
    } catch (_error) {
      setButtonBusy(button, false);
      showToast("Could not sign out. Try again.", "error");
    }
  });
}

async function submitAccessGate(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const errorBox = byId("access-error");
  const submitButton = form.querySelector('button[type="submit"]');
  if (errorBox) errorBox.textContent = "";
  setButtonBusy(submitButton, true, "Checking...");
  try {
    const response = await fetch("/api/v1/site/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: form.username.value.trim(),
        password: form.password.value,
        next: byId("access-next") ? byId("access-next").value : "/",
      }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (errorBox) {
        errorBox.textContent =
          body.error === "rate_limited"
            ? "Too many attempts. Wait a moment and try again."
            : "Invalid username or password.";
      }
      return;
    }
    window.location.href = body.redirect || "/";
  } catch (_error) {
    if (errorBox) errorBox.textContent = "The service could not be reached. Try again.";
  } finally {
    setButtonBusy(submitButton, false);
  }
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
      if (errorBox) {
        errorBox.textContent =
          body.error === "unauthorized"
            ? "Invalid username or password."
            : errorText(body, "Login failed.");
      }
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
    return `${Math.floor(total / 60)}m ${total % 60}s`;
  }
  return `${Math.floor(total / 3600)}h ${Math.floor((total % 3600) / 60)}m`;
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
    setDecisionStatus(`Request ${body.id} requeued with the same key.`, "success");
    showToast("Refund requeued for the payment pipeline.", "success");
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
    setDecisionStatus(`Request ${body.id} is now ${body.status}.`, "success");
    showToast(
      decision === "approved"
        ? "Refund approved and queued for payment."
        : "Refund rejected.",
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
let initialWelcome = null;
let initialResult = null;

function selectedBrandLabel() {
  const select = byId("tenant");
  if (!select) return "Aurora";
  const text = select.options[select.selectedIndex]
    ? select.options[select.selectedIndex].textContent
    : "Aurora";
  return String(text).split("·")[0].trim() || "Aurora";
}

function updateChatContext() {
  const tenantSelect = byId("tenant");
  const phoneInput = byId("phone");
  if (!tenantSelect || !phoneInput) return;
  const brand = selectedBrandLabel();
  const tenant = tenantSelect.value;
  const title = byId("agent-brand-title");
  const badge = byId("tenant-badge");
  const scope = byId("composer-scope");
  if (title) title.textContent = brand;
  if (badge) badge.textContent = brand;
  if (scope) scope.textContent = `${brand} · ${phoneInput.value.trim() || "phone"}`;
}

function nextSequence(tenant, phone) {
  const key = `${tenant}:${phone}`;
  return (conversationSequences.get(key) || 0) + 1;
}

function commitSequence(tenant, phone, seq) {
  const key = `${tenant}:${phone}`;
  const current = conversationSequences.get(key) || 0;
  if (seq > current) conversationSequences.set(key, seq);
}

function appendChatBubble(stream, role, content, attachmentLabel) {
  const welcome = byId("chat-empty");
  if (welcome) welcome.remove();
  const bubble = makeElement("div", `chat-bubble chat-bubble--${role}`);
  bubble.appendChild(
    makeElement(
      "div",
      "chat-bubble-label",
      role === "user" ? "Customer" : "Support agent",
    ),
  );
  bubble.appendChild(makeElement("p", "", content));
  if (attachmentLabel) {
    bubble.appendChild(makeElement("span", "chat-attachment-note", attachmentLabel));
  }
  stream.appendChild(bubble);
  stream.scrollTop = stream.scrollHeight;
  return bubble;
}

function appendTypingBubble(stream) {
  const welcome = byId("chat-empty");
  if (welcome) welcome.remove();
  const bubble = makeElement("div", "chat-bubble chat-bubble--assistant");
  bubble.appendChild(makeElement("div", "chat-bubble-label", "Support agent"));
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
    head.appendChild(makeElement("span", "badge badge--brand", String(action.status || "recorded")));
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

function renderChatResult(result, body, mediaInfo) {
  result.replaceChildren();
  const meta = makeElement("div", "response-meta");
  meta.appendChild(makeElement("span", "badge badge--neutral", `status ${body.status}`));
  meta.appendChild(makeElement("span", "badge badge--brand", String(body.language || "unknown")));
  if (body.duplicate) meta.appendChild(makeElement("span", "badge badge--warning", "duplicate replay"));
  if (mediaInfo && mediaInfo.image) meta.appendChild(makeElement("span", "badge badge--vision", "photo attached"));
  if (mediaInfo && mediaInfo.voice) meta.appendChild(makeElement("span", "badge badge--vision", "voice message"));
  result.appendChild(meta);

  const facts = makeElement("div", "action-card");
  const factsHead = makeElement("div", "action-card-head");
  factsHead.appendChild(makeElement("span", "action-card-title", "What the agent recorded"));
  facts.appendChild(factsHead);
  const grid = makeElement("div", "action-card-grid");
  const rows = [
    ["Language", String(body.language || "unknown")],
    ["Policy version", body.policy_version || "not resolved"],
    ["Decision", body.decision_id || "none"],
    ["Actions", String(Array.isArray(body.actions) ? body.actions.length : 0)],
  ];
  if (mediaInfo && mediaInfo.image) rows.push(["Photo", "attached and stored"]);
  if (mediaInfo && mediaInfo.voice) rows.push(["Voice", "transcribed as text"]);
  rows.forEach(([label, value]) => {
    const cell = makeElement("div");
    cell.appendChild(makeElement("span", "", label));
    cell.appendChild(makeElement("strong", "", value));
    grid.appendChild(cell);
  });
  facts.appendChild(grid);
  result.appendChild(facts);

  const actions = Array.isArray(body.actions) ? body.actions : [];
  if (actions.length) {
    result.appendChild(renderResponseActions(actions));
  }

  const details = makeElement("details", "raw-details");
  details.appendChild(makeElement("summary", "", "Technical response JSON"));
  details.appendChild(makeElement("pre", "code-block", JSON.stringify(body, null, 2)));
  result.appendChild(details);

  const badge = byId("result-status-badge");
  if (badge) {
    badge.textContent = body.duplicate ? "Duplicate" : "Replied";
    badge.className = body.duplicate ? "badge badge--warning" : "badge badge--success";
  }
}

function resetConversation(stream, result) {
  conversationSequences.clear();
  clearAttachment("image");
  clearAttachment("voice");
  if (initialWelcome) stream.replaceChildren(initialWelcome.cloneNode(true));
  if (initialResult) {
    result.replaceChildren(...initialResult.map((node) => node.cloneNode(true)));
  }
  const badge = byId("result-status-badge");
  if (badge) {
    badge.textContent = "Waiting";
    badge.className = "badge badge--neutral";
  }
  const message = byId("message");
  if (message) message.focus();
}

const chatAttachments = { image: null, voice: null };
let mediaRecorder = null;
let recordingChunks = [];

function formatFileSize(bytes) {
  const size = Number(bytes) || 0;
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(2)} MB`;
}

function renderAttachmentBar() {
  const bar = byId("attachment-bar");
  if (!bar) return;
  bar.replaceChildren();
  const entries = [
    ["image", chatAttachments.image, "Photo"],
    ["voice", chatAttachments.voice, "Voice note"],
  ];
  entries.forEach(([kind, attachment, label]) => {
    if (!attachment) return;
    const chip = makeElement("div", "attachment-chip");
    chip.dataset.attachmentKind = kind;
    if (kind === "image" && attachment.previewUrl) {
      const image = document.createElement("img");
      image.src = attachment.previewUrl;
      image.alt = "Selected damage photo preview";
      chip.appendChild(image);
    }
    const copy = makeElement("div", "attachment-chip-copy");
    copy.appendChild(
      makeElement("strong", "", `${label}: ${attachment.file.name || "attachment"}`),
    );
    copy.appendChild(
      makeElement(
        "span",
        "",
        `${attachment.file.type || "unknown type"} · ${formatFileSize(attachment.file.size)}`,
      ),
    );
    chip.appendChild(copy);
    const remove = makeElement("button", "attachment-remove", "×");
    remove.type = "button";
    remove.setAttribute("aria-label", `Remove ${label.toLowerCase()}`);
    remove.addEventListener("click", () => clearAttachment(kind));
    chip.appendChild(remove);
    bar.appendChild(chip);
  });
  bar.hidden = !chatAttachments.image && !chatAttachments.voice;
}

function syncComposerForVoice() {
  const messageInput = byId("message");
  const hint = byId("composer-hint");
  const hasVoice = Boolean(chatAttachments.voice);
  if (messageInput) {
    messageInput.disabled = false;
    messageInput.placeholder = "Message the support agent...";
  }
  if (hint) {
    hint.textContent = hasVoice
      ? "Voice note will be transcribed and combined with any typed text · Enter sends"
      : "Enter to send · Shift + Enter for a new line";
  }
}

function clearAttachment(kind) {
  const attachment = chatAttachments[kind];
  if (attachment && attachment.previewUrl) {
    URL.revokeObjectURL(attachment.previewUrl);
  }
  chatAttachments[kind] = null;
  const input = byId(kind === "image" ? "image-input" : "voice-input");
  if (input) input.value = "";
  syncComposerForVoice();
  renderAttachmentBar();
}

function setAttachment(kind, file) {
  if (!file) return;
  const form = byId("chat-form");
  const limit = Number(
    kind === "image"
      ? (form && form.dataset.visionMaxBytes) || 2000000
      : (form && form.dataset.voiceMaxBytes) || 2000000,
  );
  const maxAttachments = Number(
    (form && form.dataset.mediaMaxAttachments) || 2,
  );
  const maxTotalBytes = Number(
    (form && form.dataset.mediaMaxTotalBytes) || 4000000,
  );
  if (file.size <= 0) {
    showToast("The selected file is empty.", "error");
    return;
  }
  if (file.size > limit) {
    showToast(`File is larger than the ${formatFileSize(limit)} limit.`, "error");
    return;
  }
  const replacing = Boolean(chatAttachments[kind]);
  const currentCount = Object.values(chatAttachments).filter(Boolean).length;
  if (!replacing && currentCount >= maxAttachments) {
    showToast(`Attach at most ${maxAttachments} files per message.`, "error");
    return;
  }
  const otherBytes = Object.entries(chatAttachments).reduce(
    (total, [key, attachment]) =>
      key === kind || !attachment ? total : total + attachment.file.size,
    0,
  );
  if (otherBytes + file.size > maxTotalBytes) {
    showToast(
      `Combined attachments must be within ${formatFileSize(maxTotalBytes)}.`,
      "error",
    );
    return;
  }
  clearAttachment(kind);
  const previewUrl = kind === "image" ? URL.createObjectURL(file) : null;
  chatAttachments[kind] = { file, previewUrl };
  syncComposerForVoice();
  renderAttachmentBar();
}

function mediaTypeForUpload(kind, file) {
  if (file.type) return file.type;
  const name = String(file.name || "").toLowerCase();
  if (kind === "image") {
    if (name.endsWith(".png")) return "image/png";
    if (name.endsWith(".webp")) return "image/webp";
    return "image/jpeg";
  }
  if (name.endsWith(".mp3")) return "audio/mpeg";
  if (name.endsWith(".ogg")) return "audio/ogg";
  if (name.endsWith(".webm")) return "audio/webm";
  return "audio/wav";
}

async function uploadMedia(kind, file, tenant, phone) {
  const endpoint = kind === "image" ? "/api/v1/media/images" : "/api/v1/media/audio";
  const response = await fetch(endpoint, {
    method: "POST",
    headers: {
      "Content-Type": mediaTypeForUpload(kind, file),
      "X-Tenant-Code": tenant,
      "X-Customer-Phone": phone,
    },
    body: file,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(errorText(body, "Media upload failed."));
  }
  const reference = String(body.reference || "");
  if (!reference) throw new Error("The upload did not return a reference.");
  return reference;
}

async function toggleVoiceRecording(button) {
  if (mediaRecorder && mediaRecorder.state === "recording") {
    mediaRecorder.stop();
    return;
  }
  if (
    !navigator.mediaDevices ||
    !navigator.mediaDevices.getUserMedia ||
    typeof window.MediaRecorder === "undefined"
  ) {
    showToast("Voice recording is not supported here. Use Upload voice instead.", "error");
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (_error) {
    showToast("Microphone permission is needed to record a voice note.", "error");
    return;
  }
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus",
    "audio/ogg",
  ];
  let mimeType = "";
  candidates.forEach((candidate) => {
    if (
      !mimeType &&
      typeof window.MediaRecorder.isTypeSupported === "function" &&
      window.MediaRecorder.isTypeSupported(candidate)
    ) {
      mimeType = candidate;
    }
  });
  recordingChunks = [];
  mediaRecorder = mimeType
    ? new window.MediaRecorder(stream, { mimeType })
    : new window.MediaRecorder(stream);
  mediaRecorder.addEventListener("dataavailable", (event) => {
    if (event.data && event.data.size > 0) recordingChunks.push(event.data);
  });
  mediaRecorder.addEventListener("stop", () => {
    stream.getTracks().forEach((track) => track.stop());
    const recordedType =
      (mediaRecorder && mediaRecorder.mimeType
        ? mediaRecorder.mimeType.split(";")[0]
        : "audio/webm") || "audio/webm";
    const blob = new Blob(recordingChunks, { type: recordedType });
    const extension = recordedType === "audio/ogg" ? "ogg" : "webm";
    const file = new File([blob], `voice-note-${Date.now()}.${extension}`, {
      type: recordedType,
    });
    if (button) {
      button.classList.remove("is-recording");
      button.setAttribute("aria-pressed", "false");
      const label = button.querySelector("span");
      if (label) label.textContent = "Record voice";
    }
    mediaRecorder = null;
    recordingChunks = [];
    if (file.size > 0) {
      setAttachment("voice", file);
    } else {
      showToast("No audio was recorded. Try again.", "error");
    }
  });
  mediaRecorder.start();
  if (button) {
    button.classList.add("is-recording");
    button.setAttribute("aria-pressed", "true");
    const label = button.querySelector("span");
    if (label) label.textContent = "Stop recording";
  }
}

function setupAttachments() {
  const imageInput = byId("image-input");
  const imageButton = byId("image-button");
  const voiceInput = byId("voice-input");
  const voiceButton = byId("voice-button");
  const recordButton = byId("record-button");
  if (!imageInput || !voiceInput) return;
  if (imageButton) {
    imageButton.addEventListener("click", () => imageInput.click());
  }
  if (voiceButton) {
    voiceButton.addEventListener("click", () => voiceInput.click());
  }
  if (recordButton) {
    recordButton.addEventListener("click", () => toggleVoiceRecording(recordButton));
  }
  imageInput.addEventListener("change", () => {
    const file = imageInput.files && imageInput.files[0];
    if (file) setAttachment("image", file);
    imageInput.value = "";
  });
  voiceInput.addEventListener("change", () => {
    const file = voiceInput.files && voiceInput.files[0];
    if (file) setAttachment("voice", file);
    voiceInput.value = "";
  });
  syncComposerForVoice();
  renderAttachmentBar();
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
  const resetButton = byId("reset-chat");
  const welcomeNode = byId("chat-empty");
  if (welcomeNode) initialWelcome = welcomeNode.cloneNode(true);
  if (result && result.childNodes.length) {
    initialResult = Array.from(result.childNodes).map((node) => node.cloneNode(true));
  }

  updateChatContext();
  if (tenantSelect) tenantSelect.addEventListener("change", updateChatContext);
  if (phoneInput) phoneInput.addEventListener("input", updateChatContext);

  if (resetButton) {
    resetButton.addEventListener("click", () => resetConversation(stream, result));
  }

  if (stream) {
    stream.addEventListener("click", (event) => {
      const button = event.target.closest(".chip-button");
      if (!button) return;
      clearAttachment("image");
      clearAttachment("voice");
      if (button.dataset.tenant) tenantSelect.value = button.dataset.tenant;
      if (button.dataset.phone) phoneInput.value = button.dataset.phone;
      if (button.dataset.message) messageInput.value = button.dataset.message;
      updateChatContext();
      chatForm.requestSubmit();
    });
  }

  chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const tenant = tenantSelect.value;
    const phone = phoneInput.value.trim();
    const message = messageInput.value.trim();
    const hasVoice = Boolean(chatAttachments.voice);
    const hasImage = Boolean(chatAttachments.image);
    if (!message && !hasVoice && !hasImage) {
      showToast("Write a message or attach a photo or voice note.", "error");
      return;
    }

    const attachmentParts = [];
    if (hasImage) attachmentParts.push(`Photo: ${chatAttachments.image.file.name || "image"}`);
    if (hasVoice) attachmentParts.push(`Voice note: ${chatAttachments.voice.file.name || "audio"}`);
    const userText = message || (hasVoice ? "Voice message" : "Photo attached");
    appendChatBubble(
      stream,
      "user",
      userText,
      attachmentParts.join(" · "),
    );
    const typingBubble = appendTypingBubble(stream);
    const badge = byId("result-status-badge");
    if (badge) {
      badge.textContent = "Thinking";
      badge.className = "badge badge--brand";
    }
    setButtonBusy(submitButton, true, "Sending...");
    try {
      const eventId = `demo-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
      const payload = {
        event_id: eventId,
        tenant,
        from: phone,
        sent_at: new Date().toISOString(),
      };
      if (message) {
        payload.text = message;
      }
      if (hasVoice) {
        payload.voice_ref = await uploadMedia(
          "voice",
          chatAttachments.voice.file,
          tenant,
          phone,
        );
      }
      if (hasImage) {
        payload.image_ref = await uploadMedia(
          "image",
          chatAttachments.image.file,
          tenant,
          phone,
        );
      }
      const sequence = nextSequence(tenant, phone);
      payload.seq = sequence;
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
        if (badge) {
          badge.textContent = "Rejected";
          badge.className = "badge badge--danger";
        }
        return;
      }
      commitSequence(tenant, phone, sequence);
      appendChatBubble(stream, "assistant", String(body.reply || ""));
      renderChatResult(result, body, { image: hasImage, voice: hasVoice });
      messageInput.value = "";
      if (hasImage) clearAttachment("image");
      if (hasVoice) clearAttachment("voice");
      syncComposerForVoice();
    } catch (_error) {
      typingBubble.remove();
      const failure =
        _error && _error.name === "Error" && _error.message
          ? String(_error.message)
          : "The service could not be reached. Try again.";
      appendChatBubble(stream, "error", failure);
      result.replaceChildren();
      result.appendChild(makeElement("div", "chat-bubble chat-bubble--error", failure));
      if (badge) {
        badge.textContent = "Offline";
        badge.className = "badge badge--danger";
      }
    } finally {
      setButtonBusy(submitButton, false);
    }
  });

  messageInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      chatForm.requestSubmit();
    }
  });
}

function setupPolicyForm() {
  const form = byId("policy-form");
  if (!form) return;
  const status = byId("policy-status");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"]');
    const tenant = byId("policy-tenant").value;
    const content = byId("policy-content").value;
    const effectiveFrom = byId("policy-effective").value;
    if (status) {
      status.textContent = "";
      status.className = "status-message";
    }
    setButtonBusy(button, true, "Publishing...");
    try {
      const response = await fetch(`/api/v1/policies/${encodeURIComponent(tenant)}/versions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content, effective_from: effectiveFrom }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        const message = errorText(body, "Publish failed.");
        if (status) {
          status.textContent = message;
          status.className = "status-message status-message--error";
        }
        return;
      }
      if (status) {
        status.textContent = `Published ${body.tenant_code} v${body.version}, effective ${body.effective_from}. Reloading...`;
        status.className = "status-message status-message--success";
      }
      showToast(`Policy v${body.version} published for ${body.tenant_code}.`, "success");
      window.setTimeout(() => window.location.reload(), 800);
    } catch (_error) {
      if (status) {
        status.textContent = "The service could not be reached. Try again.";
        status.className = "status-message status-message--error";
      }
    } finally {
      setButtonBusy(button, false);
    }
  });
}

function renderCustomerLookup(result, data) {
  result.replaceChildren();
  const total = data.total || {};
  const summary = makeElement("div", "customer-summary");
  const items = [
    ["Customer", data.phone_e164 || ""],
    ["Messages", String(total.messages ?? 0)],
    ["Error rate", `${((Number(total.error_rate) || 0) * 100).toFixed(2)}%`],
    ["Spend", `$${Number(total.cost_usd ?? 0).toFixed(6)}`],
    ["Pending approvals", String(total.pending_approvals?.count ?? 0)],
  ];
  items.forEach(([label, value]) => {
    const cell = makeElement("div");
    cell.appendChild(makeElement("span", "", label));
    cell.appendChild(makeElement("strong", "", value));
    summary.appendChild(cell);
  });
  result.appendChild(summary);

  const brands = data.brands || {};
  const brandRow = makeElement("div", "badge-row");
  Object.entries(brands).forEach(([brand, metrics]) => {
    brandRow.appendChild(
      makeElement("span", "badge badge--brand", `${brand}: ${metrics.messages} messages`),
    );
  });
  if (Object.keys(brands).length) result.appendChild(brandRow);

  const refunds = Array.isArray(data.refunds) ? data.refunds : [];
  if (refunds.length) {
    const wrap = makeElement("div", "table-wrap");
    const table = makeElement("table", "data-table");
    const thead = makeElement("thead");
    const headRow = makeElement("tr");
    ["Brand", "Order", "Type", "Amount", "Status", "Created"].forEach((label) => {
      headRow.appendChild(makeElement("th", "", label));
    });
    thead.appendChild(headRow);
    table.appendChild(thead);
    const tbody = makeElement("tbody");
    refunds.forEach((refund) => {
      const row = makeElement("tr");
      [
        refund.tenant_code,
        refund.order_id,
        refund.type,
        `৳${refund.amount_bdt}`,
        refund.status,
        refund.created_at,
      ].forEach((value) => row.appendChild(makeElement("td", "", String(value ?? ""))));
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    result.appendChild(wrap);
  } else {
    result.appendChild(makeElement("p", "muted small", "No refund requests for this customer."));
  }
}

function setupCustomerLookup() {
  const form = byId("customer-lookup-form");
  if (!form) return;
  const status = byId("customer-lookup-status");
  const result = byId("customer-result");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"]');
    const phone = byId("customer-phone").value.trim();
    const windowName = form.dataset.window || "24h";
    if (status) {
      status.textContent = "Loading customer analytics...";
      status.className = "status-message";
    }
    setButtonBusy(button, true, "Loading...");
    try {
      const response = await fetch(
        `/api/v1/analytics/customer/${encodeURIComponent(phone)}?window=${encodeURIComponent(windowName)}`,
      );
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        if (status) {
          status.textContent = errorText(body, "Lookup failed.");
          status.className = "status-message status-message--error";
        }
        result.replaceChildren();
        return;
      }
      if (status) {
        status.textContent = `Showing ${windowName} activity for ${body.phone_e164}.`;
        status.className = "status-message status-message--success";
      }
      renderCustomerLookup(result, body);
    } catch (_error) {
      if (status) {
        status.textContent = "The service could not be reached. Try again.";
        status.className = "status-message status-message--error";
      }
    } finally {
      setButtonBusy(button, false);
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setupTheme();
  setupNavigation();
  setupLogout();
  setupAges();
  setupApprovals();
  setupAttachments();
  setupChat();
  setupPolicyForm();
  setupCustomerLookup();
  const accessForm = byId("access-form");
  if (accessForm) accessForm.addEventListener("submit", submitAccessGate);
  const loginForm = byId("login-form");
  if (loginForm) loginForm.addEventListener("submit", submitLogin);
});
