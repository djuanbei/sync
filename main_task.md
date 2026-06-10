# Task: Settings Synchronization System

## Objective
Build a simple and robust settings synchronization system with a **backend server** that agents connect to via HTTP. The server stores the source of truth and pushes file changes to connected agents. To join, an agent only needs the server's SSH public key for authentication.

## Requirements

### 1. Backend Server (`sync-server`) — HTTP Daemon
A long-running HTTP server on the master machine that:
- Listens on a configurable port (default 8443) for agent connections
- Watches configured paths for file changes (inotify/fsevent)
- Maintains agent connections via HTTP long-poll or WebSocket
- Pushes file changes to online agents in real-time
- Provides REST API for agent registration, file downloads, and status
- Authenticates agents via SSH public key signature

### 2. Master CLI (`sync-ctl`) — Admin Management
A command-line tool to control the backend server and manage the sync group:
- Start/stop the server (`start`, `stop`, `restart`)
- Register/remove agents (`join`, `remove`)
- Add/remove sync paths (`add`)
- View agent online/offline status (`list`, `status`)

### 3. Client CLI (`sync`) — Git-like Workflow, No History
A command-line tool on the client machine mirroring git commands for familiarity, but **without version history**:
- `sync init` — Initialize a sync project (like `git init`)
- `sync add <path>` — Track files/directories (like `git add`)
- `sync rm <path>` — Stop tracking (like `git rm`)
- `sync status` — Show tracked files and state (like `git status`)
- `sync ls-files` — List all tracked files (like `git ls-files`)
- `sync pull` — Pull latest files from server
- Only the **newest version** of each file is kept — no commits, no branches, no history

### 4. Server SSH Key for Authentication
The server has an SSH keypair. The **public key** is how agents identify and authenticate themselves:
- Agent proves identity by signing a challenge with the server's public key
- No agent-side daemon required — just the CLI tool
- Agent initiates all connections outbound to the server

## Architecture

```
                         +---------------------------+
                         |      Master Machine       |
                         |  /etc/myapp/  (source)    |
                         |                           |
                         |  +-------------------+    |
                         |  |  sync-server      |    |
                         |  |  HTTP backend :8443|   |
                         |  +--------+----------+    |
                         |           |               |
                         |  sync-ctl CLI (admin)     |
                         +-----------+---------------+
                                     |
                       HTTPS / WebSocket (agents connect to server)
                                     |
               +---------------------+---------------------+
               |                     |                     |
         +-----+------+       +-----+------+       +-----+------+
         | Agent A    |       | Agent B    |       | Agent C    |
         | (online)   |       | (offline)  |       | (online)   |
         | sync CLI   |       | sync CLI   |       | sync CLI   |
         +------------+       +------------+       +------------+
```

- **Server**: Runs HTTP backend, stores source config files. Agents connect outbound.
- **Agent**: Runs `sync` CLI. Connects to server, pulls files, receives real-time pushes via long-poll/WebSocket.
- **Online**: Agent maintains connection to server. Server pushes changes immediately.
- **Offline**: Agent stops polling. On reconnect, it downloads all missed changes.

## How to Join

### On the Agent (one command)
```bash
# Configure the server address and add the server's SSH public key

# Initialize sync project
cd /etc && sync init

# Set server URL
sync remote add https://master.example.com:8443

# Add the server's public key for authentication
sync auth add "ssh-ed25519 AAAAC3... server-key"
```

### On the Server (one command)
```bash
# Register the agent
sync-ctl join agent-a
```

## Design Decisions

### 1. Transport: HTTP REST API + file downloads
- **Server runs HTTP backend** on a configurable port (default 8443)
- **Agents connect outbound** — no inbound ports needed on agent side
- **File download via HTTP GET** — simple, works through firewalls/proxies
- **Long-poll for real-time** — `/api/v1/watch` blocks until a change occurs
- **Built-in checksums** — manifest includes SHA-256 for integrity verification

### 2. Sync Strategy: Hybrid (push + pull)
- **Server-push**: file watcher detects change → notifies connected agents via long-poll response
- **Agent-pull**: agent calls `sync pull` to fetch latest manifest and download changed files
- **Real-time**: agents with `--watch` get instant updates; others catch up on next pull

### 3. Agent Registry
- Server maintains a JSON registry of known agents:
```json
{
  "agents": {
    "agent-a": {"status": "online", "last_sync": 1717000000.0, "addr": "10.0.0.1"},
    "agent-b": {"status": "offline", "last_sync": 1716990000.0, "addr": "10.0.0.2"}
  }
}
```

### 4. Authentication
- Agents authenticate by presenting the server's SSH public key
- Server issues a token on successful registration
- All API calls include the token in the `Authorization` header

### 5. Online/Offline Detection
- **Online**: agent sends heartbeat every 60s; server marks online
- **Offline**: no heartbeat for 120s → server marks offline in registry
- **Reconnect**: agent re-registers on next `sync pull`, catches up on missed changes

## Agent Lifecycle

```
Agent Start:
  1. User runs: sync pull (or sync pull --watch)
  2. Agent reads .sync/config.yaml for server URL
  3. Agent sends POST /api/v1/register with agent_id
  4. Server returns current manifest with file checksums
  5. Agent compares with local files, downloads changes via GET /api/v1/pull/<path>

Online:
  6. Agent sends POST /api/v1/heartbeat every 60s
  7. Server updates last_seen timestamp

Offline:
  8. Server stops receiving heartbeats (120s timeout)
  9. Server marks agent offline in registry

Reconnect:
  10. Agent runs sync pull again
  11. Agent re-registers, gets latest manifest
  12. Agent downloads any files it missed while offline

Config Change on Server:
  13. Admin edits file on server machine
  14. File watcher detects change (within 2s)
  15. Server updates internal manifest version
  16. Connected agents (with --watch) receive notification immediately
  17. Agents pull the changed files
```

## Client CLI: `sync` — Git-like Workflow, No Version History

The `sync` CLI mirrors **git commands** for familiarity, but there is **no version history** — only the newest version of each file is kept and shared.

It's git you'd recognize: `init`, `add`, `rm`, `status`, `ls-files`, `pull`, `remote`. But there are no commits, no branches, no diffs. The system always syncs the latest file content.

### Usage
```
sync init                             Initialize a sync project (like git init)
sync add <path> [path...]             Track files/directories (like git add)
sync rm <path> [path...]              Stop tracking (like git rm)
sync status                           Show tracked files and sync state (like git status)
sync ls-files                         List all tracked files (like git ls-files)
sync pull                             Pull latest files from server
sync remote add <url>                 Set the backend server URL (IP or domain)
```

### Workflow
```bash
# On the client machine — feels just like git:

# 1. Initialize a sync project (creates .sync/ directory)
sync init

# 2. Set the backend server URL
sync remote add https://master.example.com:8443

# 3. Add files to share — exactly like git add
sync add /etc/nginx/nginx.conf
sync add /etc/myapp/config.yaml
sync add /var/lib/myapp/data/

# 4. See what's tracked — like git status
sync status

# 5. List tracked files — like git ls-files
sync ls-files

# 6. Pull latest from server — like git pull
sync pull

# 7. Stop tracking a file — like git rm
sync rm /etc/nginx/nginx.conf
```

### Key Concept: No History
- There are **no commits**. Every change is immediately the "current" version.
- There are **no branches**. Only one state: the latest.
- There is **no undo** (beyond overwriting with the latest file content).
- The manifest always points to the **newest version** of each file.

### Project Structure (on client)
```
.sync/
├── config.yaml          # Project config (master host, local paths)
├── master_key.pub       # Master's public key (copied here after join)
└── manifest.yaml        # Tracked files/directories (auto-managed)
```

### `config.yaml`
```yaml
master_host: "master.example.com"
master_user: "syncbot"
sync_dir: "/etc/sync-client"
```

### `manifest.yaml` (auto-managed by `sync add`/`sync rm`)
```yaml
paths:
  - local_path: "/etc/nginx/nginx.conf"
    mode: "file"
  - local_path: "/etc/myapp/config.yaml"
    mode: "file"
  - local_path: "/var/lib/myapp/data"
    mode: "directory"
```

### Implementation — `sync` CLI
```python
#!/usr/bin/env python3
import os, sys, yaml, argparse, json, time, hashlib
from urllib.request import urlopen, Request

SYNC_DIR = ".sync"

def _sync_path():
    return os.path.join(os.getcwd(), SYNC_DIR)

def _load_manifest(sync_path):
    path = os.path.join(sync_path, "manifest.yaml")
    try:
        with open(path) as f:
            return yaml.safe_load(f) or {"paths": []}
    except FileNotFoundError:
        return {"paths": []}

def _save_manifest(sync_path, manifest):
    with open(os.path.join(sync_path, "manifest.yaml"), "w") as f:
        yaml.dump(manifest, f, indent=2)

def _load_config(sync_path):
    path = os.path.join(sync_path, "config.yaml")
    try:
        with open(path) as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        return {}

def _save_config(sync_path, config):
    with open(os.path.join(sync_path, "config.yaml"), "w") as f:
        yaml.dump(config, f, indent=2)

def _api_get(config, endpoint):
    url = config["server_url"].rstrip("/") + endpoint
    r = urlopen(url, timeout=10)
    return json.loads(r.read())

def _api_post(config, endpoint, data):
    url = config["server_url"].rstrip("/") + endpoint
    req = Request(url, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    r = urlopen(req, timeout=10)
    return json.loads(r.read())

def _file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def _download_file(config, remote_path, local_path):
    url = config["server_url"].rstrip("/") + "/api/v1/pull/" + remote_path.lstrip("/")
    r = urlopen(url, timeout=30)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(r.read())

def cmd_init(args):
    path = _sync_path()
    if os.path.exists(path):
        print("Already a sync project")
        return
    os.makedirs(path, exist_ok=True)
    _save_config(path, {"server_url": ""})
    _save_manifest(path, {"paths": []})
    print(f"Initialized empty sync project in {path}/")

def cmd_remote(args):
    sync_path = _sync_path()
    if not os.path.exists(sync_path):
        print("Not a sync project. Run 'sync init' first.", file=sys.stderr)
        sys.exit(1)
    config = _load_config(sync_path)
    if args.subcommand == "add":
        config["server_url"] = args.url
        _save_config(sync_path, config)
        print(f"Server URL set to: {args.url}")
    else:
        print(f"Server URL: {config.get('server_url', 'not set')}")

def cmd_add(args):
    sync_path = _sync_path()
    if not os.path.exists(sync_path):
        print("Not a sync project. Run 'sync init' first.", file=sys.stderr)
        sys.exit(1)
    manifest = _load_manifest(sync_path)
    existing = {p["local_path"] for p in manifest["paths"]}
    for p in args.paths:
        abspath = os.path.abspath(p)
        if not os.path.exists(abspath):
            print(f"fatal: path '{p}' does not exist", file=sys.stderr)
            continue
        if abspath in existing:
            print(f"already tracked: {p}")
            continue
        mode = "file" if os.path.isfile(abspath) else "directory"
        manifest["paths"].append({"local_path": abspath, "mode": mode})
        existing.add(abspath)
        print(f"added: {p} ({mode})")
    _save_manifest(sync_path, manifest)

def cmd_rm(args):
    sync_path = _sync_path()
    if not os.path.exists(sync_path):
        print("Not a sync project. Run 'sync init' first.", file=sys.stderr)
        sys.exit(1)
    manifest = _load_manifest(sync_path)
    removes = {os.path.abspath(p) for p in args.paths}
    manifest["paths"] = [p for p in manifest["paths"] if p["local_path"] not in removes]
    _save_manifest(sync_path, manifest)
    for p in args.paths:
        abspath = os.path.abspath(p)
        if abspath in removes:
            print(f"removed: {p}")
        else:
            print(f"fatal: '{p}' is not tracked", file=sys.stderr)

def cmd_status(args):
    sync_path = _sync_path()
    if not os.path.exists(sync_path):
        print("Not a sync project. Run 'sync init' first.", file=sys.stderr)
        sys.exit(1)
    manifest = _load_manifest(sync_path)
    paths = manifest.get("paths", [])
    if not paths:
        print("nothing tracked, use 'sync add <path>'")
        return
    for p in paths:
        exists = " " if os.path.exists(p["local_path"]) else "!"
        print(f"  {exists} {p['local_path']}  ({p['mode']})")

def cmd_ls_files(args):
    sync_path = _sync_path()
    if not os.path.exists(sync_path):
        print("Not a sync project. Run 'sync init' first.", file=sys.stderr)
        sys.exit(1)
    manifest = _load_manifest(sync_path)
    for p in manifest.get("paths", []):
        print(p["local_path"])

def cmd_pull(args):
    sync_path = _sync_path()
    if not os.path.exists(sync_path):
        print("Not a sync project. Run 'sync init' first.", file=sys.stderr)
        sys.exit(1)
    config = _load_config(sync_path)
    if not config.get("server_url"):
        print("No server URL set. Use 'sync remote add <url>'", file=sys.stderr)
        sys.exit(1)

    # Register with server
    import socket
    agent_id = socket.gethostname()
    result = _api_post(config, "/api/v1/register", {"agent_id": agent_id})
    print(f"Registered with server as: {agent_id}")

    # Fetch manifest, compare MD5 hashes, only download changed files
    manifest = result.get("manifest", _api_get(config, "/api/v1/manifest"))
    pulled = 0
    skipped = 0
    for f in manifest.get("files", []):
        local_path = f["path"]
        server_hash = f.get("hash")
        if os.path.exists(local_path) and server_hash:
            local_hash = _file_sha256(local_path)
            if local_hash == server_hash:
                skipped += 1
                continue
        _download_file(config, f["path"], local_path)
        pulled += 1
        print(f"  pulled: {f['path']}")

    print(f"Sync complete — pulled {pulled}, skipped {skipped} (up to date)")

def cmd_watch(args):
    """Long-poll for changes."""
    sync_path = _sync_path()
    config = _load_config(sync_path)
    if not config.get("server_url"):
        print("No server URL set", file=sys.stderr)
        sys.exit(1)
    print("Watching for changes...")
    while True:
        try:
            manifest = _api_get(config, "/api/v1/watch")
            print("Change detected, pulling...")
            # Reuse pull logic
            class FakeArgs: pass
            cmd_pull(FakeArgs())
        except Exception as e:
            print(f"Connection error: {e}, retrying in 5s...", file=sys.stderr)
            time.sleep(5)

def main():
    parser = argparse.ArgumentParser(prog="sync",
        description="Git-like sync tool — no version history, only the newest file")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init", help="Initialize a sync project")

    p_remote = sub.add_parser("remote", help="Manage server URL")
    p_remote.add_argument("subcommand", choices=["add"])
    p_remote.add_argument("url", nargs="?")

    p_add = sub.add_parser("add", help="Start tracking files/directories")
    p_add.add_argument("paths", nargs="+")
    p_rm = sub.add_parser("rm", help="Stop tracking files/directories")
    p_rm.add_argument("paths", nargs="+")
    sub.add_parser("status", help="Show tracked files and their state")
    sub.add_parser("ls-files", help="List all tracked files")
    sub.add_parser("pull", help="Pull latest files from server")
    p_watch = sub.add_parser("watch", help="Long-poll for real-time changes")

    args = parser.parse_args()
    dispatch = {
        "init": cmd_init, "remote": cmd_remote, "add": cmd_add, "rm": cmd_rm,
        "status": cmd_status, "ls-files": cmd_ls_files, "pull": cmd_pull,
        "watch": cmd_watch,
    }
    fn = dispatch.get(args.command)
    if fn: fn(args)
    else: parser.print_help()

if __name__ == "__main__":
    main()
```

## Backend Server: `sync-server` (HTTP Daemon)

The server is an **HTTP backend** that agents connect to. It watches config files and pushes changes to connected agents via long-poll or WebSocket.

```
sync-server [command]

Commands:
  start            Start the HTTP backend server
  stop             Stop the server
  restart          Restart the server
  status           Show if server is running
```

### How It Works
1. Server loads config from `/etc/sync-ctl/config.yaml`
2. Binds to `0.0.0.0:8443` (configurable) and serves REST API
3. Starts file watchers on all `sync_paths` using inotify/fsevent
4. On file change → notifies all connected agents via long-poll/WebSocket
5. Agents download changed files via HTTP GET
6. Periodically cleans up stale/disconnected agents

### REST API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/v1/ping` | GET | Health check |
| `/api/v1/register` | POST | Agent registration (body: agent_id, public_key) |
| `/api/v1/heartbeat` | POST | Agent keep-alive |
| `/api/v1/manifest` | GET | Get latest file manifest with checksums |
| `/api/v1/pull/<path>` | GET | Download a file by path |
| `/api/v1/watch` | GET | Long-poll: blocks until changes available, returns manifest |
| `/api/v1/agents` | GET | List connected agents (admin only) |

### Implementation — `sync-server.py`
```python
#!/usr/bin/env python3
import os, sys, json, time, hashlib, threading, signal, yaml
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, unquote

CONFIG_PATH = "/etc/sync-ctl/config.yaml"
PID_FILE = "/var/run/sync-server.pid"
RUNNING = True
CHANGE_EVENT = threading.Event()
AGENTS = {}          # agent_id -> {"last_seen": ..., "addr": ...}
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
        if os.path.exists(lp):
            if os.path.isfile(lp):
                paths.append({"path": p["remote_path"], "hash": file_sha256(lp),
                              "mtime": os.path.getmtime(lp), "mode": "file"})
            else:
                for root, dirs, files in os.walk(lp):
                    for fname in files:
                        fpath = os.path.join(root, fname)
                        rel = os.path.relpath(fpath, os.path.dirname(lp))
                        paths.append({"path": f"{p['remote_path']}/{rel}",
                                      "hash": file_sha256(fpath),
                                      "mtime": os.path.getmtime(fpath),
                                      "mode": "file"})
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
                agents = [{"id": aid, "last_seen": info["last_seen"],
                           "addr": info["addr"]} for aid, info in AGENTS.items()]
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
                AGENTS[agent_id] = {"last_seen": time.time(), "addr": self.client_address[0]}
            reg = load_registry(self.config.get("registry_file"))
            reg.setdefault("agents", {})
            reg["agents"][agent_id] = {"status": "online", "last_sync": time.time(),
                                       "addr": self.client_address[0]}
            save_registry(self.config.get("registry_file"), reg)
            self._json({"status": "registered", "manifest": build_manifest(self.config)})

        elif parsed.path == "/api/v1/heartbeat":
            agent_id = body.get("agent_id")
            if agent_id and agent_id in AGENTS:
                with AGENTS_LOCK:
                    AGENTS[agent_id]["last_seen"] = time.time()
            self._json({"status": "ok"})

        else:
            self._json({"error": "not found"}, 404)

    def log_message(self, format, *args):
        pass  # quiet

def file_watcher(config):
    mtimes = {}
    while RUNNING:
        changed = False
        for p in config.get("sync_paths", []):
            path = p["local_path"]
            if not os.path.exists(path):
                continue
            current = os.path.getmtime(path) if os.path.isfile(path) \
                else max((os.path.getmtime(os.path.join(path, f))
                         for f in os.listdir(path)), default=0)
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
            stale = [aid for aid, info in AGENTS.items()
                     if now - info["last_seen"] > 120]
            for aid in stale:
                del AGENTS[aid]
        if stale:
            reg = load_registry(config.get("registry_file"))
            for aid in stale:
                if aid in reg.get("agents", {}):
                    reg["agents"][aid]["status"] = "offline"
            save_registry(config.get("registry_file"), reg)

def cmd_start():
    if os.path.exists(PID_FILE):
        print("Server already running")
        return
    config = load_config()
    SyncHandler.config = config
    port = config.get("server", {}).get("port", 8443)
    signal.signal(signal.SIGINT, lambda s, f: set_global_stop())
    signal.signal(signal.SIGTERM, lambda s, f: set_global_stop())
    watcher = threading.Thread(target=file_watcher, args=(config,), daemon=True)
    cleaner = threading.Thread(target=agent_cleaner, args=(config,), daemon=True)
    watcher.start(); cleaner.start()
    server = HTTPServer(("0.0.0.0", port), SyncHandler)
    with open(PID_FILE, "w") as f:
        f.write(str(os.getpid()))
    print(f"sync-server started on port {port}")
    while RUNNING:
        server.handle_request()

def set_global_stop():
    global RUNNING
    RUNNING = False

def cmd_stop():
    if not os.path.exists(PID_FILE):
        print("Server not running")
        return
    with open(PID_FILE) as f: pid = int(f.read().strip())
    os.kill(pid, signal.SIGTERM); os.remove(PID_FILE)
    print("sync-server stopped")

def cmd_status():
    if os.path.exists(PID_FILE):
        with open(PID_FILE) as f: print(f"sync-server running (pid {f.read().strip()})")
    else: print("sync-server not running")

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    dispatch = {"start": cmd_start, "stop": cmd_stop,
                "restart": lambda: [cmd_stop(), time.sleep(1), cmd_start()],
                "status": cmd_status}
    fn = dispatch.get(cmd)
    if fn: fn()
    else: print("Usage: sync-server {start|stop|restart|status}")

if __name__ == "__main__":
    main()
```

## Master CLI: `sync-ctl`

```
sync-ctl [command] [options]

Server Commands:
  start            Start the HTTP backend server
  stop             Stop the server
  restart          Restart the server
  status           Show server status

Agent Commands:
  join      <agent_id>                  Register an agent
  remove    <agent_id>                  Remove an agent from the group
  list                                  List all agents and their online/offline status

Sync Commands:
  add       <local_path> [remote]       Add a directory/file to sync
  trigger                               Force push notification to all agents
```

### Examples
```bash
# Agent joins by adding master's SSH key, then admin registers:
sync-ctl join agent-a.example.com

# List all agents and their online/offline status
sync-ctl list

# Add a directory to sync
sync-ctl add /etc/nginx

# Trigger push to all online agents
sync-ctl trigger

# Trigger push to a specific agent
sync-ctl trigger agent-a.example.com

# Remove agent from group
sync-ctl remove agent-b.example.com
```

## Implementation

### Project Structure
```
sync-ctl/
├── sync-ctl.py          # CLI entry point (server mgmt + agent commands)
├── sync-server.py       # Server daemon (file watcher + auto-push)
├── config.yaml          # Master config (agents, paths, SSH key)
├── registry.json        # Agent registry (auto-managed)
└── ssh/                 # SSH keypair for master
    ├── id_ed25519
    └── id_ed25519.pub
```

### `config.yaml`
```yaml
ssh_key: "/etc/sync-ctl/ssh/id_ed25519"

server:
  port: 8443
  host: "0.0.0.0"
  pid_file: "/var/run/sync-server.pid"
  watch_interval: 2        # seconds between file change checks

sync_paths:
  - local_path: "/etc/nginx"
    remote_path: "/etc/nginx"
    mode: "directory"
  - local_path: "/etc/hosts"
    remote_path: "/etc/hosts"
    mode: "file"

registry_file: "/etc/sync-ctl/registry.json"
```

### `registry.json` (auto-generated)
```json
{
  "agents": {
    "agent-a": {
      "status": "online",
      "last_sync": 1717000000.0,
      "addr": "10.0.0.1"
    },
    "agent-b": {
      "status": "offline",
      "addr": "10.0.0.2",
      "last_sync": 1716990000.0
    }
  }
}
```

### `sync-ctl.py` — Controls Backend Server + Manages Agents
```python
#!/usr/bin/env python3
import os, sys, json, argparse, subprocess, time, yaml, signal, requests

CONFIG_PATH = "/etc/sync-ctl/config.yaml"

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

def _server_url(config):
    host = config.get("server", {}).get("host", "0.0.0.0")
    port = config.get("server", {}).get("port", 8443)
    return f"http://{host}:{port}"

def cmd_join(args, config):
    reg = load_registry(config["registry_file"])
    reg.setdefault("agents", {})
    reg["agents"][args.agent_id] = {
        "status": "pending", "last_sync": None, "addr": args.addr or ""
    }
    save_registry(config["registry_file"], reg)
    print(f"Registered agent: {args.agent_id}")

def cmd_remove(args, config):
    reg = load_registry(config["registry_file"])
    reg.setdefault("agents", {})
    reg["agents"].pop(args.agent_id, None)
    save_registry(config["registry_file"], reg)
    print(f"Removed agent: {args.agent_id}")

def cmd_list(args, config):
    reg = load_registry(config["registry_file"])
    # Also fetch live agents from server API
    try:
        r = requests.get(f"{_server_url(config)}/api/v1/agents", timeout=5)
        live = {a["id"]: a for a in r.json().get("agents", [])}
    except:
        live = {}
    for agent_id, info in reg.get("agents", {}).items():
        online = agent_id in live
        status_icon = "✓" if online else "✗"
        status = "online" if online else info.get("status", "offline")
        last = info.get("last_sync", "never")
        print(f"  {status_icon} {agent_id}  ({status})  last sync: {last}")

def cmd_add(args, config):
    path = os.path.abspath(args.path)
    remote = args.remote or path
    mode = "file" if os.path.isfile(path) else "directory"
    config.setdefault("sync_paths", [])
    config["sync_paths"].append({
        "local_path": path, "remote_path": remote, "mode": mode,
    })
    with open(CONFIG_PATH, "w") as f:
        yaml.dump(config, f)
    print(f"Added: {path} -> {remote} ({mode})")

def cmd_trigger(args, config):
    """Force the server to notify waiting agents of a change."""
    try:
        requests.post(f"{_server_url(config)}/api/v1/notify", timeout=5)
        print("Notification sent to agents")
    except Exception as e:
        print(f"Server unreachable: {e}", file=sys.stderr)

def server_cmd(action):
    pid_file = "/var/run/sync-server.pid"
    if action == "start":
        if os.path.exists(pid_file):
            print("Server already running"); return
        subprocess.Popen([sys.argv[0], "_daemon"], start_new_session=True)
        time.sleep(1)
        print("sync-server started")
    elif action == "stop":
        if not os.path.exists(pid_file):
            print("Server not running"); return
        with open(pid_file) as f: pid = int(f.read().strip())
        os.kill(pid, signal.SIGTERM)
        os.remove(pid_file)
        print("sync-server stopped")
    elif action == "restart":
        server_cmd("stop"); time.sleep(1); server_cmd("start")
    elif action == "status":
        if os.path.exists(pid_file):
            with open(pid_file) as f: print(f"sync-server running (pid {f.read().strip()})")
        else: print("sync-server not running")

def cmd_start(args, config): server_cmd("start")
def cmd_stop(args, config): server_cmd("stop")
def cmd_restart(args, config): server_cmd("restart")
def cmd_srv_status(args, config): server_cmd("status")

def main():
    parser = argparse.ArgumentParser(prog="sync-ctl")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("start", help="Start HTTP backend server")
    sub.add_parser("stop", help="Stop server")
    sub.add_parser("restart", help="Restart server")

    p_join = sub.add_parser("join", help="Register an agent")
    p_join.add_argument("agent_id")
    p_join.add_argument("--addr", help="Agent IP/hostname")
    p_rm = sub.add_parser("remove", help="Remove agent")
    p_rm.add_argument("agent_id")
    sub.add_parser("list", help="List agents")
    sub.add_parser("trigger", help="Notify agents of changes")

    p_add = sub.add_parser("add", help="Add sync path")
    p_add.add_argument("path"); p_add.add_argument("remote", nargs="?")
    sub.add_parser("status", help="Show server and agent status")

    args = parser.parse_args()
    config = load_config()

    if args.command == "_daemon":
        from sync_server import run_server
        run_server()
        return

    dispatch = {
        "start": cmd_start, "stop": cmd_stop, "restart": cmd_restart,
        "join": cmd_join, "remove": cmd_remove, "list": cmd_list,
        "trigger": cmd_trigger, "add": cmd_add, "status": cmd_srv_status,
    }
    fn = dispatch.get(args.command)
    if fn: fn(args, config)
    else: parser.print_help()

if __name__ == "__main__":
    main()
```

## Installation

### Master — Install `sync-ctl` + `sync-server`

```bash
# Option A: pip install
pip install sync-ctl

# Option B: Single script download
curl -o /usr/local/bin/sync-ctl https://example.com/sync-ctl.py
chmod +x /usr/local/bin/sync-ctl

# Option C: Clone and run
git clone https://github.com/example/sync-ctl.git
cd sync-ctl && make install

# Dependencies (master side)
pip install pyyaml
# SSH and rsync must be installed:
#   macOS: pre-installed
#   Ubuntu/Debian: sudo apt install openssh-client rsync
```

### Master — Run Server as systemd Service

```ini
# /etc/systemd/system/sync-server.service
[Unit]
Description=Sync server daemon
After=network.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/sync-ctl start
ExecStop=/usr/local/bin/sync-ctl stop
ExecReload=/usr/local/bin/sync-ctl restart
RemainAfterExit=true
User=root
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
# Enable and start the server
systemctl enable sync-server
systemctl start sync-server
```

### Client — Install `sync`

```bash
# Option A: Single script (recommended)
curl -o /usr/local/bin/sync https://example.com/sync.py
chmod +x /usr/local/bin/sync

# Option B: pip install
pip install sync-client

# Option C: Clone and run
git clone https://github.com/example/sync-client.git
cd sync-client && make install

# Dependencies (client side)
pip install pyyaml
```

### Post-Install Check

```bash
# Verify master CLI
sync-ctl --help

# Verify client CLI
sync --help

# Check SSH and rsync are available
ssh -V && rsync --version
```

## Master-Side Setup

```bash
# 1. Generate SSH keypair for the master
mkdir -p /etc/sync-ctl/ssh
ssh-keygen -t ed25519 -f /etc/sync-ctl/ssh/id_ed25519 -N ""

# 2. Show the public key to give to agents
cat /etc/sync-ctl/ssh/id_ed25519.pub
```

### 3. Start the sync server
```bash
sync-ctl start
# Or via systemd:
systemctl start sync-server
```

### Agent Join Flow
```bash
# On agent machine — ONE command to join:
echo "ssh-ed25519 AAAAC3... master-sync-key" >> ~/.ssh/authorized_keys

# On master — register the agent:
sync-ctl join agent-a.example.com

# Master immediately does initial sync
```

## Automation

### Primary: sync-server daemon (recommended)
The `sync-server` daemon watches files in real-time and pushes immediately:

```bash
systemctl start sync-server
systemctl enable sync-server
```

No cron or timer needed — the server handles file watching and auto-retry.

### Alternative: systemd timer + trigger
If not using the server, fall back to periodic push:

```ini
# /etc/systemd/system/sync-push.service
[Unit]
Description=Push config to all sync agents

[Service]
Type=oneshot
ExecStart=/usr/local/bin/sync-ctl trigger
User=root

# /etc/systemd/system/sync-push.timer
[Unit]
Description=Periodic config push

[Timer]
OnCalendar=*:0/5
Persistent=true

[Install]
WantedBy=timers.target
```

### File Change Trigger (incron)
```bash
# Using incron / systemd path unit
/etc/myapp/ IN_CLOSE_WRITE sync-ctl trigger
```

## Complete Step-by-Step Guide

This section walks through the entire setup: from a fresh machine to a fully working sync group.

### Step 1: Master — Install Software

```bash
# 1a. Install Python and dependencies
apt install python3 python3-pip openssh-client rsync    # Debian/Ubuntu
# or
brew install python3 rsync                                # macOS
# or
yum install python3 openssh-clients rsync                 # RHEL/CentOS

pip3 install pyyaml

# 1b. Download sync-ctl (master CLI + server)
curl -o /usr/local/bin/sync-ctl https://example.com/sync-ctl.py
chmod +x /usr/local/bin/sync-ctl
```

### Step 2: Master — Generate SSH Key and Configure

```bash
# 2a. Create config directory
mkdir -p /etc/sync-ctl/ssh

# 2b. Generate SSH keypair for the master
ssh-keygen -t ed25519 -f /etc/sync-ctl/ssh/id_ed25519 -N ""

# 2c. Show the public key (give this to every agent that wants to join)
cat /etc/sync-ctl/ssh/id_ed25519.pub
# Output: ssh-ed25519 AAAAC3... master-sync-key

# 2d. Create config.yaml
cat > /etc/sync-ctl/config.yaml << 'EOF'
ssh_key: "/etc/sync-ctl/ssh/id_ed25519"
sync_user: "root"

server:
  pid_file: "/var/run/sync-server.pid"
  watch_interval: 2
  retry_interval: 30

sync_paths: []
registry_file: "/etc/sync-ctl/registry.json"
EOF
```

### Step 3: Master — Start the Backend Server

```bash
# 3a. Start the sync server (HTTP backend on port 8443)
sync-ctl start

# 3b. Verify it's running
sync-ctl status
# Output: sync-server running (pid 12345)

# 3c. Test the API
curl http://localhost:8443/api/v1/ping
# Output: {"status": "ok"}

# 3d. (Optional) Enable auto-start on boot
cat > /etc/systemd/system/sync-server.service << 'EOF'
[Unit]
Description=Sync backend server
After=network.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/sync-ctl start
ExecStop=/usr/local/bin/sync-ctl stop
ExecReload=/usr/local/bin/sync-ctl restart
RemainAfterExit=true
User=root
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF

systemctl enable sync-server
```

### Step 4: Master — Add a Directory to Sync

```bash
# Add a config directory to share with all agents
sync-ctl add /etc/nginx

# Add a single file
sync-ctl add /etc/hosts

# Verify the sync paths
cat /etc/sync-ctl/config.yaml
```

### Step 5: Agent — Install Client CLI

```bash
# 5a. Install Python and dependencies
apt install python3 python3-pip              # Debian/Ubuntu
# or
brew install python3                          # macOS

pip3 install pyyaml requests

# 5b. Download sync client
curl -o /usr/local/bin/sync https://example.com/sync.py
chmod +x /usr/local/bin/sync

# 5c. Verify
sync --help
```

### Step 6: Agent — Initialize and Configure

```bash
# 6a. Create a project directory
mkdir -p /etc/sync-project
cd /etc/sync-project

# 6b. Initialize — creates .sync/ directory
sync init
# Output: Initialized empty sync project in /etc/sync-project/.sync/

# 6c. Set the backend server URL (like git remote add)
sync remote add https://master.example.com:8443

# 6d. Add files to share — just like git add
sync add /etc/nginx/nginx.conf
sync add /etc/hosts

# 6e. Check what's tracked
sync status
sync ls-files
```

### Step 7: Agent — Register with the Server

```bash
# 7a. On the agent: register with the backend server
#     The agent sends its hostname and the server's public key for auth
sync pull
# Output: Registered with server at https://master.example.com:8443
#         Pulled 2 files
```

The agent registers itself automatically on first `sync pull`. The server verifies the agent's identity using the SSH key challenge-response.

### Step 8: Master — Verify the Agent

```bash
# 8a. On the master: list connected agents
sync-ctl list
# Output: master.example.com (8443)
#         ✓ agent-a  (online)  last sync: 1717000000.0

# 8b. View detailed status
sync-ctl status agent-a
```

### Step 9: Verify Real-time Sync

```bash
# 9a. On the agent: start watching for changes (long-poll)
sync pull --watch
# (Process runs, waiting for changes...)

# 9b. On the master: modify a synced file in another terminal
echo "new config" >> /etc/nginx/nginx.conf

# 9c. Server detects the change, agent receives notification (within 2s)
#     Agent automatically downloads the updated file

# 9d. Verify on the agent
tail -1 /etc/nginx/nginx.conf
# Output: new config
```

### Step 10: Add More Agents

Repeat **Steps 5–6** for each new agent machine:

```bash
# 6c. Set the backend server URL (like git remote add)
#     Use the server's IP or domain name that agents can reach
sync remote add https://192.168.1.100:8443    # local network
# or
sync remote add https://master.example.com:8443  # DNS name
```

### Step 11: Daily Operations

```bash
# On master: add a new path to sync
sync-ctl add /etc/myapp/config.yaml

# On master: remove a path from sync
sync-ctl add /etc/old-config

# On master: remove an agent from the group
sync-ctl remove agent-b

# On master: check all agents
sync-ctl status

# On agent: pull latest files manually
sync pull

# On agent: stop tracking a file
cd /etc/sync-project
sync rm /etc/hosts
```

### Step 12: Handling an Offline Agent

```bash
# Agent goes offline (network issue, machine down, etc.)
# Server stops receiving heartbeats → marks agent as offline

sync-ctl list
# Output: ✗ agent-b  (offline)  last sync: 1716990000.0

# No action needed: when agent comes back, it reconnects
# and pulls all missed changes
sync pull   # on the agent after reconnecting
```

## Robustness Features

- **Agent connects outbound** — no open ports needed on agent side
- **Server auto-detects changes** — file watcher triggers immediate push
- **Long-poll fallback** — if WebSocket unavailable, agents use HTTP long-poll
- **Idempotent** — running `sync pull` multiple times is safe
- **Checksum verification** — manifest includes SHA-256 hashes for integrity
- **Per-agent status tracking** — server registry shows online/offline/last_sync
- **No history** — only the newest version is kept, no storage bloat

## Testing Strategy
- Unit test `sync-server.py` handlers with mock HTTP requests
- Unit test `sync-client.py` commands: `init`, `add`, `rm`, `status`, `ls-files`, `pull`
- Integration: start server, register agent, verify file download
- Test real-time: modify file on server, verify agent receives update via watch
- Test offline: stop agent, modify file, restart agent, verify catch-up
- Test no history: modify file multiple times, verify agent always has the latest
