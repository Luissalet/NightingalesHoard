// «Family links»: the family's shared script, served by the data module at <base>api/family/uri-links.js, turns every
// hoard://app/type/id written in a text into a compact link «app · title» that opens the exact place in the app that
// owns it (resolved and opened through this module's <base>api/family/open, which relays to the hub). Loaded once, on
// demand: without the route (an older server) the text stays as it is.
const BASE = import.meta.env.BASE_URL;
export const LINKS_SCRIPT = `${BASE}api/family/uri-links.js`;
export const LINKS_ENDPOINT = `${BASE}api/family/open`;
let loading = null;

export function loadFamilyLinks() {
  if (typeof window === "undefined") return Promise.resolve(null);
  if (!loading) {
    loading = import(/* @vite-ignore */ LINKS_SCRIPT)
      .then((mod) => (mod && typeof mod.enhance === "function" ? mod : null))
      .catch(() => { loading = null; return null; });
  }
  return loading;
}

/** Link the hoard:// addresses under `element` (and whatever is added to it later). */
export function enhanceFamilyLinks(element, lang) {
  if (!element) return Promise.resolve(null);
  return loadFamilyLinks().then((links) => {
    if (!links || !element.isConnected) return;
    return links.enhance(element, { endpoint: LINKS_ENDPOINT, lang: lang === "en" ? "en" : "es" });
  });
}
