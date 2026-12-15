"use strict";

(function () {
  var PROTOCOL = "livingproof-view/1";
  var SVG_NS = "http://www.w3.org/2000/svg";
  var DOCS_URL = "https://docs.livingprooflabs.com/livingproof-evaluator-run/";
  var PRIMARY_IDS = ["completeness", "termination", "recording"];
  var THEME_TOKENS = [
    "bg",
    "surface",
    "text",
    "muted",
    "border",
    "link",
    "pass",
    "fail",
    "inconclusive",
    "font"
  ];
  var ALLOWED_SVG_TAGS = {
    svg: true,
    title: true,
    desc: true,
    rect: true,
    line: true,
    circle: true,
    polygon: true,
    polyline: true,
    path: true,
    text: true,
    tspan: true,
    g: true
  };
  var ALLOWED_SVG_ATTRS = {
    viewBox: true,
    width: true,
    height: true,
    role: true,
    "aria-labelledby": true,
    id: true,
    "font-family": true,
    "font-size": true,
    "font-weight": true,
    "text-anchor": true,
    x: true,
    y: true,
    rx: true,
    ry: true,
    cx: true,
    cy: true,
    r: true,
    x1: true,
    y1: true,
    x2: true,
    y2: true,
    d: true,
    points: true,
    fill: true,
    stroke: true,
    "stroke-width": true,
    "stroke-dasharray": true,
    opacity: true,
    transform: true
  };
  var SVG_TEXT_TAGS = {
    title: true,
    desc: true
  };

  var app = document.getElementById("app");
  var nextReadId = 0;
  var pendingReads = Object.create(null);
  var rendered = false;

  function send(message) {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(Object.assign({ protocol: PROTOCOL }, message), "*");
    }
  }

  function measureHeight() {
    if (!app) {
      return 0;
    }
    return Math.ceil(app.getBoundingClientRect().bottom + window.scrollY);
  }

  function reportHeight() {
    var h = measureHeight();
    if (!rendered) {
      rendered = true;
      send({ type: "rendered", height: h });
    } else {
      send({ type: "resize", height: h });
    }
  }

  function applyTheme(theme) {
    if (!theme || typeof theme !== "object") {
      return;
    }
    var root = document.documentElement;
    if (theme.scheme === "dark" || theme.scheme === "light") {
      root.style.colorScheme = theme.scheme;
    }
    var tokens = theme.tokens;
    if (!tokens || typeof tokens !== "object") {
      return;
    }
    for (var i = 0; i < THEME_TOKENS.length; i += 1) {
      var key = THEME_TOKENS[i];
      var val = tokens[key];
      if (typeof val === "string" && val !== "") {
        root.style.setProperty("--" + key, val);
      }
    }
  }

  function readArtifactText(path) {
    return new Promise(function (resolve) {
      nextReadId += 1;
      var id = "read-" + nextReadId;
      var timer = window.setTimeout(function () {
        if (Object.prototype.hasOwnProperty.call(pendingReads, id)) {
          delete pendingReads[id];
          resolve(null);
        }
      }, 8000);
      pendingReads[id] = function (reply) {
        window.clearTimeout(timer);
        if (reply && reply.ok === true && typeof reply.text === "string") {
          resolve(reply.text);
        } else {
          resolve(null);
        }
      };
      send({ type: "read", id: id, path: path });
    });
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (typeof text === "string") {
      node.textContent = text;
    }
    return node;
  }

  function checkBadge(check) {
    if (!check || check.applicable === false) {
      return { text: "Not checked", tone: "inconclusive" };
    }
    if (check.success === true) {
      return { text: "Passed", tone: "pass" };
    }
    return { text: "Failed", tone: "fail" };
  }

  function fallbackLead(run, byId) {
    var comp = byId.completeness;
    var term = byId.termination;
    var rec = byId.recording;
    if (!comp && !term && !rec) {
      if (run && run.test_system_status === "COMPLETED") {
        return "The integrity checks passed.";
      }
      if (run && run.test_system_status === "ERROR") {
        return "An integrity check found a problem.";
      }
      return "Run integrity checks were not applicable.";
    }
    var parts = [];
    if (comp) {
      parts.push(
        comp.applicable === false
          ? "trial completeness was not checked"
          : comp.success
            ? "the trial ran to the end"
            : "the trial had completeness findings"
      );
    }
    if (term) {
      parts.push(
        term.applicable === false
          ? "termination was not checked"
          : term.success
            ? "stopped for an allowed reason"
            : "stopped for a disallowed or missing reason"
      );
    }
    if (rec) {
      parts.push(
        rec.applicable === false
          ? "no recording was checked"
          : rec.success
            ? "its recording is complete"
            : "its recording had issues"
      );
    }
    var sentence = parts.join(", ");
    return sentence.charAt(0).toUpperCase() + sentence.slice(1) + ".";
  }

  function fallbackSummary(check) {
    if (!check || check.applicable === false) {
      return "Not checked for this run.";
    }
    if (check.success === true) {
      return "Passed.";
    }
    var findings = Array.isArray(check.findings) ? check.findings : [];
    if (findings.length > 0 && typeof findings[0].summary === "string") {
      return findings[0].summary;
    }
    return "Failed.";
  }

  function renderCheckCard(check) {
    var card = el("article", "check-card");
    var header = el("div", "check-header");
    var titleText =
      typeof check.title === "string" && check.title !== ""
        ? check.title
        : String(check.id || "Check");
    header.appendChild(el("h2", "check-title", titleText));

    var badgeInfo = checkBadge(check);
    var badge = el("span", "badge", badgeInfo.text);
    badge.dataset.tone = badgeInfo.tone;
    header.appendChild(badge);
    card.appendChild(header);

    if (typeof check.description === "string" && check.description !== "") {
      card.appendChild(el("p", "check-desc", check.description));
    }

    var summaryText =
      typeof check.summary === "string" && check.summary !== ""
        ? check.summary
        : fallbackSummary(check);
    card.appendChild(el("p", "check-summary", summaryText));

    var findings = Array.isArray(check.findings) ? check.findings : [];
    if (findings.length > 0) {
      var list = el("ul", "check-findings");
      for (var i = 0; i < findings.length; i += 1) {
        var f = findings[i];
        var item = el("li");
        if (f && typeof f.trial_id === "string" && f.trial_id !== "") {
          item.appendChild(el("span", "finding-trial", f.trial_id + ": "));
        }
        var fText =
          f && typeof f.summary === "string" && f.summary !== ""
            ? f.summary
            : f && typeof f.category === "string"
              ? f.category
              : "Finding";
        item.appendChild(document.createTextNode(fText));
        list.appendChild(item);
      }
      card.appendChild(list);
    }

    return card;
  }

  function isSafePaintValue(value) {
    var trimmed = String(value || "").trim();
    if (!trimmed || /url\s*\(/i.test(trimmed)) {
      return false;
    }
    return (
      trimmed === "none" ||
      trimmed === "currentColor" ||
      trimmed === "transparent" ||
      /^#[0-9a-fA-F]{3,8}$/.test(trimmed) ||
      /^var\(--[a-z0-9-]+(?:\s*,\s*(?:#[0-9a-fA-F]{3,8}|[a-zA-Z]+))?\)$/.test(trimmed) ||
      /^[a-zA-Z]+$/.test(trimmed)
    );
  }

  function cloneSafeSvgNode(source) {
    if (!source) {
      return null;
    }
    if (source.nodeType === 3) {
      return document.createTextNode(source.nodeValue || "");
    }
    if (source.nodeType !== 1) {
      return null;
    }
    var tag = source.localName;
    if (!Object.prototype.hasOwnProperty.call(ALLOWED_SVG_TAGS, tag)) {
      return null;
    }
    var target = document.createElementNS(SVG_NS, tag);
    var attrs = source.attributes;
    for (var i = 0; i < attrs.length; i += 1) {
      var name = attrs[i].name;
      if (Object.prototype.hasOwnProperty.call(ALLOWED_SVG_ATTRS, name)) {
        var value = attrs[i].value;
        if ((name === "fill" || name === "stroke") && !isSafePaintValue(value)) {
          continue;
        }
        target.setAttribute(name, value);
      }
    }
    if (Object.prototype.hasOwnProperty.call(SVG_TEXT_TAGS, tag)) {
      target.textContent = source.textContent || "";
      return target;
    }
    var children = source.childNodes;
    for (var j = 0; j < children.length; j += 1) {
      var child = cloneSafeSvgNode(children[j]);
      if (child !== null) {
        target.appendChild(child);
      }
    }
    return target;
  }

  function parseTimelineSvg(svgText) {
    var parser = new DOMParser();
    var doc = parser.parseFromString(svgText, "image/svg+xml");
    if (!doc || doc.getElementsByTagName("parsererror").length > 0) {
      return null;
    }
    var root = doc.documentElement;
    if (!root || root.localName !== "svg") {
      return null;
    }
    var safeSvg = cloneSafeSvgNode(root);
    if (!safeSvg) {
      return null;
    }
    var titleEl = root.querySelector("title");
    var descEl = root.querySelector("desc");
    return {
      svg: safeSvg,
      title: titleEl && titleEl.textContent ? titleEl.textContent.trim() : "",
      description: descEl && descEl.textContent ? descEl.textContent.trim() : ""
    };
  }

  function findTimelineFile(files) {
    if (!Array.isArray(files)) {
      return null;
    }
    for (var i = 0; i < files.length; i += 1) {
      var f = files[i];
      if (!f || typeof f.path !== "string") {
        continue;
      }
      if (f.path === "recording-timeline.svg" || f.path.slice(-23) === "/recording-timeline.svg") {
        return f;
      }
    }
    for (var j = 0; j < files.length; j += 1) {
      var candidate = files[j];
      if (
        candidate &&
        candidate.role === "evaluator-output" &&
        candidate.mediaType === "image/svg+xml"
      ) {
        return candidate;
      }
    }
    return null;
  }

  function formatTimestamp(iso) {
    if (typeof iso !== "string" || iso === "") {
      return "Unknown time";
    }
    var parsed = new Date(iso);
    if (Number.isNaN(parsed.getTime())) {
      return iso;
    }
    return parsed.toISOString().replace("T", " ").replace(".000Z", " UTC").replace("Z", " UTC");
  }

  async function render(payload) {
    var result = payload && payload.result ? payload.result : {};
    var integrity = result.integrity || {};
    var run = integrity.run || {};
    var checks = Array.isArray(integrity.checks) ? integrity.checks : [];
    var byId = Object.create(null);
    for (var i = 0; i < checks.length; i += 1) {
      if (checks[i] && typeof checks[i].id === "string") {
        byId[checks[i].id] = checks[i];
      }
    }

    var fragment = document.createDocumentFragment();

    var leadText =
      typeof run.summary === "string" && run.summary !== ""
        ? run.summary
        : fallbackLead(run, byId);
    var lead = el("p", "lead", leadText);
    if (run.test_system_status === "COMPLETED") {
      lead.dataset.tone = "pass";
    } else if (run.test_system_status === "ERROR") {
      lead.dataset.tone = "fail";
    } else {
      lead.dataset.tone = "inconclusive";
    }
    fragment.appendChild(lead);

    var grid = el("section", "checks-grid");
    grid.setAttribute("aria-label", "Run integrity checks");
    for (var p = 0; p < PRIMARY_IDS.length; p += 1) {
      var check = byId[PRIMARY_IDS[p]];
      if (check) {
        grid.appendChild(renderCheckCard(check));
      }
    }
    if (grid.childNodes.length > 0) {
      fragment.appendChild(grid);
    }

    var extraChecks = [];
    for (var c = 0; c < checks.length; c += 1) {
      var extra = checks[c];
      if (!extra || PRIMARY_IDS.indexOf(extra.id) !== -1) {
        continue;
      }
      extraChecks.push(extra);
    }
    if (extraChecks.length > 0) {
      var extraWrap = el("section", "extra-checks");
      extraWrap.appendChild(el("h2", "extra-heading", "Configuration and lock checks"));
      var extraGrid = el("div", "extra-list");
      for (var e = 0; e < extraChecks.length; e += 1) {
        extraGrid.appendChild(renderCheckCard(extraChecks[e]));
      }
      extraWrap.appendChild(extraGrid);
      fragment.appendChild(extraWrap);
    }

    var timelineFile = findTimelineFile(payload ? payload.files : []);
    if (timelineFile) {
      var svgText = await readArtifactText(timelineFile.path);
      var parsedSvg = svgText ? parseTimelineSvg(svgText) : null;
      if (parsedSvg) {
        var figure = el("figure", "timeline-figure");
        var svgTitle =
          typeof timelineFile.title === "string" && timelineFile.title !== ""
            ? timelineFile.title
            : parsedSvg.title || "Recording over time";
        figure.appendChild(el("h2", "timeline-title", svgTitle));
        var canvas = el("div", "timeline-canvas");
        canvas.appendChild(parsedSvg.svg);
        figure.appendChild(canvas);
        var captionText =
          typeof timelineFile.description === "string" && timelineFile.description !== ""
            ? timelineFile.description
            : parsedSvg.description;
        if (captionText) {
          figure.appendChild(el("figcaption", "timeline-caption", captionText));
        }
        fragment.appendChild(figure);
      } else {
        fragment.appendChild(el("p", "status", "The recording timeline image could not be displayed."));
      }
    }

    var footer = el("footer", "view-footer");
    var meta = el("div", "footer-meta");
    var timestamps = result.timestamps || {};
    var checkedAt = timestamps.completed_at || timestamps.started_at;
    if (typeof checkedAt === "string" && checkedAt !== "") {
      var timeWrap = el("span", null, "Checked ");
      var timeEl = el("time", null, formatTimestamp(checkedAt));
      timeEl.setAttribute("datetime", checkedAt);
      timeWrap.appendChild(timeEl);
      meta.appendChild(timeWrap);
      var sep = el("span", "footer-sep", " \u00b7 ");
      sep.setAttribute("aria-hidden", "true");
      meta.appendChild(sep);
    }
    var evaluator = result.evaluator || {};
    var evalName =
      typeof evaluator.display_name === "string" && evaluator.display_name !== ""
        ? evaluator.display_name
        : "Run Integrity";
    var evalVer =
      typeof evaluator.version === "string" && evaluator.version !== ""
        ? " v" + evaluator.version
        : "";
    meta.appendChild(el("span", null, "By " + evalName + evalVer));
    footer.appendChild(meta);

    var link = el("a", "docs-link", "Documentation");
    link.href = DOCS_URL;
    link.addEventListener("click", function (event) {
      event.preventDefault();
      send({ type: "open", url: DOCS_URL });
    });
    footer.appendChild(link);
    fragment.appendChild(footer);

    while (app.firstChild) {
      app.removeChild(app.firstChild);
    }
    app.appendChild(fragment);
    reportHeight();
  }

  window.addEventListener("message", function (event) {
    if (event.source !== window.parent) {
      return;
    }
    var data = event.data;
    if (!data || typeof data !== "object" || data.protocol !== PROTOCOL) {
      return;
    }
    if (data.type === "theme") {
      applyTheme(data.theme);
      return;
    }
    if (data.type === "file" && typeof data.id === "string") {
      var handler = pendingReads[data.id];
      if (handler) {
        delete pendingReads[data.id];
        handler(data);
      }
      return;
    }
    if (data.type === "init") {
      applyTheme(data.theme);
      render(data).catch(function () {
        send({ type: "error" });
      });
    }
  });

  if (typeof ResizeObserver === "function" && app) {
    var ro = new ResizeObserver(function () {
      if (rendered) {
        reportHeight();
      }
    });
    ro.observe(app);
  }

  send({ type: "ready" });
})();
