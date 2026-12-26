# syntax=docker/dockerfile:1
#
# mh-warning-shortener: AUX processor for the MeshHessen DAB+ Warning Gateway.
# Standard library only, unprivileged, needs no network beyond answering the gateway.

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="mh-warning-shortener"
RUN useradd --system --uid 10002 --no-create-home --shell /usr/sbin/nologin processor
COPY shortener /app/shortener
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app PROCESSOR_PORT=8080 SHORTENER_MEDIA=keep SHORTENER_CANCEL=lead
USER 10002
WORKDIR /app
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status == 200 else 1)"]
ENTRYPOINT ["python", "-m", "shortener"]
