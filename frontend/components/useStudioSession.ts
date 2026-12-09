"use client";

import { useCallback, useEffect, useState } from "react";

const API = "/cabinet-ui/telegram/session";
export const STUDIO_SIGN_IN = "/cabinet-ui/telegram/login/";
const SDK = "https://telegram.org/js/telegram-web-app.js";
type TelegramWebApp = { initData?: string; ready?: () => void; expand?: () => void };
type Status = "checking" | "ready" | "failed";
let sdkPromise: Promise<TelegramWebApp | undefined> | undefined;

function currentApp() {
  return (window as Window & { Telegram?: { WebApp?: TelegramWebApp } }).Telegram?.WebApp;
}

function telegramApp() {
  const available = currentApp();
  if (available) return Promise.resolve(available);
  if (!sdkPromise) {
    sdkPromise = new Promise((resolve) => {
      const script = document.createElement("script");
      script.async = true;
      script.src = SDK;
      const timer = window.setTimeout(() => finish(), 4200);
      function finish(app?: TelegramWebApp) {
        window.clearTimeout(timer);
        script.onload = script.onerror = null;
        if (!app) { script.remove(); sdkPromise = undefined; }
        resolve(app);
      }
      script.onload = () => finish(currentApp());
      script.onerror = () => finish();
      document.head.appendChild(script);
    });
  }
  return sdkPromise;
}

export function useStudioSession() {
  const [status, setStatus] = useState<Status>("checking");
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((previous) => previous + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 9500);
    let active = true;
    setStatus("checking");
    const webApp = telegramApp().then(app => {
      // The Telegram client may be minimized until its application signals readiness.
      app?.ready?.();
      if (app?.initData) app.expand?.();
      return app;
    }).catch(() => undefined);
    async function signIn() {
      const options = { credentials: "same-origin", cache: "no-store", signal: controller.signal } as const;
      const res = await fetch(API, options);
      if (!res.ok) throw new Error("session_unavailable");
      const state = await res.json() as { authenticated?: boolean; csrf?: string };
      if (state.authenticated === true) return;
      const app = await webApp;
      if (!state.csrf || !app?.initData) throw new Error("telegram_launch_unavailable");
      const response = await fetch(API, {
        ...options,
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ init_data: app.initData, csrf: state.csrf }),
      });
      if (!response.ok || (await response.json()).authenticated !== true) throw new Error("telegram_login_failed");
    }
    void signIn().then(
      () => { if (active) setStatus("ready"); },
      () => { if (active) setStatus("failed"); },
    ).finally(() => window.clearTimeout(timeout));
    return () => { active = false; window.clearTimeout(timeout); controller.abort(); };
  }, [attempt]);

  return { status, retry };
}

