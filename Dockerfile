FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
RUN mkdir -p data/assets accounts logs

ENV WEB_ENABLED=1 \
    WEB_HOST=0.0.0.0 \
    WEB_TUNNEL_AUTOSTART=0

EXPOSE 8090
CMD ["python", "main.py"]
