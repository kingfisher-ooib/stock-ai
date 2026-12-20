#!/bin/zsh
# Prepare, but do not enable, restricted host -> guest capture control.
set -eu

bridge='/Volumes/My Shared Files/utm-visitor-bridge'
public_key="$bridge/control/host_capture_ed25519.pub"
wrapper="$HOME/.local/bin/stock-pj-capture-request"
authorized="$HOME/.ssh/authorized_keys"
agent_source="$bridge/tools/automation/utm/guest/com.yuki.stock-pj.utm-host-capture-agent.plist"
agent_target="$HOME/Library/LaunchAgents/com.yuki.stock-pj.utm-host-capture-agent.plist"

[[ -f "$public_key" ]] || { print -u2 'HOST_PUBLIC_KEY_NOT_FOUND'; exit 66; }
mkdir -p "$HOME/.ssh" "$HOME/.local/bin" "$bridge/control/inbox" "$bridge/control/results"
chmod 700 "$HOME/.ssh" "$HOME/.local/bin"
# `install` is supplied by Command Line Tools on some minimal macOS guests.
# Do not trigger that optional developer-tools installation: copying and
# tightening mode are both available in the base OS.
cp "$bridge/tools/automation/utm/guest/stock-pj-capture-request" "$wrapper"
chmod 700 "$wrapper"

[[ -f "$agent_source" ]] || { print -u2 'HOST_CAPTURE_AGENT_SOURCE_NOT_FOUND'; exit 67; }
mkdir -p "$HOME/Library/LaunchAgents"
cp "$agent_source" "$agent_target"
if ! launchctl print "gui/$(id -u)/com.yuki.stock-pj.utm-host-capture-agent" >/dev/null 2>&1; then
  launchctl bootstrap "gui/$(id -u)" "$agent_target"
else
  # The Ruby program is read at process start. Reload an already-registered
  # agent after replacing its source, so deployment cannot silently leave an
  # older in-memory reliability policy running.
  launchctl kickstart -k "gui/$(id -u)/com.yuki.stock-pj.utm-host-capture-agent"
fi

line="restrict,command=\"$wrapper\",no-agent-forwarding,no-port-forwarding,no-pty,no-user-rc,no-X11-forwarding $(cat "$public_key") stock-pj-utm-capture-v1"
touch "$authorized"
chmod 600 "$authorized"
grep -v ' stock-pj-utm-capture-v1$' "$authorized" > "$authorized.tmp" || true
print -r -- "$line" >> "$authorized.tmp"
mv "$authorized.tmp" "$authorized"

ip=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)
[[ -n "$ip" ]] || { print -u2 'GUEST_IPV4_NOT_FOUND'; exit 69; }
fingerprint=$(ssh-keygen -lf "$public_key" | awk '{print $2}')
print -r -- "{\"schema\":\"stock-ai-utm-guest-endpoint-1\",\"host\":\"$ip\",\"port\":22,\"user\":\"$USER\",\"public_key_fingerprint\":\"$fingerprint\",\"orders\":0,\"qualified_for_real_data\":false}" > "$bridge/control/guest-endpoint.json"
print 'HOST_CONTROL_AND_CAPTURE_AGENT_PREPARED'
