"""Hetzner Cloud sniper.

Every CHECK_INTERVAL seconds: look at which server types are available in which
location. As soon as one of the wanted combinations is in stock, create ONE server
and stop. Only uses the Python standard library and the official Hetzner Cloud API.

All settings come from environment variables (see .env.example).
"""
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.hetzner.cloud/v1"
LABEL = "sniper=hetzner-snipe"  # marks servers created by this script


# ----------------------------------------------------------------- config
def env_list(name, default):
    return [x.strip() for x in os.environ.get(name, default).replace(",", " ").split() if x.strip()]


TOKEN = os.environ.get("HCLOUD_TOKEN", "")
SERVER_TYPES = env_list("SERVER_TYPES", "cax11 cx33 cax21 cx43")  # priority order
LOCATIONS = env_list("LOCATIONS", "nbg1")                          # priority order
IMAGE = os.environ.get("IMAGE", "ubuntu-24.04")
SSH_KEYS = env_list("SSH_KEYS", "")                                # names of keys in your project
COUNT = int(os.environ.get("COUNT", "5"))                          # how many servers to create in total
SERVER_NAME_PREFIX = os.environ.get("SERVER_NAME_PREFIX", "snipe")
CHECK_INTERVAL = float(os.environ.get("CHECK_INTERVAL", "10"))     # seconds between checks
JITTER = float(os.environ.get("JITTER", "2"))                      # random extra seconds
DRY_RUN = os.environ.get("DRY_RUN", "true").lower() in ("1", "true", "yes")  # true = never create
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
STATE_FILE = os.environ.get("STATE_FILE", "/data/created.json")


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ----------------------------------------------------------------- API helpers
class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code = status, code


def api(method, path, body=None):
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e).get("error", {})
        except Exception:
            err = {}
        raise ApiError(e.code, err.get("code", "http_error"), err.get("message", str(e)))


def notify(text):
    log("NOTIFY: " + text)
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        data = urllib.parse.urlencode({"chat_id": TELEGRAM_CHAT_ID, "text": text}).encode()
        try:
            urllib.request.urlopen(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", data, timeout=15
            )
        except Exception as e:
            log(f"telegram failed: {e}")


# ----------------------------------------------------------------- logic
def available_combos():
    """Return [(type, location)] that are in stock, in our priority order.

    Uses ServerType.locations[].available (the old datacenters endpoint was removed).
    """
    types = api("GET", "/server_types?per_page=50")["server_types"]
    in_stock = set()
    known = set()
    for t in types:
        known.add(t["name"])
        for loc in t.get("locations", []):
            if loc.get("available"):
                in_stock.add((t["name"], loc["name"]))
    unknown = [t for t in SERVER_TYPES if t not in known]
    if unknown:
        sys.exit(f"unknown server types: {unknown}")
    return [(t, loc) for t in SERVER_TYPES for loc in LOCATIONS if (t, loc) in in_stock]


def existing_servers():
    sel = urllib.parse.quote(LABEL)
    return api("GET", f"/servers?label_selector={sel}")["servers"]


def create(server_type, location):
    name = f"{SERVER_NAME_PREFIX}-{server_type}-{int(time.time())}-{random.randrange(1000, 9999)}"
    body = {
        "name": name,
        "server_type": server_type,
        "location": location,
        "image": IMAGE,
        "labels": {"sniper": "hetzner-snipe"},
        "start_after_create": True,
    }
    if SSH_KEYS:
        body["ssh_keys"] = SSH_KEYS
    return api("POST", "/servers", body)["server"]


def main():
    if not TOKEN:
        sys.exit("HCLOUD_TOKEN is not set")
    if not SSH_KEYS:
        log("no SSH_KEYS set: Hetzner will email you a root password after creation")

    # Safety: once COUNT servers exist and were reported, never create more.
    if os.path.exists(STATE_FILE):
        log(f"{STATE_FILE} exists -> already done. Delete it to snipe again.")
        sys.exit(0)

    log(f"want {COUNT} server(s) from {SERVER_TYPES} in {LOCATIONS} every ~{CHECK_INTERVAL}s (dry_run={DRY_RUN})")

    while True:
        try:
            combos = available_combos()
            if not combos:
                log("check OK: nothing available yet")
            else:
                log(f"check OK: IN STOCK {combos}")
                if DRY_RUN:
                    log("DRY_RUN=true, not creating anything")
                elif create_missing(combos):
                    sys.exit(0)
        except ApiError as e:
            log(f"CHECK FAILED (API error): {e}")
            if e.status in (401, 403):
                sys.exit("token invalid / no permission")
            if e.status == 429:
                time.sleep(30)  # rate limited, back off
        except Exception as e:
            log(f"CHECK FAILED: {e}")
        time.sleep(CHECK_INTERVAL + random.uniform(0, JITTER))


def create_missing(combos):
    """Create servers until COUNT exist in total. Returns True when finished."""
    # Counting what already exists (label) makes this safe across restarts and partial runs.
    have = existing_servers()
    need = COUNT - len(have)
    log(f"{len(have)}/{COUNT} exist, {max(need, 0)} still needed")

    for server_type, location in combos:
        while need > 0:
            try:
                server = create(server_type, location)
            except ApiError as e:
                # sold out meanwhile, or project server limit reached -> next combo / next check
                log(f"CREATE FAILED {server_type}@{location}: {e}")
                if e.code in ("resource_limit_exceeded", "server_limit_reached"):
                    notify(f"Project server limit reached with {COUNT - need}/{COUNT} servers. Ask Hetzner to raise it.")
                    sys.exit(1)
                break
            except Exception as e:
                # Timeout etc.: the server MIGHT exist. Do not retry blindly.
                notify(f"Create {server_type}@{location} uncertain ({e}). Check the console!")
                sys.exit(4)
            need -= 1
            ip = server["public_net"]["ipv4"]["ip"]
            log(f"CREATE SUCCESS {server_type}@{location}, id {server['id']} ({COUNT - need}/{COUNT})")
            notify(f"Created {server_type} in {location}: {server['name']} ({ip}). {COUNT - need}/{COUNT}. Billing started.")

    if need > 0:
        return False  # keep watching for the rest

    servers = existing_servers()
    os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump([{"id": x["id"], "name": x["name"], "ip": x["public_net"]["ipv4"]["ip"]} for x in servers], f, indent=2)
    notify(f"All {COUNT} servers created.")
    return True


if __name__ == "__main__":
    main()
