#!/bin/sh
set -eu

cd "$(dirname "$0")"
# Use the existing Git/SSH identity. A scheduled job must never prompt for trust.
export GIT_SSH_COMMAND='ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=8 -o "GlobalKnownHostsFile=/etc/ssh/ssh_known_hosts /config/.ssh/known_hosts"'
exec python3 -B tools/git_snapshot.py
