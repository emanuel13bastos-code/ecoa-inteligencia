// Acompanhamento das execuções dos agentes + kanban com arrastar e soltar.
(function () {
  const bar = document.querySelector("[data-runs]");
  if (bar) {
    const url = bar.dataset.runs;
    let wasRunning = bar.dataset.active === "1";
    const tick = async () => {
      try {
        const r = await fetch(url, { headers: { Accept: "application/json" } });
        const runs = await r.json();
        const active = runs.filter((x) => x.status === "na_fila" || x.status === "executando");
        if (active.length) {
          const a = active[0];
          bar.hidden = false;
          bar.querySelector("[data-text]").textContent =
            `${a.pipeline}${a.agent ? " · " + a.agent : ""} — ${a.step}`;
          wasRunning = true;
        } else if (wasRunning) {
          const last = runs[0];
          if (last && last.status === "erro") {
            bar.hidden = false;
            bar.classList.add("error");
            bar.querySelector(".spin").remove();
            bar.querySelector("[data-text]").textContent = `Falhou: ${last.pipeline} — ${last.error}`;
            return;
          }
          location.reload();
          return;
        }
      } catch (e) {}
      setTimeout(tick, 2500);
    };
    tick();
  }

  // Kanban
  let dragged = null;
  document.querySelectorAll(".kcard[draggable]").forEach((c) => {
    c.addEventListener("dragstart", () => { dragged = c; c.style.opacity = ".5"; });
    c.addEventListener("dragend", () => { c.style.opacity = ""; });
  });
  document.querySelectorAll(".col[data-status]").forEach((col) => {
    col.addEventListener("dragover", (e) => { e.preventDefault(); col.classList.add("drag"); });
    col.addEventListener("dragleave", () => col.classList.remove("drag"));
    col.addEventListener("drop", async (e) => {
      e.preventDefault();
      col.classList.remove("drag");
      if (!dragged) return;
      const status = col.dataset.status;
      const r = await fetch(dragged.dataset.url, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
      });
      if (r.ok) {
        col.appendChild(dragged);
        document.querySelectorAll(".col[data-status]").forEach((c) => {
          const n = c.querySelectorAll(".kcard").length;
          const el = c.querySelector("[data-count]"); if (el) el.textContent = n;
        });
      }
    });
  });

  document.querySelectorAll("form[data-confirm]").forEach((f) =>
    f.addEventListener("submit", (e) => { if (!window.confirm(f.dataset.confirm)) e.preventDefault(); })
  );
})();
