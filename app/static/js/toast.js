(function () {
  document.querySelectorAll("[data-toast-close]").forEach((button) => {
    button.addEventListener("click", () => button.closest(".toast")?.remove());
  });
  document.querySelectorAll(".toast-success").forEach((toast) => {
    setTimeout(() => toast.remove(), 5000);
  });
})();
