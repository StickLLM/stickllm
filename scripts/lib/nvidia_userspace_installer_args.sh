#!/bin/bash
# Shared nvidia-installer userspace argv builder (ISS-316 / LEG580).
# Sourced by nvidia-run-pin-install.sh and by unit tests.
#
# Usage:
#   stickllm_nvidia_userspace_installer_args <tmpdir> [userspace_prefix]
# Prints one argv token per line. Empty prefix → system (main) install.
#
# Never pass --library-path-prefix: neither R580 (580.119.02) nor R620
# (620.85.02) nvidia-installer accepts it (bake-1 fail 2026-12-12).
# Libraries land under --opengl-prefix/--utility-prefix + --*-libdir=lib,
# matching stickllm-nvidia-select's prefix/lib + prefix/bin layout.

stickllm_nvidia_userspace_installer_args() {
  local tmpdir="${1:?tmpdir required}"
  local prefix="${2:-}"
  local -a args=(
    --silent
    --accept-license
    --no-questions
    --ui=none
    --no-x-check
    --no-nouveau-check
    --no-kernel-module
    --no-cc-version-check
    --no-systemd
    --tmpdir="${tmpdir}"
  )
  if [[ -n "${prefix}" ]]; then
    args+=(
      --no-install-libglvnd
      --no-install-compat32-libs
      --utility-prefix="${prefix}"
      --utility-libdir=lib
      --installer-prefix="${prefix}"
      --opengl-prefix="${prefix}"
      --opengl-libdir=lib
      --compat32-prefix="${prefix}"
      --compat32-libdir=lib
      --documentation-prefix="${prefix}"
      --application-profile-path="${prefix}/share"
    )
  else
    args+=(--install-libglvnd --disable-nouveau)
  fi
  local a
  for a in "${args[@]}"; do
    printf '%s\n' "${a}"
  done
}
