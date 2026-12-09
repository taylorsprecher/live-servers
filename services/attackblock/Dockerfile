FROM python:3.12-slim
# attackblock.py is Python 3 standard library only. The one system
# tool it needs is iptables: the container runs with host networking
# and NET_ADMIN and renders the ATTACKBLOCK chain in the HOST's
# packet filter (see services/attackblock/README.md for why the host
# firewall is the enforcement point).
RUN apt-get update \
 && apt-get install -y --no-install-recommends iptables \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY attackblock.py run.sh /app/
RUN chmod +x /app/run.sh
ENTRYPOINT ["/app/run.sh"]
