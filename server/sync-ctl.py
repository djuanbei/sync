#!/usr/bin/env python3
"""sync-ctl: Admin CLI for the sync backend server.

Usage:
  sync-ctl start       Start HTTP backend server
  sync-ctl stop        Stop server
  sync-ctl restart     Restart server
  sync-ctl status      Show server status
  sync-ctl join <agent_id> [--addr ADDR]   Register an agent
  sync-ctl remove <agent_id>   Remove an agent
  sync-ctl list         List all agents
  sync-ctl add <local_path> [remote_path]  Add a sync path
  sync-ctl trigger      Notify agents of changes
"""
import os, sys, json, argparse, subprocess, time, yaml, signal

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
    reg = load_registry(config.get("registry_file"))
    reg.setdefault("agents", {})
    reg["agents"][args.agent_id] = {
        "status": "pending",
        "last_sync": None,
        "addr": args.addr or "",
    }
    save_registry(config.get("registry_file"), reg)
    print(f"Registered agent: {args.agent_id}")


def cmd_remove(args, config):
    reg = load_registry(config.get("registry_file"))
    reg.setdefault("agents", {})
    reg["agents"].pop(args.agent_id, None)
    save_registry(config.get("registry_file"), reg)
    print(f"Removed agent: {args.agent_id}")


def cmd_list(args, config):
    reg = load_registry(config.get("registry_file"))
    live = {}
    try:
        import urllib.request
        r = urllib.request.urlopen(f"{_server_url(config)}/api/v1/agents", timeout=5)
        live = {a["id"]: a for a in json.loads(r.read()).get("agents", [])}
    except Exception:
        pass
    for agent_id, info in reg.get("agents", {}).items():
        online = agent_id in live
        icon = "✓" if online else "✗"
        status = "online" if online else info.get("status", "offline")
        last = info.get("last_sync", "never")
        print(f"  {icon} {agent_id}  ({status})  last sync: {last}")


def cmd_add(args, config):
    path = os.path.abspath(args.path)
    remote = args.remote or os.path.basename(path)
    mode = "file" if os.path.isfile(path) else "directory"
    config.setdefault("sync_paths", [])
    config["sync_paths"].append({
        "local_path": path,
        "remote_path": remote,
        "mode": mode,
    })
    with open(CONFIG_PATH, "w") as f:
        yaml.dump(config, f)
    print(f"Added: {path} -> {remote} ({mode})")


def cmd_trigger(args, config):
    try:
        import urllib.request
        req = urllib.request.Request(
            f"{_server_url(config)}/api/v1/notify",
            data=b"{}",
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=5)
        print("Notification sent to agents")
    except Exception as e:
        print(f"Server unreachable: {e}", file=sys.stderr)


def server_cmd(action):
    pid_file = "/var/run/sync-server.pid"
    if action == "start":
        if os.path.exists(pid_file):
            print("Server already running")
            return
        subprocess.Popen(
            [sys.executable, os.path.join(os.path.dirname(__file__), "sync-server.py")],
            start_new_session=True,
        )
        time.sleep(1)
        if os.path.exists(pid_file):
            print("sync-server started")
        else:
            print("Waiting for server to start...")
            for _ in range(5):
                time.sleep(1)
                if os.path.exists(pid_file):
                    print("sync-server started")
                    return
            print("Failed to start server", file=sys.stderr)

    elif action == "stop":
        if not os.path.exists(pid_file):
            print("Server not running")
            return
        with open(pid_file) as f:
            pid = int(f.read().strip())
        os.kill(pid, signal.SIGTERM)
        os.remove(pid_file)
        print("sync-server stopped")

    elif action == "restart":
        server_cmd("stop")
        time.sleep(1)
        server_cmd("start")

    elif action == "status":
        if os.path.exists(pid_file):
            with open(pid_file) as f:
                print(f"sync-server running (pid {f.read().strip()})")
        else:
            print("sync-server not running")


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
    p_add.add_argument("path")
    p_add.add_argument("remote", nargs="?")

    sub.add_parser("status", help="Show server and agent status")

    args = parser.parse_args()
    config = load_config()

    dispatch = {
        "start": lambda a, c: server_cmd("start"),
        "stop": lambda a, c: server_cmd("stop"),
        "restart": lambda a, c: server_cmd("restart"),
        "join": cmd_join,
        "remove": cmd_remove,
        "list": cmd_list,
        "trigger": cmd_trigger,
        "add": cmd_add,
        "status": lambda a, c: server_cmd("status"),
    }
    fn = dispatch.get(args.command)
    if fn:
        fn(args, config)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
