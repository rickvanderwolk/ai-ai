// Shared by the phone, the screen and admin.

function device() {
  // A random id per phone, to keep one conversation per phone in the queue.
  // Not crypto.randomUUID: that needs https, which a LAN address lacks.
  try {
    let id = localStorage.getItem("device");
    if (!id) {
      id = Math.random().toString(36).slice(2) + Date.now().toString(36);
      localStorage.setItem("device", id);
    }
    return id;
  } catch {
    return (window._device ||= Math.random().toString(36).slice(2));
  }
}

async function api(path, options = {}) {
  const r = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", "X-Device": device(),
               ...(options.headers || {}) },
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || "Er ging iets mis.");
  return data;
}

function connect(onState, onConnection) {
  const source = new EventSource("/api/events");
  source.onmessage = (e) => onState(JSON.parse(e.data));
  source.onopen = () => onConnection && onConnection(true);
  source.onerror = () => onConnection && onConnection(false);
  return source;
}

// el("p", {class: "x"}, "text", other_el)
function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}

function dateTime(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return "";
  return d.toLocaleString("nl-NL", { day: "numeric", month: "short",
                                     hour: "2-digit", minute: "2-digit" });
}

// How smart, as a word and five dots on one fixed scale of what exists, not
// of what runs here: each dot is x10 parameters.
//   ●○○○○ mini brein    under 1 billion
//   ●●○○○ klein brein   1 to 10
//   ●●●○○ middel brein  10 to 100
//   ●●●●○ groot brein   100 to 1000
//   ●●●●● reuzenbrein   from 1000
// Same limits as BRAINS in nl.py.
const BRAINS = ["mini brein", "klein brein", "middel brein", "groot brein", "reuzenbrein"];
function step(billion) {
  const n = Math.floor(Math.log10(Math.round(billion * 10) / 10)) + 2;
  return Math.min(BRAINS.length, Math.max(1, n));
}
function dots(billion) {
  const full = step(billion);
  return "●".repeat(full) + "○".repeat(BRAINS.length - full);
}

function number(billion) {
  return String(billion < 1 ? Math.round(billion * 10) / 10 || billion : Math.round(billion))
    .replace(".", ",") + " mld";
}

// "middel brein ●●●○○ 12 mld · gemma3:12b". Word and dots come from the size.
function modelText(s) {
  if (!s || !(s.label || s.model)) return "";
  const name = s.model ? " · " + s.model : "";
  if (!s.billion) return (s.label || "onbekend brein") + name;
  return `${BRAINS[step(s.billion) - 1]} ${dots(s.billion)} ${number(s.billion)}${name}`;
}

const SOURCE = {
  "visitor": "Opdrachten van een bezoeker",
  "favourite": "Favoriet, draait vanzelf",
  "favourite picked": "Favoriet, gekozen door een bezoeker",
};

// ------------------------------------------------- shared building blocks
// Phone, screen and admin build a conversation from the same pieces, so it
// looks the same everywhere. Styling is in base.css.

const SIDE = ["a", "b"];

function nameOf(sides, who) {
  return (sides && sides[who] && sides[who].name) || `AI ${who + 1}`;
}

// The face of the first (who = 0) or the second (who = 1).
function face(who) {
  return el("span", { class: "face " + SIDE[who], "aria-hidden": "true" },
    el("span", { class: "eye" }), el("span", { class: "eye" }));
}

// Who got which goal: face, name in colour, goal. Without a name (not
// started yet): "AI 1" and "AI 2". "Sanne: Je bent een lepel".
function goalLine(side, who) {
  const goal = (typeof side === "string" ? side : side.goal) || "";
  const name = (typeof side === "string" ? null : side.name) || `AI ${who + 1}`;
  return el("div", { class: "goal " + SIDE[who] }, face(who),
    el("span", {}, el("b", {}, name), goal ? ": " + goal[0].toUpperCase() + goal.slice(1) : ""));
}

// Text with actions between asterisks: *zucht* becomes italic and soft.
function withActions(text) {
  return String(text).split(/(\*[^*\n]+\*)/).filter(Boolean).map((part) =>
    /^\*[^*]+\*$/.test(part) ? el("em", { class: "action" }, part.slice(1, -1)) : part);
}

// Like goalLine, with the brain and model in small type below.
function goalWithBrain(side, who) {
  const line = goalLine(side, who);
  const text = modelText(side);
  if (text) line.lastChild.append(el("span", { class: "model" }, text));
  return line;
}

// Same as goal_sentence() in conversation.py: capital first, full stop after.
function goalSentence(goal) {
  goal = goal.split(/\s+/).filter(Boolean).join(" ").replace(/\.+$/, "");
  const s = goal[0].toUpperCase() + goal.slice(1);
  return s + (/[!?]$/.test(s) ? "" : ".");
}

// Example of what a model receives, with FRAME from /api/about. Without a
// goal, "‹jouw opdracht›" stands in its place. Returns elements, with the
// goal highlighted.
function examplePrompt(frame, goal, name = "‹naam›", other = "‹de ander›") {
  const g = (goal || "").trim();
  const sentence = g ? goalSentence(g) : "‹jouw opdracht›";
  const prompt = frame.replace("{name}", name).replace("{other}", other).replace("{goal}", sentence);
  return promptWithGoal(prompt, g ? g.split(/\s+/).join(" ").replace(/\.+$/, "") : sentence);
}

// A system prompt with the visitor's part highlighted: the fixed part soft,
// the goal marked.
function promptWithGoal(prompt, goal) {
  const i = goal ? prompt.toLowerCase().lastIndexOf(goal.toLowerCase()) : -1;
  if (i < 0) return [prompt];
  return [el("span", { class: "fixed" }, prompt.slice(0, i)),
          el("mark", { class: "yours" }, prompt.slice(i, i + goal.length)),
          el("span", { class: "fixed" }, prompt.slice(i + goal.length))];
}

// One message. The name goes above it when the previous one was from the
// other side, like in a group chat.
function messageLine(sides, t, previous) {
  const withName = !previous || previous.who !== t.who;
  return el("div", { class: "line " + SIDE[t.who] }, face(t.who),
    el("div", { class: "bubble" },
      withName ? el("span", { class: "name" }, nameOf(sides, t.who)) : null,
      withActions(t.text)));
}

function typingLine(who) {
  const f = face(who);
  f.classList.add("thinking");
  return el("div", { class: "line typing-line " + SIDE[who] }, f,
    el("div", { class: "bubble typing", "aria-label": "typt" },
      el("span", { class: "dot" }), el("span", { class: "dot" }), el("span", { class: "dot" })));
}

// The time between the messages: at the start, and after a silence.
const SILENCE_MIN = 5;
function minutes(time) {
  const m = /^(\d\d):(\d\d)/.exec(time || "");
  return m ? +m[1] * 60 + +m[2] : null;
}
function needsTime(t, previous) {
  if (!t.time) return false;
  if (!previous || !previous.time) return true;
  const gap = (minutes(t.time) - minutes(previous.time) + 1440) % 1440;
  return gap >= SILENCE_MIN;
}
function timeLine(time) {
  return el("div", { class: "timestamp" }, time);
}

// One message, with the time before it when needed.
function turnLines(sides, t, previous) {
  const lines = [];
  if (needsTime(t, previous)) lines.push(timeLine(t.time));
  lines.push(messageLine(sides, t, previous));
  return lines;
}

// The end: why it stopped. end is the explanation, or {explanation}.
function endLine(end) {
  return el("div", { class: "end" }, typeof end === "string" ? end : end.explanation);
}

// A whole conversation as lines (phone and archive).
function conversationLines(sides, turns, thinking, end) {
  const lines = [];
  let previous = null;
  for (const t of turns) {
    if (!t.text) continue;
    lines.push(...turnLines(sides, t, previous));
    previous = t;
  }
  if (thinking != null && !end) lines.push(typingLine(thinking));
  if (end) lines.push(endLine(end));
  return lines;
}
