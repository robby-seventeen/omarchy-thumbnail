#![forbid(unsafe_code)]

use std::ffi::OsString;
use std::fmt::Display;
use std::io::Write;
use std::panic::catch_unwind;
use std::path::PathBuf;
use std::process::ExitCode;

use omarchy_thumbnail::{MAX_OUTPUT_SIDE, Options, thumbnail_file};
use rustix::process::{
    DumpableBehavior, Resource, Rlimit, getrlimit, set_dumpable_behavior, setrlimit,
};

const USAGE: &str = "Usage: omarchy-thumbnail IN OUT --size WxH [--quality 82]";

/// The library refuses images that need more than 384 MiB. This leaves room for the resizer, the
/// output, and an estimate that is a little off.
const MAX_ADDRESS_SPACE: u64 = 640 << 20;
/// The library stops a JPEG or GIF after 10 seconds. The largest images of other kinds take about 2.
const MAX_CPU_SECONDS: u64 = 20;

fn parse(args: impl Iterator<Item = OsString>) -> Option<(PathBuf, PathBuf, Options)> {
    let mut paths = Vec::new();
    let (mut size, mut quality) = (None, 82);
    let mut args = args;
    while let Some(arg) = args.next() {
        match arg.to_str() {
            Some("--size") => {
                let value = args.next()?.into_string().ok()?;
                let (width, height) = value.split_once('x')?;
                size = Some((width.parse().ok()?, height.parse().ok()?));
            }
            Some("--quality") => quality = args.next()?.to_str()?.parse().ok()?,
            Some(flag) if flag.starts_with("--") => return None,
            _ => paths.push(PathBuf::from(arg)),
        }
    }
    let [input, output] = paths.try_into().ok()?;
    let (width, height) = size?;
    let sides = 1..=MAX_OUTPUT_SIDE;
    let valid = sides.contains(&width) && sides.contains(&height) && (1..=100).contains(&quality);
    valid.then_some((
        input,
        output,
        Options {
            width,
            height,
            quality,
        },
    ))
}

/// Backstop for a decoder that takes more memory or time than its header suggested. An allocation
/// that fails aborts the process, which must not alert the desktop's crash reporter.
fn limit_process() {
    for (resource, most) in [
        (Resource::As, MAX_ADDRESS_SPACE),
        (Resource::Cpu, MAX_CPU_SECONDS),
    ] {
        let old = getrlimit(resource);
        let lower = |limit: Option<u64>| Some(limit.unwrap_or(most).min(most));
        let new = Rlimit {
            current: lower(old.current),
            maximum: lower(old.maximum),
        };
        let _ = setrlimit(resource, new);
    }
    let _ = set_dumpable_behavior(DumpableBehavior::NotDumpable);
}

/// Like `eprintln!`, which panics when stderr is not writable.
fn report(message: impl Display) {
    let _ = writeln!(std::io::stderr(), "{message}");
}

fn main() -> ExitCode {
    let Some((input, output, options)) = parse(std::env::args_os().skip(1)) else {
        report(USAGE);
        return ExitCode::from(2);
    };
    limit_process();
    match catch_unwind(|| thumbnail_file(&input, &output, options).map_err(|e| e.to_string())) {
        Ok(Ok(())) => return ExitCode::SUCCESS,
        Ok(Err(error)) => report(format_args!("omarchy-thumbnail: {error}")),
        Err(_) => report(format_args!(
            "omarchy-thumbnail: {input:?}: decoder panicked"
        )),
    }
    ExitCode::FAILURE
}
