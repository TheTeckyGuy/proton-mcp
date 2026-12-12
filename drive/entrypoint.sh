#!/usr/bin/env bash
# Proton Drive MCP container entrypoint.
#   login <account>  : sign an account in (prints a link to open on any device)
#   logout <account> : sign it out and delete its local data
#   run              : the MCP server (default)
# Each account has its own CLI data dir and password store (the session) under /data/accounts/<account>;
# one GPG key without passphrase in /data/gnupg encrypts them all.
set -euo pipefail

ACCOUNTS=/data/accounts

use_account() {
  [[ "${1:-}" =~ ^[a-z0-9_-]{1,32}$ ]] || { echo "usage: login|logout <account>  (a-z, 0-9, _ and -, up to 32)" >&2; exit 2; }
  export PROTON_DRIVE_CACHE_DIR="$ACCOUNTS/$1" PASSWORD_STORE_DIR="$ACCOUNTS/$1/pass"
}

clean_gpg_locks() {
  # A fresh container runs no gpg process, so locks/sockets on the volume are stale
  # (left by `login` or a crash) and would make gpg hang on them.
  rm -f "$GNUPGHOME"/S.* "$GNUPGHOME"/.#lk* "$GNUPGHOME"/public-keys.d/*.lock "$GNUPGHOME"/public-keys.d/.#lk*
}

init_store() {
  install -d -m 700 "$GNUPGHOME" "$PROTON_DRIVE_CACHE_DIR"
  clean_gpg_locks
  if ! gpg --batch --list-secret-keys proton-drive-mcp >/dev/null 2>&1; then
    echo "[entrypoint] generating the GPG key for the session store"
    gpg --batch --generate-key <<'PARAMS'
%no-protection
Key-Type: EDDSA
Key-Curve: ed25519
Subkey-Type: ECDH
Subkey-Curve: cv25519
Name-Real: proton-drive-mcp
Expire-Date: 0
%commit
PARAMS
  fi
  [ -f "$PASSWORD_STORE_DIR/.gpg-id" ] || pass init proton-drive-mcp >/dev/null
}

case "${1:-run}" in
  login)
    use_account "${2:-}"
    init_store
    echo "Open the sign-in link below on any device and sign in; keep this running until it finishes."
    exec proton-drive auth login
    ;;
  logout)
    use_account "${2:-}"
    clean_gpg_locks
    proton-drive auth logout
    rm -rf "$PROTON_DRIVE_CACHE_DIR"
    echo "[entrypoint] $2 signed out; its local data is deleted"
    ;;
  run)
    clean_gpg_locks
    exec python /app/server.py
    ;;
  *)
    exec "$@"
    ;;
esac
