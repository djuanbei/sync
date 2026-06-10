#!/usr/bin/env python3
"""sync: Git-like client CLI for settings synchronization.

Usage:
  sync init                     Initialize a sync project
  sync remote add <url>         Set backend server URL
  sync add <path> [path...]     Track files/directories
  sync rm <path> [path...]      Stop tracking
  sync status                   Show tracked files
  sync ls-files                 List tracked files
  sync pull                     Pull latest files from server
  sync watch                    Long-poll for real-time changes

No version history — only the newest version of each file is kept.
"""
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
    req = Request(
        url,
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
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
        if not args.url:
            print("Usage: sync remote add <url>", file=sys.stderr)
            sys.exit(1)
        config["server_url"] = args.url
        _save_config(sync_path, config)
        print(f"Server URL set to: {args.url}")
    elif args.subcommand == "remove":
        config["server_url"] = ""
        _save_config(sync_path, config)
        print("Server URL removed")
    else:
        url = config.get("server_url", "not set")
        print(f"Server URL: {url}")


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
    before = len(manifest["paths"])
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

    import socket
    agent_id = socket.gethostname()
    try:
        result = _api_post(config, "/api/v1/register", {"agent_id": agent_id})
        print(f"Registered with server as: {agent_id}")
    except Exception as e:
        print(f"Failed to register with server: {e}", file=sys.stderr)
        sys.exit(1)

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
        try:
            _download_file(config, f["path"], local_path)
            pulled += 1
            print(f"  pulled: {f['path']}")
        except Exception as e:
            print(f"  failed: {f['path']} — {e}", file=sys.stderr)

    print(f"Sync complete — pulled {pulled}, skipped {skipped} (up to date)")


def cmd_watch(args):
    sync_path = _sync_path()
    if not os.path.exists(sync_path):
        print("Not a sync project. Run 'sync init' first.", file=sys.stderr)
        sys.exit(1)
    config = _load_config(sync_path)
    if not config.get("server_url"):
        print("No server URL set", file=sys.stderr)
        sys.exit(1)

    import socket
    agent_id = socket.gethostname()
    try:
        _api_post(config, "/api/v1/register", {"agent_id": agent_id})
    except Exception:
        pass

    print("Watching for changes...")
    while True:
        try:
            manifest = _api_get(config, "/api/v1/watch")
            print("Change detected, pulling...")
            cmd_pull(args)
        except KeyboardInterrupt:
            print("\nStopped")
            break
        except Exception as e:
            print(f"Connection error: {e}, retrying in 5s...", file=sys.stderr)
            time.sleep(5)


def main():
    parser = argparse.ArgumentParser(
        prog="sync",
        description="Git-like sync tool — no version history, only the newest file",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init", help="Initialize a sync project")

    p_remote = sub.add_parser("remote", help="Manage server URL")
    p_remote.add_argument("subcommand", choices=["add", "remove"])
    p_remote.add_argument("url", nargs="?")

    p_add = sub.add_parser("add", help="Start tracking files/directories")
    p_add.add_argument("paths", nargs="+")

    p_rm = sub.add_parser("rm", help="Stop tracking files/directories")
    p_rm.add_argument("paths", nargs="+")

    sub.add_parser("status", help="Show tracked files and their state")
    sub.add_parser("ls-files", help="List all tracked files")
    sub.add_parser("pull", help="Pull latest files from server")
    sub.add_parser("watch", help="Long-poll for real-time changes")

    args = parser.parse_args()

    dispatch = {
        "init": cmd_init,
        "remote": cmd_remote,
        "add": cmd_add,
        "rm": cmd_rm,
        "status": cmd_status,
        "ls-files": cmd_ls_files,
        "pull": cmd_pull,
        "watch": cmd_watch,
    }
    fn = dispatch.get(args.command)
    if fn:
        fn(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
