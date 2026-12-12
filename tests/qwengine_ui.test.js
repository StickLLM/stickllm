"use strict";
// Fix-list item 40 (ISS-313 / QW1): qwengine model buttons + fallback banner in the Experimental engine picker.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "ui", "app.js"), "utf8");
const cut = (a, b) => { const i = src.indexOf(a); assert.ok(i >= 0, a); return src.slice(i, src.indexOf(b, i)); };
const escSrc = cut("const esc = ", "\n");
const qwSrc = cut("function qwengineModelButtons", "function paintExperimental");
const { qwengineModelButtons, qwengineFallbackText } = new Function(
  escSrc + "\n" + qwSrc + "\nreturn { qwengineModelButtons, qwengineFallbackText };"
)();

const qw = {
  offered: true,
  models: {
    base: { label: "Qwen4 base", bytes: 46.9e9, installed: false },
    abliterated: { label: "Qwen4 abl", bytes: 46.9e9, installed: true },
  },
};
const html = qwengineModelButtons(qw, false);
assert.ok(html.includes('data-exp-qwmodel="base"'));
assert.ok(html.includes("(47 GB)"));
assert.ok(html.includes("Model: abliterated ready"));
assert.ok(!html.includes('data-exp-qwmodel="abliterated"'), "installed variant is not downloadable again");
assert.ok(qwengineModelButtons(qw, true).includes(" disabled>Model: base"), "busy download disables buttons");
assert.strictEqual(qwengineModelButtons({ ...qw, offered: false }, false), "", "blocked card: no model buttons");
assert.strictEqual(qwengineModelButtons(null, false), "");
assert.ok(!qwengineModelButtons({ offered: true, models: { "<x>": {} } }, false).includes("<x>"), "escaped");

const fb = { fallback: { reason: "qwengine /health not ready after 900 s" } };
assert.ok(qwengineFallbackText(fb, "llama.cpp").includes("switched back to llama.cpp"));
assert.ok(qwengineFallbackText(fb, "llama.cpp").includes("/health not ready"));
assert.strictEqual(qwengineFallbackText(fb, "qwengine"), "", "no banner once qwengine is default again");
assert.strictEqual(qwengineFallbackText({ fallback: {} }, "llama.cpp"), "");
assert.strictEqual(qwengineFallbackText(undefined, "llama.cpp"), "");

// ISS-327 / QWMOD1: Models list uses qwengine_catalog + Load/Reload + Config thinking.
assert.ok(src.includes("qwengine_catalog"), "status → Models catalog for qwengine");
assert.ok(src.includes("async function loadQwengineModel"), "Models Load for qwengine");
assert.ok(src.includes('experimental_qwengine_model_activate"'), "Load posts activate with ctx");
assert.ok(src.includes("stickllm.qwengine.thinking"), "Config Thinking → localStorage for chat");
assert.ok(src.includes("qwengine active:"), "Models banner when qwengine is default");
assert.ok(src.includes("$(\"#topk\").max = qweng ? 20 : 200"), "Advanced top_k max 20 under qwengine");
// Item 51 / QWLIST1: Models Download for uninstalled qwengine rows + location dest.
assert.ok(src.includes('state.activeEngine === "qwengine"'), "Models Download branch for qwengine");
assert.ok(src.includes("DFlash2"), "banner/note mentions DFlash2 sidecar not listed");
assert.ok(src.includes('params.dest = dest'), "Download passes Models › Change… dest");
assert.ok(src.includes('isQwRow ? "qwengine"'), "format pill labels qwengine");
// Item 55 / QWENDEL1: Delete preview shows freed size; removes models.
assert.ok(src.includes("preview: true"), "engine Delete asks for reclaim preview");
assert.ok(src.includes("will be freed"), "confirm dialog shows size freed");
console.log("qwengine_ui ok");
