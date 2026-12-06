"use strict";
// ISS-147 / VF1: `stickllm-vault find-vault` answers { best, candidates[] }. The
// Setup Wizard used to read only hits / vaults / paths / exists, so an existing
// SSD vault was invisible and the wizard offered to create a new 4 GiB one.
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const SSD = "/mnt/stickllm-host/Basic-data-partition-sda2";
const NINK = {
  ok: true, read_only: true, data_mounted: true, location_file: null, pointer: null,
  best: { blob: SSD + "/vault/stickllm-vault.img", root: SSD + "/vault", source: "host_scan", score: 100, size: 34359738368, luks: true },
  candidates: [
    { blob: SSD + "/vault/stickllm-vault.img", root: SSD + "/vault", source: "host_scan", score: 100, size: 34359738368, luks: true },
    { blob: SSD + "/stickllm-vault.img", root: SSD, source: "host_scan", score: 100, size: 17179869184, luks: true },
  ],
};

for (const rel of ["ui/app.js", "overlay/opt/stickllm/ui/app.js"]) {
  const src = fs.readFileSync(path.join(__dirname, "..", rel), "utf8");
  const cut = (a, b) => { const i = src.indexOf(a), j = src.indexOf(b, i); assert.ok(i >= 0 && j > i, rel + ": " + a); return src.slice(i, j); };
  const helpers = cut("function vaultFindList(found)", "/** Mount host SSDs (never format)");
  const probeSrc = cut("async function probeBootVault() {", "/** Prior vault found but locked");

  const api = new Function(`${helpers}; return { vaultFindList, vaultFindMatch };`)();
  const { vaultFindList, vaultFindMatch } = api;

  // Real find-vault payload from the lab: best + candidates, no hits/exists/blob.
  assert.strictEqual(vaultFindList(NINK).length, 2, rel);
  assert.strictEqual(vaultFindList(NINK)[0].root, SSD + "/vault", rel);
  assert.ok(vaultFindMatch(NINK, [SSD + "/vault"]), rel + ": wizard default vault folder must match");
  assert.ok(vaultFindMatch(NINK, [SSD + "/vault/"]), rel + ": trailing slash");
  assert.ok(vaultFindMatch(NINK, [SSD]), rel + ": drive-root vault");
  assert.strictEqual(vaultFindMatch(NINK, ["/mnt/stickllm-data/vault"]), null, rel + ": other drive has no vault");
  assert.strictEqual(vaultFindMatch(NINK, []), null, rel);
  assert.strictEqual(vaultFindMatch({ ok: true, best: null, candidates: [] }, [SSD + "/vault"]), null, rel);
  assert.strictEqual(vaultFindMatch(null, [SSD]), null, rel);

  // best alone (no candidates) still counts.
  assert.ok(vaultFindMatch({ best: NINK.best }, [SSD + "/vault"]), rel);
  // Legacy shapes keep working.
  assert.ok(vaultFindMatch({ hits: [SSD + "/vault/stickllm-vault.img"] }, [SSD + "/vault"]), rel);
  assert.ok(vaultFindMatch({ vaults: [{ path: SSD + "/vault/stickllm-vault.img" }] }, [SSD + "/vault"]), rel);
  assert.ok(vaultFindMatch({ blob: SSD + "/vault/stickllm-vault.img" }, [SSD + "/vault"]), rel);
  // Damaged (non-LUKS) blobs are listed (ISS-096) but never lead a healthy one.
  const mixed = { candidates: [
    { blob: "/a/stickllm-vault.img", root: "/a", luks: false },
    { blob: "/b/stickllm-vault.img", root: "/b", luks: true },
  ] };
  assert.strictEqual(vaultFindList(mixed)[0].root, "/b", rel);
  assert.ok(vaultFindMatch(mixed, ["/a"]), rel + ": damaged blob still found at its folder");

  // probeBootVault: SSD mounted, USB DATA empty, find-vault answers best/candidates only.
  const run = async (found, drives) => {
    const calls = [];
    const control = async (action, params) => {
      calls.push(action);
      if (action === "storage_targets") return { drives, unmounted: [] };
      if (action === "vault_find") return found;
      if (action === "setup_status") return { ok: true, blob: "", blob_exists: false };
      return { ok: true };
    };
    const el = { value: "" };
    const $ = () => el;
    const refreshSetupState = async () => ({ blob: "", blob_exists: false });
    const probe = new Function("control", "$", "refreshSetupState", `${helpers}\n${probeSrc}\nreturn probeBootVault;`)(control, $, refreshSetupState);
    return { out: await probe(), el, calls };
  };
  const drives = [
    { id: "stick-data", kind: "stick", path: "/mnt/stickllm-data", suggested_vault: "/mnt/stickllm-data/vault" },
    { id: "host:sda2", kind: "ssd", path: SSD, suggested_vault: SSD + "/vault" },
  ];
  (async () => {
    const r = await run(NINK, drives);
    assert.strictEqual(r.out.found, true, rel + ": existing SSD vault must be found at boot");
    assert.strictEqual(r.out.path, SSD + "/vault", rel);
    assert.strictEqual(r.out.blob, SSD + "/vault/stickllm-vault.img", rel);
    assert.strictEqual(r.el.value, SSD + "/vault", rel);
    const none = await run({ ok: true, best: null, candidates: [] }, drives);
    assert.strictEqual(none.out.found, false, rel + ": no vault anywhere -> not found");
    console.log("ok " + rel);
  })().catch((e) => { console.error(e); process.exit(1); });
}
