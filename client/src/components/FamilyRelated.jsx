import React, { useEffect } from "react";

// «Related across the family»: the family's shared <hoard-related> element, served by this app at
// /data/api/family/related.js. The element only names the dataset on screen; the server builds the question from the
// dataset's name and the names of its columns recognised as business terms (never values or rows) and fixes the
// scope. Loaded once, on demand: without the route (an older server) the element stays an empty tag.
const BASE = import.meta.env.BASE_URL;
const SCRIPT = `${BASE}api/family/related.js`;
let loading = null;

export function loadRelatedElement() {
  if (typeof window === "undefined" || !window.customElements || window.customElements.get("hoard-related")) return;
  if (!loading) loading = import(/* @vite-ignore */ SCRIPT).catch(() => { loading = null; });
}

export const relatedEndpoint = (dataset) => `${BASE}api/datasets/${encodeURIComponent(dataset)}/related`;

/** Whether to show the section for this ontology lookup: not while it loads (the question needs its terms) and never
 * when the person turned the ontology off (then the memory is not asked at all). */
export const showsRelated = (ontology) => ontology.state !== "off" && ontology.state !== "loading";

/** What the other apps know about one dataset version. The element does not follow attribute changes while it is
 * off the page and keeps no list per item, so the key remounts it whenever the dataset or its version changes. */
export default function FamilyRelated({ dataset, version, lang, limit = 6 }) {
  useEffect(loadRelatedElement, []);
  if (!dataset) return null;
  return (
    <div className="family-related min-w-0" data-testid="dataset-related">
      <hoard-related
        key={`${dataset}:${version}`}
        uri={`hoard://nightingale/dataset/${dataset}`}
        endpoint={relatedEndpoint(dataset)}
        lang={lang}
        limit={String(limit)}
      />
    </div>
  );
}
