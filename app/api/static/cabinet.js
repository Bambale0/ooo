"use strict";
window.NeironychTelegramAuth = async function (user) {
  const error = document.getElementById("login-error");
  if (error) {
    error.hidden = true;
    error.textContent = "";
  }
  try {
    const csrf = document.querySelector('meta[name="tg-login-csrf"]')?.content;
    if (!csrf) throw new Error("missing_login_challenge");
    const response = await fetch("/cabinet/telegram", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...user, csrf })
    });
    if (!response.ok) throw new Error("login_rejected");
    if (location.pathname === "/cabinet-ui/telegram/login/" && document.querySelector('meta[name="tg-studio-login"]')) {
      window.location.replace("/cabinet-ui/telegram/" + location.search);
      return;
    }
    const params = new URLSearchParams(location.search);
    if (location.pathname === "/cabinet/onboarding") {
      const language = params.get("lang") === "en" ? "en" : "ru";
      const fragment = /^#onb_[A-Za-z0-9_-]{32}$/.test(location.hash) ? location.hash : "";
      const destination = "/cabinet/onboarding?lang=" + language + fragment;
      if (destination === location.pathname + location.search + location.hash) window.location.reload();
      else window.location.replace(destination);
      return;
    }
    const model = params.get("model");
    const target = params.get("section") === "playground" && model && /^[a-zA-Z0-9._-]{1,80}$/.test(model)
      ? "/cabinet?" + new URLSearchParams({section: "playground", model})
      : "/cabinet";
    window.location.assign(target);
  } catch (_error) {
    if (error) {
      error.textContent = "Не удалось войти. Убедитесь, что аккаунт партнёра активен, и повторите попытку.";
      error.hidden = false;
    }
  }
};

(function () {
  const panel = document.getElementById("onboarding-link-status");
  if (location.pathname !== "/cabinet/onboarding" || !panel) return;
  const match = /^#onb_([A-Za-z0-9_-]{32})$/.exec(location.hash);
  if (!match) return;
  // Fragments never travel in HTTP requests or referrers. Remove before the POST.
  window.history.replaceState(null, "", location.pathname + location.search);
  void (async () => {
    try {
      const response = await fetch("/cabinet/onboarding/resume-link", {
        method: "POST",
        credentials: "same-origin",
        body: new URLSearchParams({csrf: panel.dataset.csrf || "", token: match[1]}),
      });
      if (!response.ok) throw new Error("navigation_unavailable");
      const data = await response.json();
      if (data.path !== "/cabinet/onboarding?lang=en" && data.path !== "/cabinet/onboarding?lang=ru") {
        throw new Error("navigation_unavailable");
      }
      window.location.replace(data.path);
    } catch (_error) {
      panel.textContent = panel.dataset.error || "";
    }
  })();
})();
