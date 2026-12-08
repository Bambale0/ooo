"use client";

import { useEffect, useState } from "react";
import DashboardPage from "./DashboardPage";

const ROOT = "/cabinet-ui/";
const TELEGRAM = "/cabinet-ui/telegram/";

export default function StudioApp({ onSettled }: { onSettled: () => void }) {
  const [route, setRoute] = useState(() => location.pathname + location.search);
  useEffect(() => {
    function sync() { setRoute(location.pathname + location.search); }
    function move(url: URL) {
      url.pathname = TELEGRAM;
      if (url.href === location.href) return;
      history.pushState(null, "", url);
      sync();
      window.scrollTo(0, 0);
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
    return () => {
      document.removeEventListener("click", click);
      document.removeEventListener("submit", submit);
      window.removeEventListener("popstate", sync);
    };
  }, []);

  return <DashboardPage key={route} onSettled={onSettled} />;
}
