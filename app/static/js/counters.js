(function () {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.querySelectorAll("[data-count]").forEach((element) => {
    const end = Number(element.dataset.count) || 0;
    if (reduced) {
      element.textContent = String(end);
      return;
    }
    const duration = 600;
    const started = performance.now();
    function tick(now) {
      const progress = Math.min((now - started) / duration, 1);
      element.textContent = String(Math.round(end * (1 - Math.pow(1 - progress, 3))));
      if (progress < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });

  document.querySelectorAll("[data-countdown]").forEach((element) => {
    const target = new Date(element.dataset.countdown).getTime();
    const fields = {
      days: element.querySelector("[data-days]"),
      hours: element.querySelector("[data-hours]"),
      minutes: element.querySelector("[data-minutes]")
    };
    const update = () => {
      const remaining = Math.max(target - Date.now(), 0);
      const days = Math.floor(remaining / 86400000);
      const hours = Math.floor((remaining % 86400000) / 3600000);
      const minutes = Math.floor((remaining % 3600000) / 60000);
      if (fields.days) fields.days.textContent = String(days);
      if (fields.hours) fields.hours.textContent = String(hours).padStart(2, "0");
      if (fields.minutes) fields.minutes.textContent = String(minutes).padStart(2, "0");
      if (remaining === 0) clearInterval(timer);
    };
    update();
    const timer = setInterval(update, 30000);
  });
})();
