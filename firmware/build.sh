#!/bin/bash
# Build the patched StackChan firmware inside the espressif/idf:v6.1 container.
#
# From this folder (on Windows, in Git Bash, put MSYS_NO_PATHCONV=1 in front):
#   docker run --rm \
#     -v "$PWD/../../StackChan":/src:ro -v "$PWD/build-out":/out \
#     -v stackchan-work:/work -v "$PWD":/scripts:ro \
#     espressif/idf:v6.1 bash /scripts/build.sh
#
# /src is the m5stack/StackChan checkout with apply_patch.py already run (change the first path to yours).
# /out gets stack-chan.bin, generated_assets.bin, merged.bin, and flasher_args.json.
# /work is a named volume, so the fetched dependencies and the build cache survive between runs.
set -euo pipefail

mkdir -p /work/StackChan
# Copy the source in (the Windows bind mount is too slow to build on); keep fetched repos and build/
cp -a /src/. /work/StackChan/
cd /work/StackChan/firmware

if [ ! -d xiaozhi-esp32 ]; then
    git config --global --add safe.directory '*'
    python3 ./fetch_repos.py
fi

# The firmware's CMake finds sources with file(GLOB_RECURSE) at configure time,
# so re-run configure every build or newly added files (our app) are silently left out
idf.py reconfigure
idf.py build
idf.py merge-bin -o merged.bin

mkdir -p /out
cp build/stack-chan.bin build/merged.bin build/flash_args /out/ 2>/dev/null || true
cp build/*.bin /out/
cp build/flasher_args.json /out/
ls -la /out
