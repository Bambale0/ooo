"use client";

import type { ReactNode } from "react";
import { ArrowDownToLine, ArrowUpRight, ChevronLeft, ChevronRight } from "lucide-react";
import { motion, useReducedMotion } from "framer-motion";
import RevealText from "./RevealText";

export type WorkspaceSection = "overview" | "activity" | "logs" | "ledger" | "models";
type Generation = { id: string; model: string; status: string; amount: string | null; createdAt: string };
type Usage = { days: number; requests: number; completed: number; failed: number; spent: string;
  daily: { date: string; requests: number; spent: string }[];
  models: { model: string; requests: number; spent: string }[] };
type KeySummary = { name: string; prefix: string; active: boolean };
type Detail = Generation & { mode: string; resolution: string | null; duration: number | null;
  prompt: string; finalizedAt: string | null };
type Ledger = { id: string; createdAt: string; type: string; amount: string; balance: string };
type TariffModel = { id: string; name: string; category: string; tariffs: { label: string; price: string; unit: string }[] };
type Shared = { docsUrl: string; balanceDisplay: string };
type Paged = { total: number; page: number; pageSize: number };
export type WorkspaceData = Shared & (
  { section: "overview"; usage: Usage; availableBalance: string; activeKeys: number; recent: Generation[]; keys: KeySummary[] }
  | { section: "activity"; usage: Usage }
  | { section: "models"; models: TariffModel[]; search: string }
  | (Paged & { section: "logs"; rows: Generation[]; detail: Detail | null; status: string; model: string })
  | (Paged & { section: "ledger"; rows: Ledger[]; operation: string })
);

export const WORKSPACE_SECTIONS = new Set<string>(["overview", "activity", "logs", "ledger", "models"]);
export function workspaceHref(section: WorkspaceSection, params: Record<string, string> = {}) {
  const query = new URLSearchParams({ section, ...params });
  return "/cabinet-ui/?" + query.toString();
}
const statuses: Record<string, string> = {
  queued: "В очереди", submitting: "Отправляется", processing: "В работе",
  completed: "Завершено", failed: "Ошибка", cancelled: "Отменено",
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
function Table({ headers, children }: { headers: string[]; children: ReactNode }) {
  return <div data-native-cursor data-lenis-prevent role="region" aria-label="Таблица данных" tabIndex={0} className="overflow-x-auto overscroll-contain">
    <table className="w-full min-w-[560px] border-collapse text-left text-sm">
      <thead><tr className="border-y border-cult-border text-xs text-cult-muted">{headers.map(h => <th className="px-3 py-3 font-medium" scope="col" key={h}>{h}</th>)}</tr></thead>
      <tbody className="divide-y divide-cult-border">{children}</tbody>
    </table></div>;
}
const cell = "px-3 py-3.5 align-middle";
function Status({ value }: { value: string }) {
  return <span className={"inline-flex items-center gap-2 whitespace-nowrap text-xs " + (value === "completed" ? "text-acid" : ["failed", "cancelled"].includes(value) ? "text-red-300" : "text-cult-muted")}>
    <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />{statuses[value] ?? value}</span>;
}
function Requests({ rows }: { rows: Generation[] }) {
  if (!rows.length) return <Empty>Запросов пока нет.</Empty>;
  return <Table headers={["ID запроса", "Модель", "Статус", "Списано", "Дата UTC"]}>
    {rows.map(row => <tr key={row.id} className="hover:bg-white/5">
      <td className={cell}><a className="font-mono text-xs text-acid underline-offset-4 hover:underline" href={workspaceHref("logs", { generation: row.id })} title={row.id}>{row.id.slice(0,8)}…</a></td>
      <td className={cell}>{row.model}</td><td className={cell}><Status value={row.status} /></td>
      <td className={cell+" whitespace-nowrap tabular-nums"}>{rub(row.amount)}</td><td className={cell+" whitespace-nowrap text-xs text-cult-muted"}>{date(row.createdAt)}</td>
    </tr>)}</Table>;
}
function UsageChart({ usage, metric }: { usage: Usage; metric: "requests" | "spent" }) {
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
    <div role="img" aria-label={metric === "requests" ? "Запросы по дням" : "Фактические списания по дням"} className="flex h-36 items-end gap-[2px] border-b border-cult-border sm:h-48 sm:gap-1">
      {days.map((row,i) => <div key={row.date} className="group relative flex h-full min-w-0 flex-1 items-end" title={row.date + ": " + (metric === "requests" ? row.requests : rub(row.spent))}>
        <motion.span initial={false} animate={{ height: Math.max(1.5, 100*values[i]/max)+"%" }} transition={{ duration: reduced ? 0 : .45 }}
          className={"w-full rounded-t-sm " + (values[i] ? "bg-acid/80 group-hover:bg-acid" : "bg-white/10")} />
      </div>)}</div>
    <div className="mt-3 flex justify-between font-mono text-[10px] text-cult-muted"><span>{days[0]?.date}</span><span>{days.at(-1)?.date}</span></div>
    <details className="mt-5 text-xs text-cult-muted"><summary className="cursor-pointer">Данные по дням</summary>
      <ul className="mt-3 grid gap-2 sm:grid-cols-2">{days.map(row => <li key={row.date}>{row.date}: {metric === "requests" ? row.requests : rub(row.spent)}</li>)}</ul>
    </details>
  </div>;
}
function Pagination({ data, section, params }: { data: Paged; section: "logs" | "ledger"; params: Record<string,string> }) {
  const last = Math.max(1, Math.ceil(data.total/data.pageSize));
  return <nav aria-label="Страницы" className="mt-5 flex flex-wrap items-center justify-between gap-3 text-xs text-cult-muted">
    <span>Всего: {number(data.total)} · Страница {data.page} из {last}</span><div className="flex gap-2">
      {data.page > 1 && <Link href={workspaceHref(section,{...params,page:String(data.page-1)})}><ChevronLeft size={16}/>Назад</Link>}
      {data.page < last && <Link href={workspaceHref(section,{...params,page:String(data.page+1)})}>Далее<ChevronRight size={16}/></Link>}
    </div></nav>;
}

export default function Workspace({ data }: { data: WorkspaceData }) {
  if (data.section === "overview") return <div className="space-y-5">
    <Heading title="Обзор использования" description="Запросы, расходы и доступ к API в одном рабочем пространстве."><Link primary href="/cabinet?section=keys">Создать API-ключ <ArrowUpRight size={15}/></Link></Heading>
    <Metrics items={[
      {label:"Доступный баланс",value:data.availableBalance,note:"С учётом кредитного лимита"},
      {label:"Расход за 30 дней",value:rub(data.usage.spent),note:"Фактические списания"},
      {label:"Запросов за 30 дней",value:number(data.usage.requests),note:"Успешно: "+number(data.usage.completed)},
      {label:"Активных ключей",value:number(data.activeKeys),note:"Доступ к API"},
    ]}/>
    <Panel title="Динамика запросов" subtitle="Последние 30 дней" action={<Link href={workspaceHref("activity")}>Аналитика <ArrowUpRight size={14}/></Link>}><UsageChart usage={data.usage} metric="requests"/></Panel>
    <Panel title="Последние запросы" action={<Link href={workspaceHref("logs")}>Все запросы <ArrowUpRight size={14}/></Link>}><Requests rows={data.recent}/></Panel>
    <Panel title="API-ключи" action={<Link href="/cabinet?section=keys">Управление <ArrowUpRight size={14}/></Link>}>
      {data.keys.length ? <Table headers={["Название","Префикс","Статус"]}>{data.keys.map((key,i) => <tr key={key.prefix+i}><td className={cell}>{key.name}</td><td className={cell+" font-mono"}>{key.prefix}••••</td><td className={cell}><Status value={key.active?"completed":"cancelled"}/></td></tr>)}</Table> : <Empty>У вас пока нет API-ключей.</Empty>}
    </Panel></div>;
  if (data.section === "activity") return <div className="space-y-5">
    <Heading title="Аналитика" description="Фактические списания и объём запросов по моделям."><div className="flex flex-wrap gap-2" aria-label="Период">{[7,30,90].map(days=><a key={days} href={workspaceHref("activity",{days:String(days)})} aria-current={days===data.usage.days?"page":undefined} className={days===data.usage.days ? "rounded-full bg-acid px-4 py-3 text-xs font-bold text-cult-black":button}>{days} дней</a>)}</div></Heading>
    <Metrics items={[{label:"Запросов",value:number(data.usage.requests),note:"За выбранный период"},{label:"Списано",value:rub(data.usage.spent),note:"Рублёвый биллинг"},{label:"Успешных",value:number(data.usage.completed),note:"Завершено без ошибки"},{label:"Неуспешных",value:number(data.usage.failed),note:"Ошибки и отмены"}]}/>
    <div className="grid gap-5 xl:grid-cols-2"><Panel title="Объём запросов"><UsageChart usage={data.usage} metric="requests"/></Panel><Panel title="Расходы"><UsageChart usage={data.usage} metric="spent"/></Panel></div>
    <Panel title="Использование по моделям" action={<Link href="/cabinet/export/logs"><ArrowDownToLine size={15}/>CSV</Link>}>
      {data.usage.models.length ? <Table headers={["Модель","Запросов","Расход"]}>{data.usage.models.map(row=><tr key={row.model}><td className={cell}>{row.model}</td><td className={cell}>{number(row.requests)}</td><td className={cell}>{rub(row.spent)}</td></tr>)}</Table>:<Empty>Данных за этот период пока нет.</Empty>}</Panel></div>;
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
  if (data.section === "logs") return <div className="space-y-5">
    <Heading title="Журнал запросов" description="История генераций, статусы задач и фактические списания."><Link href="/cabinet/export/logs"><ArrowDownToLine size={15}/>Экспорт CSV</Link></Heading>
    {data.detail && <Panel title={"Запрос "+data.detail.id.slice(0,8)+"…"} subtitle={data.detail.model+" · "+data.detail.mode} action={<Link href={workspaceHref("logs")}>Закрыть</Link>}>
      <div className="flex flex-wrap gap-5"><Status value={data.detail.status}/><span>Разрешение: {data.detail.resolution??"—"}</span><span>Длительность: {data.detail.duration??"—"} с</span><span>Списано: {rub(data.detail.amount)}</span></div>
      <pre data-native-cursor data-lenis-prevent className="my-5 max-h-80 overflow-auto whitespace-pre-wrap break-words border border-cult-border p-4 text-xs">{data.detail.prompt}</pre>
      <p className="mb-4 text-xs text-cult-muted">Создан: {date(data.detail.createdAt)} · Завершён: {date(data.detail.finalizedAt)} UTC</p>
      <Link href={"/cabinet?"+new URLSearchParams({section:"playground",generation_id:data.detail.id})}>Открыть в песочнице <ArrowUpRight size={14}/></Link></Panel>}
    <Panel title="История">
      <form method="get" action="/cabinet-ui/" className="mb-5 flex flex-wrap items-end gap-3"><input type="hidden" name="section" value="logs"/>
        <label className="min-w-0 flex-1 basis-44 text-xs text-cult-muted">Model ID<input className={field+" mt-2"} name="model" type="search" defaultValue={data.model} maxLength={80}/></label>
        <label className="min-w-0 flex-1 basis-36 text-xs text-cult-muted">Статус<select className={field+" mt-2"} name="status" defaultValue={data.status}><option value="">Любой статус</option>{Object.entries(statuses).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label>
        <button className={button} type="submit">Применить</button><Link href={workspaceHref("logs")}>Сбросить</Link></form>
      <Requests rows={data.rows}/><Pagination data={data} section="logs" params={{status:data.status,model:data.model}}/></Panel></div>;
  return <div className="space-y-5"><Heading title="Операции по балансу" description="История списаний, пополнений, возвратов и корректировок."><Link href="/cabinet/export/ledger"><ArrowDownToLine size={15}/>Экспорт CSV</Link></Heading>
    <Panel title="История операций"><form action="/cabinet-ui/" method="get" className="mb-5 flex flex-wrap items-end gap-3"><input type="hidden" name="section" value="ledger"/>
      <label className="min-w-0 max-w-xs flex-1 basis-48 text-xs text-cult-muted">Тип операции<select className={field+" mt-2"} name="type" defaultValue={data.operation}><option value="">Все операции</option>{Object.entries(operations).map(([v,l])=><option value={v} key={v}>{l}</option>)}</select></label><button className={button}>Применить</button></form>
      {data.rows.length?<Table headers={["Дата UTC","Операция","Сумма","Баланс после"]}>{data.rows.map(row=><tr key={row.id}><td className={cell}>{date(row.createdAt)}</td><td className={cell}>{operations[row.type]??row.type}</td><td className={cell+" whitespace-nowrap font-medium "+(row.amount.startsWith("-")?"text-red-300":"text-acid")}>{rub(row.amount)}</td><td className={cell+" whitespace-nowrap"}>{rub(row.balance)}</td></tr>)}</Table>:<Empty>Операций ещё нет.</Empty>}
      <Pagination data={data} section="ledger" params={{type:data.operation}}/></Panel></div>;
}
