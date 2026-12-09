"use client";

import { useEffect, useState } from "react";
import DashboardPage from "./DashboardPage";
import { telegramCabinetUrl } from "./studioNavigation";

const ROOT = "/cabinet-ui/";
const TELEGRAM = "/cabinet-ui/telegram/";

export default function StudioApp({ onSettled }: { onSettled: () => void }) {
  const [route, setRoute] = useState(() => location.pathname + location.search);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    function sync() { setRoute(location.pathname + location.search); }
    function move(url: URL, replace = false) {
      const target = telegramCabinetUrl(url);
      if (!target) return;
      if (target.href === location.href) {
        if (replace) setRefresh(v => v + 1);
        return;
      }
      if (replace) history.replaceState(null, "", target);
      else history.pushState(null, "", target);
      sync();
      window.scrollTo(0, 0);
    }
    function navigate(event: Event) {
      const detail = (event as CustomEvent<{href?: string; replace?: boolean}>).detail;
      if (!detail || typeof detail.href !== "string") return;
      move(new URL(detail.href, location.href), detail.replace === true);
    }
    function click(event: MouseEvent) {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey ||
          event.shiftKey || event.altKey || !(event.target instanceof Element)) return;
      const link = event.target.closest("a[href]") as HTMLAnchorElement | null;
      if (!link || link.hasAttribute("download") || link.hasAttribute("data-document-navigation") ||
          (link.target && link.target !== "_self")) return;
      const url = new URL(link.href, location.href);
      if (url.origin !== location.origin || ![ROOT, TELEGRAM].includes(url.pathname) || url.hash) return;
      event.preventDefault();
      move(url);
    }
    function submit(event: SubmitEvent) {
      const form = event.target;
      if (event.defaultPrevented || !(form instanceof HTMLFormElement) ||
          form.method.toLowerCase() !== "get" || (form.target && form.target !== "_self")) return;
      const url = new URL(form.action, location.href);
      if (url.origin !== location.origin || ![ROOT, TELEGRAM].includes(url.pathname)) return;
      const params = new URLSearchParams();
      for (const [key, value] of new FormData(form, event.submitter)) {
        if (typeof value === "string") params.append(key, value);
      }
      url.search = params.toString();
      event.preventDefault();
      move(url);
    }
    document.addEventListener("click", click);
    document.addEventListener("submit", submit);
    window.addEventListener("popstate", sync);
    window.addEventListener("studio:navigate", navigate);
    return () => {
      document.removeEventListener("click", click);
      document.removeEventListener("submit", submit);
      window.removeEventListener("popstate", sync);
      window.removeEventListener("studio:navigate", navigate);
    };
  }, []);

  return <DashboardPage key={route + ":" + refresh} onSettled={onSettled} />;
}
