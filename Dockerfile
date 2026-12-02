FROM python:3.13-slim-bookworm AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SVOYCOIN_DB=/data/svoycoin.sqlite3

RUN groupadd --gid 10001 svoycoin \
    && useradd --uid 10001 --gid svoycoin --no-create-home --shell /usr/sbin/nologin svoycoin \
    && install -d -o svoycoin -g svoycoin /data

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY svoycoin/ ./svoycoin/

USER svoycoin

FROM base AS test
COPY tests/ ./tests/
RUN python -m unittest discover -v

FROM base AS runtime
STOPSIGNAL SIGINT
CMD ["python", "-m", "svoycoin"]
