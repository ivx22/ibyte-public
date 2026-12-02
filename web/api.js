// Data layer: one function per server endpoint (server/app.py).
(function () {
  "use strict";

  async function call(method, path, body) {
    let res;
    try {
      res = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {},
                                body: body ? JSON.stringify(body) : undefined });
    } catch (e) {
      throw new Error("Cannot reach the iByte server. Start it with tools/serve.sh.");
    }
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try { msg = (await res.json()).detail || msg; } catch (e) { /* not JSON */ }
      throw new Error(msg);
    }
    return res.json();
  }
  const qs = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v)).toString();
  const server = {
    projects: () => call("GET", "/api/projects"),
    devices: (opts = {}) => call("GET", opts.fresh ? "/api/devices?fresh=1" : "/api/devices"),
    recheck: (udid) => call("POST", `/api/devices/${encodeURIComponent(udid)}/check`),
    runs: (filter = {}) => call("GET", `/api/runs?${qs(filter)}`),
    run: (id) => call("GET", `/api/runs/${encodeURIComponent(id)}`).catch(() => null),
    start: (script, device) => call("POST", "/api/runs", { script, device }),  // {run, queued?, ahead?}
    addPhone: (udid, name) => call("POST", `/api/devices/${encodeURIComponent(udid)}/add`, { name }),
    removePhone: (udid, opts) => call("POST", `/api/devices/${encodeURIComponent(udid)}/remove`, opts),
    stop: (id) => call("POST", `/api/runs/${encodeURIComponent(id)}/stop`).then((r) => r.stopped),
    settings: () => call("GET", "/api/settings"),
    saveSettings: (values) => call("PUT", "/api/settings", { values }),
    storage: () => call("GET", "/api/storage"),
    cleanup: (days) => call("POST", "/api/storage/cleanup", { days }),
    deleteScript: (path) => call("POST", "/api/scripts/delete", { path }),
    // Inspector: what = "start" | "state" | "snap" | "stop" | "do"; for "do", body = {action, ...}
    inspect(udid, what, body) {
      const base = `/api/inspect/${encodeURIComponent(udid)}`;
      if (what === "state") return call("GET", base);
      if (what === "snap") return call("GET", `${base}/snap`);
      if (what === "apps") return call("GET", `${base}/apps`);
      if (what === "do") { const { action, ...rest } = body; return call("POST", `${base}/do/${action}`, rest); }
      return call("POST", `${base}/${what}`);
    },
    follow(id, onLine, onEnd, onTick) {
      let next = 0, stopped = false, timer = null;
      const tick = async () => {
        if (stopped) return;
        try {
          const r = await call("GET", `/api/runs/${encodeURIComponent(id)}/log?since=${next}`);
          r.lines.forEach(onLine); next = r.next;
          if (onTick) onTick(r);
          if (r.status !== "running" && r.status !== "queued") {
            stopped = true;
            if (onEnd) onEnd(await call("GET", `/api/runs/${encodeURIComponent(id)}`));
            return;
          }
        } catch (e) { /* server busy or restarting: try again */ }
        timer = setTimeout(tick, 700);
      };
      tick();
      return () => { stopped = true; clearTimeout(timer); };
    },
  };

  const API = Object.assign({ live: false }, server);
  API.ready = fetch("/api/health").then((r) => (r.ok ? r.json() : null)).catch(() => null).then((h) => {
    const pill = document.querySelector(".demo-pill");
    if (h && h.live) {
      API.live = true;
      if (pill) { pill.textContent = "Live"; pill.classList.add("live"); pill.title = `Connected to ${h.host}`; }
    } else if (pill) {
      pill.textContent = "Offline"; pill.title = "Start the server with tools/serve.sh";
    }
  });

  window.API = API;
})();
