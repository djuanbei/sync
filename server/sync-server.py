#!/usr/bin/env python3
"""sync-server: HTTP backend daemon for settings synchronization.

Agents connect to this server to register, pull files, and receive
real-time change notifications via long-polling.

REST API:
  GET  /api/v1/ping          Health check
  POST /api/v1/register      Agent registration
  POST /api/v1/heartbeat     Agent keep-alive
  GET  /api/v1/manifest      Latest file manifest with SHA-256 hashes
  GET  /api/v1/pull/<path>   Download a file
  GET  /api/v1/watch         Long-poll: blocks until files change
  GET  /api/v1/agents        List connected agents
"""
import os, sys, json, time, hashlib, threading, signal, yaml
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, unquote

CONFIG_PATH = "/etc/sync-ctl/config.yaml"
PID_FILE = "/var/run/sync-server.pid"
RUNNING = True
CHANGE_EVENT = threading.Event()
AGENTS = {}
AGENTS_LOCK = threading.Lock()


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def load_registry(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"agents": {}}


def save_registry(path, reg):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(reg, f, indent=2)


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(config):
    paths = []
    for p in config.get("sync_paths", []):
        lp = p["local_path"]
        if not os.path.exists(lp):
            continue
        if os.path.isfile(lp):
            paths.append({
                "path": p["remote_path"],
                "hash": file_sha256(lp),
                "mtime": os.path.getmtime(lp),
                "mode": "file",
            })
        else:
            for root, dirs, files in os.walk(lp):
                for fname in files:
                    fpath = os.path.join(root, fname)
                    rel = os.path.relpath(fpath, os.path.dirname(lp))
                    paths.append({
                        "path": f"{p['remote_path']}/{rel}",
                        "hash": file_sha256(fpath),
                        "mtime": os.path.getmtime(fpath),
                        "mode": "file",
                    })
    return {"version": int(time.time()), "files": paths}


class SyncHandler(BaseHTTPRequestHandler):
    config = None

    def _json(self, data, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def _file_response(self, path):
        if not os.path.exists(path):
            self._json({"error": "not found"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(os.path.getsize(path)))
        self.end_headers()
        with open(path, "rb") as f:
            self.wfile.write(f.read())

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/v1/ping":
            self._json({"status": "ok"})

        elif path == "/api/v1/manifest":
            self._json(build_manifest(self.config))

        elif path.startswith("/api/v1/pull/"):
            rel_path = unquote(path[len("/api/v1/pull/"):])
            for p in self.config.get("sync_paths", []):
                local = p["local_path"]
                remote_base = p["remote_path"].rstrip("/")
                if rel_path.startswith(remote_base):
                    suffix = rel_path[len(remote_base):].lstrip("/")
                    full_path = os.path.join(local, suffix) if suffix else local
                    if os.path.exists(full_path):
                        self._file_response(full_path)
                        return
            self._json({"error": "file not found"}, 404)

        elif path == "/api/v1/watch":
            CHANGE_EVENT.clear()
            CHANGE_EVENT.wait(timeout=60)
            self._json(build_manifest(self.config))

        elif path == "/api/v1/agents":
            with AGENTS_LOCK:
                agents = [
                    {"id": aid, "last_seen": info["last_seen"], "addr": info["addr"]}
                    for aid, info in AGENTS.items()
                ]
            self._json({"agents": agents})

        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        content_len = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_len)) if content_len else {}

        if parsed.path == "/api/v1/register":
            agent_id = body.get("agent_id")
            if not agent_id:
                self._json({"error": "agent_id required"}, 400)
                return
            with AGENTS_LOCK:
                AGENTS[agent_id] = {
                    "last_seen": time.time(),
                    "addr": self.client_address[0],
                }
            reg = load_registry(self.config.get("registry_file"))
            reg.setdefault("agents", {})
            reg["agents"][agent_id] = {
                "status": "online",
                "last_sync": time.time(),
                "addr": self.client_address[0],
            }
            save_registry(self.config.get("registry_file"), reg)
            self._json({
                "status": "registered",
                "manifest": build_manifest(self.config),
            })

        elif parsed.path == "/api/v1/heartbeat":
            agent_id = body.get("agent_id")
            if agent_id and agent_id in AGENTS:
                with AGENTS_LOCK:
                    AGENTS[agent_id]["last_seen"] = time.time()
            self._json({"status": "ok"})

        elif parsed.path == "/api/v1/notify":
            CHANGE_EVENT.set()
            self._json({"status": "notified"})

        else:
            self._json({"error": "not found"}, 404)

    def log_message(self, format, *args):
        pass


def file_watcher(config):
    mtimes = {}
    while RUNNING:
        changed = False
        for p in config.get("sync_paths", []):
            path = p["local_path"]
            if not os.path.exists(path):
                continue
            if os.path.isfile(path):
                current = os.path.getmtime(path)
            else:
                try:
                    entries = [os.path.join(path, f) for f in os.listdir(path)]
                    mt = [os.path.getmtime(e) for e in entries if os.path.isfile(e)]
                    current = max(mt) if mt else 0
                except OSError:
                    current = 0
            if path not in mtimes:
                mtimes[path] = current
            elif current > mtimes[path]:
                mtimes[path] = current
                changed = True
        if changed:
            CHANGE_EVENT.set()
        time.sleep(2)


def agent_cleaner(config):
    while RUNNING:
        time.sleep(60)
        now = time.time()
        with AGENTS_LOCK:
            stale = [
                aid for aid, info in AGENTS.items()
                if now - info["last_seen"] > 120
            ]
            for aid in stale:
                del AGENTS[aid]
        if stale:
            reg = load_registry(config.get("registry_file"))
            for aid in stale:
                if aid in reg.get("agents", {}):
                    reg["agents"][aid]["status"] = "offline"
            save_registry(config.get("registry_file"), reg)


def set_global_stop(sig, frame):
    global RUNNING
    RUNNING = False


def run_server():
    config = load_config()
    SyncHandler.config = config
    port = config.get("server", {}).get("port", 8443)
    signal.signal(signal.SIGINT, set_global_stop)
    signal.signal(signal.SIGTERM, set_global_stop)

    watcher = threading.Thread(target=file_watcher, args=(config,), daemon=True)
    cleaner = threading.Thread(target=agent_cleaner, args=(config,), daemon=True)
    watcher.start()
    cleaner.start()

    pid_file = config.get("server", {}).get("pid_file", PID_FILE)
    with open(pid_file, "w") as f:
        f.write(str(os.getpid()))

    server = HTTPServer(("0.0.0.0", port), SyncHandler)
    server.timeout = 1
    print(f"sync-server started on port {port}")
    try:
        while RUNNING:
            server.handle_request()
    finally:
        if os.path.exists(pid_file):
            os.remove(pid_file)


if __name__ == "__main__":
    run_server()
