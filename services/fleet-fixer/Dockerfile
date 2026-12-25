FROM python:3.12-slim
# Python standard library only: Docker is spoken to over the unix
# socket with http.client, health checks with urllib. Host
# networking (compose) puts the services' loopback health ports
# within reach; the socket mount is the fixer's one privilege and
# fleet_fixer.py refuses to write to any container outside its
# allowlist.
WORKDIR /app
COPY fleet_fixer.py page_fixer.py run.sh /app/
RUN chmod +x /app/run.sh
ENTRYPOINT ["/app/run.sh"]
