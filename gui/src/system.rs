// SPDX-License-Identifier: MPL-2.0
//! A small RISC-V computer described by a project's `system.json`. The hardware files, the C
//! header and the linker script are generated from that description.

mod config;
mod files;
pub(crate) mod firmware;
mod generate;
mod loader;
mod project;

pub use config::*;
pub use files::*;
pub use firmware::*;
pub use generate::*;
pub use loader::*;
pub use project::*;
