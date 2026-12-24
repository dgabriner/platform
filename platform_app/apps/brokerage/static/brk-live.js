// Anonymous Brokerage live updates. Loaded as a file: the page security policy (script-src 'self')
// allows no inline scripts, no eval and no inline handlers, so everything is wired here from data
// attributes. Every page still works with JavaScript off (forms post, the page reloads).
//
//   <script src="brk-live.js" data-unread-url="...">   Messages badge: [data-unread-badge] elements,
//                                                       every 15 s while the page is visible, 60 s hidden
//   [data-chat-poll-url][data-chat-send-url]           a direct thread: poll every 2 s (15 s hidden),
//                                                       insert new bubbles, keep the receipt line under my
//                                                       last bubble, send with a pending bubble and retry
//   [data-chat-poll-url][data-chat-mode="replace"]     a deal room: the same poller; each answer replaces
//                                                       the list (?after=<#brk-after>, 204 = nothing new)
//   form[data-chat-compose]                            Enter sends, Shift+Enter adds a line, the box grows
//                                                       to 5 lines, the send button needs some text
//   input[data-filter-input="#list"]                   hides [data-filter-text] rows that do not match
(function () {
  "use strict";
  var self = document.currentScript;
  var CHAT_FAST = 2000, CHAT_SLOW = 15000, BADGE_FAST = 15000, BADGE_SLOW = 60000;
  var NEAR_BOTTOM = 160, RUN_GAP_MS = 120000, MAX_LINES = 5;

  function isHidden() { return document.visibilityState === "hidden"; }
  function csrfToken() { var m = document.querySelector('meta[name="csrf-token"]'); return m ? m.content : ""; }
  function toArray(list) { return Array.prototype.slice.call(list); }
  function fragment(html) { var t = document.createElement("template"); t.innerHTML = html; return t.content; }
  function removeNode(n) { if (n && n.parentNode) { n.parentNode.removeChild(n); } }

  // Run `task` again and again: fast while the page is visible, slow while hidden, at once when it
  // becomes visible. `task` may return (or resolve to) "stop" (signed out, gone) or "backoff".
  function loop(task, fastMs, slowMs) {
    var timer = null, busy = false, stopped = false, failures = 0;
    function wait() {
      var ms = isHidden() ? slowMs : fastMs;
      if (failures) { ms = Math.min(slowMs * 4, ms * Math.pow(2, failures)); }
      clearTimeout(timer);
      timer = setTimeout(run, ms);
    }
    function run() {
      if (busy || stopped) { return; }
      busy = true;
      clearTimeout(timer);
      Promise.resolve().then(task).then(function (result) {
        if (result === "stop") { stopped = true; }
        failures = result === "backoff" ? Math.min(failures + 1, 5) : 0;
      }, function () { failures = Math.min(failures + 1, 5); }).then(function () {
        busy = false;
        if (!stopped) { wait(); }
      });
    }
    document.addEventListener("visibilitychange", function () {
      if (stopped) { return; }
      if (isHidden()) { wait(); } else { run(); }
    });
    wait();
    return { now: run };
  }

  function get(url, headers) {
    return fetch(url, { credentials: "same-origin", cache: "no-store", headers: headers || {} });
  }

  // A redirect means the session ended (sign-in page); 403 and 404 mean this page is gone for us.
  function verdict(r) {
    if (r.redirected || r.status === 401 || r.status === 403 || r.status === 404) { return "stop"; }
    if (!r.ok) { return "backoff"; }
    return null;
  }

  function nearBottom() {
    var d = document.documentElement;
    return d.scrollHeight - (window.pageYOffset || d.scrollTop) - window.innerHeight < NEAR_BOTTOM;
  }
  function toBottom() { window.scrollTo(0, document.documentElement.scrollHeight); }

  // --- 1. the unread badge ---------------------------------------------------------------------
  function setBadge(n) {
    n = Math.max(0, Math.floor(n));
    toArray(document.querySelectorAll("[data-unread-badge]")).forEach(function (b) {
      b.textContent = String(n);
      b.hidden = n === 0;
      b.setAttribute("aria-label", n + " unread");
    });
  }
  function startBadge() {
    var url = self && self.getAttribute("data-unread-url");
    if (!url || !document.querySelector("[data-unread-badge]")) { return; }
    loop(function () {
      return get(url, { "Accept": "application/json" }).then(function (r) {
        var v = verdict(r);
        if (v) { return v; }
        return r.json().then(function (data) {
          if (data && typeof data.unread === "number") { setBadge(data.unread); }
        });
      });
    }, BADGE_FAST, BADGE_SLOW);
  }

  // --- 2. a deal room: replace the list when something is new -----------------------------------
  function afterValue(root) {
    var input = root.querySelector('input[name="after"]');
    return input ? parseInt(input.value, 10) || 0 : 0;
  }
  function startRoom(box) {
    var url = box.getAttribute("data-chat-poll-url");
    loop(function () {
      var shown = afterValue(box);
      return get(url + (url.indexOf("?") < 0 ? "?" : "&") + "after=" + shown, { "X-Requested-With": "brk-live" })
        .then(function (r) {
          var v = verdict(r);
          if (v) { return v; }
          if (r.status === 204) { return null; }
          return r.text().then(function (html) {
            var frag = fragment(html);
            if (!frag.querySelector('input[name="after"]') || afterValue(frag) < afterValue(box)) { return; }
            // Out-of-band pieces (the "This deal changed" notice) go to their own place on the page.
            toArray(frag.querySelectorAll("[hx-swap-oob]")).forEach(function (el) {
              var target = el.id ? document.getElementById(el.id) : null;
              removeNode(el);
              if (target && !box.contains(target)) {
                el.removeAttribute("hx-swap-oob");
                target.parentNode.replaceChild(el, target);
              }
            });
            var stick = nearBottom();
            while (box.firstChild) { box.removeChild(box.firstChild); }
            box.appendChild(frag);
            if (stick) { toBottom(); }
          });
        });
    }, CHAT_FAST, CHAT_SLOW);
  }
  // The deal room keeps its htmx poll (every 10 s) as the fallback; with this file loaded it is ours.
  document.addEventListener("htmx:beforeRequest", function (e) {
    var elt = e.detail && e.detail.elt;
    if (elt && elt.hasAttribute && elt.hasAttribute("data-chat-poll-url") && elt.hasAttribute("data-live")) {
      e.preventDefault();
    }
  });

  // --- 3. a direct thread: poll, insert, receipts, send ------------------------------------------
  function newToken() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") { return window.crypto.randomUUID(); }
    var bytes = new Uint8Array(16), i;
    if (window.crypto && window.crypto.getRandomValues) { window.crypto.getRandomValues(bytes); }
    else { for (i = 0; i < 16; i++) { bytes[i] = Math.floor(Math.random() * 256); } }
    return toArray(bytes).map(function (b) { return (b + 256).toString(16).slice(1); }).join("");
  }

  function startThread(box) {
    var list = box.querySelector("[data-chat-list]") || box;
    var pollUrl = box.getAttribute("data-chat-poll-url");
    var sendUrl = box.getAttribute("data-chat-send-url");
    var form = box.querySelector("form[data-chat-compose]");
    var errorLine = box.querySelector("[data-chat-error]");
    var lastId = parseInt(box.getAttribute("data-last-id"), 10) || 0;

    function noteLast(id) {
      if (id > lastId) { lastId = id; box.setAttribute("data-last-id", String(id)); }
    }
    function receiptLine() { return list.querySelector("[data-receipt]"); }
    function shownReceipt() { var el = receiptLine(); return el && !el.hidden ? el.textContent.trim() : ""; }
    function setReceipt(text) {
      var el = receiptLine();
      if (!el) { return; }
      var mine = list.querySelectorAll(".brk-m.mine[data-msg]");
      var last = mine[mine.length - 1];
      el.textContent = text || "";
      el.hidden = !text || !last;
      if (last && last.nextSibling !== el) { list.insertBefore(el, last.nextSibling); }
    }
    function showError(text) {
      if (!errorLine) { return; }
      errorLine.textContent = text || "";
      errorLine.hidden = !text;
    }
    function pendingRows() { return toArray(list.querySelectorAll("[data-pending]")); }
    // Rows stay in id order; texts still on their way stay last.
    function placeFor(id) {
      var kids = list.children, i, k, kid;
      for (i = 0; i < kids.length; i++) {
        k = kids[i];
        if (k.hasAttribute("data-pending")) { return k; }
        kid = parseInt(k.getAttribute("data-msg"), 10);
        if (kid && kid > id) { return k; }
      }
      return null;
    }
    function insertRows(html) {
      var added = false;
      toArray(fragment(html).querySelectorAll("[data-msg]")).forEach(function (row) {
        var id = parseInt(row.getAttribute("data-msg"), 10);
        if (!id || list.querySelector('[data-msg="' + id + '"]')) { return; }
        var token = row.getAttribute("data-token");
        if (token) {
          pendingRows().forEach(function (p) { if (p.getAttribute("data-token") === token) { removeNode(p); } });
        }
        list.insertBefore(row, placeFor(id));
        noteLast(id);
        added = true;
      });
      if (added) { removeNode(list.querySelector("[data-chat-empty]")); }
      return added;
    }
    function takeAnswer(r) {
      var receipt = r.headers.get("X-Receipt");
      var last = parseInt(r.headers.get("X-Last-Id"), 10);
      return r.text().then(function (html) {
        var stick = nearBottom();
        var added = insertRows(html);
        if (last) { noteLast(last); }
        setReceipt(receipt);
        return added && stick;
      });
    }

    function poll() {
      var url = pollUrl + "?after=" + lastId + "&receipt=" + encodeURIComponent(shownReceipt());
      return get(url, { "X-Requested-With": "brk-live" }).then(function (r) {
        var v = verdict(r);
        if (v) { return v; }
        if (r.status === 204) { return null; }
        if (r.headers.get("X-Last-Id") === null) { return "stop"; }  // not a chat answer
        return takeAnswer(r).then(function (scroll) { if (scroll) { toBottom(); } });
      });
    }
    loop(poll, CHAT_FAST, CHAT_SLOW);

    if (!form || !sendUrl) { return; }
    var field = form.querySelector("textarea[name=body]");

    function rowTime(row) {
      return parseInt(row.getAttribute("data-ts") || row.getAttribute("data-sent-at"), 10) || 0;
    }
    function pendingBubble(text, token) {
      var rows = list.querySelectorAll(".brk-m");
      var prev = rows[rows.length - 1];
      var row = document.createElement("div");
      var bubble = document.createElement("div");
      row.className = "brk-m mine pending";
      if (prev && prev.classList.contains("mine") && Date.now() - rowTime(prev) <= RUN_GAP_MS) { row.className += " cont"; }
      row.setAttribute("data-pending", "");
      row.setAttribute("data-token", token);
      row.setAttribute("data-sent-at", String(Date.now()));
      bubble.className = "brk-b";
      bubble.textContent = text;
      row.appendChild(bubble);
      return row;
    }
    function failed(row, text, token, why) {
      var stick = nearBottom();
      row.classList.remove("pending");
      row.classList.add("failed");
      if (!row.querySelector(".brk-fail")) {
        var retry = document.createElement("button");
        retry.type = "button";
        retry.className = "brk-fail";
        retry.textContent = "Not delivered. Tap to retry.";
        retry.addEventListener("click", function () { send(text, token, row); });
        row.appendChild(retry);
      }
      showError(why);
      if (stick) { toBottom(); }
    }
    function send(text, token, row) {
      var body = new URLSearchParams();
      body.set("body", text);
      body.set("client_token", token);
      body.set("after", String(lastId));
      row.classList.remove("failed");
      row.classList.add("pending");
      removeNode(row.querySelector(".brk-fail"));
      return fetch(sendUrl, {
        method: "POST", credentials: "same-origin", cache: "no-store", body: body.toString(),
        headers: { "X-CSRFToken": csrfToken(), "X-Requested-With": "brk-live",
                   "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8" }
      }).then(function (r) {
        if (r.ok && !r.redirected && r.headers.get("X-Last-Id") !== null) {
          removeNode(row);
          return takeAnswer(r).then(function () { showError(""); toBottom(); });
        }
        var plain = !r.redirected && (r.headers.get("Content-Type") || "").indexOf("text/plain") === 0;
        return (plain ? r.text() : Promise.resolve("")).then(function (why) { failed(row, text, token, why); });
      }, function () { failed(row, text, token, ""); });
    }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var text = field.value.trim();
      if (!text) { return; }
      var token = newToken();
      var row = pendingBubble(text, token);
      removeNode(list.querySelector("[data-chat-empty]"));
      list.appendChild(row);
      field.value = "";
      syncComposer(form);
      field.focus();
      toBottom();
      send(text, token, row);
    });
  }

  // --- 4. compose boxes: Enter sends, the box grows, the button needs text ------------------------
  function composerOf(el) { return el && el.closest ? el.closest("form[data-chat-compose]") : null; }
  function sizeBox(ta) {
    var cs = window.getComputedStyle(ta);
    var line = parseInt(cs.lineHeight, 10) || 22;
    var edges = (parseInt(cs.borderTopWidth, 10) || 0) + (parseInt(cs.borderBottomWidth, 10) || 0);
    var pads = (parseInt(cs.paddingTop, 10) || 0) + (parseInt(cs.paddingBottom, 10) || 0);
    var max = line * MAX_LINES + pads + edges;
    ta.style.height = "auto";
    var want = ta.scrollHeight + edges;
    ta.style.height = Math.min(want, max) + "px";
    ta.style.overflowY = want > max ? "auto" : "hidden";
  }
  function syncComposer(form) {
    var ta = form.querySelector("textarea");
    var btn = form.querySelector('button[type="submit"]');
    if (!ta) { return; }
    sizeBox(ta);
    if (btn) { btn.disabled = !ta.value.trim(); }
  }
  function syncComposers() { toArray(document.querySelectorAll("form[data-chat-compose]")).forEach(syncComposer); }
  document.addEventListener("input", function (e) {
    var form = composerOf(e.target);
    if (form && e.target.tagName === "TEXTAREA") { syncComposer(form); }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.keyCode === 229) { return; }
    var form = composerOf(e.target);
    if (!form || e.target.tagName !== "TEXTAREA") { return; }
    e.preventDefault();
    if (!e.target.value.trim()) { return; }
    if (typeof form.requestSubmit === "function") { form.requestSubmit(); }
    else { var btn = form.querySelector('button[type="submit"]'); if (btn) { btn.click(); } }
  });
  // The deal room still sends with htmx, which swaps in a fresh, empty box after a send.
  document.addEventListener("htmx:afterSettle", syncComposers);
  document.addEventListener("htmx:oobAfterSwap", syncComposers);

  // --- 5. filter a list as you type -----------------------------------------------------------
  toArray(document.querySelectorAll("[data-filter-input]")).forEach(function (input) {
    var target = document.querySelector(input.getAttribute("data-filter-input"));
    if (!target) { return; }
    input.addEventListener("input", function () {
      var q = input.value.trim().toLowerCase();
      toArray(target.querySelectorAll("[data-filter-text]")).forEach(function (row) {
        row.hidden = q !== "" && row.getAttribute("data-filter-text").indexOf(q) < 0;
      });
    });
  });

  // --- start ------------------------------------------------------------------------------------
  startBadge();
  toArray(document.querySelectorAll("[data-chat-poll-url]")).forEach(function (box) {
    box.setAttribute("data-live", "");
    if (box.getAttribute("data-chat-mode") === "replace") { startRoom(box); }
    else if (box.hasAttribute("data-chat-send-url")) {
      startThread(box);
      if (!location.hash || location.hash === "#compose") {
        toBottom();
        window.addEventListener("load", function () { toBottom(); });
      }
    }
  });
  syncComposers();
})();
