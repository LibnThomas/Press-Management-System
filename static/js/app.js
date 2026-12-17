/* Press Management - shared front-end helpers (no build step, no dependencies). */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }

  // name of Django's CSRF cookie (CSRF_COOKIE_NAME in settings), given by the page
  const CSRF_META = document.querySelector('meta[name="csrf-cookie"]');
  const CSRF_COOKIE = (CSRF_META && CSRF_META.content) || "csrftoken";

  /** Call the REST API. Throws Error(detail) on failure. */
  // answers that come from Cloudflare when it can't reach the app (bad gateway, time-outs, 52x, 530)
  const UNREACHABLE = [502, 503, 504, 520, 521, 522, 523, 524, 525, 526, 527, 530];
  // keep the app's own "can't reach the system" page on this device (templates/sw.js); https and localhost only
  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", () => { navigator.serviceWorker.register("/sw.js").catch(() => {}); });
  }

  async function api(url, options) {
    options = options || {};
    const method = (options.method || "GET").toUpperCase();
    const headers = { "Accept": "application/json" };
    let body;
    if (options.form) {
      body = options.form; // FormData
    } else if (options.data !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.data);
    }
    if (method !== "GET") headers["X-CSRFToken"] = getCookie(CSRF_COOKIE);
    let res;
    try {
      res = await fetch(url, { method, headers, body, credentials: "same-origin" });
    } catch (e) {
      throw new Error("Cannot reach the server. Please check your connection.");
    }
    if (res.status === 403 && method === "GET" && !url.includes("/auth/")) {
      // session expired
      const text = await res.text();
      if (text.includes("credentials were not provided")) { window.location = "/login/"; }
      throw new Error(safeDetail(text) || "You do not have permission to do this.");
    }
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
    if (UNREACHABLE.includes(res.status) && !(data && data.detail)) {
      // Cloudflare (or the network) answered instead of the app: its error page is not a message to show
      throw new Error("The system can't be reached right now. Please try again in a moment.");
    }
    if (!res.ok) {
      const msg = (data && (data.detail || data.message)) || res.statusText || "Request failed.";
      const err = new Error(msg);
      err.data = data; err.status = res.status;
      if (data && data.code === "subscription_locked") {
        // the system is locked until the subscription is renewed: explain in the renewal pop-up
        err.subscription = true;
        renewal({});
      }
      throw err;
    }
    return data;
  }
  function safeDetail(text) { try { return JSON.parse(text).detail; } catch (e) { return ""; } }

  /* ----------------------------------------------------------- toast */
  function toast(message, type) {
    let box = $(".toasts");
    if (!box) { box = document.createElement("div"); box.className = "toasts"; document.body.appendChild(box); }
    const t = document.createElement("div");
    t.className = "toast " + (type || "success");
    t.textContent = message;
    box.appendChild(t);
    setTimeout(() => { t.style.opacity = "0"; t.style.transition = "opacity .3s"; }, 3800);
    setTimeout(() => t.remove(), 4200);
  }
  const ok = (m) => toast(m, "success");
  const fail = (e) => { if (e && e.subscription) return; toast(e && e.message ? e.message : String(e), "error"); };

  /* ----------------------------------------------------------- modals */
  function modal(html, opts) {
    opts = opts || {};
    const back = document.createElement("div");
    back.className = "modal-backdrop";
    back.innerHTML = '<div class="modal ' + (opts.wide ? "wide" : "") + '" role="dialog" aria-modal="true">' + html + "</div>";
    document.body.appendChild(back);
    const close = () => back.remove();
    back.addEventListener("click", (e) => { if (e.target === back && !opts.sticky) close(); });
    document.addEventListener("keydown", function esc(e) { if (e.key === "Escape") { close(); document.removeEventListener("keydown", esc); } });
    return { el: back, close };
  }

  /** Pop-up confirmation. Resolves true / false. */
  function confirmBox(message, options) {
    options = options || {};
    return new Promise((resolve) => {
      const m = modal(
        "<h3>" + esc(options.title || "Please confirm") + "</h3><p>" + esc(message) + "</p>" +
        '<div class="form-actions"><button class="btn secondary" data-no>' + esc(options.cancelText || "Cancel") +
        '</button><button class="btn ' + (options.danger ? "danger" : "") + '" data-yes>' + esc(options.okText || "OK") + "</button></div>");
      $("[data-yes]", m.el).focus();
      $("[data-yes]", m.el).onclick = () => { m.close(); resolve(true); };
      $("[data-no]", m.el).onclick = () => { m.close(); resolve(false); };
      m.el.addEventListener("click", (e) => { if (e.target === m.el) resolve(false); });
    });
  }

  function alertBox(message, title) {
    return new Promise((resolve) => {
      const m = modal("<h3>" + esc(title || "Message") + "</h3><p>" + esc(message) + '</p><div class="form-actions"><button class="btn" data-yes>OK</button></div>');
      $("[data-yes]", m.el).focus();
      $("[data-yes]", m.el).onclick = () => { m.close(); resolve(); };
    });
  }

  /* --------------------------------------------------------- formatting */
  /**
   * The record of a list whose number (code, e.g. "CUS-0005") matches what was typed:
   * "CUS-0005", "cus5", "0005" and "5" all find CUS-0005.
   */
  function byCode(rows, typed, field) {
    field = field || "code";
    const t = String(typed == null ? "" : typed).trim();
    if (!t || !rows) return null;
    const exact = rows.find((r) => String(r[field] || "").toLowerCase() === t.toLowerCase());
    if (exact) return exact;
    const m = t.match(/^#?\s*([A-Za-z]*)\s*[-\/ ]?\s*(\d+)$/);
    if (!m) return null;
    const n = parseInt(m[2], 10), letters = m[1].toLowerCase();
    return rows.find((r) => {
      const c = String(r[field] || ""), d = c.match(/(\d+)\s*$/);
      return d && parseInt(d[1], 10) === n && (!letters || c.toLowerCase().startsWith(letters));
    }) || null;
  }

  function esc(v) {
    return String(v === null || v === undefined ? "" : v)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function num(v) { const n = parseFloat(String(v === undefined || v === null ? "" : v).replace(/,/g, "")); return isNaN(n) ? 0 : n; }
  function money(v) {
    return num(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function round2(v) { return Math.round(num(v) * 100) / 100; }
  function date(v) {
    if (!v) return "";
    const s = String(v).slice(0, 10).split("-");
    return s.length === 3 ? s[2] + "-" + s[1] + "-" + s[0] : v;
  }
  function dateTime(v) {
    if (!v) return "";
    const d = new Date(v);
    return isNaN(d) ? v : d.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
  }
  function today() {
    const d = new Date();
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }
  function badge(status, label) {
    return '<span class="badge ' + esc(status) + '">' + esc(label || status) + "</span>";
  }
  function debounce(fn, ms) { let t; return function () { clearTimeout(t); const a = arguments; t = setTimeout(() => fn.apply(this, a), ms || 250); }; }
  function params() { return new URLSearchParams(window.location.search); }
  function pathId() { const m = window.location.pathname.match(/\/(\d+)\/?$/); return m ? m[1] : null; }

  /* ------------------------------------------------------------- tables */
  /**
   * renderTable(el, {columns: [{key, label, render(row), num, cls}], rows, empty, onRowClick(row, tr), rowClass(row)})
   */
  function renderTable(el, cfg) {
    const cols = cfg.columns;
    const old = el.querySelector(".table-wrap");
    if (old && fitObserver) fitObserver.unobserve(old);
    let html = '<div class="table-wrap' + (cfg.scroll ? " scroll-y" : "") + '"><table class="data"><thead><tr>';
    cols.forEach((c) => { html += '<th class="' + (c.num ? "num " : "") + (c.cls || "") + '">' + esc(c.label) + "</th>"; });
    html += "</tr></thead><tbody>";
    if (!cfg.rows || !cfg.rows.length) {
      html += '<tr class="empty"><td colspan="' + cols.length + '">' + esc(cfg.empty || "No records found.") + "</td></tr>";
    } else {
      cfg.rows.forEach((row, i) => {
        const extra = cfg.rowClass ? cfg.rowClass(row) : "";
        html += '<tr data-i="' + i + '" class="' + (cfg.onRowClick ? "clickable " : "") + extra + '">';
        cols.forEach((c) => {
          const val = c.render ? c.render(row) : esc(row[c.key]);
          html += '<td class="' + (c.num ? "num " : "") + (c.cls || "") + '" data-label="' + esc(c.label || "") + '">' + (val === undefined ? "" : val) + "</td>";
        });
        html += "</tr>";
      });
    }
    html += "</tbody></table></div>";
    el.innerHTML = html;
    watchFit($(".table-wrap", el));
    if (cfg.onRowClick) {
      $$("tbody tr[data-i]", el).forEach((tr) => {
        tr.addEventListener("click", (e) => {
          if (e.target.closest("button, a, input, select")) return;
          $$("tr.selected", el).forEach((x) => x.classList.remove("selected"));
          tr.classList.add("selected");
          cfg.onRowClick(cfg.rows[+tr.dataset.i], tr);
        });
      });
    }
    $$("[data-action]", el).forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const tr = btn.closest("tr[data-i]");
        if (cfg.onAction) cfg.onAction(btn.dataset.action, cfg.rows[+tr.dataset.i], btn);
      });
    });
  }

  /* ------------------------------------------- delete button in table rows */
  const TRASH = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6"/></svg>';
  /**
   * rowDelete({what, name(row), id(row), url(row), warning(row), done(row)})
   * gives {column, onAction} for renderTable: a Delete button in each row that asks for
   * confirmation in a pop-up, deletes the record and calls done().
   */
  function rowDelete(cfg) {
    return {
      column: { label: "", cls: "row-del", render: (r) =>
        '<button type="button" class="btn-del" data-action="delete" title="Delete" aria-label="Delete ' + esc(cfg.name(r)) + '">' + TRASH + "</button>" },
      onAction: async (action, row, btn) => {
        if (action !== "delete") return;
        const id = cfg.id ? cfg.id(row) : "";
        const warning = cfg.warning ? cfg.warning(row) : "";
        const message = "Delete " + cfg.what + " \u201c" + cfg.name(row) + "\u201d" + (id !== "" && id !== undefined && id !== null ? " (" + id + ")" : "") + "?" +
          (warning ? "\n\n" + warning : "") + "\n\nThis can't be undone.";
        if (!(await confirmBox(message, { title: "Delete " + cfg.what, danger: true, okText: "Delete" }))) return;
        btn.disabled = true;
        try {
          const r = await api(cfg.url(row), { method: "DELETE" });
          ok((r && r.detail) || "Deleted.");
          if (cfg.done) cfg.done(row);
        } catch (err) { btn.disabled = false; fail(err); }
      },
    };
  }

  /* ----------------------------------------- tables on phones: one card per row */
  // When a list is wider than a phone screen, each row is shown as a small card with the
  // column names beside the values (no sideways scrolling). Bigger screens keep the table.
  const STACK_MAX = 900;
  let fitObserver = null;
  function fitTable(wrap) {
    const table = wrap && wrap.querySelector("table.data");
    if (!table) return;
    const width = wrap.clientWidth;
    if (!width || String(width) === wrap.dataset.fitW) return;
    wrap.dataset.fitW = String(width);
    table.classList.remove("stack");
    if (window.innerWidth <= STACK_MAX && table.scrollWidth > width + 2) table.classList.add("stack");
  }
  function watchFit(wrap) {
    if (!wrap) return;
    fitTable(wrap);
    if (!window.ResizeObserver) return;
    if (!fitObserver) fitObserver = new ResizeObserver((entries) => entries.forEach((e) => fitTable(e.target)));
    fitObserver.observe(wrap);
  }

  /* -------------------------------------------------------------- forms */
  function readForm(form) {
    const data = {};
    $$("[name]", form).forEach((el) => {
      if (el.type === "checkbox") {
        if (el.dataset.list) {
          data[el.name] = data[el.name] || [];
          if (el.checked) data[el.name].push(el.value);
        } else data[el.name] = el.checked;
      } else if (el.type === "radio") {
        if (el.checked) data[el.name] = el.value;
      } else {
        data[el.name] = el.value.trim ? el.value.trim() : el.value;
      }
    });
    return data;
  }
  function fillForm(form, data) {
    $$("[name]", form).forEach((el) => {
      if (!(el.name in data)) return;
      const v = data[el.name];
      if (el.type === "checkbox") {
        el.checked = el.dataset.list ? (Array.isArray(v) && v.includes(el.value)) : !!v;
      } else if (el.type === "radio") {
        el.checked = String(v) === el.value;
      } else {
        el.value = v === null || v === undefined ? "" : v;
      }
    });
  }
  function clearForm(form) {
    $$("[name]", form).forEach((el) => {
      if (el.type === "checkbox" || el.type === "radio") el.checked = false;
      else if (!el.dataset.keep) el.value = el.dataset.default || "";
    });
  }
  /** Fill a <datalist> or <select> with values (strings or {value,label}). */
  function setOptions(el, values, placeholder) {
    if (typeof el === "string") el = $(el);
    if (!el) return;
    let html = placeholder !== undefined ? '<option value="">' + esc(placeholder) + "</option>" : "";
    (values || []).forEach((v) => {
      const value = typeof v === "object" ? v.value : v;
      const label = typeof v === "object" ? v.label : v;
      html += '<option value="' + esc(value) + '">' + (el.tagName === "DATALIST" ? "" : esc(label)) + "</option>";
    });
    el.innerHTML = html;
  }
  function busy(btn, on) {
    if (!btn) return;
    if (on) { btn.dataset.text = btn.innerHTML; btn.disabled = true; btn.innerHTML = "Please wait…"; }
    else { btn.disabled = false; if (btn.dataset.text) btn.innerHTML = btn.dataset.text; }
  }

  /* ------------------------------------------------------------- tabs */
  function tabs(root) {
    $$(".tabs", root).forEach((bar) => {
      const buttons = $$("button[data-tab]", bar);
      buttons.forEach((b) => b.addEventListener("click", () => {
        buttons.forEach((x) => x.classList.toggle("active", x === b));
        const scope = bar.parentElement;
        $$(":scope > .tab-panel", scope).forEach((p) => p.classList.toggle("active", p.id === b.dataset.tab));
      }));
    });
  }

  /* ------------------------------------------------ eye button on passwords */
  const EYE = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
  const EYE_OFF = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';
  /** Add a show / hide button to every password box inside root. */
  function passwordEyes(root) {
    $$('input[type="password"]', root || document).forEach((input) => {
      if (input.dataset.eye) return;
      input.dataset.eye = "1";
      const wrap = document.createElement("span");
      wrap.className = "pw-wrap";
      input.parentNode.insertBefore(wrap, input);
      wrap.appendChild(input);
      const btn = document.createElement("button");
      btn.type = "button"; btn.className = "pw-eye"; btn.innerHTML = EYE;
      btn.setAttribute("aria-label", "Show password"); btn.title = "Show password";
      btn.addEventListener("click", () => {
        const show = input.type === "password";
        input.type = show ? "text" : "password";
        btn.innerHTML = show ? EYE_OFF : EYE;
        const label = show ? "Hide password" : "Show password";
        btn.setAttribute("aria-label", label); btn.title = label;
        input.focus();
      });
      wrap.appendChild(btn);
    });
  }

  /* ---------------------------------------------- account menu (top right) */
  function userMenu() {
    const btn = $("[data-user-menu]"), menu = $("#user-dropdown");
    if (!btn || !menu) return;
    const close = () => { menu.hidden = true; btn.setAttribute("aria-expanded", "false"); };
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const open = menu.hidden;
      menu.hidden = !open; btn.setAttribute("aria-expanded", String(open));
      if (open) { const first = $("a", menu); if (first) first.focus(); }
    });
    document.addEventListener("click", (e) => { if (!menu.hidden && !menu.contains(e.target)) close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !menu.hidden) { close(); btn.focus(); } });
  }

  /* ------------------------------------ modules turned off by the master */
  // Links that lead to a turned-off module are hidden (everyone) or marked "Off" (master).
  // The server blocks those pages and their data anyway; this only tidies the screen.
  function matchRule(rule, url) {
    const path = url.pathname, q = url.searchParams;
    if (rule.regex) { if (!new RegExp(rule.regex).test(path)) return false; }
    else if (rule.exact) { if (path !== rule.path) return false; }
    else if (!path.startsWith(rule.path)) return false;
    if ((rule.present || []).some((p) => !q.has(p))) return false;
    if ((rule.absent || []).some((p) => q.has(p))) return false;
    if (Object.entries(rule.equals || {}).some(([k, v]) => q.get(k) !== v)) return false;
    if (Object.entries(rule.differs || {}).some(([k, v]) => q.get(k) === v)) return false;
    return true;
  }
  let modulesOff = null;
  function readModulesOff() {
    if (modulesOff !== null) return modulesOff;
    const el = document.getElementById("modules-off");
    try { modulesOff = el ? JSON.parse(el.textContent) : { modules: [] }; } catch (e) { modulesOff = { modules: [] }; }
    return modulesOff;
  }
  function applyModulesOff(root) {
    const cfg = readModulesOff();
    if (!cfg.modules || !cfg.modules.length) return;
    const links = root.matches && root.matches("a[href]") ? [root] : $$("a[href]", root);
    links.forEach((a) => {
      const href = a.getAttribute("href");
      if (!href || href.charAt(0) === "#" || href.indexOf("javascript:") === 0) return;
      let url;
      try { url = new URL(href, window.location.origin); } catch (e) { return; }
      if (url.origin !== window.location.origin) return;
      if (!cfg.modules.some((m) => m.rules.some((r) => matchRule(r, url)))) return;
      if (cfg.hide) { const li = a.closest("li"); (li || a).classList.add("module-hidden"); }
      else a.classList.add("module-off");
    });
    if (cfg.hide) {
      const gone = (a) => !!a.closest(".module-hidden");
      $$(".nav-group, .tile").forEach((box) => {
        const all = $$("a[href]", box);
        if (all.length && all.every(gone)) box.classList.add("module-hidden");
      });
    }
  }
  function watchModulesOff() {
    const cfg = readModulesOff();
    const locked = subLocked();
    if ((!cfg.modules || !cfg.modules.length) && !locked) return;
    if (!window.MutationObserver) return;
    new MutationObserver((changes) => changes.forEach((c) => c.addedNodes.forEach((n) => {
      if (n.nodeType !== 1) return;
      applyModulesOff(n);
      if (locked) markLocked(n);
    }))).observe(document.body, { childList: true, subtree: true });
  }

  /* -------------------------------------------- subscription and renewal */
  // After the renewal date there are 15 days of daily warnings; after that the system is locked
  // (the server blocks adding / changing). Links to blocked screens show a lock and open the
  // renewal pop-up instead; the Admin can renew right there by pasting a renewal code.
  let subState;
  function readSub() {
    if (subState !== undefined) return subState;
    const el = document.getElementById("subscription-state");
    try { subState = el ? JSON.parse(el.textContent) : null; } catch (e) { subState = null; }
    return subState;
  }
  function subLocked() { const s = readSub(); return !!(s && s.status === "locked" && !s.is_master); }
  function lockedUrl(url) {
    const s = readSub();
    if (!subLocked() || url.origin !== window.location.origin) return false;
    const path = url.pathname;
    if ((s.allow || []).some((p) => (p === "/" ? path === "/" : path.startsWith(p)))) return false;
    return (s.rules || []).some((r) => matchRule(r, url));
  }
  function linkUrl(a) {
    const href = a.getAttribute("href");
    if (!href || href.charAt(0) === "#" || href.indexOf("javascript:") === 0) return null;
    try { return new URL(href, window.location.origin); } catch (e) { return null; }
  }
  function markLocked(root) {
    if (!subLocked()) return;
    const links = root.matches && root.matches("a[href]") ? [root] : $$("a[href]", root);
    links.forEach((a) => {
      const url = linkUrl(a);
      if (url && lockedUrl(url)) { a.classList.add("sub-locked"); a.title = "Locked - the subscription has expired"; }
    });
  }
  const ICON_ALERT = '<svg width="22" height="22"><use href="#i-alert"/></svg>';
  const ICON_LOCK = '<svg width="22" height="22"><use href="#i-lock"/></svg>';
  const ICON_OK = '<svg width="22" height="22"><use href="#i-shield"/></svg>';
  function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }
  /** The renewal pop-up. opts.what = name of the screen that was clicked. */
  function renewal(opts) {
    opts = opts || {};
    const s = readSub() || {};
    if ($(".renew-modal")) return;
    const st = s.status;
    let title, intro, dot = st;
    if (st === "locked") {
      title = "Renewal needed";
      intro = (opts.what ? "\u201c" + opts.what + "\u201d is locked" : "This can't be done right now") +
        " because the subscription has expired and the " + s.grace_days + "-day cool-off period is over. " +
        "Reports, lists and printing still work; adding or changing anything needs a renewal.";
    } else if (st === "grace") {
      title = "Subscription expired";
      intro = "The subscription expired on " + s.expires_display + ". Everything still works for now, but the system " +
        "will be locked on " + s.lock_display + " unless it is renewed.";
    } else {
      title = "Renew subscription"; dot = "active";
      intro = "Paste the renewal code you received; the new expiry date is read from it.";
    }
    let facts = "";
    if (s.expires_display) {
      facts = '<div class="facts"><span>' + (st === "active" ? "Valid till" : "Expired on") + "</span><strong>" + esc(s.expires_display) + "</strong>";
      if (st === "grace") facts += "<span>Days left</span><strong>" + esc(plural(s.grace_days_left, "day")) + "</strong><span>Locks on</span><strong>" + esc(s.lock_display) + "</strong>";
      if (st === "locked") facts += "<span>Locked since</span><strong>" + esc(s.lock_display) + "</strong>";
    }
    if (s.install_id) {
      facts = (facts || '<div class="facts">') + '<span>Installation ID</span><strong class="mono">' + esc(s.install_id) + "</strong>";
    }
    if (facts) facts += "</div>";
    const canRenew = !!s.can_renew;
    const body = canRenew
      ? '<form data-renew-form novalidate><div class="field"><label for="renew-code">Renewal code</label>' +
        '<input id="renew-code" name="code" class="mono" placeholder="XXXXX-XXXXX-XXXXX-..." autocomplete="off" spellcheck="false"></div>' +
        '<div class="result" aria-live="polite"></div>' +
        '<div class="form-actions"><button type="button" class="btn secondary" data-close>' + (st === "locked" ? "Close" : "Remind me later") + "</button>" +
        '<button type="submit" class="btn">Renew</button></div></form>'
      : '<p class="mb-0"><strong>' + esc(s.contact || "Please ask your administrator to renew the subscription.") + "</strong></p>" +
        '<div class="form-actions"><button type="button" class="btn" data-close>OK</button></div>';
    const m = modal('<div class="renew-modal"><div class="renew-head"><div class="dot ' + esc(dot) + '">' +
      (st === "locked" ? ICON_LOCK : st === "grace" ? ICON_ALERT : ICON_OK) + "</div><h3>" + esc(title) + "</h3></div>" +
      "<p>" + esc(intro) + "</p>" + facts + body + "</div>");
    $$("[data-close]", m.el).forEach((b) => b.addEventListener("click", m.close));
    const form = $("[data-renew-form]", m.el);
    if (!form) { $("[data-close]", m.el).focus(); return; }
    const input = $("#renew-code", m.el), result = $(".result", m.el), go = $('button[type="submit"]', m.el);
    input.focus();
    input.addEventListener("input", () => { result.className = "result"; result.textContent = ""; });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const code = input.value.trim();
      result.className = "result";
      if (!code) { result.className = "result bad"; result.textContent = "Paste the renewal code first."; input.focus(); return; }
      busy(go, true);
      try {
        const r = await api("/api/subscription/renew/", { method: "POST", data: { code } });
        result.className = "result " + (r.renewed ? "ok" : "bad");
        result.textContent = r.detail;
        if (r.renewed) {
          go.textContent = "Renewed"; go.disabled = true;
          setTimeout(() => window.location.reload(), 1800);
          return;
        }
      } catch (err) {
        result.className = "result bad"; result.textContent = err.message;
      }
      busy(go, false);
    });
  }
  function subscriptionChrome() {
    const s = readSub();
    if (!s) return;
    $$("[data-renew]").forEach((b) => b.addEventListener("click", () => renewal({})));
    if (s.is_master) return;
    if (subLocked()) {
      markLocked(document);
      document.addEventListener("click", (e) => {
        const a = e.target.closest && e.target.closest("a[href]");
        if (!a || e.defaultPrevented) return;
        const url = linkUrl(a);
        if (!url || !lockedUrl(url)) return;
        e.preventDefault();
        e.stopPropagation();
        renewal({ what: a.textContent.trim().replace(/\s+/g, " ") });
      }, true);
    } else if (s.status === "grace") {
      // once a day (per browser and login) during the cool-off period
      const key = "press-sub-warned-" + (s.user || "");
      let shown = null;
      try { shown = localStorage.getItem(key); } catch (e) { /* storage not available */ }
      if (shown !== today()) {
        try { localStorage.setItem(key, today()); } catch (e) { /* ignore */ }
        setTimeout(() => renewal({}), 400);
      }
    }
  }

  /* ------------------------------------------ side menu stays where it was */
  // Each menu click loads a new page, which used to reset the menu to the top.
  // The menu's scroll position is remembered for this browser tab and put back on the next page.
  const NAV_KEY = "press-nav-scroll";
  function keepNavPlace(active) {
    const nav = $(".sidebar .nav");
    if (!nav) return;
    let saved = null;
    try { saved = sessionStorage.getItem(NAV_KEY); } catch (e) { /* storage not available */ }
    const place = () => {
      if (saved !== null) nav.scrollTop = parseInt(saved, 10) || 0;
      // make sure the highlighted option is visible without moving the menu more than needed
      if (active) {
        const a = active.getBoundingClientRect(), n = nav.getBoundingClientRect();
        if (a.top < n.top) nav.scrollTop -= (n.top - a.top) + 8;
        else if (a.bottom > n.bottom) nav.scrollTop += (a.bottom - n.bottom) + 8;
      }
    };
    place();
    // some pages finish their layout a moment later; put the menu back once more unless you scrolled it yourself
    let moved = false;
    ["wheel", "touchmove", "keydown", "mousedown"].forEach((ev) => nav.addEventListener(ev, () => { moved = true; }, { passive: true }));
    const again = () => { if (!moved) place(); };
    if (document.readyState === "complete") setTimeout(again, 0); else window.addEventListener("load", again);
    setTimeout(again, 300);
    const save = () => { try { sessionStorage.setItem(NAV_KEY, String(Math.round(nav.scrollTop))); } catch (e) { /* ignore */ } };
    nav.addEventListener("scroll", debounce(save, 80));
    nav.addEventListener("click", (e) => { if (e.target.closest("a")) save(); });
    window.addEventListener("pagehide", save);
  }

  /* -------------------------------------------- global search (top bar) */
  // Type 3 letters (or any number) and the results drop down at once, grouped by module:
  // pages of the system, customers, work orders, quotes, invoices, estimates, suppliers, staff.
  // Keys: "/" or Ctrl+K to start, arrows to move, Enter to open (Enter with nothing picked opens
  // every result on /search/), Esc to close. The server only sends what this login may open.
  const SEARCH_MIN = 3;
  function reEsc(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
  function searchWords(q) { return String(q || "").trim().split(/\s+/).filter(Boolean).slice(0, 6); }
  function highlight(text, words) {
    text = String(text == null ? "" : text);
    if (!words.length) return esc(text);
    const re = new RegExp("(" + words.map(reEsc).join("|") + ")", "gi");
    return text.split(re).map((part, i) => (i % 2 ? "<mark>" + esc(part) + "</mark>" : esc(part))).join("");
  }
  function searchable(q) { q = q.trim(); return q.length >= SEARCH_MIN || /^#?\d+$/.test(q); }
  /** Search results as HTML (the drop-down, and the /search/ page with opts.full). */
  function searchHtml(data, opts) {
    opts = opts || {};
    const q = data.query || "", words = searchWords(q), all = "/search/?q=" + encodeURIComponent(q);
    if (!data.groups || !data.groups.length) {
      return '<div class="gs-empty"><strong>No results for “' + esc(q) + '”</strong>' +
        "<span>Try another word, part of a name, a phone number, or an order or bill number.</span></div>";
    }
    let html = "";
    data.groups.forEach((g) => {
      html += '<section class="gs-group" id="gs-' + esc(g.key) + '" aria-label="' + esc(g.title) + '">' +
        '<div class="gs-ghead"><svg class="ico" width="15" height="15" aria-hidden="true"><use href="#' + esc(g.icon || "i-layers") + '"/></svg>' +
        "<span>" + esc(g.title) + '</span><span class="gs-count">' + g.total + "</span></div>";
      g.items.forEach((it) => {
        html += '<a class="gs-item" role="option" aria-selected="false" href="' + esc(it.url) + '">' +
          '<span class="gs-main"><span class="gs-title">' + highlight(it.title, words) + "</span>" +
          (it.sub ? '<span class="gs-sub">' + highlight(it.sub, words) + "</span>" : "") +
          (it.hint ? '<span class="gs-hint">' + highlight(it.hint, words) + "</span>" : "") + "</span>" +
          (it.badge ? '<span class="gs-badge' + (it.tone ? " " + esc(it.tone) : "") + '">' + esc(it.badge) + "</span>" : "") + "</a>";
      });
      if (g.total > g.items.length) {
        if (!opts.full) html += '<a class="gs-more" href="' + all + "#gs-" + esc(g.key) + '">' + (g.total - g.items.length) + " more in " + esc(g.title) + " →</a>";
        else if (g.list_url) html += '<a class="gs-more" href="' + esc(g.list_url) + '">Showing ' + g.items.length + " of " + g.total + " · open " + esc(g.title) + " →</a>";
      }
      html += "</section>";
    });
    if (!opts.full) {
      html += '<a class="gs-all" role="option" aria-selected="false" href="' + all + '"><span>See all ' + data.total + " result" + (data.total === 1 ? "" : "s") +
        " for “" + esc(q) + '”</span><kbd class="gs-key">Enter</kbd></a>';
    }
    return html;
  }
  function globalSearch() {
    const box = $("#gsearch");
    if (!box) return;
    const input = $("#gs-input", box), panel = $("#gs-panel", box);
    const cache = new Map();
    let ctrl = null, active = -1, shown = "";
    const narrow = () => window.matchMedia("(max-width: 960px)").matches;
    const picks = () => $$(".gs-item, .gs-all", panel);
    function open() { panel.hidden = false; input.setAttribute("aria-expanded", "true"); }
    function close() { panel.hidden = true; input.setAttribute("aria-expanded", "false"); active = -1; }
    function collapse() { close(); box.classList.remove("open"); document.body.classList.remove("gs-lock"); }
    function expand() {
      box.classList.add("open");
      if (narrow()) document.body.classList.add("gs-lock");
      input.focus(); input.select();
      if (input.value.trim() && panel.innerHTML) open();
    }
    function note(html) { panel.innerHTML = '<div class="gs-note">' + html + "</div>"; shown = ""; open(); }
    async function results(q) {
      if (cache.has(q)) return cache.get(q);
      if (ctrl) ctrl.abort();
      ctrl = new AbortController();
      const res = await fetch("/api/search/?q=" + encodeURIComponent(q),
        { headers: { Accept: "application/json" }, credentials: "same-origin", signal: ctrl.signal });
      if (res.status === 403) { box.remove(); throw new Error("off"); }  // turned off meanwhile
      if (!res.ok) throw new Error("failed");
      const data = await res.json();
      cache.set(q, data);
      return data;
    }
    const update = debounce(async () => {
      const q = input.value.trim();
      if (!q) { close(); return; }
      if (!searchable(q)) { note("Type at least " + SEARCH_MIN + " letters to search pages, customers, orders, bills and suppliers."); return; }
      if (q !== shown) box.classList.add("busy");
      try {
        const data = await results(q);
        if (input.value.trim() === q) { panel.innerHTML = searchHtml(data); shown = q; active = -1; open(); panel.scrollTop = 0; }
      } catch (e) {
        if (e.name !== "AbortError" && e.message !== "off") note("Search is not available right now. Please try again.");
      } finally {
        if (input.value.trim() === q) box.classList.remove("busy");
      }
    }, 160);
    function move(step) {
      const list = picks();
      if (!list.length) return;
      active = (active + step + list.length) % list.length;
      list.forEach((a, i) => { a.classList.toggle("active", i === active); a.setAttribute("aria-selected", String(i === active)); });
      list[active].scrollIntoView({ block: "nearest" });
    }
    input.addEventListener("input", () => { active = -1; update(); });
    input.addEventListener("focus", () => { if (input.value.trim() && panel.innerHTML) open(); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); if (panel.hidden) update(); else move(1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
      else if (e.key === "Enter") {
        e.preventDefault();
        const list = picks();
        if (!panel.hidden && active >= 0 && list[active]) { list[active].click(); return; }
        const q = input.value.trim();
        if (searchable(q)) window.location = "/search/?q=" + encodeURIComponent(q);
      } else if (e.key === "Escape") {
        e.preventDefault();
        if (!panel.hidden) close(); else { collapse(); input.blur(); }
      }
    });
    $(".gs-open", box).addEventListener("click", expand);
    $(".gs-close", box).addEventListener("click", collapse);
    document.addEventListener("click", (e) => { if (!box.contains(e.target)) collapse(); });
    document.addEventListener("keydown", (e) => {
      const t = e.target, typing = t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
      const slash = e.key === "/" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey;
      const ctrlK = (e.ctrlKey || e.metaKey) && !e.altKey && (e.key || "").toLowerCase() === "k";
      if ((slash || ctrlK) && !$(".modal-backdrop")) { e.preventDefault(); expand(); }
    });
    window.addEventListener("resize", () => { if (!narrow()) document.body.classList.remove("gs-lock"); });
  }

  /* --------------------------------------------------------- page chrome */
  document.addEventListener("DOMContentLoaded", () => {
    const toggle = $(".menu-toggle");
    if (toggle) {
      // small screens: slide the menu in and out; large screens: hide it for a full-screen view (remembered)
      const wide = () => window.matchMedia("(min-width: 961px)").matches;
      const label = () => {
        const hidden = document.body.classList.contains("nav-collapsed");
        const text = wide() ? (hidden ? "Show menu" : "Hide menu (full screen)") : "Menu";
        toggle.title = text; toggle.setAttribute("aria-label", text);
        toggle.setAttribute("aria-expanded", String(wide() ? !hidden : document.body.classList.contains("nav-open")));
      };
      toggle.addEventListener("click", () => {
        if (wide()) {
          const hidden = document.body.classList.toggle("nav-collapsed");
          try { localStorage.setItem("press-nav-collapsed", hidden ? "1" : "0"); } catch (e) { /* ignore */ }
        } else document.body.classList.toggle("nav-open");
        label();
      });
      window.addEventListener("resize", label);
      label();
    }
    const back = $(".backdrop");
    if (back) back.addEventListener("click", () => document.body.classList.remove("nav-open"));
    const here = window.location.pathname + window.location.search;
    let best = null;
    $$(".nav a").forEach((a) => {
      const href = a.getAttribute("href");
      if (href === here || (href !== "/" && here.startsWith(href) && (!best || href.length > best.getAttribute("href").length))) best = a;
      if (href === here) best = a;
    });
    if (best) best.classList.add("active");
    applyModulesOff(document);
    subscriptionChrome();
    watchModulesOff();
    passwordEyes(document);
    userMenu();
    globalSearch();
    keepNavPlace(best);
    $$("[data-logout]").forEach((el) => el.addEventListener("click", async (e) => {
      e.preventDefault();
      try { await api("/api/auth/logout/", { method: "POST" }); } catch (err) { /* ignore */ }
      window.location = "/login/";
    }));
    tabs(document);
  });

  window.App = {
    $, $$, api, toast, ok, fail, modal, confirmBox, alertBox, esc, num, money, round2, date, dateTime, today,
    badge, debounce, params, pathId, renderTable, readForm, fillForm, clearForm, setOptions, busy, tabs,
    passwordEyes, renewal, rowDelete, searchHtml, byCode,
  };
})();
