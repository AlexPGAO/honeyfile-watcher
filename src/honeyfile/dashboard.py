"""Dashboard: renders the SQLite event history into a single-file HTML
page (terminal/CRT aesthetic — Share Tech Mono, #00ff99 on #0a0f1a).
`--serve` runs a tiny stdlib HTTP server that re-renders on each refresh,
so it doubles as a live view while the watcher runs.
"""

from __future__ import annotations

import http.server
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .storage import EventStore

_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>// HONEYFILE MONITOR</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Share+Tech+Mono&display=swap');
:root { --bg:#0a0f1a; --panel:#0d1420; --line:#16202f; --green:#00ff99; --dim:#5c7089; --red:#ff4d5e; --amber:#ffb347; --cyan:#4dd0e1; }
* { margin:0; padding:0; box-sizing:border-box; }
body { background:var(--bg); color:#c8d6e5; font-family:'Share Tech Mono', monospace; padding:24px; }
.wrap { max-width:1100px; margin:0 auto; }
h1 { color:var(--green); font-size:1.4rem; letter-spacing:1px; }
h1::before { content:'// '; color:var(--dim); }
h2 { color:var(--green); font-size:1rem; margin:28px 0 12px; }
h2::before { content:'// '; color:var(--dim); }
.sub { color:var(--dim); font-size:.8rem; margin-top:4px; }
.cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin-top:20px; }
.card { background:var(--panel); border:1px solid var(--line); padding:14px; }
.card .num { color:var(--green); font-size:1.8rem; }
.card .lbl { color:var(--dim); font-size:.75rem; text-transform:uppercase; letter-spacing:1px; }
.bar-row { display:flex; align-items:center; gap:10px; margin:6px 0; font-size:.85rem; }
.bar-row .name { width:110px; color:var(--dim); }
.bar-track { flex:1; background:var(--panel); border:1px solid var(--line); height:18px; }
.bar-fill { height:100%; background:var(--green); opacity:.85; }
.bar-row .val { width:40px; text-align:right; color:var(--green); }
.filters { margin:0 0 10px; display:flex; gap:8px; flex-wrap:wrap; }
.filters button { background:var(--panel); border:1px solid var(--line); color:var(--dim); font-family:inherit; font-size:.75rem; padding:6px 12px; cursor:pointer; }
.filters button.active { color:var(--bg); background:var(--green); border-color:var(--green); }
table { width:100%; border-collapse:collapse; font-size:.8rem; }
th { text-align:left; color:var(--dim); text-transform:uppercase; letter-spacing:1px; font-size:.7rem; padding:8px; border-bottom:1px solid var(--green); }
td { padding:8px; border-bottom:1px solid var(--line); }
tr:hover td { background:var(--panel); }
.t-MODIFIED { color:var(--amber); } .t-DELETED { color:var(--red); }
.t-MOVED { color:var(--cyan); } .t-CREATED { color:var(--green); }
.path { color:#c8d6e5; word-break:break-all; }
.empty { color:var(--dim); padding:30px; text-align:center; border:1px dashed var(--line); margin-top:10px; }
.cursor::after { content:'█'; animation:blink 1s steps(1) infinite; color:var(--green); }
@keyframes blink { 50% { opacity:0; } }
footer { color:var(--dim); font-size:.7rem; margin-top:36px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>HONEYFILE MONITOR<span class="cursor"></span></h1>
  <div class="sub">generated __GENERATED__ · overnight-hacker blue team toolkit</div>

  <div class="cards">
    <div class="card"><div class="num" id="c-total">0</div><div class="lbl">total events</div></div>
    <div class="card"><div class="num" id="c-24h">0</div><div class="lbl">last 24h</div></div>
    <div class="card"><div class="num" id="c-files">0</div><div class="lbl">files triggered</div></div>
    <div class="card"><div class="num" id="c-top">—</div><div class="lbl">top event type</div></div>
  </div>

  <h2>EVENTS BY TYPE</h2>
  <div id="bars"></div>

  <h2>EVENT LOG</h2>
  <div class="filters" id="filters"></div>
  <table>
    <thead><tr><th>time (utc)</th><th>event</th><th>file</th><th>host</th><th>logged in</th><th>+dup</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
  <div class="empty" id="empty" style="display:none">no events recorded — the trap is set, nothing has touched it yet</div>

  <footer>honeyfile-monitor v2 · events.db → dashboard · attribution = watcher host context (auditd accessor attribution on roadmap)</footer>
</div>

<script>
const EVENTS = __EVENTS__;
const TYPES = ['ALL','MODIFIED','DELETED','MOVED','CREATED'];
let active = 'ALL';

function fmtTs(ts){ return ts.replace('T',' ').replace('+00:00','Z'); }

function render(){
  const rows = document.getElementById('rows');
  rows.innerHTML = '';
  const shown = EVENTS.filter(e => active==='ALL' || e.event_type===active);
  document.getElementById('empty').style.display = shown.length ? 'none' : 'block';
  for (const e of shown){
    const tr = document.createElement('tr');
    const sys = e.system || {};
    const logged = (sys.logged_in || []).join(', ') || '—';
    tr.innerHTML = `<td>${fmtTs(e.timestamp)}</td>`+
      `<td class="t-${e.event_type}">${e.event_type}</td>`+
      `<td class="path">${e.path}</td>`+
      `<td>${sys.hostname || '—'}</td>`+
      `<td>${logged}</td>`+
      `<td>${e.suppressed_repeats || ''}</td>`;
    rows.appendChild(tr);
  }
}

function init(){
  document.getElementById('c-total').textContent = EVENTS.length;
  const dayAgo = Date.now() - 86400000;
  document.getElementById('c-24h').textContent =
    EVENTS.filter(e => new Date(e.timestamp).getTime() > dayAgo).length;
  document.getElementById('c-files').textContent = new Set(EVENTS.map(e=>e.path)).size;

  const counts = {};
  for (const e of EVENTS) counts[e.event_type] = (counts[e.event_type]||0)+1;
  const entries = Object.entries(counts).sort((a,b)=>b[1]-a[1]);
  document.getElementById('c-top').textContent = entries.length ? entries[0][0] : '—';

  const max = entries.length ? entries[0][1] : 1;
  const bars = document.getElementById('bars');
  for (const [name,n] of entries){
    const row = document.createElement('div');
    row.className = 'bar-row';
    row.innerHTML = `<div class="name">${name}</div>`+
      `<div class="bar-track"><div class="bar-fill" style="width:${(n/max*100).toFixed(1)}%"></div></div>`+
      `<div class="val">${n}</div>`;
    bars.appendChild(row);
  }
  if (!entries.length) bars.innerHTML = '<div class="sub">no data yet</div>';

  const filters = document.getElementById('filters');
  for (const t of TYPES){
    const b = document.createElement('button');
    b.textContent = t;
    if (t===active) b.className='active';
    b.onclick = () => { active=t;
      filters.querySelectorAll('button').forEach(x=>x.className='');
      b.className='active'; render(); };
    filters.appendChild(b);
  }
  render();
}
init();
</script>
</body>
</html>
"""


def render(store: EventStore) -> str:
    events = store.all_events()
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return _TEMPLATE.replace("__GENERATED__", generated).replace(
        "__EVENTS__", json.dumps(events)
    )


def generate(db_path: Path, out_path: Path) -> Path:
    store = EventStore(db_path)
    try:
        out_path.write_text(render(store))
    finally:
        store.close()
    return out_path


def serve(db_path: Path, port: int = 8777) -> None:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            store = EventStore(db_path)
            try:
                body = render(store).encode()
            finally:
                store.close()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler) as httpd:
        print(f"📊 dashboard: http://127.0.0.1:{port}  (Ctrl+C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n🛑 dashboard stopped")
