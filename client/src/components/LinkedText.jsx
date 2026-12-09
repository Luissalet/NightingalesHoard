import React, { useCallback } from "react";
import { enhanceFamilyLinks } from "../familyLinks.js";

/** Free text whose hoard:// addresses become family links. The script splits the text nodes React rendered, so the
 * element is keyed by its text: a new text mounts a fresh element instead of React patching a node it no longer owns. */
export default function LinkedText({ text, lang, as: Tag = "span", ...rest }) {
  const ref = useCallback((element) => { if (element) enhanceFamilyLinks(element, lang); }, [lang]);
  if (text === undefined || text === null || text === "") return null;
  const value = String(text);
  return <Tag key={value} ref={ref} data-family-links="" {...rest}>{value}</Tag>;
}
