"use client";

import { useCallback, useEffect, useRef, useState, type ComponentType } from "react";

// Existing first-party, allowlisted artwork. Replace with the owner-approved
// opening video when it is supplied; this is not a new approved asset.
const OPENING_VIDEO = "/ui/motion-hero.mp4";
const POSTER = "/ui/motion-hero-poster.webp";
const CLASSIC = "/cabinet?section=integration&ui=classic";
type Phase = "checking" | "playing" | "blocked" | "ended" | "fallback" | "skip";
type StudioProps = { onSettled: () => void };
const terminal = (phase: Phase) => phase === "ended" || phase === "fallback" || phase === "skip";

function shouldPlayOpening() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return false;
  const entry = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
  if (entry?.type === "reload") return true;
  if (entry?.type === "back_forward") return false;
  // Classic GET/POST navigation may still create a fresh document. Avoid replay
  // when its source is the same studio; explicit reload is always a new opening.
  try {
    const referrer = new URL(document.referrer);
    return !(referrer.origin === location.origin && referrer.pathname === "/cabinet-ui/");
  } catch { return true; }
}

export default function OpeningGate() {
  const [App, setApp] = useState<ComponentType<StudioProps> | null>(null);
  const [phase, setPhase] = useState<Phase>("checking");
  const [videoEnabled, setVideoEnabled] = useState(false);
  const [settled, setSettled] = useState(false);
  const [chunkError, setChunkError] = useState(false);
  const video = useRef<HTMLVideoElement>(null);
  const lastProgress = useRef(0);
  const onSettled = useCallback(() => setSettled(true), []);
  const move = useCallback((next: Phase) => {
    setPhase(previous => terminal(previous) ? previous : next);
  }, []);

  useEffect(() => {
    if (shouldPlayOpening()) {
      setVideoEnabled(true);
      move("playing");
    } else move("skip");
    let active = true;
    const timeout = window.setTimeout(() => {
      active = false;
      setChunkError(true);
    }, 30000);
    // Do not import the dashboard, motion libraries, or playground in the
    // initial page module. Fetch them while the opening plays.
    void import("./StudioApp").then(module => {
      if (active) setApp(() => module.default);
    }).catch(() => {
      if (active) setChunkError(true);
    }).finally(() => window.clearTimeout(timeout));
    return () => { active = false; window.clearTimeout(timeout); };
  }, [move]);

  const play = useCallback(() => {
    const element = video.current;
    if (!element) return;
    element.muted = true;
    void element.play().catch(() => move("blocked"));
  }, [move]);

  useEffect(() => {
    if (videoEnabled) play();
  }, [videoEnabled, play]);

  useEffect(() => {
    if (phase !== "playing") return;
    let last = lastProgress.current;
    let lastChange = Date.now();
    const timer = window.setInterval(() => {
      const current = lastProgress.current;
      if (document.hidden || current !== last) {
        lastChange = Date.now();
        last = current;
      } else if (Date.now() - lastChange >= 20000) {
        // Only recover from lack of playback progress, never a duration cap.
        move("fallback");
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [phase, move]);

  useEffect(() => {
    if (phase === "fallback" || phase === "skip") video.current?.pause();
  }, [phase]);

  const revealed = terminal(phase) && settled && App !== null;
  const failed = terminal(phase) && chunkError;
  return <>
    {App && <div className="studio-shell" data-revealed={revealed}
      inert={!revealed} aria-hidden={revealed ? undefined : true}>
      <App onSettled={onSettled} />
    </div>}
    {!revealed && <div className="studio-opening" data-testid="studio-opening" data-phase={phase}
      data-native-cursor aria-label="Запуск API Studio">
      <div className="studio-opening-media">
        {/* Existing same-origin, licensed first-party poster. */}
        <img src={POSTER} alt="" className="studio-opening-poster" fetchPriority="high" />
        {videoEnabled && <video ref={video} data-testid="studio-opening-video"
          className="studio-opening-video" hidden={phase === "fallback" || phase === "skip"}
          src={OPENING_VIDEO} poster={POSTER} muted playsInline autoPlay preload="auto"
          disablePictureInPicture aria-hidden="true" tabIndex={-1}
          onPlaying={() => move("playing")}
          onTimeUpdate={event => { lastProgress.current = event.currentTarget.currentTime; }}
          onEnded={() => move("ended")}
          onError={() => move("fallback")} />}
      </div>
      <div className="studio-opening-chrome">
        <div className="studio-opening-brand">
          <img src="/ui/logo-mark.svg" width={36} height={36} alt="" />
          <span>НЕЙРОНЫЧ <small>API / STUDIO</small></span>
        </div>
        <span className="studio-opening-index" aria-hidden="true">N / 01</span>
      </div>
      <div className="studio-opening-footer">
        {failed ? <div role="alert">
          <p>Не удалось загрузить приложение.</p>
          <button type="button" onClick={() => location.reload()}>Повторить</button>
          <a href={CLASSIC}>Обычный кабинет</a>
        </div> : phase === "blocked" ? <div>
          <p role="status">Браузер заблокировал автовоспроизведение.</p>
          <button type="button" onClick={play}>Воспроизвести заставку</button>
          <button type="button" onClick={() => move("fallback")}>Продолжить без видео</button>
        </div> : <p role="status">
          {phase === "ended" || phase === "skip" ? "Загрузка кабинета…" :
            phase === "fallback" ? "Видео недоступно. Загрузка кабинета…" : "Запуск API Studio…"}
        </p>}
      </div>
    </div>}
  </>;
}
