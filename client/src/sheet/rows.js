import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";

const PAGE = 200;

/** Rows by pages, asked for as they come into view. `fetchPage(offset, limit)` answers `{columns, rows, total, ...}`; a new
 * `key` starts again and keeps what was painted until the first page arrives, so nothing blinks while typing a formula. */
export function usePages(key, fetchPage) {
  const [state, setState] = useState({ key: null, info: null, error: null, loading: true });
  const pages = useRef(new Map());
  const asked = useRef(new Set());
  const run = useRef(0);
  const [, repaint] = useState(0);
  const fetcher = useRef(fetchPage);
  fetcher.current = fetchPage;

  const load = useCallback(async (page, mine) => {
    if (asked.current.has(page)) return;
    asked.current.add(page);
    try {
      const got = await fetcher.current(page * PAGE, PAGE);
      if (mine !== run.current) return;
      if (page === 0) {
        pages.current = new Map([[0, got.rows]]);
        asked.current = new Set([0]);
        setState({ key, info: got, error: null, loading: false });
      } else {
        pages.current.set(page, got.rows);
        repaint((n) => n + 1);
      }
    } catch (error) {
      if (mine !== run.current) return;
      asked.current.delete(page);
      setState((old) => ({ ...old, error: error.message, loading: false }));
    }
  }, [key]);

  useEffect(() => {
    if (!key) { pages.current = new Map(); asked.current = new Set(); run.current += 1; setState({ key: null, info: null, error: null, loading: false }); return undefined; }
    run.current += 1;
    const mine = run.current;
    asked.current = new Set();
    setState((old) => ({ ...old, loading: true }));
    load(0, mine);
    return () => { if (run.current === mine) run.current += 1; };
  }, [key, load]);

  const row = useCallback((index) => pages.current.get(Math.floor(index / PAGE))?.[index % PAGE], []);
  const need = useCallback((from, to) => {
    if (state.key !== key || !state.info) return;
    for (let p = Math.floor(from / PAGE); p <= Math.floor(Math.max(from, to - 1) / PAGE); p += 1) if (p > 0) load(p, run.current);
  }, [key, load, state]);
  /** Paint a value before the server confirms it. */
  const patch = useCallback((index, change) => {
    const page = pages.current.get(Math.floor(index / PAGE));
    if (page?.[index % PAGE]) { page[index % PAGE] = change(page[index % PAGE]); repaint((n) => n + 1); }
  }, []);
  return { ...state, row, need, patch, fresh: state.key === key };
}

const NUMERIC = /^(TINYINT|SMALLINT|INTEGER|BIGINT|HUGEINT|UTINYINT|USMALLINT|UINTEGER|UBIGINT|FLOAT|DOUBLE|DECIMAL)/;
export const isNumeric = (type) => NUMERIC.test(type || "");

/** The current version of a dataset, paged. Each row is `{pos, cells, id}`. */
export function useTable(dataset, version, stamp, view) {
  const key = dataset === null ? null : JSON.stringify([dataset, version, stamp, view]);
  return usePages(key, async (offset, limit) => {
    const got = await api.rows(dataset, { ...view, offset, limit });
    const id = got.columns.findIndex((c) => c.name === "id");
    return { ...got, rows: got.rows.map(([pos, ...cells]) => ({ pos, cells, key: id >= 0 ? cells[id] : pos })) };
  });
}

/** What the table would be with other steps (or a proposal), against what it is. Rows are `{pos, cells, was, state}`. */
export function useTrace(dataset, request, stamp) {
  const key = dataset && request ? JSON.stringify([dataset, request, stamp]) : null;
  const pages = usePages(key, async (offset, limit) => {
    const got = await api.trace(dataset, { ...request, offset, limit });
    if (got.error) throw new Error(got.error);
    if (!got.mapped) return { ...got, all: got.columns, rows: got.rows.map((cells, i) => ({ pos: offset + i + 1, cells })) };
    const before = got.columns_before, after = got.columns;
    // One list of columns: the ones that go away stay where they were, marked.
    const all = [...after.map((c) => ({ ...c, state: got.added.includes(c.name) ? "new" : got.changed[c.name] ? "changed" : "" }))];
    before.forEach((c, i) => {
      if (!got.removed.includes(c.name)) return;
      const previous = before.slice(0, i).reverse().find((p) => all.some((a) => a.name === p.name));
      all.splice(previous ? all.findIndex((a) => a.name === previous.name) + 1 : 0, 0, { ...c, state: "gone" });
    });
    const at = all.map((c) => ({ b: before.findIndex((x) => x.name === c.name), a: after.findIndex((x) => x.name === c.name) }));
    const touched = new Set(Object.keys(got.changed));
    return { ...got, all, rows: got.rows.map(([pos, was, will]) => ({
      pos, state: !was ? "new" : !will ? "gone" : "",
      cells: at.map(({ a, b }) => (will && a >= 0 ? will[a] : was ? was[b] : null)),
      was: was && will ? at.map(({ b }, i) => (touched.has(all[i].name) && b >= 0 && JSON.stringify(was[b]) !== JSON.stringify(will[at[i].a]) ? { value: was[b] } : null)) : null })) };
  });
  return useMemo(() => ({ ...pages, on: !!key }), [pages, key]);
}
