FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

RUN apt-get update && apt-get install -y --no-install-recommends \
    ruby perl make openjdk-17-jre-headless libstdc++6 zlib1g \
    && rm -rf /var/lib/apt/lists/*

COPY athrill-gcc-package.tar.gz cfg-1.9.7-x86_64-unknown-linux-gnu.tar.gz /tmp/
RUN set -e; cd /tmp; \
    tar -xzf athrill-gcc-package.tar.gz; \
    cd athrill-gcc-package; \
    tar -xzf athrill-gcc.tar.gz; rm athrill-gcc.tar.gz; \
    for archive in *.tar.gz; do tar -xzf "$archive"; done; \
    mv usr/local/athrill-gcc /usr/local/; \
    cd /tmp; tar -xzf cfg-1.9.7-x86_64-unknown-linux-gnu.tar.gz; \
    install -m 755 cfg /usr/local/bin/cfg; \
    rm -rf /tmp/athrill-gcc-package /tmp/*.tar.gz /tmp/cfg

ENV LC_ALL=C.UTF-8 RUBYOPT=-EUTF-8 \
    PATH=/usr/local/athrill-gcc/bin:$PATH \
    LD_LIBRARY_PATH=/usr/local/athrill-gcc/lib
