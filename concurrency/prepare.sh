#!/usr/bin/env bash
# Prepare all builds from pinned commits in a fresh directory.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
cd "$1"
git init -q repo
snapshot() {
    git -C repo fetch -q --depth=1 https://github.com/pgsentinel/pgsentinel.git "$2"
    mkdir "$1"
    git -C repo archive "$2" src | tar -xC "$1"
}
snapshot upstream 145e73f738821b1fe36575c728635dd7aba26a6a
snapshot inline ca56bf0905438859b096dbcfba91a7633fff9261
snapshot direct 465a1aa1a1f02229d98092100cc12028efb3b317

# Keep #82's collector at both conflicts, then restore #84's API check and call.
cp -r inline direct_inline
git merge-file --theirs direct_inline/src/pgsentinel.c upstream/src/pgsentinel.c direct/src/pgsentinel.c
(cd direct_inline && git apply "$here/combine.patch")
for prefix in '' direct_; do
    cp -r "${prefix}inline" "${prefix}paced"
    loop=spi
    if [[ -n $prefix ]]; then loop=direct; fi
    (cd "${prefix}paced" && git apply "$here/common.patch" && git apply "$here/$loop-loop.patch")
done
python3 "$here/trace.py"
