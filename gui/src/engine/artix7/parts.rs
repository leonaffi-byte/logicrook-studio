// SPDX-License-Identifier: MPL-2.0
//! OpenXC7 stores one chipdb per fabric. The orderable part still controls
//! the resource ceilings, the package pins and the bitstream IDCODE.
use std::path::{Path, PathBuf};

use crate::chipdb::sha256_hex;

struct Fabric {
    model: &'static str,
    die: &'static str,
    id: u32,
    // Some shared-die models have no part directory in stock Project X-Ray.
    // Only use the independently checked frame layout for these parts.
    layout_hash: Option<&'static str>,
}

// Shared Zynq IDs are checked against Project Combine and OpenOCD.
// Artix-7 IDs agree with openFPGALoader src/part.hpp. See results/artix7 for
// the frame inventory and package comparisons for the four extra models.
const SMALL_LAYOUT: &str = "416bacca2da6ce688db35453ccd3a479a06f362215faa1621658615b1bff39da";

const FABRICS: &[Fabric] = &[
    Fabric {
        model: "xc7s6",
        die: "xc7s15",
        id: 0x03622093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7s15",
        die: "xc7s15",
        id: 0x03620093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7k355t",
        die: "xc7k355t",
        id: 0x03747093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7k410t",
        die: "xc7k410t",
        id: 0x03656093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7k420t",
        die: "xc7k480t",
        id: 0x03752093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7k480t",
        die: "xc7k480t",
        id: 0x03751093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7s25",
        die: "xc7s25",
        id: 0x037c4093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7s50",
        die: "xc7s50",
        id: 0x0362f093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7s75",
        die: "xc7s100",
        id: 0x037c8093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7s100",
        die: "xc7s100",
        id: 0x037c7093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7k70t",
        die: "xc7k70t",
        id: 0x03647093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7k160t",
        die: "xc7k160t",
        id: 0x0364c093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7k325t",
        die: "xc7k325t",
        id: 0x03651093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7z007s",
        die: "xc7z010",
        id: 0x03723093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7z010",
        die: "xc7z010",
        id: 0x03722093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7z012s",
        die: "xc7z015",
        id: 0x0373c093,
        layout_hash: Some("d1fa21e93b01f7ddd0ec382f0519f7a4222a7869a365cbd417a586b2d8de006b"),
    },
    Fabric {
        model: "xc7z014s",
        die: "xc7z020",
        id: 0x03728093,
        layout_hash: Some("a5e33398424d02770e3fdccc4d7fe41f0ba8b8440b79a62ad09b60cae6048174"),
    },
    Fabric {
        model: "xc7z015",
        die: "xc7z015",
        id: 0x0373b093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7z020",
        die: "xc7z020",
        id: 0x03727093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7z030",
        die: "xc7z030",
        id: 0x0372c093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7z035",
        die: "xc7z045",
        id: 0x03732093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7z045",
        die: "xc7z045",
        id: 0x03731093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7z100",
        die: "xc7z100",
        id: 0x03736093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7a12t",
        die: "xc7s25",
        id: 0x037c3093,
        layout_hash: Some(SMALL_LAYOUT),
    },
    Fabric {
        model: "xc7a25t",
        die: "xc7s25",
        id: 0x037c2093,
        layout_hash: Some(SMALL_LAYOUT),
    },
    Fabric {
        model: "xc7a15t",
        die: "xc7a50t",
        id: 0x0362e093,
        layout_hash: Some("41c360b1e2f7e08b9051f1160a34954ce4c05a445a07f226f1f4059caf1fa1d3"),
    },
    Fabric {
        model: "xc7a35t",
        die: "xc7a50t",
        id: 0x0362d093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7a50t",
        die: "xc7a50t",
        id: 0x0362c093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7a75t",
        die: "xc7a100t",
        id: 0x03632093,
        layout_hash: Some("4e1f153303270ed3727ca40af3179020f74271ff63c4d771556020b1d3037b92"),
    },
    Fabric {
        model: "xc7a100t",
        die: "xc7a100t",
        id: 0x03631093,
        layout_hash: None,
    },
    Fabric {
        model: "xc7a200t",
        die: "xc7a200t",
        id: 0x03636093,
        layout_hash: None,
    },
];

/// Return the exact routed XC part for a catalogued XA, XQ or XC industrial part.
/// Keep the original name for the image header, reports and cache key.
pub(super) fn reference_part(part: &str) -> Option<String> {
    let (name, grade) = part.split_once('-')?;
    for [model, pkg, grades, _, device, package, speeds] in crate::core::qualified_series7() {
        if name.get(..model.len()).is_some_and(|s| s.eq_ignore_ascii_case(model))
            && name[model.len()..].eq_ignore_ascii_case(pkg)
        {
            let (_, speed) = grades.split(',').zip(speeds.split(','))
                .find(|(g, _)| g.eq_ignore_ascii_case(grade))?;
            return Some(format!("{}{}-{speed}", device.to_ascii_lowercase(), package.to_ascii_lowercase()));
        }
    }
    None
}

fn fabric(part: &str) -> Option<&'static Fabric> {
    let lower = reference_part(part).unwrap_or_else(|| part.to_ascii_lowercase());
    if lower.starts_with("xa7") || lower.starts_with("xq7") {
        let row = crate::core::qualified_series7().find(|r| r[0].eq_ignore_ascii_case(part))?;
        return FABRICS.iter().find(|f| row[4].eq_ignore_ascii_case(f.model));
    }
    FABRICS.iter().find(|f| lower.starts_with(f.model))
}

pub(super) fn idcode(part: &str) -> Option<u32> {
    fabric(part).map(|f| f.id)
}

pub fn die_name(part: &str) -> Option<&'static str> {
    fabric(part).map(|f| f.die)
}

/// For physical placement data and the FASM feature map only. Never pass
/// this name to the router as --device or to the packer as --part_name.
pub fn layout_part(part: &str) -> String {
    let mut lower = reference_part(part).unwrap_or_else(|| part.to_ascii_lowercase());
    if let Some((name, grade)) = lower.rsplit_once('-') {
        lower = format!("{name}-{}", grade.to_ascii_uppercase());
    }
    if let Some(pkg) = lower.strip_prefix("xc7k325t").and_then(|s|s.split_once('-').map(|p|p.0)) {
        match pkg {
            "fbg676" | "fbv676" | "ffg676" | "ffv676" => return "xc7k325tffg676-1".into(),
            "fbg900" | "fbv900" | "ffg900" | "ffv900" => return "xc7k325tffg900-2".into(),
            _ => {}
        }
    }
    if let Some(f) = fabric(part).filter(|f| f.layout_hash.is_some()) {
        if f.die == "xc7s25" {
            // Complete bank-to-tile map for the common 150 IOB fabric.
            // Package pin selection is separate, see package_file.
            return "xc7s25csga324-1".to_owned();
        }
        return format!("{}{}", f.die, &lower[f.model.len()..]);
    }
    lower
}

/// Return the routing graph installation for a physical die. The stock
/// router cannot use the optional full-pin graphs, so keep its package
/// files, tile grid, and cache key together when selected explicitly.
pub(in crate::engine) fn extension(base: &Path, die: &str) -> Option<&'static str> {
    match die {
        "xc7s15" | "xc7k480t" => Some("xc7-extra"),
        "xc7k355t" | "xc7k410t" => Some("xc7-kintex"),
        "xc7s100" | "xc7z045"
            if base.join("xc7-pins/build.json").is_file()
                && std::env::var("FPGAFLOW_OPENXC7_ROUTER").as_deref() != Ok("reference") =>
        {
            Some("xc7-pins")
        }
        _ => None,
    }
}

pub fn fabric_database(root: &Path, base: &Path, part: &str) -> PathBuf {
    let die = die_name(part).unwrap_or_default();
    let parent = match extension(base, die) {
        Some(folder) if die != "xc7k480t" => base.join(folder),
        _ => root.join("share/nextpnr/external/prjxray-db"),
    };
    match die.as_bytes().get(3) {
        Some(b's') => parent.join("spartan7"),
        Some(b'k') => parent.join("kintex7"),
        Some(b'z') => parent.join("zynq7"),
        _ => super::database(root),
    }
}

pub fn package_file(base: &Path, db: &Path, part: &str) -> Result<PathBuf, String> {
    let f = fabric(part).ok_or_else(|| format!("Unknown 7-series part {part}"))?;
    if f.die == "xc7s25" && f.layout_hash.is_some() {
        let reference = reference_part(part);
        let suffix = reference.as_deref().unwrap_or(part)[f.model.len()..].to_ascii_lowercase();
        let pkg = suffix.split('-').next().unwrap_or("");
        if !matches!(pkg, "cpg238" | "csg325") {
            return Err(format!("Unknown 7-series package in {part}"));
        }
        return Ok(base.join("xc7-router").join(format!("{pkg}.csv")));
    }
    let mut layout = layout_part(part);
    // The installed xc7z045 chipdb is shared with the 035. In the two
    // 900-pin packages it omits 12 bank-9 pins present in the 035 CSV.
    // Only allow the audited common pads. Keep the 035 layout and ID.
    if !db.ends_with("xc7-pins/zynq7")
        && (layout.starts_with("xc7z035ffg900-") || layout.starts_with("xc7z035ffv900-"))
    {
        layout.replace_range(..7, "xc7z045");
    }
    Ok(db.join(layout).join("package_pins.csv"))
}

pub(super) fn needs_extension(part: &str) -> bool {
    fabric(part).is_some_and(|f| f.layout_hash.is_some())
}

pub(super) fn pack_layout(db: &Path, part: &str, dir: &Path) -> Result<PathBuf, String> {
    let fabric = fabric(part).ok_or_else(|| format!("Unknown 7-series part {part}"))?;
    let layout = db.join(layout_part(part)).join("part.yaml");
    let Some(expected) = fabric.layout_hash else {
        return Ok(layout);
    };
    let bytes = std::fs::read(&layout).map_err(|e| e.to_string())?;
    if sha256_hex(&bytes) != expected {
        return Err(format!(
            "Unrecognized frame layout for {part}. Check the pinned OpenXC7 installation."
        ));
    }
    let template = std::str::from_utf8(&bytes).map_err(|e| e.to_string())?;
    let (_, regions) = template
        .split_once("\nglobal_clock_regions:")
        .ok_or("Missing 7-series frame regions")?;
    // Supply the physical part description before packing. The original
    // database and the resulting bitstream are never edited in place.
    let yaml = format!(
        "!<xilinx/xc7series/part>\nidcode: {:#x}\nglobal_clock_regions:{regions}",
        fabric.id
    );
    let file = dir.join("target-part.yaml");
    std::fs::write(&file, yaml).map_err(|e| e.to_string())?;
    Ok(file)
}

// Check both the .bit order code and the actual IDCODE register write.
// A frame comparison alone cannot distinguish two chips on one fabric.
pub(super) fn verify_header(part: &str, bytes: &[u8]) -> Result<(), String> {
    let id = fabric(part).ok_or("Unknown 7-series model")?.id;
    let mut marker = vec![b'b'];
    marker.extend_from_slice(&((part.len() + 1) as u16).to_be_bytes());
    marker.extend_from_slice(part.as_bytes());
    marker.extend_from_slice(&[0, b'c']);
    let offset = bytes
        .windows(4)
        .position(|s| s == [0xaa, 0x99, 0x55, 0x66])
        .ok_or("Missing Series-7 sync word")?;
    if !bytes[..offset].windows(marker.len()).any(|s| s == marker) {
        return Err(format!("Bitstream part name does not match {part}"));
    }
    let mut words = bytes[offset + 4..]
        .chunks_exact(4)
        .map(|s| u32::from_be_bytes(s.try_into().unwrap()));
    while let Some(header) = words.next() {
        if header == 0x30018001 {
            return if words.next() == Some(id) {
                Ok(())
            } else {
                Err(format!("Bitstream IDCODE does not match {part}"))
            };
        }
        if header >> 29 != 1 || (header >> 13) & 0x3fff == 2 {
            break;
        }
        for _ in 0..(header & 0x7ff) {
            words.next().ok_or("Incomplete Series-7 packet")?;
        }
    }
    Err(format!("Missing bitstream IDCODE for {part}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_extend_qualified_fabrics_and_keep_package_and_grade() {
        assert_eq!(layout_part("XC7A15TCSG325-2L"), "xc7a50tcsg325-2L");
        assert_eq!(layout_part("xc7a75tfgg676-3"), "xc7a100tfgg676-3");
        assert_eq!(layout_part("xc7a35tcpg236-1"), "xc7a35tcpg236-1");
        assert!(!needs_extension("xc7a35t"));
        assert_eq!(die_name("xc7a12t"), Some("xc7s25"));
        assert_eq!(layout_part("xc7a25tcpg238-2L"), "xc7s25csga324-1");
        let root = Path::new("kit");
        let db = fabric_database(root, root, "xc7a12t");
        assert!(db.ends_with("prjxray-db/spartan7"));
        assert!(package_file(root, &db, "XC7A12TCSG325-3")
            .unwrap()
            .ends_with("xc7-router/csg325.csv"));
        assert!(package_file(root, &db, "xc7a25tcpg236-1").is_err());
    }

    #[test]
    fn shared_die_is_not_shared_identity() {
        let part = "xc7a15tcpg236-1";
        let mut header = b"b\0\x10xc7a15tcpg236-1\0c\xaa\x99\x55\x66".to_vec();
        for word in [0x20000000u32, 0x30018001, 0x0362e093] {
            header.extend_from_slice(&word.to_be_bytes());
        }
        verify_header(part, &header).unwrap();
        assert!(verify_header("xc7a15tcpg236-2", &header).is_err());
        assert!(verify_header(part, &header[..header.len() - 1]).is_err());
        let n = header.len();
        header[n - 4..].copy_from_slice(&0x0362c093u32.to_be_bytes());
        assert!(verify_header(part, &header).is_err());
        header[n - 8..n - 4].copy_from_slice(&0x30004000u32.to_be_bytes());
        assert!(verify_header(part, &header).is_err());
    }
}
