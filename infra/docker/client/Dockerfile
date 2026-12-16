# Test-client tools image for the pfSense HA lab (client + cloud-tester).
# The Alpine base is pinned by digest for reproducibility; rebuild with:
#   docker build -t pfsense-ha-lab-client:local infra/docker/client
FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc

RUN apk add --no-cache \
      bind-tools \
      curl \
      iproute2 \
      iputils \
      iperf3 \
      openssh-client \
      tcpdump

CMD ["sleep", "infinity"]
