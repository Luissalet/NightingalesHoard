// Blocks of cells as spreadsheets put them on the clipboard: a tab between cells, a line per row, and quotes around a cell
// that has a tab, a line break or a quote inside.

export function parseBlock(text) {
  const rows = [[]];
  let cell = "", quoted = false;
  const source = String(text).replace(/\r\n?/g, "\n");
  for (let i = 0; i < source.length; i++) {
    const ch = source[i];
    if (quoted) {
      if (ch !== '"') cell += ch;
      else if (source[i + 1] === '"') { cell += '"'; i++; }
      else quoted = false;
    } else if (ch === '"' && cell === "") quoted = true;
    else if (ch === "\t") { rows[rows.length - 1].push(cell); cell = ""; }
    else if (ch === "\n") { rows[rows.length - 1].push(cell); cell = ""; rows.push([]); }
    else cell += ch;
  }
  rows[rows.length - 1].push(cell);
  // a copied block ends with a line break, which is not one more row
  if (rows.length > 1 && rows[rows.length - 1].length === 1 && rows[rows.length - 1][0] === "") rows.pop();
  return rows;
}

export function blockText(rows) {
  return rows.map((row) => row.map((v) => (/[\t\n\r"]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v)).join("\t")).join("\n");
}
