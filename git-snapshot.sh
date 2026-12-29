#!/bin/sh
set -eu

cd "$(dirname "$0")"
# Only this job uses the original HA deploy identity. SSH handles it directly.
export GIT_SSH_COMMAND='ssh -i /config/.ssh/id_ed25519 -o IdentitiesOnly=yes -o IdentityAgent=none -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=8 -o UserKnownHostsFile=/config/.ssh/known_hosts'
exec python3 -B tools/git_snapshot.py
