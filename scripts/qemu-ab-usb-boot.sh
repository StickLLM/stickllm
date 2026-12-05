#!/bin/bash
# Boot an A/B StickLLM image under QEMU/OVMF as a removable USB stick.
#
# ISS-191/192: attach with usb-storage,removable=on (not virtio/-drive if=virtio).
# A fast virtio root can hide empty-($osroot) and late-label races that real UEFI USB hits.
# Usage: scripts/qemu-ab-usb-boot.sh <image.img> <virtual-disk-size> [extra qemu args]
# Example: scripts/qemu-ab-usb-boot.sh out/v0.8.16/StickLLM-v0.8.16.img 64G
set -euo pipefail
IMG="${1:?image path}"; SIZE="${2:?virtual size e.g. 64G}"; shift 2
if ! command -v qemu-system-x86_64 >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends qemu-system-x86 qemu-utils ovmf openssh-client sshpass netcat-openbsd python3 >/dev/null
fi
W="${QEMU_AB_WORKDIR:-/vm}"
mkdir -p "$W"
rm -f "$W/disk.qcow2"
qemu-img create -q -f qcow2 -b "$IMG" -F raw "$W/disk.qcow2" "$SIZE"
cp -f /usr/share/OVMF/OVMF_VARS_4M.fd "$W/vars.fd" 2>/dev/null || cp -f /usr/share/OVMF/OVMF_VARS.fd "$W/vars.fd"
CODE=/usr/share/OVMF/OVMF_CODE_4M.fd; [ -f "$CODE" ] || CODE=/usr/share/OVMF/OVMF_CODE.fd
rm -f /tmp/mon.sock "$W/serial.log"
# USB-style disk on purpose (ISS-191). Do not switch this to virtio without a
# matching real-firmware USB boot check.
qemu-system-x86_64 -enable-kvm -cpu host -machine q35 -m "${VM_MEM:-8G}" -smp 6 \
  -drive if=pflash,format=raw,readonly=on,file="$CODE" -drive if=pflash,format=raw,file="$W/vars.fd" \
  -device qemu-xhci -drive file="$W/disk.qcow2",format=qcow2,if=none,id=stick \
  -device usb-storage,drive=stick,removable=on,serial=VMSTICK0001 \
  -device virtio-vga -display none -vnc 127.0.0.1:1 \
  -nic user,hostfwd=tcp::2222-:22,hostfwd=tcp::8080-:80 \
  -monitor unix:/tmp/mon.sock,server,nowait -serial file:"$W/serial.log" -daemonize "$@"
echo started
