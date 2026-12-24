"""Physical package pin maps and part pin rules for LogicRook GAL and ATF devices."""

# JEDEC 28-lead PLCC, 28-pad ceramic LCC, and ispGAL22V10/ispGAL22LV10 28-lead SSOP
# to 24-pin DIP logical pins.
# Physical pins 1, 8, 15, and 22 are NC, extra power/ground, or ISP pins and
# cannot be constrained as logic signals.
PLCC28_TO_DIP24 = {
    **{pin: pin - 1 for pin in range(2, 8)},
    **{pin: pin - 2 for pin in range(9, 15)},
    **{pin: pin - 3 for pin in range(16, 22)},
    **{pin: pin - 4 for pin in range(23, 29)},
}

DIP20_MAP = {pin: pin for pin in range(1, 21)}
DIP24_MAP = {pin: pin for pin in range(1, 25)}
DIP28_MAP = {pin: pin for pin in range(1, 29)}

PACKAGES = {
    "DIP20": (20, DIP20_MAP),
    "SOIC20": (20, DIP20_MAP),
    "TSSOP20": (20, DIP20_MAP),
    "PLCC20": (20, DIP20_MAP),
    "CERDIP20": (20, DIP20_MAP),
    "LCC20": (20, DIP20_MAP),
    "DIP24": (24, DIP24_MAP),
    "SOIC24": (24, DIP24_MAP),
    "TSSOP24": (24, DIP24_MAP),
    "CERDIP24": (24, DIP24_MAP),
    "PLCC28": (24, PLCC28_TO_DIP24),
    "SSOP28": (24, PLCC28_TO_DIP24),
    "LCC28": (24, PLCC28_TO_DIP24),
    "DIP28": (28, DIP28_MAP),
}

# Lattice *ZD zero-power devices use logical pin 4 (physical pin 4 on 20-pin/24-pin
# packages, physical pin 5 on 28-pin PLCC/LCC/SSOP) as a dedicated Power-Down Pin (DPP).
DEDICATED_PD_MODELS = frozenset({
    "GAL16V8ZD",
    "GAL16LV8ZD",
    "GAL20V8ZD",
    "GAL20LV8ZD",
    "GAL22LV10ZD",
})


def _package_table(package, expected_logical_pins=None):
    if package not in PACKAGES:
        raise ValueError(f"unsupported package {package}")
    # Native 28-pin devices (e.g. GAL26CV12) map 28-lead PLCC 1:1 with no NC pins.
    if package == "PLCC28" and expected_logical_pins == 28:
        return 28, DIP28_MAP
    return PACKAGES[package]


def default_package(layout):
    if layout in ("GAL16V8", "GAL16VP8", "GAL18V10"):
        return "DIP20"
    if layout == "GAL26CV12":
        return "DIP28"
    return "DIP24"


def is_28pin_package(package, expected_logical_pins=None):
    """Return True if package uses the 28-pin to 24-pin DIP remapping."""
    _, table = _package_table(package, expected_logical_pins)
    return table is PLCC28_TO_DIP24


def is_dedicated_pd(part):
    """Return True if part has a dedicated hardware Power-Down Pin (DPP) on logical pin 4."""
    return bool(part) and part.upper().split("-", 1)[0] in DEDICATED_PD_MODELS


def reserved_logical_pins(part):
    """Return logical DIP pin numbers reserved by hardware on part (e.g. pin 4 DPP on *ZD)."""
    return {4} if is_dedicated_pd(part) else set()


def validate_part_pins(part, logical_pins, package=None):
    """Reject logical pins that are dedicated hardware pins on part (such as pin 4 DPP)."""
    reserved = reserved_logical_pins(part)
    if not reserved:
        return
    for port, dip in logical_pins.items():
        if dip in reserved:
            phys = physical_pin(dip, package) if package is not None else dip
            raise ValueError(
                f"pin {phys} (logical pin {dip}, port {port}) is dedicated power-down (DPP) on {part}"
            )


def normalize_pins(physical_pins, package, expected_logical_pins, part=None):
    """Map physical package pin numbers from a PCF to logical DIP pin numbers."""
    logical_count, table = _package_table(package, expected_logical_pins)
    if logical_count != expected_logical_pins:
        raise ValueError(f"package {package} expects {logical_count} logical pins, not {expected_logical_pins}")
    logical = {}
    pin_map = {}
    for port, phys in physical_pins.items():
        if phys not in table:
            raise ValueError(f"pin {phys} is NC, reserved, or out of range for {package}")
        dip = table[phys]
        logical[port] = dip
        pin_map[port] = {"physical": phys, "logical": dip}
    if part is not None:
        validate_part_pins(part, logical, package)
    return logical, pin_map


def physical_pin(logical_pin, package, expected_logical_pins=None):
    """Return the physical pin number on package for a logical DIP pin."""
    _, table = _package_table(package, expected_logical_pins)
    for phys, dip in table.items():
        if dip == logical_pin:
            return phys
    raise ValueError(f"logical pin {logical_pin} has no pin on {package}")
