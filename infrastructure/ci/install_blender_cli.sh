#!/usr/bin/env bash
# Usage: bash install_blender_cli.sh LOCK CACHE_DIR WORK_DIR; stdout is the executable path.
set -euo pipefail

if [[ $# -ne 3 ]]; then
    echo "usage: $0 LOCK CACHE_DIR WORK_DIR" >&2
    exit 2
fi
lock=$1
cache=$2
work=$3
# Read to EOF; a successful NUL-delimited read means the lock contains NUL.
# Exactly one LF-terminated record is allowed, even if a second row looks valid.
record=
if IFS= read -r -d '' record < "$lock" ||
    [[ $record != *$'\n' || ${record%$'\n'} == *$'\n'* ]] ||
    ! read -r version sha extra <<< "${record%$'\n'}" ||
    [[ ! $version =~ ^([0-9]+\.[0-9]+)\.[0-9]+$ || ! $sha =~ ^[0-9a-f]{64}$ || -n $extra ]]; then
    echo "invalid Blender Linux x64 lock: $lock" >&2
    exit 2
fi
series=${version%.*}
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    echo "this Blender archive requires Linux x86_64" >&2
    exit 2
fi
top="blender-${version}-linux-x64"
archive="$cache/$top.tar.xz"
mkdir -p -- "$cache" "$work"
verify() {
    printf '%s  %s\n' "$sha" "$1" | sha256sum --check --status
}
if [[ -e $archive ]]; then
    if ! verify "$archive"; then
        echo "Blender archive cache SHA256 mismatch; remove the exact cache entry: $archive" >&2
        exit 1
    fi
    echo "Blender archive: verified cache hit" >&2
else
    temp=$(mktemp "$cache/.blender-XXXXXX")
    trap 'rm -f -- "$temp"' EXIT
    curl --fail --silent --show-error --location --proto '=https' --retry 2 \
        --connect-timeout 15 --max-time 240 --output "$temp" \
        "https://download.blender.org/release/Blender$series/$top.tar.xz"
    if ! verify "$temp"; then
        echo "Blender release archive SHA256 mismatch" >&2
        exit 1
    fi
    mv -- "$temp" "$archive"
    echo "Blender archive: verified official download" >&2
fi
stage=$(mktemp -d "$work/blender-cli-XXXXXX")
tar -xJf "$archive" -C "$stage" --no-same-owner
exe="$stage/$top/blender"
if [[ ! -x $exe ]]; then
    echo "verified Blender archive omitted executable: $exe" >&2
    exit 1
fi
printf '%s\n' "$exe"
