"use strict";
// Fix-list item 40 (ISS-313 / QW1) + items 51/53 / ISS-347: Models-page download; Experimental redirects.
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
assert.ok(html.includes('data-exp-qwmodel-models="1"'), "missing weights → Models page link, not Experimental download");
assert.ok(html.includes("Models page"), "button labels Models page");
assert.ok(html.includes("Model: abliterated ready"));
assert.ok(!html.includes('data-exp-qwmodel="base"'), "no per-variant Experimental download button");
assert.ok(qwengineModelButtons(qw, true).includes(" disabled"), "busy download disables Models page link");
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
// Sticky Load / Reload must call loadQwengineModel (parity with NInfer/Strata; not GGUF activate).
assert.ok(
  /activeEngine === ["']qwengine["'][\s\S]{0,120}loadQwengineModel/.test(src),
  "sticky #activate routes qwengine to loadQwengineModel"
);
// After download: same Models settings chrome as Strata/NInfer (Config + Advanced + Load).
assert.ok(src.includes('data-mcfg="${esc(id)}"'), "installed rows get Config button");
assert.ok(src.includes("qwCfg"), "Config greys llama-only knobs under qwengine");
assert.ok(src.includes('isQw ? "qwengine"'), "Info card format pill is qwengine not GGUF");
assert.ok(src.includes("mcfgSave") && src.includes('stickllm.qwengine.thinking", "0"'), "Config Save persists Thinking");
assert.ok(src.includes("mcfgTest") && src.includes("experimental_qwengine_model_activate"), "Config Test load uses activate+ctx");
assert.ok(src.includes("Keep Advanced Context slider in sync"), "Config Save syncs ctx → Advanced #ctx");
// ISS-350: Config/Advanced show current effective values (not blank placeholders).
assert.ok(src.includes("j.effective"), "Config fills from load_settings_get.effective");
assert.ok(src.includes("effective_sources"), "Config labels default/live sources");
assert.ok(src.includes("ISS-350"), "ISS-350 marker in UI");
assert.ok(src.includes("showing current effective values"), "qwengine Config subtext names effective values");
// ISS-352 / QWLOAD1: Reload clears load bar (NInfer-parity loadFinishedOk).
assert.ok(src.includes("function qwengineLoadActive"), "qwengineLoadActive");
assert.ok(src.includes("ISS-352 / QWLOAD1"), "loadFinishedOk qwengine branch");
assert.ok(src.includes("expMode = ninfer || strata || qwengine"), "qwengine in expMode");
// Item 51 / QWLIST1 + 53 / ISS-347: Models Download + Change… dest; no assumed host SSD.
assert.ok(src.includes('state.activeEngine === "qwengine"'), "Models Download branch for qwengine");
assert.ok(src.includes("DFlash2") || src.includes("sidecar"), "banner/note mentions DFlash2 sidecar not listed");
assert.ok(src.includes("async function downloadQwengineModel"), "shared Models download helper");
assert.ok(src.includes("models_download_targets"), "Change… uses runtime drive inventory");
assert.ok(src.includes("do not assume a host SSD"), "picker never invents a host SSD");
assert.ok(src.includes("goModelsForQwengineDownload"), "Experimental redirects to Models");
assert.ok(src.includes('isQwRow ? "qwengine"'), "format pill labels qwengine");
// Same per-engine catalog swap as Strata/NInfer/llama (Nink 8:42pm ET).
assert.ok(src.includes("function applyActiveEngineCatalog"), "shared applyActiveEngineCatalog helper");
assert.ok(src.includes('eng === "qwengine"'), "qwengine branch in shared catalog swap");
assert.ok(src.includes('eng === "strata"'), "strata uses same helper");
assert.ok(src.includes('eng === "ninfer-all"'), "ninfer uses same helper");
assert.strictEqual(
  (src.match(/applyActiveEngineCatalog\(/g) || []).length >= 3,
  true,
  "refreshModels + download poll both call applyActiveEngineCatalog"
);
// Item 53: data-driven engines field — UI only shows compatible rows when qwengine active.
assert.ok(src.includes("function isQwengineModel"), "isQwengineModel reads engines[]");
assert.ok(src.includes("m.engines"), "UI checks catalog engines field");
assert.ok(src.includes('activeEngine === "qwengine" && !isQwengineModel'), "filter when qwengine active");
// Item 55 / QWENDEL1: Delete preview shows freed size; removes models.
assert.ok(src.includes("preview: true"), "engine Delete asks for reclaim preview");
assert.ok(src.includes("will be freed"), "confirm dialog shows size freed");
console.log("qwengine_ui ok");
