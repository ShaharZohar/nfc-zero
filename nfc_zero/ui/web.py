"""Optional lightweight Flask companion Web UI for NFC-ZERO (default port 8080)."""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict
from typing import Any, Dict

from flask import Flask, Response, jsonify, request

from .. import __version__
from ..hardware import MockRC522Driver
from ..nfc import NfcService
from ..storage import TagStore

HTML_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>NFC-ZERO Companion</title>
<style>
  :root {
    --bg: #0c0e14; --card: #151924; --border: #273046;
    --fg: #e6edf7; --dim: #8b9bb4; --accent: #38bdf8;
    --ok: #34d399; --warn: #fbbf24; --err: #f87171;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
         background: var(--bg); color: var(--fg); padding: 14px; }
  header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
           border-bottom: 1px solid var(--border); padding-bottom: 10px; margin-bottom: 14px; gap: 8px; }
  h1 { margin: 0; font-size: 1.15rem; color: var(--accent); }
  .badge { padding: 3px 8px; border-radius: 999px; font-size: 0.78rem; background: #1e293b; border: 1px solid var(--border); }
  .badge.ok { color: var(--ok); border-color: #065f46; }
  .badge.warn { color: var(--warn); border-color: #78350f; }
  .badge.err { color: var(--err); border-color: #7f1d1d; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 12px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 12px; }
  .card h2 { margin: 0 0 10px; font-size: 0.95rem; color: var(--accent); text-transform: uppercase; letter-spacing: 0.04em; }
  button { background: #1d4ed8; color: #fff; border: none; border-radius: 6px; padding: 7px 12px;
           font-family: inherit; font-size: 0.85rem; cursor: pointer; }
  button:hover { background: #2563eb; }
  button.sec { background: #334155; }
  button.sec:hover { background: #475569; }
  button.danger { background: #991b1b; }
  button.danger:hover { background: #b91c1c; }
  input, select, textarea { width: 100%; background: #0b0d12; color: var(--fg); border: 1px solid var(--border);
                            border-radius: 6px; padding: 7px; font-family: inherit; font-size: 0.85rem; margin-bottom: 8px; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 8px; }
  .mono { font-size: 0.78rem; background: #090b10; border: 1px solid var(--border); border-radius: 6px;
          padding: 8px; max-height: 220px; overflow: auto; white-space: pre; }
  .msg { font-size: 0.84rem; margin-top: 6px; color: var(--warn); min-height: 1.2em; }
  .vault-item { border: 1px solid var(--border); border-radius: 6px; padding: 8px; margin-bottom: 6px; background: #10141e; }
  .dim { color: var(--dim); font-size: 0.8rem; }
  label.chk { display: flex; align-items: center; gap: 6px; font-size: 0.84rem; margin-bottom: 8px; }
  label.chk input { width: auto; margin: 0; }
</style>
</head>
<body>
<header>
  <h1>NFC-ZERO v__VERSION__ <span class="dim">| Cardputer Zero + RC522</span></h1>
  <div id="hwBadge" class="badge">Checking...</div>
</header>

<div id="mockBar" class="card" style="display:none; margin-bottom:12px;">
  <div class="row" style="margin:0;">
    <span class="badge warn">DEMO SIMULATOR</span>
    <span class="dim">Active Virtual Tag:</span>
    <select id="mockTagSelect" style="width:auto; margin:0;"></select>
    <button class="sec" onclick="switchMockTag()">Switch Tag</button>
  </div>
</div>

<div class="grid">
  <div class="card">
    <h2>1. Read &amp; Inspect Tag</h2>
    <div class="row">
      <button onclick="scanTag()">Scan Full Dump</button>
      <input id="saveLabel" placeholder="Optional label to save..." style="flex:1; margin:0;">
      <button class="sec" onclick="saveLast()">Save</button>
    </div>
    <div id="readMeta" class="dim">Hold a 13.56 MHz tag on the RC522 coil and click Scan.</div>
    <div id="readNdef" style="margin:6px 0;"></div>
    <div id="readHex" class="mono">No dump loaded.</div>
    <div id="readMsg" class="msg"></div>
  </div>

  <div class="card">
    <h2>2. Write Tag</h2>
    <select id="writeMode" onchange="toggleWriteFields()">
      <option value="text">NDEF Text (NTAG / Ultralight)</option>
      <option value="uri">NDEF URL / URI (NTAG / Ultralight)</option>
      <option value="raw">Raw Block / Page Hex</option>
    </select>
    <div id="ndefFields">
      <input id="ndefValue" placeholder="Hello from Cardputer Zero! or https://...">
    </div>
    <div id="rawFields" style="display:none;">
      <input id="rawAddr" type="number" min="1" value="4" placeholder="Block / Page number">
      <input id="rawHex" placeholder="Hex (8 chars NTAG or 32 chars MIFARE)">
      <input id="rawKey" value="FFFFFFFFFFFF" placeholder="MIFARE Key A (12 hex chars)">
    </div>
    <button onclick="doWrite()">Write to Tag</button>
    <div id="writeMsg" class="msg"></div>
  </div>

  <div class="card">
    <h2>3. Clone Tag</h2>
    <div class="dim" style="margin-bottom:6px;">Select a saved tag from the Vault (or use the last scanned tag), place your blank/target tag on the coil, and click Clone.</div>
    <select id="cloneSource">
      <option value="__last__">(Last Scanned Tag)</option>
    </select>
    <label class="chk">
      <input id="cloneUid" type="checkbox">
      Write Block 0 UID (Magic Gen1A / Gen2 CUID MIFARE cards only)
    </label>
    <button onclick="doClone()">Clone &amp; Verify</button>
    <div id="cloneMsg" class="msg"></div>
  </div>

  <div class="card">
    <h2>4. Saved Tag Vault</h2>
    <div class="row">
      <button class="sec" onclick="loadVault()">Refresh</button>
      <label class="sec" style="padding:7px 10px; border-radius:6px; background:#334155; cursor:pointer; font-size:0.85rem;">
        Import .nfc / .json
        <input type="file" id="importFile" style="display:none;" onchange="importTagFile()">
      </label>
    </div>
    <div id="vaultList" style="max-height:260px; overflow:auto;"></div>
  </div>

  <div class="card">
    <h2>5. Cardputer Zero Direct Wiring</h2>
    <div class="mono">TOP ROW (Left -> Right):
 G26 | G25 | G22 | G11 | G10 | G9  | G7
           | RST | SCK | MO  | MI  | SDA(CS1)

POWER: 5V OUT -> [3.3V Reg] -> RC522 3.3V
       G (GND) -> Reg GND   -> RC522 GND
* Enable EXT 5V Rail in Cardputer settings!
* NEVER connect 5V OUT directly to RC522 3.3V!</div>
    <div id="diagOut" class="dim" style="margin-top:8px;"></div>
  </div>
</div>

<script>
async function api(path, opts) {
  const r = await fetch(path, opts);
  return await r.json();
}

async function loadStatus() {
  const s = await api('/api/status');
  const b = document.getElementById('hwBadge');
  const d = s.diagnostics;
  if (d.backend === 'mock') {
    b.className = 'badge warn';
    b.textContent = 'DEMO SIMULATOR (' + d.spi_path + ')';
    document.getElementById('mockBar').style.display = 'block';
    const sel = document.getElementById('mockTagSelect');
    sel.innerHTML = '';
    (s.virtual_tags || []).forEach((t, i) => {
      const o = document.createElement('option');
      o.value = i; o.textContent = t.name + ' [' + t.uid + ']';
      if (i === s.active_virtual_idx) o.selected = true;
      sel.appendChild(o);
    });
  } else if (d.ok) {
    b.className = 'badge ok';
    b.textContent = d.chip_name + ' | ' + d.spi_path + ' @ ' + (d.spi_speed_hz/1000) + 'kHz';
  } else {
    b.className = 'badge err';
    b.textContent = 'RC522 NOT DETECTED';
  }
  document.getElementById('diagOut').textContent =
    'Backend: ' + d.backend + ' | RST: GPIO' + d.rst_pin + ' (' + d.rst_backend + ') | ' +
    (d.error ? ('Error: ' + d.error) : (d.hints || []).join(' '));
}

async function switchMockTag() {
  const idx = parseInt(document.getElementById('mockTagSelect').value, 10);
  await api('/api/mock/select', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({index: idx})});
  await loadStatus();
}

function renderDump(dump) {
  const i = dump.info;
  document.getElementById('readMeta').innerHTML =
    '<b>UID:</b> ' + i.uid + ' | <b>Type:</b> ' + i.tag_type + ' | <b>ATQA:</b> ' + i.atqa + ' | <b>SAK:</b> ' + i.sak;
  const ndef = dump.ndef_records || [];
  document.getElementById('readNdef').innerHTML = ndef.length
    ? ndef.map(r => '<span class="badge ok">NDEF ' + r.record_type.toUpperCase() + ': ' + r.value + '</span>').join(' ')
    : '<span class="dim">No NDEF records decoded</span>';
  const keys = Object.keys(dump.memory || {}).map(Number).sort((a,b)=>a-b);
  document.getElementById('readHex').textContent = keys.map(k => {
    const h = dump.memory[String(k)];
    const spaced = h.match(/.{1,2}/g).join(' ');
    return String(k).padStart(3, '0') + ': ' + spaced;
  }).join('\\n') || '(empty)';
}

async function scanTag() {
  document.getElementById('readMsg').textContent = 'Scanning...';
  const res = await api('/api/scan', {method:'POST'});
  if (!res.ok) {
    document.getElementById('readMsg').textContent = res.error || 'No tag found';
    return;
  }
  renderDump(res.dump);
  document.getElementById('readMsg').textContent = 'Read ' + Object.keys(res.dump.memory).length + ' ' + res.dump.info.unit_name + 's OK';
}

async function saveLast() {
  const label = document.getElementById('saveLabel').value.trim();
  const res = await api('/api/tags/save', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({label})});
  document.getElementById('readMsg').textContent = res.ok ? ('Saved as ' + res.filename) : (res.error || 'Save failed');
  if (res.ok) loadVault();
}

function toggleWriteFields() {
  const m = document.getElementById('writeMode').value;
  document.getElementById('ndefFields').style.display = (m === 'raw') ? 'none' : 'block';
  document.getElementById('rawFields').style.display = (m === 'raw') ? 'block' : 'none';
}

async function doWrite() {
  const m = document.getElementById('writeMode').value;
  document.getElementById('writeMsg').textContent = 'Writing...';
  let res;
  if (m === 'raw') {
    res = await api('/api/write/raw', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({
        address: parseInt(document.getElementById('rawAddr').value, 10),
        hex_data: document.getElementById('rawHex').value,
        key_hex: document.getElementById('rawKey').value
      })
    });
  } else {
    res = await api('/api/write/ndef', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({kind: m, value: document.getElementById('ndefValue').value})
    });
  }
  document.getElementById('writeMsg').textContent = res.message || res.error || 'Done';
}

async function doClone() {
  document.getElementById('cloneMsg').textContent = 'Cloning...';
  const filename = document.getElementById('cloneSource').value;
  const write_uid = document.getElementById('cloneUid').checked;
  const res = await api('/api/clone', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({filename, write_uid})
  });
  document.getElementById('cloneMsg').textContent = res.message || res.error || 'Done';
}

async function loadVault() {
  const res = await api('/api/tags');
  const list = document.getElementById('vaultList');
  const sel = document.getElementById('cloneSource');
  sel.innerHTML = '<option value="__last__">(Last Scanned Tag)</option>';
  list.innerHTML = '';
  (res.tags || []).forEach(t => {
    const o = document.createElement('option');
    o.value = t.filename; o.textContent = t.label + ' [' + t.info.uid + ']';
    sel.appendChild(o);

    const div = document.createElement('div');
    div.className = 'vault-item';
    div.innerHTML = '<div><b>' + t.label + '</b> <span class="dim">(' + t.info.tag_type + ')</span></div>' +
      '<div class="dim">UID: ' + t.info.uid + ' | ' + Object.keys(t.memory).length + ' ' + t.info.unit_name + 's</div>' +
      '<div class="row" style="margin:6px 0 0;">' +
      '<button class="sec" onclick="viewSaved(\\'' + t.filename + '\\')">Inspect</button>' +
      '<a href="/api/tags/' + encodeURIComponent(t.filename) + '/export.nfc" style="color:var(--accent);font-size:0.8rem;">Export .nfc</a>' +
      '<button class="danger" onclick="delSaved(\\'' + t.filename + '\\')">Delete</button></div>';
    list.appendChild(div);
  });
  if (!(res.tags || []).length) list.innerHTML = '<div class="dim">No saved tags yet.</div>';
}

async function viewSaved(fname) {
  const res = await api('/api/tags/' + encodeURIComponent(fname));
  if (res.ok) renderDump(res.dump);
}

async function delSaved(fname) {
  await api('/api/tags/' + encodeURIComponent(fname), {method:'DELETE'});
  loadVault();
}

async function importTagFile() {
  const inp = document.getElementById('importFile');
  if (!inp.files.length) return;
  const f = inp.files[0];
  const text = await f.text();
  await api('/api/tags/import', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({filename: f.name, content: text})
  });
  inp.value = '';
  loadVault();
}

loadStatus();
loadVault();
</script>
</body>
</html>
"""


def create_web_app(service: NfcService, store: TagStore) -> Flask:
    app = Flask("nfc_zero_web")
    logging.getLogger("werkzeug").setLevel(logging.ERROR)

    @app.route("/")
    def index() -> Response:
        return Response(HTML_PAGE.replace("__VERSION__", __version__), mimetype="text/html")

    @app.route("/api/status")
    def api_status():
        diag = service.diagnostics()
        payload: Dict[str, Any] = {
            "version": __version__,
            "diagnostics": asdict(diag),
        }
        if isinstance(service.driver, MockRC522Driver):
            payload["virtual_tags"] = [
                {"name": t.name, "uid": t.uid.hex(":").upper(), "memory_type": t.memory_type}
                for t in service.driver.virtual_tags
            ]
            payload["active_virtual_idx"] = service.driver._active_idx
        return jsonify(payload)

    @app.route("/api/mock/select", methods=["POST"])
    def api_mock_select():
        if not isinstance(service.driver, MockRC522Driver):
            return jsonify({"ok": False, "error": "Not in mock/demo mode"}), 400
        body = request.get_json(silent=True) or {}
        idx = int(body.get("index", 0))
        tag = service.driver.select_virtual_tag(idx)
        return jsonify({"ok": True, "name": tag.name, "uid": tag.uid.hex(":").upper()})

    @app.route("/api/scan", methods=["POST"])
    def api_scan():
        dump = service.read_full_dump()
        if dump is None:
            return jsonify({"ok": False, "error": "No tag detected on coil"}), 404
        return jsonify({"ok": True, "dump": dump.to_dict()})

    @app.route("/api/write/ndef", methods=["POST"])
    def api_write_ndef():
        body = request.get_json(silent=True) or {}
        kind = str(body.get("kind", "text")).lower()
        value = str(body.get("value", "")).strip()
        if not value:
            return jsonify({"ok": False, "message": "Value is required"}), 400
        if kind == "uri":
            res = service.write_ndef_uri(value)
        else:
            res = service.write_ndef_text(value, lang=str(body.get("lang", "en")))
        return jsonify(asdict(res)), (200 if res.ok else 400)

    @app.route("/api/write/raw", methods=["POST"])
    def api_write_raw():
        body = request.get_json(silent=True) or {}
        try:
            addr = int(body.get("address", -1))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "message": "Invalid address"}), 400
        res = service.write_raw(
            address=addr,
            hex_data=str(body.get("hex_data", "")),
            key_hex=str(body.get("key_hex", "FFFFFFFFFFFF")),
            allow_trailer=bool(body.get("allow_trailer", False)),
        )
        return jsonify(asdict(res)), (200 if res.ok else 400)

    @app.route("/api/clone", methods=["POST"])
    def api_clone():
        body = request.get_json(silent=True) or {}
        fname = str(body.get("filename", "__last__"))
        write_uid = bool(body.get("write_uid", False))
        magic_mode = str(body.get("magic_mode", "auto"))

        source = service.last_dump if fname == "__last__" else store.load(fname)
        if source is None:
            return jsonify({"ok": False, "message": "Source tag not found. Scan or select a saved tag first."}), 404
        res = service.clone_dump(source, write_uid=write_uid, magic_mode=magic_mode)
        return jsonify(asdict(res)), (200 if res.ok else 400)

    @app.route("/api/tags")
    def api_list_tags():
        return jsonify({"ok": True, "tags": [t.to_dict() for t in store.list_tags()]})

    @app.route("/api/tags/save", methods=["POST"])
    def api_save_tag():
        body = request.get_json(silent=True) or {}
        if service.last_dump is None:
            return jsonify({"ok": False, "error": "No scanned tag in memory yet"}), 400
        path = store.save(service.last_dump, label=body.get("label") or None)
        return jsonify({"ok": True, "filename": path.name})

    @app.route("/api/tags/<filename>", methods=["GET"])
    def api_get_tag(filename: str):
        dump = store.load(filename)
        if dump is None:
            return jsonify({"ok": False, "error": "Not found"}), 404
        return jsonify({"ok": True, "dump": dump.to_dict()})

    @app.route("/api/tags/<filename>", methods=["DELETE"])
    def api_delete_tag(filename: str):
        deleted = store.delete(filename)
        return jsonify({"ok": deleted})

    @app.route("/api/tags/<filename>/export.nfc")
    def api_export_nfc(filename: str):
        dump = store.load(filename)
        if dump is None:
            return Response("Not found", status=404)
        nfc_txt = store.export_flipper_nfc(dump)
        out_name = filename.replace(".json", "") + ".nfc"
        return Response(
            nfc_txt,
            mimetype="text/plain",
            headers={"Content-Disposition": f'attachment; filename="{out_name}"'},
        )

    @app.route("/api/tags/import", methods=["POST"])
    def api_import_tag():
        import json as _json

        body = request.get_json(silent=True) or {}
        fname = str(body.get("filename", "imported.nfc"))
        content = str(body.get("content", ""))
        if not content.strip():
            return jsonify({"ok": False, "error": "Empty file"}), 400
        try:
            if fname.lower().endswith(".json"):
                from ..nfc.models import TagDump

                dump = TagDump.from_dict(_json.loads(content))
            else:
                dump = store.import_flipper_nfc(content, label=fname.rsplit(".", 1)[0])
            path = store.save(dump)
            return jsonify({"ok": True, "filename": path.name})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    return app


def start_web_viewer(
    service: NfcService,
    store: TagStore,
    host: str = "0.0.0.0",
    port: int = 8080,
) -> threading.Thread:
    """Launch the Flask companion server in a background daemon thread."""
    app = create_web_app(service, store)

    def _run() -> None:
        app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)

    thread = threading.Thread(target=_run, name="nfc-zero-web", daemon=True)
    thread.start()
    return thread
