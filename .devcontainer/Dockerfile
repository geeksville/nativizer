# Development image for nativizer.
#
# The project builds two very different stacks:
#
#   * probes/necesse-sim -- Java 17 + the committed Gradle 9.7.1 wrapper,
#     compiling against LWJGL 3.4.1 and the game's steamworks4j 1.10.2-FAIR jar.
#   * swapper/           -- the Rust launcher (std-only), also cross-compiled
#     for aarch64-unknown-linux-gnu and smoke-tested under qemu.
#
# Both are exercised on an ARM64 handheld over SSH through tools/target, so the
# image also carries ssh/rsync/jq and the aarch64 GNU toolchain.
#
# Toolchain versions track doc/plans/build-and-test.md ("Verified toolchain")
# and doc/plans/target-spec-necesse.md. Bump them together with those docs.

FROM mcr.microsoft.com/devcontainers/base:noble

# The base image already provides the non-root `vscode` user (uid 1000) with
# passwordless sudo, zsh, git and the usual CLI basics.
ARG USERNAME=vscode

# Rust toolchain pinned to the version the launcher was developed against.
ARG RUST_VERSION=1.96.0

# Task runner for the repo's Justfile. The `just` in Ubuntu noble is 1.21,
# too old for `set shell`/variadic defaults used there, so the pinned upstream
# musl build is installed instead (see the RUN block below).
ARG JUST_VERSION=1.59.0

USER root

# --- Core build and harness tooling -------------------------------------------
# curl/wget/gnupg  fetch toolchains and vendor tarballs (Valve Steamworks SDK)
# build-essential  C/C++ for the future aarch64 libsteamworks4j.so JNI shim
# rsync/openssh    tools/odin deploy/run/collect over ssh
# jq               parses the sim's result.json in odin.sh
# shellcheck       lints tools/remote/nativizer-target.sh and probes/*.sh
# ripgrep/file     everyday code and ELF inspection
# python3          throw-away analysis/glue scripts (with pip + venv)
RUN apt-get update && apt-get -y install --no-install-recommends \
        ca-certificates curl wget gnupg \
        build-essential pkg-config \
        sudo git \
        ripgrep file less jq unzip \
        rsync openssh-client shellcheck \
        python3 python3-pip python3-venv \
    && rm -rf /var/lib/apt/lists/*

# --- just (task runner) -------------------------------------------------------
# The repo Justfile is the front door for the build/test/run recipes
# (`just test`, `just run-n-intel`, `just run-n-swapped`, `just run-n-arm`).
# Fetch the pinned release and verify it against the published checksums.
RUN set -eux; \
    tarball="just-${JUST_VERSION}-x86_64-unknown-linux-musl.tar.gz"; \
    base="https://github.com/casey/just/releases/download/${JUST_VERSION}"; \
    wget -q -O "/tmp/$tarball" "$base/$tarball"; \
    wget -q -O /tmp/SHA256SUMS "$base/SHA256SUMS"; \
    (cd /tmp && grep " $tarball\$" SHA256SUMS | sha256sum -c -); \
    tar -xzf "/tmp/$tarball" -C /usr/local/bin just; \
    chmod 0755 /usr/local/bin/just; \
    rm -f "/tmp/$tarball" /tmp/SHA256SUMS; \
    just --version

# --- Java 17 ------------------------------------------------------------------
# Temurin 17, the same distribution line the game ships (the depot JRE is
# Temurin 17.0.21.1+2). The exact update is irrelevant for building; the
# bytecode target is 17.
RUN install -d -m 0755 /etc/apt/keyrings \
    && wget -qO- https://packages.adoptium.net/artifactory/api/gpg/key/public \
        | gpg --batch --yes --dearmor -o /etc/apt/keyrings/adoptium.gpg \
    && echo 'deb [signed-by=/etc/apt/keyrings/adoptium.gpg] https://packages.adoptium.net/artifactory/deb noble main' \
        > /etc/apt/sources.list.d/adoptium.list \
    && apt-get update \
    && apt-get -y install --no-install-recommends temurin-17-jdk \
    && rm -rf /var/lib/apt/lists/*
ENV JAVA_HOME=/usr/lib/jvm/temurin-17-jdk-amd64

# --- ARM64 cross toolchain and host runtime libs ------------------------------
# swapper/.cargo/config.toml links aarch64-unknown-linux-gnu with
# aarch64-linux-gnu-gcc; the aarch64 binutils let us diff the JNI exports of
# libsteamworks4j.so (aarch64-linux-gnu-nm -D), and gdb-multiarch reads the
# core dumps qemu smoke tests can leave behind.
#
# The GL/X11/ALSA libraries are not needed at build time but are dlopen'ed by
# LWJGL's glfw/openal natives when the sim runs with a window or audio.
#
# radare2 reverse-engineers the Intel steamworks4j JNI when the FAIR build's
# behavior has to be reconstructed for fair-compat.cpp (see
# doc/plans/steamworks4j.md); objdump/gdb would do for smaller jobs.
RUN apt-get update && apt-get -y install --no-install-recommends \
        gcc-aarch64-linux-gnu g++-aarch64-linux-gnu binutils-aarch64-linux-gnu \
        qemu-user-static gdb-multiarch radare2 \
        libgl1 libglx-mesa0 libgl1-mesa-dri \
        libx11-6 libxext6 libxrandr2 libxinerama1 libxcursor1 libxi6 libxxf86vm1 \
        libwayland-client0 libwayland-cursor0 libwayland-egl1 libxkbcommon0 libdecor-0-0 \
        libasound2t64 libpulse0 \
        mangohud \
    && rm -rf /var/lib/apt/lists/*

# --- Rust (launcher + aarch64 cross-compilation) ------------------------------
# `--profile default` installs rustfmt and clippy; rust-analyzer is the
# language server the VS Code extension uses; the aarch64 target is what
# swapper/ ships to the handheld. The chmod keeps the toolchain writable for
# the non-root user (rustup component/target additions later on).
ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo \
    PATH=/usr/local/cargo/bin:${PATH}

RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
        | sh -s -- -y --no-modify-path --profile default --default-toolchain "${RUST_VERSION}" \
    && rustup component add rust-analyzer \
    && rustup target add aarch64-unknown-linux-gnu \
    && chmod -R a+w "${RUSTUP_HOME}" "${CARGO_HOME}"

USER ${USERNAME}

# User-level tools (pipx-style installs, cargo-installed binaries) land here.
RUN mkdir -p /home/${USERNAME}/.local/bin
ENV PATH="/home/${USERNAME}/.local/bin:${PATH}"

# The Gradle wrapper (probes/necesse-sim/gradlew) downloads Gradle 9.7.1 into
# ~/.gradle on first use; post-create.sh warms it so the first build is quick.

WORKDIR /workspaces/nativizer
