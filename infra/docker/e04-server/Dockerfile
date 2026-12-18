# E04 traffic endpoint: SSH server + iperf3 server on the cloud-side WAN
# segment (lab-cloud, fixed IP 10.10.10.102).  Traffic from lab-client on the
# LAN reaches it through the pfSense CARP VIPs, so the established sessions
# depend on pfsync-replicated NAT/filter state across FW1 power-off.
FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc

RUN apk add --no-cache openssh-server iperf3

COPY entrypoint.sh /usr/local/bin/e04-entrypoint.sh
RUN chmod 755 /usr/local/bin/e04-entrypoint.sh

EXPOSE 22 5201
ENTRYPOINT ["/usr/local/bin/e04-entrypoint.sh"]
