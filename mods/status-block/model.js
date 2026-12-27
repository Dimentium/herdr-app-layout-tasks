// The pure parts of the status block: the cats, the settings of a block, the answer of a usage
// script. No imports: the file is tested with node.

// ---- the settings of a block ------------------------------------------------------------------

export const SEGMENTS = 20;
export const DEFAULT_EVERY = 300; // seconds between two reads of a usage script
export const DEFAULT_AFTER_ERROR = 900; // the service may limit the number of requests: wait longer
export const DEFAULT_TIMEOUT = 30;
const MIN_EVERY = 30;
const MIN_AFTER_ERROR = 60;

// The services whose limits the mod can show by itself. `app`: what an agent of the service reports to
// Herdr. `pi`: the name of the provider in Pi. The script is `usage/<service>-usage.sh`.
export const SERVICES = {
  claude: { title: "Claude", app: "claude-code", pi: "anthropic" },
  codex: { title: "Codex", app: "codex", pi: "openai-codex" },
  deepseek: { title: "DeepSeek", app: null, pi: "deepseek" },
};
export const RECENT = 24 * 3600 * 1000; // ms: a service that was not used for longer is not shown
const SEEN_EVERY = 10 * 60 * 1000; // ms: how often the time of an open agent is saved again

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const seconds = (v, fallback, min, max) => (Number.isFinite(v) && v >= min && v <= max ? v : fallback);

// The props of a block (from the layout, with the values of the settings file over them) -> a
// checked setting. Values that are not good are replaced by the default: a block must never fail
// because of a wrong setting.
//   cat:    false | true | "name" (the cat shown first)
//   agents: null (every agent) | ["claude-code", ...] (the `app` of the agents that move the cat)
//   usage:  null | { command: [argv] or null, services: [...], title, every, afterError, timeout, on }
export function blockConfig(props) {
  const p = isObject(props) ? props : {};
  const agents = Array.isArray(p.agents) ? p.agents.filter((a) => typeof a === "string" && a) : null;
  let usage = null;
  if (isObject(p.usage)) {
    const raw = p.usage.command;
    const command = (typeof raw === "string" ? [raw] : Array.isArray(raw) ? raw : []).filter((x) => typeof x === "string" && x);
    const services = (Array.isArray(p.usage.services) ? p.usage.services : []).filter((s) => Object.hasOwn(SERVICES, s));
    if (command.length || services.length) {
      usage = {
        command: command.length ? command : null, // a command of the user goes before the services
        services: command.length ? [] : [...new Set(services)],
        title: typeof p.usage.title === "string" && p.usage.title ? p.usage.title : "Usage",
        every: seconds(p.usage.every, DEFAULT_EVERY, MIN_EVERY, 86400),
        afterError: seconds(p.usage.after_error, DEFAULT_AFTER_ERROR, MIN_AFTER_ERROR, 86400),
        timeout: seconds(p.usage.timeout, DEFAULT_TIMEOUT, 1, 120),
        on: typeof p.usage.on === "string" && p.usage.on ? p.usage.on : null,
      };
    }
  }
  return {
    name: typeof p.name === "string" && p.name ? p.name : "default",
    cat: p.cat === false ? false : typeof p.cat === "string" && p.cat ? p.cat : true,
    agents: agents && agents.length ? agents : null,
    usage,
  };
}

// How many agents work now. `list`: the allowed `app` values, or null for every agent.
export const countWorking = (agents, list) =>
  agents.filter((a) => a.status === "working" && (!list || list.includes(a.app))).length;

// The program to start and its arguments. The first item: "~/x" is under the home folder, a path with
// a "/" that is not absolute is under the folder of the app, a bare name is searched in the PATH.
export function resolveCommand(command, home, app) {
  const [first, ...rest] = command;
  let program = first;
  if (first.startsWith("~/")) program = `${home}/${first.slice(2)}`;
  else if (first.includes("/") && !first.startsWith("/")) program = `${app}/${first}`;
  return [program, rest];
}

// The key of the stored answer of a usage script: the same command shares it.
export const usageKey = (usage) => `status.usage.${usage.on ? `${usage.on}:` : ""}${usage.command.join(" ")}`;
export const serviceKey = (service) => `status.usage.service ${service}`;
export const serviceScript = (service) => `mods/status-block/usage/${service}-usage.sh`;

// ---- the services that are in use ---------------------------------------------------------------

// `seen`: { service: { at, on } } - when Herdr last had an open agent of the service, and on which
// machine (null: this computer, which goes first). Returns the same object when nothing is worth saving.
export function seenNow(seen, agents, now) {
  let next = seen;
  for (const [service, { app }] of Object.entries(SERVICES)) {
    const open = app ? agents.filter((a) => a.app === app) : [];
    if (!open.length) continue;
    const machines = open.map((a) => (a.address.includes("/") ? a.address.slice(0, a.address.indexOf("/")) : null));
    const on = machines.includes(null) ? null : machines[0];
    const old = seen[service];
    if (old && old.on === on && now - old.at < SEEN_EVERY) continue;
    next = { ...next, [service]: { at: now, on } };
  }
  return next;
}

// The output of `pi-providers.sh` -> { provider: ms of its last answer }.
export function parseProviders(text) {
  const last = {};
  for (const line of text.split("\n").filter(Boolean)) {
    for (const [name, time] of Object.entries(JSON.parse(line))) last[name] = Math.max(last[name] ?? 0, Date.parse(time) || 0);
  }
  return last;
}

// Was the service used in the last 24 hours, in Herdr or in Pi?
export const inUse = (service, seen, providers, now) =>
  now - Math.max(seen[service]?.at ?? 0, providers[SERVICES[service].pi] ?? 0) < RECENT;

// Where to ask, in turn: the machine of the agent, which keeps its login valid, then this computer.
export const placesOf = (on) => (on ? [on, null] : [null]);

// ---- the answer of a usage script -------------------------------------------------------------

// The text on stdout -> [{ label, used, limit, left, exponent, unit, period: { start, end } | null }].
// A meter has `used` and `limit` (a bar) or `left` (a text); the others are null. The answer is either
// { "meters": [...] } or one meter as an object. Throws an Error with the reason.
export function parseUsage(text) {
  let data;
  try { data = JSON.parse(text); } catch { throw new Error("the answer is not JSON"); }
  const list = isObject(data) && Array.isArray(data.meters) ? data.meters : isObject(data) ? [data] : null;
  if (!list) throw new Error("no meters in the answer");
  return list.map((m, i) => {
    const text = isObject(m) && Number.isFinite(m.left);
    if (!text && (!isObject(m) || !Number.isFinite(m.used) || !Number.isFinite(m.limit) || m.limit <= 0 || m.used < 0)) {
      throw new Error(`meter ${i + 1}: "used" and "limit" must be numbers and "limit" above 0, or "left" a number`);
    }
    const unit = m.unit ?? m.currency;
    const start = Date.parse(m.period?.start);
    const end = Date.parse(m.period?.end);
    return {
      label: typeof m.label === "string" && m.label ? m.label.slice(0, 40) : null,
      used: text ? null : m.used,
      limit: text ? null : m.limit,
      left: text ? m.left : null,
      exponent: Number.isInteger(m.exponent) && m.exponent >= 0 && m.exponent <= 6 ? m.exponent : 0,
      unit: typeof unit === "string" ? unit.slice(0, 12) : "",
      period: Number.isFinite(start) && Number.isFinite(end) && end > start ? { start, end } : null,
    };
  });
}

// Is a read of the script due? `kept`: the stored value { at, meters, error, pending } of the command.
// A block that starts a read writes `pending` first, so a copy that starts later (a reload of the mod, a
// second block with the same command) waits and does not ask again; a claim older than the timeout
// is dead (its copy was stopped) and is ignored.
export function readDue(kept, now, usage) {
  const pending = Number(kept?.pending);
  if (pending && now - pending < (usage.timeout + 10) * 1000) return false;
  return now - (Number(kept?.at) || 0) >= (kept?.error ? usage.afterError : usage.every) * 1000;
}

// Runs the script of a block and returns its meters. `run` is the `exec` of the app:
// run(program, args, { timeout, on? }) -> { code, stdout, stderr }; it rejects when the program can
// not start. Throws an Error with the reason for every failure; the caller keeps its last numbers.
export async function readUsage(run, usage, home, app) {
  const [program, args] = resolveCommand(usage.command, home, app);
  let r;
  try {
    r = await run(program, args, { timeout: usage.timeout * 1000, ...(usage.on ? { on: usage.on } : {}) });
  } catch (e) {
    throw new Error(`can not start: ${String(e?.message ?? e).slice(0, 120)}`);
  }
  if (r.code !== 0) throw new Error(String(r.stderr ?? "").trim().split("\n").pop() || (r.code === null ? "timeout" : `exit ${r.code}`));
  return parseUsage(String(r.stdout ?? ""));
}

// The limits of a service from the first place that answers. `load(path)`: the text of a file of the
// app; another machine gets the script as an argument, so it needs no copy of this repository. When no
// place answers, the error is the one of the first: there the agent is.
export async function readService(run, load, service, usage, on, home, app) {
  const script = serviceScript(service);
  let failure = null;
  for (const place of placesOf(on)) {
    try {
      const command = place ? ["sh", "-c", await load(script), script] : [script];
      return await readUsage(run, { ...usage, command, on: place }, home, app);
    } catch (e) {
      failure ??= place ? new Error(`${place}: ${e.message}`) : e;
    }
  }
  throw failure;
}

export const share = (used, limit) => (limit > 0 ? Math.max(0, used / limit) : 0);

// The part of the period that has passed (0 to 1); null without a period.
export const elapsed = (period, now) => (period ? Math.min(1, Math.max(0, (now - period.start) / (period.end - period.start))) : null);

// "3d 4h", "2h 5m", "7m": the time to the end of a period; null when it is over.
export function timeLeft(period, now) {
  if (!period) return null;
  const min = Math.floor((period.end - now) / 60000);
  if (min < 1) return null;
  if (min >= 2880) return `${Math.floor(min / 1440)}d`;
  if (min >= 1440) return `${Math.floor(min / 1440)}d ${Math.floor((min % 1440) / 60)}h`;
  if (min >= 60) return `${Math.floor(min / 60)}h ${min % 60}m`;
  return `${min}m`;
}

// A number of a meter for the screen: "$6.43", "310 EUR", "75%". The exponent moves the decimal point.
export function withUnit(value, exponent, unit) {
  const v = Math.abs(value / 10 ** exponent);
  const text = v >= 100 || unit === "%" ? v.toFixed(0) : exponent ? v.toFixed(Math.min(2, exponent)) : String(+v.toFixed(1));
  const sign = value < 0 ? "-" : "";
  if (unit === "USD") return `${sign}$${text}`;
  return `${sign}${text}${unit === "%" ? "%" : unit ? ` ${unit}` : ""}`;
}

// The time to `end` in a few characters: "59m", "1h52", "28h", "6d"; null when it is over.
export function shortLeft(end, now) {
  const min = Math.floor((end - now) / 60000);
  if (min < 1) return null;
  if (min < 60) return `${min}m`;
  if (min < 600) return `${Math.floor(min / 60)}h${String(min % 60).padStart(2, "0")}`;
  return min < 2880 ? `${Math.floor(min / 60)}h` : `${Math.floor(min / 1440)}d`;
}

// A moment on the clock of this computer: "16:50", on another day "Mon 04:00".
export function clock(ms, now) {
  const d = new Date(ms);
  const time = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const today = d.toDateString() === new Date(now).toDateString();
  return today ? time : `${["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getDay()]} ${time}`;
}

// What a text meter shows: { left, time, level }. A window that is over is full again. `level`: "low" from
// 25% down, "out" from 10% down (the levels at which the usage service of Claude warns), else null.
export function leftOf(m, now) {
  const over = m.unit === "%" && Boolean(m.period) && m.period.end <= now;
  const left = over ? 100 : m.left;
  return {
    left: withUnit(left, m.exponent, m.unit),
    time: m.period && !over ? shortLeft(m.period.end, now) : null,
    level: m.unit !== "%" ? null : left <= 10 ? "out" : left <= 25 ? "low" : null,
  };
}

// The tooltip of a source { title, meters, error, good }.
export function describe({ title, meters, error, good }, now) {
  const parts = (meters ?? []).map((m) => {
    const name = m.label ? `${m.label}: ` : "";
    if (!Number.isFinite(m.left)) {
      return `${name}${withUnit(m.used, m.exponent, m.unit)} of ${withUnit(m.limit, m.exponent, m.unit)} used. The taller segment is the time that has passed`;
    }
    const { left, time } = leftOf(m, now);
    return `${name}${left} left${time ? `, full again ${clock(m.period.end, now)}` : ""}`;
  });
  if (error) parts.push(good ? `old, read ${clock(good, now)}: ${error}` : error);
  return `${title} · ${parts.join(" · ") || "reading"}`;
}

// ---- the cats ---------------------------------------------------------------------------------

// The frames of a cat of the status block. A cat must have the first three; the others make the
// taps richer: `left2` / `right2` are the moment of the hit of that paw, `both` and `both2` are
// both paws down and their hit, `rest` is the cat at rest (both paws down, the eyes open).
export const CAT_FRAMES = ["up", "left", "right"];
export const CAT_MORE = ["left2", "right2", "both", "both2", "rest"];

// What to show: { frames: the frames in turn, cycle: the time of one round of them in ms }.
// `working`: how many agents work now. The four modes, their frames and their times are those of
// the widget that the pixel cats come from (there the typing speed chooses the mode): nobody - the
// cat rests and blinks (10 s); one - it lifts a paw now and then (2 s); two - the paws in turn
// (0.5 s); three and more - both paws (0.2 s). A cat without `both` holds its paws up between the
// taps, and without `rest` it rests so.
export function catSteps(cat, working) {
  const hit = (side) => (cat[`${side}2`] ? `${side}2` : side);
  const low = cat.both ? "both" : "up";
  if (!working) return cat.rest ? { frames: ["rest", "rest", "rest", low === "both" ? "both" : "rest"], cycle: 10000 } : { frames: ["up"], cycle: 10000 };
  if (working === 1) return { frames: ["left", low, low, "right", low, low, "left", low, low], cycle: 2000 };
  if (working === 2 || !cat.both) return { frames: [hit("left"), "left", "up", hit("right"), "right", "up"], cycle: 500 };
  return { frames: [cat.both2 ? "both2" : "both", "both", "up", "up"], cycle: 200 };
}

// The frame of this moment.
export function catFrame(cat, working, now) {
  const { frames, cycle } = catSteps(cat, working);
  return frames[Math.floor(((now % cycle) / cycle) * frames.length)];
}

export const CAT_META = "cat.json";
export const CAT_SIZE = { width: 60, height: 40 };

// The size of a cat from the text of its `cat.json`; the usual size when the text is not good.
export function catSize(text) {
  try {
    const { width, height } = JSON.parse(text);
    const ok = (n, max) => Number.isFinite(n) && n >= 16 && n <= max;
    if (ok(width, 160) && ok(height, 80)) return { width, height };
  } catch { /* not JSON */ }
  return CAT_SIZE;
}

// The output of `find` (paths under the folder of the app) -> { name: { up, left, right } }.
export function catsOf(paths, roots) {
  const cats = {};
  for (const root of roots) {
    const found = {};
    for (const path of paths) {
      if (!path.startsWith(`${root}/`)) continue;
      const [name, file, more] = path.slice(root.length + 1).split("/");
      // `cat.json`: the settings of the cat, { width, height } - the size it is drawn at.
      if (more === undefined && file === CAT_META) { (found[name] ??= {}).meta = path; continue; }
      const dot = file?.lastIndexOf(".") ?? -1;
      if (more !== undefined || dot <= 0 || !(CAT_FRAMES.includes(file.slice(0, dot)) || CAT_MORE.includes(file.slice(0, dot)))) continue;
      (found[name] ??= {})[file.slice(0, dot)] = path;
    }
    for (const [name, frames] of Object.entries(found)) if (CAT_FRAMES.every((f) => frames[f])) cats[name] = frames;
  }
  return cats;
}
