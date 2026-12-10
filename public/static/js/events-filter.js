(function () {
  const grid = document.querySelector("[data-event-grid]");
  if (!grid) return;
  const chips = document.querySelectorAll("[data-event-filter]");
  const sort = document.querySelector("[data-event-sort]");
  const count = document.querySelector("[data-event-count]");
  const countLabel = document.querySelector("[data-event-count-label]");

  function apply() {
    const active = document.querySelector("[data-event-filter].is-active")?.dataset.eventFilter || "todos";
    const cards = [...grid.querySelectorAll("[data-event-card]")];
    cards.forEach((card) => {
      const filter = card.dataset.statusFilter;
      let matches = active === "todos";
      if (active === "esta_semana") {
        const date = new Date(card.dataset.date);
        const days = (date.getTime() - Date.now()) / 86400000;
        matches = days >= 0 && days <= 7;
      } else if (active === "com_vagas") {
        matches = Number(card.dataset.vagas) > 0;
      } else if (active === "ultimas_vagas") {
        matches = filter === "ultimas_vagas";
      }
      card.hidden = !matches;
    });
    const visible = cards.filter((card) => !card.hidden);
    if (count) count.textContent = String(visible.length);
    if (countLabel) countLabel.textContent = visible.length === 1 ? "evento encontrado" : "eventos encontrados";
    if (sort?.value) {
      visible.sort((a, b) => {
        if (sort.value === "vagas") return Number(b.dataset.vagas) - Number(a.dataset.vagas);
        return Date.parse(a.dataset.date) - Date.parse(b.dataset.date);
      }).forEach((card) => grid.appendChild(card));
    }
    document.querySelector("[data-event-empty]")?.toggleAttribute("hidden", visible.length > 0);
  }

  chips.forEach((chip) => chip.addEventListener("click", () => {
    chips.forEach((item) => {
      item.classList.remove("is-active");
      item.setAttribute("aria-pressed", "false");
    });
    chip.classList.add("is-active");
    chip.setAttribute("aria-pressed", "true");
    apply();
  }));
  sort?.addEventListener("change", apply);
  apply();
})();
