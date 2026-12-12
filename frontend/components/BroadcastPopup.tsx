"use client";

import { useEffect, useRef } from "react";
import { ArrowDownToLine, X } from "lucide-react";

export type BroadcastMessage = {
  id: string;
  title: string;
  parts: { text: string; url?: string }[];
  publishedAt: string;
  read: boolean;
  test: boolean;
  button: { label: string; url: string } | null;
  attachments: { id: string; name: string; contentType: string }[];
};

export type BroadcastPopupData = BroadcastMessage & { csrf: string };

export function BroadcastContent({ message }: { message: BroadcastMessage }) {
  return <>
    <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
      {message.parts.map((part, index) => part.url
        ? <a key={index} href={part.url} className="break-all text-acid underline" target="_blank" rel="noopener noreferrer">{part.text}</a>
        : <span key={index}>{part.text}</span>)}
    </p>
    {!!message.attachments.length && <div className="grid gap-3">
      {message.attachments.map(item => {
        const url = "/cabinet/broadcast-files/" + encodeURIComponent(item.id);
        return <div key={item.id} className="min-w-0 overflow-hidden rounded-xl border border-cult-border p-3">
          {item.contentType.startsWith("image/")
            ? <a href={url}><img src={url} alt={item.name} loading="lazy" className="max-h-96 w-full object-contain" /></a>
            : item.contentType === "video/mp4"
              ? <video controls playsInline preload="none" aria-label={item.name} src={url} className="max-h-[45vh] w-full" />
              : <a href={url} className="inline-flex items-center gap-2 break-all text-sm text-acid"><ArrowDownToLine size={16} aria-hidden="true" />{item.name}</a>}
        </div>;
      })}
    </div>}
  </>;
}

export default function BroadcastPopup({ message, onClose, onRead }: {
  message: BroadcastPopupData;
  onClose: () => void;
  onRead: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const closed = useRef(false);
  const storageKey = "neironych:broadcast:dismissed:" + message.id;
  useEffect(() => {
    // Successful reads are persisted by the server; session storage additionally
    // avoids a repeat prompt if a dismissal request could not be delivered.
    try {
      if (sessionStorage.getItem(storageKey)) return;
    } catch { /* Storage is optional; the authenticated read remains authoritative. */ }
    const dialog = ref.current;
    if (!dialog || typeof dialog.showModal !== "function") return;
    dialog.showModal();
    return () => { if (dialog.open) dialog.close(); };
  }, [storageKey]);

  function dismiss() {
    if (closed.current) return;
    closed.current = true;
    ref.current?.close();
    try { sessionStorage.setItem(storageKey, "1"); } catch { /* See above. */ }
    onClose();
    void fetch("/cabinet/broadcast-read/" + encodeURIComponent(message.id), {
      method: "POST",
      credentials: "same-origin",
      keepalive: true,
      headers: { Accept: "application/json" },
      body: new URLSearchParams({ csrf: message.csrf }),
    }).then(async response => {
      if (response.ok && (await response.json()).ok === true) onRead();
    }).catch(() => { /* The same message remains readable and actionable in the inbox. */ });
  }

  return <dialog ref={ref} aria-labelledby="dashboard-broadcast-title"
    onCancel={event => { event.preventDefault(); dismiss(); }}
    className="max-h-[85dvh] w-[calc(100%_-_2rem)] max-w-xl overflow-auto overscroll-contain rounded-2xl border border-cult-border bg-cult-panel p-5 text-cult-text backdrop:bg-black/75 sm:p-7">
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-4">
        <p className="pt-3 font-mono text-xs tracking-wider text-acid">НОВОЕ В НЕЙРОНЫЧЕ</p>
        <button type="button" aria-label="Закрыть объявление" onClick={dismiss} autoFocus
          className="grid size-11 shrink-0 place-items-center rounded-full border border-cult-border hover:border-acid">
          <X size={20} aria-hidden="true" />
        </button>
      </div>
      <h2 id="dashboard-broadcast-title" className="break-words font-serif text-3xl">{message.title}</h2>
      <BroadcastContent message={message} />
      <div className="flex flex-wrap gap-3">
        {message.button && <a className="inline-flex min-h-11 items-center rounded-full border border-cult-border px-5 text-acid"
          href={message.button.url} target="_blank" rel="noopener noreferrer">{message.button.label}</a>}
        <button type="button" onClick={dismiss} className="min-h-11 rounded-full bg-acid px-5 text-cult-black">Понятно</button>
      </div>
    </div>
  </dialog>;
}
