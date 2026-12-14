#!/bin/bash
# Assemble the v0.8.16 partitioned A/B disk image from the OS-only live ISO.
# Runs inside a debian:bookworm build container (no loop devices needed).
#
#   build-ab-image.sh <source.iso> <out.img> <version>
#
# Environment:
#   REPO         repo checkout (default /stickllm, read-only is fine)
#   WORK         scratch directory with ~20 GB free (default /work/ab-image)
#   MODEL_GGUF   file name under $REPO/models/appagent copied into the Data partition
#   SKIP_APT=1   tools are already installed
#
# Layout comes from overlay/usr/local/lib/stickllm_layout.py (single source of truth).
set -euo pipefail

ISO="${1:?source iso}"
OUT="${2:?output image}"
VERSION="${3:?version}"
REPO="${REPO:-/stickllm}"
WORK="${WORK:-/work/ab-image}"
MODEL_GGUF="${MODEL_GGUF:-Spark-X2.6-4B-Q8_0.gguf}"
TOOL="python3 ${REPO}/scripts/lib/ab_image_tool.py"

if [[ "${SKIP_APT:-0}" != "1" ]]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends \
    xorriso mtools dosfstools e2fsprogs fdisk grub-efi-amd64-bin grub-common python3 file >/dev/null
fi

rm -rf "$WORK"
mkdir -p "$WORK/osa" "$WORK/data/stickllm/models/appagent" "$WORK/esp"
IMG="$WORK/stickllm.img"

echo "[ab-image] extracting OS files from ${ISO}"
xorriso -osirrox on -indev "$ISO" -extract /live "$WORK/osa/live" 2>&1 | tail -n 2
for f in vmlinuz initrd.img filesystem.squashfs; do
  src="$WORK/osa/live/$f"
  if [[ -L "$src" ]]; then
    real="$(readlink -f "$src")"
    rm -f "$src"
    cp -f "$real" "$src"
  fi
  [[ -f "$src" ]] || { echo "ERROR: ISO has no live/$f"; exit 1; }
done
find "$WORK/osa/live" -mindepth 1 -maxdepth 1 \
  ! -name vmlinuz ! -name initrd.img ! -name filesystem.squashfs -exec rm -rf {} +
$TOOL slot-manifest "$WORK/osa" "$VERSION"

# A0PRE1: when $A0_DATA_SEED is set, stage the expanded tree only (no compressed
# agent-zero tar.parts on Data). Otherwise extract the ISO bundle for docker load.
PIN_FILE="${REPO}/overlay/usr/local/share/stickllm/agent-zero.pin"
SEED_ARGS=()
BUNDLE_ARGS=()
if [[ -n "${A0_DATA_SEED:-}" ]]; then
  if [[ ! -d "$A0_DATA_SEED" ]]; then
    echo "ERROR: A0_DATA_SEED=$A0_DATA_SEED is not a directory" >&2
    exit 1
  fi
  SEED_ARGS=(--seed "$A0_DATA_SEED")
  echo "[ab-image] A0PRE1 staging expanded Data seed from ${A0_DATA_SEED} (no compressed bundle)"
else
  echo "[ab-image] extracting Agent Zero compressed bundle"
  xorriso -osirrox on -indev "$ISO" -extract /stickllm/agent-zero "$WORK/data/stickllm/agent-zero" 2>&1 | tail -n 2
  test -f "$WORK/data/stickllm/agent-zero/bundle.json"
  BUNDLE_ARGS=(--bundle "$WORK/data/stickllm/agent-zero")
fi
python3 "${REPO}/scripts/lib/a0_data_seed.py" stage \
  --data-root "$WORK/data" \
  --pin "$PIN_FILE" \
  "${BUNDLE_ARGS[@]}" \
  "${SEED_ARGS[@]}"
test -f "$WORK/data/stickllm/agent-zero/PREINSTALLED.json"
# A0ML1 / ISS-341: A/B IMG has no ISO9660 /stickllm/agent-zero medium. Put
# MiniLM on Data next to PREINSTALLED so minilm_bundle_dir finds it offline.
MINILM_DST="$WORK/data/stickllm/agent-zero/minilm"
mkdir -p "$(dirname "$MINILM_DST")"
if [[ ! -f "$MINILM_DST/files/model.safetensors" ]]; then
  if [[ -n "${MINILM_BUNDLE:-}" && -f "${MINILM_BUNDLE}/files/model.safetensors" ]]; then
    echo "[ab-image] A0ML1 staging MiniLM from MINILM_BUNDLE=${MINILM_BUNDLE}"
    rm -rf "$MINILM_DST"
    cp -a "$MINILM_BUNDLE" "$MINILM_DST"
  elif [[ -d /stickllm-out/cache/minilm ]]; then
    echo "[ab-image] A0ML1 packing MiniLM from /stickllm-out/cache/minilm"
    rm -rf "$MINILM_DST"
    python3 "${REPO}/scripts/lib/minilm_bundle.py" pack \
      /stickllm-out/cache/minilm "$MINILM_DST"
  else
    # Last resort: extract from the source ISO if the hybrid still carries it.
    echo "[ab-image] A0ML1 extracting MiniLM from ISO /stickllm/agent-zero/minilm"
    rm -rf "$MINILM_DST"
    mkdir -p "$MINILM_DST"
    if ! xorriso -osirrox on -indev "$ISO" \
      -extract /stickllm/agent-zero/minilm "$MINILM_DST" 2>&1 | tail -n 5; then
      echo "ERROR: A0ML1 MiniLM missing — set MINILM_BUNDLE or bake-cache minilm" >&2
      exit 1
    fi
  fi
fi
test -f "$MINILM_DST/files/model.safetensors" \
  || { echo "ERROR: A0ML1 staged MiniLM missing model.safetensors" >&2; exit 1; }
test -f "$MINILM_DST/minilm.json" \
  || { echo "ERROR: A0ML1 staged MiniLM missing minilm.json" >&2; exit 1; }
echo "[ab-image] A0ML1 MiniLM on Data: $(du -sh "$MINILM_DST" | awk '{print $1}')"
# Refuse if expanded seed path still left tar.parts on Data.
if [[ -n "${A0_DATA_SEED:-}" ]]; then
  if compgen -G "$WORK/data/stickllm/agent-zero/agent-zero.tar.part-*" >/dev/null 2>&1; then
    echo "ERROR: compressed A0 bundle parts present under Data while expanded seed was staged" >&2
    exit 1
  fi
  # Fast fail: dest unique must stay near source (A0HL1). Printed for bake logs.
  # (stage() already asserts; this re-checks and logs sizes for the console.)
  export AB_REPO_ROOT="$REPO"
  export AB_SEED_SRC="$A0_DATA_SEED"
  export AB_SEED_DST="$WORK/data/stickllm/a0-seed"
  python3 - <<'PY'
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.environ["AB_REPO_ROOT"]) / "scripts" / "lib"))
from a0_data_seed import (
    assert_seed_copy_not_expanded,
    _overlay2_l_symlink_count,
)

seed = Path(os.environ["AB_SEED_SRC"])
dest = Path(os.environ["AB_SEED_DST"])
gate = assert_seed_copy_not_expanded(seed, dest)
print(
    f"[ab-image] A0HL1 seed unique src={gate['src_unique_bytes']} "
    f"dst={gate['dst_unique_bytes']} path_sum src={gate['src_path_sum_bytes']} "
    f"dst={gate['dst_path_sum_bytes']}"
)
# A0SYM1: refuse shipping an expanded seed with empty overlay2/l (bake gate on
# the real staged Data tree, not only unit tests).
src_l = int(gate.get("src_overlay2_l_symlinks") or _overlay2_l_symlink_count(seed))
dst_l = int(gate.get("dst_overlay2_l_symlinks") or _overlay2_l_symlink_count(dest))
print(f"[ab-image] A0SYM1 overlay2/l symlinks src={src_l} dst={dst_l}")
layer_dirs = 0
o2 = dest / "overlay2"
if o2.is_dir():
    for ent in o2.iterdir():
        if ent.name == "l":
            continue
        if ent.is_dir() and not ent.is_symlink():
            layer_dirs += 1
if layer_dirs > 0 and dst_l <= 0:
    print(
        f"ERROR: A0SYM1 staged a0-seed has {layer_dirs} overlay2 layers but "
        f"overlay2/l symlink count is {dst_l} — refuse bake (empty shortlink farm)",
        file=sys.stderr,
    )
    sys.exit(1)
if src_l > 0 and dst_l < src_l:
    print(
        f"ERROR: A0SYM1 overlay2/l symlinks dropped ({dst_l} < source {src_l})",
        file=sys.stderr,
    )
    sys.exit(1)
PY
  # A0BOOT1 / ISS-346: optional end-to-end start from staged seed → :5099 HTTP 200.
  # Proposed for next Nink GO — enable with A0_BAKE_BOOT_GATE=1 (default off so
  # current bake hosts are not blocked until the sandbox path is proven).
  if [[ "${A0_BAKE_BOOT_GATE:-0}" == "1" ]]; then
    echo "[ab-image] A0BOOT1: starting seed boot gate (require :5099 HTTP 200)"
    bash "$REPO/scripts/lib/a0_bake_boot_gate.sh" \
      --seed "$WORK/data/stickllm/a0-seed" \
      --entrypoint "$REPO/overlay/usr/local/bin/stickllm-agent-entrypoint"
  else
    echo "[ab-image] A0BOOT1: skipped (set A0_BAKE_BOOT_GATE=1 on next GO to require :5099)"
  fi
fi
test -f "${REPO}/models/appagent/${MODEL_GGUF}"
cp -f "${REPO}/models/appagent/${MODEL_GGUF}" "$WORK/data/stickllm/models/appagent/${MODEL_GGUF}"
# Staged Data payload must leave ≥1 GiB headroom in DATA_FLASH_MIB.
export AB_DATA_ROOT="$WORK/data"
export AB_REPO_ROOT="$REPO"
python3 - <<'PY'
import os
import sys
from pathlib import Path

repo = Path(os.environ["AB_REPO_ROOT"])
sys.path.insert(0, str(repo / "scripts" / "lib"))
from a0_data_preinstall import (
    CURRENT_DATA_FLASH_MIB,
    DATA_FLASH_HEADROOM_BYTES,
    data_flash_usable_bytes,
    staged_data_fits,
)
from a0_data_seed import seed_tree_bytes, seed_tree_path_sum_bytes

data = Path(os.environ["AB_DATA_ROOT"])
total = 0
seen: set[tuple[int, int]] = set()
path_sum = 0
for p in data.rglob("*"):
    if not p.is_file() or p.is_symlink():
        continue
    st = p.stat()
    path_sum += st.st_size
    key = (st.st_dev, st.st_ino)
    if key in seen:
        continue
    seen.add(key)
    total += st.st_size
usable = data_flash_usable_bytes()
print(
    f"[ab-image] Data staged unique bytes={total} path_sum={path_sum} "
    f"usable={usable} (DATA_FLASH_MIB={CURRENT_DATA_FLASH_MIB} "
    f"headroom={DATA_FLASH_HEADROOM_BYTES})"
)
if not staged_data_fits(total):
    print(
        f"ERROR: staged Data payload {total} exceeds usable flash "
        f"{usable} (DATA_FLASH_MIB minus 1 GiB headroom)",
        file=sys.stderr,
    )
    sys.exit(1)
# Fail fast if unique ≈ path_sum and huge — hardlinks were expanded into real copies.
seed = data / "stickllm" / "a0-seed"
if seed.is_dir():
    su = seed_tree_bytes(seed)
    sp = seed_tree_path_sum_bytes(seed)
    if su > (1 << 30) and sp > 0 and su * 100 >= sp * 90:
        # unique within 10% of path-sum on a multi-GiB tree ⇒ almost no hardlinks left
        if su > 20 * (1 << 30):
            print(
                f"ERROR: a0-seed looks hardlink-expanded "
                f"(unique={su} path_sum={sp})",
                file=sys.stderr,
            )
            sys.exit(1)
PY
chmod -R u=rwX,go=rX "$WORK/data" "$WORK/osa"

eval "$($TOOL offsets)"
# EXIT 127 / silent Data failure (v0.8.17 bake): Docker volume ENOSPC or daemon death
# during the large Data mke2fs was indistinguishable under set -e + mke2fs -q. Require
# headroom and print df; drop -q so mke2fs errors surface.
need_bytes=$(( IMAGE_BYTES + P5_BYTES / 4 + 2 * 1024 * 1024 * 1024 ))
avail_kb="$(df -Pk "$(dirname "$IMG")" | awk 'NR==2{print $4}')"
avail_bytes=$(( avail_kb * 1024 ))
echo "[ab-image] scratch $(dirname "$IMG"): avail=${avail_bytes} need~=${need_bytes}"
df -h "$(dirname "$IMG")" "$WORK" 2>/dev/null || df -h
if (( avail_bytes < need_bytes )); then
  echo "ERROR: not enough free space for ${IMAGE_BYTES}-byte image + Data populate (avail=${avail_bytes})" >&2
  exit 1
fi
echo "[ab-image] creating ${IMAGE_BYTES}-byte image"
truncate -s "$IMAGE_BYTES" "$IMG"
$TOOL sfdisk-script | sfdisk --quiet --no-reread --no-tell-kernel "$IMG"

mkext4() { # label offset bytes dir
  local label="$1" offset="$2" bytes="$3" dir="$4"
  echo "[ab-image] mke2fs label=${label} offset=${offset} bytes=${bytes} dir=${dir}"
  # No -q: prior silent EXIT 127 at Data left no mke2fs diagnostics.
  mke2fs -t ext4 -F -m 1 -L "$label" -E "offset=${offset},lazy_itable_init=1" -d "$dir" \
    "$IMG" "$(( bytes / 1024 ))k"
}
echo "[ab-image] OS slot A"
mkext4 "$P2_LABEL" "$P2_OFFSET" "$P2_BYTES" "$WORK/osa"
echo "[ab-image] OS slot B (empty until the first update)"
mkdir -p "$WORK/osb-empty"
mkext4 "$P3_LABEL" "$P3_OFFSET" "$P3_BYTES" "$WORK/osb-empty"
echo "[ab-image] Data"
mkext4 "$P5_LABEL" "$P5_OFFSET" "$P5_BYTES" "$WORK/data"

echo "[ab-image] boot partition"
# ISS-191: never configfile with an empty ($esp). Real UEFI USB can be late;
# retry the file search before giving up. QEMU's fast USB hid this.
cat > "$WORK/embed.cfg" <<'EOF'
insmod search_fs_file
insmod echo
set esp=
search --no-floppy --file /EFI/stickllm/grub.cfg --set=esp
if [ -z "$esp" ]; then sleep 2; search --no-floppy --file /EFI/stickllm/grub.cfg --set=esp; fi
if [ -z "$esp" ]; then sleep 3; search --no-floppy --file /EFI/stickllm/grub.cfg --set=esp; fi
if [ -z "$esp" ]; then
  echo "StickLLM: boot partition not found"
  sleep 10
else
  configfile ($esp)/EFI/stickllm/grub.cfg
fi
EOF
grub-mkstandalone -O x86_64-efi -o "$WORK/BOOTX64.EFI" \
  --modules="part_gpt part_msdos fat ext2 search search_label search_fs_file normal linux gzio loadenv test echo configfile sleep all_video gfxterm png font terminal" \
  --locales="" --themes="" --fonts="" \
  "boot/grub/grub.cfg=$WORK/embed.cfg"
$TOOL grubenv "$WORK/grubenv"
tr -d '\r' < "$REPO/boot/grub-ab.cfg" > "$WORK/grub.cfg"

export MTOOLS_SKIP_CHECK=1
ESPIMG="${IMG}@@${P1_OFFSET}"
mformat -i "$ESPIMG" -T "$(( P1_BYTES / 512 ))" -F -v "$P1_LABEL" ::
mmd -i "$ESPIMG" ::EFI ::EFI/BOOT ::EFI/stickllm
mcopy -i "$ESPIMG" "$WORK/BOOTX64.EFI" ::EFI/BOOT/BOOTX64.EFI
mcopy -i "$ESPIMG" "$WORK/grub.cfg" ::EFI/stickllm/grub.cfg
mcopy -i "$ESPIMG" "$WORK/grubenv" ::EFI/stickllm/grubenv
if [[ -f /usr/share/grub/unicode.pf2 ]]; then
  mcopy -i "$ESPIMG" /usr/share/grub/unicode.pf2 ::EFI/stickllm/unicode.pf2
fi
if [[ -d "$REPO/boot/grub/theme" ]]; then
  mcopy -s -i "$ESPIMG" "$REPO/boot/grub/theme" ::EFI/stickllm/theme
fi

echo "[ab-image] checks"
sfdisk -J "$IMG" > "$WORK/table.json"
$TOOL validate "$WORK/table.json" "$IMAGE_BYTES"
dd if="$IMG" of="$WORK/esp.fat" bs=1M skip="$(( P1_OFFSET / 1048576 ))" count="$(( P1_BYTES / 1048576 ))" status=none
fsck.fat -n "$WORK/esp.fat" | tail -n 3
esp_label="$(fatlabel "$WORK/esp.fat" 2>/dev/null | tr -d "[:space:]")"
if [[ "$esp_label" != "$P1_LABEL" ]]; then
  echo "ERROR: boot partition label is ${esp_label:-unreadable}, expected ${P1_LABEL} (FAT labels hold 11 characters)"; exit 1
fi
rm -f "$WORK/esp.fat"
for p in 2 3 5; do
  off="P${p}_OFFSET"
  e2fsck -fn "${IMG}?offset=${!off}" 2>&1 | tail -n 1
done
dump_check() {
  local rel="$1"
  debugfs -R "stat /${rel}" "${IMG}?offset=${P2_OFFSET}" >/dev/null 2>&1 || { echo "ERROR: /${rel} missing from slot A"; exit 1; }
}
dump_check live/vmlinuz
dump_check live/initrd.img
dump_check live/filesystem.squashfs
dump_check SLOT-MANIFEST

echo "[ab-image] writing ${OUT}"
mkdir -p "$(dirname "$OUT")"
cp --sparse=always -f "$IMG" "$OUT"
rm -rf "$WORK"
ls -l "$OUT"
