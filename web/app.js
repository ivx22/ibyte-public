
(function () {
  "use strict";

  const $view = document.getElementById("view");
  let cleanup = [];                       // unsubscribe functions of the current view
  let projectsCache = null;

  // ---------- helpers ----------
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const html = (strings, ...vals) => strings.reduce((out, s, i) => out + s + (i < vals.length ? vals[i] : ""), "");
  const fmtDur = (ms) => {
    if (ms == null || ms < 0) return "—";
    const s = Math.round(ms / 1000);
    return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
  };
  const fmtTime = (t) => t ? new Date(t).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";
  const ago = (t) => {
    const s = (Date.now() - t) / 1000;
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
    return fmtTime(t);
  };
  const badge = (status) => `<span class="badge s-${esc(status)}">${esc(status)}</span>`;
  const toast = (msg) => {
    const t = document.getElementById("toast");
    t.textContent = msg; t.classList.add("show");
    clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), 2800);
  };
  const query = () => Object.fromEntries(new URLSearchParams(location.hash.split("?")[1] || ""));
  async function projects() { return (projectsCache = projectsCache || await API.projects()); }
  async function scriptInfo(name) {
    for (const p of await projects()) for (const s of p.scripts) if (s.name === name) return { project: p, script: s };
    return null;
  }
  const titleOf = (run, info) => run.script === "add_phone" ? `Add a phone: ${run.device?.name || ""}` : (info?.script.title || run.script);
  function logClass(line) {
    if (line.startsWith("[case] ▶") || line.startsWith("[add] ▶")) return "l-case";
    if (/^\[(add|preflight)\].*✓/.test(line)) return "l-pass";
    if (/⚠/.test(line) || /^\[(add|preflight)\]\s+(On the phone|Waiting|\d+\.)/.test(line)) return "l-check";
    if (/^\[case\] ✓|PASS|^\[summary\].*passed$/.test(line)) return "l-pass";
    if (/✗|FAIL|STOP|Error|error ->|failed/.test(line)) return "l-fail";
    if (line.startsWith("[check]")) return "l-check";
    if (line.startsWith("[step]")) return "l-step";
    return "l-run";
  }
  function appendLog(box, line) {
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
    const div = document.createElement("div");
    div.className = logClass(line); div.textContent = line;
    box.appendChild(div);
    if (nearBottom) box.scrollTop = box.scrollHeight;
  }

  // ---------- router ----------
  const routes = {
    runs: viewRuns,
    run: viewReport,
    history: viewHistory,
    scripts: viewScripts,
    devices: viewDevices,
    inspect: viewInspect,
    settings: viewSettings,
  };
  async function route() {
    cleanup.forEach((f) => f()); cleanup = [];
    const [path] = location.hash.replace(/^#\/?/, "").split("?");
    const [name, ...rest] = path.split("/");
    const key = routes[name] ? name : "runs";
    document.querySelectorAll("[data-nav]").forEach((a) =>
      a.classList.toggle("on", a.dataset.nav === (key === "run" ? "history" : key)));
    $view.innerHTML = `<div class="empty">Loading…</div>`;
    try { await routes[key](decodeURIComponent(rest.join("/"))); }
    catch (e) { $view.innerHTML = `<div class="panel error-box"><b>Something went wrong.</b> ${esc(e.message)}</div>`; }
    $view.focus({ preventScroll: true });
  }
  window.addEventListener("hashchange", route);

  async function viewRuns() {
    const [projs, phones, runs] = await Promise.all([projects(), API.devices(), API.runs()]);
    const q = query();
    let projectId = q.project || (await scriptInfo(q.script))?.project.id || projs[0].id;
    let scriptPath = null, udid = q.device || null;
    if (q.script) scriptPath = (await scriptInfo(q.script))?.script.path || null;

    $view.innerHTML = html`
      <div class="page-head"><h1>Run a test</h1></div>
      <div class="grid-2">
        <section class="panel" aria-labelledby="start-h">
          <div class="panel-head"><h2 id="start-h">Start a run</h2></div>
          <label class="field">Project
            <select id="project">${projs.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select>
          </label>
          <div class="section-label">Script</div>
          <div class="choices" id="script-choices"></div>
          <div class="section-label">Phone</div>
          <div class="choices" id="phone-choices"></div>
          <button class="btn primary big" id="go" disabled>Choose a script and a phone</button>
        </section>
        <div class="stack">
          <section class="panel" aria-labelledby="live-h">
            <div class="panel-head"><h2 id="live-h">Running now</h2></div>
            <div id="live-list"></div>
          </section>
          <section class="panel flush" aria-labelledby="recent-h">
            <div class="panel-head" style="padding:16px 18px 0"><h2 id="recent-h">Recent results</h2><span class="spacer"></span><a href="#/history" class="small">All results →</a></div>
            <div class="table-wrap" id="recent"></div>
          </section>
        </div>
      </div>`;

    const $proj = $view.querySelector("#project");
    const $scripts = $view.querySelector("#script-choices");
    const $phones = $view.querySelector("#phone-choices");
    const $go = $view.querySelector("#go");
    $proj.value = projectId;

    const lastOf = (name) => runs.find((r) => r.script === name && r.status !== "running");

    function drawScripts() {
      const p = projs.find((x) => x.id === projectId);
      if (scriptPath && !p.scripts.some((s) => s.path === scriptPath)) scriptPath = null;
      $scripts.innerHTML = p.scripts.map((s) => {
        const last = lastOf(s.name);
        return html`<label class="choice ${s.path === scriptPath ? "on" : ""}">
          <input type="radio" name="script" value="${esc(s.path)}" ${s.path === scriptPath ? "checked" : ""}>
          <div><div class="title">${esc(s.title)}</div>
            <div class="sub"><span class="mono">${esc(s.name)}</span> · ${s.cases.length} cases · about ${fmtDur(s.est_sec * 1000)}</div></div>
          <div>${last ? badge(last.status) : `<span class="faint small">never run</span>`}</div>
        </label>`;
      }).join("") || `<div class="empty">No scripts in this project yet.</div>`;
    }
    function drawPhones() {
      $phones.innerHTML = phones.map((d) => {
        const usable = d.status === "ready" || d.status === "busy";
        if (!usable && d.udid === udid) udid = null;
        const waiting = (d.queued || 0) + (d.status === "busy" ? 1 : 0);
        const why = d.run === "inspector" ? "Inspector is open: your run waits until it is closed"
          : d.status === "busy" ? `Busy: your run waits its turn (${waiting} ahead)` : d.blocker;
        return html`<label class="choice ${d.udid === udid ? "on" : ""} ${usable ? "" : "off"}">
          <input type="radio" name="phone" value="${esc(d.udid)}" ${d.udid === udid ? "checked" : ""} ${usable ? "" : "disabled"}>
          <div><div class="title">${esc(d.name)}</div>
            <div class="sub">iOS ${esc(d.ios)}${why ? ` · <span class="why">${esc(why)}</span>` : ""}</div></div>
          <div>${badge(d.status)}</div>
        </label>`;
      }).join("");
      if (phones.every((d) => d.status !== "ready" && d.status !== "busy"))
        $phones.insertAdjacentHTML("beforeend", `<div class="note">No phone is ready. <a href="#/devices">See what each needs →</a></div>`);
    }
    function drawGo() {
      const s = projs.flatMap((p) => p.scripts).find((x) => x.path === scriptPath);
      const d = phones.find((x) => x.udid === udid);
      $go.disabled = !(s && d);
      $go.textContent = s && d ? `${d.status === "busy" ? "Queue" : "Run"} ${s.name} on ${d.name}` : "Choose a script and a phone";
    }
    $proj.addEventListener("change", () => { projectId = $proj.value; drawScripts(); drawGo(); });
    $scripts.addEventListener("change", (e) => { scriptPath = e.target.value; drawScripts(); drawGo(); });
    $phones.addEventListener("change", (e) => { udid = e.target.value; drawPhones(); drawGo(); });
    $go.addEventListener("click", async () => {
      $go.disabled = true;
      try {
        const r = await API.start(scriptPath, udid);
        toast(r.queued ? `Queued: ${r.ahead} run${r.ahead === 1 ? "" : "s"} ahead on this phone` : `Run started: ${r.run}`);
        route();
      } catch (e) { toast(e.message); drawGo(); }
    });
    drawScripts(); drawPhones(); drawGo();

    // running now
    const $live = $view.querySelector("#live-list");
    const running = runs.filter((r) => r.status === "running" || r.status === "queued")
      .sort((a, b) => (a.status === "queued") - (b.status === "queued") || a.started_at - b.started_at);
    if (!running.length) $live.innerHTML = `<div class="empty">Nothing is running. Start a run on the left.</div>`;
    else { $live.innerHTML = ""; running.forEach((r) => mountLive($live, r)); }

    // recent
    const done = runs.filter((r) => r.status !== "running" && r.status !== "queued").slice(0, 5);
    $view.querySelector("#recent").innerHTML = done.length ? resultsTable(done, true) : `<div class="empty">No results yet.</div>`;
    wireRows($view);
  }

  // A live run card: progress, current case and step, streaming log, Stop.
  async function mountLive(container, run, opts = {}) {
    const info = await scriptInfo(run.script);
    const total = run.expected_cases || info?.script.cases.length || 0;
    const el = document.createElement("div");
    el.className = "live";
    el.innerHTML = html`
      <div class="live-head">
        <div><h3>${esc(titleOf(run, info))}</h3>
          <div class="small muted"><span class="mono">${esc(run.script)}</span> on ${esc(run.device.name)} · ${run.status === "queued" ? "queued" : "started"} ${esc(fmtTime(run.started_at))}</div></div>
        <span class="spacer"></span>
        <span data-badge>${badge(run.status)}</span>
        <span class="mono small muted" data-clock>0s</span>
        <button class="btn danger sm" data-stop>${run.status === "queued" ? "Cancel" : "Stop"}</button>
      </div>
      <div class="progress" data-bar><i></i></div>
      <div class="now" data-now>Starting…</div>
      <div class="log ${opts.tall ? "tall" : ""}" data-log aria-label="Live log"></div>`;
    container.appendChild(el);
    const $log = el.querySelector("[data-log]"), $now = el.querySelector("[data-now]");
    const $bar = el.querySelector("[data-bar]"), $clock = el.querySelector("[data-clock]");
    let doneCases = 0, curCase = "", curStep = "";
    const clock = setInterval(() => ($clock.textContent = fmtDur(Date.now() - run.started_at)), 500);
    cleanup.push(() => clearInterval(clock));

    function onLine(line) {
      appendLog($log, line);
      let m;
      if ((m = line.match(/^\[case\] ▶ (\S+)\s+(.*)$/))) { curCase = `${m[1]} · ${m[2]}`; curStep = ""; }
      else if ((m = line.match(/^\[step\]\s+▸ (.*)$/))) curStep = m[1];
      else if (/^\[case\] [✓✗]/.test(line)) doneCases++;
      $bar.firstElementChild.style.width = total ? `${Math.min(100, (doneCases / total) * 100)}%` : "0";
      if ((m = line.match(/^\[add\] ▶ (.*)$/))) { curCase = m[1]; curStep = ""; }
      $now.innerHTML = curCase ? html`Case <b>${esc(curCase)}</b>${curStep ? html` — step <b>${esc(curStep)}</b>` : ""} · ${doneCases} of ${total} done` : "Connecting to the phone…";
    }
    function onEnd(final) {
      clearInterval(clock);
      $clock.textContent = fmtDur(final.finished_at - final.started_at);
      el.querySelector("[data-badge]").innerHTML = badge(final.status);
      $bar.classList.add(final.status === "passed" ? "done" : "bad");
      $bar.firstElementChild.style.width = "100%";
      const t = final.totals;
      $now.innerHTML = html`Finished: <b>${t.passed} passed</b>, ${t.failed + t.errored} not passed, of ${t.cases}.`;
      const stop = el.querySelector("[data-stop]");
      const target = `#/run/${encodeURIComponent(final.run)}`;
      stop.outerHTML = `<a class="btn sm primary" data-open href="${target}">Open report</a>`;
      el.querySelector("[data-open]").addEventListener("click", (e) => {
        if (location.hash === target) { e.preventDefault(); route(); }
      });
      if (!opts.quiet) toast(`${final.script}: ${final.status}`);
    }
    let status = run.status;
    function onTick(r) {
      if (r.status === "queued") {
        const n = r.ahead ?? 0;
        $now.innerHTML = html`Waiting for <b>${esc(run.device.name)}</b>: ${n} run${n === 1 ? "" : "s"} ahead. It starts by itself.`;
        $clock.textContent = "queued";
      } else if (status === "queued" && r.status === "running") {
        run.started_at = Date.now();
        el.querySelector("[data-badge]").innerHTML = badge("running");
        const b = el.querySelector("[data-stop]"); if (b) b.textContent = "Stop";
        $now.textContent = "Connecting to the phone…";
      }
      status = r.status;
    }
    if (run.status === "queued") onTick(run);
    el.querySelector("[data-stop]").addEventListener("click", async () => {
      const q = status === "queued";
      if (!confirm(q ? "Take this run out of the queue?" : "Stop this run? The case in progress is recorded as not finished.")) return;
      await API.stop(run.run);
    });
    cleanup.push(API.follow(run.run, onLine, onEnd, onTick));
  }

  function resultsTable(runs, compact) {
    return html`<table>
      <thead><tr><th>Result</th><th>Script</th>${compact ? "" : "<th>Phone</th>"}<th>Cases</th><th>Duration</th><th>Started</th></tr></thead>
      <tbody>${runs.map((r) => html`<tr class="link" data-run="${esc(r.run)}" tabindex="0">
        <td>${badge(r.status)}</td>
        <td><div style="font-weight:600">${esc(r.script)}</div>${compact ? html`<div class="small muted">${esc(r.device.name)}</div>` : ""}</td>
        ${compact ? "" : html`<td>${esc(r.device.name)}<div class="small muted">iOS ${esc(r.device.ios)}</div></td>`}
        <td>${r.status === "running" || r.status === "queued" ? "…" : html`<span style="color:var(--pass);font-weight:600">${r.totals.passed}</span> / ${r.totals.cases}`}</td>
        <td class="mono small">${r.finished_at ? fmtDur(r.finished_at - r.started_at) : "—"}</td>
        <td class="small muted">${esc(ago(r.started_at))}</td>
      </tr>`).join("")}</tbody></table>`;
  }
  function wireRows(root) {
    root.querySelectorAll("tr[data-run]").forEach((tr) => {
      const go = () => (location.hash = `#/run/${encodeURIComponent(tr.dataset.run)}`);
      tr.addEventListener("click", go);
      tr.addEventListener("keydown", (e) => e.key === "Enter" && go());
    });
  }

  async function viewHistory() {
    const [all, phones] = await Promise.all([API.runs(), API.devices()]);
    const scripts = [...new Set(all.map((r) => r.script))];
    const statuses = ["passed", "failed", "error", "stopped", "running", "queued"];
    $view.innerHTML = html`
      <div class="page-head"><h1>Results</h1><span class="spacer"></span><span class="muted small">${all.length} runs</span></div>
      <section class="panel flush">
        <div class="filters">
          <select id="f-status"><option value="">Any result</option>${statuses.map((s) => `<option>${s}</option>`).join("")}</select>
          <select id="f-script"><option value="">Any script</option>${scripts.map((s) => `<option>${esc(s)}</option>`).join("")}</select>
          <select id="f-device"><option value="">Any phone</option>${phones.map((d) => `<option value="${esc(d.udid)}">${esc(d.name)}</option>`).join("")}</select>
        </div>
        <div class="table-wrap" id="table"></div>
      </section>`;
    async function draw() {
      const f = { status: $view.querySelector("#f-status").value, script: $view.querySelector("#f-script").value, device: $view.querySelector("#f-device").value };
      const rows = await API.runs(f);
      $view.querySelector("#table").innerHTML = rows.length ? resultsTable(rows, false) : `<div class="empty">No runs match.</div>`;
      wireRows($view);
    }
    $view.querySelectorAll("select").forEach((s) => s.addEventListener("change", draw));
    draw();
  }

  async function viewReport(id) {
    const r = await API.run(id);
    if (!r) { $view.innerHTML = `<div class="empty">No run called ${esc(id)}.</div>`; return; }
    const info = await scriptInfo(r.script);
    const t = r.totals;

    $view.innerHTML = html`
      <div class="page-head">
        <a href="#/history" class="small">← Results</a>
      </div>
      <section class="panel report-head">
        <div class="page-head" style="margin:0">
          <h1>${esc(titleOf(r, info))}</h1>${badge(r.status)}
          <span class="spacer"></span>
          ${r.status === "running" || r.status === "queued" || r.script === "add_phone" ? "" : html`<a class="btn sm" href="#/runs?script=${encodeURIComponent(r.script)}&device=${encodeURIComponent(r.device.udid)}">Run again</a>`}
          <button class="btn sm primary" id="dl-report" title="One HTML file: opens in any browser, prints cleanly">Download report</button>
          <button class="btn sm" id="dl">result.json</button>
        </div>
        <div class="meta">
          <div><span>Script</span><code>${esc(r.script)}</code></div>
          <div><span>Phone</span>${esc(r.device.name)} · iOS ${esc(r.device.ios)}</div>
          <div><span>Started</span>${esc(fmtTime(r.started_at))}</div>
          <div><span>Duration</span>${r.finished_at ? fmtDur(r.finished_at - r.started_at) : "running"}</div>
          <div><span>Run id</span><code class="small">${esc(r.run)}</code></div>
        </div>
        ${r.error ? html`<div class="error-box"><b>The run could not finish.</b> ${esc(r.error)}${hintFor(r.error)}</div>` : ""}
        <div class="totals">
          <div class="total"><b>${t.cases}</b><span>cases</span></div>
          <div class="total pass"><b>${t.passed}</b><span>passed</span></div>
          <div class="total fail"><b>${t.failed}</b><span>failed</span></div>
          <div class="total fail"><b>${t.errored}</b><span>errored</span></div>
          <div class="total"><b>${t.skipped}</b><span>skipped</span></div>
        </div>
      </section>
      <div style="height:18px"></div>
      <div class="tabs" role="tablist">
        <button class="on" data-tab="cases">Cases</button>
        <button data-tab="log">Log</button>
        <button data-tab="files">Files</button>
      </div>
      <div id="tab"></div>`;

    $view.querySelector("#dl-report").addEventListener("click", async (e) => {
      e.target.disabled = true; e.target.textContent = "Preparing…";
      try {
        const page = await reportFile(r, info);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([page], { type: "text/html" }));
        a.download = `${r.run}.report.html`; a.click();
      } catch (err) { toast(err.message); }
      e.target.disabled = false; e.target.textContent = "Download report";
    });
    $view.querySelector("#dl").addEventListener("click", () => {
      const { log, ...result } = r;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: "application/json" }));
      a.download = `${r.run}.result.json`; a.click();
    });

    const $tab = $view.querySelector("#tab");
    const tabs = {
      cases() {
        if (r.status === "running" || r.status === "queued") { $tab.innerHTML = ""; mountLive($tab, r, { tall: true, quiet: true }); return; }
        if (!r.cases.length) { $tab.innerHTML = `<div class="empty">No cases ran.</div>`; return; }
        $tab.innerHTML = r.cases.map(caseBlock).join("");
      },
      log() {
        $tab.innerHTML = `<div class="log tall"></div>`;
        const box = $tab.firstElementChild;
        if (r.status === "running" || r.status === "queued") cleanup.push(API.follow(r.run, (l) => appendLog(box, l)));
        else r.log.forEach((l) => appendLog(box, l));
      },
      files() {
        const arts = r.cases.flatMap((c) => (c.artifacts || []).map((a) => Object.assign({ case: c.id }, a)));
        $tab.innerHTML = html`<section class="panel">
          <ul class="files">
            <li><span><code>results/${esc(r.run)}/result.json</code></span><span class="muted small">report</span></li>
            <li><span><code>logs/${esc(r.run)}.log</code></span><span class="muted small">run log</span></li>
            ${arts.map((a) => html`<li><span>${API.live && a.file ? html`<a href="/${esc(a.file)}" target="_blank"><code>${esc(a.file)}</code></a>` : html`<code>files/${esc(r.run)}/${esc(a.name)}.jpg</code>`}</span><span class="muted small">${esc(a.case)} · ${esc(a.step || a.kind)}</span></li>`).join("")}
          </ul>

        </section>`;
      },
    };
    $view.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
      cleanup.forEach((f) => f()); cleanup = [];
      $view.querySelectorAll("[data-tab]").forEach((x) => x.classList.toggle("on", x === b));
      tabs[b.dataset.tab]();
    }));
    tabs.cases();
  }

  function caseBlock(c) {
    const failed = c.outcome === "failed" || c.outcome === "error";
    const dur = c.finished_at && c.started_at ? fmtDur(c.finished_at - c.started_at) : "";
    const checksFor = (step) => (c.checks || []).filter((k) => k.step === step);
    const firstBad = (c.checks || []).find((k) => !k.ok);
    return html`<details class="case" ${failed ? "open" : ""}>
      <summary>
        <div><span class="case-id">${esc(c.id)}</span><b>${esc(c.name)}</b>
          ${failed ? html`<div class="case-msg">${esc(c.message || firstBad?.message || "")}</div>` : ""}</div>
        <span class="mono small muted">${dur}</span>
        ${badge(c.outcome)}
      </summary>
      <div class="case-body">
        ${(c.steps || []).map((s) => html`<div class="step">
          <div>
            <div class="step-name"><span class="dot ${esc(s.outcome)}"></span>${esc(s.name)}
              <span class="mono small faint">${s.finished_at ? fmtDur(s.finished_at - s.started_at) : ""}</span></div>
            <ul class="checks">${checksFor(s.name).map((k) => `<li class="${k.ok ? "ok" : "bad"}">${esc(k.message)}</li>`).join("") || `<li class="faint small" style="list-style:none">no checks in this step</li>`}</ul>
          </div>
          ${s.screenshot ? (API.live && s.screenshot.file
            ? html`<a class="shot shot-img" href="/${esc(s.screenshot.file)}" target="_blank" title="Screenshot at the end of the step"><img src="/${esc(s.screenshot.file)}" alt="Screen at the end of ${esc(s.name)}" loading="lazy"></a>`
            : `<div class="shot" title="Screenshot at the end of the step">screen at end of step</div>`) : ""}
        </div>`).join("") || `<div class="faint small">No steps recorded.</div>`}
      </div>
    </details>`;
  }

  async function shrink(src, width = 300) {
    try {
      const img = new Image();
      img.src = src;
      await img.decode();
      const scale = Math.min(1, width / img.naturalWidth);
      const c = document.createElement("canvas");
      c.width = Math.round(img.naturalWidth * scale); c.height = Math.round(img.naturalHeight * scale);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      return c.toDataURL("image/jpeg", 0.72);
    } catch (e) { return null; }
  }

  async function reportFile(r, info) {
    const t = r.totals, title = titleOf(r, info);
    const word = { passed: "Passed", failed: "Failed", error: "Error", stopped: "Stopped", skipped: "Skipped", running: "Running" };
    const pill = (o) => `<span class="pill ${esc(o)}">${esc(word[o] || o)}</span>`;
    const shots = {};
    if (API.live) for (const c of r.cases) for (const st of c.steps || [])
      if (st.screenshot?.file && !(st.screenshot.file in shots)) shots[st.screenshot.file] = await shrink("/" + st.screenshot.file);
    const hint = r.error ? hintFor(r.error).replace(/<[^>]+>/g, "").replace(/^What to do:\s*/, "") : "";

    const cases = r.cases.map((c) => {
      const steps = (c.steps || []).map((st) => {
        const checks = (c.checks || []).filter((k) => k.step === st.name);
        const img = st.screenshot?.file && shots[st.screenshot.file];
        return `<tr><td class="st">${esc(st.name)}<div class="dur">${st.finished_at ? fmtDur(st.finished_at - st.started_at) : ""}</div></td>
          <td>${pill(st.outcome)}</td>
          <td>${checks.length ? `<ul>${checks.map((k) => `<li class="${k.ok ? "ok" : "bad"}">${k.ok ? "✓" : "✗"} ${esc(k.message)}</li>`).join("")}</ul>` : `<span class="faint">no checks</span>`}</td>
          <td>${img ? `<img src="${img}" alt="Screen at the end of ${esc(st.name)}">` : ""}</td></tr>`;
      }).join("");
      const bad = (c.checks || []).find((k) => !k.ok);
      const why = c.outcome === "passed" ? "" : c.message || bad?.message || "";
      return `<section class="case ${esc(c.outcome)}">
        <h3><span class="id">${esc(c.id)}</span> ${esc(c.name)} ${pill(c.outcome)}
          <span class="dur">${c.finished_at && c.started_at ? fmtDur(c.finished_at - c.started_at) : ""}</span></h3>
        ${why ? `<p class="why">${esc(why)}</p>` : ""}
        ${steps ? `<table><thead><tr><th>Step</th><th>Result</th><th>Checks</th><th>Screen</th></tr></thead><tbody>${steps}</tbody></table>` : `<p class="faint">No steps recorded.</p>`}
      </section>`;
    }).join("") || `<p class="faint">No cases ran.</p>`;

    return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}: ${esc(word[r.status] || r.status)}</title>
<style>
body{font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:#1c2330;background:#fff;max-width:960px;margin:0 auto;padding:28px 18px}
h1{font-size:22px;margin:0 0 4px}h3{font-size:15px;margin:0 0 6px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.sub{color:#5b6576;margin:0 0 18px}.faint{color:#8a93a3}
.meta{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px;margin:0 0 18px}.meta span{color:#5b6576}
.totals{display:flex;gap:10px;flex-wrap:wrap;margin:0 0 22px}.totals div{border:1px solid #e3e7ee;border-radius:8px;padding:8px 14px;min-width:70px}
.totals b{display:block;font-size:20px}.totals .p b{color:#1a7f37}.totals .f b{color:#c62828}
.pill{font-size:12px;font-weight:700;padding:2px 9px;border-radius:99px;background:#eef1f5;color:#5b6576}
.pill.passed{background:#e6f4ea;color:#1a7f37}.pill.failed,.pill.error{background:#fdecea;color:#c62828}
.case{border:1px solid #e3e7ee;border-left:4px solid #1a7f37;border-radius:8px;padding:12px 14px;margin:0 0 14px;break-inside:avoid}
.case.failed,.case.error{border-left-color:#c62828}.case.stopped,.case.skipped{border-left-color:#8a93a3}
.id{font-family:ui-monospace,Menlo,monospace;font-size:12px;background:#eef1f5;padding:1px 6px;border-radius:4px}
.dur{color:#8a93a3;font-size:12px;font-weight:400}.why,.error{color:#c62828;margin:4px 0 8px}
.error{border:1px solid #f3c2bd;background:#fdf3f2;border-radius:8px;padding:10px 12px}
table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;color:#5b6576;font-weight:600;border-bottom:1px solid #e3e7ee;padding:6px}
td{border-bottom:1px solid #f0f2f5;padding:6px;vertical-align:top}td.st{font-weight:600;width:24%}
ul{margin:0;padding:0;list-style:none}li.ok{color:#1c2330}li.bad{color:#c62828;font-weight:600}
img{width:110px;border:1px solid #e3e7ee;border-radius:6px}
details{margin-top:24px}summary{cursor:pointer;font-weight:600}
pre{background:#f6f8fa;border-radius:8px;padding:12px;font-size:12px;white-space:pre-wrap;word-break:break-word}
footer{margin-top:28px;color:#8a93a3;font-size:12px}
@media print{details{display:none}.case{page-break-inside:avoid}}
</style></head><body>
<h1>${esc(title)} ${pill(r.status)}</h1>
<p class="sub">${esc(t.passed)} of ${esc(t.cases)} cases passed${r.finished_at ? " in " + fmtDur(r.finished_at - r.started_at) : ""}.</p>
<div class="meta">
<span>Script</span><div>${esc(r.script)}</div>
<span>Phone</span><div>${esc(r.device.name)}${r.device.model ? " (" + esc(r.device.model) + ")" : ""}, iOS ${esc(r.device.ios)}</div>
<span>Started</span><div>${esc(fmtTime(r.started_at))}</div>
<span>Run id</span><div>${esc(r.run)}</div>
</div>
${r.error ? `<div class="error"><b>The run could not finish.</b> ${esc(r.error)}${hint ? `<br><b>What to do:</b> ${esc(hint)}` : ""}</div>` : ""}
<div class="totals"><div><b>${t.cases}</b>cases</div><div class="p"><b>${t.passed}</b>passed</div><div class="f"><b>${t.failed}</b>failed</div><div class="f"><b>${t.errored}</b>errored</div><div><b>${t.skipped}</b>skipped</div></div>
${cases}
${(r.log || []).length ? `<details><summary>Full log (${r.log.length} lines)</summary><pre>${esc(r.log.join("\n"))}</pre></details>` : ""}
<footer>iByte report · made ${esc(fmtTime(Date.now()))}</footer>
</body></html>`;
  }

  // Known failure texts -> what to do.
  function hintFor(err) {
    const hints = [
      [/not, or could not be, unlocked/i, "The phone was locked. Unlock it and set Auto-Lock to Never, then run again."],
      [/Developer App Certificate is not trusted/i, "On the phone: Settings → General → VPN & Device Management → trust the developer."],
      [/code 65/i, "WebDriverAgent did not build. See the Phones page for the exact blocker."],
    ];
    const h = hints.find(([re]) => re.test(err));
    return h ? html`<div style="margin-top:6px"><b style="color:var(--text)">What to do:</b> ${esc(h[1])}</div>` : "";
  }

  async function viewScripts() {
    const projs = await projects();
    const runs = await API.runs();
    let pid = query().project || projs[0].id;
    let sel = null;
    $view.innerHTML = html`
      <div id="scripts-root">
      <div class="page-head"><h1>Scripts</h1></div>
      <div class="proj-tabs" id="ptabs"></div>
      <div class="grid-2">
        <section class="panel script-list"><div class="panel-head"><h2>In this project</h2></div><div id="slist" class="choices" style="margin:0"></div><p class="note" id="pnote" style="margin:12px 0 0"></p></section>
        <section class="panel" id="sdetail"><div class="empty">Pick a script to see it.</div></section>
      </div></div>`;
    function draw() {
      const p = projs.find((x) => x.id === pid);
      $view.querySelector("#ptabs").innerHTML = projs.map((x) => `<button class="${x.id === pid ? "on" : ""}" data-p="${esc(x.id)}">${esc(x.name)}</button>`).join("");
      $view.querySelector("#pnote").innerHTML = html`App: <code>${esc(p.app)}</code> · ${esc(p.note || "")}`;
      $view.querySelector("#slist").innerHTML = p.scripts.map((s) => {
        const last = runs.find((r) => r.script === s.name && r.status !== "running");
        return html`<div class="choice ${sel === s.path ? "on" : ""}" data-s="${esc(s.path)}" tabindex="0">
          <div><div class="title">${esc(s.title)}</div><div class="sub"><span class="mono">${esc(s.path)}</span> · ${s.cases.length} cases</div></div>
          <div>${last ? badge(last.status) : `<span class="faint small">never run</span>`}</div></div>`;
      }).join("");
      const s = p.scripts.find((x) => x.path === sel);
      const $d = $view.querySelector("#sdetail");
      if (!s) { $d.innerHTML = `<div class="empty">Pick a script to see it.</div>`; return; }
      $d.innerHTML = html`
        <div class="panel-head"><h2>${esc(s.title)}</h2><span class="spacer"></span>
          <a class="btn primary sm" href="#/runs?script=${encodeURIComponent(s.name)}">Run this…</a>
          <button class="btn sm danger" data-delete="${esc(s.path)}">Delete</button></div>
        <div class="section-label">Cases</div>
        <ul class="checks" style="margin-bottom:14px">${s.cases.map((c) => html`<li style="list-style:none"><code>${esc(c.id)}</code> ${esc(c.name)}</li>`).join("")}</ul>
        <div class="section-label">Source · <span class="mono" style="text-transform:none">${esc(s.path)}</span></div>
        <textarea class="editor" spellcheck="false" aria-label="Script source">${esc(s.source)}</textarea>
        <div class="page-head" style="margin:10px 0 0"><span class="note">Editing and saving arrive with the server. Changes here are not kept.</span>
          <span class="spacer"></span><button class="btn sm" disabled>Save</button></div>`;
    }
    $view.querySelector("#scripts-root").addEventListener("click", async (e) => {
      const del = e.target.closest("[data-delete]");
      if (del) {
        const path = del.dataset.delete;
        if (!confirm(`Delete ${path}?\n\nIt is moved to the trash/ folder in the project, so it can be put back by hand.`)) return;
        try {
          const r = await API.deleteScript(path);
          toast(`Deleted. Kept a copy in ${r.trash}`);
          viewScripts();
        } catch (err) { toast(err.message); }
        return;
      }
      const p = e.target.closest("[data-p]"); if (p) { pid = p.dataset.p; sel = null; draw(); return; }
      const s = e.target.closest("[data-s]"); if (s) { sel = s.dataset.s; draw(); }
    });
    draw();
  }

  async function viewInspect(arg) {
    const params = new URLSearchParams(location.hash.split("?")[1] || "");
    const phones = await API.devices();
    const usable = phones.filter((d) => d.status === "ready" || d.run === "inspector");
    let udid = params.get("udid") || (usable.find((d) => d.run === "inspector") || usable[0] || {}).udid;

    $view.innerHTML = html`
      <div class="page-head"><h1>Inspect</h1><span class="muted">See the phone's screen and its elements; click one to get a script line.</span></div>
      <section class="panel" id="ins-pick"></section>
      <div id="ins-main"></div>`;
    const $pick = $view.querySelector("#ins-pick"), $main = $view.querySelector("#ins-main");

    function drawPick(state) {
      const running = state && (state.state === "starting" || state.state === "ready");
      $pick.innerHTML = html`
        <div class="ins-pick">
          <div class="choices">${usable.length ? usable.map((d) => html`
            <label class="choice ${d.udid === udid ? "on" : ""}">
              <input type="radio" name="ins-phone" value="${esc(d.udid)}" ${d.udid === udid ? "checked" : ""}>
              <div><div class="title">${esc(d.name)}</div><div class="sub">${esc(d.model)} · iOS ${esc(d.ios)}</div></div>
              <div>${d.run === "inspector" ? badge("running") : badge(d.status)}</div>
            </label>`).join("") : `<div class="empty">No phone is ready. <a href="#/devices">See Phones →</a></div>`}</div>
          <div class="ins-go">
            ${running ? `<button class="btn danger" id="ins-stop">Stop inspector</button>`
                      : `<button class="btn primary" id="ins-start" ${udid ? "" : "disabled"}>Start inspector</button>`}
            <div class="small muted">Opens a session without launching any app, so it shows whatever is on the phone now.
              It closes by itself after 15 idle minutes. Runs cannot use the phone while it is open.</div>
          </div>
        </div>
        ${state && state.state === "starting" ? html`<div class="log ins-startlog">${state.log.map((l) => `<div class="${logClass(l)}">${esc(l)}</div>`).join("") || "Starting…"}</div>` : ""}
        ${state && state.state === "closed" ? html`<div class="note">The inspector closed.${state.log.length ? " Last line: " + esc(state.log[state.log.length - 1]) : ""}</div>` : ""}`;
      $pick.querySelectorAll("input[name=ins-phone]").forEach((r) => r.addEventListener("change", () => {
        location.hash = `#/inspect?udid=${encodeURIComponent(r.value)}`;
      }));
      $pick.querySelector("#ins-start")?.addEventListener("click", async (e) => {
        e.target.disabled = true;
        try { await API.inspect(udid, "start"); watch(); } catch (err) { toast(err.message); e.target.disabled = false; }
      });
      $pick.querySelector("#ins-stop")?.addEventListener("click", async () => {
        await API.inspect(udid, "stop"); $main.innerHTML = ""; drawPick({ state: "none", log: [] });
      });
    }

    let timer = null;
    cleanup.push(() => clearTimeout(timer));
    async function watch() {
      if (!udid || !API.live) { drawPick(null); return; }
      const st = await API.inspect(udid, "state").catch(() => ({ state: "none", log: [] }));
      drawPick(st);
      if (st.state === "starting") timer = setTimeout(watch, 1500);
      else if (st.state === "ready") inspector();
    }
    watch();

    // ---------------- the live inspector ----------------
    let snap = null, sel = null, mode = "select", wire = false, nodes = [], auto = false, busy = false;
    let recording = false, steps = [], recTimer = null;
    cleanup.push(() => { auto = false; clearInterval(recTimer); });
    const KEY = "ibyte.recorder";
    try { const saved = JSON.parse(localStorage.getItem(KEY) || "null"); if (saved && saved.udid === udid) steps = saved.steps || []; } catch (e) { /* storage off */ }
    const saveSteps = () => { try { localStorage.setItem(KEY, JSON.stringify({ udid, steps })); } catch (e) { /* storage off */ } };
    function inspector() {
      $main.innerHTML = html`
        <div class="ins-grid">
          <section class="panel ins-screen-panel">
            <div class="ins-tools">
              <button class="btn sm icon" id="ins-refresh" title="Refresh the screen" aria-label="Refresh">⟳</button>
              <label class="ins-auto small" title="Keep reading the screen, so what you do on the phone shows here">
                <input type="checkbox" id="ins-auto"> Auto</label>
              <div class="seg" role="group" aria-label="Click on the screen to">
                <button data-mode="select" class="on" title="Click shows an element's details">Select</button><button data-mode="tap" title="Click taps the phone there">Tap phone</button></div>
              <label class="small"><input type="checkbox" id="ins-wire"> Wireframe</label>
            </div>
            <div class="ins-tools">
              <button class="btn sm icon" data-scroll="up" title="Scroll up" aria-label="Scroll up">↑</button>
              <button class="btn sm icon" data-scroll="down" title="Scroll down" aria-label="Scroll down">↓</button>
              <button class="btn sm" id="ins-home">Home</button>
              <button class="btn sm" id="ins-lock" title="Lock or wake the phone">Lock</button>
              <button class="btn sm" id="ins-shot" title="Download this screenshot">Screenshot</button>
              <button class="btn sm" id="ins-rec" title="Record the phone's screen to a video">● Record screen</button>
            </div>
            <div class="ins-launch">
              <select id="ins-app" aria-label="App to open"><option value="">Loading apps…</option></select>
              <button class="btn sm" id="ins-open">Open</button>
            </div>
            <div class="ins-launch">
              <input id="ins-text" placeholder="Text to type into the focused field">
              <button class="btn sm" id="ins-type">Type</button>
            </div>
            <div class="ins-meta small muted" id="ins-meta">Reading the screen…</div>
            <div class="ins-screen" id="ins-screen"><div class="empty">Reading the screen…</div></div>
          </section>
          <div class="ins-side">
            <section class="panel" id="ins-steps"></section>
            <section class="panel" id="ins-detail"><div class="empty">Click an element on the screen or in the tree.</div></section>
            <section class="panel">
              <div class="ins-tree-head"><h2>Elements</h2><input id="ins-filter" placeholder="Filter by text, id or type"></div>
              <div class="ins-tree" id="ins-tree"></div>
            </section>
          </div>
        </div>`;
      const $ = (q) => $main.querySelector(q);
      $("#ins-refresh").addEventListener("click", refresh);
      $main.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => {
        mode = b.dataset.mode;
        $main.querySelectorAll("[data-mode]").forEach((x) => x.classList.toggle("on", x === b));
        $("#ins-screen").classList.toggle("tapping", mode === "tap");
      }));
      $main.querySelectorAll("[data-scroll]").forEach((b) => b.addEventListener("click", () => act({ action: "scroll", direction: b.dataset.scroll })));
      $("#ins-home").addEventListener("click", () => act({ action: "home" }));
      $("#ins-lock").addEventListener("click", () => act({ action: snap && snap.locked ? "unlock" : "lock" }));
      $("#ins-open").addEventListener("click", () => { const b = $("#ins-app").value; if (b) act({ action: "launch", bundle: b }); });
      $("#ins-type").addEventListener("click", () => { const t = $("#ins-text").value; if (t) act({ action: "type", text: t }); });
      $("#ins-shot").addEventListener("click", downloadShot);
      $("#ins-rec").addEventListener("click", toggleRecord);
      $("#ins-auto").addEventListener("change", (e) => { auto = e.target.checked; if (auto) loop(); });
      $("#ins-wire").addEventListener("change", (e) => { wire = e.target.checked; drawScreen(); });
      $("#ins-filter").addEventListener("input", drawTree);
      API.inspect(udid, "apps").then((list) => {
        const opt = (a) => `<option value="${esc(a.bundle)}">${esc(a.name)} · ${esc(a.bundle)}</option>`;
        $("#ins-app").innerHTML = `<option value="">Choose an app to open…</option>`
          + `<optgroup label="Installed">${list.filter((a) => !a.apple).map(opt).join("")}</optgroup>`
          + `<optgroup label="Apple">${list.filter((a) => a.apple).map(opt).join("")}</optgroup>`;
      }).catch(() => { $("#ins-app").innerHTML = `<option value="">Could not read the apps</option>`; });
      drawSteps();
      refresh();
    }

    // Auto: read the screen again as soon as the last read is done (plus a short pause).
    async function loop() {
      while (auto && $view.querySelector("#ins-meta")) {
        if (!busy) await refresh();
        await new Promise((r) => setTimeout(r, 1200));
      }
    }

    function downloadShot() {
      if (!snap || !snap.screenshot) { toast("No screenshot yet"); return; }
      const a = document.createElement("a");
      a.href = `data:image/jpeg;base64,${snap.screenshot}`;
      a.download = `${(snap.app || "screen").replace(/[^\w.-]/g, "_")}_${new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19)}.jpg`;
      a.click();
    }

    async function toggleRecord() {
      const b = $view.querySelector("#ins-rec");
      b.disabled = true;
      try {
        if (!recording) {
          await API.inspect(udid, "do", { action: "record_start" });
          recording = true; const t0 = Date.now();
          b.classList.add("danger");
          const tick = () => (b.textContent = `■ Stop recording ${fmtDur(Date.now() - t0)}`);
          tick(); recTimer = setInterval(tick, 1000);
        } else {
          b.textContent = "Saving video…";
          const r = await API.inspect(udid, "do", { action: "record_stop" });
          recording = false; clearInterval(recTimer); b.classList.remove("danger");
          const a = document.createElement("a"); a.href = "/" + r.file; a.download = r.file.split("/").pop(); a.click();
          toast(`Saved ${r.file} (${Math.round(r.bytes / 1024)} KB)`);
        }
      } catch (err) { toast(err.message); recording = false; clearInterval(recTimer); b.classList.remove("danger"); }
      if (!recording) b.textContent = "● Record screen";
      b.disabled = false;
    }

    // Step recorder: each action done here becomes a script line.
    function drawSteps() {
      const $s = $view.querySelector("#ins-steps");
      if (!$s) return;
      $s.innerHTML = html`
        <div class="ins-tree-head"><h2>Recorder</h2><span class="spacer"></span>
          <button class="btn sm ${stepsOn ? "danger" : "primary"}" id="rec-toggle">${stepsOn ? "■ Stop recording steps" : "● Record steps"}</button></div>
        <div class="small muted" style="margin-bottom:8px">${stepsOn
          ? "Recording: every tap, scroll, Home, Open and Type done here becomes a line. Taps are named by the element, not the point."
          : "Press Record steps, then drive the phone from here. You get a script to paste or download."}</div>
        ${steps.length ? html`<ol class="rec-lines">${steps.map((l, i) => html`<li><code>${esc(l)}</code><button class="btn sm icon" data-del="${i}" title="Remove this line" aria-label="Remove">×</button></li>`).join("")}</ol>
          <div class="row-btns"><button class="btn sm" id="rec-copy">Copy script</button><button class="btn sm" id="rec-dl">Download .py</button>
            <button class="btn sm" id="rec-undo">Undo last</button><button class="btn sm danger" id="rec-clear">Clear</button></div>`
          : `<div class="empty small">No steps yet.</div>`}`;
      const q = (id) => $s.querySelector(id);
      q("#rec-toggle").addEventListener("click", () => {
        stepsOn = !stepsOn;
        if (stepsOn && mode !== "tap") $view.querySelector('[data-mode="tap"]').click();
        drawSteps();
      });
      $s.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => { steps.splice(+b.dataset.del, 1); saveSteps(); drawSteps(); }));
      q("#rec-undo")?.addEventListener("click", () => { steps.pop(); saveSteps(); drawSteps(); });
      q("#rec-clear")?.addEventListener("click", () => { if (confirm("Clear all recorded steps?")) { steps = []; saveSteps(); drawSteps(); } });
      q("#rec-copy")?.addEventListener("click", async () => { await copyText(scriptText()); toast("Script copied"); });
      q("#rec-dl")?.addEventListener("click", () => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([scriptText()], { type: "text/x-python" }));
        a.download = "recorded_flow.py"; a.click();
      });
    }
    let stepsOn = false;
    const scriptText = () => `"""Recorded flow, made in the iByte inspector. Review before running."""\n\nimport automator as a\n\n\n`
      + `with a.test_case("REC-1", "Recorded flow"):\n    with a.step("Recorded steps"):\n`
      + (steps.length ? steps.map((l) => "        " + l).join("\n") : "        pass") + "\n";
    async function copyText(text) {
      try { await navigator.clipboard.writeText(text); }
      catch (e) { const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove(); }
    }

    async function act(body) {
      $view.querySelector("#ins-meta").textContent = `${body.action}…`;
      busy = true;
      try {
        const r = await API.inspect(udid, "do", body);
        if (stepsOn && r.line) { steps.push(r.line); saveSteps(); drawSteps(); }
        if (!r.ok) toast(`${body.action} did not work on the phone`);
      } catch (err) { toast(err.message); }
      busy = false;
      setTimeout(refresh, 700);              // let the screen settle, then read it
    }

    async function refresh() {
      const $meta = $view.querySelector("#ins-meta");
      if (!$meta) return;
      if (!auto) $meta.textContent = "Reading the screen…";
      busy = true;
      try { snap = await API.inspect(udid, "snap"); }
      catch (err) { $meta.textContent = err.message; busy = false; return; }
      finally { busy = false; }
      const $lock = $view.querySelector("#ins-lock");
      if ($lock) $lock.textContent = snap.locked ? "Unlock" : "Lock";
      nodes = [];
      (function walk(n, depth) { if (!n) return; n.depth = depth; nodes.push(n); (n.children || []).forEach((c) => walk(c, depth + 1)); })(snap.tree, 0);
      const keep = sel && nodes.find((n) => n.path === sel.path && n.bounds === sel.bounds);
      sel = keep || null;
      $meta.innerHTML = html`<b>${esc(snap.app || "unknown app")}</b> · ${snap.size[0]}×${snap.size[1]} points · ${nodes.length} elements · read in ${fmtDur(snap.read_ms)}`;
      drawScreen(); drawTree(); drawDetail();
    }

    const box = (n) => { const [l, t, r, b] = String(n.bounds).split(",").map(Number); return { l, t, r, b, w: r - l, h: b - t }; };
    const short = (t) => String(t || "").replace("XCUIElementType", "");
    const label = (n) => n.text || n.id || n.desc || "";

    function pickAt(x, y) {
      let best = null, area = Infinity;
      for (const n of nodes) {
        const k = box(n);
        if (k.w <= 0 || k.h <= 0 || n.visible === false) continue;
        if (x < k.l || x > k.r || y < k.t || y > k.b) continue;
        const a = k.w * k.h;
        if (a < area || (a === area && label(n) && !label(best))) { best = n; area = a; }
      }
      return best;
    }

    function drawScreen() {
      const $s = $view.querySelector("#ins-screen");
      if (!snap) return;
      const [W, H] = snap.size;
      const pct = (n) => { const k = box(n); return `left:${k.l / W * 100}%;top:${k.t / H * 100}%;width:${k.w / W * 100}%;height:${k.h / H * 100}%`; };
      const frames = wire ? nodes.filter((n) => n.depth > 0 && n.visible !== false && box(n).w > 0 && (label(n) || !(n.children || []).length)) : [];
      $s.innerHTML = html`<div class="ins-phone ${wire ? "wire" : ""}" style="aspect-ratio:${W}/${H}">
          ${snap.screenshot && !wire ? `<img src="data:image/jpeg;base64,${snap.screenshot}" alt="The phone's screen">` : ""}
          ${frames.map((n) => `<div class="ins-frame" style="${pct(n)}"><span>${esc(label(n) || short(n.type))}</span></div>`).join("")}
          <div class="ins-hover" hidden></div>
          ${sel ? `<div class="ins-sel" style="${pct(sel)}"></div>` : ""}
        </div>`;
      const $p = $s.firstElementChild, $hover = $s.querySelector(".ins-hover");
      const toPoint = (e) => { const r = $p.getBoundingClientRect(); return [(e.clientX - r.left) / r.width * W, (e.clientY - r.top) / r.height * H]; };
      $p.addEventListener("mousemove", (e) => {
        const n = pickAt(...toPoint(e));
        if (!n) { $hover.hidden = true; return; }
        $hover.hidden = false; $hover.style.cssText = pct(n);
        $hover.dataset.tip = `${short(n.type)}${label(n) ? ` · ${label(n)}` : ""}`;
      });
      $p.addEventListener("mouseleave", () => { $hover.hidden = true; });
      $p.addEventListener("click", (e) => {
        const [x, y] = toPoint(e);
        if (mode === "tap") { act({ action: "tap", x: Math.round(x), y: Math.round(y) }); return; }
        sel = pickAt(x, y); drawScreen(); drawTree(); drawDetail();
      });
      // A protected screen (DRM video, secure field) comes back black: show the wireframe.
      const img = $s.querySelector("img");
      if (img && !wire) img.addEventListener("load", () => {
        if (isBlank(img)) { wire = true; const c = $view.querySelector("#ins-wire"); if (c) c.checked = true;
          toast("The screenshot is blank (protected content). Showing the wireframe from the tree."); drawScreen(); }
      }, { once: true });
    }

    function isBlank(img) {
      try {
        const c = document.createElement("canvas"); c.width = 40; c.height = 80;
        const g = c.getContext("2d"); g.drawImage(img, 0, 0, 40, 80);
        const d = g.getImageData(0, 0, 40, 80).data;
        let sum = 0, sq = 0; const n = d.length / 4;
        for (let i = 0; i < d.length; i += 4) { const v = (d[i] + d[i + 1] + d[i + 2]) / 3; sum += v; sq += v * v; }
        const mean = sum / n, sd = Math.sqrt(sq / n - mean * mean);
        return mean < 10 && sd < 6;
      } catch (e) { return false; }
    }

    function drawTree() {
      const $t = $view.querySelector("#ins-tree");
      if (!$t || !snap) return;
      const f = ($view.querySelector("#ins-filter").value || "").trim().toLowerCase();
      const keepScroll = $t.scrollTop;
      const rows = f ? nodes.filter((n) => [n.text, n.id, n.desc, n.type].some((v) => String(v || "").toLowerCase().includes(f))) : nodes;
      $t.innerHTML = rows.slice(0, 1500).map((n) => html`<div class="ins-row ${n === sel ? "on" : ""} ${n.visible === false ? "hid" : ""}"
          data-path="${esc(n.path)}" style="padding-left:${f ? 8 : 8 + n.depth * 12}px">
          <span class="t">${esc(short(n.type))}</span>${label(n) ? ` <span class="l">"${esc(label(n))}"</span>` : ""}${n.id && n.id !== n.text ? ` <span class="i">#${esc(n.id)}</span>` : ""}</div>`).join("")
        || `<div class="empty">Nothing matches.</div>`;
      $t.scrollTop = keepScroll;
      $t.querySelectorAll(".ins-row").forEach((r) => r.addEventListener("click", () => {
        sel = nodes.find((n) => n.path === r.dataset.path); drawScreen(); drawTree(); drawDetail();
      }));
      // Scroll the list itself, never the page: scrollIntoView would also move the window.
      const on = $t.querySelector(".ins-row.on");
      if (on) {
        const top = on.offsetTop - $t.offsetTop, bottom = top + on.offsetHeight;
        if (top < $t.scrollTop) $t.scrollTop = top;
        else if (bottom > $t.scrollTop + $t.clientHeight) $t.scrollTop = bottom - $t.clientHeight;
      }
    }

    function drawDetail() {
      const $d = $view.querySelector("#ins-detail");
      if (!$d) return;
      if (!sel) { $d.innerHTML = `<div class="empty">Click an element on the screen or in the tree.</div>`; return; }
      const props = [["Type", short(sel.type)], ["Id", sel.id], ["Text", sel.text], ["Description", sel.desc], ["Value", sel.value],
        ["Bounds (points)", sel.bounds], ["Enabled", String(sel.enabled)], ["Visible", String(sel.visible)], ["Path", "root" + (sel.path ? "/" + sel.path : "")]];
      $d.innerHTML = html`
        <h2>${esc(label(sel) || short(sel.type))}</h2>
        <div class="kv ins-kv">${props.map(([k, v]) => html`<span>${k}</span><div class="${k === "Path" || k.startsWith("Bounds") ? "mono small" : ""}">${v ? esc(v) : `<span class="faint">—</span>`}</div>`).join("")}</div>
        <div class="section-label" style="margin-top:14px">Script lines · best first</div>
        ${(sel.snippets || []).map((s, i) => html`<div class="snip ${s.stable ? "" : "fragile"}">
            <div class="snip-head"><b>${esc(s.label)}</b><span class="badge ${s.stable ? "s-passed" : "s-blocked"}">${s.stable ? "stable" : "fragile"}</span>
              <span class="spacer"></span><button class="btn sm" data-copy="${i}">Copy</button></div>
            <code>${esc(s.code)}</code>
            <div class="small muted">${esc(s.note)}</div>
          </div>`).join("")}
        <div class="small faint" style="margin-top:8px">Scripts start with <code>import automator as a</code>.</div>`;
      $d.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
        await copyText(sel.snippets[+b.dataset.copy].code);
        b.textContent = "Copied"; setTimeout(() => (b.textContent = "Copy"), 1200);
      }));
    }
  }

  async function viewSettings() {
    let data;
    try { data = await API.settings(); }
    catch (err) { $view.innerHTML = html`<div class="page-head"><h1>Settings</h1></div><div class="empty">${esc(err.message)}</div>`; return; }
    const groups = [...new Set(data.schema.map((i) => i.group))];
    const field = (i) => {
      const v = data.values[i.key], id = `set-${i.key}`;
      const input = i.type === "bool"
        ? `<label class="switch"><input type="checkbox" id="${id}" data-key="${i.key}" ${v ? "checked" : ""}><span>${v ? "On" : "Off"}</span></label>`
        : i.type === "choice"
          ? `<select id="${id}" data-key="${i.key}">${i.choices.map(([val, lab]) => `<option value="${esc(val)}" ${val === v ? "selected" : ""}>${esc(lab)}</option>`).join("")}</select>`
          : i.type === "int"
            ? `<input type="number" id="${id}" data-key="${i.key}" min="${i.min}" max="${i.max}" value="${esc(v)}">`
            : `<input type="text" id="${id}" data-key="${i.key}" value="${esc(v)}" spellcheck="false" placeholder="${esc(i.default || "")}">`;
      return html`<div class="set-row"><div><label for="${id}"><b>${esc(i.label)}</b></label><div class="small muted">${esc(i.help)}</div></div><div class="set-input">${input}</div></div>`;
    };
    $view.innerHTML = html`
      <div class="page-head"><h1>Settings</h1><span class="muted">Saved on this Mac only.</span><span class="spacer"></span>
        <button class="btn primary" id="set-save" disabled>Save changes</button></div>
      ${groups.map((g) => html`<section class="panel set-group"><h2>${esc(g)}</h2>${data.schema.filter((i) => i.group === g).map(field).join("")}</section>`).join("")}
      <section class="panel set-group"><h2>Storage</h2><div id="set-storage" class="small muted">Reading…</div>
        <div class="set-row"><div><b>Delete old runs</b><div class="small muted">Removes each run's report, log and screenshots. Running and queued runs are never touched.</div></div>
          <div class="set-input row-btns"><select id="set-days"><option value="7">Older than 7 days</option><option value="30" selected>Older than 30 days</option><option value="90">Older than 90 days</option></select>
          <button class="btn sm danger" id="set-clean">Delete</button></div></div>
      </section>`;
    const $save = $view.querySelector("#set-save");
    $view.querySelectorAll("[data-key]").forEach((el) => el.addEventListener(el.type === "checkbox" ? "change" : "input", () => {
      if (el.type === "checkbox") el.nextElementSibling.textContent = el.checked ? "On" : "Off";
      $save.disabled = false;
    }));
    $save.addEventListener("click", async () => {
      const values = {};
      $view.querySelectorAll("[data-key]").forEach((el) => {
        const item = data.schema.find((i) => i.key === el.dataset.key);
        values[el.dataset.key] = item.type === "bool" ? el.checked : item.type === "int" ? Number(el.value) : el.value.trim();
      });
      $save.disabled = true;
      try { data = await API.saveSettings(values); toast("Settings saved. They apply to the next run or inspector."); }
      catch (err) { toast(err.message); $save.disabled = false; }
    });
    const mb = (b) => b < 1048576 ? `${Math.round(b / 1024)} KB` : `${(b / 1048576).toFixed(1)} MB`;
    const drawStorage = (st) => {
      $view.querySelector("#set-storage").innerHTML = html`<b>${st.runs}</b> runs on disk · reports ${mb(st.bytes.results)} · logs ${mb(st.bytes.logs)} · screenshots and videos ${mb(st.bytes.files)}`;
    };
    API.storage().then(drawStorage).catch(() => {});
    $view.querySelector("#set-clean").addEventListener("click", async () => {
      const days = Number($view.querySelector("#set-days").value);
      if (!confirm(`Delete every run older than ${days} days? This cannot be undone.`)) return;
      try { const r = await API.cleanup(days); drawStorage(r); toast(`Deleted ${r.deleted} run${r.deleted === 1 ? "" : "s"}`); }
      catch (err) { toast(err.message); }
    });
  }

  async function viewDevices(_, opts = {}) {
    const phones = await API.devices(opts);
    const ready = phones.filter((d) => d.status === "ready").length;
    $view.innerHTML = html`
      <div class="page-head"><h1>Phones</h1><span class="muted">${ready} of ${phones.length} ready</span><span class="spacer"></span>
        <button class="btn" id="scan-phones" title="Look for phones on the cable again">Refresh</button>
        <button class="btn primary" id="add-phone">Add a phone</button></div>
      <div id="add-panel"></div>
      <div class="phones">${phones.map((d) => html`
        <section class="panel phone-card" data-udid="${esc(d.udid)}">
          <div class="phone-top"><span class="phone-icon" aria-hidden="true"></span>
            <div><h3>${esc(d.name)}</h3><div class="small muted">iOS ${esc(d.ios)}</div></div>
            <span class="spacer"></span>${badge(d.status)}</div>
          <div class="kv">
            <span>Model</span><div>${esc(d.model)}</div>
            <span>UDID</span><div class="mono small">${esc(d.udid)}</div>
            <span>WDA port</span><div class="mono small">${esc(d.wda_port)}</div>
            <span>WDA start</span><div>${d.wda_family === "legacy" ? "iOS 16 path" : d.wda_family === "modern" ? "iOS 17+ path" : "known once paired"}</div>
            <span>Signing</span><div class="small ${d.signing_status === "warn" ? "why" : ""}">${esc(d.signing || "read when the phone is on the cable")}</div>
            ${d.status === "busy" ? (d.run === "inspector"
              ? html`<span>In use</span><div><a href="#/inspect?udid=${encodeURIComponent(d.udid)}">Inspector is open</a></div>`
              : html`<span>Running</span><div><a href="#/run/${encodeURIComponent(d.run)}" class="mono small">${esc(d.run)}</a></div>`) : ""}
            ${d.queued ? html`<span>Queued</span><div>${d.queued} run${d.queued === 1 ? "" : "s"} waiting</div>` : ""}
          </div>
          ${d.status === "blocked" ? html`<div class="fix"><b>${esc(d.blocker)}</b>${esc(d.fix)}</div>` : ""}
          <div class="row-btns">${d.resign ? `<button class="btn sm primary" data-resign>Re-sign</button>` : ""}<button class="btn sm" data-check>Re-check</button>
            ${d.status === "busy" ? "" : `<button class="btn sm danger" data-remove>Remove</button>`}</div>
          <div data-remove-box></div>
        </section>`).join("")}
      </div>`;
    $view.querySelector("#scan-phones").addEventListener("click", async (e) => {
      e.target.disabled = true; e.target.textContent = "Scanning…";
      try {
        await viewDevices("", { fresh: true });
        const n = $view.querySelectorAll(".phone-card").length;
        toast(`Found ${n} phone${n === 1 ? "" : "s"}`);
      } catch (err) { toast(err.message); e.target.disabled = false; e.target.textContent = "Refresh"; }
    });
    $view.querySelector("#add-phone").addEventListener("click", async () => {
      const box = $view.querySelector("#add-panel");
      if (box.innerHTML) { box.innerHTML = ""; return; }
      const list = (await API.devices({ fresh: true })).filter((d) => d.model !== "—" && d.status !== "busy");
      box.innerHTML = html`<section class="panel" style="margin-bottom:18px">
        <div class="panel-head"><h2>Add a phone</h2></div>
        <p class="note" style="margin-top:0">Plug the new phone into this Mac with a cable and unlock it. Pick it below, give it a name, and press Start. Every step prints what it checked; when the phone needs you, the steps to follow appear in the log.</p>
        ${list.length ? html`<div class="choices">${list.map((d, i) => html`
          <label class="choice ${i === 0 ? "on" : ""}"><input type="radio" name="addp" value="${esc(d.udid)}" ${i === 0 ? "checked" : ""}>
            <div><div class="title">${esc(d.name)}</div><div class="sub">${esc(d.model)} · iOS ${esc(d.ios)} · ${esc(d.udid)}</div></div>
            ${badge(d.status)}</label>`).join("")}</div>
          <label class="field">Name on the dashboard
            <input type="search" id="addp-name" value="${esc(list[0].model)}" maxlength="40" autocomplete="off"></label>
          <button class="btn primary" id="addp-go">Start</button>`
          : `<div class="empty">No phone on a cable. Plug one in, unlock it, then press Add a phone again.</div>`}
      </section>`;
      const name = box.querySelector("#addp-name");
      box.querySelectorAll("input[name=addp]").forEach((r) => r.addEventListener("change", () => {
        box.querySelectorAll(".choice").forEach((c) => c.classList.toggle("on", c.contains(r) && r.checked));
        const d = list.find((x) => x.udid === r.value);
        if (d) name.value = d.model;
      }));
      box.querySelector("#addp-go")?.addEventListener("click", async (e) => {
        const udid = box.querySelector("input[name=addp]:checked")?.value;
        e.target.disabled = true; e.target.textContent = "Starting…";
        try {
          const { run } = await API.addPhone(udid, name.value.trim());
          location.hash = `#/run/${encodeURIComponent(run)}`;
        } catch (err) { toast(err.message); e.target.disabled = false; e.target.textContent = "Start"; }
      });
    });
    $view.querySelectorAll("[data-remove]").forEach((b) => b.addEventListener("click", () => {
      const card = b.closest("[data-udid]"), box = card.querySelector("[data-remove-box]");
      const d = phones.find((p) => p.udid === card.dataset.udid);
      if (box.innerHTML) { box.innerHTML = ""; return; }
      box.innerHTML = html`<div class="fix">
        <b>Remove ${esc(d.name)}?</b>
        Its name and port are forgotten. Choose what else to undo on the phone:
        <label class="small" style="display:flex;gap:8px;margin-top:8px"><input type="checkbox" data-opt="helper" checked>
          Uninstall the XCUITest helper (adding it again will ask for Trust in VPN &amp; Device Management)</label>
        <label class="small" style="display:flex;gap:8px;margin-top:6px"><input type="checkbox" data-opt="unpair">
          Unpair from this Mac (the phone asks "Trust This Computer?" again)</label>
        <div class="small muted" style="margin-top:6px">The phone stays registered to the Apple team; that list is only on developer.apple.com.</div>
        <div style="margin-top:10px;display:flex;gap:8px"><button class="btn sm danger" data-go>Remove</button><button class="btn sm" data-cancel>Cancel</button></div>
        <ul class="checks" data-out></ul></div>`;
      box.querySelector("[data-cancel]").addEventListener("click", () => (box.innerHTML = ""));
      box.querySelector("[data-go]").addEventListener("click", async (e) => {
        const opt = (k) => box.querySelector(`[data-opt=${k}]`).checked;
        e.target.disabled = true; e.target.textContent = "Removing…";
        try {
          const r = await API.removePhone(d.udid, { helper: opt("helper"), unpair: opt("unpair") });
          box.querySelector("[data-out]").innerHTML = r.steps.map((s) => `<li class="${s.ok ? "ok" : "bad"}">${esc(s.step)}: ${esc(s.message)}</li>`).join("");
          e.target.textContent = "Removed";
          toast(`${d.name} removed`);
        } catch (err) { toast(err.message); e.target.disabled = false; e.target.textContent = "Remove"; }
      });
    }));
    $view.querySelectorAll("[data-check]").forEach((b) => b.addEventListener("click", async () => {
      const card = b.closest("[data-udid]");
      b.disabled = true; b.textContent = "Checking…";
      try {
        const d = await API.recheck(card.dataset.udid);
        toast(d.status === "ready" ? `${d.name} is ready` : d.status === "busy" ? `${d.name} is running a script` : `${d.name}: ${d.blocker}`);
        await viewDevices();                       // redraw with what the check found
      } catch (err) { toast(err.message); b.disabled = false; b.textContent = "Re-check"; }
    }));
    // Re-sign runs the add-a-phone flow again: it keeps the name and port and re-signs.
    $view.querySelectorAll("[data-resign]").forEach((b) => b.addEventListener("click", async () => {
      const d = phones.find((x) => x.udid === b.closest("[data-udid]").dataset.udid);
      b.disabled = true;
      try {
        const { run } = await API.addPhone(d.udid, d.name);
        location.hash = `#/run/${encodeURIComponent(run)}`;
      } catch (err) { toast(err.message); b.disabled = false; }
    }));
  }

  API.ready.then(route);
})();
