FROM python:3.12-slim
# iproute2 provides `ss`, follow_ports.py's primary source for the
# established-connection snapshot (it falls back to /proc without it,
# but ss is the full-fidelity path). Nothing else is needed: the tool
# is Python 3 standard library only.
RUN apt-get update \
 && apt-get install -y --no-install-recommends iproute2 \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY follow_ports.py charges.py run.sh /app/
# The charges ledger seed (the one verified row on record) ships under
# a .seed name; run.sh installs it into the data volume on first start
# only, so later starts never overwrite the live ledger.
COPY charges.csv /app/charges.csv.seed
RUN chmod +x /app/run.sh
ENTRYPOINT ["/app/run.sh"]
