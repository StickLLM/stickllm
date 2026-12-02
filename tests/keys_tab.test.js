// ISS-127: Settings > API keys tab. Remote clients are write-only (no Show button,
// never a full value); only a kiosk response with can_reveal gets Show.
const fs = require("fs");
const assert = require("assert");
const src = fs.readFileSync(__dirname + "/../ui/app.js", "utf8");
const grab = (start, end) => {
  const i = src.indexOf(start);
  assert(i >= 0, "missing " + start);
  const j = src.indexOf(end, i + start.length);
  assert(j >= 0, "missing end " + end);
  return src.slice(i, j);
};
const code = [
  grab("async function keysGate(", "\nlet keysState"),
  "let keysState = null; let keysShowTimer = null;",
  grab("async function keysFetch(", "\nasync function loadKeys("),
  grab("function keyRowNode(", "\nfunction renderKeys("),
  grab("function renderKeys(", "\nasync function saveKey("),
  grab("async function saveKey(", "\nasync function deleteKey("),
  grab("async function deleteKey(", "\nasync function testKey("),
].join("\n");

function node(tag) {
  const n = {
    tag, children: [], dataset: {}, className: "", textContent: "", value: "", hidden: false,
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    append(...c) { this.children.push(...c); },
    querySelector() { return null; },
  };
  return n;
}
function walk(n, out = []) { out.push(n); (n.children || []).forEach((c) => walk(c, out)); return out; }

const toasts = [];
const fetched = [];
const byId = { "#keysList": node("div"), "#keysNote": node("div") };
byId["#keysList"].append = function (...c) { this.children.push(...c); };
const env = {
  document: { createElement: node },
  $: (s) => byId[s],
  toast: (m) => toasts.push(m),
  authHeaders: (h) => h,
  refreshModels: () => Promise.resolve(),
  fetch: async (url, opts) => {
    fetched.push({ url, opts });
    const body = opts.body ? JSON.parse(opts.body) : {};
    return {
      ok: true, status: 200,
      json: async () => ({ ok: true, providers: [{ id: body.id || "openai", label: "X", kind: "llm", hint: "", set: !body.delete, masked: body.delete ? "" : "\u2022\u2022\u2022\u2022\u2022\u2022\u2022\u20221234" }] }),
    };
  },
};
const run = new Function(...Object.keys(env), code + "\nreturn { keyRowNode, renderKeys, saveKey, deleteKey, keysFetch, setState(s){ keysState = s; } };");
const api = run(...Object.values(env));

const labels = (row) => walk(row).filter((n) => n.tag === "button").map((n) => n.textContent);
const row = { id: "openai", label: "OpenAI", kind: "llm", hint: "sk-", set: true, masked: "\u2022\u2022\u2022\u2022\u2022\u2022\u2022\u20221234" };

// Remote client: no Show button, Replace + Delete only.
const remote = api.keyRowNode(row, { can_reveal: false, write_only: true });
assert.deepStrictEqual(labels(remote), ["Replace", "Delete"]);
// Kiosk: Show appears.
const kiosk = api.keyRowNode(row, { can_reveal: true });
assert(labels(kiosk).includes("Show"));
// Unset row: Save only.
assert.deepStrictEqual(labels(api.keyRowNode({ ...row, set: false, masked: "" }, { can_reveal: false })), ["Save"]);
// HF row gains Test.
assert(labels(api.keyRowNode({ ...row, id: "huggingface", kind: "token" }, {})).includes("Test"));
// Input is a masked text field, never type=password and never prefilled.
const input = walk(remote).find((n) => n.tag === "input");
assert.strictEqual(input.type, "text");
assert(/\bsecret\b/.test(input.className));
assert.strictEqual(input.value, "");

// Rendering groups hosted providers / tokens and shows the remote write-only note.
api.renderKeys({
  unlocked: true, mode: "vault", write_only: true,
  providers: [row, { id: "huggingface", label: "HF", kind: "token", hint: "", set: false, masked: "" }],
});
assert(/never be read back/.test(byId["#keysNote"].textContent) || /can never be read back/.test(byId["#keysNote"].textContent));
assert(/outside Public/.test(byId["#keysNote"].textContent));
const heads = byId["#keysList"].children.filter((c) => c.tag === "h3").map((c) => c.textContent);
assert.deepStrictEqual(heads, ["Hosted AI providers", "Tokens"]);

// Locked vault note.
api.renderKeys({ unlocked: false, mode: "ephemeral", providers: [row] });
assert(/Unlock it on the stick/.test(byId["#keysNote"].textContent));

(async () => {
  api.setState({ providers: [row], unlocked: true, mode: "public" });
  const inp = node("input");
  inp.value = "  sk-newkey-123456  ";
  await api.saveKey("openai", inp);
  assert.strictEqual(fetched.length, 1);
  assert.strictEqual(fetched[0].url, "/api/keys");
  assert.strictEqual(fetched[0].opts.method, "POST");
  assert.deepStrictEqual(JSON.parse(fetched[0].opts.body), { id: "openai", value: "sk-newkey-123456" });
  assert.strictEqual(inp.value, "", "input cleared after save");
  // the response is masked only: no secret ever lands in toasts
  assert(!toasts.join(" ").includes("sk-newkey"));
  await api.deleteKey("openai", "OpenAI");
  assert.deepStrictEqual(JSON.parse(fetched[1].opts.body), { id: "openai", delete: true });
  // empty input is rejected without a request
  const empty = node("input");
  await api.saveKey("openai", empty);
  assert.strictEqual(fetched.length, 2);
  console.log("keys_tab.test.js ok");
})().catch((e) => { console.error(e); process.exit(1); });
