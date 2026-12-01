FROM debian:bookworm-slim AS robot-builder

ARG ZIG_VERSION=0.16.0
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl xz-utils \
    && rm -rf /var/lib/apt/lists/* \
    && case "$(uname -m)" in \
         x86_64) zig_arch=x86_64 ;; \
         aarch64) zig_arch=aarch64 ;; \
         *) echo "Unsupported builder architecture" >&2; exit 1 ;; \
       esac \
    && curl -fsSL "https://ziglang.org/download/${ZIG_VERSION}/zig-${zig_arch}-linux-${ZIG_VERSION}.tar.xz" -o /tmp/zig.tar.xz \
    && tar -xf /tmp/zig.tar.xz -C /opt \
    && mv "/opt/zig-${zig_arch}-linux-${ZIG_VERSION}" /opt/zig \
    && rm /tmp/zig.tar.xz

WORKDIR /src
COPY robot/ ./
RUN mkdir /out \
    && /opt/zig/zig cc -target arm-linux-gnueabihf.2.23 -mcpu=cortex_a7 -O2 -g0 -Wl,-s -Wall -Wextra -Werror -shared -fPIC stream.c -o /out/probe.so -ldl -lpthread \
    && /opt/zig/zig cc -target arm-linux-gnueabihf.2.23 -mcpu=cortex_a7 -O2 -g0 -Wl,-s -Wall -Wextra -Werror relay.c -o /out/relay -ldl \
    && /opt/zig/zig cc -target arm-linux-gnueabihf.2.23 -mcpu=cortex_a7 -O2 -g0 -Wl,-s -Wall -Wextra -Werror launch.c -o /out/launch \
    && /opt/zig/zig cc -target arm-linux-gnueabihf.2.23 -mcpu=cortex_a7 -O2 -g0 -Wl,-s -Wall -Wextra -Werror control.c -o /out/control \
    && install -m 755 supervisor.sh /out/supervisor.sh \
    && install -m 644 session.py /out/session.py \
    && sha256sum /out/*

FROM python:3.12-slim-bookworm

ARG BUILD_VERSION=0.1.1
ARG BUILD_ARCH
LABEL io.hass.version="${BUILD_VERSION}" io.hass.type="addon" io.hass.arch="aarch64|amd64"
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/camera
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ ./app/
COPY --from=robot-builder /out/ ./assets/
RUN sha256sum assets/* > ASSET_SHA256SUMS
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["python", "app/main.py"]
