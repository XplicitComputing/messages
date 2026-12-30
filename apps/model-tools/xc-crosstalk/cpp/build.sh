#!/bin/sh
# Build the C++ cross-check against the vendored XC-Messages schemas.
# Requires protoc and libprotobuf (same toolchain as messages/compile.sh).
set -e
cd "$(dirname "$0")"
mkdir -p gen
protoc --cpp_out=gen -I../schema ../schema/concept.proto ../schema/meta.proto \
    ../schema/spatial.proto ../schema/vector.proto
# Link the libprotobuf that matches protoc (static archive preferred so the
# binary does not depend on which protobuf a system loader finds first).
if [ -f /usr/local/lib/libprotobuf.a ]; then
    LIBPROTOBUF=/usr/local/lib/libprotobuf.a
else
    LIBPROTOBUF=-lprotobuf
fi
g++ -std=c++17 -O2 -Wall -Wextra -Igen -I/usr/local/include crosstalk_check.cpp \
    gen/concept.pb.cc gen/meta.pb.cc gen/spatial.pb.cc gen/vector.pb.cc \
    "$LIBPROTOBUF" -lpthread -o crosstalk_check
./crosstalk_check ../data/FSI_Demo/FSI_Demo.xcs
