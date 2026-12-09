// Where a term of the semantic layer is written in semantic.yaml: [start, end) of its line, or null.
// model: the line "  <model>:" under "models:"; dimension / metric: "<name>:" inside the model's dimensions / metrics
// block; time_dimension: the model's "time_dimension: <name>" line. Keys may be quoted.
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const key = (name) => `(?:${esc(name)}|"${esc(name)}"|'${esc(name)}')`;
const indentOf = (line) => line.match(/^\s*/)[0].length;

export function termRange(text, model, role, name) {
  const lines = String(text || "").split("\n");
  const starts = [];
  let offset = 0;
  for (const line of lines) {
    starts.push(offset);
    offset += line.length + 1;
  }
  const range = (i) => [starts[i], starts[i] + lines[i].replace(/\r$/, "").length];
  const models = lines.findIndex((l) => /^\s*models\s*:\s*(#.*)?$/.test(l));
  if (models < 0) return null;
  const base = indentOf(lines[models]);
  const modelRe = new RegExp(`^\\s+${key(model)}\\s*:`);
  let at = -1;
  for (let i = models + 1; i < lines.length; i++) {
    const l = lines[i];
    if (!l.trim() || l.trim().startsWith("#")) continue;
    if (indentOf(l) <= base) break;
    if (modelRe.test(l)) { at = i; break; }
  }
  if (at < 0) return null;
  if (role === "model") return range(at);
  const modelIndent = indentOf(lines[at]);
  const end = (() => {
    for (let i = at + 1; i < lines.length; i++) {
      const l = lines[i];
      if (l.trim() && !l.trim().startsWith("#") && indentOf(l) <= modelIndent) return i;
    }
    return lines.length;
  })();
  if (role === "time_dimension") {
    const re = new RegExp(`^\\s+time_dimension\\s*:\\s*${key(name)}\\s*(#.*)?$`);
    for (let i = at + 1; i < end; i++) if (re.test(lines[i])) return range(i);
    return null;
  }
  const group = role === "dimension" ? "dimensions" : "metrics";
  const groupRe = new RegExp(`^\\s+${group}\\s*:`);
  const nameRe = new RegExp(`^\\s+${key(name)}\\s*:`);
  for (let i = at + 1; i < end; i++) {
    if (!groupRe.test(lines[i])) continue;
    const groupIndent = indentOf(lines[i]);
    let memberIndent = -1;                         // members sit at the first indentation under the group
    for (let j = i + 1; j < end; j++) {
      const l = lines[j];
      if (!l.trim() || l.trim().startsWith("#")) continue;
      if (indentOf(l) <= groupIndent) break;
      if (memberIndent < 0) memberIndent = indentOf(l);
      if (indentOf(l) === memberIndent && nameRe.test(l)) return range(j);
    }
  }
  return null;
}
