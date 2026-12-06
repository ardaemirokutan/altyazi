# ps5grab: chiaki-ng (libchiaki) ile PS5 Remote Play goruntusu -> stdout (Annex-B)
FROM debian:bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential cmake pkg-config git ca-certificates \
      python3 python3-protobuf protobuf-compiler \
      libssl-dev libjson-c-dev libminiupnpc-dev libevent-dev libopus-dev \
    && rm -rf /var/lib/apt/lists/*

ARG CHIAKI_TAG=v1.10.1
RUN git clone --depth 1 --branch ${CHIAKI_TAG} https://github.com/streetpea/chiaki-ng.git /src/chiaki-ng \
    && cd /src/chiaki-ng \
    && git submodule update --init --depth 1 third-party/nanopb third-party/jerasure third-party/gf-complete third-party/curl

COPY CMakeLists.txt ps5grab.c /src/grab/
RUN cmake -S /src/grab -B /build -DCMAKE_BUILD_TYPE=Release -DCHIAKI_DIR=/src/chiaki-ng \
      -DCHIAKI_ENABLE_TESTS=OFF -DCHIAKI_ENABLE_CLI=OFF -DCHIAKI_ENABLE_GUI=OFF \
      -DCHIAKI_ENABLE_SETSU=OFF -DCHIAKI_ENABLE_STEAMDECK_NATIVE=OFF -DCHIAKI_ENABLE_STEAM_SHORTCUT=OFF \
      -DCHIAKI_ENABLE_FFMPEG_DECODER=OFF -DCHIAKI_ENABLE_PI_DECODER=OFF -DCHIAKI_ENABLE_SPEEX=OFF \
    && cmake --build /build -j"$(nproc)" --target ps5grab \
    && strip /build/ps5grab \
    && ldd /build/ps5grab

FROM debian:bookworm-slim
COPY --from=build /build/ps5grab /usr/local/bin/ps5grab
CMD ["ps5grab", "--help"]
