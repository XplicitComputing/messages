#!/bin/bash
# build.sh -- compile the XC-Messages Fortran bindings, tests, and example.
#
# Usage: ./build.sh [fortran_compiler]     (default: gfortran)
# Dependency order mirrors the proto import graph:
#   xc_wire <- xc_vector <- xc_spatial <- xc_meta <- xc_concept <- xc_messages
set -e
FC="${1:-gfortran}"
BUILD=build
mkdir -p "$BUILD" out

# -Wno-compare-reals: proto3 default-omission tests compare reals to 0.0 exactly
# -Wno-surprising: binary-payload tests use achar(128..255) deliberately
FFLAGS="-std=f2008 -Wall -Wextra -Wno-compare-reals -Wno-surprising -I$BUILD -J$BUILD"

echo "== bindings =="
for m in xc_wire xc_vector xc_spatial xc_meta xc_concept xc_messages; do
    echo "  $m"
    "$FC" $FFLAGS -c "src/$m.f90" -o "$BUILD/$m.o"
done

echo "== tests =="
"$FC" $FFLAGS -o "$BUILD/test_wire"      "$BUILD/xc_wire.o" test/test_wire.f90
"$FC" $FFLAGS -o "$BUILD/test_messages"  "$BUILD"/xc_*.o    test/test_messages.f90
"$FC" $FFLAGS -o "$BUILD/test_tolerance" "$BUILD"/xc_*.o    test/test_tolerance.f90

echo "== example =="
if [ -f examples/hello_vector.f90 ]; then
    "$FC" $FFLAGS -o "$BUILD/hello_vector" "$BUILD"/xc_*.o examples/hello_vector.f90
fi

echo "build complete: $BUILD/"
