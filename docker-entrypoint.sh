#!/bin/sh
# Working files and the record folders (ledger/, conversations/, deliveries/) go under SIMHOURS_WORKDIR,
# the only place the sandbox says is ours to write.
set -e
export SIMHOURS_WORKDIR="${SIMHOURS_WORKDIR:-/tmp/vdh-work}"
export VDH_RECORDS_DIR="${VDH_RECORDS_DIR:-$SIMHOURS_WORKDIR/records}"
mkdir -p "$SIMHOURS_WORKDIR" "$VDH_RECORDS_DIR"
cd "$SIMHOURS_WORKDIR"
exec python -m harness.main
