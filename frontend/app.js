(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var els = {
    rail: $("rail"), history: $("history"), status: $("status"), title: $("title"), docs: $("docs"),
    scroll: $("scroll"), messages: $("messages"), hero: $("hero"), stack: $("stack"), input: $("input"),
    send: $("send"), attach: $("attach"), file: $("file"), pending: $("pending"), drop: $("dropzone"),
    suggest: $("suggest"), newChat: $("newChat"), toggle: $("railToggle"), sample: $("loadSample")
  };
  var KEY = "ledgerline.sessions";
  var state = { sessionId: null, files: [], busy: false, sessions: load() };

  function load() { try { return JSON.parse(localStorage.getItem(KEY)) || []; } catch (e) { return []; } }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(state.sessions.slice(0, 30))); } catch (e) {} }

  /* ---------- status ---------- */
  function showStatus() {
    fetch("/api/health").then(function (r) { return r.json(); }).then(function (h) {
      els.status.innerHTML =
        row(h.ai_model_configured, "AI model: " + (h.ai_model_configured ? h.model : "not configured")) +
        row(h.ocr_available, "OCR for scans: " + (h.ocr_available ? "available" : "not installed")) +
        row(true, "Calculations: exact decimal");
    }).catch(function () { els.status.innerHTML = row(false, "Server not reachable"); });
    function row(ok, t) { return '<div><span class="dot' + (ok ? " ok" : "") + '"></span>' + renderEsc(t) + "</div>"; }
  }
  function renderEsc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }

  /* ---------- history list ---------- */
  function drawHistory() {
    els.history.innerHTML = "";
    state.sessions.forEach(function (s) {
      var b = document.createElement("button");
      b.type = "button"; b.textContent = s.title || "New conversation";
      if (s.id === state.sessionId) b.setAttribute("aria-current", "true");
      b.onclick = function () { openSession(s.id); els.rail.classList.remove("open"); };
      els.history.appendChild(b);
    });
  }
  function remember(id, title) {
    var found = state.sessions.filter(function (s) { return s.id === id; })[0];
    if (found) { found.title = title || found.title; } else { state.sessions.unshift({ id: id, title: title || "New conversation" }); }
    save(); drawHistory();
  }

  /* ---------- messages ---------- */
  function scrollDown() { els.scroll.scrollTop = els.scroll.scrollHeight; }
  function stampClass(v) {
    if (v === "Fully matched") return "good";
    if (v === "Partially matched") return "warn";
    if (v === "Mismatched") return "bad";
    return "review";
  }
  function addUser(text, files) {
    var m = document.createElement("div"); m.className = "msg user";
    if (files && files.length) {
      var f = document.createElement("div"); f.className = "files";
      files.forEach(function (n) { var c = document.createElement("span"); c.className = "file-chip"; c.textContent = n; f.appendChild(c); });
      m.appendChild(f);
    }
    if (text) { var b = document.createElement("div"); b.className = "bubble"; b.textContent = text; m.appendChild(b); }
    els.messages.appendChild(m); scrollDown();
  }
  function addBot(text, opts) {
    opts = opts || {};
    var m = document.createElement("div"); m.className = "msg bot";
    var s = document.createElement("div"); s.className = "sheet-msg" + (opts.error ? " error" : "");
    s.innerHTML = window.renderMarkdown(text);
    if (opts.verdict) {
      var st = document.createElement("div"); st.className = "stamp " + stampClass(opts.verdict); st.textContent = opts.verdict; s.appendChild(st);
    }
    if (opts.attachments && opts.attachments.length) {
      var a = document.createElement("div"); a.className = "attachments";
      opts.attachments.forEach(function (x) {
        var l = document.createElement("a"); l.href = x.url; l.textContent = "Download " + x.name; l.setAttribute("download", x.name); a.appendChild(l);
      });
      s.appendChild(a);
    }
    m.appendChild(s); els.messages.appendChild(m); scrollDown();
    return m;
  }
  function typing() {
    var m = document.createElement("div"); m.className = "msg bot";
    m.innerHTML = '<div class="sheet-msg"><span class="typing"><i></i><i></i><i></i></span></div>';
    els.messages.appendChild(m); scrollDown(); return m;
  }
  function hideHero() { if (els.hero && els.hero.parentNode) { els.hero.parentNode.removeChild(els.hero); els.hero = null; } }
  function drawDocs(docs) {
    els.docs.innerHTML = "";
    (docs || []).forEach(function (d) {
      var c = document.createElement("span"); c.className = "doc-chip";
      c.innerHTML = "<b>" + renderEsc(d.id) + "</b>" + renderEsc(d.number || d.filename);
      els.docs.appendChild(c);
    });
  }

  /* ---------- pending files ---------- */
  function drawPending() {
    els.pending.innerHTML = "";
    state.files.forEach(function (f, i) {
      var c = document.createElement("span"); c.className = "file-chip"; c.textContent = f.name;
      var x = document.createElement("button"); x.type = "button"; x.setAttribute("aria-label", "Remove " + f.name); x.textContent = "×";
      x.onclick = function () { state.files.splice(i, 1); drawPending(); };
      c.appendChild(x); els.pending.appendChild(c);
    });
  }
  function addFiles(list) {
    Array.prototype.forEach.call(list, function (f) { state.files.push(f); });
    drawPending(); els.input.focus();
  }

  /* ---------- sending ---------- */
  function setBusy(b) { state.busy = b; els.send.disabled = b; if (els.sample) els.sample.disabled = b; }
  function send(text, files) {
    text = (text !== undefined ? text : els.input.value).trim();
    files = files || state.files.slice();
    if (state.busy || (!text && !files.length)) return;
    hideHero();
    addUser(text, files.map(function (f) { return f.name; }));
    els.input.value = ""; autosize(); state.files = []; drawPending();
    setBusy(true);
    var wait = typing();
    var fd = new FormData();
    fd.append("message", text);
    if (state.sessionId) fd.append("session_id", state.sessionId);
    files.forEach(function (f) { fd.append("files", f, f.name); });
    fetch("/api/chat", { method: "POST", body: fd })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        wait.remove();
        if (!res.ok) { addBot(res.j.detail || "Something went wrong. Please try again.", { error: true }); return; }
        state.sessionId = res.j.session_id;
        remember(res.j.session_id, res.j.title);
        els.title.textContent = res.j.title || "New conversation";
        drawDocs(res.j.documents);
        addBot(res.j.reply, { verdict: res.j.verdict, attachments: res.j.attachments });
      })
      .catch(function () { wait.remove(); addBot("I could not reach the server. Check that the app is still running, then try again.", { error: true }); })
      .then(function () { setBusy(false); els.input.focus(); });
  }

  /* ---------- sessions ---------- */
  function reset() {
    state.sessionId = null; state.files = []; drawPending(); drawDocs([]);
    els.title.textContent = "New conversation";
    location.reload();
  }
  function openSession(id) {
    fetch("/api/session/" + id).then(function (r) {
      if (!r.ok) { state.sessions = state.sessions.filter(function (s) { return s.id !== id; }); save(); drawHistory(); throw new Error("gone"); }
      return r.json();
    }).then(function (s) {
      state.sessionId = s.session_id; hideHero(); els.messages.innerHTML = "";
      s.messages.forEach(function (m) {
        if (m.role === "user") addUser(m.content === "(attached files)" ? "" : m.content, m.files || []);
        else addBot(m.content, { verdict: m.verdict, attachments: m.attachments });
      });
      els.title.textContent = s.title; drawDocs(s.documents); drawHistory();
    }).catch(function () {
      addBot("That conversation is no longer available because the server was restarted. Start a new one and re-attach your documents.", { error: true });
    });
  }

  /* ---------- sample documents ---------- */
  function loadSample() {
    var names = ["PO-2026-0087.json", "INV-2026-0142.json"];
    setBusy(true);
    Promise.all(names.map(function (n) {
      return fetch("/api/samples/" + n).then(function (r) { return r.blob(); }).then(function (b) { return new File([b], n, { type: "application/json" }); });
    })).then(function (files) { setBusy(false); send("Reconcile these documents", files); })
      .catch(function () { setBusy(false); addBot("Could not load the sample documents.", { error: true }); });
  }

  /* ---------- UI wiring ---------- */
  function autosize() { els.input.style.height = "auto"; els.input.style.height = Math.min(els.input.scrollHeight, 160) + "px"; }
  els.input.addEventListener("input", autosize);
  els.input.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  els.send.addEventListener("click", function () { send(); });
  els.attach.addEventListener("click", function () { els.file.click(); });
  els.file.addEventListener("change", function () { addFiles(els.file.files); els.file.value = ""; });
  els.newChat.addEventListener("click", reset);
  els.toggle.addEventListener("click", function () { els.rail.classList.toggle("open"); });
  if (els.sample) els.sample.addEventListener("click", loadSample);
  Array.prototype.forEach.call(els.suggest.querySelectorAll("button"), function (b) {
    b.addEventListener("click", function () { send(b.textContent); });
  });
  ["dragenter", "dragover"].forEach(function (ev) {
    document.addEventListener(ev, function (e) { e.preventDefault(); els.drop.classList.add("drag"); });
  });
  ["dragleave", "drop"].forEach(function (ev) {
    document.addEventListener(ev, function (e) { e.preventDefault(); if (ev === "drop" || e.target === document.documentElement) els.drop.classList.remove("drag"); });
  });
  document.addEventListener("drop", function (e) { if (e.dataTransfer && e.dataTransfer.files.length) addFiles(e.dataTransfer.files); });

  /* gentle 3D tilt on the hero stack (pointer only, never required) */
  if (els.stack && !(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)) {
    var stack = els.stack;
    document.addEventListener("pointermove", function (e) {
      if (!els.hero) return;
      var r = stack.getBoundingClientRect(), x = (e.clientX - (r.left + r.width / 2)) / window.innerWidth, y = (e.clientY - (r.top + r.height / 2)) / window.innerHeight;
      stack.style.transform = "rotateY(" + (x * 14).toFixed(2) + "deg) rotateX(" + (-y * 10).toFixed(2) + "deg)";
      stack.classList.add("tilt");
    });
  }

  showStatus();
  drawHistory();
  if (state.sessions.length) { fetch("/api/session/" + state.sessions[0].id).then(function (r) { if (r.ok) openSession(state.sessions[0].id); }); }
})();
