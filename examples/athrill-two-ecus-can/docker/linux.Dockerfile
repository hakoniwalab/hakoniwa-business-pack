FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libc6-dev gcc-aarch64-linux-gnu libc6-dev-arm64-cross binutils-aarch64-linux-gnu \
    make flex bison bc git bzip2 e2fsprogs \
    && rm -rf /var/lib/apt/lists/*
