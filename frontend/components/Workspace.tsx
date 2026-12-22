"use client";

import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { ArrowDownToLine, ArrowUpRight, ChevronLeft, ChevronRight } from "lucide-react";
import { motion, useReducedMotion } from "framer-motion";
import RevealText from "./RevealText";
import PlaygroundView from "./PlaygroundView";
import { navigateCabinet } from "./studioNavigation";
import { BroadcastContent, type BroadcastMessage, type BroadcastPopupData } from "./BroadcastPopup";

export type WorkspaceSection = "overview" | "activity" | "logs" | "ledger" | "models" | "keys" | "settings" | "credits" | "invoices" | "referrals" | "notifications" | "playground";
type Generation = { id: string; model: string; status: string; amount: string | null; createdAt: string };
type Usage = { days: number; requests: number; completed: number; failed: number; spent: string;
  daily: { date: string; requests: number; spent: string }[];
  models: { model: string; requests: number; spent: string }[] };
type KeySummary = { name: string; prefix: string; active: boolean };
type Detail = Generation & { mode: string; resolution: string | null; duration: number | null;
  prompt: string; finalizedAt: string | null };
type Ledger = { id: string; createdAt: string; type: string; amount: string; balance: string };
type TariffModel = { id: string; name: string; category: string; tariffs: { label: string; price: string; unit: string }[] };
type Shared = { docsUrl: string; balanceDisplay: string; unreadCount?: number; canManageBroadcasts?: boolean };
type Paged = { total: number; page: number; pageSize: number };
type MutationData = { csrf: string; notice: string };
type AccountKey = KeySummary & { id: string; createdAt: string; webhookUrl: string };
type Invoice = { id: string; createdAt: string; method: string; amount: string; checkout: string | null;
  status: string; url: string | null; canCancel: boolean };
type KeysData = Shared & MutationData & { section: "keys"; keys: AccountKey[] };
type SettingsData = Shared & MutationData & { section: "settings"; company: string; project: string;
  partnerId: string; telegramId: string | null; paymentEmail: string; yandexLinked: boolean; yandexAvailable: boolean; githubAvailable?: boolean; githubLinked?: boolean };
type CreditsData = Shared & MutationData & { section: "credits"; creditLimit: string; availableBalance: string;
  paymentEmail: string; methods: {id: string; label: string}[]; defaultMethod: string;
  idempotencyKey: string; rows: Invoice[] };
type InvoicesData = Shared & MutationData & Paged & { section: "invoices"; status: string; rows: Invoice[] };
type ReferralsData = Shared & Paged & { section:"referrals"; code:string; link:string; webLink?:string; invited:number; earned:string;
  type:string; totals:Record<string,{events:number;amount:string;base:string}>;
  topupRate:string; developmentRate:string; rows:{kindCode:string;id:string;createdAt:string;kind:string;base:string;rate:string;amount:string;adjustment:boolean}[] };
type NotificationsData = Shared & Paged & {section:"notifications";csrf:string;rows:BroadcastMessage[]};
type PlaygroundData = Shared & {section:"playground";csrf:string;modelId:string;generationId:string;scope:string};
export type WorkspaceData = Shared & (
  { section: "overview"; broadcastPopup?: BroadcastPopupData | null; usage: Usage; availableBalance: string; activeKeys: number; recent: Generation[]; keys: KeySummary[] }
  | { section: "activity"; usage: Usage }
  | { section: "models"; models: TariffModel[]; search: string }
  | (Paged & { section: "logs"; rows: Generation[]; detail: Detail | null; status: string; model: string })
  | (Paged & { section: "ledger"; rows: Ledger[]; operation: string })
) | KeysData | SettingsData | CreditsData | InvoicesData | ReferralsData | NotificationsData | PlaygroundData;

export const WORKSPACE_SECTIONS = new Set<string>(["overview", "activity", "logs", "ledger", "models", "keys", "settings", "credits", "invoices", "referrals", "notifications", "playground"]);
export function workspaceHref(section: WorkspaceSection, params: Record<string, string> = {}) {
  const query = new URLSearchParams({ section, ...params });
  return "/cabinet-ui/?" + query.toString();
}
const statuses: Record<string, string> = {
  queued: "В очереди", submitting: "Отправляется", processing: "В работе",
  completed: "Завершено", failed: "Ошибка", cancelled: "Отменено",
  active: "Ожидает оплаты", creating: "Создаётся", paid: "Оплачен", credited: "Зачислен",
  expired: "Истёк", refunded: "Возвращён", paid_waiting_credit: "Ожидает зачисления",
  partially_refunded: "Частичный возврат", creation_unknown: "Уточняется",
};
const operations: Record<string, string> = {
  generation_charge: "Списание за генерацию", payment_credit: "Пополнение",
  manual_adjustment: "Корректировка", payment_refund_adjustment: "Возврат",
};
const dateFormat = new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "short", timeZone: "UTC" });
function date(value: string | null) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : dateFormat.format(parsed);
}
function rub(value: string | null) {
  if (value === null) return "—";
  // Keep the exact server-decimal string; no client floating-point money calculations.
  return value.replace(".", ",") + " ₽";
}
const number = (value: number) => value.toLocaleString("ru-RU");
const field = "min-h-11 w-full min-w-0 border border-cult-border bg-cult-black px-3 py-2 text-sm text-cult-text";
const button = "inline-flex min-h-11 items-center gap-2 rounded-full border border-cult-border px-4 py-2 text-sm hover:border-acid hover:text-acid";
function Link({ href, children, primary = false }: { href: string; children: ReactNode; primary?: boolean }) {
  return <a className={primary ? "inline-flex min-h-11 items-center gap-2 rounded-full bg-acid px-5 py-2 font-semibold text-cult-black" : button} href={href}>{children}</a>;
}
function Heading({ title, description, children }: { title: string; description: string; children?: ReactNode }) {
  return <div className="mb-9 mt-10 flex flex-wrap items-end justify-between gap-6 lg:mt-14">
    <div className="min-w-0"><p className="mb-3 font-mono text-[10px] tracking-[.22em] text-acid">НЕЙРОНЫЧ / WORKSPACE</p>
      <RevealText className="break-words font-serif text-[clamp(2rem,4.2vw,4rem)] leading-[1.08] tracking-editorial">{title}</RevealText>
      <p className="mt-4 max-w-xl text-sm leading-relaxed text-cult-muted">{description}</p>
    </div>{children}
  </div>;
}
function Panel({ title, subtitle, action, children }: { title: string; subtitle?: string; action?: ReactNode; children: ReactNode }) {
  return <section className="min-w-0 rounded-2xl border border-cult-border bg-cult-panel px-4 py-5 sm:px-7 sm:py-7">
    <div className="mb-6 flex flex-wrap items-center justify-between gap-4"><div>
      <h2 className="font-serif text-2xl tracking-tight sm:text-3xl">{title}</h2>
      {subtitle && <p className="mt-2 text-xs text-cult-muted">{subtitle}</p>}
    </div>{action}</div>{children}
  </section>;
}
function Metrics({ items }: { items: { label: string; value: string; note: string }[] }) {
  return <div className="grid gap-px overflow-hidden rounded-2xl border border-cult-border bg-cult-border sm:grid-cols-2 xl:grid-cols-4">
    {items.map(item => <article key={item.label} className="min-w-0 bg-cult-panel p-5 sm:p-6">
      <p className="font-mono text-[10px] uppercase tracking-wider text-cult-muted">{item.label}</p>
      <p className="mt-4 break-words font-serif text-3xl tabular-nums tracking-tight xl:text-4xl">{item.value}</p>
      <p className="mt-3 text-xs text-cult-muted">{item.note}</p>
    </article>)}
  </div>;
}
function Empty({ children }: { children: ReactNode }) {
  return <p className="border-t border-cult-border py-8 text-sm text-cult-muted">{children}</p>;
}
function Table({ headers, children, ariaLabel = "Таблица данных" }: { headers: string[]; children: ReactNode; ariaLabel?: string }) {
  return <div data-native-cursor data-lenis-prevent role="region" aria-label={ariaLabel} tabIndex={0} className="overflow-x-auto overscroll-contain">
    <table className="w-full min-w-[560px] border-collapse text-left text-sm">
      <thead><tr className="border-y border-cult-border text-xs text-cult-muted">{headers.map(h => <th className="px-3 py-3 font-medium" scope="col" key={h}>{h}</th>)}</tr></thead>
      <tbody className="divide-y divide-cult-border">{children}</tbody>
    </table></div>;
}
const cell = "px-3 py-3.5 align-middle";
function Status({ value, display }: { value: string; display?: string }) {
  return <span className={"inline-flex items-center gap-2 whitespace-nowrap text-xs " + (["completed","paid","credited"].includes(value) ? "text-acid" : ["failed", "cancelled", "expired", "refunded"].includes(value) ? "text-red-300" : "text-cult-muted")}>
    <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />{display ?? statuses[value] ?? value}</span>;
}
const requestStatusEn: Record<string, string> = {
  queued: "Queued", submitting: "Submitting", processing: "Processing",
  completed: "Completed", failed: "Failed", cancelled: "Cancelled", timeout: "Timed out",
};
function requestStatus(value: string, english: boolean) {
  return english ? requestStatusEn[value] : undefined;
}
function requestLocale(english: boolean): Record<string, string> {
  return english ? { lang: "en" } : {};
}
function requestCopy(english: boolean) {
  return english ? {
    title: "Request history", description: "Generation history, statuses and actual charges.", exportCsv: "Export CSV",
    history: "History", id: "Request ID", model: "Model", status: "Status", charged: "Charged", date: "Date UTC",
    empty: "No requests yet.", any: "Any status", apply: "Apply", clear: "Clear", request: "Request",
    close: "Close", resolution: "Resolution", duration: "Duration", seconds: "s",
    created: "Created", finished: "Finished", result: "Open result in Playground",
  } : {
    title: "Журнал запросов", description: "История генераций, статусы задач и фактические списания.", exportCsv: "Экспорт CSV",
    history: "История", id: "ID запроса", model: "Модель", status: "Статус", charged: "Списано", date: "Дата UTC",
    empty: "Запросов пока нет.", any: "Любой статус", apply: "Применить", clear: "Сбросить", request: "Запрос",
    close: "Закрыть", resolution: "Разрешение", duration: "Длительность", seconds: "с",
    created: "Создан", finished: "Завершён", result: "Открыть в песочнице",
  };
}
function Requests({ rows, english = false, localizeDates = false }: { rows: Generation[]; english?: boolean; localizeDates?: boolean }) {
  const copy = requestCopy(english);
  if (!rows.length) return <Empty>{copy.empty}</Empty>;
  return <Table headers={[copy.id, copy.model, copy.status, copy.charged, copy.date]} ariaLabel={english ? copy.title : undefined}>
    {rows.map(row => <tr key={row.id} className="hover:bg-white/5">
      <td className={cell}><a className="font-mono text-xs text-acid underline-offset-4 hover:underline" href={workspaceHref("logs", { generation: row.id, ...requestLocale(english) })} title={row.id}>{row.id.slice(0,8)}…</a></td>
      <td className={cell}>{row.model}</td><td className={cell}><Status value={row.status} display={requestStatus(row.status, english)} /></td>
      <td className={cell+" whitespace-nowrap tabular-nums"}>{rub(row.amount)}</td><td className={cell+" whitespace-nowrap text-xs text-cult-muted"}>{usageTimestamp(row.createdAt,english && localizeDates)}</td>
    </tr>)}</Table>;
}
const usageEn = new Map<string,string>([
  ["Запросы по дням","Requests by day"],
  ["Фактические списания по дням","Actual charges by day"],
  ["Данные по дням","Daily data"],
  ["Обзор использования","API overview"],
  ["Запросы, расходы и доступ к API в одном рабочем пространстве.","Track requests, spending, and API access in one place."],
  ["Создать API-ключ","Create an API key"],
  ["Доступный баланс","Available balance"],
  ["С учётом кредитного лимита","Includes credit limit"],
  ["Расход за 30 дней","30-day spend"],
  ["Фактические списания","Actual charges"],
  ["Запросов за 30 дней","Requests in the last 30 days"],
  ["Успешно: ","Successful: "],
  ["Активных ключей","Active API keys"],
  ["Доступ к API","API access"],
  ["Динамика запросов","Request volume"],
  ["Последние 30 дней","Last 30 days"],
  ["Аналитика","Analytics"],
  ["Последние запросы","Recent requests"],
  ["Все запросы","All requests"],
  ["API-ключи","API keys"],
  ["Управление","Manage keys"],
  ["Название","Name"],
  ["Префикс","Prefix"],
  ["Статус","Status"],
  ["У вас пока нет API-ключей.","No API keys yet."],
  ["Фактические списания и объём запросов по моделям.","Actual charges and request volume by model."],
  ["Период","Period"],
  ["Запросов","Requests"],
  ["За выбранный период","For the selected period"],
  ["Списано","Charged"],
  ["Рублёвый биллинг","Billed in RUB"],
  ["Успешных","Successful"],
  ["Завершено без ошибки","Completed without error"],
  ["Неуспешных","Unsuccessful"],
  ["Ошибки и отмены","Errors and cancellations"],
  ["Объём запросов","Request volume"],
  ["Расходы","Spend"],
  ["Использование по моделям","Usage by model"],
  ["Модель","Model"],
  ["Расход","Spend"],
  ["Данных за этот период пока нет.","No data for this period."],
]);
function usageLabel(ru: string, english: boolean) {
  return english ? usageEn.get(ru) ?? ru : ru;
}
const countEn = new Intl.NumberFormat("en-GB");
const dayEn = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const timestampEn = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });
function usageCount(value: number, english: boolean) {
  return english ? countEn.format(value) : number(value);
}
function usageDay(value: string | undefined, english: boolean) {
  if (!value || !english) return value;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : dayEn.format(parsed);
}
function usageTimestamp(value: string | null, english: boolean) {
  if (!value || !english) return date(value);
  const parsed = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : value + "Z");
  return Number.isNaN(parsed.getTime()) ? "—" : timestampEn.format(parsed);
}
function UsageChart({ usage, metric, english = false }: { usage: Usage; metric: "requests" | "spent"; english?: boolean }) {
  const reduced = useReducedMotion();
  const byDate = new Map(usage.daily.map(row => [row.date, row]));
  const today = new Date(); today.setUTCHours(0,0,0,0);
  const days = Array.from({ length: usage.days }, (_, i) => {
    const d = new Date(today); d.setUTCDate(d.getUTCDate() - usage.days + 1 + i);
    const key = d.toISOString().slice(0,10);
    return byDate.get(key) ?? { date: key, requests: 0, spent: "0.00" };
  });
  const values = days.map(row => Math.max(0, Number(row[metric]) || 0)); // plotting only; monetary labels stay exact
  const max = Math.max(1, ...values);
  return <div>
    <div role="img" aria-label={metric === "requests" ? usageLabel("Запросы по дням", english) : usageLabel("Фактические списания по дням", english)} className="flex h-36 items-end gap-[2px] border-b border-cult-border sm:h-48 sm:gap-1">
      {days.map((row,i) => <div key={row.date} className="group relative flex h-full min-w-0 flex-1 items-end" title={usageDay(row.date, english) + ": " + (metric === "requests" ? (english ? usageCount(row.requests, true) : row.requests) : rub(row.spent))}>
        <motion.span initial={false} animate={{ height: Math.max(1.5, 100*values[i]/max)+"%" }} transition={{ duration: reduced ? 0 : .45 }}
          className={"w-full rounded-t-sm " + (values[i] ? "bg-acid/80 group-hover:bg-acid" : "bg-white/10")} />
      </div>)}</div>
    <div className="mt-3 flex justify-between font-mono text-[10px] text-cult-muted"><span>{usageDay(days[0]?.date, english)}</span><span>{usageDay(days.at(-1)?.date, english)}</span></div>
    <details className="mt-5 text-xs text-cult-muted"><summary className="cursor-pointer">{usageLabel("Данные по дням", english)}</summary>
      <ul className="mt-3 grid gap-2 sm:grid-cols-2">{days.map(row => <li key={row.date}>{usageDay(row.date, english)}: {metric === "requests" ? (english ? usageCount(row.requests, true) : row.requests) : rub(row.spent)}</li>)}</ul>
    </details>
  </div>;
}
function Pagination({ data, section, params, english = false }: { data: Paged; section: "logs" | "ledger" | "invoices" | "referrals" | "notifications"; params: Record<string,string>; english?: boolean }) {
  const last = Math.max(1, Math.ceil(data.total/data.pageSize));
  return <nav aria-label={english?"Pages":"Страницы"} className="mt-5 flex flex-wrap items-center justify-between gap-3 text-xs text-cult-muted">
    <span>{english ? `Total: \${number(data.total)} · Page \${data.page} of \${last}` : `Всего: \${number(data.total)} · Страница \${data.page} из \${last}`}</span><div className="flex gap-2">
      {data.page > 1 && <Link href={workspaceHref(section,{...params,page:String(data.page-1)})}><ChevronLeft size={16}/>{english?"Previous":"Назад"}</Link>}
      {data.page < last && <Link href={workspaceHref(section,{...params,page:String(data.page+1)})}>{english?"Next":"Далее"}<ChevronRight size={16}/></Link>}
    </div></nav>;
}

const primaryButton = "inline-flex min-h-11 items-center justify-center rounded-full bg-acid px-5 py-2 text-sm font-semibold text-cult-black disabled:opacity-50";
const labelClass = "block min-w-0 text-xs text-cult-muted";
function ActionFields({ csrf, action }: {csrf: string; action: string}) {
  return <><input type="hidden" name="csrf" value={csrf}/><input type="hidden" name="action" value={action}/></>;
}
const notices: Record<string,string> = {
  updated:"Изменения сохранены",
  payment_unavailable:"Не удалось создать счёт. Проверьте раздел счетов или выберите другой способ оплаты.",
  payment_fx_unavailable:"Не удалось получить актуальный курс доллара. Повторите попытку позже.",
  payment_email_required:"Укажите email для чека.",
  payment_email_rejected:"Платёжный сервис не принял email. Укажите другой адрес.",
};
function Notice({ value, updatedText }: {value:string;updatedText?:string}) {
  const message = value === "updated" && updatedText
    ? updatedText : Object.prototype.hasOwnProperty.call(notices,value) ? notices[value] : undefined;
  return message ? <p role={value==="updated"?"status":"alert"} className={"rounded-xl border border-cult-border p-4 text-sm "+(value==="updated"?"text-acid":"text-red-300")}>{message}</p> : null;
}
const keyCopy = {
  ru: {
    title: "API-ключи",
    description: "Отдельные ключи для интеграций и настройка webhook.",
    created: "API-ключ создан",
    createTitle: "Создать новый ключ",
    once: "Полное значение показывается только один раз. Сохраните его в менеджере секретов.",
    copied: "Скопировано",
    copy: "Копировать ключ",
    done: "Готово",
    name: "Название ключа",
    creating: "Создаём…",
    create: "Создать ключ",
    list: "Ваши ключи",
    active: "Активен",
    disabled: "Отключён",
    notConfigured: "Не настроен",
    configure: "Настроить webhook",
    signingSecret: "Секрет подписи (новый, необязательно)",
    saveWebhook: "Сохранить webhook",
    revokeConfirm: "Отозвать этот API-ключ? Это действие необратимо.",
    revoke: "Отозвать",
    empty: "Создайте первый API-ключ.",
    createError: "Не удалось получить новый ключ. Проверьте список ключей перед повторной попыткой.",
    copyError: "Не удалось скопировать. Выделите ключ вручную.",
    updated: "Изменения сохранены",
    activeCount: (count:number) => `${count} активных`,
  },
  en: {
    title: "API keys",
    description: "Separate keys for integrations and webhook configuration.",
    created: "API key created",
    createTitle: "Create a new key",
    once: "The full key is shown once. Save it in your secrets manager.",
    copied: "Copied",
    copy: "Copy key",
    done: "Done",
    name: "Key name",
    creating: "Creating…",
    create: "Create key",
    list: "Your keys",
    active: "Active",
    disabled: "Disabled",
    notConfigured: "Not configured",
    configure: "Configure webhook",
    signingSecret: "Signing secret (new, optional)",
    saveWebhook: "Save webhook",
    revokeConfirm: "Revoke this API key? This cannot be undone.",
    revoke: "Revoke",
    empty: "Create your first API key.",
    createError: "Could not retrieve the new key. Check your key list before retrying.",
    copyError: "Could not copy the key. Select and copy it manually.",
    updated: "Changes saved",
    activeCount: (count:number) => `${count} active`,
  },
};
function KeysView({data,english}:{data:KeysData;english:boolean}) {
  const copyText = keyCopy[english ? "en" : "ru"];
  const [secret,setSecret] = useState<string|null>(null);
  const [pending,setPending] = useState(false);
  const [error,setError] = useState<"createError"|"copyError"|null>(null);
  const [copied,setCopied] = useState(false);
  const busy = useRef(false);
  async function create(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy.current || secret) return;
    busy.current=true; setPending(true); setError(null);
    const body = new URLSearchParams();
    for (const [key,value] of new FormData(event.currentTarget).entries()) if (typeof value === "string") body.set(key,value);
    try {
      const response = await fetch("/cabinet/action",{method:"POST",body,credentials:"same-origin",cache:"no-store",headers:{Accept:"application/json"}});
      if (!response.ok) throw Error("create failed");
      const result = await response.json() as {apiKey?:string};
      if (!result.apiKey) throw Error("invalid response");
      setSecret(result.apiKey);
    } catch {
      setError("createError");
    } finally {busy.current=false;setPending(false);}
  }
  async function copy() {
    if (!secret) return;
    try { await navigator.clipboard.writeText(secret); setCopied(true); }
    catch { setError("copyError"); }
  }
  return <div className="space-y-5">
    <Heading title={copyText.title} description={copyText.description}/>
    <Notice value={data.notice} updatedText={copyText.updated}/>
    <Panel title={secret?copyText.created:copyText.createTitle} subtitle={copyText.once}>
      {secret ? <div className="space-y-4">
        <code data-native-cursor className="block select-all break-all border border-cult-border p-4 text-sm" data-testid="new-api-key">{secret}</code>
        <div className="flex flex-wrap gap-3"><button className={primaryButton} type="button" onClick={()=>void copy()}>{copied?copyText.copied:copyText.copy}</button>
        <button className={button} type="button" onClick={()=>{setSecret(null);navigateCabinet(workspaceHref("keys", english ? {lang:"en"} : {}), true);}}>{copyText.done}</button></div>
      </div> : <form onSubmit={create} className="flex flex-wrap items-end gap-3">
        <ActionFields csrf={data.csrf} action="create_key"/>
        <label className={labelClass+" flex-1 basis-52"}>{copyText.name}<input className={field+" mt-2"} name="name" minLength={2} maxLength={120} required placeholder="Production backend"/></label>
        <button className={primaryButton} disabled={pending}>{pending?copyText.creating:copyText.create}</button>
      </form>}
      {error && <p role="alert" className="mt-4 text-sm text-red-300">{copyText[error]}</p>}
    </Panel>
    <Panel title={copyText.list} subtitle={copyText.activeCount(data.keys.filter(key=>key.active).length)}>
      {data.keys.length ? <div className="grid gap-3 xl:grid-cols-2">{data.keys.map(key=><article key={key.id} className="min-w-0 rounded-xl border border-cult-border p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap justify-between gap-2"><h3 className="min-w-0 break-words font-medium">{key.name}</h3><span className={key.active?"text-sm text-acid":"text-sm text-cult-muted"}>{key.active?copyText.active:copyText.disabled}</span></div>
        <p className="break-all font-mono text-sm">{key.prefix}••••••</p><p className="text-xs text-cult-muted">{date(key.createdAt)} UTC</p>
        <p className="break-all text-xs text-cult-muted">Webhook: {key.webhookUrl||copyText.notConfigured}</p>
        {key.active && <><details className="border-t border-cult-border pt-3"><summary className="cursor-pointer text-sm text-acid">{copyText.configure}</summary>
          <form action="/cabinet/action" method="post" className="mt-4 space-y-4"><ActionFields csrf={data.csrf} action="set_webhook"/><input type="hidden" name="key_id" value={key.id}/>
          <label className={labelClass}>HTTPS webhook URL<input className={field+" mt-2"} type="url" name="webhook_url" defaultValue={key.webhookUrl} maxLength={2048} placeholder="https://example.com/webhook"/></label>
          <label className={labelClass}>{copyText.signingSecret}<input className={field+" mt-2"} type="password" name="webhook_secret" minLength={16} maxLength={4096} autoComplete="new-password"/></label>
          <button className={button}>{copyText.saveWebhook}</button></form></details>
          <form action="/cabinet/action" method="post" onSubmit={event=>{if(!window.confirm(copyText.revokeConfirm))event.preventDefault();}}>
            <ActionFields csrf={data.csrf} action="revoke_key"/><input type="hidden" name="key_id" value={key.id}/><button className={button+" text-red-300"}>{copyText.revoke}</button></form></>}
      </article>)}</div>:<Empty>{copyText.empty}</Empty>}
    </Panel>
  </div>;
}
function SettingsView({data,english=false}:{data:SettingsData;english?:boolean}) {
  const label = (ru: string, en: string) => english ? en : ru;
  return <div className="space-y-5">
    <Heading title={label("Настройки","Settings")} description={label("Данные организации, платёжная информация и безопасность.","Organization, billing and session security.")}/>
    <Notice value={data.notice}/>
    <Panel title={label("Профиль организации","Organization profile")}>
      <dl className="grid gap-5 sm:grid-cols-2">{[[label("Компания","Company"),data.company],[label("Проект","Project"),data.project],["Partner ID",data.partnerId],["Telegram ID",data.telegramId||label("Не подключён","Not linked")]].map(([label,value])=>
        <div key={label} className="min-w-0"><dt className="text-xs text-cult-muted">{label}</dt><dd className="mt-2 break-all text-sm">{value}</dd></div>)}</dl>
    </Panel>
    <Panel title={label("Платёжные данные","Billing details")} subtitle={label("Адрес для чеков и уведомлений о пополнении.","Email address for receipts and top-up notifications.")}>
      <form method="post" action="/cabinet/action" className="flex flex-wrap items-end gap-3"><ActionFields csrf={data.csrf} action="update_email"/>
        <label className={labelClass+" flex-1 basis-52"}>{label("Email для чеков","Receipt email")}<input className={field+" mt-2"} type="email" name="buyer_email" defaultValue={data.paymentEmail} maxLength={320} autoComplete="email"/></label>
        <button className={primaryButton}>{label("Сохранить","Save")}</button></form>
    </Panel>
    <Panel title={label("Безопасность","Security")} subtitle={label("Сеанс хранится на сервере и может быть закрыт в любой момент.","Your session is stored server-side and can be ended at any time.")}>
      <div className="space-y-4">{data.yandexLinked?<p className="text-sm text-acid">{label("Яндекс ID подключён.","Yandex ID is linked.")}</p>:data.yandexAvailable?<><p className="text-sm text-cult-muted">{label("Перед подключением Яндекс ID войдите заново через Telegram (не более 5 минут назад).","Before linking Yandex ID, sign in again with Telegram (within five minutes).")}</p>
        <form method="post" action="/cabinet/yandex/start"><input type="hidden" name="csrf" value={data.csrf}/><input type="hidden" name="mode" value="link"/><button className={button}>{label("Подключить Яндекс ID","Link Yandex ID")}</button></form></>:null}
        {data.githubLinked?<p className="text-sm text-acid">{label("GitHub подключён.","GitHub is linked.")}</p>:data.githubAvailable?<><p className="text-sm text-cult-muted">{label("Перед подключением GitHub заново войдите в этот аккаунт (не более 5 минут назад).","Before linking GitHub, sign in again to this account (within five minutes).")}</p>
        <form method="post" action="/cabinet/github/start"><input type="hidden" name="csrf" value={data.csrf}/><input type="hidden" name="mode" value="link"/><button className={button}>{label("Подключить GitHub","Link GitHub")}</button></form></>:null}
        <form method="post" action="/cabinet/logout"><input type="hidden" name="csrf" value={data.csrf}/><button className={button}>{label("Выйти из аккаунта","Sign out")}</button></form></div>
    </Panel>
  </div>;
}
const paymentCopy = (english: boolean, ru: string, en: string) => english ? en : ru;
const paymentStatusEn: Record<string, string> = {
  active: "Awaiting payment", creating: "Creating", paid: "Paid", credited: "Credited", cancelled: "Cancelled",
  expired: "Expired", refunded: "Refunded", partially_refunded: "Partially refunded",
  paid_waiting_credit: "Awaiting credit", creation_unknown: "Pending confirmation",
};
const paymentStatus = (status: string, english: boolean) =>
  (english ? paymentStatusEn[status] : undefined) ?? statuses[status] ?? status;

function InvoiceRows({rows,csrf,allowCancel=false,english=false}:{rows:Invoice[];csrf:string;allowCancel?:boolean;english?:boolean}) {
  return rows.length?<Table headers={english ? ["Invoice / UTC date","Payment method","Amount","Status","Actions"] : ["Счёт / дата UTC","Способ оплаты","Сумма","Статус","Действия"]}>{rows.map(row=><tr key={row.id}>
    <td className={cell}><p className="font-mono text-xs">{row.id.slice(0,8)}…</p><p className="mt-1 whitespace-nowrap text-xs text-cult-muted">{date(row.createdAt)}</p></td>
    <td className={cell}>{row.method}</td><td className={cell}><p className="whitespace-nowrap font-medium">{rub(row.amount)}</p><p className="mt-1 whitespace-nowrap text-xs text-cult-muted">{paymentCopy(english, "К оплате: ", "Checkout amount: ")}{row.checkout||paymentCopy(english, "Уточняется", "Pending confirmation")}</p></td>
    <td className={cell}><Status value={row.status} display={paymentStatus(row.status, english)}/></td><td className={cell}><div className="space-y-2">
      {row.url&&<a href={row.url} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-1 text-acid">{paymentCopy(english, "Оплатить ", "Pay ")}<ArrowUpRight size={14}/></a>}
      {allowCancel&&row.canCancel&&<form action="/cabinet/action" method="post" onSubmit={event=>{if(!window.confirm(paymentCopy(english, "Отменить этот счёт?", "Cancel this invoice?")))event.preventDefault();}}><ActionFields csrf={csrf} action="cancel_invoice"/><input type="hidden" name="payment_id" value={row.id}/><button className={button+" text-red-300"}>{paymentCopy(english, "Отменить", "Cancel")}</button></form>}
    </div></td></tr>)}</Table>:<Empty>{paymentCopy(english, "Счетов пока нет.", "No invoices yet.")}</Empty>;
}
function CreditsView({data,english=false}:{data:CreditsData;english?:boolean}) {
  const [pending,setPending]=useState(false);
  return <div className="space-y-5">
    <Heading title={paymentCopy(english, "Баланс и пополнение", "Balance and top-up")} description={paymentCopy(english, "Зачисление выполняется после подтверждения оплаты.", "Funds are credited after payment is confirmed.")}/>
    <Notice value={data.notice}/>
    <Metrics items={[{label:"Баланс",value:data.balanceDisplay,note:"Доступные средства"},{label:"Кредитный лимит",value:data.creditLimit,note:"Установлен администратором"},{label:"Доступно",value:data.availableBalance,note:"Баланс + кредитный лимит"}]}/>
    <Panel title={paymentCopy(english, "Пополнить баланс", "Top up balance")} subtitle={paymentCopy(english, "После создания счёта вы будете перенаправлены на страницу оплаты.", "After creating an invoice, you’ll be redirected to checkout.")}>
      <form method="post" action="/cabinet/action" className="grid gap-4 sm:grid-cols-2" onSubmit={event=>{if(pending)event.preventDefault();else setPending(true);}}>
        <ActionFields csrf={data.csrf} action="create_invoice"/><input type="hidden" name="idempotency_key" value={data.idempotencyKey}/>
        <label className={labelClass}>{paymentCopy(english, "Сумма, ₽", "Amount, ₽")}<input className={field+" mt-2"} type="number" name="requested_rub" min={1000} step={1} defaultValue={1000} required/></label>
        <label className={labelClass}>{paymentCopy(english, "Способ оплаты", "Payment method")}<select className={field+" mt-2"} name="payment_method" defaultValue={data.defaultMethod} disabled={!data.methods.length} required>{data.methods.length?data.methods.map(method=><option key={method.id} value={method.id}>{method.label}</option>):<option value="">{paymentCopy(english, "Нет доступных способов", "No available methods")}</option>}</select></label>
        <label className={labelClass}>{paymentCopy(english, "Email для чека", "Receipt email")}<input className={field+" mt-2"} type="email" name="buyer_email" defaultValue={data.paymentEmail} autoComplete="email" maxLength={320}/></label>
        <div className="flex items-end"><button className={primaryButton+" w-full"} disabled={pending||!data.methods.length}>{pending?paymentCopy(english, "Создаём счёт…", "Creating invoice…"):paymentCopy(english, "Создать счёт", "Create invoice")}</button></div>
      </form>
      {!data.methods.length&&<p role="alert" className="mt-4 text-sm text-red-300">{paymentCopy(english, "Платёжные способы временно недоступны.", "Payment methods are temporarily unavailable.")}</p>}
    </Panel>
    <Panel title={paymentCopy(english, "Недавние счета", "Recent invoices")} action={<Link href={workspaceHref("invoices")}>{paymentCopy(english, "Все счета ", "All invoices ")}<ArrowUpRight size={14}/></Link>}><InvoiceRows english={english} rows={data.rows} csrf={data.csrf}/></Panel>
  </div>;
}
function InvoicesView({data,english=false}:{data:InvoicesData;english?:boolean}) {
  return <div className="space-y-5">
    <Heading title={paymentCopy(english, "Счета", "Invoices")} description={paymentCopy(english, "История выставления счетов и зачисления средств.", "Track invoices and when funds are credited.")}><Link primary href={workspaceHref("credits")}>{paymentCopy(english, "Новый счёт ", "New invoice ")}<ArrowUpRight size={14}/></Link></Heading>
    <Notice value={data.notice}/>
    <Panel title={paymentCopy(english, "История счетов", "Invoice history")} action={<Link href="/cabinet/export/invoices"><ArrowDownToLine size={15}/>CSV</Link>}>
      <form method="get" action="/cabinet-ui/" className="mb-5 flex flex-wrap items-end gap-3"><input type="hidden" name="section" value="invoices"/>
        <label className={labelClass+" flex-1 max-w-xs"}>{paymentCopy(english, "Статус", "Status")}<select name="status" defaultValue={data.status} className={field+" mt-2"}><option value="">{paymentCopy(english, "Все", "All")}</option>{["creating","active","paid","credited","expired","refunded","cancelled"].map(status=><option key={status} value={status}>{paymentStatus(status, english)}</option>)}</select></label><button className={button}>{paymentCopy(english, "Фильтровать", "Filter")}</button></form>
      <InvoiceRows english={english} rows={data.rows} csrf={data.csrf} allowCancel/><Pagination data={data} section="invoices" params={{status:data.status}}/>
    </Panel>
  </div>;
}
function ReferralsView({data,english}:{data:ReferralsData;english:boolean}) {
  const [copyState,setCopyState]=useState("");
  const primaryLink=data.webLink||data.link;
  const t=(ru:string,en:string)=>english?en:ru;
  const kinds: Record<string,string>={
    api_topup:t("Пополнения API","API deposits"),
    development_order:t("Оплаченные проекты","Paid projects"),
    api_topup_refund:t("Возвраты","Refunds"),
  };
  const proposal = t(
    "Для бота или сервиса можно подключить единый API для текста, изображений и видео с расчётами в рублях. Моя партнёрская ссылка",
    "Build a bot or service with one API for text, images and video, billed in RUB. My referral link"
  )+" · "+primaryLink;
  async function copy(value:string) {
    try {await navigator.clipboard.writeText(value);setCopyState(t("Скопировано","Copied"));}
    catch {setCopyState(t("Выделите текст вручную.","Select the text manually."));}
  }
  return <div className="space-y-5">
    <Heading title={t("Партнёрская программа","Referral program")} description={t("Вознаграждение учитывается отдельно от API-баланса.","Referral rewards are separate from API credit.")}>
      <Link href={english?"/partners?lang=en#estimate":"/partners#estimate"}>{t("Условия и расчёт","Terms and calculator")} <ArrowUpRight size={14}/></Link>
    </Heading>
    <Metrics items={[
      {label:t("Приглашено","Invited"),value:number(data.invited),note:t("Закреплённые рефералы","Linked referrals")},
      {label:t("Начислено","Earned"),value:data.earned,note:t("С учётом корректировок","After adjustments")},
      {label:kinds.api_topup,value:data.topupRate,note:t("Пожизненно","Lifetime")},
      {label:kinds.development_order,value:data.developmentRate,note:t("После полной оплаты","After full payment")}
    ]}/>
    <Panel title={t("Ваша партнёрская ссылка","Your referral link")} subtitle={data.webLink?t("Регистрация без Telegram.","Web signup is available."):t("Привязка при первом посещении бота.","Binding on first bot visit.")}>
      {primaryLink?<div className="space-y-3">
        <code className="block select-all break-all border border-cult-border p-4 text-sm" data-native-cursor>{primaryLink}</code>
        <button className={primaryButton} onClick={()=>void copy(primaryLink)}>{t("Копировать ссылку","Copy link")}</button>
        <details><summary className="cursor-pointer">{t("Текст рекомендации","Referral message")}</summary>
          <p className="my-3 break-words">{proposal}</p>
          <button className={button} onClick={()=>void copy(proposal)}>{t("Копировать текст","Copy message")}</button>
        </details><p role="status" className="text-sm text-cult-muted">{copyState}</p>
      </div>:<p>{t("Ссылка временно недоступна","Link unavailable")} · <code>{data.code}</code></p>}
      {data.webLink&&data.link?<div className="space-y-3"><code className="block select-all break-all p-4 text-sm" data-native-cursor>{data.link}</code><button className={button} onClick={()=>void copy(data.link)}>{t("Копировать ссылку для Telegram","Copy Telegram link")}</button></div>:null}
    </Panel>
    <Panel title={t("История начислений","Reward history")} subtitle={t("За всё время · UTC","All time · UTC")}>
      <div className="mb-5 flex flex-wrap gap-3">
        {["",...Object.keys(kinds)].map(key=>{
          const total=data.totals?.[key];
          return <Link key={key} href={workspaceHref("referrals",{type:key,lang:english?"en":"ru"})}>
            {kinds[key]||t("Все","All")}{total?" · "+total.events+" · "+rub(total.amount):""}
          </Link>;
        })}
      </div>
      {data.rows.length?<Table headers={english?["Date","Event","Base","Rate","Reward","Status"]:["Дата","Операция","База","Ставка","Сумма","Статус"]}>{data.rows.map(row=><tr key={row.id}><td className={cell+" whitespace-nowrap"}>{date(row.createdAt)}</td><td className={cell}>{kinds[row.kindCode]||row.kind}</td><td className={cell+" whitespace-nowrap"}>{rub(row.base)}</td><td className={cell}>{row.rate}</td><td className={cell+" whitespace-nowrap"}>{rub(row.amount)}</td><td className={cell+(row.adjustment?" text-red-300":" text-acid")}>{row.adjustment?t("Корректировка","Adjustment"):t("Начислено","Credited")}</td></tr>)}</Table>:<Empty>{t("Нет начислений в выбранной категории.","No rewards in this category.")}</Empty>}
      <Pagination data={data} section="referrals" params={{type:data.type,lang:english?"en":"ru"}} english={english}/>
    </Panel>
    <p className="text-xs leading-relaxed text-cult-muted">{t("По вопросам получения вознаграждения обратитесь в Telegram-поддержку.","Contact Telegram support about payouts.")}</p>
  </div>;
}
function NotificationsView({data}:{data:NotificationsData}) {
  return <div className="space-y-5">
    <Heading title="Уведомления" description="Новости, обновления и важные сообщения от Нейроныч API."/>
    {data.rows.length?data.rows.map(message=><article key={message.id} className="min-w-0 space-y-4 rounded-2xl border border-cult-border bg-cult-panel p-5 sm:p-7">
      <div className="flex flex-wrap items-center gap-3 text-xs text-cult-muted"><span className={message.read?"":"text-acid"}>{message.read?"Прочитано":"Новое"}</span><span>{date(message.publishedAt)} UTC</span>{message.test&&<span>Тестовая публикация</span>}</div>
      <h2 className="break-words font-serif text-3xl">{message.title}</h2>
      <BroadcastContent message={message} />
      <div className="flex flex-wrap gap-3">{message.button&&<a href={message.button.url} className={primaryButton} target="_blank" rel="noopener noreferrer">{message.button.label}</a>}
        {!message.read&&<form method="post" action={"/cabinet/broadcast-read/"+encodeURIComponent(message.id)}><input type="hidden" name="csrf" value={data.csrf}/><button className={button}>Отметить прочитанным</button></form>}</div>
    </article>):<Panel title="Входящие"><Empty>Пока нет уведомлений.</Empty></Panel>}
    <Pagination data={data} section="notifications" params={{}}/>
  </div>;
}
export default function Workspace({ data, english = false }: { data: WorkspaceData; english?: boolean }) {
  if (data.section === "playground") return <PlaygroundView csrf={data.csrf} selectedModel={data.modelId} initialGeneration={data.generationId} scope={data.scope} english={english}/>;
  if (data.section === "referrals") return <ReferralsView data={data} english={english}/>;
  if (data.section === "notifications") return <NotificationsView data={data}/>;
  if (data.section === "keys") return <KeysView data={data} english={english}/>;
  if (data.section === "settings") return <SettingsView data={data} english={english}/>;
  if (data.section === "credits") return <CreditsView data={data} english={english}/>;
  if (data.section === "invoices") return <InvoicesView data={data} english={english}/>;
  const label = (ru: string) => usageLabel(ru, english);
  const usageLocale = requestLocale(english);
  if (data.section === "overview") return <div className="space-y-5">
    <Heading title={label("Обзор использования")} description={label("Запросы, расходы и доступ к API в одном рабочем пространстве.")}><Link primary href={workspaceHref("keys",usageLocale)}>{label("Создать API-ключ")} <ArrowUpRight size={15}/></Link></Heading>
    <Metrics items={[
      {label:label("Доступный баланс"),value:data.availableBalance,note:label("С учётом кредитного лимита")},
      {label:label("Расход за 30 дней"),value:rub(data.usage.spent),note:label("Фактические списания")},
      {label:label("Запросов за 30 дней"),value:usageCount(data.usage.requests,english),note:label("Успешно: ")+usageCount(data.usage.completed,english)},
      {label:label("Активных ключей"),value:usageCount(data.activeKeys,english),note:label("Доступ к API")},
    ]}/>
    <Panel title={label("Динамика запросов")} subtitle={label("Последние 30 дней")} action={<Link href={workspaceHref("activity",usageLocale)}>{label("Аналитика")} <ArrowUpRight size={14}/></Link>}><UsageChart english={english} usage={data.usage} metric="requests"/></Panel>
    <Panel title={label("Последние запросы")} action={<Link href={workspaceHref("logs",usageLocale)}>{label("Все запросы")} <ArrowUpRight size={14}/></Link>}><Requests rows={data.recent} english={english} localizeDates/></Panel>
    <Panel title={label("API-ключи")} action={<Link href={workspaceHref("keys",usageLocale)}>{label("Управление")} <ArrowUpRight size={14}/></Link>}>
      {data.keys.length ? <Table ariaLabel={english?label("API-ключи"):undefined} headers={[label("Название"),label("Префикс"),label("Статус")]}>{data.keys.map((key,i) => <tr key={key.prefix+i}><td className={cell}>{key.name}</td><td className={cell+" font-mono"}>{key.prefix}••••</td><td className={cell}><Status value={key.active?"completed":"cancelled"} display={english?(key.active?"Active":"Disabled"):undefined}/></td></tr>)}</Table> : <Empty>{label("У вас пока нет API-ключей.")}</Empty>}
    </Panel></div>;
  if (data.section === "activity") return <div className="space-y-5">
    <Heading title={label("Аналитика")} description={label("Фактические списания и объём запросов по моделям.")}><div className="flex flex-wrap gap-2" aria-label={label("Период")}>{[7,30,90].map(days=><a key={days} href={workspaceHref("activity",{days:String(days),...usageLocale})} aria-current={days===data.usage.days?"page":undefined} className={days===data.usage.days ? "rounded-full bg-acid px-4 py-3 text-xs font-bold text-cult-black":button}>{days} {english?"days":"дней"}</a>)}</div></Heading>
    <Metrics items={[{label:label("Запросов"),value:usageCount(data.usage.requests,english),note:label("За выбранный период")},{label:label("Списано"),value:rub(data.usage.spent),note:label("Рублёвый биллинг")},{label:label("Успешных"),value:usageCount(data.usage.completed,english),note:label("Завершено без ошибки")},{label:label("Неуспешных"),value:usageCount(data.usage.failed,english),note:label("Ошибки и отмены")}]}/>
    <div className="grid gap-5 xl:grid-cols-2"><Panel title={label("Объём запросов")}><UsageChart english={english} usage={data.usage} metric="requests"/></Panel><Panel title={label("Расходы")}><UsageChart english={english} usage={data.usage} metric="spent"/></Panel></div>
    <Panel title={label("Использование по моделям")} action={<Link href="/cabinet/export/logs"><ArrowDownToLine size={15}/>CSV</Link>}>
      {data.usage.models.length ? <Table ariaLabel={english?label("Использование по моделям"):undefined} headers={[label("Модель"),label("Запросов"),label("Расход")]}>{data.usage.models.map(row=><tr key={row.model}><td className={cell}>{row.model}</td><td className={cell}>{usageCount(row.requests,english)}</td><td className={cell}>{rub(row.spent)}</td></tr>)}</Table>:<Empty>{label("Данных за этот период пока нет.")}</Empty>}</Panel></div>;
  if (data.section === "models") return <div className="space-y-5">
    <Heading title="Модели и тарифы" description="Модели, доступные вашему аккаунту. Все тарифы показаны в рублях."><Link href="/cabinet-ui/">Документация API <ArrowUpRight size={14}/></Link></Heading>
    <Panel title="Каталог моделей" subtitle="Фактические списания отображаются в журнале запросов.">
      <form method="get" action="/cabinet-ui/" className="mb-6 flex flex-wrap items-end gap-3"><input type="hidden" name="section" value="models"/>
        <label className="min-w-0 flex-1 basis-44 text-xs text-cult-muted">Поиск по модели<input className={field+" mt-2"} name="q" type="search" defaultValue={data.search} maxLength={80} placeholder="Найти модель…"/></label>
        <button className={button} type="submit">Найти</button><Link href={workspaceHref("models")}>Сбросить</Link>
      </form>
      {data.models.length ? <div className="grid gap-3 xl:grid-cols-2">{data.models.map(model =>
        <article key={model.id} className="min-w-0 rounded-xl border border-cult-border p-4 sm:p-5">
          <div className="mb-4 flex flex-wrap items-start justify-between gap-2"><div className="min-w-0">
            <h3 className="break-words text-lg font-medium">{model.name}</h3>
            <p className="mt-1 break-all font-mono text-xs text-cult-muted">{model.id}</p></div>
            <span className="rounded-full border border-cult-border px-3 py-1 text-xs text-cult-muted">{model.category}</span>
          </div>
          <ul className="divide-y divide-cult-border">{model.tariffs.map((tariff,index)=>
            <li key={index} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-3 text-sm">
              <span className="min-w-0 break-words text-cult-muted">{tariff.label}</span>
              <span className="min-w-0 break-words"><strong className="font-medium tabular-nums text-acid">{tariff.price}</strong> <span className="text-xs text-cult-muted">{tariff.unit}</span></span>
            </li>)}</ul>
        </article>)}</div> : <Empty>Доступных моделей по запросу не найдено.</Empty>}
    </Panel></div>;
  if (data.section === "logs") {
    const copy = requestCopy(english);
    const locale = requestLocale(english);
    return <div className="space-y-5">
    <Heading title={copy.title} description={copy.description}><Link href="/cabinet/export/logs"><ArrowDownToLine size={15}/>{copy.exportCsv}</Link></Heading>
    {data.detail && <Panel title={copy.request+" "+data.detail.id.slice(0,8)+"…"} subtitle={data.detail.model+" · "+data.detail.mode} action={<Link href={workspaceHref("logs", locale)}>{copy.close}</Link>}>
      <div className="flex flex-wrap gap-5"><Status value={data.detail.status} display={requestStatus(data.detail.status, english)}/><span>{copy.resolution}: {data.detail.resolution??"—"}</span><span>{copy.duration}: {data.detail.duration??"—"} {copy.seconds}</span><span>{copy.charged}: {rub(data.detail.amount)}</span></div>
      <pre data-native-cursor data-lenis-prevent className="my-5 max-h-80 overflow-auto whitespace-pre-wrap break-words border border-cult-border p-4 text-xs">{data.detail.prompt}</pre>
      <p className="mb-4 text-xs text-cult-muted">{copy.created}: {date(data.detail.createdAt)} · {copy.finished}: {date(data.detail.finalizedAt)} UTC</p>
      <Link href={"/cabinet?"+new URLSearchParams({section:"playground",generation_id:data.detail.id,...locale})}>{copy.result} <ArrowUpRight size={14}/></Link></Panel>}
    <Panel title={copy.history}>
      <form method="get" action="/cabinet-ui/" className="mb-5 flex flex-wrap items-end gap-3"><input type="hidden" name="section" value="logs"/>{english && <input type="hidden" name="lang" value="en"/>}
        <label className="min-w-0 flex-1 basis-44 text-xs text-cult-muted">Model ID<input className={field+" mt-2"} name="model" type="search" defaultValue={data.model} maxLength={80}/></label>
        <label className="min-w-0 flex-1 basis-36 text-xs text-cult-muted">{copy.status}<select className={field+" mt-2"} name="status" defaultValue={data.status}><option value="">{copy.any}</option>{["queued","submitting","processing","completed","failed","cancelled"].map(v=><option key={v} value={v}>{requestStatus(v, english) ?? statuses[v]}</option>)}</select></label>
        <button className={button} type="submit">{copy.apply}</button><Link href={workspaceHref("logs", locale)}>{copy.clear}</Link></form>
      <Requests rows={data.rows} english={english}/><Pagination data={data} section="logs" params={{status:data.status,model:data.model,...locale}} english={english}/></Panel></div>;
  }
  return <div className="space-y-5"><Heading title="Операции по балансу" description="История списаний, пополнений, возвратов и корректировок."><Link href="/cabinet/export/ledger"><ArrowDownToLine size={15}/>Экспорт CSV</Link></Heading>
    <Panel title="История операций"><form action="/cabinet-ui/" method="get" className="mb-5 flex flex-wrap items-end gap-3"><input type="hidden" name="section" value="ledger"/>
      <label className="min-w-0 max-w-xs flex-1 basis-48 text-xs text-cult-muted">Тип операции<select className={field+" mt-2"} name="type" defaultValue={data.operation}><option value="">Все операции</option>{Object.entries(operations).map(([v,l])=><option value={v} key={v}>{l}</option>)}</select></label><button className={button}>Применить</button></form>
      {data.rows.length?<Table headers={["Дата UTC","Операция","Сумма","Баланс после"]}>{data.rows.map(row=><tr key={row.id}><td className={cell}>{date(row.createdAt)}</td><td className={cell}>{operations[row.type]??row.type}</td><td className={cell+" whitespace-nowrap font-medium "+(row.amount.startsWith("-")?"text-red-300":"text-acid")}>{rub(row.amount)}</td><td className={cell+" whitespace-nowrap"}>{rub(row.balance)}</td></tr>)}</Table>:<Empty>Операций ещё нет.</Empty>}
      <Pagination data={data} section="ledger" params={{type:data.operation}}/></Panel></div>;
}
