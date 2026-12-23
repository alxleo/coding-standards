#!/usr/bin/env bash
set -euo pipefail

ssh-keygen -A
printf '%s\n' "${ORCA_SSH_PUBLIC_KEY:?}" > /home/node/.ssh/authorized_keys

# Feed the gateway credentials directly into sshd's in-memory configuration.
# Docker stores its container environment and command in inspectable metadata.
umask 077
rm -f /run/orca-sshd
mkfifo /run/orca-sshd
exec /usr/sbin/sshd -D -e -f /run/orca-sshd \
    -o AllowUsers=node -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no \
    -o UsePAM=yes -o DisableForwarding=yes -o Subsystem="sftp internal-sftp"
