#!/usr/bin/env bash
# Manage the E04 SSH + iperf3 endpoint container on lab-cloud (10.10.10.102).
#
# The container uses the host's public key (default ~/.ssh/id_ed25519.pub) for
# root key-only SSH; no secret is stored in the image or repository.  The
# fixed IP must be free on lab-cloud; the lab-cloud macvlan network is managed
# by the host Docker daemon (no sudo needed for the docker commands).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="pfsense-ha-lab-e04-server:local"
NAME="lab-e04-server"
NETWORK="${E04_NETWORK:-lab-cloud}"
IP="${E04_SERVER_IP:-10.10.10.102}"
AUTH_KEYS="${E04_AUTHORIZED_KEYS:-$HOME/.ssh/id_ed25519.pub}"

usage() {
  cat <<'USAGE'
Usage: e04-server.sh <start|stop|status|help>

  start   build the image and (re)start lab-e04-server at 10.10.10.102
  stop    remove the lab-e04-server container
  status  show container state and IP

Environment overrides:
  E04_NETWORK (default lab-cloud), E04_SERVER_IP (default 10.10.10.102),
  E04_AUTHORIZED_KEYS (default ~/.ssh/id_ed25519.pub)
USAGE
}

need_docker() {
  command -v docker >/dev/null 2>&1 || { echo "e04-server: docker missing" >&2; exit 2; }
}

case "${1:-help}" in
  start)
    need_docker
    [[ -r "$AUTH_KEYS" ]] || { echo "e04-server: public key not readable: $AUTH_KEYS" >&2; exit 2; }
    docker network inspect "$NETWORK" >/dev/null 2>&1 || { echo "e04-server: missing network $NETWORK" >&2; exit 2; }
    docker build -q -t "$IMAGE" "$ROOT/infra/docker/e04-server" >/dev/null
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    docker run -d --name "$NAME" --network "$NETWORK" --ip "$IP" --restart no \
      -v "$AUTH_KEYS:/run/e04/authorized_keys:ro" "$IMAGE" >/dev/null
    for _ in $(seq 1 20); do
      if docker exec "$NAME" sh -c 'test -f /run/sshd.pid && nc -z 127.0.0.1 22' >/dev/null 2>&1; then
        echo "e04-server: started $NAME at $IP"
        exit 0
      fi
      sleep 0.25
    done
    echo "e04-server: $NAME did not become ready" >&2
    exit 1
    ;;
  stop)
    need_docker
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    echo "e04-server: stopped $NAME"
    ;;
  status)
    need_docker
    if docker inspect "$NAME" >/dev/null 2>&1; then
      echo "e04-server: $NAME $(docker inspect -f '{{.State.Status}} {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$NAME")"
    else
      echo "e04-server: $NAME not present"
      exit 1
    fi
    ;;
  help|-h|--help) usage ;;
  *) usage >&2; exit 2 ;;
esac
