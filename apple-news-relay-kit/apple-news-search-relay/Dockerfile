FROM --platform=linux/amd64 rust:1-slim-bookworm AS signer
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /build
ENV CARGO_BUILD_JOBS=2
RUN git init . && git remote add origin https://github.com/lazyeel/perun.git && git fetch --depth 1 origin c622ca951169fe2f801c6c3e034dd3ade366a786 && git checkout --detach FETCH_HEAD
RUN cargo build --release --locked --bin perun

FROM --platform=linux/amd64 python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=signer /build/target/release/perun /usr/local/bin/perun
COPY --from=signer /build/LICENSE /build/NOTICE /usr/share/doc/perun/
WORKDIR /app
COPY relay.py section_feed.py VERSION /app/
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8765
CMD ["python3", "/app/relay.py"]
