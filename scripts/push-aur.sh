#!/usr/bin/env bash
# Clone the AUR package, apply the same upstream update, and push master.
set -euo pipefail

if [ -z "${AUR_SSH_PRIVATE_KEY:-}" ]; then
  if [ "${GITHUB_PUSHED:-false}" = "true" ]; then
    echo "AUR_SSH_PRIVATE_KEY is not set, so the new version was not pushed to the AUR." >&2
    echo "Add the private key as a repository secret named AUR_SSH_PRIVATE_KEY." >&2
    exit 1
  fi
  echo "AUR_SSH_PRIVATE_KEY is not set; skipping the AUR. Nothing new to publish today."
  exit 0
fi

install -d -m 700 "${HOME}/.ssh"
key_file="${HOME}/.ssh/aur"
umask 077
printf '%s' "$AUR_SSH_PRIVATE_KEY" > "$key_file"
if [ -n "$(tail -c1 "$key_file")" ]; then
  printf '\n' >> "$key_file"
fi
chmod 600 "$key_file"

printf '%s\n' 'aur.archlinux.org ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEuBKrPzbawxA/k2g6NcyV5jmqwJ2s+zpgZGZ7tpLIcN' > "${HOME}/.ssh/known_hosts"
chmod 644 "${HOME}/.ssh/known_hosts"
fingerprint=$(ssh-keygen -lf "${HOME}/.ssh/known_hosts" | awk '{print $2}')
expected='SHA256:RFzBCUItH9LZS0cKB5UE6ceAYhBD5C8GeOBip8Z11+4'
if [ "$fingerprint" != "$expected" ]; then
  echo "AUR host key fingerprint mismatch: ${fingerprint}" >&2
  exit 1
fi

cat > "${HOME}/.ssh/config" <<'EOF'
Host aur.archlinux.org
  IdentityFile ~/.ssh/aur
  User aur
  IdentitiesOnly yes
EOF
chmod 600 "${HOME}/.ssh/config"

script_dir=$(cd "$(dirname "$0")" && pwd)
workdir=$(mktemp -d)
git clone ssh://aur@aur.archlinux.org/kodo-browser-bin.git "$workdir"
python3 "$script_dir/update-kodo-browser.py" --write --root "$workdir"
(
  cd "$workdir"
  bash "$script_dir/commit-if-changed.sh" origin HEAD:master
)
