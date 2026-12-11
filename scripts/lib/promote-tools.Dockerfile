# ISS-308 / PROMO1: offline tools for scripts/promote-to-prod.py (built once with network:
#   promote-to-prod.py tools-image). The promotion itself runs this image with --network none.
# Same base as the bake (debian:bookworm), so mke2fs/mksquashfs defaults match build-ab-image.sh.
FROM debian:bookworm
RUN apt-get update -qq \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
      squashfs-tools xorriso e2fsprogs util-linux python3 initramfs-tools-core cpio zstd xz-utils \
 && rm -rf /var/lib/apt/lists/*
# Fail the image build, not the promotion, if this squashfs-tools lacks an option the repack needs.
RUN mksquashfs -help 2>&1 | grep -q -- '-mkfs-time' \
 && mksquashfs -help 2>&1 | grep -q -- '-no-progress' \
 && unsquashfs -help 2>&1 | grep -q -- '-strict-errors' \
 && unsquashfs -help 2>&1 | grep -q -- '-lln' \
 && command -v unmkinitramfs debugfs fallocate xorriso python3 >/dev/null
