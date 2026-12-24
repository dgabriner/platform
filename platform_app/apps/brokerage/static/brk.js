// Anonymous Brokerage page helpers. Loaded as a file (the page security policy allows no inline scripts).
//   <button data-copy="#input-id">Copy</button>     copies an input's value
//   <form data-confirm="Are you sure?">              asks before submitting
//   <div data-scroll-bottom>                          scrolls to the end on load and after htmx swaps
(function () {
  "use strict";
  // htmx sends the CSRF token on every request it makes (core checks X-CSRFToken).
  document.addEventListener("htmx:configRequest", function (e) {
    var meta = document.querySelector('meta[name="csrf-token"]');
    if (meta) { e.detail.headers["X-CSRFToken"] = meta.content; }
  });
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-copy]");
    if (!btn) { return; }
    var input = document.querySelector(btn.getAttribute("data-copy"));
    if (!input) { return; }
    var done = function () { var t = btn.textContent; btn.textContent = "Copied"; setTimeout(function () { btn.textContent = t; }, 1500); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(input.value).then(done, function () { input.select(); });
    } else { input.select(); document.execCommand("copy"); done(); }
  });
  document.addEventListener("submit", function (e) {
    var msg = e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { e.preventDefault(); }
  });
  function toBottom() {
    document.querySelectorAll("[data-scroll-bottom]").forEach(function (el) { el.scrollIntoView({ block: "end" }); });
  }
  document.addEventListener("DOMContentLoaded", toBottom);
  document.addEventListener("htmx:afterSwap", function (e) {
    if (e.detail.target && e.detail.target.hasAttribute("data-scroll-bottom")) { toBottom(); }
  });
  if (navigator.share) {
    document.querySelectorAll("[data-share-url]").forEach(function (b) {
      b.hidden = false;
      b.addEventListener("click", function () {
        navigator.share({ title: b.getAttribute("data-share-title") || document.title, url: b.getAttribute("data-share-url") }).catch(function () {});
      });
    });
  }
})();
