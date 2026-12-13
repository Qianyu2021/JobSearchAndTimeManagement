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
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
    if (!response.ok) throw new Error("Chat failed");
    const { reply } = await response.json();
    appendMessage("You", message);
    appendMessage("Agent", reply);
    if (input.value.trim() === message) input.value = "";
    status.textContent = "";
  } catch {
    status.textContent = "Could not send. Try again.";
  } finally {
    send.disabled = false;
  }
});
