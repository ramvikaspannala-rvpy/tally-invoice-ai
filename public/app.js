(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var NS = "http://www.w3.org/2000/svg";
  var els = {
    app: $("app"), pills: $("pills"), title: $("title"), docs: $("docs"), stream: $("stream"), welcome: $("welcome"),
    input: $("input"), send: $("send"), attach: $("attach"), file: $("file"), pending: $("pending"), drop: $("dropzone"),
    suggest: $("suggest"), newChat: $("newChat"), sample: $("loadSample"), fine: $("fine"),
    historyBtn: $("historyBtn"), historyMenu: $("historyMenu"), canvas: $("canvas"), empty: $("empty"), board: $("board"),
    gate: $("gate"), gateForm: $("gateForm"), gateInput: $("gateInput"), gateErr: $("gateErr"), toast: $("toast")
  };
  var STATUS = {
    match: { label: "Match", cls: "match", color: "var(--good)" },
    mismatch: { label: "Mismatch", cls: "mismatch", color: "var(--bad)" },
    missing: { label: "Missing", cls: "missing", color: "var(--warn)" },
    manual_review: { label: "Manual review", cls: "review", color: "var(--review)" },
    not_applicable: { label: "Not applicable", cls: "na", color: "var(--na)" }
  };
  var VERDICT_CLS = { "Fully matched": "good", "Partially matched": "warn", "Mismatched": "bad", "Missing information": "warn", "Manual review required": "review" };
  var VERDICT_COLOR = { good: "var(--good)", warn: "var(--warn)", bad: "var(--bad)", review: "var(--review)" };
  var health = { max_file_mb: 10, max_request_mb: 60, tracing: { enabled: false } };
  var KEY = "tally.index", CKEY = "tally.conv.";
  var conv = null, busy = false, pendingFiles = [], showNA = false, hidden = {};

  /* ---------- helpers ---------- */
  function esc(s) { var d = document.createElement("div"); d.textContent = s == null ? "" : String(s); return d.innerHTML; }
  function h(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  function svg(tag, attrs) { var e = document.createElementNS(NS, tag); for (var k in attrs) e.setAttribute(k, attrs[k]); return e; }
  function uid() { return "c" + Date.now().toString(36) + Math.random().toString(36).slice(2, 7); }
  function toast(msg) { els.toast.textContent = msg; els.toast.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(function () { els.toast.classList.remove("show"); }, 3200); }
  function read(k, d) { try { var v = JSON.parse(localStorage.getItem(k)); return v == null ? d : v; } catch (e) { return d; } }
  function write(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } }

  /* ---------- API (adds the access code when the site is private) ---------- */
  function code() { try { return sessionStorage.getItem("tally.code") || ""; } catch (e) { return ""; } }
  function api(url, opts) {
    opts = opts || {}; opts.headers = Object.assign({}, opts.headers || {});
    if (code()) opts.headers["X-Access-Code"] = code();
    return fetch(url, opts);
  }
  function askCode(msg) {
    return new Promise(function (resolve) {
      els.gate.hidden = false; els.gateErr.textContent = msg || ""; els.gateInput.value = ""; els.gateInput.focus();
      els.gateForm.onsubmit = function (e) {
        e.preventDefault();
        try { sessionStorage.setItem("tally.code", els.gateInput.value); } catch (x) {}
        api("/api/health").then(function (r) {
          if (r.status === 401) { els.gateErr.textContent = "That code is not right."; els.gateInput.select(); return; }
          els.gate.hidden = true; resolve();
        }).catch(function () { els.gateErr.textContent = "Could not reach the server."; });
      };
    });
  }

  /* ---------- status pills ---------- */
  function drawPills() {
    var t = health.tracing || {};
    els.pills.innerHTML =
      '<span class="pill ' + (health.ai_model_configured ? "on" : "warn") + '"><i></i>' + (health.ai_model_configured ? esc(health.model) : "AI model not configured") + "</span>" +
      '<span class="pill hide-sm ' + (t.enabled ? "on" : "") + '"><i></i>LangSmith ' + (t.enabled ? "tracing · " + esc(t.project) : "tracing off") + "</span>" +
      '<span class="pill hide-sm on"><i></i>Exact decimal maths</span>';
    els.fine.textContent = "PDF, Excel, CSV, TXT and JSON up to " + health.max_file_mb + " MB. Sensitive identifiers are masked before AI processing.";
  }
  function loadHealth() {
    return api("/api/health").then(function (r) {
      if (r.status === 401) return askCode().then(loadHealth);
      return r.json().then(function (j) { health = j; drawPills(); });
    }).catch(function () { els.pills.innerHTML = '<span class="pill warn"><i></i>Server not reachable</span>'; });
  }

  /* ---------- conversations (kept in this browser) ---------- */
  function newConv() { return { id: uid(), title: "New conversation", ts: Date.now(), state: null, messages: [], board: null, docs: [] }; }
  function persist() {
    if (!conv || !conv.messages.length) return;
    var slim = JSON.parse(JSON.stringify(conv));
    slim.messages.forEach(function (m) { delete m.attachments; });
    var idx = read(KEY, []).filter(function (i) { return i.id !== conv.id; });
    idx.unshift({ id: conv.id, title: conv.title, ts: Date.now() });
    idx = idx.slice(0, 12);
    var ok = write(CKEY + conv.id, slim);
    if (!ok && idx.length > 1) { var old = idx.pop(); try { localStorage.removeItem(CKEY + old.id); } catch (e) {} write(CKEY + conv.id, slim); }
    write(KEY, idx);
  }
  function drawHistory() {
    var idx = read(KEY, []);
    els.historyMenu.innerHTML = "";
    if (!idx.length) { els.historyMenu.appendChild(h("div", "none", "No saved conversations yet.")); return; }
    idx.forEach(function (i) {
      var b = h("button"); b.type = "button"; b.textContent = i.title || "Untitled";
      if (conv && i.id === conv.id) b.setAttribute("aria-current", "true");
      b.onclick = function () { openConv(i.id); toggleHistory(false); };
      els.historyMenu.appendChild(b);
    });
  }
  function toggleHistory(show) {
    if (show === undefined) show = els.historyMenu.hidden;
    if (show) drawHistory();
    els.historyMenu.hidden = !show; els.historyBtn.setAttribute("aria-expanded", String(show));
  }
  function openConv(id) {
    var c = read(CKEY + id, null);
    if (!c) { toast("That conversation is no longer stored in this browser."); return; }
    conv = c; renderAll();
  }

  /* ---------- rendering: chat ---------- */
  function scrollDown() { els.stream.scrollTop = els.stream.scrollHeight; }
  function renderAll() {
    els.stream.innerHTML = ""; if (!conv.messages.length) els.stream.appendChild(els.welcome);
    conv.messages.forEach(drawMessage);
    els.title.textContent = conv.title; drawDocs(conv.docs);
    renderBoard(conv.board);
    scrollDown();
  }
  function drawDocs(docs) {
    els.docs.innerHTML = "";
    (docs || []).forEach(function (d) { els.docs.appendChild(h("span", "doc-chip", "<b>" + esc(d.id) + "</b>" + esc(d.number || d.filename))); });
  }
  var ICON_UP = '<svg viewBox="0 0 24 24" width="15" height="15"><path d="M7 11v9H4v-9h3zm2 9V10l4-7c1.3 0 2.3 1.1 2 2.4L14.6 9H20a1.6 1.6 0 0 1 1.6 2l-1.7 7.2A2 2 0 0 1 18 20H9z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>';
  var ICON_DOWN = '<svg viewBox="0 0 24 24" width="15" height="15" style="transform:rotate(180deg)"><path d="M7 11v9H4v-9h3zm2 9V10l4-7c1.3 0 2.3 1.1 2 2.4L14.6 9H20a1.6 1.6 0 0 1 1.6 2l-1.7 7.2A2 2 0 0 1 18 20H9z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>';
  function drawMessage(m) {
    var wrap = h("div", "msg " + (m.role === "user" ? "user" : "bot" + (m.error ? " error" : "")));
    if (m.role === "user") {
      if (m.files && m.files.length) {
        var f = h("div", "files"); m.files.forEach(function (n) { f.appendChild(h("span", "file-chip", esc(n))); }); wrap.appendChild(f);
      }
      if (m.text) wrap.appendChild(h("div", "bubble", esc(m.text)));
    } else {
      if (m.verdict) wrap.dataset.verdict = m.verdict;
      var body = h("div", "body", window.renderMarkdown(m.text));
      (m.attachments || []).forEach(function (a) {
        var l = h("a", "dl", "Download " + esc(a.name)); l.href = a.url; l.download = a.name; body.appendChild(l);
      });
      wrap.appendChild(body);
      var meta = h("div", "meta");
      if (m.run_id) {
        var run = h("button", "run", "trace " + esc(m.run_id.slice(0, 8))); run.type = "button"; run.title = "Copy the LangSmith run id";
        run.onclick = function () { if (navigator.clipboard) navigator.clipboard.writeText(m.run_id); toast("Run id copied. Find it in LangSmith under project " + (health.tracing.project || "")); };
        meta.appendChild(run);
        [["up", 1, ICON_UP, "Helpful"], ["down", 0, ICON_DOWN, "Not helpful"]].forEach(function (d) {
          var b = h("button", "fb", d[2]); b.type = "button"; b.title = d[3]; b.setAttribute("aria-label", d[3]);
          b.setAttribute("aria-pressed", String(m.feedback === d[1]));
          b.onclick = function () { sendFeedback(m, d[1], meta); };
          meta.appendChild(b);
        });
      }
      if (m.hasBoard) { var ob = h("button", "open-board", "Open board"); ob.type = "button"; ob.onclick = function () { setTab("board"); }; meta.appendChild(ob); }
      if (meta.children.length) wrap.appendChild(meta);
    }
    els.stream.appendChild(wrap);
  }
  function sendFeedback(m, score, meta) {
    m.feedback = score;
    Array.prototype.forEach.call(meta.querySelectorAll(".fb"), function (b, i) { b.setAttribute("aria-pressed", String((i === 0 ? 1 : 0) === score)); });
    api("/api/feedback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run_id: m.run_id, score: score }) })
      .then(function (r) { return r.json(); })
      .then(function (j) { toast(j.recorded ? "Thanks. Saved as feedback on this trace in LangSmith." : "Could not save feedback (tracing is off)."); persist(); })
      .catch(function () { toast("Could not reach the server."); });
  }
  function typing() { var m = h("div", "msg bot"); m.innerHTML = '<div class="body"><span class="typing" style="padding-left:0"><i></i><i></i><i></i></span></div>'; els.stream.appendChild(m); scrollDown(); return m; }

  /* ---------- rendering: the loom board ---------- */
  function setTab(t) {
    els.app.dataset.tab = t;
    Array.prototype.forEach.call(document.querySelectorAll(".tabs button"), function (b) { b.setAttribute("aria-pressed", String(b.dataset.tab === t)); });
  }
  function byField(fields) { var o = {}; (fields || []).forEach(function (f) { o[f.field] = f; }); return o; }
  function splitLine(s) { if (!s) return null; var i = s.indexOf(": "); return i < 0 ? { no: "", name: s } : { no: s.slice(0, i), name: s.slice(i + 2) }; }
  function card(side, pair) {
    var line = splitLine(side === "l" ? pair.left : pair.right), f = byField(pair.fields);
    var c = h("div", "card " + side);
    if (!line) { c.className += " ghosted"; c.textContent = "no counterpart"; return c; }
    var g = function (k) { return f[k] ? (side === "l" ? f[k].left : f[k].right) : null; };
    var facts = [];
    if (g("quantity") != null && g("unit_price") != null) facts.push(esc(g("quantity")) + " × " + esc(g("unit_price")));
    if (g("hsn_sac")) facts.push("HSN " + esc(g("hsn_sac")));
    if (g("gst_rate")) facts.push("GST " + esc(g("gst_rate")));
    c.innerHTML = '<span class="no">' + esc(line.no ? "line " + line.no : "line") + "</span><h4>" + esc(line.name) + "</h4>" +
      (facts.length ? '<div class="facts">' + facts.map(function (x) { return "<span>" + x + "</span>"; }).join("") + "</div>" : "") +
      (g("line_total") ? '<div class="amt">' + esc(g("line_total")) + "</div>" : "");
    return c;
  }
  function strandPath(i, n, H, w) {
    var y = n === 1 ? H / 2 : 8 + i * (H - 16) / (n - 1), s = (i % 2 ? 1 : -1) * 9;
    return "M0," + y.toFixed(1) + " C" + (w * 0.38).toFixed(1) + "," + (y + s).toFixed(1) + " " + (w * 0.62).toFixed(1) + "," + (y - s).toFixed(1) + " " + w + "," + y.toFixed(1);
  }
  function strands(fields, focusSet, cut) {
    var list = (fields || []).filter(function (f) { return showNA || f.status !== "not_applicable"; });
    var W = 108, H = Math.max(64, Math.min(120, 22 + list.length * 9));
    var s = svg("svg", { viewBox: "0 0 " + W + " " + H, preserveAspectRatio: "none" });
    if (cut) {
      s.appendChild(svg("path", { d: "M0," + H / 2 + " L" + W * 0.55 + "," + H / 2, "class": "strand cut", pathLength: "1", style: "stroke-dasharray:1;stroke-dashoffset:0" }));
      s.appendChild(svg("path", { d: "M" + (W * 0.55 - 5) + "," + (H / 2 - 5) + " l10,10 M" + (W * 0.55 - 5) + "," + (H / 2 + 5) + " l10,-10", "class": "x-end", fill: "none" }));
      return { el: s, height: H };
    }
    list.forEach(function (f, i) {
      var p = svg("path", { d: strandPath(i, list.length, H, W), "class": "strand s-" + f.status + (focusSet && !focusSet[f.field] ? " off-focus" : ""), pathLength: "1", style: "--d:" + (140 + i * 55) });
      var t = svg("title", {}); t.textContent = f.label + ": " + (f.left == null ? "not stated" : f.left) + " vs " + (f.right == null ? "not stated" : f.right) + " (" + STATUS[f.status].label + ")";
      p.appendChild(t); s.appendChild(p);
    });
    return { el: s, height: H };
  }
  function detailTable(pair, focusSet, a, b) {
    var rows = (pair.fields || []).filter(function (f) { return showNA || f.status !== "not_applicable"; });
    var html = '<div class="tbl-wrap" style="border:0;margin:0;border-radius:0"><table><thead><tr><th>Field</th><th>' + esc(a) + "</th><th>" + esc(b) + "</th><th>Status</th><th>Note</th></tr></thead><tbody>";
    rows.forEach(function (f) {
      html += "<tr" + (focusSet && focusSet[f.field] ? ' class="focus"' : "") + "><td>" + esc(f.label) + "</td><td>" + esc(f.left == null ? "not stated" : f.left) + "</td><td>" + esc(f.right == null ? "not stated" : f.right) +
        '</td><td><span class="chip ' + STATUS[f.status].cls + '">' + STATUS[f.status].label + '</span></td><td class="note">' + esc(f.note) + "</td></tr>";
    });
    return html + "</tbody></table></div>";
  }
  function legendCounts(board) {
    var c = board.counts || {}; return ["match", "mismatch", "missing", "manual_review", "not_applicable"].map(function (k) { return { key: k, n: c[k] || 0 }; });
  }
  function renderBoard(board) {
    if (!board) { els.board.hidden = true; els.empty.hidden = false; return; }
    els.empty.hidden = true; els.board.hidden = false; els.board.innerHTML = "";
    var focusSet = null;
    if (board.focus_fields && board.focus_fields.length) { focusSet = {}; board.focus_fields.forEach(function (k) { focusSet[k] = true; }); }
    var cls = VERDICT_CLS[board.verdict] || "review", c = board.counts || {};
    var compared = (c.match || 0) + (c.mismatch || 0) + (c.missing || 0) + (c.manual_review || 0), pctv = compared ? Math.round(100 * (c.match || 0) / compared) : 0;

    var head = h("div", "board-head");
    var seal = h("div", "seal");
    var R = 38, C = 2 * Math.PI * R, sv = svg("svg", { viewBox: "0 0 92 92" });
    sv.appendChild(svg("circle", { "class": "track", cx: 46, cy: 46, r: R }));
    sv.appendChild(svg("circle", { "class": "arc", cx: 46, cy: 46, r: R, pathLength: "1", style: "stroke:" + VERDICT_COLOR[cls] + ";--off:" + (1 - pctv / 100).toFixed(3) }));
    seal.appendChild(sv); seal.appendChild(h("b", null, pctv + "%<small>fields match</small>"));
    var main = h("div", "bh-main");
    main.appendChild(h("p", "verdict " + cls, esc(board.verdict)));
    main.appendChild(h("p", "pair-names", "<b>" + esc(board.left.label) + "</b> against <b>" + esc(board.right.label) + "</b>"));
    var legend = h("div", "legend");
    legendCounts(board).forEach(function (it) {
      var st = STATUS[it.key], b = h("button", "lg" + (it.key === "not_applicable" ? " na-toggle" : ""), '<i style="--c:' + st.color + '"></i>' + st.label + " <b>" + it.n + "</b>");
      b.type = "button"; b.setAttribute("aria-pressed", String(it.key === "not_applicable" ? showNA : !hidden[it.key]));
      b.title = it.key === "not_applicable" ? "Show or hide fields that genuinely do not apply" : "Show or hide these threads";
      b.onclick = function () { if (it.key === "not_applicable") { showNA = !showNA; renderBoard(board); } else { hidden[it.key] = !hidden[it.key]; applyHidden(); b.setAttribute("aria-pressed", String(!hidden[it.key])); } };
      legend.appendChild(b);
    });
    main.appendChild(legend);
    var FN = { gst: "GST", quantity: "quantity", price: "unit price", discount: "discount", hsn: "HSN/SAC", description: "description", totals: "totals", other_charges: "other charges", taxable: "taxable amount" };
    if (focusSet) main.appendChild(h("p", "focus-note", "Showing only the " + esc((board.focus || []).map(function (k) { return FN[k] || k; }).join(", ")) + " threads. Everything else is dimmed."));
    head.appendChild(seal); head.appendChild(main); els.board.appendChild(head);

    els.board.appendChild(h("div", "cols", '<div class="l"><b>' + esc(board.left.label) + '</b></div><div class="m">threads</div><div class="r"><b>' + esc(board.right.label) + "</b></div>"));
    var rows = h("div", "rows");
    (board.pairs || []).forEach(function (p) {
      var row = h("div", "row"); row.dataset.verdict = p.verdict; row.tabIndex = 0; row.setAttribute("role", "button"); row.setAttribute("aria-label", "Show details for " + (p.left || p.right));
      var unmatched = !p.left || !p.right;
      var g = h("div", "gutter"), s = strands(p.fields, focusSet, unmatched);
      g.appendChild(s.el); g.style.minHeight = s.height + "px";
      row.appendChild(card("l", p)); row.appendChild(g); row.appendChild(card("r", p));
      var dots = h("div", "dots");
      (p.fields || []).filter(function (f) { return f.status !== "not_applicable"; }).forEach(function (f) { var d = h("i"); d.style.background = STATUS[f.status].color; d.title = f.label + ": " + STATUS[f.status].label; dots.appendChild(d); });
      if (unmatched) { var d0 = h("i"); d0.style.background = "var(--bad)"; dots.appendChild(d0); }
      row.appendChild(dots);
      if (focusSet && !(p.fields || []).some(function (f) { return focusSet[f.field] && f.status !== "match" && f.status !== "not_applicable"; })) row.classList.add("dim");
      var open = null;
      var toggle = function () {
        if (open) { open.remove(); open = null; return; }
        open = h("div", "detail", unmatched ? '<div style="padding:12px 14px;font-size:13.5px;color:var(--ink-2)">' + esc(p.note) + "</div>" : detailTable(p, focusSet, board.left.label, board.right.label));
        row.appendChild(open);
      };
      row.onclick = function (e) { if (!e.target.closest(".detail")) toggle(); };
      row.onkeydown = function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } };
      rows.appendChild(row);
    });
    els.board.appendChild(rows);

    els.board.appendChild(h("div", "sec-title", "Document totals"));
    (board.totals || []).filter(function (f) { return showNA || f.status !== "not_applicable"; }).forEach(function (f) {
      var t = h("div", "tot" + (focusSet && !focusSet[f.field] ? " dim" : ""));
      var mid = h("div", "mid"), s = svg("svg", { viewBox: "0 0 108 36", preserveAspectRatio: "none" });
      s.appendChild(svg("path", { d: "M0,18 C40,26 68,10 108,18", "class": "strand s-" + f.status, pathLength: "1", style: "--d:300" }));
      mid.appendChild(s); mid.appendChild(h("span", null, esc(f.label)));
      t.appendChild(h("div", "pill-v l", esc(f.left == null ? "not stated" : f.left))); t.appendChild(mid); t.appendChild(h("div", "pill-v r", esc(f.right == null ? "not stated" : f.right)));
      t.title = f.note || STATUS[f.status].label;
      els.board.appendChild(t);
    });

    els.board.appendChild(h("div", "sec-title", "Arithmetic checks"));
    var ck = h("div", "checks");
    var left = (board.checks || {}).left || 0, right = (board.checks || {}).right || 0;
    if (!(board.issues || []).length) ck.innerHTML = '<span class="ok">All ' + (left + right) + " verifiable calculations are correct</span> in both documents (recomputed with exact decimals).";
    else {
      ck.innerHTML = '<span class="bad">' + board.issues.length + " internal inconsistenc" + (board.issues.length === 1 ? "y" : "ies") + " found</span><ul>" +
        board.issues.map(function (i) { return "<li><b>" + esc(i.doc) + "</b>, " + esc(i.where) + ", " + esc(i.field) + ": stated " + esc(i.stated == null ? "not stated" : i.stated) + (i.computed ? ", recalculated " + esc(i.computed) : "") + ". " + esc(i.note) + "</li>"; }).join("") + "</ul>";
    }
    els.board.appendChild(ck);
    var rg = board.regimes || {}, names = Object.keys(rg);
    if (names.length) els.board.appendChild(h("p", "regime", "Tax type: " + names.map(function (k) { return esc(k) + " is " + esc({ intra: "intra-state (CGST + SGST)", intra_ut: "union territory (CGST + UTGST)", inter: "inter-state (IGST)", unknown: "undetermined" }[rg[k]] || rg[k]); }).join("; ") + "."));
    applyHidden();
  }
  function applyHidden() {
    ["match", "mismatch", "missing", "manual_review", "not_applicable"].forEach(function (k) { els.board.classList.toggle("hide-" + k, !!hidden[k]); });
  }

  /* ---------- sending ---------- */
  function b64Blob(b64, mime) { var bin = atob(b64), arr = new Uint8Array(bin.length); for (var i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i); return new Blob([arr], { type: mime }); }
  function setBusy(b) { busy = b; els.send.disabled = b; els.sample.disabled = b; }
  function addBotMessage(m) { conv.messages.push(m); if (els.welcome.parentNode) els.welcome.remove(); drawMessage(m); scrollDown(); }
  function send(text, files) {
    text = (text !== undefined ? text : els.input.value).trim(); files = files || pendingFiles.slice();
    if (busy || (!text && !files.length)) return;
    var maxFile = health.max_file_mb * 1024 * 1024, maxReq = health.max_request_mb * 1000000, total = 0, tooBig = null;
    files.forEach(function (f) { total += f.size; if (f.size > maxFile && !tooBig) tooBig = f.name + " is larger than the " + health.max_file_mb + " MB limit."; });
    if (!tooBig && total > maxReq) tooBig = "These files add up to more than " + health.max_request_mb + " MB. Send them in smaller groups.";
    if (els.welcome.parentNode) els.welcome.remove();
    var um = { role: "user", text: text, files: files.map(function (f) { return f.name; }) };
    conv.messages.push(um); drawMessage(um);
    els.input.value = ""; autosize(); pendingFiles = []; drawPending();
    if (tooBig) { addBotMessage({ role: "assistant", text: tooBig, error: true }); return; }
    post(text, files);
  }
  function post(text, files) {
    setBusy(true);
    var wait = typing(), fd = new FormData(), retry = false;
    fd.append("message", text); fd.append("conversation_id", conv.id);
    if (conv.state) fd.append("state", JSON.stringify(conv.state));
    files.forEach(function (f) { fd.append("files", f, f.name); });
    api("/api/chat", { method: "POST", body: fd }).then(function (r) {
      if (r.status === 401) { retry = true; return askCode(); }
      if (r.status === 413) throw { friendly: "That upload is larger than this deployment accepts. Try smaller files." };
      return r.json().then(function (j) { if (!r.ok) throw { friendly: j.detail || "Something went wrong. Please try again." }; return j; });
    }).then(function (j) {
      wait.remove();
      if (retry) { post(text, files); return; }
      conv.state = j.state; conv.title = j.title || conv.title; conv.docs = j.documents || [];
      var m = { role: "assistant", text: j.reply, verdict: j.verdict, run_id: j.run_id, hasBoard: !!j.board };
      if (j.attachments && j.attachments.length) m.attachments = j.attachments.map(function (a) { return { name: a.name, url: URL.createObjectURL(b64Blob(a.data_b64, a.mime)) }; });
      if (j.board) { conv.board = j.board; hidden = {}; renderBoard(j.board); if (window.innerWidth <= 900) toast("Board updated. Tap Board to view the threads."); }
      addBotMessage(m); els.title.textContent = conv.title; drawDocs(conv.docs); persist();
      setBusy(false); els.input.focus();
    }).catch(function (e) {
      wait.remove(); setBusy(false);
      addBotMessage({ role: "assistant", error: true, text: (e && e.friendly) || "I could not reach the server. Check that the app is running, then try again." });
    });
  }
  function loadSample() {
    var names = ["PO-2026-0087.json", "INV-2026-0142.json"]; setBusy(true);
    Promise.all(names.map(function (n) { return fetch("/samples/" + n).then(function (r) { return r.blob(); }).then(function (b) { return new File([b], n, { type: "application/json" }); }); }))
      .then(function (files) { setBusy(false); send("Reconcile these documents", files); })
      .catch(function () { setBusy(false); addBotMessage({ role: "assistant", error: true, text: "Could not load the sample documents." }); });
  }
  function drawPending() {
    els.pending.innerHTML = "";
    pendingFiles.forEach(function (f, i) {
      var c = h("span", "file-chip", esc(f.name)), x = h("button", null, "×"); x.type = "button"; x.setAttribute("aria-label", "Remove " + f.name);
      x.onclick = function () { pendingFiles.splice(i, 1); drawPending(); }; c.appendChild(x); els.pending.appendChild(c);
    });
  }
  function addFiles(list) { Array.prototype.forEach.call(list, function (f) { pendingFiles.push(f); }); drawPending(); els.input.focus(); }
  function autosize() { els.input.style.height = "auto"; els.input.style.height = Math.min(els.input.scrollHeight, 140) + "px"; }
  function reset() { conv = newConv(); renderAll(); els.input.focus(); }

  /* ---------- wiring ---------- */
  els.input.addEventListener("input", autosize);
  els.input.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  els.send.addEventListener("click", function () { send(); });
  els.attach.addEventListener("click", function () { els.file.click(); });
  els.file.addEventListener("change", function () { addFiles(els.file.files); els.file.value = ""; });
  els.newChat.addEventListener("click", reset);
  els.sample.addEventListener("click", loadSample);
  els.historyBtn.addEventListener("click", function (e) { e.stopPropagation(); toggleHistory(); });
  document.addEventListener("click", function (e) { if (!els.historyMenu.hidden && !e.target.closest(".menu-wrap")) toggleHistory(false); });
  Array.prototype.forEach.call(els.suggest.querySelectorAll("button"), function (b) { b.addEventListener("click", function () { send(b.textContent); }); });
  Array.prototype.forEach.call(document.querySelectorAll(".tabs button"), function (b) { b.addEventListener("click", function () { setTab(b.dataset.tab); }); });
  ["dragenter", "dragover"].forEach(function (ev) { document.addEventListener(ev, function (e) { e.preventDefault(); els.drop.classList.add("drag"); }); });
  ["dragleave", "drop"].forEach(function (ev) { document.addEventListener(ev, function (e) { e.preventDefault(); if (ev === "drop" || e.target === document.documentElement) els.drop.classList.remove("drag"); }); });
  document.addEventListener("drop", function (e) { if (e.dataTransfer && e.dataTransfer.files.length) addFiles(e.dataTransfer.files); });

  /* ---------- start ---------- */
  var idx = read(KEY, []);
  conv = idx.length ? read(CKEY + idx[0].id, null) : null;
  if (!conv) conv = newConv();
  renderAll();
  api("/api/gate").then(function (r) { return r.json(); }).then(function (g) {
    if (g.required && !code()) return askCode().then(loadHealth);
    return loadHealth();
  }).catch(loadHealth);
})();
