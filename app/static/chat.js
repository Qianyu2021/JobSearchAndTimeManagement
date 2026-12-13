const form = document.querySelector("#chat-form");
const input = form.querySelector("textarea");
const send = form.querySelector("button");
const log = document.querySelector("#messages");
const status = document.querySelector("#chat-status");

function appendMessage(role, text) {
  const item = document.createElement("li");
  const speaker = document.createElement("strong");
  const body = document.createElement("p");
  item.className = role === "You" ? "message from-user" : "message from-agent";
  speaker.textContent = role;
  body.textContent = text;
  item.append(speaker, body);
  log.append(item);
  return item;
}

function appendMatches(item, matches) {
  const list = document.createElement("ul");
  for (const job of matches) {
    const row = document.createElement("li");
    const title = `${job.title} @ ${job.company}`;
    try {
      const url = new URL(job.url);
      if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) throw new Error();
      const link = document.createElement("a");
      link.href = url.href;
      link.textContent = title;
      row.append(link);
    } catch {
      row.append(title);
    }
    row.append(` · ${job.years_required || "Not stated"} · ${job.score}/100`);
    const reason = document.createElement("p");
    reason.textContent = job.why_picked || "";
    row.append(reason);
    list.append(row);
  }
  item.append(list);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (send.disabled) return;
  const message = input.value.trim();
  if (!message) {
    status.textContent = "Enter a message first.";
    return;
  }
  send.disabled = true;
  status.textContent = "Sending…";
  try {
    const response = await fetch(form.dataset.endpoint, {
      method: "POST",
      headers: writeHeaders(true),
      body: JSON.stringify({ message }),
    });
    if (!response.ok) throw new Error("Chat failed");
    const result = await response.json();
    if (["onboarding", "settings", "feedback"].includes(result.intent)) {
      location.reload();
      return;
    }
    appendMessage("You", message);
    const item = appendMessage("Agent", result.message?.content ?? result.reply);
    if (result.search?.top_matches?.length) appendMatches(item, result.search.top_matches);
    if (input.value.trim() === message) input.value = "";
    status.textContent = "";
  } catch {
    status.textContent = "Could not send. Try again.";
  } finally {
    send.disabled = false;
  }
});
