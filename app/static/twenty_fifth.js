// THE 25TH HOUR: approve delegation, animate cards into the AI lane, then show real state.
(() => {
  const root = document.querySelector("#mission-control");
  if (!root) return;
  const status = document.querySelector("#action-status");
  const post = (url, body) => writeAction(url, "POST", body || {});
  root.addEventListener("click", async (event) => {
    const approve = event.target.closest("[data-25th-approve]");
    const twist = event.target.closest("[data-25th-twist]");
    if (!approve && !twist) return;
    try {
      if (approve) {
        approve.disabled = true;
        approve.textContent = "PLANNER IS WRITING TO VERCEL BOARD…";
        root.querySelectorAll(".h25-block.lane-agent, .h25-block.lane-hybrid").forEach((block, i) => {
          setTimeout(() => block.classList.add("fly"), 120 * i);
        });
        await post("/api/25th/approve");
      } else {
        await post("/api/25th/plot-twist", { on: twist.dataset["25thTwist"] === "true" });
      }
      location.reload();
    } catch (error) {
      root.querySelectorAll(".fly").forEach((b) => b.classList.remove("fly"));
      if (approve) { approve.disabled = false; approve.textContent = "UNLOCK THE 25TH HOUR"; }
      status.textContent = error.message;
    }
  });
})();
