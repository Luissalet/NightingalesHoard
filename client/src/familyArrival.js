// Only this app's hash routes may replace the active location.
export function familyPath(path) {
  if (typeof path !== "string" || !/^#\/(?:datasets|charts|figures|dashboards(?:-code)?|sources|story|models|workbooks|scenarios|fabquote|migrate|experiments)(?:\/[^/?#\\]+(?:\?(?:revision=\d+|view=(?:query|rows)))?|\?view=semantic&[^#\\]+)$/.test(path)) {
    return null;
  }
  return path + (path.includes("?") ? "&" : "?") + "from=family";
}
