// The usage scripts: how the block reads a script that works, fails, is missing or is slow
// (fake scripts), and the bundled scripts with a fake `security`, `curl` and `codex`.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { blockConfig, parseProviders, readService, readUsage, serviceScript } from "../mods/status-block/model.js";

const dir = mkdtempSync(join(tmpdir(), "usage-test-"));
const script = (name, body) => {
  const path = join(dir, name);
  writeFileSync(path, `#!/bin/sh\n${body}\n`);
  chmodSync(path, 0o755);
  return path;
};
// The same contract as the `exec` of the app: a result for a program that ran, a rejection for one that
// can not start, `code: null` for one that was killed by the timeout.
const run = (program, args, { timeout, env } = {}) => new Promise((resolve, reject) => {
  execFile(program, args, { timeout, env: env ?? process.env }, (err, stdout, stderr) => {
    if (err && err.code === "ENOENT") return reject(err);
    if (err && err.killed) return resolve({ code: null, stdout, stderr });
    resolve({ code: err ? err.code : 0, stdout, stderr });
  });
});
const usage = (command, extra = {}) => blockConfig({ usage: { command, ...extra } }).usage;
const fails = (promise, pattern) => assert.rejects(promise, (e) => pattern.test(e.message));

// a script that works
const good = script("good.sh", `echo '{"meters":[{"label":"5 hours","used":3,"limit":10}]}'`);
assert.deepEqual((await readUsage(run, usage([good]), "/h", "/app")).map((m) => m.label), ["5 hours"]);
// the arguments are passed on
const args = script("args.sh", `printf '{"used":%s,"limit":%s}\\n' "$1" "$2"`);
assert.equal((await readUsage(run, usage([args, "4", "9"]), "/h", "/app"))[0].limit, 9);
// failing scripts: the reason is the last line of stderr
await fails(readUsage(run, usage([script("bad.sh", `echo "first" >&2; echo "token expired" >&2; exit 1`)]), "/h", "/app"), /^token expired$/);
await fails(readUsage(run, usage([script("silent.sh", `exit 3`)]), "/h", "/app"), /^exit 3$/);
// missing script, no program
await fails(readUsage(run, usage([join(dir, "missing.sh")]), "/h", "/app"), /^can not start/);
// a script that is not executable
writeFileSync(join(dir, "plain.sh"), "echo hi\n");
await fails(readUsage(run, usage([join(dir, "plain.sh")]), "/h", "/app"), /^can not start|^exit/);
// slow: killed at the timeout (1 s is the least the setting gives)
const t0 = Date.now();
await fails(readUsage(run, usage([script("slow.sh", `sleep 5`)], { timeout: 1 }), "/h", "/app"), /^timeout$/);
assert.ok(Date.now() - t0 < 4000, "the slow script was not stopped");
// output that is not the contract
await fails(readUsage(run, usage([script("text.sh", `echo hello`)]), "/h", "/app"), /not JSON/);
await fails(readUsage(run, usage([script("empty.sh", `true`)]), "/h", "/app"), /not JSON/);
await fails(readUsage(run, usage([script("nolimit.sh", `echo '{"used":1,"limit":0}'`)]), "/h", "/app"), /limit/);
// relative path with a "/": under the folder of the app; "~/": under the home folder
mkdirSync(join(dir, "app", "rel"), { recursive: true });
mkdirSync(join(dir, "home"));
for (const [where, command] of [[join(dir, "app", "rel", "u.sh"), "rel/u.sh"], [join(dir, "home", "u.sh"), "~/u.sh"]]) {
  writeFileSync(where, `#!/bin/sh\necho '{"used":1,"limit":2}'\n`);
  chmodSync(where, 0o755);
  assert.equal((await readUsage(run, usage([command]), join(dir, "home"), join(dir, "app")))[0].limit, 2);
}
console.log("block reads of fake scripts passed");

// ---- a service: the machine of the agent first, then this computer ----
{
  const calls = [];
  const u = blockConfig({ usage: { services: ["claude"] } }).usage;
  const load = async (path) => `text of ${path}`;
  const answers = (map) => async (program, a, { on = null }) => {
    calls.push([on, program, ...a]);
    const left = map[on ?? "here"];
    return left === undefined ? { code: 1, stdout: "", stderr: `no login on ${on ?? "here"}\n` } : { code: 0, stdout: `{"left":${left}}`, stderr: "" };
  };
  const path = serviceScript("claude");
  assert.equal((await readService(answers({ here: 7 }), load, "claude", u, null, "/h", "/app"))[0].left, 7);
  assert.deepEqual(calls.splice(0), [[null, `/app/${path}`]]);
  assert.equal((await readService(answers({ lin: 5, here: 7 }), load, "claude", u, "lin", "/h", "/app"))[0].left, 5);
  assert.deepEqual(calls.splice(0), [["lin", "sh", "-c", `text of ${path}`, path]]);
  assert.equal((await readService(answers({ here: 7 }), load, "claude", u, "lin", "/h", "/app"))[0].left, 7);
  await fails(readService(answers({}), load, "claude", u, "lin", "/h", "/app"), /^lin: no login on lin$/);
  await fails(readService(answers({}), load, "claude", u, null, "/h", "/app"), /^no login on here$/);
}
console.log("service places passed");

// ---- the Claude script, with a fake security and a fake curl ----
const claude = fileURLToPath(new URL("../mods/status-block/usage/claude-usage.sh", import.meta.url));
const fake = (sec, curl) => {
  const bin = mkdtempSync(join(dir, "bin-"));
  writeFileSync(join(bin, "security"), `#!/bin/sh\n${sec}\n`); chmodSync(join(bin, "security"), 0o755);
  writeFileSync(join(bin, "curl"), `#!/bin/sh\ncat >/dev/null\n${curl}\n`); chmodSync(join(bin, "curl"), 0o755);
  return { PATH: `${bin}:${process.env.PATH}`, CLAUDE_USAGE_SECURITY: join(bin, "security"), HOME: dir };
};
const creds = `echo '{"claudeAiOauth":{"accessToken":"SECRET-TOKEN-VALUE"}}'`;
const body = `{"spend":{"used":{"amount_minor":1234,"exponent":2,"currency":"EUR"},"limit":{"amount_minor":5000}}}`;
const claudeRun = (env, ...a) => run(claude, a, { timeout: 20000, env });

let r = await claudeRun(fake(creds, `printf '%s\\n200\\n' '${body}'`));
assert.equal(r.code, 0, r.stderr);
const [got, ...others] = JSON.parse(r.stdout).meters;
assert.equal(others.length, 0);
assert.deepEqual([got.used, got.limit, got.exponent, got.unit], [1234, 5000, 2, "EUR"]);
assert.ok(Date.parse(got.period.end) > Date.parse(got.period.start));
assert.ok(Date.parse(got.period.start) <= Date.now() && Date.now() < Date.parse(got.period.end));
assert.match(got.period.start, /-01T00:00:00Z$/);
assert.doesNotMatch(r.stdout + r.stderr, /SECRET-TOKEN-VALUE/);
// the old form of the answer (extra_usage) is still read
r = await claudeRun(fake(creds, `printf '%s\\n200\\n' '{"extra_usage":{"used_credits":10,"monthly_limit":100,"currency":"USD"}}'`));
assert.equal(JSON.parse(r.stdout).meters[0].limit, 100);
// a subscription: what is left of the two windows; one that has not begun has no period
const plan = `{"five_hour":{"utilization":20.0,"resets_at":"2026-12-27T15:50:00.123+00:00"},"seven_day":{"utilization":59,"resets_at":null},"spend":{"used":{"amount_minor":0},"limit":null},"extra_usage":{"monthly_limit":null}}`;
r = await claudeRun(fake(creds, `printf '%s\\n200\\n' '${plan}'`));
assert.deepEqual(JSON.parse(r.stdout).meters, [
  { label: "5h", left: 80, unit: "%", period: { start: "2026-12-27T10:50:00Z", end: "2026-12-27T15:50:00Z" } },
  { label: "7d", left: 41, unit: "%" },
], r.stderr);
// which login: the first that is still valid; one that is named has no other behind it
{
  const old = `echo '{"claudeAiOauth":{"accessToken":"OLD","expiresAt":1000}}'`;
  const token = join(dir, "token");
  const env = fake(old, `true`);
  writeFileSync(join(env.PATH.split(":")[0], "curl"), `#!/bin/sh\ncat > ${token}\nprintf '%s\\n200\\n' '${plan}'\n`);
  env.HOME = mkdtempSync(join(dir, "home-"));
  assert.match((await claudeRun(env)).stderr, /no valid login/);
  mkdirSync(join(env.HOME, ".pi/agent"), { recursive: true });
  writeFileSync(join(env.HOME, ".pi/agent/auth.json"), `{"anthropic":{"type":"oauth","access":"OF-PI","expires":${Date.now() + 60000}}}`);
  assert.equal((await claudeRun(env)).code, 0);
  assert.match(readFileSync(token, "utf8"), /Bearer OF-PI"/);
  mkdirSync(join(env.HOME, ".claude"));
  writeFileSync(join(env.HOME, ".claude/.credentials.json"), `{"claudeAiOauth":{"accessToken":"OF-FILE","expiresAt":${Date.now() + 60000}}}`);
  await claudeRun(env);
  assert.match(readFileSync(token, "utf8"), /Bearer OF-FILE"/);
  assert.match((await claudeRun(env, "Second-account")).stderr, /no valid login/);
}
// the name of the record: the argument, then the variable
const seen = join(dir, "seen");
const record = fake(`echo "$@" > ${seen}; ${creds}`, `printf '%s\\n200\\n' '${body}'`);
await claudeRun(record, "Second-account");
assert.match((await run("cat", [seen])).stdout, /-s Second-account /);
await claudeRun({ ...record, CLAUDE_KEYCHAIN_SERVICE: "From-variable" });
assert.match((await run("cat", [seen])).stdout, /-s From-variable /);
// every failure: exit 1, a reason, no token
const cases = [
  [fake(`exit 44`, `true`), /no valid login/],
  [fake(`echo '{}'`, `true`), /no valid login/],
  [fake(creds, `exit 6`), /request failed/],
  [fake(creds, `printf '\\n401\\n'`), /token expired/],
  [fake(creds, `printf 'x\\n429\\n'`), /HTTP 429/],
  [fake(creds, `printf '%s\\n200\\n' '{"spend":{}}'`), /no limit in the answer/],
];
for (const [env, pattern] of cases) {
  r = await claudeRun(env);
  assert.equal(r.code, 1, `${pattern}: ${r.stdout}`);
  assert.match(r.stderr, pattern);
  assert.doesNotMatch(r.stdout + r.stderr, /SECRET-TOKEN-VALUE/);
}
assert.match((await claudeRun(fake(`exit 44`, `true`), "Second-account")).stderr, /credentials not found.*Second-account/);
console.log("claude script passed");

// ---- the scripts for Codex, DeepSeek and the providers of Pi ----
const bundled = (name) => fileURLToPath(new URL(`../mods/status-block/usage/${name}`, import.meta.url));
{
  // like the real one, the fake Codex answers only while its input is open
  const codex = (answer) => {
    const bin = mkdtempSync(join(dir, "bin-"));
    writeFileSync(join(bin, "codex"), `#!/bin/sh\nread a; read b; read c\necho '{"id":1,"result":{}}'\nsleep 0.3\n${answer}\ncat >/dev/null\n`);
    chmodSync(join(bin, "codex"), 0o755);
    return run(bundled("codex-usage.sh"), [], { timeout: 30000, env: { PATH: `${bin}:${process.env.PATH}`, HOME: dir } });
  };
  const reset = Date.parse("2026-12-27T16:43:18Z") / 1000;
  let c = await codex(`echo '{"id":2,"result":{"rateLimits":{"primary":{"usedPercent":21,"windowDurationMins":300,"resetsAt":${reset}},"secondary":{"usedPercent":13,"windowDurationMins":10080,"resetsAt":null}}}}'`);
  assert.deepEqual(JSON.parse(c.stdout).meters, [
    { label: "5h", left: 79, unit: "%", period: { start: "2026-12-27T11:43:18Z", end: "2026-12-27T16:43:18Z" } },
    { label: "7d", left: 87, unit: "%" },
  ], c.stderr);
  c = await codex(`echo '{"error":{"message":"chatgpt authentication required to read rate limits"},"id":2}'`);
  assert.deepEqual(JSON.parse(c.stdout), { meters: [] }); // an API key has no windows
  c = await codex(`echo '{"error":{"message":"no network"},"id":2}'`);
  assert.deepEqual([c.code, c.stderr], [1, "codex: no network\n"]);
  c = await codex(`exit 1`);
  assert.deepEqual([c.code, c.stderr], [1, "no answer from codex app-server\n"]);
}
{
  const env = fake(`true`, `printf '%s\\n200\\n' '{"balance_infos":[{"currency":"USD","total_balance":"6.43"}]}'`);
  env.HOME = mkdtempSync(join(dir, "home-"));
  const ask = () => run(bundled("deepseek-usage.sh"), [], { timeout: 20000, env });
  assert.match((await ask()).stderr, /no DeepSeek key/);
  mkdirSync(join(env.HOME, ".pi/agent/sessions/a"), { recursive: true });
  writeFileSync(join(env.HOME, ".pi/agent/auth.json"), `{"deepseek":{"key":"SECRET-KEY"}}`);
  const d = await ask();
  assert.deepEqual(JSON.parse(d.stdout), { meters: [{ left: 643, exponent: 2, unit: "USD" }] }, d.stderr);
  assert.doesNotMatch(d.stdout + d.stderr, /SECRET-KEY/);

  const line = (provider, hours) => JSON.stringify({ type: "message", timestamp: new Date(Date.now() - hours * 3600e3).toISOString(), message: { provider } });
  const now = Date.now();
  const subagent = JSON.stringify({ type: "message", timestamp: new Date(now).toISOString(), message: {
    role: "toolResult", toolName: "subagent", details: { results: [
      { model: "unused/model", messages: [] },
      { messages: [
        { role: "assistant", provider: "expired", timestamp: now - 25 * 3600e3 },
        { role: "assistant", provider: "deepseek", timestamp: now - 3600e3 },
        { role: "toolResult", provider: "ignored", timestamp: now },
      ] },
    ] },
  } });
  writeFileSync(join(env.HOME, ".pi/agent/sessions/a/s.jsonl"),
    [line("deepseek", 30), line("anthropic", 5), line("anthropic", 2), subagent, '{"type":"message","message":{}}', '{"half'].join("\n"));
  const p = parseProviders((await run(bundled("pi-providers.sh"), [], { timeout: 20000, env })).stdout);
  assert.deepEqual(Object.keys(p).sort(), ["anthropic", "deepseek"]);
  assert.ok(Math.abs(now - 3600e3 - p.deepseek) < 1000);
  assert.ok(Math.abs(Date.now() - 2 * 3600e3 - p.anthropic) < 5000);
}
console.log("other scripts passed");
