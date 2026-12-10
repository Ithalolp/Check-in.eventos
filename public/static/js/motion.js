(function () {
  const header = document.querySelector("[data-site-header]");
  const toggle = document.querySelector(".nav-toggle");
  const nav = document.getElementById("main-nav");
  if (header && toggle && nav) {
    const close = () => {
      header.classList.remove("nav-open");
      toggle.setAttribute("aria-expanded", "false");
      toggle.setAttribute("aria-label", "Abrir menu");
    };
    toggle.addEventListener("click", () => {
      const open = toggle.getAttribute("aria-expanded") !== "true";
      header.classList.toggle("nav-open", open);
      toggle.setAttribute("aria-expanded", String(open));
      toggle.setAttribute("aria-label", open ? "Fechar menu" : "Abrir menu");
    });
    nav.addEventListener("click", (event) => {
      if (event.target.closest("a, button")) close();
    });
  }

  document.querySelectorAll("form").forEach((form) => {
    form.querySelectorAll("input, textarea").forEach((field) => {
      field.addEventListener("blur", () => {
        const wrapper = field.closest(".field") || field.closest("label");
        if (!wrapper) return;
        let error = wrapper.querySelector(".field-error");
        if (!field.checkValidity()) {
          if (!error) {
            error = document.createElement("span");
            error.className = "field-error";
            wrapper.appendChild(error);
          }
          error.textContent = field.validity.typeMismatch ? "Informe um valor válido." : "Preencha este campo corretamente.";
          wrapper.classList.add("has-error");
          field.setAttribute("aria-invalid", "true");
        } else {
          error?.remove();
          wrapper.classList.remove("has-error");
          field.removeAttribute("aria-invalid");
        }
      });
    });
    form.addEventListener("submit", () => {
      const button = form.querySelector('button[type="submit"], button:not([type])');
      if (button && !button.disabled) {
        button.classList.add("is-loading");
        button.disabled = true;
        setTimeout(() => {
          button.classList.remove("is-loading");
          button.disabled = false;
        }, 1500);
      }
    });
  });

  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const elements = document.querySelectorAll("[data-motion]");
  if (!elements.length || !("IntersectionObserver" in window)) {
    elements.forEach((element) => element.classList.add("is-visible"));
    return;
  }
  document.documentElement.classList.add("has-reveal");
  const observer = new IntersectionObserver((entries, current) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      entry.target.classList.add("is-visible");
      current.unobserve(entry.target);
    });
  }, { threshold: 0.08 });
  elements.forEach((element) => {
    element.setAttribute("data-reveal", "");
    observer.observe(element);
  });
})();
