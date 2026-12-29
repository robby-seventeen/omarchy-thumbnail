#!/bin/bash
# Fuzz every format at once. Usage: scripts/fuzz.sh [SECONDS] [FORMAT...]
# A JPEG or GIF may take 10 s, and sanitizers slow the other formats down, so the timeout is a minute.
# No single allocation may pass the 384 MiB that src/decode.rs allows in total.
# The systemd scope caps total memory, so a runaway input cannot starve the machine.
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) && cd -- "$root" || exit 1
source ./env.sh
seconds=${1:-600}
formats=("${@:2}")
(( ${#formats[@]} )) || formats=(jpeg png gif bmp webp)
if [[ -z $FUZZ_SCOPED ]]; then
  export FUZZ_SCOPED=1
  exec systemd-run --user --scope --quiet -p MemoryMax=3500M -p MemorySwapMax=0 "$root/scripts/fuzz.sh" "$seconds" "${formats[@]}"
fi
mkdir -p out/fuzz
export ASAN_OPTIONS=quarantine_size_mb=16
# Built once here, so that the runs below do not wait for each other.
cargo "+$FUZZ_TOOLCHAIN" fuzz build || exit 1
for format in "${formats[@]}"; do
  mkdir -p "fuzz/corpus/$format"
  nice cargo "+$FUZZ_TOOLCHAIN" fuzz run "$format" "fuzz/corpus/$format" "fuzz/seeds/$format" -- \
    -max_total_time="$seconds" -max_len=16384 -timeout=60 -rss_limit_mb=1200 -malloc_limit_mb=384 -print_final_stats=1 \
    >"out/fuzz/$format.log" 2>&1 &
  pids+=("$!")
  names+=("$format")
done
status=0
for i in "${!names[@]}"; do
  if wait "${pids[i]}"; then echo "${names[i]}: clean"; else echo "${names[i]}: FAILED"; status=1; fi
done
exit "$status"
