"use client";

import { useEffect, useRef, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import {
  Activity, ArrowLeft, ArrowUpRight, Bell, Boxes, Check, ChevronRight, Code2, Copy,
  Download, FileText, History, KeyRound, LayoutGrid, List, Menu, Play, ReceiptText,
  Settings, Users, Wallet, X, type LucideIcon,
} from "lucide-react";
import MagneticButton from "./MagneticButton";
import RevealText from "./RevealText";
import BroadcastPopup from "./BroadcastPopup";
import { navigateCabinet } from "./studioNavigation";
import Workspace, { WORKSPACE_SECTIONS, workspaceHref, type WorkspaceData, type WorkspaceSection } from "./Workspace";

const SPRING = { type: "spring" as const, stiffness: 300, damping: 20 };
const ROOT = "/cabinet-ui/";
const CLASSIC = "/cabinet?section=integration&ui=classic";
type ModelSummary = { id: string; name: string; category: string };
type Model = ModelSummary & {
  endpoint: string;
  public: boolean;
  details: string[];
  agentInstructions: string;
  examples: { method: string; body: Record<string, unknown> }[];
};
type QuickStartState = { hasActiveKey: boolean; availableBalance: string; hasAvailableBalance: boolean };
type IntegrationData = {
  apiBaseUrl: string;
  docsUrl: string;
  balanceDisplay: string;
  unreadCount?: number;
  canManageBroadcasts?: boolean;
  onboardingAvailable?: boolean;
  models: ModelSummary[];
  model: Model | null;
  agentGuidesHtml?: string | null;
  quickStart?: QuickStartState | null;
};
type Load = { status: "loading" } | { status: "error"; message: string; login?: boolean }
  | { status: "ready"; data: IntegrationData | WorkspaceData };

const GROUPS: { title: string; items: [string, string, LucideIcon][] }[] = [
  { title: "Рабочее пространство", items: [
    ["overview", "Обзор", LayoutGrid], ["playground", "Песочница API", Play],
  ] },
  { title: "Использование", items: [
    ["activity", "Аналитика", Activity], ["logs", "Запросы", List],
    ["models", "Модели и тарифы", Boxes], ["integration", "Интеграция моделей", Code2],
  ] },
  { title: "Управление", items: [["keys", "API-ключи", KeyRound]] },
  { title: "Биллинг", items: [
    ["credits", "Баланс и пополнение", Wallet], ["invoices", "Счета", ReceiptText],
    ["ledger", "История операций", History],
  ] },
  { title: "Партнёрство", items: [["referrals", "Партнёрская программа", Users]] },
  { title: "Аккаунт", items: [["notifications", "Уведомления", Bell], ["settings", "Настройки", Settings]] },
];

const EN_NAV: Record<string, string> = {
  "Рабочее пространство": "Workspace", "Обзор": "Overview", "Песочница API": "API Playground",
  "Использование": "Usage", "Аналитика": "Analytics", "Запросы": "Requests",
  "Модели и тарифы": "Models and pricing", "Интеграция моделей": "Model integration",
  "Управление": "Management", "API-ключи": "API keys", "Биллинг": "Billing",
  "Баланс и пополнение": "Balance and top-up", "Счета": "Invoices", "История операций": "Transaction history",
  "Партнёрство": "Referrals", "Партнёрская программа": "Referral program", "Аккаунт": "Account",
  "Уведомления": "Notifications", "Настройки": "Settings", "Кабинет": "Dashboard",
};

function enLabel(label: string, english: boolean) {
  return english ? EN_NAV[label] ?? label : label;
}

function localeHref(path: string, english: boolean) {
  return english ? path + (path.includes("?") ? "&" : "?") + "lang=en" : path;
}

function cabinet(section: string, model?: string, format?: "pdf" | "agent") {
  const params = new URLSearchParams({ section });
  if (model) params.set("model", model);
  if (format) params.set("format", format);
  return "/cabinet?" + params.toString();
}
function integration(model?: string) {
  return ROOT + (model ? "?" + new URLSearchParams({ model }).toString() : "");
}
const categories: Record<string, string> = {
  llm: "Текст", chat: "Текст", image: "Изображения", video: "Видео",
};

function Brand({ studio = false }: { studio?: boolean } = {}) {
  return <a href={studio ? workspaceHref("overview") : "/"} className="inline-flex items-center gap-3">
    {/* Existing first-party brand asset; no external image request. */}
    {/* eslint-disable-next-line @next/next/no-img-element */}
    <img src="/ui/logo-mark.svg" width={36} height={36} alt="" />
    <span><span className="block font-serif text-2xl leading-none tracking-tight">Нейроныч.</span>
      <span className="mt-2 block font-mono text-[9px] uppercase tracking-[.2em] text-cult-muted">API PLATFORM</span>
    </span>
  </a>;
}

function Navigation({ model, close, section: activeSection, unreadCount, canManageBroadcasts, english = false }: { model?: string; close?: () => void; section: string; unreadCount?: number; canManageBroadcasts?: boolean; english?: boolean }) {
  const reduced = useReducedMotion();
  return <nav aria-label={english ? "Dashboard sections" : "Разделы личного кабинета"} className="space-y-6">
    {GROUPS.map(group => <div key={group.title}>
      <p className="mb-2 px-3 font-mono text-[10px] uppercase tracking-wider text-cult-muted">{enLabel(group.title, english)}</p>
      <div className="space-y-1">
        {group.items.map(([section, label, Icon]) => {
          const active = section === activeSection;
          return <motion.a key={section}
            href={localeHref(section === "integration" ? integration() : WORKSPACE_SECTIONS.has(section) ? workspaceHref(section as WorkspaceSection, section === "playground" && model ? {model} : {}) : cabinet(section), english)}
            aria-current={active ? "page" : undefined} onClick={close}
            initial={false}
            whileHover={reduced ? undefined : { x: 3, color: "#CCFF00", backgroundColor: "rgba(255,255,255,.05)" }}
            transition={SPRING}
            className={"relative flex min-h-11 items-center gap-3 border px-3 py-2 text-[12px] font-medium " +
              (active ? "border-cult-border bg-white/5 text-acid" : "border-transparent text-cult-muted")}>
            {active && <span aria-hidden="true" className="absolute inset-y-2 left-0 w-0.5 bg-acid" />}
            <Icon size={17} strokeWidth={1.5} className="shrink-0" aria-hidden="true" />
            <span>{enLabel(label, english)}</span>{section === "notifications" && !!unreadCount && <span className="ml-auto rounded-full border border-cult-border px-2 py-1 text-[10px] text-acid" aria-label={unreadCount+(english ? " unread" : " непрочитанных")}>{unreadCount}</span>}
          </motion.a>;
        })}
      </div>
    </div>)}
    {canManageBroadcasts && <>
      <a className="block border border-cult-border px-3 py-3 text-xs text-acid" href="/cabinet/broadcasts">Рассылки · админ</a>
      <a className="block border border-cult-border px-3 py-3 text-xs text-acid" href="/cabinet/admin/web-referrals">Веб-рефералы · админ</a>
    </>}
  </nav>;
}

function Sidebar({ data, section, studio = false, english = false }: { data: IntegrationData | WorkspaceData; section: string; studio?: boolean; english?: boolean }) {
  return <aside data-lenis-prevent
    className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col overflow-y-auto overscroll-contain border-r border-cult-border bg-cult-black px-5 py-8 lg:flex">
    <div className="mb-10 px-2"><Brand studio={studio} /></div>
    <Navigation english={english} section={section} unreadCount={data.unreadCount} canManageBroadcasts={data.canManageBroadcasts} model={"model" in data && typeof data.model === "object" ? data.model?.id : undefined} />
    <div className="mt-auto pt-10 font-mono text-[11px] text-cult-muted">
      <a href={data.docsUrl} className="flex items-center justify-between border-t border-cult-border px-3 pt-5">
        API REFERENCE <ArrowUpRight size={14} aria-hidden="true" />
      </a>
    </div>
  </aside>;
}

function Header({ data, section, studio = false, english = false }: { data: IntegrationData | WorkspaceData; section: string; studio?: boolean; english?: boolean }) {
  const [open, setOpen] = useState(false);
  return <header className="border-b border-cult-border pb-7">
    <div className="flex flex-wrap items-center justify-between gap-5">
      <div className="flex min-w-0 items-center gap-3">
        <MagneticButton className="border border-cult-border p-3 lg:hidden"
          aria-label={english ? (open ? "Close menu" : "Open menu") : (open ? "Закрыть меню" : "Открыть меню")} aria-expanded={open}
          aria-controls="mobile-navigation" onClick={() => setOpen(v => !v)} strength={0.1}>
          {open ? <X size={20} /> : <Menu size={20} />}
        </MagneticButton>
        <div className="lg:hidden"><Brand studio={studio} /></div>
        <nav aria-label={english ? "Breadcrumb" : "Хлебные крошки"} className="hidden items-center gap-3 font-mono text-xs text-cult-muted lg:flex">
          <a href={localeHref(workspaceHref("overview"), english)}>{enLabel("Кабинет", english)}</a><ChevronRight size={13} aria-hidden="true" />
          <span className="text-cult-text">{enLabel(GROUPS.flatMap(group => group.items).find(item => item[0] === section)?.[1] ?? "Кабинет", english)}</span>
        </nav>
      </div>
      <div className="flex flex-wrap items-center gap-4 sm:gap-8">
        <div className="sm:text-right"><p className="mb-1 font-mono text-[10px] uppercase tracking-widest text-cult-muted">{english ? "Balance / RUB" : "Баланс / RUB"}</p>
          <p data-testid="balance" className="font-serif text-3xl leading-none tabular-nums">{data.balanceDisplay}</p></div>
        <MagneticButton className="rounded-full bg-acid px-6 py-3 text-sm font-bold text-cult-black"
          onClick={() => navigateCabinet(localeHref(workspaceHref("credits"), english))}>
          {english ? "Top up" : "Пополнить"} <ArrowUpRight size={17} aria-hidden="true" />
        </MagneticButton>
      </div>
    </div>
    <div id="mobile-navigation" hidden={!open} className="mt-7 border-t border-cult-border pt-7 lg:hidden"
      onKeyDown={e => { if (e.key === "Escape") setOpen(false); }}>
      <Navigation english={english} section={section} unreadCount={data.unreadCount} canManageBroadcasts={data.canManageBroadcasts} model={"model" in data && typeof data.model === "object" ? data.model?.id : undefined} close={() => setOpen(false)} />
    </div>
  </header>;
}

const STUDIO_TABS: [WorkspaceSection, string, LucideIcon][] = [
  ["overview", "Обзор", LayoutGrid], ["playground", "Тест", Play],
  ["models", "Модели", Boxes], ["logs", "Запросы", List], ["keys", "Ключи", KeyRound],
];

function StudioBottomNav({ section }: { section: string }) {
  return <nav className="studio-tabbar lg:hidden" aria-label="Быстрая навигация API Studio">
    {STUDIO_TABS.map(([id, label, Icon]) => <a key={id} href={workspaceHref(id)}
      aria-current={section === id ? "page" : undefined}>
      <Icon aria-hidden="true" size={20} strokeWidth={1.6} /><span>{label}</span>
    </a>)}
  </nav>;
}

function StudioQuickActions() {
  return <section className="studio-quick-actions" aria-label="Быстрые действия">
    <div className="studio-quick-heading">
      <div className="min-w-0">
        <p>НЕЙРОНЫЧ / DEVELOPER CONSOLE</p>
        <h2>Твоя API-станция.</h2>
        <span>Модели, запросы и баланс — в одном месте.</span>
      </div>
      <img src="/ui/motion-mascot-portrait.webp" alt="" width={100} height={125} />
    </div>
    <div className="studio-quick-grid">
      <a href={workspaceHref("playground")}><Play size={19} aria-hidden="true" /><span>Песочница</span><ArrowUpRight size={14} aria-hidden="true" /></a>
      <a href={workspaceHref("models")}><Boxes size={19} aria-hidden="true" /><span>Модели</span><ArrowUpRight size={14} aria-hidden="true" /></a>
    </div>
  </section>;
}

function DownloadLink({ href, children }: { href: string; children: string }) {
  const reduced = useReducedMotion();
  return <motion.a href={href} initial={false}
    whileHover={reduced ? undefined : { y: -3, borderColor: "rgba(204,255,0,.65)", color: "#CCFF00" }}
    whileTap={reduced ? undefined : { scale: .97 }} transition={SPRING}
    className="inline-flex min-h-12 items-center justify-center gap-3 rounded-full border border-cult-border px-6 py-3 text-sm">
    <Download size={17} aria-hidden="true" />{children}
  </motion.a>;
}

function CodePanel({ text }: { text: string }) {
  const reduced = useReducedMotion();
  const [status, setStatus] = useState<"idle" | "pending" | "success" | "error">("idle");
  const code = useRef<HTMLElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => {
    mounted.current = false;
    if (timer.current !== null) clearTimeout(timer.current);
  }; }, []);
  const copy = async () => {
    if (status === "pending") return;
    if (timer.current !== null) clearTimeout(timer.current);
    setStatus("pending");
    try {
      if (!navigator.clipboard?.writeText) throw Error("Clipboard unavailable");
      await navigator.clipboard.writeText(text);
      if (!mounted.current) return;
      setStatus("success");
      timer.current = setTimeout(() => { setStatus("idle"); timer.current = null; }, 2000);
    } catch {
      if (!mounted.current) return;
      setStatus("error");
      const selection = window.getSelection();
      if (code.current && selection) {
        const range = document.createRange();
        range.selectNodeContents(code.current); selection.removeAllRanges(); selection.addRange(range);
      }
    }
  };
  return <motion.div initial={false}
    whileHover={reduced ? undefined : { borderColor: "rgba(255,255,255,.18)" }} transition={SPRING}
    className="relative min-w-0 overflow-hidden rounded-2xl border border-cult-border bg-gradient-to-br from-[#1A1A1A] to-[#0A0A0A] shadow-glossy">
    <div aria-hidden="true" className="pointer-events-none absolute left-0 top-0 h-px w-full bg-gradient-to-r from-transparent via-white/20 to-transparent" />
    <div className="flex flex-wrap items-center justify-between gap-4 border-b border-cult-border px-5 py-5 sm:px-8">
      <div className="flex items-center gap-3"><FileText size={18} className="text-cult-muted" aria-hidden="true" />
        <div><p className="font-mono text-xs">AGENT.md</p><p className="mt-1 font-mono text-[10px] text-cult-muted">Markdown / Integration</p></div>
      </div>
      <MagneticButton disabled={status === "pending"} onClick={copy}
        className={"rounded-full px-5 py-3 text-xs font-semibold " + (status === "success" ? "bg-acid text-cult-black" : "bg-cult-text text-cult-black")}>
        {status === "success" ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
        {status === "success" ? "Скопировано" : status === "pending" ? "Копирование" : "Скопировать инструкцию"}
      </MagneticButton>
    </div>
    <div data-lenis-prevent data-native-cursor role="region" aria-label="Инструкция интеграции"
      tabIndex={0} className="max-h-[560px] overflow-auto overscroll-contain px-5 py-7 sm:px-8 sm:py-9">
      <pre className="m-0 whitespace-pre-wrap break-words font-mono text-xs leading-[1.9] text-[#BDBDBD] sm:text-sm">
        <code ref={code} className="[overflow-wrap:anywhere]">{text}</code>
      </pre>
    </div>
    <div role="status" aria-live="polite" className="min-h-12 border-t border-cult-border px-5 py-3 font-mono text-[11px] text-cult-muted sm:px-8">
      {status === "success" ? <span className="text-acid">Инструкция записана в буфер обмена.</span>
        : status === "error" ? <span className="text-amber-300">Копирование недоступно. Скопируйте выделенный текст вручную.</span>
        : status === "pending" ? "Копирование инструкции..." : "PLAIN TEXT / UTF-8 / MARKDOWN"}
    </div>
  </motion.div>;
}

function ModelDirectory({ models, showHeading = true }: { models: ModelSummary[]; showHeading?: boolean }) {
  const [query, setQuery] = useState("");
  const reduced = useReducedMotion();
  const search = query.trim().toLocaleLowerCase("ru");
  const filtered = models.filter(m => (m.name + " " + m.id).toLocaleLowerCase("ru").includes(search));
  return <section className="mt-12">
    {showHeading && <RevealText className="font-serif text-5xl leading-[1.1] tracking-editorial sm:text-6xl md:text-7xl">Интеграция моделей.</RevealText>}
    <p className="mt-5 max-w-xl text-cult-muted">Выберите модель, чтобы получить контракт API, PDF и инструкцию для агента.</p>
    <label className="mt-8 block max-w-lg text-sm text-cult-muted">Поиск модели
      <input value={query} onChange={e => setQuery(e.target.value)} type="search" placeholder="Название или Model ID"
        className="mt-2 block w-full min-w-0 rounded-none border border-cult-border bg-cult-panel px-4 py-3 text-cult-text" />
    </label>
    <p role="status" className="mt-5 font-mono text-xs text-cult-muted">Моделей: {filtered.length}</p>
    <ul className="mt-5 border-t border-cult-border">
      {filtered.map(m => <li key={m.id} className="border-b border-cult-border">
        <motion.a href={integration(m.id)} initial={false}
          whileHover={reduced ? undefined : { backgroundColor: "rgba(255,255,255,.05)", x: 3 }}
          transition={SPRING} className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-4 py-6 sm:px-3">
          <div className="min-w-0">
            <p className="font-mono text-[10px] uppercase tracking-widest text-cult-muted">{categories[m.category] ?? m.category}</p>
            <h2 className="mt-2 break-words font-serif text-2xl sm:text-3xl">{m.name}</h2>
            <code className="mt-2 block break-all font-mono text-xs text-acid">{m.id}</code>
          </div><ArrowUpRight size={22} aria-hidden="true" className="text-acid" />
        </motion.a>
      </li>)}
    </ul>
    {!filtered.length && <p className="mt-8 text-cult-muted">Нет доступных моделей по этому запросу.</p>}
  </section>;
}

// The session-scoped fragment comes only from our escaped server guide renderer.
// Keep model substitution and downloads local; API keys never enter this component.
function AgentGuides({ html, english }: { html: string; english: boolean }) {
  const root = useRef<HTMLDivElement>(null);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    const panel = root.current;
    if (!panel) return;
    function change(event: Event) {
      const select = event.target;
      if (!(select instanceof HTMLSelectElement) || !select.dataset.agentModel) return;
      panel!.querySelectorAll<HTMLElement>("[data-agent-template]").forEach(code => {
        if (code.dataset.agentProtocol === select.dataset.agentModel && code.dataset.agentTemplate) {
          code.textContent = code.dataset.agentTemplate.replaceAll("__MODEL__", select.value);
        }
      });
    }
    async function click(event: MouseEvent) {
      if (!(event.target instanceof Element)) return;
      const button = event.target.closest<HTMLButtonElement>("button[data-copy-target],button[data-agent-download-target]");
      if (!button || !panel!.contains(button)) return;
      const source = document.getElementById(button.dataset.copyTarget || button.dataset.agentDownloadTarget || "");
      if (!source || !panel!.contains(source)) return;
      const value = source.textContent || "";
      const filename = button.dataset.agentFilename;
      if (filename) {
        const prefix = button.dataset.agentDownloadPrefix;
        if (filename.endsWith(".cmd") && !prefix) {
          setNotice(english ? "Setup unavailable. Reload the page." : "Установщик недоступен. Обновите страницу.");
          return;
        }
        const content = filename.endsWith(".cmd")
          ? (prefix + value + "\n").replace(/\r?\n/g, "\r\n") : value + "\n";
        const url = URL.createObjectURL(new Blob([content], { type: "text/plain;charset=utf-8" }));
        const link = document.createElement("a");
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        setNotice(english ? "Installer downloaded. Open the file." : "Файл скачан. Откройте его.");
        return;
      }
      try {
        await navigator.clipboard.writeText(value);
        setNotice(english ? "Copied" : "Скопировано");
      } catch {
        const range = document.createRange();
        range.selectNodeContents(source);
        const selection = window.getSelection();
        selection?.removeAllRanges();
        selection?.addRange(range);
        setNotice(english ? "Text selected. Copy it manually." : "Текст выделен. Скопируйте его вручную.");
      }
    }
    panel.addEventListener("change", change);
    panel.addEventListener("click", click);
    return () => {
      panel.removeEventListener("change", change);
      panel.removeEventListener("click", click);
    };
  }, [html, english]);
  return <>
    <div ref={root} className="cabinet-agent-guides" data-native-cursor dangerouslySetInnerHTML={{ __html: html }} />
    <div role="status" aria-live="polite" className={notice
      ? "pointer-events-none fixed bottom-6 left-5 right-5 z-50 border border-acid bg-cult-panel px-5 py-3 text-sm text-acid shadow-lg sm:left-auto sm:right-8"
      : "sr-only"}>{notice}{notice && <button type="button" onClick={() => setNotice("")}
      className="pointer-events-auto ml-4 align-middle" aria-label={english ? "Dismiss" : "Закрыть"}><X size={16} /></button>}</div>
  </>;
}

function IntegrationDirectory({ data, english }: { data: IntegrationData; english: boolean }) {
  const [view, setView] = useState<"agents" | "models">(() =>
    typeof window !== "undefined" && new URLSearchParams(window.location.search).get("view") === "models" ? "models" : "agents");
  if (!data.agentGuidesHtml) return <ModelDirectory models={data.models} />;
  return <section className="mt-12 min-w-0">
    <RevealText className="font-serif text-5xl leading-[1.1] tracking-editorial sm:text-6xl md:text-7xl">
      {english ? "Model integration." : "Интеграция моделей."}
    </RevealText>
    <div className="mt-8 flex flex-wrap gap-2 border-b border-cult-border pb-3" aria-label={english ? "Integration type" : "Тип интеграции"}>
      {(["agents", "models"] as const).map(item => <button key={item} type="button" aria-pressed={view === item}
        onClick={() => setView(item)} className={"min-h-11 border px-5 py-2 text-sm font-medium " +
          (view === item ? "border-acid bg-acid text-cult-black" : "border-cult-border text-cult-muted hover:text-cult-text")}>
        {item === "agents" ? (english ? "AI agents" : "AI-агенты") : (english ? "Model API" : "API моделей")}
      </button>)}
    </div>
    {view === "agents" ? <AgentGuides html={data.agentGuidesHtml} english={english} />
      : <ModelDirectory models={data.models} showHeading={false} />}
  </section>;
}

function ModelQuickStart({ state, english, docs }: { state: QuickStartState; english: boolean; docs: string }) {
  const t = (ru: string, en: string) => english ? en : ru;
  const linkClass = "inline-flex min-h-11 items-center gap-2 text-acid underline underline-offset-4";
  return <section aria-labelledby="model-quick-start" className="mb-10 rounded-2xl border border-cult-border bg-cult-panel p-5 sm:p-8">
    <h2 id="model-quick-start" className="font-serif text-3xl">{t("Быстрый старт", "Quick Start")}</h2>
    <ol className="mt-4 grid list-decimal gap-4 pl-5 text-sm md:grid-cols-3">
      <li><p>{state.hasActiveKey ? t("Есть активный API-ключ.", "You have an active API key.")
        : t("Нет активного API-ключа для внешнего запроса.", "No active API key for external requests.")}</p>
        <a className={linkClass} href={localeHref(workspaceHref("keys"), english)}>
          {state.hasActiveKey ? t("Управлять ключами", "Manage keys") : t("Открыть настройки ключей", "Open key settings")}
        </a>
      </li>
      <li><p>{t("Доступный баланс:", "Available balance:")} {state.availableBalance}</p>
        {!state.hasAvailableBalance && <a className={linkClass} href={localeHref(workspaceHref("credits"), english)}>
          {t("Открыть раздел баланса", "Open balance settings")}
        </a>}
        {state.hasAvailableBalance && <p className="mt-2 text-cult-muted">{t("Цена зависит от параметров запроса.", "Cost depends on the request parameters.")}</p>}
      </li>
      <li><p>{t("Проверьте пример для выбранной модели. Песочница покажет цену до запуска.",
        "Review the example for this model. The Playground shows the price before you submit.")}</p>
        <a className={linkClass} href="#model-request-examples">{t("Посмотреть пример", "View request example")}</a>
        <a className={linkClass + " ml-3"} href={localeHref(docs, english)}>{t("Документация API", "API docs")}</a>
      </li>
    </ol>
    <p className="mt-3 text-xs text-cult-muted">{t("Просмотр примера ничего не запускает. Внешние запросы могут быть платными.",
      "Viewing the example does not run anything. External requests may incur charges.")}</p>
  </section>;
}

function ModelProfile({ model, base, docs, quickStart, english }: { model: Model; base: string; docs: string; quickStart?: QuickStartState | null; english: boolean }) {
  const reduced = useReducedMotion();
  return <>
    <div className="mt-10 flex flex-wrap items-center justify-between gap-4 lg:mt-16">
      <motion.a href={integration() + "?view=models"} whileHover={reduced ? undefined : { x: -4, color: "#CCFF00" }}
        transition={SPRING} className="inline-flex items-center gap-2 text-sm text-cult-muted">
        <ArrowLeft size={16} aria-hidden="true" />Все модели
      </motion.a>
      <span className="font-mono text-[10px] uppercase tracking-widest text-cult-muted">API REFERENCE / 01</span>
    </div>
    <section className="mb-14 mt-10 lg:mb-20 lg:mt-14">
      <p className="mb-6 flex items-center gap-3 font-mono text-[10px] uppercase tracking-[.2em] text-cult-muted">
        <span aria-hidden="true" className="h-px w-8 bg-acid" />{categories[model.category] ?? model.category}
      </p>
      <RevealText className="max-w-5xl break-words font-serif text-5xl leading-[1.1] tracking-editorial sm:text-6xl md:text-7xl xl:text-[88px]">
        {model.name}
      </RevealText>
      <div className="mt-7 flex flex-wrap items-center gap-3">
        <span className="font-mono text-xs text-cult-muted">MODEL ID</span>
        <code data-native-cursor className="min-w-0 break-all border border-cult-border bg-white/5 px-3 py-2 font-mono text-xs text-acid">{model.id}</code>
      </div>
      <p className="mt-8 max-w-2xl text-sm leading-relaxed text-cult-muted sm:text-base">Интеграция через API Нейроныча. Параметры, примеры и ограничения формируются из действующего контракта модели.</p>
      <div className="mt-8 flex flex-wrap gap-4">
        <MagneticButton className="rounded-full bg-acid px-7 py-3 text-sm font-bold text-cult-black"
          onClick={() => navigateCabinet(workspaceHref("playground", {model: model.id}))}>
          <Play size={17} aria-hidden="true" />Попробовать модель <ArrowUpRight size={15} aria-hidden="true" />
        </MagneticButton>
        <motion.a href={model.public ? "/models/" + encodeURIComponent(model.id) : cabinet("models")} whileHover={reduced ? undefined : { color: "#CCFF00", y: -2 }}
          transition={SPRING} className="inline-flex min-h-11 items-center gap-2 border border-cult-border px-6 py-3 text-sm">
          Характеристики и цены <ArrowUpRight size={15} aria-hidden="true" />
        </motion.a>
      </div>
    </section>
    {quickStart && <ModelQuickStart state={quickStart} english={english} docs={docs} />}
    <section id="model-request-examples" className="grid gap-8 border-t border-cult-border py-10 xl:grid-cols-[260px_minmax(0,1fr)] xl:gap-12">
      <div><span className="font-mono text-xs text-acid">01 /</span>
        <h2 className="mt-4 font-serif text-3xl leading-tight">Ручная интеграция.</h2>
        <p className="mt-4 text-sm leading-relaxed text-cult-muted">Контракт API, параметры и примеры запросов.</p>
        <div className="mt-7"><DownloadLink href={cabinet("integration", model.id, "pdf")}>Скачать PDF</DownloadLink></div>
      </div>
      <div className="min-w-0 rounded-2xl border border-cult-border bg-cult-panel p-6 sm:p-8">
        <p className="mb-4 font-mono text-[10px] uppercase tracking-widest text-cult-muted">HTTP ENDPOINT</p>
        <div className="flex flex-wrap items-center gap-3 font-mono text-sm">
          <span className="bg-acid/10 px-3 py-2 text-acid">POST</span>
          <code data-native-cursor className="break-all">{model.endpoint}</code>
        </div>
        <p className="mt-4 break-all font-mono text-xs text-cult-muted">{base}</p>
        {model.details.length > 0 && <ul className="mt-6 space-y-3 text-sm text-cult-muted">
          {model.details.map((detail, i) => <li key={i} className="break-words border-t border-cult-border pt-3">{detail}</li>)}
        </ul>}
        {model.examples.map((example, i) => <div key={i} className="mt-6 border-t border-cult-border pt-5">
          <h3 className="font-mono text-xs text-acid">{example.method}</h3>
          <pre data-lenis-prevent data-native-cursor tabIndex={0} role="region" aria-label={"Пример запроса " + (i + 1)}
            className="mt-4 max-h-80 overflow-auto whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-cult-muted [overflow-wrap:anywhere]">
            {JSON.stringify(example.body, null, 2)}
          </pre>
        </div>)}
      </div>
    </section>
    <section className="grid gap-8 border-t border-cult-border py-10 xl:grid-cols-[260px_minmax(0,1fr)] xl:gap-12">
      <div><span className="font-mono text-xs text-acid">02 /</span>
        <h2 className="mt-4 font-serif text-3xl leading-tight">Интеграция через ИИ.</h2>
        <p className="mt-4 text-sm leading-relaxed text-cult-muted">Передайте инструкцию своему coding-агенту вместе с контекстом проекта.</p>
        <div className="mt-7"><DownloadLink href={cabinet("integration", model.id, "agent")}>Скачать Markdown</DownloadLink></div>
      </div>
      <CodePanel key={model.id} text={model.agentInstructions} />
    </section>
  </>;
}

export default function DashboardPage({ onSettled }: { onSettled?: () => void } = {}) {
  const [english, setEnglish] = useState(false);
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [classic, setClassic] = useState(CLASSIC);
  const [dismissedPopup, setDismissedPopup] = useState<string>();
  useEffect(() => {
    const controller = new AbortController();
    const search = new URLSearchParams(window.location.search);
    const useEnglish = !onSettled && search.get("lang") === "en";
    setEnglish(useEnglish);
    const section = search.get("section") || (onSettled && !search.has("model") ? "overview" : "integration");
    const isWorkspace = WORKSPACE_SECTIONS.has(section);
    const params = new URLSearchParams();
    for (const key of isWorkspace ? ["section", "days", "page", "status", "model", "generation", "type", "q", "notice", "generation_id"] : ["model"]) {
      const value = search.get(key);
      if (value) params.set(key, value);
    }
    if (isWorkspace) params.set("section", section);
    if (useEnglish) params.set("lang", "en");
    const fallback = new URLSearchParams(params);
    fallback.set("section", isWorkspace ? section : "integration");
    fallback.set("ui", "classic");
    if (useEnglish) fallback.set("lang", "en");
    setClassic("/cabinet?" + fallback.toString());
    setLoad({ status: "loading" });
    async function getData() {
      try {
        const response = await fetch((isWorkspace ? "/cabinet/workspace-data?" : "/cabinet/integration-data?") + params.toString(), {
          credentials: "same-origin", cache: "no-store", signal: controller.signal,
          headers: { Accept: "application/json" },
        });
        if (controller.signal.aborted) return;
        if (response.status === 401) {
          setLoad({ status: "error", message: useEnglish ? "Sign in to your dashboard." : "Войдите в личный кабинет.", login: true });
          return;
        }
        if (response.status === 404) {
          setLoad({ status: "error", message: useEnglish ? "This model is not available for your account." : "Эта модель недоступна вашему аккаунту." });
          return;
        }
        if (!response.ok) throw Error("Integration data unavailable");
        const data = await response.json() as IntegrationData | WorkspaceData;
        if (!controller.signal.aborted) setLoad({ status: "ready", data });
      } catch {
        if (!controller.signal.aborted) setLoad({ status: "error", message: useEnglish ? "Unable to load dashboard data. Try again." : "Не удалось загрузить данные. Повторите попытку." });
      }
    }
    if (!onSettled) {
      void getData();
      return () => controller.abort();
    }
    const timeout = window.setTimeout(() => {
      if (!controller.signal.aborted) {
        controller.abort();
        setLoad({ status: "error", message: useEnglish ? "The server did not respond. Try again." : "Сервер не ответил. Повторите попытку." });
      }
    }, 25000);
    void getData().finally(() => window.clearTimeout(timeout));
    return () => { window.clearTimeout(timeout); controller.abort(); };
  }, [attempt, onSettled]);

  useEffect(() => { if (load.status !== "loading") onSettled?.(); }, [load.status, onSettled]);

  if (load.status !== "ready") return <main className="mx-auto max-w-xl px-6 py-24">
    <Brand studio={Boolean(onSettled)} />
    <h1 className="mt-14 font-serif text-5xl">{onSettled ? "API Studio." : "Интеграция моделей."}</h1>
    <p role="status" className="mt-7 text-cult-muted">
      {load.status === "loading" ? (english ? "Loading dashboard data…" : "Загрузка данных кабинета…") : load.message}
    </p>
    <div className="mt-8 flex flex-wrap gap-5">
      <a href={onSettled && load.status === "error" && load.login
        ? "/cabinet-ui/telegram/login/" + window.location.search : classic}
        data-document-navigation={onSettled && load.status === "error" && load.login ? true : undefined}
        className="inline-flex min-h-11 items-center text-acid underline underline-offset-4">
        {load.status === "error" && load.login ? "Войти" : "Открыть обычный кабинет"}
      </a>
      {load.status === "error" && !load.login && <>
        <MagneticButton className="rounded-full bg-acid px-5 py-2 text-cult-black" onClick={() => setAttempt(v => v + 1)}>Повторить</MagneticButton>
        <a href={integration()} className="inline-flex items-center text-cult-muted">Все модели</a>
      </>}
    </div>
  </main>;

  const { data } = load;
  const section = "section" in data ? data.section : "integration";
  const popup = "section" in data && data.section === "overview" ? data.broadcastPopup : null;
  return <div className={(onSettled ? "studio-dashboard " : "") + "min-h-screen bg-cult-black font-sans text-cult-text"}>
    <a href="#main-content" className="fixed left-4 top-4 z-[110] -translate-y-32 bg-acid px-4 py-3 text-cult-black focus:translate-y-0">{english ? "Skip to content" : "К содержимому"}</a>
    <Sidebar english={english} data={data} section={section} studio={Boolean(onSettled)} />
    <main id="main-content" tabIndex={-1} className="min-w-0 px-5 py-6 sm:px-8 sm:py-8 lg:ml-64 lg:px-12 xl:px-16">
      <div className="mx-auto max-w-[1440px]">
        <Header english={english} data={data} section={section} studio={Boolean(onSettled)} />
        {data.onboardingAvailable && <a className="my-4 inline-flex min-h-11 items-center gap-2 text-acid underline"
          href={"/cabinet/onboarding?lang=" + (english ? "en" : "ru")}>
          {english ? "Get started" : "Начать подключение"}</a>}
        {onSettled && section === "overview" && <StudioQuickActions />}
        {"section" in data ? <Workspace data={data} english={english} /> : data.model ? <ModelProfile model={data.model} base={data.apiBaseUrl} docs={data.docsUrl} quickStart={data.quickStart} english={english} /> : <IntegrationDirectory data={data} english={english} />}
        <footer className="mt-10 flex flex-wrap items-center justify-between gap-4 border-t border-cult-border py-8 font-mono text-[11px] text-cult-muted">
          <span>НЕЙРОНЫЧ / API PLATFORM</span><a href={classic} className="underline underline-offset-4">Обычная версия</a>
          <a href={data.docsUrl} className="inline-flex items-center gap-2">DOCUMENTATION <ArrowUpRight size={13} aria-hidden="true" /></a>
        </footer>
      </div>
    </main>
    {onSettled && <StudioBottomNav section={section} />}
    {popup && popup.id !== dismissedPopup && <BroadcastPopup key={popup.id} message={popup}
      onClose={() => setDismissedPopup(popup.id)}
      onRead={() => setLoad(current => current.status === "ready" && current.data === data
        ? { ...current, data: { ...data, unreadCount: Math.max(0, (data.unreadCount ?? 0) - 1) } }
        : current)} />}
  </div>;
}
