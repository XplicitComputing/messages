#!/usr/bin/env bash
# Build the C++ cross-check out of tree, against the repository's canonical *.proto files.
#
# The repo's own compile.sh builds every language binding and dirties tracked cache artefacts; this
# app only needs one program, so it generates into cpp/gen and links into cpp/build. Nothing here
# touches the shared tree, which keeps `git status` clean after a full run (house rule).
set -euo pipefail

CPP_DIR="$(cd "$(dirname "$0")" && pwd)"
APP="$(cd "$CPP_DIR/.." && pwd)"
# apps/games/<app>/cpp sits four levels below the repository root
REPO_ROOT="$(cd "$APP/../../.." && pwd)"
GEN="$CPP_DIR/gen"
BUILD="$CPP_DIR/build"

command -v protoc >/dev/null 2>&1 || { echo "skip: protoc not installed"; exit 3; }
command -v g++ >/dev/null 2>&1 || { echo "skip: no C++ compiler"; exit 3; }

mkdir -p "$GEN" "$BUILD"
# protoc resolves input files against the working directory, so generate from the repository root
# while writing into this app's out-of-tree gen directory.
(
    cd "$REPO_ROOT" || exit 1
    protoc --cpp_out="$GEN" concept.proto vector.proto spatial.proto meta.proto
)

cxxflags=$(pkg-config --cflags protobuf 2>/dev/null || true)
libs=$(pkg-config --libs protobuf 2>/dev/null || echo -lprotobuf)
# shellcheck disable=SC2086
g++ -std=c++17 -O1 $cxxflags -I "$GEN" \
    "$CPP_DIR/ledger_crosscheck.cpp" "$GEN"/concept.pb.cc "$GEN"/vector.pb.cc \
    "$GEN"/spatial.pb.cc "$GEN"/meta.pb.cc \
    $libs -o "$BUILD/ledger_crosscheck"

echo "built $BUILD/ledger_crosscheck (protoc $(protoc --version | awk '{print $2}'))"