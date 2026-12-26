// SPDX-License-Identifier: MPL-2.0
//! `fpgaflow boards | head` closes the output before the list ends.
use std::io::Read;
use std::process::{Command, Stdio};

#[test]
fn a_reader_that_stops_early_causes_no_error_message() {
    for args in [&["boards"][..], &["boards", "--virtual"], &["devices"], &["ip"], &["help", "build"]] {
        let mut child = Command::new(env!("CARGO_BIN_EXE_fpgaflow"))
            .args(args)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        // The program needs some milliseconds to start, so its first line finds the pipe closed.
        drop(child.stdout.take());
        let mut errors = String::new();
        child.stderr.take().unwrap().read_to_string(&mut errors).unwrap();
        child.wait().unwrap();
        assert_eq!(errors, "", "{args:?}");
    }
}
