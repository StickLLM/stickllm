// ISS-151 / QR2: the kiosk join QR is drawn with the smallest symbol (ECC L), whole-pixel
// modules and a 4-module quiet zone. Runs the real vendored qrcode lib and the real
// pairQrLayout/pairQrModuleCount from ui/app.js against a tiny fake DOM.
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const root = __dirname + "/..";
const appSrc = fs.readFileSync(root + "/ui/app.js", "utf8");
const overlaySrc = fs.readFileSync(root + "/overlay/opt/stickllm/ui/app.js", "utf8");
assert.strictEqual(appSrc, overlaySrc, "overlay ui/app.js must be byte-identical to ui/app.js");

const stub = () => new Proxy(function () {}, {
  get: (_t, k) => {
    if (k === "style") return {};
    if (k === "getContext") return () => new Proxy({}, { get: () => () => {}, set: () => true });
    if (k === "childNodes") return [stub()];
    if (k === "offsetWidth" || k === "offsetHeight") return 0;
    if (k === "hasChildNodes") return () => false;
    if (k === Symbol.toPrimitive) return () => "";
    return typeof k === "string" && /^(append|remove|insert|add|set|get|query|replace)/.test(k) ? () => stub() : undefined;
  },
  set: () => true,
  apply: () => stub(),
});
const ctx = {
  document: { createElement: () => stub(), getElementById: () => null, getElementsByTagName: () => [], documentElement: { tagName: "HTML" } },
  navigator: { userAgent: "node" },
  Image: function () {},
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(root + "/ui/vendor/qrcode/qrcode.min.js", "utf8"), ctx);

const grab = (start, end) => {
  const i = appSrc.indexOf(start);
  assert(i >= 0, "missing " + start);
  return appSrc.slice(i, appSrc.indexOf(end, i));
};
vm.runInContext(
  grab("const PAIR_QR_MAX_PX", "function paintSticklinkQr(") + "\nthis.__api = { pairQrLayout, pairQrModuleCount, PAIR_QR_MAX_PX, PAIR_QR_QUIET_MODULES };",
  ctx,
);
const { pairQrLayout, pairQrModuleCount } = ctx.__api;

const sl1 = "sl1:M=0123456789abcdef&K=" + "A".repeat(43) + "&P=" + "B".repeat(43) + "&E=4102444800";
const longUrl = "https://stickllm.com/app/?ws=" + encodeURIComponent("wss://link.stickllm.com/v1/ws") + "&qr=" + encodeURIComponent(sl1);
const fragUrl = "https://stickllm.com/app/#" + sl1;
const shortUrl = "https://stickllm.com/app/#p=" + "A".repeat(22);

const mLong = pairQrModuleCount(longUrl);
const mFrag = pairQrModuleCount(fragUrl);
const mShort = pairQrModuleCount(shortUrl);
console.log("modules (ECC L): long", mLong, "fragment", mFrag, "short", mShort);

const modulesM = (text) => new ctx.QRCode(stub(), { text, width: 128, height: 128, correctLevel: ctx.QRCode.CorrectLevel.M })._oQRCode.getModuleCount();
const mShipped = modulesM(longUrl);
console.log("modules shipped before QR2 (long url, ECC M):", mShipped, "-> now fragment", JSON.stringify(pairQrLayout(mFrag)), "short", JSON.stringify(pairQrLayout(mShort)));
assert(mFrag > 0 && mShort > 0 && mLong > 0, "module count probe works");
assert(mFrag < mShipped, "fragment at ECC L is smaller than the shipped long@M symbol");
assert(mFrag < mLong, "fragment form must need a smaller symbol than the legacy long form");
assert(mShort < mFrag, "short token must need a smaller symbol than the fragment form");
assert(mShort <= 33, "short token QR stays at most version 4 (33 modules)");
assert(mFrag <= 53, "fragment QR stays at most 53 modules in the kiosk lib");

for (const n of [mShort, mFrag, mLong, 21, 61, 77]) {
  const lay = pairQrLayout(n);
  assert(Number.isInteger(lay.cell) && lay.cell >= 3 && lay.cell <= 10, "integer cell 3..10 for " + n);
  assert.strictEqual(lay.size, lay.cell * n, "size is a whole number of cells for " + n);
  assert.strictEqual(lay.quiet, lay.cell * 4, "quiet zone is 4 modules for " + n);
  assert(lay.size <= 260 || lay.cell === 3, "code area stays near the 260px budget for " + n);
}
assert(pairQrLayout(mFrag).cell >= 4, "fragment QR gets at least 4px modules");
assert(pairQrLayout(mShort).cell >= 7, "short QR gets at least 7px modules");
assert(pairQrLayout(mLong).cell < pairQrLayout(mFrag).cell + 1, "long form never gets bigger modules than the fragment");

assert(/correctLevel: QRCode\.CorrectLevel\.L/.test(appSrc), "kiosk QR uses ECC L");
assert(!/correctLevel: QRCode\.CorrectLevel\.M/.test(grab("function paintSticklinkQr(", "\n}\n")), "no M level in paintSticklinkQr");
console.log("short_qr_layout ok");
