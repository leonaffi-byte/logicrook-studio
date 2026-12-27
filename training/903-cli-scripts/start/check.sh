#!/usr/bin/env bash
fpgaflow build "$1" --rebuild --seeds 1 -q -o "$2"
code=$?
[ "$code" -eq 0 ] || { echo "STOPPED: exit $code"; exit "$code"; }
echo "OK: verified build in $2"
