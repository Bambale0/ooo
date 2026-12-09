"use client";

// Only the Telegram shell uses client-side navigation. The browser cabinet
// keeps its original document-navigation behavior.
const ROOT = "/cabinet-ui/";
const TELEGRAM = "/cabinet-ui/telegram/";

export function telegramCabinetUrl(url: URL) {
  const target = new URL(url.href);
  if (target.origin !== window.location.origin || ![ROOT, TELEGRAM].includes(target.pathname)) return null;
  if (target.pathname === ROOT && !target.searchParams.has("section") && !target.searchParams.has("model")) {
    target.searchParams.set("section", "integration");
  }
  target.pathname = TELEGRAM;
  return target;
}

export function navigateCabinet(href: string, replace = false) {
  const target = new URL(href, window.location.href);
  if (window.location.pathname === TELEGRAM) {
    const studio = telegramCabinetUrl(target);
    if (studio) {
      // The shell handles same-route refreshes (e.g. after creating a key).
      window.dispatchEvent(new CustomEvent("studio:navigate", { detail: { href: studio.href, replace } }));
      return;
    }
  }
  if (replace) window.location.replace(href);
  else window.location.assign(href);
}
