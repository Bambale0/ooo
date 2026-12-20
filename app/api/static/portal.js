"use strict";
// Progressive enhancement only. Payments/keys always submit to authenticated BFF.
(() => {
  const english = document.documentElement.lang === "en";
  const popup = document.querySelector("[data-dashboard-broadcast]");
  if (popup instanceof HTMLDialogElement) {
    popup.addEventListener("cancel", (event) => {
      event.preventDefault();
      popup.querySelector("form")?.requestSubmit();
    });
    popup.showModal();
  }
  const sidebar = document.getElementById("portal-sidebar");
  const toggle = document.getElementById("menu-toggle");
  const backdrop = document.getElementById("menu-backdrop");
  const setMenu = (open) => {
    if (!sidebar || !toggle || !backdrop) return;
    sidebar.classList.toggle("open", open);
    backdrop.classList.toggle("open", open);
    backdrop.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
  };
  toggle?.addEventListener("click", () => setMenu(!sidebar?.classList.contains("open")));
  backdrop?.addEventListener("click", () => setMenu(false));
  window.addEventListener("keydown", (event) => {
    if (event.key === "Escape") setMenu(false);
  });
  sidebar?.querySelectorAll("nav a").forEach((link) => {
    link.addEventListener("click", () => setMenu(false));
  });
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm || "Подтвердить действие?")) {
        event.preventDefault();
      }
    });
  });
  document.querySelectorAll("form[action='/cabinet/action']").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (event.defaultPrevented) return;
      const button = form.querySelector("button[type=submit]");
      if (button) {
        button.disabled = true;
        button.textContent = english ? "Processing…" : "Обрабатывается…";
      }
    });
  });
  document.querySelectorAll("[data-copy-target]").forEach((button) => {
    button.addEventListener("click", async () => {
      const text = document.getElementById(button.dataset.copyTarget || "")?.textContent;
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        button.textContent = english ? "Copied ✓" : "Скопировано ✓";
      } catch (_) {
        button.textContent = english ? "Select and copy manually" : "Выделите и скопируйте вручную";
      }
    });
  });
})();
