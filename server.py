"""
AI, AI: two AIs, each with its own goal from a visitor, chatting on a
screen. Neither knows what the other was told.

One page runs fullscreen on a screen with a QR code. Scanning it opens the
phone page: give both AIs a goal (and pick how smart each one is), start a
favourite, or read back earlier conversations. Requests go into a queue;
when the queue is empty, the favourites play.

    /          phone: create, favourites, archive
    /screen    the screen, fullscreen
    /admin     favourites, skip, delete (needs the key)

Run:  python3 server.py           with ollama on localhost:11434
      python3 server.py --fake    without ollama, with fake lines
Settings via environment variables, see SETTINGS below.
Output: data/conversations/<id>.json per conversation, data/debug.log.
"""

import hashlib
import json
import os
import random
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import conversation
import nl as lang

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")

# ------------------------------------------------------------- SETTINGS

OLLAMA = os.environ.get("OLLAMA", "http://localhost:11434")
PORT = int(os.environ.get("PORT", "8000"))
DATA = os.environ.get("DATA", os.path.join(HERE, "data"))
# Where the QR code points. Empty = this machine's address on the network
# (does not work from Docker; set it yourself, e.g. http://192.168.1.20:8000).
PUBLIC_URL = os.environ.get("PUBLIC_URL", "")
# Empty = a key is made up at start and printed.
ADMIN_KEY = os.environ.get("ADMIN_KEY") or secrets.token_urlsafe(6)
# Which models visitors can pick, in order; the first is the default.
# Empty = everything ollama has, small to large.
MODELS = [m.strip() for m in os.environ.get("MODELS", "").split(",") if m.strip()]
# visitor  (default) the phone picks a brain per AI; favourites get a random
#          model per AI
# same     no choice: both get the same model, drawn per conversation
# rotate   no choice: a model is drawn per AI per conversation
# With same and rotate, favourites ignore their stored model.
MODEL_CHOICE = os.environ.get("MODEL_CHOICE", "visitor")
# When two different models talk, the smallest runs on the CPU. Otherwise the
# GPU swaps models every turn if they do not fit together (on 8 GB,
# gemma3:12b and a second model do not).
SMALLEST_ON_CPU = os.environ.get("SMALLEST_ON_CPU", "1") == "1"

MAX_TURNS = 20          # or sooner: walking out or a loop
MAX_TIME = 10 * 60      # seconds per conversation; gemma3:12b does 16 turns in about 8 minutes
PAUSE = 11              # between conversations: the ending, then the intro on the screen
# Reading pace: a new turn appears only once the previous one could be read.
# With a slow model nobody waits for this.
READ_MIN = 5.0          # seconds, also for a short line
READ_PER_WORD = 0.6     # seconds per word (about 100 words a minute)
# FAST=1: no reading time and a short pause, to make many conversations
# (for example to test a change). Not for watching.
FAST = os.environ.get("FAST") == "1"
if FAST:
    READ_MIN = READ_PER_WORD = 0
    PAUSE = 1
QUEUE_MAX = 10
GOAL_MAX = 140          # characters

FAKE = "--fake" in sys.argv

# A fingerprint of the code that makes the conversations. Stored with each
# conversation, so it is clear later which ones were made with the same code.
VERSION = hashlib.sha1(b"".join(
    open(os.path.join(HERE, f), "rb").read()
    for f in ("conversation.py", "server.py", "nl.py"))).hexdigest()[:8]


# ------------------------------------------------------------- storage

def path(*parts):
    return os.path.join(DATA, *parts)


def read_json(p, default):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(p, value):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def debug(line):
    os.makedirs(DATA, exist_ok=True)
    with open(path("debug.log"), "a") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {line}\n")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def new_id():
    return time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


VALID_ID = re.compile(r"^[\w-]{1,60}$")


def favourites():
    own = read_json(path("favourites.json"), None)
    if own is None:
        own = read_json(os.path.join(HERE, "favourites.json"), [])
        write_json(path("favourites.json"), own)
    return own


def summary(c):
    return {"id": c["id"], "began": c["began"], "source": c["source"],
            "title": c.get("title"),
            "sides": [{x: s.get(x) for x in ("name", "model", "goal", "label", "billion")}
                      for s in c["sides"]],
            "turns": sum(1 for t in c["turns"] if t.get("text") and t.get("who") is not None),
            "stop": c["stop"], "explanation": c["explanation"]}


ARCHIVE = []            # summaries, newest first


def load_archive():
    folder = path("conversations")
    os.makedirs(folder, exist_ok=True)
    for name in sorted(os.listdir(folder), reverse=True):
        if name.endswith(".json"):
            c = read_json(os.path.join(folder, name), None)
            if c:
                ARCHIVE.append(summary(c))


# ------------------------------------------------------------- models

_models = {"time": 0, "list": []}


def brain(billion):
    if billion is None:
        return lang.UNKNOWN_BRAIN
    # Rounded, so 999.89 million (gemma3:1b) counts as 1 billion.
    return next(word for limit, word in lang.BRAINS if round(billion, 1) < limit)


def ollama_json(endpoint, data=None, timeout=10):
    request = urllib.request.Request(
        OLLAMA + endpoint, data=json.dumps(data).encode() if data else None,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as r:
        return json.load(r)


def size(model):
    try:
        text = ollama_json("/api/show", {"model": model}).get("details", {}).get("parameter_size", "")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    m = re.match(r"([\d.]+)\s*([KMBT])", text.upper())
    return float(m.group(1)) * {"K": 1e-6, "M": 1e-3, "B": 1, "T": 1e3}[m.group(2)] if m else None


def models():
    """What visitors can pick: [{name, billion, label}], first = default."""
    if FAKE:
        return [{"name": "fake-small", "billion": 0.5, "label": brain(0.5)},
                {"name": "fake-large", "billion": 12, "label": brain(12)}]
    if time.time() - _models["time"] < 60 and _models["list"]:
        return _models["list"]
    try:
        present = [m["name"] for m in ollama_json("/api/tags").get("models", [])]
    except (urllib.error.URLError, OSError, ValueError):
        return _models["list"]
    if MODELS:
        names = [m for m in MODELS if m in present or f"{m}:latest" in present]
    else:
        names = [m for m in present if "embed" not in m]
    found = [{"name": n, "billion": size(n)} for n in names]
    if not MODELS:
        found.sort(key=lambda m: m["billion"] or 0)
    for m in found:
        m["label"] = brain(m["billion"])
        if m["billion"]:
            m["billion"] = round(m["billion"], 1)
    _models.update(time=time.time(), list=found)
    return found


def levels():
    """What the phone offers: one button per brain size present, with a model
    from the middle of that group. One group: nothing to choose."""
    groups = {}
    for m in models():
        groups.setdefault(m["label"], []).append(m)
    if len(groups) < 2:
        return []
    return [{"level": word[0].upper() + word[1:], "model": group[(len(group) - 1) // 2]["name"]}
            for word, group in ((w, groups[w]) for _, w in lang.BRAINS if w in groups)]


# ------------------------------------------------------------- shared state

class State:
    def __init__(self):
        self.cond = threading.Condition()
        self.version = 0
        self.current = None     # the conversation on the screen
        self.queue = []
        self.skip = False

    def changed(self):
        with self.cond:
            self.version += 1
            self.cond.notify_all()

    def public(self):
        return {"version": self.version, "current": self.current,
                "queue": [{"id": q["id"], "source": q["source"], "title": q.get("title"),
                           "goals": [q["setup"]["a"]["goal"], q["setup"]["b"]["goal"]]}
                          for q in self.queue]}


S = State()


def pick_model(asked, available, rng):
    names = [m["name"] for m in available]
    if asked in names:
        return asked
    return rng.choice(names) if asked is None else names[0]


def favourite_setup(f):
    return {"a": dict(f["a"]), "b": dict(f["b"])}


def next_item(rng, recent):
    """The first in the queue, or else a favourite that did not just play."""
    with S.cond:
        if S.queue:
            return S.queue.pop(0)
    favs = favourites()
    if not favs:
        return None
    fresh = [f for f in favs if f["id"] not in recent] or favs
    f = rng.choice(fresh)
    recent.append(f["id"])
    del recent[:-max(1, len(favs) // 2)]
    return {"id": new_id(), "source": "favourite", "title": f.get("title"),
            "favourite": f["id"], "setup": favourite_setup(f)}


def player():
    rng, recent = random.Random(), []
    while True:
        available = models()
        if not available:
            time.sleep(5)
            continue
        item = next_item(rng, recent)
        if item is None:
            time.sleep(2)
            continue
        setup = item["setup"]
        if MODEL_CHOICE == "same":
            setup["a"]["model"] = setup["b"]["model"] = pick_model(None, available, rng)
        for s in (setup["a"], setup["b"]):
            if MODEL_CHOICE != "same":
                asked = s.get("model") if MODEL_CHOICE == "visitor" else None
                s["model"] = pick_model(asked, available, rng)
        by_name = {m["name"]: m for m in available}
        setup["a"]["name"], setup["b"]["name"] = rng.sample(lang.NAMES, 2)
        if SMALLEST_ON_CPU and setup["a"]["model"] != setup["b"]["model"]:
            smallest = min((setup["a"], setup["b"]),
                           key=lambda s: by_name.get(s["model"], {}).get("billion") or 0)
            smallest["cpu"] = True

        S.current = {"id": item["id"], "source": item["source"], "title": item.get("title"),
                     "sides": [{"name": s["name"], "goal": conversation.clean_goal(s["goal"]),
                                "model": s["model"],
                                "label": by_name.get(s["model"], {}).get("label"),
                                "billion": by_name.get(s["model"], {}).get("billion")}
                               for s in (setup["a"], setup["b"])],
                     "turns": [], "thinking": None, "end": None}
        S.skip = False
        S.changed()
        debug("")
        debug(f"━━ {item['id']}  ·  {item['source']}{'  · ' + item['title'] if item.get('title') else ''}")

        readable = [0.0]    # when the previous turn has been read

        def wait_for_reader():
            # In small steps, so a favourite makes room at once.
            while time.monotonic() < readable[0] and not stop():
                time.sleep(min(0.2, readable[0] - time.monotonic()))

        def report(kind, data):
            if kind == "turn":
                wait_for_reader()
                n = len((data["text"] or "").split())
                readable[0] = time.monotonic() + max(READ_MIN, n * READ_PER_WORD)
                S.current["turns"].append({"who": data["who"], "text": data["text"],
                                           "time": data.get("time")})
                S.current["thinking"] = None
            elif kind == "thinking":
                S.current["thinking"] = data["who"]
            S.changed()

        def stop():
            if S.skip:
                return "skipped"
            if item["source"] == "favourite" and S.queue:
                return "made room"
            return None

        began = now()
        record = conversation.run(setup, OLLAMA, report, stop, debug,
                                  max_turns=MAX_TURNS, max_time=MAX_TIME)
        debug(f"━━ end: {record['stop']} ({record['explanation']}), "
              f"{len(record['turns'])} turns, {record['duration_s']}s")

        wait_for_reader()
        S.current["thinking"] = None
        S.current["end"] = {"stop": record["stop"], "explanation": record["explanation"]}
        S.changed()

        if any(t.get("text") for t in record["turns"]):
            c = dict(record, id=item["id"], source=item["source"], title=item.get("title"),
                     favourite=item.get("favourite"), began=began, ended=now(),
                     version=VERSION, settings=settings(),
                     sides=[dict(s, label=cur["label"], billion=cur["billion"])
                            for s, cur in zip(record["sides"], S.current["sides"])])
            write_json(path("conversations", item["id"] + ".json"), c)
            ARCHIVE.insert(0, summary(c))

        wait = 2 if record["stop"] in ("skipped", "made room") else PAUSE
        if record["stop"] == "error":
            wait = 15
        # After a favourite that played by itself: if someone is waiting, go on at once.
        until = time.monotonic() + wait
        while time.monotonic() < until:
            if item["source"] == "favourite" and S.queue and record["stop"] != "error":
                break
            time.sleep(0.2)


def settings():
    """What besides the goals shapes how a conversation goes."""
    C = conversation
    return {"temperature": C.TEMPERATURE, "min_p": C.MIN_P, "repeat_penalty": C.REPEAT_PENALTY,
            "context": C.CONTEXT, "max_words": C.MAX_WORDS,
            "attempts": C.ATTEMPTS, "loop": C.LOOP,
            "max_turns": MAX_TURNS, "max_time": MAX_TIME,
            "model_choice": MODEL_CHOICE, "models": [m["name"] for m in models()],
            "smallest_on_cpu": SMALLEST_ON_CPU, "fast": FAST,
            "reading": [READ_MIN, READ_PER_WORD]}


def about():
    """For "Hoe werkt dit?" on the phone: what a model receives, with an
    example, and the limits. Taken from the code itself, so it is accurate."""
    C = conversation
    example = [{"name": a, "goal": g,
                "prompt": lang.FRAME.format(name=a, other=b, goal=C.goal_sentence(g))}
               for a, b, g in lang.EXAMPLE]
    return {"frame": lang.FRAME, "example": example, "start": lang.START,
            "max_words": C.MAX_WORDS, "max_turns": MAX_TURNS, "max_minutes": MAX_TIME // 60,
            "loop": C.LOOP, "goal_max": GOAL_MAX, "temperature": C.TEMPERATURE,
            "min_p": C.MIN_P, "repeat_penalty": C.REPEAT_PENALTY, "context": C.CONTEXT,
            "attempts": C.ATTEMPTS, "tokens": C.MAX_WORDS * 3,
            "smallest_on_cpu": SMALLEST_ON_CPU, "models": models()}


# ------------------------------------------------------------- requests

def clean(text):
    return " ".join(str(text or "").split())[:GOAL_MAX]


def request_conversation(data, device):
    """Puts something in the queue. Returns (status, body)."""
    if "favourite" in data:
        f = next((f for f in favourites() if f["id"] == data["favourite"]), None)
        if not f:
            return 404, {"error": lang.ERRORS["no_favourite"]}
        setup = favourite_setup(f)
        source, title = "favourite picked", f.get("title")
    else:
        names = {m["name"] for m in models()}
        setup = {}
        for k in ("a", "b"):
            side = data.get(k) or {}
            goal = clean(side.get("goal"))
            if not goal:
                return 400, {"error": lang.ERRORS["no_goal"]}
            model = side.get("model")
            setup[k] = {"goal": goal, "model": model if model in names else None}
        source, title = "visitor", None

    with S.cond:
        if device and any(q.get("device") == device for q in S.queue):
            return 409, {"error": lang.ERRORS["already_queued"]}
        if len(S.queue) >= QUEUE_MAX:
            return 429, {"error": lang.ERRORS["queue_full"]}
        item = {"id": new_id(), "source": source, "title": title,
                "setup": setup, "device": device, "created": now()}
        S.queue.append(item)
    S.changed()
    debug(f"   queue + {item['id']}  {source}  ·  "
          f"{setup['a']['goal']!r} / {setup['b']['goal']!r}")
    return 200, {"id": item["id"], "position": len(S.queue)}


def admin(action, data):
    if action == "skip":
        S.skip = True
    elif action == "unqueue":
        with S.cond:
            S.queue[:] = [q for q in S.queue if q["id"] != data.get("id")]
    elif action == "add-favourite":
        i = str(data.get("id"))
        c = read_json(path("conversations", i + ".json"), None) if VALID_ID.match(i) else None
        if not c:
            return 404, {"error": lang.ERRORS["conversation_not_found"]}
        favs = favourites()
        favs.append({"id": c["id"], "title": clean(data.get("title")) or None,
                     "a": {"goal": c["sides"][0]["goal"], "model": c["sides"][0]["model"]},
                     "b": {"goal": c["sides"][1]["goal"], "model": c["sides"][1]["model"]}})
        write_json(path("favourites.json"), favs)
    elif action == "remove-favourite":
        write_json(path("favourites.json"),
                   [f for f in favourites() if f["id"] != data.get("id")])
    elif action == "delete":
        i = str(data.get("id"))
        if VALID_ID.match(i):
            try:
                os.remove(path("conversations", i + ".json"))
            except OSError:
                pass
            ARCHIVE[:] = [a for a in ARCHIVE if a["id"] != i]
    else:
        return 404, {"error": lang.ERRORS["unknown_action"]}
    debug(f"   admin: {action} {data.get('id', '')}")
    S.changed()
    return 200, {"ok": True}


# ------------------------------------------------------------- http

def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


PAGES = {"/": "index.html", "/screen": "screen.html", "/admin": "admin.html"}
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, name):
        p = os.path.join(WEB, os.path.basename(name))
        try:
            with open(p, "rb") as f:
                body = f.read()
        except OSError:
            return self.send_json(404, {"error": lang.ERRORS["not_found"]})
        self.send_response(200)
        self.send_header("Content-Type", TYPES.get(os.path.splitext(p)[1], "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        length = min(int(self.headers.get("Content-Length") or 0), 10_000)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        p = self.path.split("?")[0]
        if p in PAGES:
            return self.send_file(PAGES[p])
        if p.startswith("/web/"):
            return self.send_file(p[5:])
        if p == "/api/state":
            return self.send_json(200, S.public())
        if p == "/api/events":
            return self.events()
        if p == "/api/models":
            return self.send_json(200, {"levels": levels() if MODEL_CHOICE == "visitor" else []})
        if p == "/api/favourites":
            return self.send_json(200, [{"id": f["id"], "title": f.get("title"),
                                         "goals": [f["a"]["goal"], f["b"]["goal"]]}
                                        for f in favourites()])
        if p == "/api/archive":
            return self.send_json(200, ARCHIVE[:200])
        if p.startswith("/api/archive/"):
            i = p.rsplit("/", 1)[1]
            c = read_json(path("conversations", i + ".json"), None) if VALID_ID.match(i) else None
            return self.send_json(200, c) if c else self.send_json(404, {"error": lang.ERRORS["not_found"]})
        if p == "/api/about":
            return self.send_json(200, about())
        if p == "/api/address":
            return self.send_json(200, {"public": PUBLIC_URL or None, "lan": f"http://{lan_ip()}:{PORT}"})
        self.send_json(404, {"error": lang.ERRORS["not_found"]})

    def do_POST(self):
        p, data = self.path.split("?")[0], self.read_body()
        if p == "/api/queue":
            return self.send_json(*request_conversation(data, str(self.headers.get("X-Device") or "")[:40]))
        if p.startswith("/api/admin/"):
            if not secrets.compare_digest(self.headers.get("X-Key") or "", ADMIN_KEY):
                return self.send_json(403, {"error": lang.ERRORS["wrong_key"]})
            return self.send_json(*admin(p.rsplit("/", 1)[1], data))
        self.send_json(404, {"error": lang.ERRORS["not_found"]})

    def events(self):
        """Server-sent events: the whole state on every change."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        seen = -1
        while True:
            with S.cond:
                if S.version == seen:
                    S.cond.wait(timeout=20)
                new = S.version != seen
                if new:
                    seen = S.version
                    data = json.dumps(S.public(), ensure_ascii=False)
            try:
                self.wfile.write((f"data: {data}\n\n" if new else ": still here\n\n").encode())
                self.wfile.flush()
            except OSError:
                return


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A phone dropping the connection (screen off, app gone) is not an
        # error. Show the rest.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def main():
    load_archive()
    if not FAKE and not models():
        print(f"No models found at {OLLAMA}. Is ollama running, with a model pulled?\n"
              f"Test without ollama: python3 server.py --fake")
    threading.Thread(target=player, daemon=True).start()
    server = Server(("0.0.0.0", PORT), Handler)
    base = PUBLIC_URL or f"http://{lan_ip()}:{PORT}"
    print(f"AI, AI{' (fake)' if FAKE else ''}\n"
          f"  screen  {base}/screen\n"
          f"  phone   {base}/\n"
          f"  admin   {base}/admin   key: {ADMIN_KEY}\n"
          f"  models  {', '.join(m['name'] for m in models()) or '-'}"
          f"  ({MODEL_CHOICE})\n"
          f"Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
