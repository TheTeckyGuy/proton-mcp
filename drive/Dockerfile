FROM python:3.15-alpine3.25 AS build
COPY requirements.txt .
# Isolated venv, copied alone into the final image (no build leftovers, no pip cache).
RUN python -m venv --without-pip /venv \
 && pip --python /venv/bin/python install --no-cache-dir -r requirements.txt

# Proton's official Drive CLI (musl build), pinned by version and SHA-512: the build fails on a mismatch.
FROM python:3.15-alpine3.25 AS cli
ARG TARGETARCH
ARG DRIVE_CLI_VERSION=0.9.0
ARG DRIVE_CLI_SHA512_ARM64=4b632e5e694f6d0825aaa57f39f99494aa6a46eac45e90d65daa10b2e46316046b627d3c1145cb9c7d58951735cc6e81c28cca44dda648b411315a28d04b2acf
ARG DRIVE_CLI_SHA512_AMD64=8f99c3bc478ebc2948ca69c8576a48d83b3290d807ca61fac9b0f5d0a91c0d418e595232d67e2ae0173d2188963771afd4292aefafab3f64e808a61c4399d6ed
RUN case "$TARGETARCH" in \
      arm64) platform=linux-arm64-musl sha="$DRIVE_CLI_SHA512_ARM64" ;; \
      amd64) platform=linux-x64-musl sha="$DRIVE_CLI_SHA512_AMD64" ;; \
      *) echo "unsupported architecture: $TARGETARCH" >&2; exit 1 ;; \
    esac \
 && wget -qO /proton-drive "https://proton.me/download/drive/cli/$DRIVE_CLI_VERSION/$platform/proton-drive" \
 && echo "$sha  /proton-drive" | sha512sum -c - \
 && chmod 0755 /proton-drive

# Tests: `docker build --target test drive` (not part of the published image; a fake CLI stands in).
FROM build AS test
COPY requirements-dev.txt .
RUN pip --python /venv/bin/python install --no-cache-dir -r requirements-dev.txt
WORKDIR /app
COPY server.py ./
COPY tests/ tests/
RUN /venv/bin/python -m pytest -q -p no:cacheprovider tests

FROM python:3.15-alpine3.25
# HOME=/tmp: the root filesystem is read-only. The CLI keeps its session in a pass store (GPG) on /data.
ENV PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH HOME=/tmp GNUPGHOME=/data/gnupg PROTON_DRIVE_CREDENTIALS_STORE=pass
# bash/gnupg/gpg-agent/pass: session store; libstdc++: the CLI's runtime.
RUN apk add --no-cache bash gnupg gpg-agent pass libstdc++ \
 && addgroup -g 10001 app && adduser -u 10001 -G app -H -D -s /sbin/nologin app \
 && install -d -o 10001 -g 10001 -m 0700 /data
COPY --from=cli /proton-drive /usr/local/bin/proton-drive
COPY --from=build /venv /venv
WORKDIR /app
COPY --chmod=0644 server.py ./
COPY --chmod=0755 entrypoint.sh /usr/local/bin/

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=3).status==200 else 1)"

ENTRYPOINT ["entrypoint.sh"]
CMD ["run"]
