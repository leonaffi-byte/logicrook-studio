#!/usr/bin/env bash
# build.sh   (WSL) builds the Yosys plugins of lib/yosys for both Yosys versions of the flow:
#   addsub1 and shiftneg, -033.so (yosys-config) and -070.so (YOSYS070_CONFIG / /opt/fpgaflow/yosys-0.70)
set -euo pipefail
cd "$(dirname "$0")"
YC033="${YOSYS033_CONFIG:-yosys-config}"
YC070="${YOSYS070_CONFIG:-}"
if [ -z "$YC070" ]; then
	for p in /opt/fpgaflow/yosys-0.70/bin/yosys-config /opt/fpgaflow/yosys-nexus/bin/yosys-config /opt/yosys-new/bin/yosys-config; do
		[ -x "$p" ] && { YC070="$p"; break; }
	done
fi
"$YC033" --build addsub1-033.so addsub1.cc
"$YC033" --build shiftneg-033.so shiftneg.cc
if [ -n "$YC070" ]; then
	"$YC070" --build addsub1-070.so addsub1.cc
	"$YC070" --build shiftneg-070.so shiftneg.cc
fi
