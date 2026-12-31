import { useEffect, useRef, useState } from "react";

export type Block = { id: string; kind: "text" | "sfx"; box: number[]; ja: string; en: string; bubble: number | null; frame?: number[]; size?: number; sfx?: "keep" | "replace"; hidden?: boolean; edited?: boolean; angle?: number; set?: { size: number | null; overflow: boolean; area: number[] | null } };
export type Page = { id: string; idx: number; name: string; w: number; h: number; stage: string; error: string; version: number; blocks: Block[] };
export type Chapter = { id: string; series_id: string; title: string; number: number | null; volume: string; model: string; read_page: number; opened: number; pages: number; done: number; cover: string | null; cover_v: number; created: number; imported: number };
export type Suggestion = { title: string; native: string; author: string; source: string; checked?: boolean; note?: string; options?: { title: string; author: string; source: string }[]; matches: Match[] };
export type Match = { title: string; romaji: string; native: string; author: string; year: number | null; url: string };
export type Series = { id: string; title: string; author: string; notes: string; confirmed: number; suggestion: Suggestion | null; chapters: Chapter[] };
export type Job = { id: string; chapter_id: string; model: string; status: "queued" | "running" | "done" | "failed" | "cancelled"; error: string; code: string; progress: { step?: string; message?: string; done?: number; total?: number; part?: number; left?: number | null; note?: string } };
export type Model = { id: string; name: string; kind: string; tagline: string; good_for: string; speed: string; quality: number; online: boolean; installed: boolean; tested: boolean; cost: string; size_gb: number };
export type Term = { id: string; ja: string; en: string; note: string; auto: number };
export type Settings = { model: string; ocr: string; removal: string; caps: boolean; face: string; sfx_face: string; sfx: "keep" | "replace"; honorifics: boolean; split_spreads: boolean; right_to_left: boolean; allow_online: boolean; lookup: boolean; auto_terms: boolean; restore_model: boolean; auto_unload: boolean; setup_done: boolean; graphics: string; custom: { name?: string; base?: string; model?: string; vision?: boolean } | null; theme: string; reader: string; has_anthropic: boolean; has_custom_key: boolean; folder: string };
export type Found = { id: string; name: string; source: string; pages: number; series: string; author: string; number: number | null; volume: string; title: string; sure: boolean };

declare global { interface Window { desktop?: any } }
export const desktop = window.desktop;

const token = new URLSearchParams(location.hash.slice(1)).get("t") || "";

export class ApiError extends Error { constructor(m: string, public code = "") { super(m); } }

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch("/api/" + path, { method, headers: { "x-token": token, ...(body !== undefined ? { "content-type": "application/json" } : {}) }, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch { throw new ApiError("The engine isn't answering. It restarts by itself, so try again in a moment.", "engine"); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(typeof d.error === "string" ? d.error : "That didn't work. Try again.", d.code);
  return d;
}
export const picture = (p: { id: string; version?: number }, kind: "src" | "out" = "out") => `/api/pages/${p.id}/${kind}?t=${token}&v=${kind === "src" ? 0 : p.version ?? 0}`;

export function usePoll(fn: () => Promise<void>, ms: number, deps: unknown[] = []) {
  const f = useRef(fn); f.current = fn;
  useEffect(() => {
    let live = true, t: number;
    const go = async () => { try { await f.current(); } catch { /* shown elsewhere */ } if (live) t = window.setTimeout(go, ms); };
    go();
    return () => { live = false; clearTimeout(t); };
  }, [ms, ...deps]);
}
export function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null), [s, set] = useState({ w: 0, h: 0 });
  useEffect(() => {
    if (!ref.current) return;
    const o = new ResizeObserver(([e]) => set({ w: e.contentRect.width, h: e.contentRect.height }));
    o.observe(ref.current);
    return () => o.disconnect();
  }, []);
  return [ref, s] as const;
}
export const chapterName = (c: { number: number | null; volume: string; title: string }) =>
  c.number != null ? `Chapter ${c.number}${c.title ? `: ${c.title}` : ""}` : c.title || (c.volume ? `Volume ${c.volume}` : "One chapter");
export const minutes = (s?: number | null) => s == null ? "" : s < 50 ? "less than a minute left" : s < 5400 ? `about ${Math.max(1, Math.round(s / 60))} min left` : `about ${(s / 3600).toFixed(1)} hours left`;
