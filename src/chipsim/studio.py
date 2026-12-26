"""Dark-mode local web studio for chipsim (stdlib HTTP server)."""

from __future__ import annotations

import io
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .cpu import AssemblyError, run_program
from .presets import PRESET_LIST, get_preset
from .renderer import pick_cycle, render_frame

_CACHE: dict[tuple[str, bool], object] = {}


def _result(preset: str | None, source: str | None, forwarding: bool):
    if source is not None:
        return run_program(source, forwarding=forwarding), "Custom Assembly", None
    p = get_preset(preset or PRESET_LIST[0].key)
    key = (p.key, forwarding)
    if key not in _CACHE:
        _CACHE[key] = run_program(p.source, forwarding=forwarding)
    return _CACHE[key], p.title, p.key


_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>chipsim Studio — PG-8 Pipelined RISC CPU</title>
<style>
 :root { --bg:#07090d; --panel:#0e1118; --border:#2a2f3d; --text:#e2e8f0; --muted:#8290a6; --gold:#deb24a; --cyan:#38d6f0; }
 * { box-sizing:border-box; }
 body { margin:0; font-family:ui-sans-serif,system-ui,sans-serif; background:var(--bg); color:var(--text); display:flex; min-height:100vh; }
 aside { width:350px; background:var(--panel); border-right:1px solid var(--border); padding:20px; display:flex; flex-direction:column; gap:12px; }
 h1 { margin:0; font-size:20px; letter-spacing:.1em; color:var(--gold); }
 .sub { color:var(--muted); font-size:12px; }
 label { display:flex; flex-direction:column; gap:5px; font-size:12px; color:var(--muted); }
 .row { display:flex; justify-content:space-between; color:var(--text); font-weight:600; }
 select, textarea { width:100%; background:#090b10; color:var(--text); border:1px solid var(--border); border-radius:6px; padding:7px 8px; }
 textarea { height:210px; font-family:ui-monospace,monospace; font-size:12px; }
 input[type=range] { width:100%; accent-color:var(--cyan); }
 .chk { flex-direction:row; align-items:center; gap:8px; color:var(--text); }
 .btns { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
 button, a.dl { background:#161b26; color:var(--text); border:1px solid #3a4256; border-radius:6px; padding:9px; font-size:12px;
   font-weight:600; text-align:center; text-decoration:none; cursor:pointer; }
 button.primary { background:var(--gold); color:#120d02; border-color:var(--gold); grid-column:span 2; }
 .stats { font-family:ui-monospace,monospace; font-size:11px; color:var(--muted); background:#090b10; border:1px solid var(--border);
   border-radius:6px; padding:10px; white-space:pre-line; line-height:1.6; }
 .err { color:#f45660; font-size:12px; white-space:pre-line; }
 main { flex:1; display:flex; align-items:center; justify-content:center; padding:24px; }
 #preview { max-width:100%; max-height:90vh; border:1px solid var(--border); border-radius:8px; box-shadow:0 16px 48px rgba(0,0,0,.6); }
</style></head><body>
<aside>
 <div><h1>CHIPSIM STUDIO</h1><div class="sub">PG-8 4-stage pipelined 8-bit RISC · MIT · proofgauge</div></div>
 <label>Preset<select id="preset">__OPTIONS__</select></label>
 <label class="chk"><input type="checkbox" id="fwd" checked/> Data forwarding enabled</label>
 <label><span class="row"><span>Cycle</span><span id="v_cycle">1</span></span>
   <input id="cycle" type="range" min="1" max="1" value="1"/></label>
 <div class="btns"><button id="play">&#9654; Play</button><button id="reset">&#8634; Reset</button></div>
 <label>Assembly source<textarea id="src" spellcheck="false"></textarea></label>
 <div class="btns">
   <button class="primary" id="assemble">Assemble &amp; Run Custom Source</button>
   <a class="dl" id="png" download="chipsim-frame.png">Export PNG</a>
   <a class="dl" id="json" download="chipsim-waveform.json">Export JSON Waveform</a>
 </div>
 <div class="err" id="err"></div>
 <div class="stats" id="stats">loading…</div>
</aside>
<main><img id="preview" alt="datapath"/></main>
<script>
const SRC = __SOURCES__;
const $ = (id) => document.getElementById(id);
let custom = null, timer = null, summary = null;
function params() {
  const p = new URLSearchParams();
  if (custom !== null) p.set('source', custom); else p.set('preset', $('preset').value);
  p.set('forwarding', $('fwd').checked ? '1' : '0');
  return p;
}
async function refresh(setCycle) {
  $('err').textContent = '';
  const r = await fetch('/api/summary?' + params().toString());
  const j = await r.json();
  if (!r.ok) { $('err').textContent = j.error; return; }
  summary = j;
  if (!j.halted) $('err').textContent = 'Cycle limit reached. The trace is incomplete.';
  $('cycle').max = j.cycles;
  if (setCycle) $('cycle').value = Math.min(setCycle, j.cycles);
  if (+$('cycle').value > j.cycles) $('cycle').value = j.cycles;
  draw();
}
function draw() {
  const c = $('cycle').value;
  $('v_cycle').textContent = c + ' / ' + (summary ? summary.cycles : '?');
  const p = params(); p.set('cycle', c);
  $('preview').src = '/api/frame.png?' + p.toString();
  $('png').href = $('preview').src;
  $('json').href = '/api/waveform.json?' + params().toString();
  if (summary) {
    const t = summary.trace[+c - 1];
    const regs = t.registers.map((v, i) => 'R' + i + '=' + v.toString(16).toUpperCase().padStart(2, '0')).join(' ');
    $('stats').textContent = 'cycles ' + summary.cycles + '  retired ' + summary.retired + '  IPC ' + summary.ipc + '\n' +
      'stalls ' + summary.stalls + '  flushes ' + summary.flushes + '  forwards ' + summary.forwards + '\n' +
      'IF ' + t.stages.IF + '\nID ' + t.stages.ID + '\nEX ' + t.stages.EX + '\nWB ' + t.stages.WB + '\n' + regs +
      '\nZ' + t.flags.Z + ' C' + t.flags.C + ' V' + t.flags.V + '  TX=' + t.tx;
  }
}
$('preset').onchange = () => { custom = null; $('src').value = SRC[$('preset').value]; refresh().then(() => { if (summary) { $('cycle').value = summary.focus; draw(); } }); };
$('fwd').onchange = () => refresh();
$('cycle').oninput = draw;
$('assemble').onclick = () => { custom = $('src').value; refresh(1); };
$('reset').onclick = () => { $('cycle').value = 1; draw(); };
$('play').onclick = () => {
  if (timer) { clearInterval(timer); timer = null; $('play').textContent = '\u25B6 Play'; return; }
  $('play').textContent = '\u275A\u275A Pause';
  timer = setInterval(() => {
    let c = +$('cycle').value + 1;
    if (summary && c > summary.cycles) c = 1;
    $('cycle').value = c; draw();
  }, 250);
};
$('src').value = SRC[$('preset').value];
refresh().then(() => { if (summary) { $('cycle').value = summary.focus; draw(); } });
</script></body></html>"""


def _html() -> str:
    options = "\n".join(
        f'<option value="{p.key}">{p.title} — {p.tagline}</option>' for p in PRESET_LIST
    )
    sources = json.dumps({p.key: p.source for p in PRESET_LIST}).replace("</", "<" + "/")
    return _HTML.replace("__OPTIONS__", options).replace("__SOURCES__", sources)


class StudioHandler(BaseHTTPRequestHandler):
    server_version = "chipsim-studio/1.0"

    def log_message(self, fmt: str, *args) -> None:  # quiet
        return

    def _send(
        self, body: bytes, ctype: str, status: int = 200, filename: str | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200) -> None:
        self._send(json.dumps(obj).encode(), "application/json", status)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path in ("/", "/index.html"):
            self._send(_html().encode(), "text/html; charset=utf-8")
            return
        if url.path == "/api/presets":
            self._json(
                [{"key": p.key, "title": p.title, "tagline": p.tagline} for p in PRESET_LIST]
            )
            return
        if url.path not in ("/api/summary", "/api/frame.png", "/api/waveform.json"):
            self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return
        preset = q.get("preset", [None])[0]
        source = q.get("source", [None])[0]
        forwarding = q.get("forwarding", ["1"])[0] != "0"
        try:
            res, title, key = _result(preset, source, forwarding)
        except (AssemblyError, KeyError) as exc:
            self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if url.path == "/api/summary":
            d = res.to_dict()
            d["focus"] = pick_cycle(res, key)
            self._json(d)
        elif url.path == "/api/waveform.json":
            self._send(
                json.dumps(res.to_dict(), indent=1).encode(),
                "application/json",
                filename="chipsim-waveform.json",
            )
        else:
            try:
                cycle = int(q.get("cycle", ["1"])[0])
            except ValueError:
                cycle = 1
            img = render_frame(
                res, cycle, title=title, subtitle=f"forwarding {'on' if forwarding else 'off'}"
            )
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            self._send(buf.getvalue(), "image/png")


def create_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), StudioHandler)


def run_studio(host: str = "127.0.0.1", port: int = 8765) -> None:
    srv = create_server(host, port)
    print(f"chipsim studio: http://{host}:{srv.server_address[1]}/  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
