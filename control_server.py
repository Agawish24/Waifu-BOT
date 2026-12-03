"""Bot Control Server — HTTP dashboard with priority configuration, logs, and controls.

Run: python control_server.py
Then open: http://127.0.0.1:8765

Endpoints:
  GET  /                    — HTML dashboard
  GET  /api/state           — full state (JSON)
  POST /api/command         — { bot, action } — pause/resume/stop
  GET  /api/config          — current priority config (JSON)
  POST /api/config          — update priority config (JSON)
  GET  /api/logs            — recent log entries (JSON)
"""

import json
import os
import threading
from datetime import datetime, timezone
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "control_state.json")
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "control_config.json")
PORT = 8765
MAX_LOG_ENTRIES = 200

# In-memory log (shared across requests)
log_lock = threading.Lock()
log_entries = []


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def add_log(level, message, source="dashboard"):
    entry = {
        "ts": now_iso(),
        "level": level,   # info, warn, error, success
        "message": message,
        "source": source,
    }
    with log_lock:
        log_entries.append(entry)
        if len(log_entries) > MAX_LOG_ENTRIES:
            log_entries.pop(0)
    print(f"[control_server] [{entry['ts']}] {level.upper()}: {message}")


def get_logs():
    with log_lock:
        return list(log_entries)


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def save_json(path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as exc:
        add_log("error", f"Failed to save {path}: {exc}")


# Default control state
DEFAULT_STATE = {
    "pc_bot": "running",
    "android_bot": "running",
    "last_command": None,
    "last_command_time": None,
}

# Default priority config
DEFAULT_CONFIG = {
    "priority_order": [
        "P0_complete_equipment",
        "P1_defense_percent",
        "P2a_slot_above_hp",
        "P2b_hp_percent",
        "P2c_slot_below_hp",
        "P3_unknown_slot_upgrade",
        "Fallback_offensive",
        "CRITICAL_DAMAGE_PERCENT",
        "CRITICAL_RATE_PERCENT",
        "TRUE_DAMAGE_PERCENT",
        "COOLDOWN_PERCENT",
    ],
    "evasion_ban": True,
    "auto_upgrade_altar": True,
    "reroll_enabled": True,
    "max_rerolls": 2,
    "stat_caps": {
        "Critical Chance": 100,
        "Critical Damage": None,
        "Damage": None,
        "Attack Damage": None,
        "Attack Speed": None,
        "Skill Damage": None,
        "Cooldown": None,
        "True Damage": None,
        "Defense": None,
        "HP": None,
        "Evasion": None,
    },
    "current_stats": {},
}

state = load_json(STATE_FILE, dict(DEFAULT_STATE))
config_data = load_json(CONFIG_FILE, dict(DEFAULT_CONFIG))

# Ensure all defaults exist
for k, v in DEFAULT_STATE.items():
    state.setdefault(k, v)
for k, v in DEFAULT_CONFIG.items():
    if k == "priority_order" and isinstance(config_data.get("priority_order"), list):
        # Keep user's custom order if present
        pass
    elif k == "stat_caps" and isinstance(config_data.get("stat_caps"), dict):
        for cap_key, cap_val in v.items():
            config_data["stat_caps"].setdefault(cap_key, cap_val)
    elif k == "current_stats" and isinstance(config_data.get("current_stats"), dict):
        pass
    else:
        config_data.setdefault(k, v)

save_json(STATE_FILE, state)
save_json(CONFIG_FILE, config_data)

add_log("info", "Control server started", source="system")


HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>WaifuOverlord Bot Control Center</title>
<style>
  :root {
    --bg: #0f172a;
    --card: #1e293b;
    --accent: #38bdf8;
    --success: #16a34a;
    --warn: #ca8a04;
    --error: #dc2626;
    --muted: #64748b;
    --text: #f1f5f9;
    --text-dim: #94a3b8;
    --border: #334155;
    --radius: 12px;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', system-ui, sans-serif; background: var(--bg); color: var(--text); padding: 24px; }
  h1 { font-size: 1.75rem; margin-bottom: 8px; color: var(--accent); }
  .subtitle { color: var(--text-dim); margin-bottom: 24px; font-size: 0.95rem; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
  @media (max-width: 900px) { .grid { grid-template-columns: 1fr; } }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px; margin-bottom: 20px; }
  .card h2 { font-size: 1.05rem; margin-bottom: 16px; color: var(--accent); display: flex; align-items: center; gap: 8px; }
  .bot-section { display: flex; gap: 16px; }
  .bot-card { flex: 1; background: #0f172a; border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; }
  .bot-card.running { border-color: var(--success); }
  .bot-card.paused { border-color: var(--warn); }
  .bot-card.stopped { border-color: var(--error); }
  .bot-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
  .bot-name { font-weight: 700; font-size: 1rem; }
  .status-pill { font-size: 0.75rem; padding: 4px 10px; border-radius: 999px; font-weight: 700; }
  .status-running { background: #064e3b; color: #bbf7d0; }
  .status-paused { background: #451a03; color: #fef3c7; }
  .status-stopped { background: #450a0a; color: #fecaca; }
  .btn-group { display: flex; gap: 8px; margin-top: 14px; flex-wrap: wrap; }
  button { flex: 1; min-width: 78px; padding: 9px 14px; border: none; border-radius: 8px; font-weight: 700; cursor: pointer; color: #fff; }
  button:hover { opacity: 0.9; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  .btn-pause { background: var(--warn); }
  .btn-resume { background: var(--success); }
  .btn-stop { background: var(--error); }
  .btn-all { width: 100%; margin-top: 10px; padding: 12px; }
  .category-group { margin-bottom: 16px; }
  .priority-item { display: flex; align-items: center; gap: 10px; padding: 10px; background: #0f172a; border: 1px solid var(--border); border-radius: 8px; margin-bottom: 8px; cursor: grab; }
  .priority-rank { font-weight: 700; color: var(--accent); min-width: 24px; text-align: center; }
  .priority-name { flex: 1; color: var(--text); }
  .drag-handle { color: var(--text-dim); cursor: grab; user-select: none; }
  .checkbox-row { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; font-size: 0.85rem; }
  .config-actions { display: flex; gap: 10px; margin-top: 16px; }
  .btn-save { background: var(--accent); color: #000; }
  .btn-reset { background: var(--muted); }
  .log-header { display: flex; justify-content: space-between; margin-bottom: 10px; }
  .log-title { font-size: 0.8rem; color: var(--text-dim); text-transform: uppercase; }
  .log-panel { background: #0f172a; border: 1px solid var(--border); border-radius: var(--radius); padding: 16px; max-height: 420px; overflow-y: auto; font-family: monospace; font-size: 0.8rem; }
  .log-entry { padding: 6px 0; border-bottom: 1px solid #1e293b; display: flex; gap: 10px; }
  .log-ts { color: var(--text-dim); min-width: 70px; font-size: 0.75rem; }
  .log-level { font-weight: 700; font-size: 0.7rem; min-width: 48px; }
  .level-info { color: var(--accent); }
  .level-warn { color: var(--warn); }
  .level-error { color: var(--error); }
  .stat-row { display: flex; align-items: center; gap: 12px; padding: 8px 10px; background: #0f172a; border: 1px solid var(--border); border-radius: 6px; margin-bottom: 6px; font-size: 0.85rem; }
  .stat-name { flex: 1; color: var(--text); }
  .stat-cap { color: var(--text-dim); min-width: 60px; text-align: right; }
  .alert { padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; font-size: 0.85rem; display: flex; gap: 10px; align-items: center; }
  .alert-info { background: rgba(56,189,248,0.1); border: 1px solid rgba(56,189,248,0.3); color: var(--accent); }
</style>
</head>
<body>
<h1>WaifuOverlord Bot Control Center</h1>
<p class="subtitle">Configure priorities, control bots, and monitor selections in real time</p>
<div id="alert-area"></div>
<div class="grid">
  <div class="card">
    <h2>🤖 Bot Controls</h2>
    <div class="bot-section">
      <div class="bot-card running" id="pc-card">
        <div class="bot-header"><span class="bot-name">PC Browser Bot</span><span class="status-pill status-running" id="pc-status">Running</span></div>
        <div class="btn-group"><button class="btn-pause" onclick="cmd('pc_bot','pause')">Pause</button><button class="btn-resume" onclick="cmd('pc_bot','resume')" disabled>Resume</button><button class="btn-stop" onclick="cmd('pc_bot','stop')">Stop</button></div>
      </div>
      <div class="bot-card running" id="android-card">
        <div class="bot-header"><span class="bot-name">Android / Mumu Bot</span><span class="status-pill status-running" id="android-status">Running</span></div>
        <div class="btn-group"><button class="btn-pause" onclick="cmd('android_bot','pause')">Pause</button><button class="btn-resume" onclick="cmd('android_bot','resume')" disabled>Resume</button><button class="btn-stop" onclick="cmd('android_bot','stop')">Stop</button></div>
      </div>
    </div>
    <div class="btn-group"><button class="btn-all" onclick="cmd('both','pause')">Pause All</button><button class="btn-all" onclick="cmd('both','resume')" disabled>Resume All</button><button class="btn-all" onclick="cmd('both','stop')">Stop All</button></div>
  </div>
  <div class="card">
    <h2>⚙️ Priority Configuration</h2>
    <p style="font-size:0.8rem;color:var(--text-dim);margin-bottom:14px;">Drag items to reorder priority (top = highest). Bot picks first applicable category.</p>
    <div class="category-group" id="priority-list"></div>
    <div class="checkbox-row"><input type="checkbox" id="evasion-ban" checked onchange="toggleBool('evasion_ban')"><label for="evasion-ban">Evasion Ban</label></div>
    <div class="checkbox-row"><input type="checkbox" id="auto-altar" checked onchange="toggleBool('auto_upgrade_altar')"><label for="auto-altar">Auto Upgrade Altar</label></div>
    <div class="checkbox-row"><input type="checkbox" id="reroll-enabled" checked onchange="toggleBool('reroll_enabled')"><label for="reroll-enabled">Enable Rerolls</label></div>
    <div class="checkbox-row"><input type="number" id="max-reroll" value="2" min="0" max="5" style="width:60px" onchange="updateMaxReroll()"><label for="max-reroll" style="margin-left:6px">Max Rerolls per Screen</label></div>
    <div class="config-actions"><button class="btn-save" onclick="saveConfig()">Save Configuration</button><button class="btn-reset" onclick="resetConfig()">Reset to Defaults</button></div>
  </div>
</div>
<div class="card" style="grid-column: 1 / -1;">
  <div class="log-header"><span class="log-title">📋 Event Log</span><span class="log-count" id="log-count">0 entries</span></div>
  <div class="log-panel" id="log-panel"><div class="empty-state">Waiting for events…</div></div>
</div>
<script>
let state = {};
const CATEGORY_LABELS = {
  'P0_complete_equipment': 'P0 — Complete Equipment',
  'P1_defense_percent': 'P1 — % Defense',
  'P2a_slot_above_hp': 'P2a — +1 Upgrade (Slot above HP)',
  'P2b_hp_percent': 'P2b — % HP',
  'P2c_slot_below_hp': 'P2c — +1 Upgrade (Slot below HP)',
  'P3_unknown_slot_upgrade': 'P3 — +1 Upgrade (Unknown slot)',
  'Fallback_offensive': 'Fallback — Offensive',
  'CRITICAL_DAMAGE_PERCENT': 'Critical Damage %',
  'CRITICAL_RATE_PERCENT': 'Critical Rate %',
  'TRUE_DAMAGE_PERCENT': 'True Damage %',
  'COOLDOWN_PERCENT': 'Cooldown %',
};
function escapeHtml(t){const d=document.createElement('div');d.textContent=t;return d.innerHTML;}
function updateUI(s){state=s;['pc_bot','android_bot'].forEach(bot=>{const status=s[bot]||'running';const pill=document.getElementById(bot+'-status');if(pill){pill.textContent=status.charAt(0).toUpperCase()+status.slice(1);pill.className='status-pill status-'+status;}});}
function updateLogs(entries){const panel=document.getElementById('log-panel');panel.innerHTML=entries.map(e=>`<div class="log-entry"><span class="log-ts">${new Date(e.ts).toLocaleTimeString()}</span><span class="log-level level-${e.level||'info'}">${e.level||'info'}</span><span class="log-message">${escapeHtml(e.message)}</span></div>`).join('');}
async function fetchState(){try{const s=await (await fetch('/api/state')).json();updateUI(s);}catch(e){console.error(e);}}
async function fetchLogs(){try{const e=await (await fetch('/api/logs')).json();updateLogs(e);}catch(e){console.error(e);}}
async function fetchConfig(){try{const c=await (await fetch('/api/config')).json();const list=document.getElementById('priority-list');list.innerHTML='';(c.priority_order||[]).forEach((cat,idx)=>{const div=document.createElement('div');div.className='priority-item';div.draggable=true;div.dataset.cat=cat;div.innerHTML=`<span class="drag-handle">⠿</span><span class="priority-rank">${idx+1}</span><span class="priority-name">${escapeHtml(CATEGORY_LABELS[cat]||cat)}</span>`;list.appendChild(div);});document.getElementById('evasion-ban').checked=!!c.evasion_ban;document.getElementById('auto-altar').checked=!!c.auto_upgrade_altar;document.getElementById('reroll-enabled').checked=!!c.reroll_enabled;document.getElementById('max-reroll').value=c.max_rerolls??2;}catch(e){console.error(e);}}
async function saveConfig(){const items=document.querySelectorAll('#priority-list .priority-item');const priority_order=Array.from(items).map(i=>i.dataset.cat);const payload={priority_order,evasion_ban:document.getElementById('evasion-ban').checked,auto_upgrade_altar:document.getElementById('auto-altar').checked,reroll_enabled:document.getElementById('reroll-enabled').checked,max_rerolls:parseInt(document.getElementById('max-reroll').value,10)||2};try{const r=await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const result=await r.json();alert(result.message||'Saved');fetchConfig();}catch(e){alert('Save failed: '+e.message);}}
async function cmd(bot,action){try{const r=await fetch('/api/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({bot,action})});const result=await r.json();alert(result.message||`${action} sent to ${bot}`);fetchState();}catch(e){alert('Command failed: '+e.message);}}
setInterval(fetchState,2000);setInterval(fetchLogs,2000);setInterval(fetchConfig,3000);fetchState();fetchLogs();fetchConfig();
</script>
</body>
</html>"""


class ControlHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(HTML.encode("utf-8"))
        elif parsed.path == "/api/state":
            self._json(state)
        elif parsed.path == "/api/logs":
            self._json(get_logs())
        elif parsed.path == "/api/config":
            self._json(config_data)
        elif parsed.path == "/api/stats":
            self._json(config_data.get("stat_caps", {}))
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        global state, config_data
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8")

        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            self.send_response(400)
            self.end_headers()
            return

        if parsed.path == "/api/command":
            bot = data.get("bot")
            action = data.get("action")
            if bot == "both":
                targets = ["pc_bot", "android_bot"]
            elif bot in ("pc_bot", "android_bot"):
                targets = [bot]
            else:
                self.send_response(400)
                self.end_headers()
                return

            if action in ("pause", "resume", "stop"):
                for t in targets:
                    state[t] = action
                state["last_command"] = f"{action} -> {bot}"
                state["last_command_time"] = now_iso()
                save_json(STATE_FILE, state)
                add_log("info", f"Command '{action}' sent to {bot}", source="dashboard")
                msg = f"Command '{action}' sent to {bot}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"message": msg, "state": state}).encode("utf-8"))
            else:
                self.send_response(400)
                self.end_headers()

        elif parsed.path == "/api/config":
            # Merge provided fields into config
            for key in ("priority_order", "evasion_ban", "auto_upgrade_altar",
                        "reroll_enabled", "max_rerolls"):
                if key in data:
                    config_data[key] = data[key]
            save_json(CONFIG_FILE, config_data)
            add_log("info", "Priority configuration updated", source="dashboard")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"message": "Config saved", "config": config_data}).encode("utf-8"))

        elif parsed.path == "/api/stats":
            action = data.get("action")
            if action == "read":
                add_log("info", "Stats screen read requested", source="dashboard")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"message": "Stats read — check dashboard for caps", "stats": config_data.get("current_stats", {})}).encode("utf-8"))
            else:
                # Update current stats from stats screen
                for stat_name, stat_val in data.items():
                    if stat_name != "action":
                        config_data.setdefault("current_stats", {})[stat_name] = stat_val
                save_json(CONFIG_FILE, config_data)
                add_log("info", f"Stats updated: {data}", source="dashboard")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"message": "Stats updated"}).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def _json(self, obj):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode("utf-8"))

    def log_message(self, format, *args):
        pass


def main():
    server = HTTPServer(("127.0.0.1", PORT), ControlHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()