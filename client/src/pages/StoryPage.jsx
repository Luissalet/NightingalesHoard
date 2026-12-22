import React, { useCallback, useEffect, useState } from "react";
import { familyTarget } from "../components/FamilyArrival.jsx";
import { api } from "../api.js";
import { useApp } from "../App.jsx";
import { when } from "./SourcesPage.jsx";
import { EmptyState } from "../components/ui.jsx";
import VegaChart from "../components/VegaChart.jsx";
import Menu from "../sheet/Menu.jsx";
import LinkedText from "../components/LinkedText.jsx";
import { useCopilotActive, useCopilotRefresh } from "../copilot-hooks.js";

/** Relato: the findings a dataset supports, in order, each with its chart, the
 * sentence that states its figure and the query that produces it. Nothing here
 * is written by hand: the server computes every figure and rejects a sentence
 * whose numbers are not the finding's own. */
export default function StoryPage({ param }) {
  const { t, lang, datasets, notify } = useApp();
  const [active, setActive] = useState("");
  const [rewrite, setRewrite] = useState(false);
  const [story, setStory] = useState(null);
  const [saved, setSaved] = useState([]);
  const [editing, setEditing] = useState(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [exported, setExported] = useState(null);
  const [fresh, setFresh] = useState(false);
  const [menu, setMenu] = useState(null);

  useEffect(() => {
    if (!active && datasets.length > 0) setActive(datasets[0].name);
  }, [datasets, active]);

  const loadSaved = useCallback(async () => {
    try {
      const { stories } = await api.storyList();
      setSaved(stories);
    } catch (e) {
      setError(e.message);
    }
  }, []);
  useEffect(() => { loadSaved(); }, [loadSaved]);
  useCopilotRefresh(loadSaved);
  useCopilotActive("dataset", active);
  useEffect(() => {
    if (!param) return;
    let active = true;
    setError(null);
    setStory(null);
    setExported(null);
    setEditing(null);
    api.storyGet(param)
      .then((result) => { if (active) setStory(result); })
      .catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [param]);

  const build = async () => {
    setError(null);
    setBusy(true);
    setExported(null);
    try {
      const result = await api.storyBuild(active, rewrite);
      setStory(result);
      setFresh(false);
      if (result.notes?.length) notify(result.notes.join(" "));
      await loadSaved();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const open = async (storyId) => {
    setError(null);
    setExported(null);
    try {
      setStory(await api.storyGet(storyId));
      setEditing(null);
      setDraft("");
    } catch (e) {
      setError(e.message);
    }
  };

  const refresh = async () => {
    setError(null);
    setBusy(true);
    setExported(null);
    try {
      const result = await api.storyRefresh(story.story_id);
      setStory(result);
      setEditing(null);
      setDraft("");
      await loadSaved();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const update = async (body, message) => {
    setError(null);
    try {
      const result = await api.storyUpdate(story.story_id, body);
      setStory(result);
      if (result.rejected?.length) notify(result.rejected.map((item) => item.message).join(" "));
      else if (message) notify(message);
      await loadSaved();
    } catch (e) {
      setError(e.message);
    }
  };

  const move = (index, delta) => {
    const ids = story.findings.map((finding) => finding.id);
    const target = index + delta;
    if (target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    update({ order: ids });
  };

  const remove = (id) => update({ remove: [id] }, t("story_removed"));

  const saveSentence = (finding) => {
    update({ statements: { [finding.id]: draft } }, t("story_saved"));
    setEditing(null);
    setDraft("");
  };

  const exportStory = async (format) => {
    setError(null);
    setBusy(true);
    try {
      const result = await api.storyExport(story.story_id, format);
      setExported(result);
      if (result.ok) notify(format === "html" ? t("story_exported_html") : result.detail);
      else notify(result.detail);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const removeStory = async () => {
    try {
      await api.storyDelete(story.story_id);
      setStory(null);
      setExported(null);
      await loadSaved();
    } catch (e) {
      setError(e.message);
    }
  };

  const es = lang === "es", say = (a, b) => (es ? a : b);
  const quiet = busy || !!editing;
  const menuFor = (event) => {
    const b = event.currentTarget.getBoundingClientRect();
    setMenu({ x: b.right - 210, y: b.bottom + 4, label: story.title, items: [
      { label: t("story_export_presentation"), disabled: busy, run: () => exportStory("presentation") },
      { label: say("Abrir la tabla", "Open the table"), run: () => { location.hash = `#/datasets/${encodeURIComponent(story.dataset)}`; } }, "-",
      { label: t("story_delete"), danger: true, disabled: quiet, run: removeStory }] });
  };
  return (
    <main className="h-centro">
      <div className="h-herr ng-tools">
        <h1 className="ng-h1">{t("story_title")}</h1>
        {saved.length > 0 && <select className="field ng-which" aria-label={t("story_saved")} value={story && !fresh ? String(story.story_id) : ""} disabled={quiet}
          onChange={(e) => { if (e.target.value) { setFresh(false); open(Number(e.target.value)); } else setFresh(true); }}>
          <option value="">{say("Elegir relato", "Choose a story")}</option>
          {saved.map((item) => <option key={item.story_id} value={item.story_id}>{item.title} ({when(item.updated_at, lang)})</option>)}
        </select>}
        <span className="h-crece" />
        {story && !fresh && <>
          <button type="button" className="h-btn" onClick={refresh} disabled={quiet} title={t("story_copy_hint")} data-testid="story-refresh">{t("story_refresh")}</button>
          <button type="button" className="h-btn" onClick={() => exportStory("html")} disabled={busy} data-testid="story-export-html">{t("story_export_html")}</button>
          <button type="button" className="h-btn h-btn-0 h-btn-i" aria-label={say("Más acciones", "More actions")} onClick={menuFor}>…</button>
          <button type="button" className="h-btn" disabled={quiet} onClick={() => setFresh(true)}>{say("Nuevo", "New")}</button>
        </>}
      </div>
      {error && <div className="h-aviso ng-wrong" role="alert"><span className="h-crece">{error}</span><button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => setError(null)}>{say("Cerrar", "Close")}</button></div>}
      <div className="h-rueda ng-page">
        {datasets.length === 0 ? <EmptyState>{t("datasets_empty")}</EmptyState> : (fresh || !story) && (
          <div className="ng-story-new" data-testid="story-form">
            <select id="story-dataset" className="field" aria-label={say("Tabla", "Table")} value={active} onChange={(e) => setActive(e.target.value)}>
              {datasets.map((d) => <option key={d.name} value={d.name}>{d.name}</option>)}
            </select>
            <label title={t("story_rewrite_help")}><input type="checkbox" checked={rewrite} onChange={(e) => setRewrite(e.target.checked)} /> {t("story_rewrite")}</label>
            <button type="button" className="h-btn h-btn-1" onClick={build} disabled={quiet || !active} data-testid="story-build">{busy ? t("story_building") : t("story_build")}</button>
            {story && <button type="button" className="h-btn h-btn-0" onClick={() => setFresh(false)}>{t("common_cancel")}</button>}
          </div>)}

        {story && !fresh && (
          <article className="ng-story" data-testid="story-findings" {...familyTarget(story.story_id, story.title)}>
            <header>
              <h2>{story.title}</h2>
              <p><a href={`#/datasets/${encodeURIComponent(story.dataset)}`}>{story.dataset}</a> v{story.version}, {story.rows} {t("common_rows")}</p>
            </header>
            {story.source_state !== "current" && <p className="h-aviso" role="status">{t(story.source_state === "changed" ? "story_changed" : "story_unknown")}</p>}
            {story.comparison && (
              <section className="ng-story-diff" data-testid="story-comparison">
                <header><h3>{t("story_comparison")}, {story.comparison.rows} → {story.rows} {t("common_rows")}</h3>
                  <button type="button" className="btn-link" disabled={quiet} onClick={() => open(story.comparison.story_id)}>{t("story_original")}</button></header>
                {story.comparison.changes.map((item) => (
                  <div key={item.id}><span>{t("story_delta_" + item.state)}</span>
                    <p>{item.before_text && item.state !== "same" && <s>{item.before_text}</s>} {item.after_text && (item.state === "same" ? item.after_text : <ins>{item.after_text}</ins>)}</p></div>
                ))}
              </section>
            )}
            {exported && <p role="status">{exported.ok && exported.path ? <a href={api.storyDownloadUrl(exported.path)} download={exported.filename}>{t("story_download")} {exported.filename}</a>
              : exported.ok && exported.uri ? <LinkedText as="span" text={exported.uri} lang={lang} data-testid="story-presentation-address" /> : exported.detail}</p>}
            {(story.headline || story.summary?.length > 0) && (
              <section className="ng-story-lead" data-testid="story-lead">
                {story.headline && <LinkedText as="p" text={story.headline} lang={lang} />}
                {(story.summary || []).map((line) => <LinkedText as="p" key={line} text={line} lang={lang} />)}
              </section>
            )}
            {story.findings.length === 0 ? <EmptyState>{t("story_empty")}</EmptyState> : story.findings.map((finding, index) => (
              <section key={finding.id} className="ng-finding" data-testid={`story-finding-${index}`}>
                <header><h3>{finding.title}</h3>
                  <span>
                    <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" onClick={() => move(index, -1)} disabled={index === 0} aria-label={`${t("story_move_up")} ${finding.title}`}>↑</button>
                    <button type="button" className="h-btn h-btn-0 h-btn-i h-btn-s" onClick={() => move(index, 1)} disabled={index === story.findings.length - 1} aria-label={`${t("story_move_down")} ${finding.title}`}>↓</button>
                    <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => { setEditing(finding.id); setDraft(finding.statement); }}>{t("story_edit")}</button>
                    <button type="button" className="h-btn h-btn-0 h-btn-s" onClick={() => remove(finding.id)} aria-label={`${t("story_remove")} ${finding.title}`}>{t("story_remove")}</button>
                  </span></header>
                {editing === finding.id ? (
                  <form onSubmit={(e) => { e.preventDefault(); saveSentence(finding); }}>
                    <textarea className="field" rows={3} aria-label={t("story_edit")} autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} />
                    <p className="help">{t("story_edit_help")}</p>
                    <div className="h-pie"><button type="button" className="h-btn h-btn-0" onClick={() => { setEditing(null); setDraft(""); }}>{t("common_cancel")}</button><button type="submit" className="h-btn h-btn-1">{t("common_save")}</button></div>
                  </form>
                ) : <LinkedText as="p" text={finding.statement} lang={lang} />}
                {finding.statement_source !== "template" && <p className="help">{t(`story_source_${finding.statement_source}`)}</p>}
                {finding.chart?.vega_lite && <VegaChart spec={finding.chart.vega_lite} />}
                <dl>{finding.figures.filter((figure) => figure.value !== null).map((figure) => <div key={figure.key}><dt>{figure.label || figure.key}</dt><dd className="num">{figure.text}</dd></div>)}</dl>
                {finding.citations?.kind === "sample" ? (
                  <details data-testid="story-citations">
                    <summary>{t("story_samples")}</summary>
                    <p className="help">{t("story_sample_hint")}</p>
                    <div className="overflow-x-auto"><table className="h-tabla">
                      <thead><tr><th>{t("story_row")}</th>{finding.citations.label && <th>{finding.citations.label}</th>}{finding.group != null && <th>{finding.columns.group}</th>}{finding.citations.amount && <th>{finding.citations.amount}</th>}</tr></thead>
                      <tbody>{finding.citations.rows.map((row) => <tr key={row.ordinal}><td className="num">{row.ordinal}</td>{finding.citations.label && <td>{String(row.label)}</td>}{finding.group != null && <td>{finding.group}</td>}{finding.citations.amount && <td className="num">{String(row.amount)}</td>}</tr>)}</tbody>
                    </table></div>
                    <pre className="ng-sql">{finding.citations.sql}</pre>
                  </details>
                ) : <p className="help">{t("story_aggregate")}</p>}
                <details><summary>{t("story_query")}</summary><p className="help">{finding.query.operation}</p><pre className="ng-sql">{finding.query.sql}</pre></details>
              </section>
            ))}
          </article>
        )}
      </div>
      {menu && <Menu {...menu} onClose={() => setMenu(null)} />}
    </main>
  );
}
