# 0.6.1: Terminal mode console (tty1 autologin). Short banner without secrets;
# F10 shows the SSH password, F9 the pair code (stickllm-show-secrets).
case "$-" in *i*) ;; *) return 0 2>/dev/null || exit 0 ;; esac
if [ -n "${BASH_VERSION:-}" ] && grep -qw 'stickllm.ssh' /proc/cmdline 2>/dev/null; then
  # bind -x runs with readline's raw TTY settings; give the grant a sane line mode on
  # the console TTY, restore readline's afterwards, then show where to SSH (item 13).
  _stickllm_f10() {
    local _st _ip
    _st="$(stty -g </dev/tty 2>/dev/null)"
    stty sane </dev/tty 2>/dev/null
    /usr/local/bin/stickllm-ssh-grant </dev/tty >/dev/tty 2>/dev/tty
    _ip="$(/usr/local/bin/stickllm-lan-ip --wait 5 2>/dev/null | tr -d '[:space:]')"
    if [ -n "$_ip" ]; then
      printf '  SSH:  ssh stickllm-test@%s\n' "$_ip" >/dev/tty
    else
      printf '  SSH:  no LAN IP yet (cable, or stickllm-wifi-setup)\n' >/dev/tty
    fi
    [ -n "$_st" ] && stty "$_st" </dev/tty 2>/dev/null
    return 0
  }
  bind -x '"\e[21~": _stickllm_f10' 2>/dev/null
  bind -x '"\e[20~": /usr/local/bin/stickllm-show-secrets pair' 2>/dev/null
  if [ "$(tty 2>/dev/null)" = "/dev/tty1" ] && [ -z "${STICKLLM_TERM_BANNER_DONE:-}" ]; then
    export STICKLLM_TERM_BANNER_DONE=1
    # stickllm-net-up.service brings up wired / Wi-Fi; give DHCP a moment.
    _ip="$(/usr/local/bin/stickllm-lan-ip --wait 20 2>/dev/null | tr -d '[:space:]')"
    printf '\n  StickLLM Terminal - root console\n'
    printf '  LAN IP:  %s\n' "${_ip:-waiting for the network (cable, or stickllm-wifi-setup)}"
    printf '  SSH:     ssh stickllm-test@%s\n' "${_ip:-<lan-ip>}"
    if [ -z "$_ip" ]; then
      printf '  Saved Wi-Fi lives in the encrypted vault: stickllm-vault unlock, then it connects.\n'
    fi
    printf '  F10 = SSH grant (vault passcode)   F9 = pair code   stickllm-status = health\n\n'
    unset _ip
  fi
fi
