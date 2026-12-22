import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { enhanceFamilyLinks } from "../familyLinks.js";
import { useApp } from "../App.jsx";

const BASE = import.meta.env.BASE_URL;
const SCRIPT = BASE + "api/family/related.js";
let loading;

export const showsRelated = (ontology) => ontology.state !== "off" && ontology.state !== "loading";

export default function FamilyRelated({ dataset, lang, id, jumpTarget }) {
  const { t } = useApp();
  const element = useRef(null);
  const linksRoot = useRef(null);
  const [count, setCount] = useState(0);

  useEffect(() => {
    const host = element.current;
    const root = linksRoot.current;
    let pending;
    let links;
    let disposed = false;
    const state = ({ detail: { state } }) => {
      clearTimeout(pending);
      // The bundled family element exposes the state event. Until the shared update supplies the reason and
      // count on that event, read its current response from the element that emitted it.
      const response = host._data;
      setCount(state === "ready" ? response?.items?.length || 0 : 0);
      if (state === "loading") {
        pending = setTimeout(() => {
          const status = host.shadowRoot?.querySelector(".live");
          if (status) {
            status.textContent = t("related_slow");
            status.style.cssText = "position:static;width:auto;height:auto;clip:auto;white-space:normal;margin:0";
          }
        }, 1500);
      }
      if (state === "unavailable") {
        const message = host.shadowRoot?.querySelector(".note");
        if (message) message.textContent = t(response?.reason === "memory_unavailable" ? "related_down" : "related_error");
      }
    };
    const open = async (event) => {
      const link = event.composedPath().find((node) => node.dataset?.uri);
      if (!link || (event.button !== 0 && event.button !== 1)) return;
      event.preventDefault();
      event.stopPropagation();
      const handle = await enhanceFamilyLinks(root, lang);
      if (!handle || disposed || !link.isConnected) return;
      links = handle;
      const item = host._data?.items?.find((item) => item.uri === link.dataset.uri);
      link.setAttribute("data-hoard-uri", link.dataset.uri);
      if (item?.locator) link.setAttribute("data-hoard-locator", item.locator);
      await handle.open(link, { tab: event.button === 1 || event.ctrlKey || event.metaKey });
    };
    host.addEventListener("hoard-related-state", state);
    host.addEventListener("click", open, true);
    host.addEventListener("auxclick", open, true);
    if (!loading) loading = import(/* @vite-ignore */ SCRIPT).catch(() => { loading = null; });
    return () => {
      disposed = true;
      links?.disconnect();
      clearTimeout(pending);
      host.removeEventListener("hoard-related-state", state);
      host.removeEventListener("click", open, true);
      host.removeEventListener("auxclick", open, true);
    };
  }, [lang, t]);

  const jump = () => {
    const head = element.current?.shadowRoot?.querySelector(".head");
    if (head) {
      head.focus({ preventScroll: true });
      head.scrollIntoView({ block: "center" });
    }
  };

  return (
    <div className="family-related min-w-0 pb-[72px]" data-testid="dataset-related">
      {count > 0 && jumpTarget.current && createPortal(
        <button className="btn btn-sm" type="button" onClick={jump}>{t("related_jump").replace("{count}", String(count))}</button>,
        jumpTarget.current,
      )}
      <span ref={linksRoot} lang={lang} />
      <hoard-related
        ref={element}
        uri={"hoard://nightingale/dataset/" + id}
        item-title={dataset}
        endpoint={BASE + "api/datasets/" + encodeURIComponent(dataset) + "/related"}
        lang={lang}
        limit="6"
      />
    </div>
  );
}
