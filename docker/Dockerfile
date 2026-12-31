# syntax=docker/dockerfile:1

# From the client root: docker buildx build -f docker/Dockerfile --load -t r0browser-local .

# R0Browser in a container: the manager modules, the wrapper and a kernel that
# is already installed, so a container starts a fingerprinted browser without
# downloading 128 MB first.

FROM python:3.13-slim-bookworm AS builder
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev
WORKDIR /src
COPY pyproject.toml setup.py CLI.md THIRD_PARTY_NOTICES.md ./
# Dockerfile.dockerignore limits this to runtime sources, optional keys and fonts.
COPY manager/ ./manager/
COPY packages/python/r0browser/*.py ./packages/python/r0browser/
COPY packages/python/r0browser/human/*.py ./packages/python/r0browser/human/
RUN python -m pip wheel --no-cache-dir --no-deps -w /wheels .

FROM python:3.13-slim-bookworm

LABEL org.opencontainers.image.title="r0browser" \
      org.opencontainers.image.description="R0Browser 内核与 wrapper 的自包含镜像：docker run 即可得到一个带指纹的浏览器" \
      org.opencontainers.image.version="0.3.6" \
      org.opencontainers.image.source="https://github.com/r0ysue/r0browser"

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 \
    R0_BROWSER_KERNELS_DIR=/opt/r0browser/kernels \
    CLEARCOTE_MANAGER_DATA=/opt/r0browser/data \
    R0BROWSER_CDP_PORT=9333 \
    R0BROWSER_PUBLISH_PORT=9222

# The libraries the kernel package declares in its own Depends. The package
# itself is unpacked by the manager further down, so only its dependencies are
# installed here; the ldd check at the end of the build fails when this list
# falls behind the kernel.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      fonts-liberation \
      fonts-wqy-microhei \
      tini \
      wget \
      xdg-utils \
      libasound2 \
      libatk-bridge2.0-0 \
      libatk1.0-0 \
      libatspi2.0-0 \
      libcairo2 \
      libcups2 \
      libcurl3-gnutls \
      libdbus-1-3 \
      libexpat1 \
      libgbm1 \
      libglib2.0-0 \
      libgtk-3-0 \
      libnspr4 \
      libnss3 \
      libpango-1.0-0 \
      libudev1 \
      libvulkan1 \
      libx11-6 \
      libxcb1 \
      libxcomposite1 \
      libxdamage1 \
      libxext6 \
      libxfixes3 \
      libxkbcommon0 \
      libxrandr2 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/r0browser

# Copy only the compiled wheel from the builder.
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels

# The kernel is baked in. Its release list and its download are public, so no
# account is needed here. The manager's own downloader is used because it
# downloads in segments, resumes and verifies the SHA-256; a plain single
# request to the same address gets cut off by the CDN.
# Build from the public kernel catalogue, independent of the runner's locale.
# No customer credentials or runtime region preferences are used or saved.
RUN python - <<'PY'
import json
from urllib.request import urlopen
from r0browser.launcher import resolve_kernel

class PublicCatalog:
    origin = "https://api.r0browser.com"

    def __init__(self):
        with urlopen(self.origin + "/api/v1/public/releases", timeout=60) as response:
            self.rows = json.load(response)

    def releases(self):
        return self.rows

print(resolve_kernel(download=True, account=PublicCatalog()))
PY

RUN set -eux; \
    kernel="$(python -c 'from r0browser.launcher import resolve_kernel; print(resolve_kernel(download=False)[0])')"; \
    echo "kernel: ${kernel}"; \
    if ldd "${kernel}" | grep 'not found'; then \
      echo 'the image is missing libraries the kernel needs'; exit 1; \
    fi

COPY docker/browser_runtime.py docker/serve.py docker/r0btest.py /opt/r0browser/
COPY docker/entrypoint.sh /usr/local/bin/r0browser-entrypoint
RUN chmod +x /usr/local/bin/r0browser-entrypoint

EXPOSE 9222

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/r0browser-entrypoint"]
CMD []
