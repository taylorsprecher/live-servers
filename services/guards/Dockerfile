FROM python:3.12-slim
# curl is the second probe route in link_verify.py (subprocess). The
# scripts themselves are Python 3 standard library only; nothing else
# is needed. No special capabilities and no host networking: the
# service's whole job is ordinary outbound HTTPS.
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY memory_lock.py teachback_guard.py link_verify.py run_guards.py \
     gcloud_guard.py auth0_guard.py fleet_runner.py run.sh /app/
RUN chmod +x /app/run.sh
ENTRYPOINT ["/app/run.sh"]
