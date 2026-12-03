"""
The conversation engine: two models, each with its own goal written by a
visitor. Neither sees the other's goal. Events go out through report(),
which the server passes on to the screens.

A model gets only lang.FRAME: its name, who it chats with, that it is a
short-message chat, and the goal. No style rules, no rewriting; only an
empty turn is rejected.

On top of that:
  - at most MAX_WORDS words per turn (a hard limit for the screen);
  - *walks out* (see lang.WALK_OUT) ends the conversation and is removed
    from the message;
  - repetition is detected; LOOP repeating turns in a row end it;
  - it also stops at max_turns or max_time (see server.py).

In the data, the visitor's instruction is the "goal"; the full text the
model receives is the "prompt".
"""

import json
import random
import re
import time
import urllib.error
import urllib.request

import nl as lang

MAX_WORDS = 40          # hard limit per turn
ATTEMPTS = 3            # after this a side is stuck
LOOP = 4                # this many repeating turns in a row = end
CONTEXT = 40            # turns the model sees; fewer = faster (the model reads
                        # this again every turn). 40 is in practice everything.
MEMORY = 20             # turns back that count for repetition

OVERLAP = 0.5           # word overlap with one earlier turn that counts as repeating
NEW_SHARE = 0.35        # share of new words a turn needs
NGRAM = 4               # a shared run of this many words counts as copied

TEMPERATURE = 0.9
# Penalises tokens from the last 64. Higher makes small models avoid common
# words ("de", "het") and so write odd Dutch.
REPEAT_PENALTY = 1.1
# How long ollama keeps a model loaded after a turn. Default is 5 minutes;
# with several models taking turns one would keep reloading.
KEEP_ALIVE = "1h"
# Drops tokens less than this fraction as likely as the best one. Removes the
# odd words a high temperature brings up.
MIN_P = 0.1


# ------------------------------------------------------------ weighing text

def words(text):
    return re.findall(r"[a-zà-öø-ÿ']+", text.lower())


def content_words(text):
    return {w for w in words(text) if w not in lang.STOPWORDS and len(w) > 1}


def ngrams(text):
    w = words(text)
    return {tuple(w[i:i + NGRAM]) for i in range(len(w) - NGRAM + 1)}


def check(text):
    """None if the turn is fine, otherwise why not. Only an empty turn fails."""
    return None if text.strip(" .…") else lang.EMPTY


def repetition(text, window):
    """How this turn repeats what was already said, or None."""
    new = content_words(text)
    if not new or not window:
        return None
    if ngrams(text) & set().union(*(ngrams(t) for t in window)):
        return lang.REPEAT_LITERAL
    used = set()
    for earlier in window:
        old = content_words(earlier)
        used |= old
        if old and len(new & old) / len(new | old) >= OVERLAP:
            return lang.REPEAT_SIMILAR
    if len(new - used) / len(new) < NEW_SHARE:
        return lang.REPEAT_NO_NEW
    return None


# ------------------------------------------------------------------ talking

def messages_for(side, transcript):
    """Own turns as 'assistant', the other's as 'user'."""
    messages = [{"role": "system", "content": side["prompt"]}]
    for who, text in transcript[-CONTEXT:]:
        messages.append({"role": "assistant" if who is side else "user", "content": text})
    if messages[-1]["role"] != "user":
        messages.append({"role": "user", "content": lang.START})
    return messages


def stream(ollama, side, messages, attempt, stats):
    payload = {
        "model": side["model"],
        "messages": messages,
        "stream": True,
        "keep_alive": KEEP_ALIVE,
        "options": {
            "temperature": min(1.4, TEMPERATURE + 0.15 * attempt),
            "seed": side["seed"] + 1000 * attempt,
            "repeat_penalty": REPEAT_PENALTY,
            "min_p": MIN_P,
            "num_predict": MAX_WORDS * 3,
            # 0 layers on the GPU: run on the CPU (see SMALLEST_ON_CPU in server.py).
            **({"num_gpu": 0} if side.get("cpu") else {}),
        },
    }
    request = urllib.request.Request(
        ollama + "/api/chat", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as response:
        for line in response:
            line = line.strip()
            if not line:
                continue
            chunk = json.loads(line)
            if chunk.get("done"):
                for k in ("done_reason", "eval_count", "eval_duration",
                          "prompt_eval_count", "load_duration"):
                    if k in chunk:
                        stats[k] = chunk[k]
                break
            yield chunk.get("message", {}).get("content", "")


def say(ollama, side, messages, attempt, stop=lambda: None):
    """One attempt: the text and a timing. If stop() returns something on the
    way, generation stops at once (the text so far comes back, but run()
    does not use it)."""
    start, stats = time.monotonic(), {}
    if side["model"].startswith("fake"):
        # To test the screens without ollama.
        time.sleep(random.uniform(0.8, 2.5))
        goal = side["goal"][0].lower() + side["goal"][1:]
        text = random.choice(lang.FAKE).format(goal=goal)
        return text, {"duration_s": round(time.monotonic() - start, 2)}

    text, first = "", None
    for piece in stream(ollama, side, messages, attempt, stats):
        first = first or time.monotonic()
        text += piece
        if len(text.split()) > MAX_WORDS or stop():
            break
    cut = len(text.split()) > MAX_WORDS
    text = " ".join(text.split()[:MAX_WORDS]).strip()
    if cut:
        text += " …"

    t = {"duration_s": round(time.monotonic() - start, 2),
         "wait_s": round(first - start, 2) if first else None}
    if stats.get("eval_count"):
        t["tokens"] = stats["eval_count"]
        if stats.get("eval_duration"):
            t["tokens_per_s"] = round(stats["eval_count"] / (stats["eval_duration"] / 1e9), 1)
    if stats.get("load_duration", 0) > 5e8:
        t["load_s"] = round(stats["load_duration"] / 1e9, 1)
    return text, t


def short(t):
    parts = [f"{t['duration_s']:.1f}s"]
    if t.get("wait_s") is not None:
        parts.append(f"first word {t['wait_s']:.1f}s")
    if "tokens_per_s" in t:
        parts.append(f"{t['tokens_per_s']} tok/s")
    if "load_s" in t:
        parts.append(f"load {t['load_s']}s")
    return ", ".join(parts)


# ------------------------------------------------------------ conversation

def clean_goal(goal):
    return " ".join(goal.split()).rstrip(".")


def goal_sentence(goal):
    """The goal as the visitor typed it, as a sentence: capital first, full
    stop after. No name in front, so "Er lag nog één koek" does not become
    "Sanne Er lag nog één koek"."""
    goal = clean_goal(goal)
    sentence = goal[0].upper() + goal[1:]
    return sentence + ("" if sentence[-1] in "!?" else ".")


def make_side(name, other, s, rng):
    goal = clean_goal(s["goal"])
    return {"name": name, "model": s["model"], "goal": goal, "cpu": bool(s.get("cpu")),
            "prompt": lang.FRAME.format(name=name, other=other, goal=goal_sentence(goal)),
            "seed": rng.randrange(10**6)}


def run(setup, ollama, report=lambda kind, data: None, stop=lambda: None,
        debug=lambda line: None, max_turns=20, max_time=600):
    """Runs one conversation. setup = {"a": {"model", "goal", "name", "cpu"},
    "b": {...}}.

    report("thinking", {"who": 0|1}) when a side starts generating,
    report("turn", turn) when something was said. stop() may return a stop
    code ("skipped", "made room"); it is checked before every turn and while
    generating: a turn that is not finished by then is dropped. Returns the
    record."""
    rng = random.Random()
    names = [setup["a"].get("name") or "AI 1", setup["b"].get("name") or "AI 2"]
    sides = [make_side(names[0], names[1], setup["a"], rng),
             make_side(names[1], names[0], setup["b"], rng)]
    transcript, turns = [], []
    reason, in_a_row, start = "max turns", 0, time.monotonic()

    for s in sides:
        debug(f"   {s['name']}  {s['model']}{'  (cpu)' if s['cpu'] else ''}  ·  {s['goal']}")

    try:
        while len(turns) < max_turns:
            reason = stop() or reason
            if reason != "max turns":
                break
            if time.monotonic() - start >= max_time:
                reason = "time up"
                break

            who = len(turns) % 2
            side = sides[who]
            report("thinking", {"who": who})
            rejected, began, interrupted = [], time.monotonic(), None
            for attempt in range(ATTEMPTS):
                text, t = say(ollama, side, messages_for(side, transcript), attempt, stop)
                interrupted = stop()
                if interrupted:
                    break
                why = check(text)
                debug(f"   {side['name']} attempt {attempt + 1}  [{short(t)}]  "
                      f"{'OK' if why is None else 'REJECTED: ' + why}  {text!r}")
                if why is None:
                    break
                rejected.append({"text": text, "reason": why, "timing": t})
            else:
                reason = "stuck"
                turns.append({"who": who, "text": None, "rejected": rejected})
                break
            if interrupted:
                reason = interrupted
                debug(f"   {side['name']} interrupted: {interrupted}")
                break

            repeated = repetition(text, [x for _, x in transcript][-MEMORY:])
            in_a_row = in_a_row + 1 if repeated else 0
            walked = bool(lang.WALK_OUT.search(text))
            shown = " ".join(lang.WALK_OUT.sub("", text).split()) if walked else text
            turn = {"who": who, "text": shown or None, "time": time.strftime("%H:%M"),
                    "repetition": repeated,
                    "rejected": rejected, "attempts": len(rejected) + 1,
                    "compute_s": round(time.monotonic() - began, 2), "timing": t}
            transcript.append((side, text))
            turns.append(turn)
            report("turn", turn)
            if repeated:
                debug(f"   {side['name']} ↻ {repeated}  ({in_a_row}/{LOOP} in a row)")
            if walked:
                reason = "walked out"
                break
            if in_a_row >= LOOP:
                reason = "loop"
                break
    except (urllib.error.URLError, OSError, ValueError) as e:
        reason = "error"
        debug(f"   error: {e}")

    who = sides[turns[-1]["who"]]["name"] if turns else ""
    return {
        "sides": [{x: s[x] for x in ("name", "model", "cpu", "goal", "prompt", "seed")}
                  for s in sides],
        "turns": turns,
        "start": lang.START,
        "stop": reason,
        "explanation": lang.END_REASONS.get(reason, reason).format(who=who),
        "duration_s": round(time.monotonic() - start),
    }
