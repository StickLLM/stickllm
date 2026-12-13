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

echo "[ab-image] extracting Agent Zero bundle"
xorriso -osirrox on -indev "$ISO" -extract /stickllm/agent-zero "$WORK/data/stickllm/agent-zero" 2>&1 | tail -n 2
test -f "$WORK/data/stickllm/agent-zero/bundle.json"
# A0PRE1 (ISS-330): A0 stays on Data (≤5 GiB). Verify bundle, write PREINSTALLED
# marker; stage expanded Data seed from $A0_DATA_SEED when it fits the 15 GiB
# budget (skips first-boot docker load / unpack). Never re-enable OS squashfs seed.
PIN_FILE="${REPO}/overlay/usr/local/share/stickllm/agent-zero.pin"
SEED_ARGS=()
if [[ -n "${A0_DATA_SEED:-}" ]]; then
  if [[ ! -d "$A0_DATA_SEED" ]]; then
    echo "ERROR: A0_DATA_SEED=$A0_DATA_SEED is not a directory" >&2
    exit 1
  fi
  SEED_ARGS=(--seed "$A0_DATA_SEED")
  echo "[ab-image] A0PRE1 staging Data seed from ${A0_DATA_SEED}"
fi
python3 "${REPO}/scripts/lib/a0_data_seed.py" stage \
  --data-root "$WORK/data" \
  --pin "$PIN_FILE" \
  --bundle "$WORK/data/stickllm/agent-zero" \
  "${SEED_ARGS[@]}"
test -f "$WORK/data/stickllm/agent-zero/PREINSTALLED.json"
test -f "${REPO}/models/appagent/${MODEL_GGUF}"
cp -f "${REPO}/models/appagent/${MODEL_GGUF}" "$WORK/data/stickllm/models/appagent/${MODEL_GGUF}"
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
