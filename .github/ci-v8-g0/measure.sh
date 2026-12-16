#!/usr/bin/env bash
# Fork-only experiment. Do not include in the PR.
set -euo pipefail

build=(nix-build --no-out-link .github/ci-v8-g0/experiment.nix --argstr tarDir "$TAR_DIR")
ccache_bin=$("${build[@]}" -A ccache)/bin/ccache
export CCACHE_DIR="${CACHE_DIR:?}" CCACHE_UMASK=000
"$ccache_bin" --version | tee logs/version.txt
"$ccache_bin" --zero-stats

# Keep counts visible in the Actions log even if the hosted runner times out.
progress() {
  "$ccache_bin" --print-stats | awk '
    $1 == "direct_cache_hit" || $1 == "preprocessed_cache_hit" || $1 == "cache_miss" {
      printf "%s=%d ", $1, $2
    } END {print ""}'
}
(while sleep 300; do progress; done) &
monitor=$!
trap 'kill "$monitor" 2>/dev/null || true' EXIT
start=$SECONDS
result=0
{ "${build[@]}" -A v8 > logs/output.txt; } 2>&1 | tee logs/v8.log || result=$?
elapsed=$((SECONDS - start))
"$ccache_bin" --print-stats > logs/stats.txt
"$ccache_bin" -s -v | tee logs/summary.txt
stat_count() {
  awk -v key="$1" '$1 == key { value=$2 } END { print value+0 }' logs/stats.txt
}
direct=$(stat_count direct_cache_hit)
preprocessed=$(stat_count preprocessed_cache_hit)
misses=$(stat_count cache_miss)
hits=$((direct + preprocessed))
rate=$(awk -v h="$hits" -v m="$misses" 'BEGIN { printf "%.2f", 100*h/(h+m ? h+m : 1) }')
ninja=$(sed -n 's/^.*V8_NINJA_SECONDS=\([0-9][0-9]*\).*$/\1/p' logs/v8.log | tail -1)
size=$(du -sk "$CACHE_DIR" | awk '{print $1}')
{
  echo '| Phase | Nix build (s) | Ninja (s) | Direct | Preprocessed | Misses | Hit rate | Cache KiB | Exit |'
  echo '|---|---:|---:|---:|---:|---:|---:|---:|---:|'
  echo "| $PHASE | $elapsed | ${ninja:-n/a} | $direct | $preprocessed | $misses | $rate% | $size | $result |"
} | tee -a "$GITHUB_STEP_SUMMARY"

if (( result != 0 )); then exit "$result"; fi
out=$(cat logs/output.txt)
test -s "$out/lib/pkgconfig/v8.pc"
ls "$out"/lib/*.a > logs/libraries.txt
# A fully substituted build, or a non-functioning wrapper, is not a measurement.
test "$misses" -gt 0
