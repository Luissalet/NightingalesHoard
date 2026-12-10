import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { familyPath } from "../familyArrival.js";

const LISTS = {
  dataset: "datasets", chart: "charts", figure: "figures", dashboard: "dashboards-code", term: "dashboards-code",
  source: "sources", story: "story", "saved-dashboard": "dashboards", model: "models", workbook: "workbooks",
  scenario: "scenarios", quote: "fabquote", migration: "migrate", twin: "experiments",
};
import { useApp } from "../App.jsx";

// #/open?uri=hoard://nightingale/...&locator=... : asks the server where that memory item lives and goes there.
export default function OpenPage({ route }) {
  const { t } = useApp();
  const uri = route?.query?.get("uri") || "";
  const locator = route?.query?.get("locator") || "";
  const [error, setError] = useState(null);
  const kind = /^hoard:\/\/nightingale\/([^/]+)\//.exec(uri)?.[1];
  const list = Object.hasOwn(LISTS, kind) ? LISTS[kind] : "datasets";

  useEffect(() => {
    let cancelled = false;
    setError(null);
    if (!uri) {
      setError("open_missing");
      return undefined;
    }
    api.openUri(uri, locator || undefined)
      .then((res) => {
        if (cancelled) return;
        const path = familyPath(res.path);
        if (path) window.location.replace(path);
        else setError("open_failed");
      })
      .catch((e) => {
        if (!cancelled) setError(e.status === 404 ? "open_not_found" : "open_failed");
      });
    return () => { cancelled = true; };
  }, [uri, locator]);

  return (
    <div className="flex flex-col gap-4" data-testid="open-item">
      <h1 className="text-lg font-semibold">{t("open_title")}</h1>
      {!error && <div className="help" role="status">{t("open_resolving")}</div>}
      {error && (
        <div className="panel" role="alert">
          <div className="text-[13px]">{t(error)}</div>
          <a className="btn btn-sm mt-3 inline-block" href={"#/" + list}>{t("open_to_list")}</a>
        </div>
      )}
    </div>
  );
}
