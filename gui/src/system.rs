// SPDX-License-Identifier: MPL-2.0
//! A small RISC-V computer described by a project's `system.json`. The hardware files, the C
//! header and the linker script are generated from that description.

mod config;
mod files;
mod generate;

pub use config::*;
pub use files::*;
pub use generate::*;
