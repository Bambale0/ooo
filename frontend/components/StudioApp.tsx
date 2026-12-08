"use client";

import { useEffect, useState } from "react";
import DashboardPage from "./DashboardPage";
import SmoothScroll from "./SmoothScroll";
import CustomCursor from "./CustomCursor";

const ROOT = "/cabinet-ui/";

export default function StudioApp({ onSettled }: { onSettled: () => void }) {
  const [route, setRoute] = useState(() => location.pathname + location.search);
  useEffect(() => {
    function sync() { setRoute(location.pathname + location.search); }
    function click(event: MouseEvent) {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey ||
          event.shiftKey || event.altKey || !(event.target instanceof Element)) return;
      const link = event.target.closest("a[href]") as HTMLAnchorElement | null;
      if (!link || link.hasAttribute("download") || (link.target && link.target !== "_self")) return;
      const url = new URL(link.href, location.href);
      if (url.origin !== location.origin || url.pathname !== ROOT || url.hash) return;
      event.preventDefault();
      if (url.href === location.href) return;
      history.pushState(null, "", url);
      sync();
      window.scrollTo(0, 0);
    }
    document.addEventListener("click", click);
    window.addEventListener("popstate", sync);
    return () => {
      document.removeEventListener("click", click);
      window.removeEventListener("popstate", sync);
    };
  }, []);

  return <SmoothScroll>
    <DashboardPage key={route} onSettled={onSettled} />
    <CustomCursor />
  </SmoothScroll>;
}
