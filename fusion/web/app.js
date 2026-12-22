// The language chosen in the data module; without one, the browser's.
const es = (() => { try { const kept = localStorage.getItem('nh_lang'); if (kept) return kept === 'es'; } catch { /* blocked storage */ } return (navigator.language || 'es').toLowerCase().startsWith('es'); })();
const ENGLISH = { data: ['Data', 'Import, clean with every step undoable, SQL, quality, charts, dashboards and a model lab.'], calculation: ['Calculation', 'Exact arithmetic, algebra, units, dates, statistics and queries over files.'] };
document.documentElement.lang = es ? 'es' : 'en';
document.querySelector('#title').textContent = es ? 'Funciones' : 'Functions';
document.querySelector('#resume-dismiss').textContent = es ? 'Quedarse aquí' : 'Stay here';
document.querySelector('#stop-all').textContent = es ? 'Parar todas' : 'Stop all';
const list = document.querySelector('#modules');
const error = document.querySelector('#error');
const summary = document.querySelector('#summary');
const stopAll = document.querySelector('#stop-all');
// An address of a module that was off (/data/..., kept by the server as ?resume=): shown here and opened as soon as the
// person turns that module on. Only a path of this server under a module (/<id>/...) is ever followed; the browser
// kept the address's own fragment (#/datasets/...) across the redirect.
const resume = (() => {
  const raw = new URLSearchParams(location.search).get('resume') || '';
  const match = /^\/([a-z][a-z0-9_-]*)\/(?![\/\\])/.exec(raw);
  if (!match) return null;
  const hash = /^#[a-z][a-z0-9_-]*$/.test(location.hash) ? '' : location.hash;
  return { module: match[1], target: raw + hash };
})();
function dropResume() {
  const box = document.querySelector('#resume');
  if (box) box.hidden = true;
  document.querySelector('.module.resume-target')?.classList.remove('resume-target');
  history.replaceState(null, '', location.pathname);
}
document.querySelector('#resume-dismiss')?.addEventListener('click', () => { resumeOff = true; dropResume(); });
let resumeOff = false;
let resumeShown = false;
function showResume(data) {
  if (!resume || resumeOff) return false;
  const module = data.modules.find(m => m.id === resume.module);
  if (!module) { dropResume(); return false; }
  if (module.enabled) { location.replace(resume.target); return true; }
  const box = document.querySelector('#resume');
  document.querySelector('#resume-text').textContent = es ? `Lo que abriste está en ${module.name}. Enciéndela y se abre.` : `What you opened is in ${(ENGLISH[module.id] || [module.name])[0]}. Turn it on and it opens.`;
  box.hidden = false;
  const row = document.getElementById(module.id);
  row?.classList.add('resume-target');
  if (!resumeShown) { resumeShown = true; row?.scrollIntoView({ block: 'center' }); row?.querySelector('.h-int')?.focus({ preventScroll: true }); }
  return false;
}
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function request(path, init = {}) {
  const response = await fetch(path, { ...init, headers: { 'Content-Type': 'application/json', 'X-Hoard-Request': '1' } });
  const body = await response.json();
  if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : body.error || (es ? 'No se pudo guardar el cambio.' : 'The change could not be saved.'));
  return body;
}

function showError(message) { error.textContent = message; error.hidden = !message; }

function render(data) {
  const active = data.modules.filter(m => m.enabled).length;
  summary.textContent = active ? (es ? `${active} de ${data.modules.length} en marcha` : `${active} of ${data.modules.length} running`) : es ? 'Ninguna en marcha' : 'None running';
  const hub = document.querySelector('#hub'); if ('hub' in data) { hub.hidden = !data.hub; if (data.hub) hub.href = data.hub; }
  stopAll.hidden = active === 0; stopAll.disabled = false;
  list.replaceChildren();
  const nav = document.querySelector('#module-nav'); nav.replaceChildren();
  for (const module of data.modules) {
    const [name, about] = (!es && ENGLISH[module.id]) || [module.name, module.description];
    const tab = element('a', name); tab.href = `/${module.id}/`; tab.setAttribute('aria-disabled', String(!module.enabled)); if (!module.enabled) tab.tabIndex = -1;
    nav.append(tab);
    const row = element('article', '', 'module'); row.id = module.id;
    const content = element('div');
    content.append(element('h2', name), element('p', about), element('code', module.data_dir));
    if (module.error) content.append(element('p', module.error, 'wrong'));
    const open = element('a', module.enabled ? (es ? 'Abrir' : 'Open') : es ? 'Encender y abrir' : 'Turn on and open', 'h-btn'); open.href = `/${module.id}/`; open.setAttribute('aria-label', `${open.textContent} ${name}`);
    open.onclick = async event => {
      if (module.enabled || event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault(); if (open.getAttribute('aria-busy') === 'true') return;
      open.setAttribute('aria-busy', 'true'); open.textContent = es ? 'Arrancando…' : 'Starting…'; showError('');
      try { await request(`/api/modules/${module.id}`, { method: 'PUT', body: JSON.stringify({ enabled: true }) }); location.href = open.href; }
      catch (e) { showError(e.message); await refresh(); }
    };
    const toggle = element('input', '', 'h-int'); toggle.type = 'checkbox'; toggle.setAttribute('role', 'switch'); toggle.checked = module.enabled; toggle.setAttribute('aria-label', name);
    toggle.onchange = async () => {
      toggle.disabled = true; summary.textContent = module.enabled ? (es ? 'Parando…' : 'Stopping…') : es ? 'Arrancando…' : 'Starting…'; showError('');
      try { await request(`/api/modules/${module.id}`, { method: 'PUT', body: JSON.stringify({ enabled: !module.enabled }) }); }
      catch (e) { showError(e.message); }
      finally { await refresh(); document.querySelector(`#${module.id} .h-int`)?.focus(); }
    };
    row.append(content, open, toggle); list.append(row);
  }
  const here = element('a', es ? 'Funciones' : 'Functions'); here.href = '/functions'; here.setAttribute('aria-current', 'page'); nav.append(here);
  list.setAttribute('aria-busy', 'false');
  showResume(data);
}

async function refresh() {
  try { render(await request('/api/modules')); }
  catch (e) { showError(es ? `${e.message} ¿Sigue abierto el servidor?` : `${e.message} Is the server still running?`); }
}
stopAll.onclick = async () => {
  stopAll.disabled = true; showError('');
  try { render(await request('/api/modules/stop-all', { method: 'POST', body: '{}' })); }
  catch (e) { showError(e.message); await refresh(); }
};
await refresh();
