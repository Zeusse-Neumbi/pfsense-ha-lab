#!/bin/sh
set -eu

# Host authorized_keys is mounted read-only by harness/e04-server.sh.
mkdir -p /root/.ssh /run/sshd
if [ -s /run/e04/authorized_keys ]; then
  cp /run/e04/authorized_keys /root/.ssh/authorized_keys
  chmod 700 /root/.ssh
  chmod 600 /root/.ssh/authorized_keys
else
  echo "e04-server: missing /run/e04/authorized_keys mount" >&2
  exit 1
fi

ssh-keygen -A >/dev/null
iperf3 -s -D --logfile /tmp/iperf3.log

exec /usr/sbin/sshd -D -e \
  -o PermitRootLogin=prohibit-password \
  -o PasswordAuthentication=no \
  -o PubkeyAuthentication=yes \
  -o UseDNS=no \
  -o PrintMotd=no \
  -o PidFile=/run/sshd.pid
