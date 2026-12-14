"use strict";
// ISS-352 / QWLOAD1: qwengine Reload must clear the load bar (same signal as NInfer).
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(path.join(__dirname, "..", "ui", "app.js"), "utf8");

assert.ok(src.includes("function qwengineLoadActive"), "qwengineLoadActive helper");
assert.ok(src.includes("ISS-352 / QWLOAD1"), "ISS-352 marker in loadFinishedOk");
assert.ok(
  /qwengineLoadActive\(\)[\s\S]{0,200}loadActivateSettled/.test(src)
  || src.includes("qwengine catalog id is base|abliterated"),
  "qwengine branch clears after activate settled"
);
assert.ok(src.includes("expMode = ninfer || strata || qwengine"), "qwengine in expMode (no false crash / stuck 1%)");
assert.ok(src.includes("Starting qwengine…"), "beginModelLoadUi names qwengine phase");
assert.ok(
  /qwRow[\s\S]{0,1200}loadQwengineModel\(mcfgId/.test(src),
  "Config Test load uses loadQwengineModel (not raw activate + orphan loadingModelId)"
);

// Behavioural: extract loadFinishedOk with the same completion rules as NInfer.
const cut = (a, b) => {
  const i = src.indexOf(a);
  assert.ok(i >= 0, "missing " + a);
  const j = src.indexOf(b, i);
  assert.ok(j > i, "missing end " + b);
  return src.slice(i, j);
};
const helpers = [
  "function sameModelPath",
  "function requestedLoadName",
  "function requestedLoadPath",
  "function ninferLoadActive",
  "function strataLoadActive",
  "function qwengineLoadActive",
  "function loadFinishedOk",
].map((sig) => {
  const i = src.indexOf(sig);
  assert.ok(i >= 0, sig);
  // Take until next top-level function at column 0... approximate: next "\nfunction "
  const rest = src.slice(i);
  const m = rest.match(/\nfunction [a-zA-Z]/);
  const end = m ? m.index : 800;
  return rest.slice(0, end);
}).join("\n");

const harness = `
  let state = { activeEngine: "qwengine" };
  let loadingModelId = "abliterated";
  let loadingModelName = "Qwen4 abl";
  let loadingModelPath = "/models/qwengine/Qwen4-35B-A3B-NVFP4-Abliterated";
  let loadActivateSettled = true;
  let loadSawNotOk = true;
  let lastLlama = { engine: "qwengine" };
  ${helpers}
  return { loadFinishedOk, set: (o) => {
    if (o.state) state = o.state;
    if ("loadingModelId" in o) loadingModelId = o.loadingModelId;
    if ("loadActivateSettled" in o) loadActivateSettled = o.loadActivateSettled;
    if ("loadingModelPath" in o) loadingModelPath = o.loadingModelPath;
    if ("lastLlama" in o) lastLlama = o.lastLlama;
  }};
`;
const api = new Function(harness)();

// Before fix: gotId=qwen4-35b-a3b !== loadingModelId=abliterated → stuck.
const health = {
  llama_ok: true,
  model_loaded: true,
  connect: { model_id: "qwen4-35b-a3b", model_path: "", running_model: "" },
  llama: { model: "qwen4-35b-a3b", status: "ok" },
};
assert.strictEqual(api.loadFinishedOk(health), true, "qwengine reload clears when llama_ok after activate");

api.set({ loadActivateSettled: false });
assert.strictEqual(api.loadFinishedOk(health), false, "not settled yet → still loading");

api.set({
  loadActivateSettled: true,
  state: { activeEngine: "llama.cpp" },
  lastLlama: { engine: "llama.cpp" },
  loadingModelId: "spark",
  loadingModelPath: "/models/Spark.gguf",
});
assert.strictEqual(
  api.loadFinishedOk({
    llama_ok: true,
    connect: { model_id: "other", model_path: "/x.gguf", running_model: "/y.gguf" },
  }),
  false,
  "llama path still requires path/id match"
);

console.log("iss352_qwengine_load_bar ok");
