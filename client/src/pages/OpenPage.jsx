import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../App.jsx";

// #/open?uri=hoard://nightingale/...&locator=... : asks the server where that memory item lives and goes there.
export default function OpenPage({ route }) {
  const { t } = useApp();
  const uri = route?.query?.get("uri") || "";
  const locator = route?.query?.get("locator") || "";
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    if (!uri) {
      setError(t("open_missing"));
      return undefined;
    }
    api.openUri(uri, locator || undefined)
      .then((res) => { if (!cancelled) window.location.replace(res.path); })
      .catch((e) => { if (!cancelled) setError(e.status === 404 ? t("open_not_found") : e.message); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uri, locator]);

  return (
    <div className="flex flex-col gap-4" data-testid="open-item">
      <h1 className="text-lg font-semibold">{t("open_title")}</h1>
      {!error && <div className="help" role="status">{t("open_resolving")}</div>}
      {error && (
        <div className="panel" role="alert">
          <div className="text-[13px]">{error}</div>
          <div className="mono mt-2 break-all help">{uri}</div>
          <a className="btn btn-sm mt-3 inline-block" href="#/datasets">{t("open_to_datasets")}</a>
        </div>
      )}
    </div>
  );
}
