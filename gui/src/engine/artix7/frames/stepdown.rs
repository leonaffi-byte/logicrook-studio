// SPDX-License-Identifier: MPL-2.0
//! Expand Artix-7 IOB33 low-voltage bank features, as in the pinned
//! Project X-Ray fasm2frames. Visit only package-listed tiles, including
//! unbonded mates on two-site tiles. Never add a tag to an occupied half.
use super::*;

const TAG: &str = "LVCMOS12_LVCMOS15_LVCMOS18_SSTL135_SSTL15.STEPDOWN";

pub(super) fn supported(tile: &str, key: &str) -> bool {
    if tile.starts_with("HCLK_IOI3_") {
        return key == "STEPDOWN";
    }
    tile.contains("IOB33_") && matches!(key.split_once('.'), Some(("IOB_Y0" | "IOB_Y1", TAG)))
}

#[derive(Default)]
pub(super) struct BankUse<'a> {
    occupied: HashSet<(&'a str, &'a str)>,
    low: HashSet<&'a str>,
}

impl<'a> BankUse<'a> {
    pub(super) fn observe(&mut self, f: &Feature<'a>) {
        if !f.tile.contains("IOB33_") || !f.digits.contains('1') {
            return;
        }
        if let Some((site, tag)) = f.key.split_once('.') {
            self.occupied.insert((f.tile, site));
            if tag == TAG {
                self.low.insert(f.tile);
            }
        }
    }

    pub(super) fn expand(self, a: &mut Assembler<'_>, part: &str) -> Result<(), String> {
        if self.low.is_empty() {
            return Ok(());
        }
        let folder = a.db.join(part);
        let pins =
            fs::read_to_string(folder.join("package_pins.csv")).map_err(|e| e.to_string())?;
        let data = fs::read(folder.join("part.json")).map_err(|e| e.to_string())?;
        #[derive(Deserialize)]
        struct Part {
            iobanks: BTreeMap<String, String>,
        }
        let part: Part = serde_json::from_slice(&data).map_err(|e| e.to_string())?;
        let mut lines = pins.lines();
        if lines.next() != Some("pin,bank,site,tile,pin_function") {
            return Err("Unknown pin table for bank expansion".into());
        }
        let mut banks = BTreeMap::new();
        for line in lines {
            let mut fields = line.split(',');
            let bank = fields
                .nth(1)
                .filter(|v| !v.is_empty())
                .ok_or("No bank for pin")?;
            let tile = fields.nth(1).ok_or("No tile for pin")?;
            if !tile.contains("IOB33_") {
                continue;
            }
            if banks.insert(tile, bank).is_some_and(|prev| prev != bank) {
                return Err(format!("Ambiguous bank for {tile}"));
            }
        }
        let active = self
            .low
            .iter()
            .map(|tile| {
                banks
                    .get(tile)
                    .copied()
                    .ok_or_else(|| format!("No package bank for {tile}"))
            })
            .collect::<Result<std::collections::BTreeSet<_>, _>>()?;
        for bank in &active {
            let loc = part
                .iobanks
                .get(*bank)
                .ok_or_else(|| format!("No clock tile for bank {bank}"))?;
            a.apply(Feature {
                tile: &format!("HCLK_IOI3_{loc}"),
                key: "STEPDOWN",
                low: 0,
                digits: "1",
            })?;
        }
        for (tile, bank) in banks {
            if !active.contains(bank) {
                continue;
            }
            let t = a
                .grid
                .get(tile)
                .ok_or_else(|| format!("Package tile {tile} missing from fabric"))?;
            let sites: &[&str] = match t.kind.as_str() {
                "LIOB33" | "RIOB33" => &["IOB_Y0", "IOB_Y1"],
                // The singleton's alias specifies which half of the full
                // IOB33 segment is present at this end of the bank.
                "LIOB33_SING" | "RIOB33_SING" => {
                    match t
                        .bits
                        .logic
                        .as_ref()
                        .and_then(|r| r.alias.as_ref())
                        .and_then(|alias| alias.sites.get("IOB33_Y0"))
                        .map(String::as_str)
                    {
                        Some("IOB33_Y0") => &["IOB_Y0"],
                        Some("IOB33_Y1") => &["IOB_Y1"],
                        _ => return Err(format!("Unknown IOB33 half for {tile}")),
                    }
                }
                _ => return Err(format!("Unknown bank tile {tile}")),
            };
            for &site in sites {
                if !self.occupied.contains(&(tile, site)) {
                    a.apply(Feature {
                        tile,
                        key: &format!("{site}.{TAG}"),
                        low: 0,
                        digits: "1",
                    })?;
                }
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn low_voltage_marks_only_occupied_halves_and_ignores_duplicates() {
        let mut used = BankUse::default();
        let e = format!("RIOB33_X43Y25.IOB_Y0.{TAG}");
        for s in [
            e.as_str(),
            e.as_str(),
            "LIOB33_X0Y1.IOB_Y1.PULLTYPE.NONE",
            "HCLK_IOI3_X1Y26.STEPDOWN",
            "LIOB33_X0Y3.IOB_Y0.TEST[0:0] = 1'b0",
        ] {
            used.observe(&parse(s).unwrap());
        }
        assert_eq!(used.occupied.len(), 2);
        assert!(!used.occupied.contains(&("RIOB33_X43Y25", "IOB_Y1")));
        assert_eq!(used.low, HashSet::from(["RIOB33_X43Y25"]));
        assert!(parse("LIOB33_X0Y1.IOB_Y1.BAD.STEPDOWN").is_err());
        assert!(parse(&format!("LIOB33_X0Y1.IOB_Y2.{TAG}")).is_err());
    }
}
