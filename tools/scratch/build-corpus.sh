#!/usr/bin/env bash
# Build the AIR corpus tool for aarch64 in the Machlator cross image (it runs on the Odin 3, not under qemu).
set -uo pipefail
SRC=/var/home/kevinh/development/games/nativizer/mac-experiment/artifacts/build/src
OUT=${1:-/var/home/kevinh/development/games/nativizer/mac-experiment/artifacts/build/air_corpus}
docker run --rm -v "$SRC:/src" -w /src machlator-linux-cross:3 \
  clang++ --target=aarch64-linux-gnu -std=c++20 -O1 -w -DMLR_LINUX_HOST=1 -DMLR_TRANSLATOR_ID=0x4c696e7578ULL \
  -nostdinc++ -isystem/opt/ndkcxx/include/c++/v1 -isystem/opt/ndkcxx/include/aarch64-linux-gnu/c++/v1 \
  -I runtime -I linux/compat -include mlr_linux_compat.h \
  tests/test_shaders/air_corpus_main.cpp tests/test_shaders/air_warn_stub.cpp \
  runtime/graphics/metal/air_decode.cpp runtime/graphics/metal/air_layout.cpp \
  runtime/graphics/metal/air_const_hoist.cpp runtime/graphics/metal/air_rt_link.cpp \
  runtime/graphics/metal/air_lower.cpp runtime/graphics/metal/air_lower_interface.cpp \
  runtime/graphics/metal/air_lower_memory.cpp runtime/graphics/metal/air_lower_cfg.cpp \
  runtime/graphics/metal/air_lower_ops.cpp runtime/graphics/metal/air_lower_textures.cpp \
  runtime/graphics/metal/air_lower_builtins.cpp runtime/graphics/metal/air_cfg_struct.cpp \
  runtime/graphics/metal/constexpr_sampler.cpp runtime/graphics/metal/metal_shaders.cpp \
  runtime/graphics/metal/spirv_relaxed.cpp runtime/graphics/metal/msl_preprocess.cpp \
  runtime/graphics/metal/msl_lexer.cpp runtime/graphics/metal/msl_parser.cpp \
  runtime/graphics/metal/msl_to_air.cpp \
  -fuse-ld=lld -nostdlib++ -pie /opt/ndkcxx/lib/libc++.a /opt/ndkcxx/lib/libc++abi.a \
  /opt/ndkcxx/lib/libunwind.a -lpthread -lm -ldl -lrt -o /src/linux/out/air_corpus
