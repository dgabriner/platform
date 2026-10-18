// Swagger UI for /docs. A signed-in browser sends its session cookie with "Try it out",
// so cookie API writes need the CSRF header like any other page. Bearer calls skip it.
(function () {
  "use strict";
  var el = document.getElementById("swagger-ui-container");
  if (!el || typeof SwaggerUIBundle === "undefined") return;
  var meta = document.querySelector('meta[name="csrf-token"]');
  var token = meta ? meta.getAttribute("content") : "";
  var config = { url: el.getAttribute("data-spec-url"), dom_id: "#swagger-ui-container" };
  var extra = {};
  try { extra = JSON.parse(el.getAttribute("data-swagger-config") || "{}"); } catch (e) { extra = {}; }
  Object.keys(extra).forEach(function (key) { config[key] = extra[key]; });
  config.requestInterceptor = function (req) {
    var method = (req.method || "GET").toUpperCase();
    var sameOrigin = true;
    try { sameOrigin = new URL(req.url, window.location.href).origin === window.location.origin; } catch (e) { sameOrigin = false; }
    if (token && sameOrigin && ["GET", "HEAD", "OPTIONS"].indexOf(method) === -1) {
      req.headers = req.headers || {};
      req.headers["X-CSRFToken"] = token;
    }
    return req;
  };
  window.ui = SwaggerUIBundle(config);
})();
