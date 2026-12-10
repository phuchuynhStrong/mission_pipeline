# Minimal zero-dependency image for running Factory Fleet Hub on any cloud host
# Build from mission_pipeline repo root:
#   docker build -f inbox/Dockerfile -t mission-fleet-hub .
# Run:
#   docker run -p 47380:47380 -v hub-data:/data \
#     -e INBOX_MODE=hub -e PIPELINE_HOME=/data \
#     -e HUB_TOKEN=<dashboard-token> -e HUB_BRIDGE_TOKEN=<bridge-token> \
#     mission-fleet-hub
FROM node:24-alpine

WORKDIR /app
COPY inbox ./inbox

ENV INBOX_MODE=hub
ENV INBOX_HOST=0.0.0.0
ENV INBOX_PORT=47380
ENV PIPELINE_HOME=/data

VOLUME ["/data"]
EXPOSE 47380

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1:47380/healthz || exit 1

CMD ["node", "inbox/server.mjs", "--mode", "hub"]
