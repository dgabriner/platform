// Counterparty page helpers. Loaded as a file (the page security policy allows no inline scripts).
//   <button data-copy="#input-id">Copy</button>     copies an input's value
//   <form data-confirm="Are you sure?">              asks before submitting
//   <div data-scroll-bottom>                          scrolls to the end on load and after htmx swaps
//   <button data-theme-toggle>                        device, dark, light; kept in the cp_theme cookie
//   <button data-cmd-open> and <dialog id="cp-cmd">   search and go to; "/" or Ctrl+K opens it
//   .cp-book                                          j and k move between rows, Enter opens one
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

  // Theme: device (no cookie), then dark, then light. The server renders data-theme from the cookie.
  var root = document.documentElement;
  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-theme-toggle]");
    if (!t) { return; }
    var now = root.getAttribute("data-theme") || "";
    var next = now === "" ? "dark" : (now === "dark" ? "light" : "");
    if (next) {
      root.setAttribute("data-theme", next);
      document.cookie = "cp_theme=" + next + "; path=/; max-age=31536000; SameSite=Lax";
    } else {
      root.removeAttribute("data-theme");
      document.cookie = "cp_theme=; path=/; max-age=0; SameSite=Lax";
    }
    t.setAttribute("aria-label", "Colour theme: " + (next || "device"));
  });

  // Search and go to: a dialog with the book search and the main pages.
  var cmd = document.getElementById("cp-cmd");
  function typing(el) {
    return el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  }
  function openCmd() {
    if (!cmd || cmd.open || typeof cmd.showModal !== "function") { return; }
    cmd.showModal();
    var q = cmd.querySelector("input[name=q]");
    if (q) { q.value = ""; q.dispatchEvent(new Event("input")); q.focus(); }
  }
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-cmd-open]")) { openCmd(); }
    else if (cmd && e.target === cmd) { cmd.close(); }
  });
  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented || e.altKey) { return; }
    var k = e.key;
    var mac = /Mac|iPhone|iPad/.test(navigator.platform || "");
    if (!cmd || cmd.open) { return; }
    if ((k === "k" || k === "K") && (mac ? e.metaKey : e.ctrlKey) && !typing(document.activeElement)) { e.preventDefault(); openCmd(); return; }
    if (e.ctrlKey || e.metaKey || typing(document.activeElement)) { return; }
    if (k === "/") { e.preventDefault(); openCmd(); return; }
    var book = document.querySelector(".cp-book");
    if (!book || (k !== "j" && k !== "k")) { return; }
    var rows = Array.prototype.slice.call(book.querySelectorAll("a.brk-deal"));
    if (!rows.length) { return; }
    var i = rows.indexOf(document.activeElement);
    i = k === "j" ? Math.min(rows.length - 1, i + 1) : Math.max(0, i < 0 ? 0 : i - 1);
    e.preventDefault();
    rows[i].focus();
    rows[i].scrollIntoView({ block: "nearest" });
  });
})();
