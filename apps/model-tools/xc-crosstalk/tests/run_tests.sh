#!/bin/sh
# Hermetic test suite for xc-crosstalk: no server, no network.
set -e
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests -v
