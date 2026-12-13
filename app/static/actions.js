function writeHeaders(json) {
  const token = document.querySelector('meta[name="csrf-token"]').content;
  return {
    ...(json ? { "Content-Type": "application/json" } : {}),
    ...(token ? { "X-CSRF-Token": token } : {}),
  };
}

const actionStatus = document.querySelector("#action-status");
try {
  actionStatus.textContent = sessionStorage.getItem("jobpilot-notice") || "";
  sessionStorage.removeItem("jobpilot-notice");
} catch {
  // The forms also work when browser storage is disabled.
}

async function writeAction(url, method, payload, json = true) {
  const response = await fetch(url, {
    method, headers: writeHeaders(json), body: json ? JSON.stringify(payload) : payload,
  });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : "Check the fields and try again.");
  }
  return result;
}

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!form.matches("[data-json-action], [data-upload-action]")) return;
  event.preventDefault();
  if (form.dataset.busy) return;
  form.dataset.busy = "true";
  const json = form.matches("[data-json-action]");
  const data = new FormData(form, event.submitter);
  const payload = json ? Object.fromEntries(data) : data;
  if (json) {
    for (const key of (form.dataset.jsonFields || "").split(" ").filter(Boolean)) {
      if (key in payload) payload[key] = JSON.parse(payload[key]);
    }
    if (payload.action !== "edit") delete payload.edited_text;
  }
  const buttons = Array.from(form.querySelectorAll("button:not(:disabled)"));
  buttons.forEach((button) => { button.disabled = true; });
  actionStatus.textContent = "Saving preview…";
  try {
    const result = await writeAction(form.getAttribute("action"), form.dataset.method || "POST", payload, json);
    if (!json) {
      form.reset();
      actionStatus.textContent = "Resume validated. Nothing was saved to the shared preview.";
    } else {
      const tips = result.formatting_tips || [];
      const message = [form.dataset.success || "Preview updated.", ...tips].join(" ");
      try { sessionStorage.setItem("jobpilot-notice", message); } catch {}
      if (form.dataset.next) location.assign(form.dataset.next);
      else location.reload();
    }
  } catch (error) {
    actionStatus.textContent = error.message || "Could not save. Try again.";
    actionStatus.scrollIntoView({ block: "nearest" });
  } finally {
    delete form.dataset.busy;
    buttons.forEach((button) => { button.disabled = false; });
  }
});

document.addEventListener("change", async (event) => {
  const input = event.target;
  if (!input.matches("[data-task-action]")) return;
  const done = input.checked;
  input.disabled = true;
  try {
    await writeAction(input.dataset.taskAction, "PATCH", { done });
    actionStatus.textContent = done ? "Task completed in the preview." : "Task reopened in the preview.";
  } catch (error) {
    input.checked = !done;
    actionStatus.textContent = error.message || "Could not update the task.";
  } finally {
    input.disabled = false;
  }
});
