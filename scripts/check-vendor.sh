#!/bin/bash
# Check that vendor/image-webp is the published crate plus vendor/image-webp.patch, nothing else.
# Cargo.lock has the checksum of the published crate, because the tests use it too.
set -e
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
source ./env.sh
name=image-webp-0.2.5
cargo fetch --quiet --locked
crate=$(echo "$CARGO_HOME"/registry/cache/*/"$name.crate")
sum=$(grep -A 4 '^name = "image-webp"' Cargo.lock | sed -n 's/^checksum = "\(.*\)"/\1/p')
echo "$sum  $crate" | sha256sum --check --quiet
temp=$(mktemp -d)
trap 'rm -r -- "$temp"' EXIT
tar -xzf "$crate" -C "$temp"
patch --quiet -d "$temp/$name" -p1 <vendor/image-webp.patch
diff -r -x Cargo.lock -x Cargo.toml.orig -x .cargo_vcs_info.json "$temp/$name" vendor/image-webp
echo "vendor/image-webp is $name plus the patch"
