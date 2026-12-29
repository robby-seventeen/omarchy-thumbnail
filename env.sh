# Source this to use the project-local toolchain. Nothing outside .tools is touched.
_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
export RUSTUP_HOME="$_root/.tools/rustup" CARGO_HOME="$_root/.tools/cargo"
export PATH="$_root/.tools/bin:$_root/.tools/cargo/bin:$PATH"
# Fuzzing only. Everything else uses the stable default.
export FUZZ_TOOLCHAIN=nightly-2026-12-27
