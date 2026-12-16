// The widget supports inline emphasis and links. React renders the resulting text and attributes.
const encode = (character) => "%" + character.charCodeAt(0).toString(16).toUpperCase();

export function widgetMarkdown(text) {
  const pattern = /\[([^\]\n]+)\]\(((?:[^()\n]|\([^()\n]*\))+)\)|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*/g;
  const tokens = [];
  let offset = 0;
  const value = String(text ?? "");
  for (const match of value.matchAll(pattern)) {
    if (match.index > offset) tokens.push({ type: "text", text: value.slice(offset, match.index) });
    const [, label, href, bold, italic] = match;
    if (label !== undefined) {
      // Only a web address, a same-site absolute path, or a fragment is a Markdown link.
      const allowed = /^(?:https?:\/\/[^/]|\/(?![\\/])|#)/i.test(href) && !/[\u0000-\u0020\\]/.test(href);
      if (/^hoard:\/\/[a-z0-9_-]+\/[a-z0-9-]+\/[^\s]+$/i.test(href)) tokens.push({ type: "text", text: href });
      else tokens.push(allowed ? { type: "link", text: label, href: href.replace(/["'<>`]/g, encode) } : { type: "text", text: label });
    } else {
      tokens.push(bold === undefined ? { type: "em", text: italic } : { type: "strong", text: bold });
    }
    offset = match.index + match[0].length;
  }
  if (offset < value.length) tokens.push({ type: "text", text: value.slice(offset) });
  return tokens;
}
