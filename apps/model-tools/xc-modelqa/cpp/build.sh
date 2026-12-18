#!/usr/bin/env bash
# build.sh -- compile model_census against the XC-Messages C++ bindings.
#
#   ./build.sh          build ./model_census
#   ./build.sh -q       quiet
#
# Requires: protoc (3.x), a C++20 compiler, and libprotobuf. GOOGLE_ROOT may
# point at a non-default protobuf install; /usr/local is the default.
set -eu
cd "$(dirname "$0")"

QUIET=false
for a in "$@"; do case "$a" in -q|--quiet) QUIET=true;; esac; done
say() { if [ "$QUIET" = false ]; then echo "$@"; fi; }

CXX=${CXX:-c++}
GOOGLE_ROOT=${GOOGLE_ROOT:-/usr/local}
SCHEMA=../schema
GEN=gen
BIN=model_census

command -v protoc >/dev/null 2>&1 || { echo "error: protoc not found" >&2; exit 1; }
say "protoc: $(protoc --version)"

# generated headers (always; they are small and keep the build self-contained)
rm -rf "$GEN" && mkdir -p "$GEN"
say "generating C++ bindings into $GEN/ ..."
protoc --cpp_out="$GEN" -I "$SCHEMA" \
    "$SCHEMA/vector.proto" "$SCHEMA/spatial.proto" "$SCHEMA/meta.proto" "$SCHEMA/concept.proto"

# prefer the prebuilt schema library; fall back to compiling the pb sources
XC_LIB=../../lib/static/libxcmessages.a
EXTRA_SRCS=""
LIBS="-L$GOOGLE_ROOT/lib -lprotobuf"
if [ -f "$XC_LIB" ]; then
    say "linking against $XC_LIB"
    LIBS="$LIBS -L$(cd ../../lib/static && pwd) -lxcmessages"
else
    say "libxcmessages.a not found; compiling generated pb sources directly"
    EXTRA_SRCS="$GEN/vector.pb.cc $GEN/spatial.pb.cc $GEN/meta.pb.cc $GEN/concept.pb.cc"
fi

say "compiling model_census ..."
$CXX -std=c++20 -O2 -I"$GEN" -I"$GOOGLE_ROOT/include" \
    model_census.cpp $EXTRA_SRCS -o "$BIN" $LIBS
say "built ./$BIN"