#!/usr/bin/env bash
# Drive the burst-loss (single hop) and three-hop ns-3 runs behind Section 3.4
# and SI Table A4.
#
#   NS3=/path/to/ns-3.37 ./run_ns3_ext.sh
#
# NS3 must point at an ns-3.37 tree with lr-wpan-ake-ext.cc copied into scratch/.
# Output is written to results/ next to this script.
set -euo pipefail

NS3=${NS3:-$HOME/ns-3.37}
OUT=${OUT:-$(cd "$(dirname "$0")" && pwd)/results}
BIN=./build/scratch/ns3.37-lr-wpan-ake-ext-optimized
SEEDS="20261211 20261212 20261213 20261214 20261215"

mkdir -p "$OUT"
cd "$NS3"

for rto in 0.2 1.0; do
  for seed in $SEEDS; do
    $BIN --hops=1 --losses=burst --trials=500 --seed="$seed" --rto="$rto" \
      --out="$OUT/ext_h1burst_rto${rto}_s${seed}.csv"
    echo "done h1 burst rto=$rto seed=$seed"
  done
done

for rto in 0.2 1.0; do
  for seed in $SEEDS; do
    $BIN --hops=3 --losses=clean,p01,p05,p10,p20,burst --trials=500 --seed="$seed" \
      --rto="$rto" --out="$OUT/ext_h3_rto${rto}_s${seed}.csv"
    echo "done h3 rto=$rto seed=$seed"
  done
done
echo ALL_DONE
