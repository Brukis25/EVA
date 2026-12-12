FROM ghcr.io/home-assistant/base:latest AS build
RUN apk add --no-cache python3 py3-pip \
    && python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir paho-mqtt==2.1.0 pyserial==3.5 \
    && /opt/venv/bin/pip uninstall --yes pip setuptools

FROM ghcr.io/home-assistant/base:latest
RUN apk add --no-cache python3
COPY --from=build /opt/venv /opt/venv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY src/ /app/
LABEL io.hass.version="0.3.1" io.hass.type="app" io.hass.arch="aarch64|amd64"
CMD ["/command/with-contenv", "/opt/venv/bin/python", "-u", "/app/bridge.py"]
