// The status block: a cat and the usage of the accounts. It is a block of its own in the layout, so a new
// frame of the cat draws only this block again and not the column (measured on 2026-12-15: the
// column drawn again at every frame cost 6 to 13 points of processor).
import { div, image, svg } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { agents, appHome, checking, exec, home, readTextFile, setShared, shared, window } from "herdr";
import {
  CAT_FRAMES, CAT_SIZE, SEGMENTS, SERVICES, blockConfig, catFrame, catSize, catsOf, countWorking, describe,
  elapsed, inUse, leftOf, parseProviders, readDue, readService, readUsage, seenNow, serviceKey, share, timeLeft,
  usageKey, withUnit,
} from "./model.js";
import { FILE, blockSettings, parseSettings } from "./settings-core.js";

const BEAT = 25; // ms: how often the frame of the cat is looked at (the shortest frame is 50 ms)
const SETTINGS_EVERY = 5000; // how often the settings file is read again

// The cats. A cat is a folder with the frames `up`, `left`, `right` (more frames are optional, see
// `catSteps` of the model). The cats of the mod are in `mods/status-block/cats`, the cats of the user
// in `cats` of the folder of the app; a cat of the user replaces a cat of the mod with the same name.
const CAT_ROOTS = ["mods/status-block/cats", "cats"];
const CAT_DEFAULT = "pixel-right";
// shared: { cats, sizes } - the cats found at the last read of the folders. A new copy of the block
// draws the chosen cat at once with it.
const CATS_KEY = "status.cats";
// shared: { service: { at, on } } - when and where an agent of each service was last open in Herdr
const SEEN_KEY = "status.seen";
const PROVIDERS = "mods/status-block/usage/pi-providers.sh";
const COLUMNS = [62, 46]; // px: the columns of a text row, the first and the second window
const catKey = (name) => `status.cat.${name}`; // shared: the name of the cat chosen in the block `name`

export class Block {
  constructor(cx, props) {
    this.props = props;
    this.name = blockConfig(props).name; // the name is not taken from the settings file: it finds the section
    this.cfg = blockConfig(props);
    this.fileText = null;
    this.fileError = null;
    this.fileAt = 0;
    this.reading = false;
    this.working = 0; // how many agents work now
    this.providers = {}; // provider -> when Pi last used it
    this.lookedAt = 0;
    this.looking = false;
    this.makeSources();
    this.cats = { [CAT_DEFAULT]: Object.fromEntries(CAT_FRAMES.map((f) => [f, `mods/status-block/cats/${CAT_DEFAULT}/${f}.svg`])) };
    this.sizes = {}; // cat -> { width, height } of its cat.json
    const known = shared(CATS_KEY);
    if (known?.cats && Object.values(known.cats).every((c) => CAT_FRAMES.every((f) => typeof c?.[f] === "string")) && Object.keys(known.cats).length) {
      this.cats = known.cats;
      this.sizes = known.sizes ?? {};
    }
    this.listed = false;
    if (checking()) return;
    cx.timer.every(250, (cx) => { if (window()?.visible) this.tick(cx); });
    cx.timer.every(BEAT, (cx) => { if (window()?.visible) this.beat(cx); });
  }

  // ---- the settings file ----

  readSettings(cx) {
    this.fileAt = Date.now();
    cx.spawn(async (cx) => {
      let text = null;
      try { text = await readTextFile(`${appHome()}/${FILE}`); } catch { /* no file: the props of the layout */ }
      if (text === this.fileText) return;
      this.fileText = text;
      const { value, error } = parseSettings(text);
      this.fileError = error;
      if (!error) {
        this.cfg = blockConfig({ ...this.props, ...blockSettings(value, this.name), name: this.name });
        this.makeSources();
      }
      cx.notify();
    });
  }

  // Where the numbers come from: the command of the user, or a script for each service.
  makeSources() {
    const u = this.cfg.usage;
    const source = (key, title, service) => this.takeStored({ key, title, service, reading: false });
    this.sources = !u ? [] : u.command ? [source(usageKey(u), u.title, null)]
      : u.services.map((s) => source(serviceKey(s), SERVICES[s].title, s));
  }

  // Takes the stored answer of a source (blocks with the same source share it). `good`: the time of the
  // last answer that was not an error; its numbers stay.
  takeStored(s) {
    const kept = shared(s.key);
    s.meters = Array.isArray(kept?.meters) ? kept.meters : null;
    s.error = typeof kept?.error === "string" ? kept.error : null;
    s.good = Number(kept?.good) || 0;
    s.readAt = Number(kept?.at) || 0;
    return s;
  }

  seen() { return shared(SEEN_KEY) ?? {}; }

  // A service without limits (an empty list) and one that nobody uses have no row and are not asked.
  active(s) { return !s.service || inUse(s.service, this.seen(), this.providers, Date.now()); }
  shown(s) { return this.active(s) && !(s.meters && !s.meters.length && !s.error); }

  // ---- the cats ----

  // Reads the cats that are there. `then`: called with the names after the read.
  list(cx, then) {
    cx.spawn(async (cx) => {
      try {
        const root = appHome();
        const r = await exec("find", [...CAT_ROOTS, "-mindepth", "2", "-maxdepth", "2", "-type", "f"], { cwd: root, timeout: 10_000 });
        const cats = catsOf(r.stdout.split("\n").filter(Boolean), CAT_ROOTS); // a root that is not there: its error is not a failure
        if (Object.keys(cats).length) {
          const sizes = {};
          for (const [name, frames] of Object.entries(cats)) {
            if (frames.meta) sizes[name] = catSize((await readTextFile(`${root}/${frames.meta}`)) ?? "");
          }
          this.cats = cats;
          this.sizes = sizes;
          const now = { cats, sizes };
          if (JSON.stringify(shared(CATS_KEY)) !== JSON.stringify(now)) setShared(CATS_KEY, now);
        }
      } catch { /* the cats known before stay */ }
      then?.(Object.keys(this.cats).sort());
      cx.notify();
    });
  }

  chosen() {
    const own = shared(catKey(this.name));
    const first = typeof this.cfg.cat === "string" ? this.cfg.cat : null;
    return [own, first, CAT_DEFAULT].find((n) => n && this.cats[n]) ?? Object.keys(this.cats).sort()[0];
  }

  // A click on the cat: the next cat. The folders are read again, so a new cat is found.
  nextCat(cx) {
    this.wanted = false;
    const now = this.chosen();
    this.list(cx, (names) => setShared(catKey(this.name), names[(names.indexOf(now) + 1) % names.length]));
  }

  // The fast timer: draws again only when the frame of the cat changed.
  beat(cx) {
    if (this.cfg.cat && this.frame() !== this.drawn) cx.notify();
  }

  frame() {
    return catFrame(this.cats[this.chosen()], this.working, Date.now());
  }

  // ---- the slow timer ----

  tick(cx) {
    const working = countWorking(agents(), this.cfg.agents);
    if (working !== this.working) cx.notify();
    this.working = working;
    if (this.wanted) this.nextCat(cx);
    if (checking()) return;
    if (!this.listed) { this.listed = true; this.list(cx); }
    if (Date.now() - this.fileAt >= SETTINGS_EVERY) this.readSettings(cx);
    if (this.cfg.usage?.services.length) this.lookForUse(cx);
    for (const s of this.sources) if (this.active(s)) this.poll(cx, s);
  }

  // Which services are in use: from the agents in Herdr, and for Pi from the files of its sessions.
  lookForUse(cx) {
    const now = Date.now();
    const seen = this.seen();
    const next = seenNow(seen, agents(), now);
    if (next !== seen) setShared(SEEN_KEY, next);
    if (this.looking || now - this.lookedAt < this.cfg.usage.every * 1000) return;
    this.looking = true;
    this.lookedAt = now;
    cx.spawn(async (cx) => {
      try {
        this.providers = parseProviders((await exec(`${appHome()}/${PROVIDERS}`, [], { timeout: 20_000 })).stdout);
      } catch { /* the providers known before stay */ }
      this.looking = false;
      cx.notify();
    });
  }

  poll(cx, s) {
    const u = this.cfg.usage;
    if (s.reading) return;
    // Another block with the same source may have asked already: the stored value decides.
    const kept = shared(s.key) ?? null;
    if (Number(kept?.at) > s.readAt) { this.takeStored(s); cx.notify(); }
    if (!readDue(kept, Date.now(), u)) return;
    s.reading = true;
    const asked = Date.now();
    s.readAt = asked;
    const save = (more) => setShared(s.key, { meters: s.meters, error: s.error, good: s.good, ...more });
    save({ at: Number(kept?.at) || 0, pending: asked }); // the claim
    cx.spawn(async (cx) => {
      try {
        const meters = s.service
          ? await readService(exec, (path) => readTextFile(`${appHome()}/${path}`), s.service, u, this.seen()[s.service]?.on, home(), appHome())
          : await readUsage(exec, u, home(), appHome());
        if (!s.service && !meters.length) throw new Error("no meters in the answer");
        s.meters = meters;
        s.error = null;
        s.good = asked;
      } catch (e) {
        s.error = String(e?.message ?? e).slice(0, 200); // the last good numbers stay
      }
      s.reading = false;
      save({ at: asked });
      cx.notify();
    });
  }

  // ---- the drawing ----

  cat(t) {
    const name = this.chosen();
    const { width, height } = this.sizes[name] ?? CAT_SIZE;
    this.drawn = this.frame();
    const path = this.cats[name][this.drawn];
    const picture = path.endsWith(".svg")
      ? svg(path).w(width).h(height).text_color(t.muted) // one color in every mode, as on the 1-bit display of the widget
      : image(path).w(width).h(height).rounded(4);
    return div().id("status-cat").flex_none().cursor_pointer().tooltip(`Cat: ${name}. Click: the next cat`)
      .on_click(() => { this.wanted = true; }).child(picture); // done by the next tick, which can start a read
  }

  // A bar: the use against a limit. `alone`: there is room for a line under it; else what is left takes
  // the place of the percentage, which the bar shows too.
  bar(t, title, m, alone) {
    const now = Date.now();
    const part = share(m.used, m.limit);
    const passed = elapsed(m.period, now);
    const ahead = passed !== null && part > passed; // the use goes faster than the time
    const ink = ahead ? t.blocked : t.accent;
    const filled = Math.min(SEGMENTS, Math.round(part * SEGMENTS));
    const marker = passed === null ? -1 : Math.min(SEGMENTS - 1, Math.floor(passed * SEGMENTS));
    const time = timeLeft(m.period, now);
    const rest = m.limit - m.used;
    const detail = `${withUnit(Math.abs(rest), m.exponent, m.unit)} ${rest < 0 ? "over" : "left"}${time ? ` · ${time}` : ""}`;
    return v_flex().min_w(0).gap(5)
      .child(h_flex().items_center()
        .child(div().flex_1().min_w(0).truncate().text_size(11.5).text_color(t.muted).child(m.label ?? title))
        .child(div().flex_none().text_size(11.5).font_semibold().text_color(ink).child(alone ? `${Math.round(part * 100)}%` : detail)))
      .child(h_flex().h(6).gap(1).items_center().children(Array.from({ length: SEGMENTS }, (_, i) =>
        // The segment of the time that has passed is taller: left of it the period is over.
        div().flex_1().h(i === marker ? 6 : 4).rounded(1).bg(i < filled ? ink : t.hover))))
      .when(alone, (el) => el.child(div().truncate().text_size(10.5).text_color(t.dim).child(detail)));
  }

  // A row of text: what is left of each window and the time until it is full again, or a balance. Old
  // numbers are dim.
  textRow(t, title, meters, old) {
    const now = Date.now();
    const cell = (m, i) => {
      const { left, time, level } = leftOf(m, now);
      const ink = old ? t.dim : level === "out" ? t.blocked : level === "low" ? t.ansi3 : t.foreground;
      return h_flex().flex_none().w(meters.length === 1 ? COLUMNS[0] + COLUMNS[1] : COLUMNS[i] ?? COLUMNS[1]).gap(4)
        .child(div().flex_none().font_semibold().text_color(ink).child(left))
        .when(Boolean(time), (el) => el.child(div().flex_none().text_color(t.dim).child(time)));
    };
    return h_flex().items_center().text_size(11.5)
      .child(div().flex_1().min_w(0).truncate().text_color(t.muted).child(title))
      .children(meters.map(cell));
  }

  // The rows of a source: its text meters share one row, each bar has its own.
  rows(t, s, alone) {
    if (!s.meters?.length) return [div().truncate().text_size(11.5).text_color(t.dim).child(s.error ? `${s.title}: no data` : `${s.title}: …`)];
    const texts = s.meters.filter((m) => Number.isFinite(m.left));
    const bars = s.meters.filter((m) => !Number.isFinite(m.left)).map((m) => this.bar(t, s.title, m, alone));
    return texts.length ? [...bars, this.textRow(t, s.title, texts, Boolean(s.error))] : bars;
  }

  usage(t) {
    const shown = this.sources.filter((s) => this.shown(s));
    // The block is 72 px high: three rows fit, one of them a bar, when they stand close.
    const bars = shown.flatMap((s) => s.meters ?? []).filter((m) => !Number.isFinite(m.left)).length;
    const count = bars + shown.filter((s) => !s.meters?.length || s.meters.some((m) => Number.isFinite(m.left))).length;
    const gap = count > 2 ? 2 : 6;
    return v_flex().flex_1().min_w(0).gap(gap).children(shown.map((s) =>
      v_flex().id(`usage-${s.key}`).min_w(0).gap(gap)
        .when(!this.fileError, (el) => el.tooltip(describe(s, Date.now())))
        .children(this.rows(t, s, count === 1))));
  }

  render(t) {
    const u = this.cfg.usage;
    // A big cat gets the room of the side fields (a design choice): only for it.
    const big = this.cfg.cat && (this.sizes[this.chosen()] ?? CAT_SIZE).width > CAT_SIZE.width;
    return h_flex().id("status-block").size_full().px(big ? 4 : 16).gap(big ? 6 : 10).items_center()
      .child(div().absolute().top(0).left(8).right(8).h(1).bg(t.border)).relative()
      .when(Boolean(this.cfg.cat), (el) => el.child(this.cat(t)))
      .when(Boolean(u), (el) => el.child(div().id("status-usage").flex_1().min_w(0)
        .when(Boolean(this.fileError), (e) => e.tooltip(`Settings file: ${this.fileError}`)).child(this.usage(t))));
  }
}
