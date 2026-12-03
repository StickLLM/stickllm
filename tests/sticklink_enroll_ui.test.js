// ISS-135 / EN1: the kiosk shows "Enroll this stick" with a code form when the stick has no
// identity and needs the owner's code, and keeps the ISS-149 "connect to the internet" screen
// for network failures. Runs the real functions from ui/app.js against a tiny fake DOM.
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const root = __dirname + "/..";
const appSrc = fs.readFileSync(root + "/ui/app.js", "utf8");
assert.strictEqual(appSrc, fs.readFileSync(root + "/overlay/opt/stickllm/ui/app.js", "utf8"), "overlay app.js must match ui/app.js");
for (const f of ["index.html", "style.css"]) {
  assert.strictEqual(fs.readFileSync(root + "/ui/" + f, "utf8"), fs.readFileSync(root + "/overlay/opt/stickllm/ui/" + f, "utf8"), "overlay " + f + " must match ui/" + f);
}

const els = {};
const el = (id) => (els[id] = els[id] || { id, hidden: true, value: "", textContent: "", disabled: false, listeners: {}, addEventListener(n, f) { this.listeners[n] = f; } });
["#pairEnrollForm", "#pairEnrollCode", "#pairEnrollMsg", "#pairEnrollSubmit", "#pairQrHint", "#pairQrRefresh"].forEach((s) => el(s));
els["#pairQrRefresh"].hidden = false;

const placeholders = [];
const fetches = [];
let fetchReply = { status: 202, body: { ok: true, state: "enrolling" } };
const ctx = {
  $: (s) => els[s] || null,
  document: { getElementById: (id) => els["#" + id] || null },
  authHeaders: () => ({}),
  showPairQrPlaceholder: (kind, title, sub) => placeholders.push({ kind, title, sub }),
  setPairQrButton: () => {},
  refreshSticklinkQr: () => {},
  setTimeout: () => 1,
  clearTimeout: () => {},
  fetch: async (url, opts) => {
    fetches.push({ url, opts });
    return { ok: fetchReply.status < 300, status: fetchReply.status, json: async () => fetchReply.body };
  },
  pairQrAwaitingPhone: true,
};
vm.createContext(ctx);

const start = appSrc.indexOf("function sticklinkNoIdentity(");
const end = appSrc.indexOf("function paintSticklinkQrPeerDead(");
assert(start >= 0 && end > start, "enrollment UI block present");
vm.runInContext(
  appSrc.slice(start, end) +
    "\nthis.api = { sticklinkNoIdentity, sticklinkNeedsEnrollment, paintSticklinkQrNoIdentity, submitSticklinkEnrollCode, stopSticklinkEnrollPoll };",
  ctx,
);
const { sticklinkNeedsEnrollment, paintSticklinkQrNoIdentity, submitSticklinkEnrollCode, stopSticklinkEnrollPoll } = ctx.api;

// Needs the owner's code: form visible, enrollment wording, Generate hidden.
paintSticklinkQrNoIdentity({ no_identity: true, needs_enrollment: true, enroll_state: "needs_enrollment", message: "Enter the code" });
assert.strictEqual(els["#pairEnrollForm"].hidden, false, "code form shown");
assert.strictEqual(placeholders.at(-1).title, "Enroll this stick");
assert.strictEqual(els["#pairQrHint"].textContent, "Enter the code");
assert.strictEqual(els["#pairQrRefresh"].hidden, true, "Generate hidden while enrolling is needed");
assert(!/internet/i.test(JSON.stringify(placeholders.at(-1))), "not the connect-to-internet screen");

for (const [state, title] of [["bad_code", "Code not recognised"], ["code_expired", "Code expired"], ["code_used", "Code already used"]]) {
  paintSticklinkQrNoIdentity({ no_identity: true, needs_enrollment: true, enroll_state: state, message: "m" });
  assert.strictEqual(placeholders.at(-1).title, title);
  assert.strictEqual(els["#pairEnrollForm"].hidden, false);
}

// Network failure keeps the ISS-149 screen and hides the form.
paintSticklinkQrNoIdentity({ no_identity: true, needs_enrollment: false, enroll_state: "unreachable", message: "connect to the internet" });
assert.strictEqual(els["#pairEnrollForm"].hidden, true, "form hidden when only the network is missing");
assert.strictEqual(placeholders.at(-1).title, "StickLink not registered yet");
assert(/internet/i.test(placeholders.at(-1).sub));
assert.strictEqual(els["#pairQrRefresh"].hidden, false);

// Legacy no_identity payloads (no needs_enrollment field) still render the ISS-149 screen.
paintSticklinkQrNoIdentity({ no_identity: true, message: "x" });
assert.strictEqual(placeholders.at(-1).title, "StickLink not registered yet");
assert.strictEqual(sticklinkNeedsEnrollment({ remint: { needs_enrollment: true } }), true);

// Submitting posts the code once, clears the field, and moves to the enrolling screen.
(async () => {
  els["#pairEnrollCode"].value = "7k2m9-qx4tb-r8wzd";
  await submitSticklinkEnrollCode({ preventDefault() {} });
  const post = fetches.at(-1);
  assert.strictEqual(post.url, "/api/pair/sticklink-enroll");
  assert.strictEqual(JSON.parse(post.opts.body).code, "7k2m9-qx4tb-r8wzd");
  assert.strictEqual(els["#pairEnrollCode"].value, "", "code not kept on screen");
  assert.strictEqual(placeholders.at(-1).title, "Enrolling this stick…");
  assert.strictEqual(els["#pairEnrollForm"].hidden, true);
  stopSticklinkEnrollPoll();

  // A rejected code keeps the field so the owner can fix a typo.
  fetchReply = { status: 400, body: { ok: false, error: "bad_code_format", message: "Enrollment codes look like XXXXX-XXXXX-XXXXX." } };
  paintSticklinkQrNoIdentity({ no_identity: true, needs_enrollment: true, enroll_state: "needs_enrollment" });
  els["#pairEnrollCode"].value = "oops";
  await submitSticklinkEnrollCode({ preventDefault() {} });
  assert.strictEqual(els["#pairEnrollCode"].value, "oops");
  assert(/XXXXX/.test(els["#pairEnrollMsg"].textContent));
  assert.strictEqual(els["#pairEnrollForm"].hidden, false);

  // Empty submit does not hit the network.
  const n = fetches.length;
  els["#pairEnrollCode"].value = "  ";
  await submitSticklinkEnrollCode({ preventDefault() {} });
  assert.strictEqual(fetches.length, n);
  console.log("sticklink_enroll_ui ok");
})().catch((e) => { console.error(e); process.exit(1); });
