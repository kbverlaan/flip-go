# FlipGo-web: de FlipGo-modules + gepatchte KataGo (profielen 21k-30k, Eigen = CPU) + GNU Go.
# Bouwen vanuit de repo-root (zie web/README.md):
#   docker build -f web/Dockerfile -t basilius/flipgo:<datum>-<sha> .
FROM python:3.12.10-slim-bookworm AS katago
RUN apt-get update && apt-get install -y --no-install-recommends \
        git ca-certificates cmake g++ make zlib1g-dev libzip-dev libeigen3-dev \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 --branch v1.16.4 https://github.com/lightvector/KataGo.git /katago
COPY web/katago-humansl-21k-30k.patch /katago/
RUN cd /katago && git apply katago-humansl-21k-30k.patch
# nice + 3 jobs: de bouw deelt de machine met de rest van Basilius
RUN cd /katago/cpp \
    && cmake . -DUSE_BACKEND=EIGEN -DUSE_AVX2=1 -DNO_GIT_REVISION=1 -DCMAKE_BUILD_TYPE=Release \
    && nice -n 19 make -j3 katago

FROM python:3.12.10-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libzip4 gnugo \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir --root-user-action=ignore requests==2.32.3 websocket-client==1.9.2 \
    && useradd -r -u 1000 -s /usr/sbin/nologin go
COPY --from=katago /katago/cpp/katago /app/engines/katago
COPY web/katago-cfg/ /app/engines/
# netten komen uit de mount /app/nets (state-boom); engine.log naar tmpfs (root is read-only)
RUN ln -s /usr/games/gnugo /app/engines/gnugo \
    && ln -s /app/nets/b18c384nbt-humanv0.bin.gz /app/engines/b18c384nbt-humanv0.bin.gz \
    && ln -s /app/nets/b6c96.bin.gz /app/engines/b6c96.bin.gz \
    && ln -s /tmp/engine.log /app/engines/engine.log \
    && touch /app/engines/katago.weak-ok
COPY *.py /app/
COPY assets/ /app/assets/
COPY web/ /app/web/
USER go
WORKDIR /app
# versie = image-tag (<datum>-<sha>); staat op het titelscherm en in /health
ARG VERSION=dev
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080 IDLE_MINUTES=20 FLIPGO_VERSION=$VERSION
EXPOSE 8080
CMD ["python", "web/server.py"]
