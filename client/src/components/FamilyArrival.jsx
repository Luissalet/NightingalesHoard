import React, { useEffect, useState } from "react";

export default function FamilyArrival({ route, t }) {
  const [title, setTitle] = useState("");
  useEffect(() => {
    setTitle("");
    const legacy = route.page === "charts" && route.param;
    if (!legacy && route.query.get("from") !== "family") return;
    const target = route.param ?? route.query.get("name");
    if (!target) return;
    const page = document.body;      // a screen may bring its own <main>, and be drawn later than this
    let mark;
    let timer;
    function arrive() {
      mark = [...page.querySelectorAll("[data-family-target]")].find((node) => node.dataset.familyTarget === target);
      if (!mark) return;
      observer.disconnect();
      mark.dataset.hoardArrived = "";
      mark.focus({ preventScroll: true });
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      mark.scrollIntoView({ block: "center", behavior: reduced ? "instant" : "smooth" });
      setTitle(mark.dataset.familyTitle);
      timer = setTimeout(() => { delete mark.dataset.hoardArrived; }, 4000);
    }
    const observer = new MutationObserver(arrive);
    observer.observe(page, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-family-target"] });
    arrive();
    return () => {
      observer.disconnect();
      clearTimeout(timer);
      if (mark) delete mark.dataset.hoardArrived;
    };
  }, [route]);

  return <div className="sr-only" role="status">{title ? t("open_arrived").replace("{title}", () => title) : ""}</div>;
}

export function familyTarget(id, title) {
  return { tabIndex: -1, "data-family-target": id, "data-family-title": title };
}
