#!/usr/bin/env bash
# Drive the single-hop ns-3 runs behind Table 4 and Figures 3-4.
#
#   NS3=/path/to/ns-3.37 ./run_ns3.sh
#
# NS3 must point at an ns-3.37 tree with lr-wpan-ake.cc copied into scratch/.
# Output is written to results/ next to this script.
set -euo pipefail

NS3=${NS3:-$HOME/ns-3.37}
OUT=${OUT:-$(cd "$(dirname "$0")" && pwd)/results}
SEEDS="20261211 20261212 20261213 20261214 20261215"

mkdir -p "$OUT"
cd "$NS3"

for rto in 0.2 1.0; do
  for seed in $SEEDS; do
    ./build/scratch/ns3.37-lr-wpan-ake-optimized --trials=500 --seed="$seed" \
      --rto="$rto" --out="$OUT/ake_rto${rto}_s${seed}.csv"
    echo "done rto=$rto seed=$seed"
  done
done
echo ALL_DONE
