import { useCallback, useEffect, useMemo, useRef, useState } from "react";

async function ask(path, body) {
  const response = await fetch(`/api/family/proposals${path}`, body === undefined ? undefined : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.error || `Error ${response.status}`);
  return data;
}

/** The proposal waiting over one dataset, its changes and the way to decide them. It looks again every few seconds, so what
 * an agent adds while the table is open appears by itself. */
export function useProposal(uri, onApplied) {
  const [found, setFound] = useState(null);
  const [current, setCurrent] = useState(null);
  const [busy, setBusy] = useState(false);
  const last = useRef("");
  const applied = useRef(onApplied);
  applied.current = onApplied;

  const load = useCallback(async () => {
    if (!uri) return;
    try {
      const { proposals } = await ask(`?uri=${encodeURIComponent(uri)}`);
      const next = proposals.find((p) => p.counts.pending > 0);
      const stamp = JSON.stringify(proposals.map((p) => [p.id, p.status, p.counts, p.updated_at]));
      if (stamp === last.current) return;
      last.current = stamp;
      setFound(next ? await ask(`/${next.id}`) : null);
    } catch { /* the table works without proposals */ }
  }, [uri]);
  useEffect(() => {
    last.current = ""; setFound(null); setCurrent(null);
    load();
    const timer = setInterval(() => { if (!document.hidden) load(); }, 5000);
    return () => clearInterval(timer);
  }, [load]);

  const pending = useMemo(() => (found?.changes || []).filter((c) => c.status === "pending"), [found]);
  const at = Math.max(0, pending.findIndex((c) => c.id === current));
  const change = pending[at] || null;
  const decide = useCallback(async (body, verb = "decide") => {
    if (!found) return null;
    setBusy(true);
    try {
      const answer = await ask(`/${found.id}/${verb}`, body);
      last.current = "";
      if (verb === "undo") setCurrent(answer.undone?.[0] || null);
      else setCurrent(pending[at + 1]?.id || pending[at - 1]?.id || null);
      await load();
      await applied.current?.(answer);
      return answer;
    } finally { setBusy(false); }
  }, [found, load, pending, at]);
  return { proposal: found, pending, change, at, busy, move: (step) => setCurrent(pending[(at + step + pending.length) % pending.length]?.id || null),
    keep: (ids) => decide({ keep: ids }), discard: (ids) => decide({ discard: ids }), undo: () => decide({}, "undo"), reload: () => { last.current = ""; return load(); } };
}

export const splitPath = (path) => String(path).split("/").map((p) => { try { return decodeURIComponent(p); } catch { return p; } });
