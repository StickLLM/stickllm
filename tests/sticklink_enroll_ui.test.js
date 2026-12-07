// ISS-135 / EN1 + ISS-162 / TR3: kiosk enrollment + verified-email trial UI. Runs the real functions
// from ui/app.js against a tiny fake DOM and a scripted /api/pair/sticklink-* backend.
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const root = __dirname + "/..";
const appSrc = fs.readFileSync(root + "/ui/app.js", "utf8");
assert.strictEqual(appSrc, fs.readFileSync(root + "/overlay/opt/stickllm/ui/app.js", "utf8"), "overlay app.js must match ui/app.js");
for (const f of ["index.html", "style.css"]) {
  assert.strictEqual(fs.readFileSync(root + "/ui/" + f, "utf8"), fs.readFileSync(root + "/overlay/opt/stickllm/ui/" + f, "utf8"), "overlay " + f + " must match ui/" + f);
}
const html = fs.readFileSync(root + "/ui/index.html", "utf8");
for (const id of ["pairTrialPanel", "pairTrialEmail", "pairTrialStart", "pairTrialOtp", "pairTrialVerify", "pairTrialResend", "pairTrialChange",
  "pairTrialReplace", "pairTrialReplaceCancel", "pairTrialBanner", "pairTrialReset", "pairTrialMsg", "pairEnrollForm", "pairEnrollCode"]) {
  assert(html.includes('id="' + id + '"'), "index.html has #" + id);
}
assert(/autocomplete="one-time-code"/.test(html), "OTP input uses one-time-code autofill");
{
  const codeStage = html.slice(html.indexOf('id="pairTrialCodeStage"'), html.indexOf('id="pairTrialReplaceStage"'));
  assert(/id="pairTrialJunkHint"/.test(codeStage), "code-entry screen has the junk-folder hint");
  assert(/Check your spam or junk folder if you don't see it within a minute, then mark the email &ldquo;Not junk&rdquo;/.test(codeStage), "junk hint wording");
  assert(codeStage.includes("no-reply@mail.stickllm.com"), "code-entry screen names the sender");
}
assert(!/serial/i.test(appSrc.slice(appSrc.indexOf("function sticklinkNoIdentity("), appSrc.indexOf("function paintSticklinkQrPeerDead("))), "no serial wording left in the enrollment UI");

const els = {};
const el = (id) => (els[id] = els[id] || { id, hidden: true, value: "", textContent: "", disabled: false, listeners: {}, addEventListener(n, f) { this.listeners[n] = f; } });
["pairEnrollForm", "pairEnrollCode", "pairEnrollMsg", "pairEnrollSubmit", "pairQrHint", "pairQrRefresh", "pairTrialOr", "pairTrialPanel", "pairTrialEmail",
  "pairTrialEmailStage", "pairTrialCodeStage", "pairTrialReplaceStage", "pairTrialStart", "pairTrialOtp", "pairTrialVerify", "pairTrialResend", "pairTrialChange",
  "pairTrialSentTo", "pairTrialReplaceText", "pairTrialReplaceTimer", "pairTrialReplace", "pairTrialReplaceCancel", "pairTrialMsg", "pairTrialService",
  "pairTrialBanner", "pairTrialReset"].forEach((s) => el("#" + s));
els["#pairQrRefresh"].hidden = false;

const placeholders = [];
const fetches = [];
let refreshes = 0;
let reply = { status: 202, body: { ok: true, state: "enrolling" } };
const ctx = {
  $: (s) => els[s] || null,
  document: { getElementById: (id) => els["#" + id] || null },
  authHeaders: () => ({}),
  showPairQrPlaceholder: (kind, title, sub) => placeholders.push({ kind, title, sub }),
  setPairQrButton: () => {},
  refreshSticklinkQr: () => { refreshes += 1; },
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 7,
  clearInterval: () => {},
  fetch: async (url, opts) => {
    fetches.push({ url, opts });
    return { ok: reply.status < 300, status: reply.status, json: async () => reply.body };
  },
  pairQrAwaitingPhone: true,
};
vm.createContext(ctx);

const start = appSrc.indexOf("function sticklinkNoIdentity(");
const end = appSrc.indexOf("function paintSticklinkQrPeerDead(");
assert(start >= 0 && end > start, "enrollment UI block present");
vm.runInContext(
  appSrc.slice(start, end) +
    "\nthis.api = { sticklinkNoIdentity, sticklinkNeedsEnrollment, paintSticklinkQrNoIdentity, submitSticklinkEnrollCode, stopSticklinkEnrollPoll, startSticklinkTrial," +
    " resendSticklinkTrialCode, verifySticklinkTrialCode, replaceSticklinkTrial, cancelSticklinkTrial, changeSticklinkTrialEmail, sticklinkTrialRuntime," +
    " resetSticklinkReplaced, sticklinkTrialExpired, paintSticklinkQrTrialExpired, trialUi, setPairEnrollForm };",
  ctx,
);
const A = ctx.api;
const paint = (o) => A.paintSticklinkQrNoIdentity(Object.assign({ no_identity: true, needs_enrollment: true, enroll_state: "needs_enrollment" }, o));
const body = () => JSON.parse(fetches.at(-1).opts.body);
const text = (id) => els["#" + id].textContent;
const shown = (id) => !els["#" + id].hidden;

(async () => {
  // Needs enrollment: trial email stage + code form, Generate hidden.
  paint({ message: "Enter the code" });
  assert(shown("pairEnrollForm") && shown("pairTrialPanel"));
  assert(shown("pairTrialEmailStage") && !shown("pairTrialCodeStage") && !shown("pairTrialReplaceStage"));
  assert.strictEqual(placeholders.at(-1).title, "Start your free trial");
  assert.strictEqual(els["#pairQrHint"].textContent, "Enter the code");
  assert.strictEqual(els["#pairQrRefresh"].hidden, true);
  assert(!/internet/i.test(JSON.stringify(placeholders.at(-1))));

  for (const [state, title] of [["bad_code", "Code not recognised"], ["code_expired", "Code expired"], ["code_used", "Code already used"]]) {
    paint({ enroll_state: state, message: "m" });
    assert.strictEqual(placeholders.at(-1).title, title);
    assert(shown("pairEnrollForm"));
  }

  // Network failure: ISS-149 screen, no forms.
  paint({ needs_enrollment: false, enroll_state: "unreachable", message: "connect to the internet" });
  assert(!shown("pairEnrollForm") && !shown("pairTrialPanel"));
  assert.strictEqual(placeholders.at(-1).title, "StickLink not registered yet");
  assert(/internet/i.test(placeholders.at(-1).sub));
  A.sticklinkNeedsEnrollment({ remint: { needs_enrollment: true } });
  assert.strictEqual(A.sticklinkNeedsEnrollment({ remint: { needs_enrollment: true } }), true);

  // Enrollment code path is unchanged.
  paint({});
  els["#pairEnrollCode"].value = "7k2m9-qx4tb-r8wzd";
  reply = { status: 202, body: { ok: true, state: "enrolling" } };
  await A.submitSticklinkEnrollCode({ preventDefault() {} });
  assert.strictEqual(fetches.at(-1).url, "/api/pair/sticklink-enroll");
  assert.strictEqual(body().code, "7k2m9-qx4tb-r8wzd");
  assert.strictEqual(els["#pairEnrollCode"].value, "");
  assert.strictEqual(placeholders.at(-1).title, "Enrolling this stick…");
  assert(!shown("pairEnrollForm"));
  A.stopSticklinkEnrollPoll();
  paint({});
  reply = { status: 400, body: { ok: false, error: "bad_code_format", message: "Enrollment codes look like XXXXX-XXXXX-XXXXX." } };
  els["#pairEnrollCode"].value = "oops";
  await A.submitSticklinkEnrollCode({ preventDefault() {} });
  assert.strictEqual(els["#pairEnrollCode"].value, "oops");
  assert(/XXXXX/.test(text("pairEnrollMsg")));

  // Email stage: bad address never leaves the kiosk.
  paint({});
  let n = fetches.length;
  els["#pairTrialEmail"].value = "not-an-email";
  await A.startSticklinkTrial({ preventDefault() {} });
  assert.strictEqual(fetches.length, n);
  assert(/valid email/i.test(text("pairTrialMsg")));

  // Rate limited start: countdown copy, button blocked, stays on the email stage.
  els["#pairTrialEmail"].value = "Pat@Example.com";
  reply = { status: 429, body: { ok: false, error: "rate_limited", retry_after: 42, message: "x" } };
  await A.startSticklinkTrial({ preventDefault() {} });
  assert.strictEqual(fetches.at(-1).url, "/api/pair/sticklink-trial/start");
  assert.deepStrictEqual(body(), { email: "Pat@Example.com" });
  assert(/42s/.test(text("pairTrialMsg")));
  assert(shown("pairTrialEmailStage"));
  assert.strictEqual(els["#pairTrialStart"].disabled, true);
  assert(/Try again in \d+s/.test(text("pairTrialStart")));
  A.trialUi.blockedUntil = 0;

  // Successful start: code stage with the masked hint only.
  const now = Date.now() / 1000;
  reply = { status: 200, body: { ok: true, state: "code_sent", email_hint: "p***@example.com", expires_in: 600, resend_after: 60, expires_at: now + 600, resend_at: now + 60 } };
  await A.startSticklinkTrial({ preventDefault() {} });
  assert(shown("pairTrialCodeStage") && !shown("pairTrialEmailStage"));
  assert(/p\*\*\*@example\.com/.test(text("pairTrialSentTo")));
  assert(!/Pat@Example/i.test(JSON.stringify([text("pairTrialSentTo"), text("pairTrialMsg"), placeholders.at(-1)])), "full address not displayed after sending");
  assert.strictEqual(placeholders.at(-1).title, "Check your email");
  assert.strictEqual(els["#pairTrialResend"].disabled, true, "resend waits for the cooldown");
  assert(/Send a new code \(\d+s\)/.test(text("pairTrialResend")));

  // Malformed code never leaves the kiosk.
  n = fetches.length;
  els["#pairTrialOtp"].value = "12 34";
  await A.verifySticklinkTrialCode({ preventDefault() {} });
  assert.strictEqual(fetches.length, n);

  // Wrong code: remaining attempts, field cleared, resend never implied to reset them.
  els["#pairTrialOtp"].value = "123-456";
  reply = { status: 422, body: { ok: false, error: "code_invalid", attempts_remaining: 3, message: "m" } };
  await A.verifySticklinkTrialCode({ preventDefault() {} });
  assert.strictEqual(fetches.at(-1).url, "/api/pair/sticklink-trial/verify");
  assert.deepStrictEqual(body(), { code: "123456" }, "verify body is only the code");
  assert(/3 attempts left/.test(text("pairTrialMsg")));
  assert(!/reset|new code gives/i.test(text("pairTrialMsg")));
  assert.strictEqual(els["#pairTrialOtp"].value, "");
  els["#pairTrialOtp"].value = "111111";
  reply = { status: 422, body: { ok: false, error: "code_invalid", attempts_remaining: 1 } };
  await A.verifySticklinkTrialCode({ preventDefault() {} });
  assert(/1 attempt left/.test(text("pairTrialMsg")));

  // Lockout: verify and resend disabled.
  els["#pairTrialOtp"].value = "222222";
  reply = { status: 410, body: { ok: false, error: "code_locked", message: "Too many wrong codes. Wait up to 15 minutes before trying again." } };
  await A.verifySticklinkTrialCode({ preventDefault() {} });
  assert(/Too many wrong codes/.test(text("pairTrialMsg")));
  assert.strictEqual(els["#pairTrialVerify"].disabled, true);
  assert.strictEqual(els["#pairTrialResend"].disabled, true);
  A.trialUi.lockedUntil = 0;
  A.trialUi.resendAt = 0;

  // Resend uses the in-memory address; the response replaces the countdowns.
  reply = { status: 200, body: { ok: true, state: "code_sent", email_hint: "p***@example.com", expires_in: 600, resend_after: 60, resent: true } };
  await A.resendSticklinkTrialCode({ preventDefault() {} });
  assert.strictEqual(fetches.at(-1).url, "/api/pair/sticklink-trial/resend");
  assert.deepStrictEqual(body(), { email: "Pat@Example.com" });
  assert(/Earlier codes no longer work/.test(text("pairTrialMsg")));
  assert(/spam or junk folder/.test(text("pairTrialMsg")) && /Not junk/.test(text("pairTrialMsg")) && /no-reply@mail\.stickllm\.com/.test(text("pairTrialMsg")), "resend state repeats the junk hint and sender");

  // Expired code: verify blocked until a new one is requested.
  els["#pairTrialOtp"].value = "333333";
  reply = { status: 410, body: { ok: false, error: "code_expired", message: "That code has expired. Send yourself a new one." } };
  await A.verifySticklinkTrialCode({ preventDefault() {} });
  assert(/expired/.test(text("pairTrialMsg")));
  assert.strictEqual(els["#pairTrialVerify"].disabled, true);

  // Replacement required: confirmation stage with the original end date; cancel returns to email.
  A.trialUi.expiresAt = now + 500;
  els["#pairTrialOtp"].value = "444444";
  reply = { status: 200, body: { ok: true, state: "replace_required", recovery_expires_at: now + 600, ent_until: 1798940093 } };
  await A.verifySticklinkTrialCode({ preventDefault() {} });
  assert(shown("pairTrialReplaceStage") && !shown("pairTrialCodeStage"));
  assert(/other device stops working/.test(text("pairTrialReplaceText")));
  assert(/still ends on/.test(text("pairTrialReplaceText")));
  assert(/Confirm within/.test(text("pairTrialReplaceTimer")));
  assert.strictEqual(placeholders.at(-1).title, "Trial already active");
  reply = { status: 200, body: { ok: true } };
  await A.cancelSticklinkTrial({ preventDefault() {} });
  assert.strictEqual(fetches.at(-1).url, "/api/pair/sticklink-trial/cancel");
  assert(shown("pairTrialEmailStage"));

  // Replace: cap reached shows support copy and hides the move button.
  A.trialUi.email = "";
  A.trialUi.recoveryExpiresAt = now + 600;
  paint({ enroll_state: "trial_replace_required", enroll: { email_hint: "p***@example.com", recovery_expires_at: now + 600, ent_until: 1798940093 } });
  A.trialUi.stage = "replace";
  reply = { status: 409, body: { ok: false, error: "replace_cap_reached", support_recovery: true, message: "Contact support to recover it." } };
  await A.replaceSticklinkTrial({ preventDefault() {} });
  assert.strictEqual(fetches.at(-1).url, "/api/pair/sticklink-trial/replace");
  assert(/Contact support/.test(text("pairTrialMsg")));
  assert.strictEqual(els["#pairTrialReplace"].hidden, true);
  els["#pairTrialReplace"].hidden = false;

  // Replace success: enrolled, forms gone, QR refreshed.
  const r0 = refreshes;
  reply = { status: 200, body: { ok: true, state: "enrolled", status: "replaced", replaced: true, ent_until: 1798940093 } };
  await A.replaceSticklinkTrial({ preventDefault() {} });
  assert(!shown("pairEnrollForm") && !shown("pairTrialPanel"));
  assert.strictEqual(refreshes, r0 + 1);
  assert.strictEqual(A.trialUi.email, "");

  // Verify success.
  paint({});
  els["#pairTrialOtp"].value = "555555";
  A.trialUi.stage = "code";
  reply = { status: 200, body: { ok: true, state: "enrolled", status: "activated", ent_until: 1798940093 } };
  await A.verifySticklinkTrialCode({ preventDefault() {} });
  assert(!shown("pairTrialPanel"));
  assert.strictEqual(refreshes, r0 + 2);

  // Lost reply: pending_retry shows the finishing screen and polls.
  paint({});
  A.trialUi.stage = "code";
  els["#pairTrialOtp"].value = "666666";
  reply = { status: 202, body: { ok: false, error: "pending_retry", state: "trial_pending_retry", message: "m" } };
  await A.verifySticklinkTrialCode({ preventDefault() {} });
  assert.strictEqual(placeholders.at(-1).title, "Finishing your free trial…");
  assert(!shown("pairTrialPanel"));
  A.stopSticklinkEnrollPoll();

  // Reload while a code is outstanding: stage and hint come from the status file; resend asks for the address again.
  els["#pairTrialPanel"].hidden = true;
  A.setPairEnrollForm(false);
  paint({ enroll_state: "trial_code_sent", enroll: { email_hint: "p***@example.com", expires_at: now + 300, resend_at: now - 1 } });
  assert(shown("pairTrialCodeStage"));
  assert(/p\*\*\*@example\.com/.test(text("pairTrialSentTo")));
  n = fetches.length;
  await A.resendSticklinkTrialCode({ preventDefault() {} });
  assert.strictEqual(fetches.length, n, "no request without the address");
  assert(shown("pairTrialEmailStage") && /again/.test(text("pairTrialMsg")));
  A.changeSticklinkTrialEmail({ preventDefault() {} });

  // Terminal refusals hide the trial panel and say why; key-replaced allows starting over.
  for (const [state, title, panel] of [["trial_expired", "Free trial ended", false], ["trial_blocked", "Free trial unavailable", false], ["trial_support", "Contact support", false], ["trial_key_replaced", "Trial moved to another device", true]]) {
    A.setPairEnrollForm(false);
    paint({ enroll_state: state, trial_available: panel, message: "m" });
    assert.strictEqual(placeholders.at(-1).title, title);
    assert.strictEqual(shown("pairTrialPanel"), panel, state);
  }

  // Lab endpoint hint is shown only when the service is not production.
  A.setPairEnrollForm(false);
  paint({ enroll: { service: "sticklink-signalling-lab.stickllm.workers.dev" } });
  assert(shown("pairTrialService") && /lab\.stickllm|sticklink-signalling-lab/.test(text("pairTrialService")));
  A.setPairEnrollForm(false);
  paint({});
  assert(!shown("pairTrialService"));

  // Offline with a trial pending.
  paint({ needs_enrollment: false, enroll_state: "unreachable", trial_pending: true, message: "No internet" });
  assert.strictEqual(placeholders.at(-1).title, "Free trial waiting");
  assert(/online/.test(placeholders.at(-1).sub));
  A.stopSticklinkEnrollPoll();

  // Runtime: relay cap is a banner, QR stays; direct connections are called out.
  reply = { status: 200, body: { state: "enrolled", trial: { relay_cap: { scope: "day", resets_at: Math.floor(now + 3600) } } } };
  assert.strictEqual(await A.sticklinkTrialRuntime(), false);
  assert(shown("pairTrialBanner") && /Direct connections/.test(text("pairTrialBanner")) && /resets at/.test(text("pairTrialBanner")));
  reply = { status: 200, body: { state: "enrolled", trial: { relay_cap: { scope: "total" } } } };
  await A.sticklinkTrialRuntime();
  assert(/whole relay allowance/.test(text("pairTrialBanner")));
  reply = { status: 200, body: { state: "enrolled", trial: {} } };
  await A.sticklinkTrialRuntime();
  assert(!shown("pairTrialBanner"));

  // Runtime: key replaced replaces the QR with a start-over action.
  reply = { status: 200, body: { state: "enrolled", trial: { key_replaced: true } } };
  assert.strictEqual(await A.sticklinkTrialRuntime(), true);
  assert.strictEqual(placeholders.at(-1).title, "Trial moved to another device");
  assert(shown("pairTrialReset"));
  reply = { status: 200, body: { ok: true, state: "needs_enrollment" } };
  const r1 = refreshes;
  await A.resetSticklinkReplaced({ preventDefault() {} });
  assert.strictEqual(fetches.at(-1).url, "/api/pair/sticklink-trial/reset-replaced");
  assert(!shown("pairTrialReset") && refreshes === r1 + 1);

  // Expired trial on an enrolled stick.
  assert.strictEqual(A.sticklinkTrialExpired({ trial_expired: true }), true);
  A.paintSticklinkQrTrialExpired({ trial_expired: true, message: "The free trial for this stick has ended." });
  assert.strictEqual(placeholders.at(-1).title, "Free trial ended");
  assert.strictEqual(els["#pairQrRefresh"].hidden, true);

  // Privacy: nothing the UI sends other than start/resend carries an address, and nothing is stored.
  for (const f of fetches) {
    if (/\/(start|resend)$/.test(f.url)) continue;
    assert(!/@/.test(f.opts && f.opts.body ? f.opts.body : ""), "no email outside start/resend: " + f.url);
  }
  assert(!/localStorage|sessionStorage/.test(appSrc.slice(start, end)), "email flow does not use web storage");
  console.log("sticklink_enroll_ui ok");
})().catch((e) => { console.error(e); process.exit(1); });
