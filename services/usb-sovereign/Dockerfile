# USB-SOVEREIGN — live demo container.
# Standard-library-only Python app: no pip installs needed.

# Full C-Port builder: compile usb_bridge.c and run its selftest at
# image-build time (a failed selftest fails the build). Installed
# 2026-12-07 at Taylor's direction ("Full C-Port to USB").
FROM gcc:13-bookworm AS cport-build
WORKDIR /build
COPY cport ./cport
RUN mkdir -p /out \
    && cc -O2 -std=c99 -Wall -Wextra -o /out/usb_bridge cport/usb_bridge.c -lm \
    && /out/usb_bridge --selftest

FROM python:3.12-slim

WORKDIR /app
COPY backend ./backend
COPY frontend ./frontend
COPY cport ./cport
COPY --from=cport-build /out/usb_bridge ./cport/usb_bridge

# Bind all interfaces inside the container; the gateway in front owns the
# public side. BASE_PATH matches the gateway's mount prefix — requests
# arrive WITH the /usb prefix and the server strips it before routing.
# USB_SOV_PORTS=sim keeps the simulated plant (with the cellular failover
# cycle) — no socat/PTY hardware plane inside the container.
ENV USB_SOV_HOST=0.0.0.0 \
    USB_SOV_PORT=8765 \
    BASE_PATH=/usb \
    USB_SOV_PORTS=sim \
    PYTHONUNBUFFERED=1

EXPOSE 8765

CMD ["python3", "backend/main.py"]
