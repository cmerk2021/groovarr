// Applies the cached appearance before first paint (no theme/effects flash).
// Kept as a file (not inline) because the Content-Security-Policy allows only same-origin scripts.
(function () {
  try {
    var a = JSON.parse(localStorage.getItem("groovarr.appearance") || "{}");
    var t = a.theme || "dark";
    if (t === "system") t = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
    var h = document.documentElement;
    h.classList.remove("dark", "light");
    h.classList.add(t);
    h.setAttribute("data-theme", t);
    if (a.reduce) h.classList.add("reduce-effects");
  } catch (e) {}
})();
