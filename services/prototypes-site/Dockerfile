# Apple Air Prototypes microsite (prototypes.911transedu.net) —
# Python 3 stdlib ONLY (no pip installs). Serves the one-page
# microsite and the pitch PDF; takes no payments (the purchase
# rail is manual Cash App, delivery is the member site's gated
# download). See README.md.
FROM python:3.12-slim

WORKDIR /app
COPY app.py index.html apple-air-product-pitch.pdf README.md ./

ENV PYTHONUNBUFFERED=1 \
    PORT=8000

EXPOSE 8000
CMD ["python3", "app.py"]
