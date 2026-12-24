# SPDX-License-Identifier: MPL-2.0
"""Datasheet worst-case AC timing tables and pass-based timing estimator for SPLDs and ATF15xx.

Every value was read from a rendered page of the named document. The estimator
adds worst-case limits, so it can be slower than a real part but not faster.
"""

import math
import re

# Primary datasheet citations (document ID, URL, SHA-256 of verified PDF).
SOURCES = {
    "DS20007206A": "Microchip DS20007206A (ATF16V8B/BQL, sha256:3e7cdfa8f8a738c0)",
    "ATMEL_0425I": "Atmel 0425I (ATF16V8C, sha256:695c065b7e1dc14a)",
    "ATMEL_0453": "Atmel doc0453 (ATF16V8CZ, sha256:03d60314921d1a63)",
    "ATMEL_0407": "Atmel doc0407 (ATF20V8B/BQ/BQL, sha256:c98cde63357ab839)",
    "ATMEL_0250M": "Atmel doc0250 Rev. M (ATF22V10B/BQ/BQL, sha256:146ffac0b8379054)",
    "ATMEL_0735U": "Atmel doc0735 Rev. U (ATF22V10C/CQ, sha256:a32d9ffc9200e8bd)",
    "ATMEL_0778": "Atmel doc0778 (ATF22V10CZ/CQZ, sha256:eef7bc76f60a4937)",
    "ATMEL_0780": "Atmel doc0780 (ATF22LV10C, sha256:bbddd3c26a7f5dd0)",
    "ATMEL_0779": "Atmel doc0779 (ATF22LV10CZ/CQZ, sha256:04dea5fc6a1ede0a)",
    "LATTICE_106": "Lattice GAL16V8 (doc_id=106, sha256:1e7a0efcd8c49e75)",
    "LATTICE_102": "Lattice GAL16LV8 (doc_id=102, sha256:28c4512d99c09c23)",
    "LATTICE_105": "Lattice GAL16V8Z/ZD (doc_id=105, sha256:37c97d5ff8efd4dc)",
    "LATTICE_109": "Lattice GAL16VP8 (doc_id=109, sha256:2efa741b9120f166)",
    "LATTICE_110": "Lattice GAL18V10 (doc_id=110, sha256:2604936dee61efd6)",
    "LATTICE_115": "Lattice GAL20V8 (doc_id=115, sha256:f707036c439acf51)",
    "LATTICE_112": "Lattice GAL20LV8 (doc_id=112, sha256:fc47d6c84efe5571)",
    "LATTICE_114": "Lattice GAL20V8Z/ZD (doc_id=114, sha256:a52d9de9c52c307b)",
    "LATTICE_116": "Lattice GAL20VP8 (doc_id=116, sha256:0a505e561dafd13d)",
    "LATTICE_111": "Lattice GAL20RA10 (doc_id=111, sha256:079b72259325855d)",
    "LATTICE_117": "Lattice GAL20XV10 (doc_id=117, sha256:b7e3404c47ccf634)",
    "LATTICE_120": "Lattice GAL22V10 (doc_id=120, sha256:2a9b0821089bafd1)",
    "LATTICE_118": "Lattice GAL22LV10 (doc_id=118, sha256:e893eba494e601c3)",
    "LATTICE_119": "Lattice GAL22LV10Z/ZD (doc_id=119, sha256:3c06a0d81349aeb4)",
    "LATTICE_100": "Lattice ispGAL22V10 (doc_id=100, sha256:5ebc27187396124d)",
    "LATTICE_99": "Lattice ispGAL22LV10 (doc_id=99, sha256:37ed5b5f3d06c292)",
    "LATTICE_122": "Lattice GAL26CV12 (doc_id=122, sha256:52c91f1342669d8e)",
    "LATTICE_121": "Lattice GAL26CLV12 (doc_id=121, sha256:d0095f8924bb8439)",
    "AMD_16493D": "AMD Pub. 16493 Rev. D (PALCE16V8H/Q, sha256:35ebd1b18a0b2a86)",
    "AMD_16493E": "AMD/Lattice Pub. 16493 Rev. E (PALCE16V8Z, sha256:fbc1f9d7fb144167)",
    "AMD_16491D": "AMD Pub. 16491 Rev. D (PALCE20V8H/Q, sha256:ebb7c4eef2ac7794)",
    "AMD_16492D": "AMD Pub. 16492 Rev. D (PAL16R8 Family, sha256:be135d356cc6ed09)",
    "AMD_16490D": "AMD Pub. 16490 Rev. D (PAL20R8 Family, sha256:c57088d83671237a)",
    "TI_PAL16AM": "TI PAL16R8AM Family (SRPS015, sha256:e32af20baaf99522)",
    "TI_TIBPAL16_15M": "TI TIBPAL16L8/R4/R6/R8-15M (sha256:ee208ba94c2e8907)",
    "TI_TIBPAL16_20M": "TI TIBPAL16L8/R4/R6/R8-20M (SRPS019A, sha256:0ed1e1b929f09e46)",
    "TI_TIBPAL20_20M": "TI TIBPAL20L8/R4/R6/R8-20M (SRPS021A, sha256:c247b0c0888188fd)",
    "DS20006619A": "Microchip DS20006619A (ATF1502AS/ASL, sha256:efcf2b853c755040)",
    "DS20006485A": "Microchip DS20006485A (ATF1502ASV, sha256:eb7839c4498b0337)",
    "DS20006580A": "Microchip DS20006580A (ATF1504AS/ASL, sha256:48490577dba87dd3)",
    "DS20006185A": "Microchip DS20006185A (ATF1504ASV/ASVL, sha256:ea54137a6f79b298)",
    "DS20006682A": "Microchip DS20006682A (ATF1508AS/ASL, sha256:f7f6c8d626fbc411)",
    "DS20006575A": "Microchip DS20006575A (ATF1508ASV/ASVL, sha256:f869dca63a73b6c8)",
    "ICT_1994": "ICT 1994 PEEL Products Data Book (sha256:b0660c6c2b63bbd6)",
    "CYPRESS_1994": "Cypress 1994 Programmable Logic Data Book (sha256:dc9f3bfae52a411e)",
    "AMD_16492D_CYPRESS": "AMD Pub. 16492 Rev. D (PAL16R8 Family, sha256:be135d356cc6ed09), "
                          "tCO from Cypress 1994 Programmable Logic Data Book p. 2-8 (sha256:dc9f3bfae52a411e)",
    "AMD_1990": "AMD 1990 PAL Device Data Book (sha256:9f399aec80a1b753)",
    "AMD_1988": "AMD/MMI 1988 PAL Device Data Book (sha256:4aac0fca854549d5)",
    "NAT_1990": "National Semiconductor 1990 Programmable Logic Devices Data Book (sha256:bae85095a415b05c)",
    "SIG_1981": "Signetics 1981 Integrated Fuse Logic Data Book (sha256:39a07527b09dfc11)",
    "SIG_1987": "Signetics 1987 Programmable Logic Data Manual (sha256:16a02a2b52aac845)",
}


def _spec(tpd, tco, tsu, fmax, src, page=None, *, tcf=None, tpd_fb=None, tco2=None, ten=None, ten_slow=None,
          tar=None, tsp=None, tacop=None, tsa=0.0, slow=0.0, tsexp=0.0, tpexp=0.0):
    """One speed grade.

    tcf      clock to internal feedback. The default is tCO.
    tpd_fb   delay of one more array pass
    tco2     clock to a combinational output through registered feedback. The default is tCF + tPD.
    ten      product-term output enable or disable, the slower of the two (ten_slow: slow slew)
    tar      asynchronous reset or preset to output
    tsp      setup or recovery time of the synchronous preset product term, the longer of the two
    tacop    product-term clock to output
    tsa      wake-up time to add when the device was in automatic standby
    slow     extra output delay with the slow slew setting
    """
    def f(v):
        return None if v is None else float(v)
    tcf = tco if tcf is None else tcf
    if tco2 is None and tco is not None:
        tco2 = tcf + tpd
    return {
        "tpd_ns": f(tpd), "tco_ns": f(tco), "tsu_ns": f(tsu), "tcf_ns": f(tcf), "fmax_mhz": f(fmax),
        "tpd_fb_ns": f(tpd if tpd_fb is None else tpd_fb), "tco2_ns": f(tco2),
        "ten_ns": f(ten), "ten_slow_ns": f(ten if ten_slow is None else ten_slow),
        "tar_ns": f(tar), "tsp_ns": f(tsu if tsp is None else tsp),
        "tacop_ns": f(tco if tacop is None else tacop),
        "tsa_ns": f(tsa), "slow_ns": f(slow), "tsexp_ns": f(tsexp), "tpexp_ns": f(tpexp),
        "source": SOURCES[src] + (f" p. {page}" if page else ""),
    }


def _amd(tpd, tco, tsu, fmax, src, page=None, **kw):
    """AMD says that its tCF is calculated and not guaranteed, so clock to combinational output uses tCO + tPD."""
    return _spec(tpd, tco, tsu, fmax, src, page, tco2=tco + tpd, **kw)


def _atf15(tpd1, tcop, tsu, fcnt, src, *, tpd2, tcf, tacop, tsexp, tpexp,
           tin, tuim, tlac, tioe, tclr, tod1, tod3, tzx1, tzx3, txz):
    """ATF15xx. The sheets have no enable or reset row, so those paths follow the printed timing model."""
    control = tin + tuim + tlac
    return _spec(tpd1, tcop, tsu, fcnt, src, tcf=tcf, tpd_fb=tpd2, tco2=tcop + tpd1, tacop=tacop,
                 ten=control + tioe + max(tzx1, txz), ten_slow=control + tioe + max(tzx3, txz),
                 tar=control + tclr + tod1, slow=tod3 - tod1, tsexp=tsexp, tpexp=tpexp)


# Verified worst-case datasheet timing specs keyed by (family_key, grade_str).
# Grades not present in our downloaded primary datasheets are intentionally omitted.
SPECS = {
    # --- Microchip / Atmel GAL-compatible ---
    ("ATF16V8B", "-10"): _spec(10, 7, 7.5, 74, "DS20007206A", tcf=6, ten=10),
    ("ATF16V8B", "-15"): _spec(15, 10, 12, 50, "DS20007206A", tcf=8, ten=15),
    ("ATF16V8C", "-5"): _spec(5, 4, 3, 166, "ATMEL_0425I", tcf=3, ten=6),
    ("ATF16V8C", "-7"): _spec(7.5, 5, 5, 125, "ATMEL_0425I", tcf=3, ten=9),
    ("ATF16V8CZ", "-12"): _spec(12, 8, 10, 62, "ATMEL_0453", tcf=6, ten=15),
    ("ATF16V8CZ", "-15"): _spec(15, 10, 12, 50, "ATMEL_0453", tcf=8, ten=15),
    ("ATF20V8B", "-7"): _spec(7.5, 5, 5, 125, "ATMEL_0407", tcf=3, ten=9),
    ("ATF20V8B", "-10"): _spec(10, 7, 7.5, 74, "ATMEL_0407", tcf=6, ten=10),
    ("ATF20V8B", "-15"): _spec(15, 10, 12, 50, "ATMEL_0407", tcf=8, ten=15),
    ("ATF20V8B", "-25"): _spec(25, 12, 15, 40, "ATMEL_0407", tcf=10, ten=20),
    ("ATF22V10B", "-10"): _spec(10, 6.5, 4.5, 142, "ATMEL_0250M", tcf=2.5, ten=10, tar=12, tsp=8),
    ("ATF22V10B", "-15"): _spec(15, 8, 10, 69, "ATMEL_0250M", tcf=2.5, ten=15, tar=20, tsp=10),
    ("ATF22V10C", "-5"): _spec(5, 4, 3, 166, "ATMEL_0735U", tcf=2.5, ten=6, tar=7, tsp=4),
    ("ATF22V10C", "-7"): _spec(7.5, 4.5, 3.5, 142, "ATMEL_0735U", tcf=2.5, ten=7.5, tar=10, tsp=5),
    # Notes 2 and 3 of the sheet: DIP parts have tCO 5.5 ns.
    ("ATF22V10C", "-7 DIP"): _spec(7.5, 5.5, 3.5, 142, "ATMEL_0735U", tcf=2.5, ten=7.5, tar=10, tsp=5),
    ("ATF22V10C", "-10"): _spec(10, 6.5, 4.5, 117, "ATMEL_0735U", tcf=2.5, ten=10, tar=12, tsp=8),
    ("ATF22V10C", "-15"): _spec(15, 8, 10, 80, "ATMEL_0735U", tcf=2.5, ten=15, tar=20, tsp=10),
    ("ATF22V10CZ", "-12"): _spec(12, 8, 10, 62, "ATMEL_0778", tcf=6, ten=15, tar=10, tsp=10),
    ("ATF22V10CZ", "-15"): _spec(15, 8, 10, 69, "ATMEL_0778", tcf=4.5, ten=15, tar=15, tsp=10),
    ("ATF22V10CZ", "-20"): _spec(20, 12, 14, 45.5, "ATMEL_0778", tcf=8, ten=20, tar=22, tsp=14),
    ("ATF22LV10C", "-10"): _spec(10, 6.5, 7.5, 80, "ATMEL_0780", tcf=5, ten=12, tar=13, tsp=10),
    ("ATF22LV10C", "-15"): _spec(15, 10, 12, 50, "ATMEL_0780", tcf=8, ten=15, tar=15, tsp=10),
    ("ATF22LV10CZ", "-25"): _spec(25, 15, 15, 35.7, "ATMEL_0779", tcf=13, ten=25, tar=25, tsp=15),
    ("ATF22LV10CZ", "-30"): _spec(30, 20, 18, 30, "ATMEL_0779", tcf=15, ten=30, tsp=20),

    # --- Lattice GAL ---
    ("GAL16V8", "-3"): _spec(3.5, 3, 2.5, 200, "LATTICE_106", tcf=2.5, ten=4.5),
    ("GAL16V8", "-5"): _spec(5, 4, 3, 166, "LATTICE_106", tcf=3, ten=6),
    ("GAL16V8", "-7"): _spec(7.5, 5, 5, 125, "LATTICE_106", tcf=3, ten=9),
    ("GAL16V8", "-10"): _spec(10, 7, 7.5, 71.4, "LATTICE_106", tcf=6, ten=10),
    ("GAL16V8", "-15"): _spec(15, 10, 12, 50, "LATTICE_106", tcf=8, ten=15),
    ("GAL16V8", "-20"): _spec(20, 11, 13, 45.4, "LATTICE_106", tcf=9, ten=18),
    ("GAL16V8", "-25"): _spec(25, 12, 15, 40, "LATTICE_106", tcf=10, ten=20),
    ("GAL16LV8", "-3"): _spec(3.5, 2.5, 3, 200, "LATTICE_102", tcf=2, ten=4.5),
    ("GAL16LV8", "-5"): _spec(5, 3, 4, 166, "LATTICE_102", tcf=2, ten=6),
    ("GAL16LV8", "-7"): _spec(7.5, 5, 6, 100, "LATTICE_102", tcf=4, ten=9),
    ("GAL16LV8", "-10"): _spec(10, 7, 7, 83.3, "LATTICE_102", tcf=5, ten=10),
    ("GAL16LV8", "-15"): _spec(15, 10, 12, 50, "LATTICE_102", tcf=8, ten=15),
    ("GAL16V8Z", "-12"): _spec(12, 8, 10, 62.5, "LATTICE_105", tcf=6, ten=15, tsa=13),
    ("GAL16V8Z", "-15"): _spec(15, 10, 15, 45.5, "LATTICE_105", tcf=7, ten=15, tsa=15),
    # The ZD parts have a power-down pin and no automatic standby.
    ("GAL16V8ZD", "-12"): _spec(12, 8, 10, 62.5, "LATTICE_105", tcf=6, ten=15),
    ("GAL16V8ZD", "-15"): _spec(15, 10, 15, 45.5, "LATTICE_105", tcf=7, ten=15),
    ("GAL16VP8", "-15"): _spec(15, 10, 8, 80, "LATTICE_109", tcf=4.5, ten=15),
    ("GAL16VP8", "-25"): _spec(25, 15, 10, 50, "LATTICE_109", tcf=10, ten=20),
    ("GAL18V10", "-7"): _spec(7.5, 5.5, 5.5, 111, "LATTICE_110", tcf=3.5, ten=8, tar=13, tsp=10),
    ("GAL18V10", "-10"): _spec(10, 7, 6, 105, "LATTICE_110", tcf=3.5, ten=10, tar=13, tsp=10),
    ("GAL18V10", "-15"): _spec(15, 10, 8, 66.7, "LATTICE_110", tcf=7, ten=15, tar=20, tsp=10),
    ("GAL18V10", "-20"): _spec(20, 12, 12, 45.4, "LATTICE_110", tcf=10, ten=20, tar=20, tsp=12),
    ("GAL20V8C", "-5"): _spec(5, 4, 3, 166, "LATTICE_115", tcf=3, ten=6),
    ("GAL20V8C", "-7"): _spec(7.5, 5, 5, 125, "LATTICE_115", tcf=3, ten=9),
    ("GAL20V8C", "-10"): _spec(10, 7, 7.5, 71.4, "LATTICE_115", tcf=6, ten=10),
    ("GAL20V8B", "-7"): _spec(7.5, 5, 7, 100, "LATTICE_115", tcf=3, ten=9),
    ("GAL20V8B", "-10"): _spec(10, 7, 10, 62.5, "LATTICE_115", tcf=6, ten=10),
    ("GAL20V8B", "-15"): _spec(15, 10, 12, 50, "LATTICE_115", tcf=8, ten=15),
    ("GAL20V8B", "-20"): _spec(20, 11, 13, 45.4, "LATTICE_115", tcf=9, ten=18),
    ("GAL20V8B", "-25"): _spec(25, 12, 15, 40, "LATTICE_115", tcf=10, ten=25),
    ("GAL20LV8", "-3"): _spec(3.5, 2.5, 3, 200, "LATTICE_112", tcf=2, ten=4.5),
    ("GAL20LV8", "-5"): _spec(5, 3, 4, 166, "LATTICE_112", tcf=2, ten=6),
    ("GAL20LV8", "-7"): _spec(7.5, 5, 5, 125, "LATTICE_112", tcf=3, ten=7.5),
    ("GAL20V8Z", "-12"): _spec(12, 8, 10, 62.5, "LATTICE_114", tcf=6, ten=15, tsa=13),
    ("GAL20V8Z", "-15"): _spec(15, 10, 15, 45.5, "LATTICE_114", tcf=7, ten=15, tsa=15),
    # The ZD parts have a power-down pin and no automatic standby.
    ("GAL20V8ZD", "-12"): _spec(12, 8, 10, 62.5, "LATTICE_114", tcf=6, ten=15),
    ("GAL20V8ZD", "-15"): _spec(15, 10, 15, 45.5, "LATTICE_114", tcf=7, ten=15),
    ("GAL20VP8", "-15"): _spec(15, 10, 8, 80, "LATTICE_116", tcf=4.5, ten=15),
    ("GAL20VP8", "-25"): _spec(25, 15, 10, 50, "LATTICE_116", tcf=10, ten=20),
    ("GAL20RA10", "-7"): _spec(7.5, 9, 3, 83.3, "LATTICE_111", tcf=9, ten=7.5, tar=9),
    ("GAL20RA10", "-10"): _spec(10, 11, 4, 66.7, "LATTICE_111", tcf=11, ten=10, tar=11),
    ("GAL20RA10", "-15"): _spec(15, 15, 7, 45, "LATTICE_111", tcf=15, ten=15, tar=15),
    ("GAL20RA10", "-20"): _spec(20, 20, 10, 33.3, "LATTICE_111", tcf=20, ten=20, tar=20),
    ("GAL20RA10", "-30"): _spec(30, 30, 20, 20, "LATTICE_111", tcf=30, ten=30, tar=30),
    ("GAL20XV10", "-10"): _spec(10, 7, 6, 100, "LATTICE_117", tcf=4, ten=10),
    ("GAL20XV10", "-15"): _spec(15, 8, 8, 83.3, "LATTICE_117", tcf=4, ten=15),
    ("GAL20XV10", "-20"): _spec(20, 10, 10, 71.4, "LATTICE_117", tcf=4, ten=20),
    ("GAL22V10", "-4"): _spec(4, 3.5, 2.5, 200, "LATTICE_120", tcf=2.5, ten=5, tar=4.5, tsp=3),
    ("GAL22V10", "-5"): _spec(5, 4, 3, 166, "LATTICE_120", tcf=3, ten=6, tar=5.5, tsp=4),
    ("GAL22V10", "-7"): _spec(7.5, 4.5, 4.5, 133, "LATTICE_120", tcf=3, ten=7.5, tar=9, tsp=5),
    ("GAL22V10", "-10"): _spec(10, 7, 6, 110, "LATTICE_120", tcf=2.5, ten=10, tar=13, tsp=8),
    ("GAL22V10", "-15"): _spec(15, 8, 10, 80, "LATTICE_120", tcf=2.5, ten=15, tar=20, tsp=10),
    ("GAL22V10", "-20"): _spec(20, 10, 12, 45.4, "LATTICE_120", tcf=8, ten=20, tar=25, tsp=14),
    ("GAL22V10", "-25"): _spec(25, 15, 15, 35.7, "LATTICE_120", tcf=13, ten=25, tar=25, tsp=15),
    ("GAL22LV10", "-4"): _spec(4, 3, 3, 182, "LATTICE_118", tcf=2.5, ten=5, tar=4.5, tsp=3.5),
    ("GAL22LV10", "-5"): _spec(5, 3.5, 3.5, 154, "LATTICE_118", tcf=3, ten=6, tar=5.5, tsp=4),
    ("GAL22LV10", "-7"): _spec(7.5, 5, 6, 111, "LATTICE_118", tcf=3, ten=10, tar=11, tsp=6),
    ("GAL22LV10", "-10"): _spec(10, 6.5, 7.5, 80, "LATTICE_118", tcf=5, ten=12, tar=13, tsp=8),
    ("GAL22LV10", "-15"): _spec(15, 10, 10, 66, "LATTICE_118", tcf=5, ten=15, tar=20, tsp=10),
    ("GAL22LV10Z", "-15"): _spec(15, 10, 10, 50, "LATTICE_119", tcf=10, ten=15, tar=20, tsp=14, tsa=15),
    ("GAL22LV10Z", "-25"): _spec(25, 15, 15, 40, "LATTICE_119", tcf=10, ten=25, tar=25, tsp=20, tsa=20),
    ("GAL22LV10ZD", "-15"): _spec(15, 10, 10, 50, "LATTICE_119", tcf=10, ten=15, tar=20, tsp=14),
    ("GAL22LV10ZD", "-25"): _spec(25, 15, 15, 40, "LATTICE_119", tcf=10, ten=25, tar=25, tsp=20),
    ("ISPGAL22V10", "-7"): _spec(7.5, 5, 6.5, 111, "LATTICE_100", tcf=2.5, ten=8, tar=13, tsp=10),
    ("ISPGAL22V10", "-10"): _spec(10, 7, 7, 105, "LATTICE_100", tcf=2.5, ten=10, tar=13, tsp=10),
    ("ISPGAL22V10", "-15"): _spec(15, 8, 10, 80, "LATTICE_100", tcf=2.5, ten=15, tar=20, tsp=10),
    ("ISPGAL22LV10", "-4"): _spec(4, 3, 3, 182, "LATTICE_99", tcf=2.5, ten=5, tar=4.5, tsp=3.5),
    ("ISPGAL22LV10", "-5"): _spec(5, 3.5, 3.5, 166, "LATTICE_99", tcf=2.5, ten=6, tar=5.5, tsp=4),
    ("ISPGAL22LV10", "-7"): _spec(7.5, 5, 5, 133, "LATTICE_99", tcf=2.5, ten=7.5, tar=9, tsp=5),
    ("ISPGAL22LV10", "-10"): _spec(10, 6.5, 7, 105, "LATTICE_99", tcf=2.5, ten=10, tar=13, tsp=10),
    ("ISPGAL22LV10", "-15"): _spec(15, 8, 10, 80, "LATTICE_99", tcf=2.5, ten=15, tar=20, tsp=10),
    ("GAL26CV12C", "-7"): _spec(7.5, 4.5, 6, 117.6, "LATTICE_122", tcf=2.5, ten=7.5, tar=9, tsp=6),
    ("GAL26CV12C", "-10"): _spec(10, 7, 7, 105, "LATTICE_122", tcf=2.5, ten=10, tar=13, tsp=10),
    ("GAL26CV12B", "-10"): _spec(10, 7, 7, 105, "LATTICE_122", tcf=2.5, ten=10, tar=13, tsp=10),
    ("GAL26CV12B", "-15"): _spec(15, 8, 10, 80, "LATTICE_122", tcf=2.5, ten=15, tar=20, tsp=10),
    ("GAL26CV12B", "-20"): _spec(20, 12, 12, 45.4, "LATTICE_122", tcf=10, ten=20, tar=25, tsp=12),
    ("GAL26CLV12", "-5"): _spec(5, 3.5, 3.5, 154, "LATTICE_121", tcf=3, ten=6, tar=6, tsp=4),
    ("GAL26CLV12", "-7"): _spec(7.5, 4.5, 5.5, 117, "LATTICE_121", tcf=3, ten=7.5, tar=9, tsp=5),

    # --- AMD PALCE ---
    ("PALCE16V8HQ", "-5"): _amd(5, 4, 3, 166, "AMD_16493D", tcf=3, ten=6),
    ("PALCE16V8HQ", "-7"): _amd(7.5, 5, 5, 125, "AMD_16493D", tcf=3, ten=9),
    ("PALCE16V8HQ", "-10"): _amd(10, 7.5, 7.5, 71.4, "AMD_16493D", tcf=6.5, ten=10),
    ("PALCE16V8HQ", "-15"): _amd(15, 10, 12, 50, "AMD_16493D", tcf=8, ten=15),
    ("PALCE16V8HQ", "-20"): _amd(20, 11, 13, 45.4, "AMD_16493D", tcf=9, ten=18),
    ("PALCE16V8HQ", "-25"): _amd(25, 12, 15, 40, "AMD_16493D", tcf=10, ten=20),
    ("PALCE16V8Z", "-12"): _amd(12, 8, 8, 77, "AMD_16493E", tcf=5, ten=13),
    ("PALCE16V8Z", "-15"): _amd(15, 10, 10, 58.8, "AMD_16493E", tcf=7, ten=15),
    ("PALCE16V8Z", "-25"): _amd(25, 10, 20, 50, "AMD_16493E", tcf=0, ten=25),
    ("PALCE20V8HQ", "-5"): _amd(5, 4, 3, 166, "AMD_16491D", tcf=3, ten=6),
    ("PALCE20V8HQ", "-7"): _amd(7.5, 5, 5, 125, "AMD_16491D", tcf=3, ten=9),
    ("PALCE20V8HQ", "-10"): _amd(10, 7.5, 7.5, 71.4, "AMD_16491D", tcf=6.5, ten=10),
    ("PALCE20V8HQ", "-15"): _amd(15, 10, 12, 50, "AMD_16491D", tcf=8, ten=15),
    ("PALCE20V8HQ", "-20"): _amd(20, 11, 13, 45.4, "AMD_16491D", tcf=9, ten=18),
    ("PALCE20V8HQ", "-25"): _amd(25, 12, 15, 40, "AMD_16491D", tcf=10, ten=25),

    # --- Bipolar PAL16 / PAL20 (AMD 16492D, 16490D, TI SRPS015/019A/021A) ---
    ("PAL16", "-4"): _amd(4.5, 4.5, 4.5, 125, "AMD_16492D_CYPRESS", tcf=3.5, ten=6.5),
    ("PAL16", "-5"): _amd(5, 5, 4.5, 125, "AMD_16492D_CYPRESS", tcf=3.5, ten=6.5),
    ("PAL16", "-7"): _amd(7.5, 6.5, 7, 100, "AMD_16492D", tcf=3, ten=10),
    ("PAL16", "D/2"): _amd(10, 7, 10, 60, "AMD_16492D", tcf=6.7, ten=10),
    ("PAL16", "B"): _amd(15, 12, 15, 37, "AMD_16492D", tcf=12, ten=15),
    ("PAL16", "B-2"): _amd(25, 15, 25, 28.5, "AMD_16492D", tcf=10, ten=25),
    ("PAL16", "A"): _amd(25, 15, 25, 28.5, "AMD_16492D", tcf=10, ten=25),
    ("PAL16", "B-4"): _amd(35, 25, 35, 16, "AMD_16492D", tcf=25, ten=35),
    # Cypress military -7DMB, -7LMB, -10DMB and -10LMB. tCF is 1/fMAX (internal feedback) - tS.
    ("PAL16", "-7M"): _amd(7, 6, 3.5, 150, "CYPRESS_1994", "2-8", tcf=3.2, ten=7),
    ("PAL16", "-10M"): _amd(10, 7, 4.5, 133, "CYPRESS_1994", "2-8", tcf=3.1, ten=10),
    ("PAL16AM", "AM"): _spec(30, 20, 25, 25, "TI_PAL16AM", tcf=20, ten=30),
    ("PAL16AM", "A-2M"): _spec(40, 25, 35, 16, "TI_PAL16AM", tcf=25, ten=40),
    ("TIBPAL16", "-15M"): _spec(15, 12, 15, 37, "TI_TIBPAL16_15M", tcf=12, ten=15),
    ("TIBPAL16", "-20M"): _spec(20, 15, 20, 28.5, "TI_TIBPAL16_20M", tcf=15, ten=20),
    ("PAL20", "-5"): _amd(5, 4, 4.5, 125, "AMD_16490D", tcf=3.5, ten=6.5),
    ("PAL20", "-7"): _amd(7.5, 6.5, 7, 100, "AMD_16490D", tcf=3, ten=10),
    ("PAL20", "-10/2"): _amd(10, 8, 10, 58.8, "AMD_16490D", tcf=7, ten=10),
    ("PAL20", "B"): _amd(15, 12, 15, 37, "AMD_16490D", tcf=12, ten=18),
    ("PAL20", "B-2"): _amd(25, 15, 25, 28.5, "AMD_16490D", tcf=10, ten=25),
    ("PAL20", "A"): _amd(25, 15, 25, 28.5, "AMD_16490D", tcf=10, ten=25),
    ("TIBPAL20", "-20M"): _spec(20, 15, 20, 28.5, "TI_TIBPAL20_20M", tcf=15, ten=25),

    # --- Microchip ATF15xx CPLDs ---
    # The ATF1502AS sheet names tOD3 (slow slew) in its timing model but has no row for it.
    # Its other output delays equal those of the ATF1504AS, so tOD3 comes from DS20006580A.
    ("ATF1502AS", "-7"): _atf15(7.5, 4.5, 6, 125, "DS20006619A", tpd2=7, tcf=2, tsexp=4, tpexp=0.8,
        tacop=7.5, tin=0.5, tuim=1, tlac=3, tioe=2, tclr=2, tod1=2, tod3=5, tzx1=4, tzx3=9, txz=4),
    ("ATF1502AS", "-10"): _atf15(10, 5, 7, 100, "DS20006619A", tpd2=9, tcf=3, tsexp=5, tpexp=0.8,
        tacop=10, tin=0.5, tuim=1, tlac=5, tioe=2, tclr=3, tod1=1.5, tod3=5.5, tzx1=5, tzx3=9, txz=5),
    ("ATF1502ASL", "-25"): _atf15(25, 13, 20, 50, "DS20006619A", tpd2=25, tcf=2, tsexp=12, tpexp=2,
        tacop=25, tin=2, tuim=2, tlac=8, tioe=4, tclr=6, tod1=6, tod3=10, tzx1=10, tzx3=12, txz=8),
    ("ATF1502ASV", "-15"): _atf15(15, 8, 11, 76.9, "DS20006485A", tpd2=12, tcf=2, tsexp=8, tpexp=1,
        tacop=15, tin=2, tuim=2, tlac=6, tioe=3, tclr=4, tod1=3, tod3=5, tzx1=7, tzx3=10, txz=6),
    ("ATF1504AS", "-7"): _atf15(7.5, 4.5, 6, 125, "DS20006580A", tpd2=7, tcf=2, tsexp=4, tpexp=0.8,
        tacop=7.5, tin=0.5, tuim=1, tlac=3, tioe=2, tclr=2, tod1=2, tod3=5, tzx1=4, tzx3=9, txz=4),
    ("ATF1504AS", "-10"): _atf15(10, 5, 7, 100, "DS20006580A", tpd2=9, tcf=3, tsexp=5, tpexp=0.8,
        tacop=10, tin=0.5, tuim=1, tlac=5, tioe=2, tclr=3, tod1=1.5, tod3=5.5, tzx1=5, tzx3=9, txz=5),
    ("ATF1504ASL", "-25"): _atf15(25, 13, 20, 50, "DS20006580A", tpd2=25, tcf=2, tsexp=12, tpexp=1.2,
        tacop=25, tin=2, tuim=2, tlac=8, tioe=4, tclr=6, tod1=6, tod3=10, tzx1=10, tzx3=12, txz=8),
    ("ATF1504ASV", "-15"): _atf15(15, 9, 11, 76.9, "DS20006185A", tpd2=12, tcf=2, tsexp=8, tpexp=1,
        tacop=15, tin=2, tuim=2, tlac=3.5, tioe=3, tclr=4, tod1=3, tod3=5, tzx1=7, tzx3=10, txz=6),
    ("ATF1504ASVL", "-20"): _atf15(20, 12, 13.5, 66, "DS20006185A", tpd2=16, tcf=3.5, tsexp=10, tpexp=1,
        tacop=18.5, tin=2.5, tuim=2.5, tlac=4.5, tioe=3, tclr=5, tod1=4, tod3=6, tzx1=9, tzx3=11, txz=7),
    ("ATF1508AS", "-7"): _atf15(7.5, 4.5, 6, 125, "DS20006682A", tpd2=7, tcf=2, tsexp=4, tpexp=0.8,
        tacop=7.5, tin=0.5, tuim=1, tlac=3, tioe=2, tclr=2, tod1=2, tod3=5, tzx1=4, tzx3=9, txz=4),
    ("ATF1508AS", "-10"): _atf15(10, 5, 7, 100, "DS20006682A", tpd2=9, tcf=3, tsexp=5, tpexp=0.8,
        tacop=10, tin=0.5, tuim=1, tlac=5, tioe=2, tclr=3, tod1=2.5, tod3=5.5, tzx1=5, tzx3=9, txz=5),
    ("ATF1508ASL", "-25"): _atf15(25, 13, 20, 50, "DS20006682A", tpd2=20, tcf=2, tsexp=12, tpexp=1.2,
        tacop=25, tin=2, tuim=2, tlac=8, tioe=4, tclr=6, tod1=6, tod3=12, tzx1=10, tzx3=12, txz=8),
    ("ATF1508ASV", "-15"): _atf15(15, 9, 11, 76.9, "DS20006575A", tpd2=12, tcf=2, tsexp=8, tpexp=1,
        tacop=15, tin=2, tuim=2, tlac=3.5, tioe=3, tclr=4, tod1=3, tod3=5, tzx1=7, tzx3=10, txz=6),
    ("ATF1508ASVL", "-20"): _atf15(20, 12, 13.5, 66, "DS20006575A", tpd2=16, tcf=3.5, tsexp=10, tpexp=1,
        tacop=18.5, tin=2.5, tuim=2.5, tlac=4.5, tioe=3, tclr=5, tod1=4, tod3=6, tzx1=9, tzx3=11, txz=7),

    # --- Small PALs without registers. MMI and National sold the same devices with other codes. ---
    ("SMALLPAL20", "STD"): _spec(35, None, None, None, "NAT_1990", "2-5"),
    ("SMALLPAL20", "A"): _spec(25, None, None, None, "NAT_1990", "2-7"),
    ("SMALLPAL20", "A2"): _spec(35, None, None, None, "NAT_1990", "2-9"),
    ("SMALLPAL20", "STD MMI"): _spec(35, None, None, None, "AMD_1988", "5-59"),
    ("PAL16C1", "STD"): _spec(35, None, None, None, "NAT_1990", "2-5"),
    ("PAL16C1", "A"): _spec(30, None, None, None, "NAT_1990", "2-7"),
    ("PAL16C1", "A2"): _spec(40, None, None, None, "NAT_1990", "2-9"),
    ("PAL16C1", "STD MMI"): _spec(40, None, None, None, "AMD_1988", "5-59"),
    ("SMALLPAL24", "STD"): _spec(40, None, None, None, "NAT_1990", "2-48"),
    ("SMALLPAL24", "A"): _spec(25, None, None, None, "NAT_1990", "2-48"),

    # --- 24-pin PAL20L10 and exclusive-OR PAL20X4/8/10. Registered feedback has tCO, not a shorter tCF. ---
    ("PAL20L10", "STD"): _spec(50, None, None, None, "NAT_1990", "2-64", ten=45),
    ("PAL20L10", "A"): _spec(30, None, None, None, "AMD_1990", "2-201", ten=30),
    ("PAL20X", "STD"): _spec(50, 30, 50, 12.5, "NAT_1990", "2-63", ten=45),
    ("PAL20X", "A"): _spec(30, 15, 30, 22.2, "AMD_1990", "2-201", ten=30),

    # --- AMD AmPAL18P8 (E: -55 to 125 C) ---
    ("AMPAL18P8", "B"): _spec(15, None, None, None, "AMD_1990", "2-103", ten=15),
    ("AMPAL18P8", "A"): _spec(25, None, None, None, "AMD_1990", "2-103", ten=25),
    ("AMPAL18P8", "AL"): _spec(25, None, None, None, "AMD_1990", "2-103", ten=25),
    ("AMPAL18P8", "L"): _spec(35, None, None, None, "AMD_1990", "2-103", ten=35),
    ("AMPAL18P8", "Q"): _spec(35, None, None, None, "AMD_1988", "5-208", ten=35),
    ("AMPAL18P8", "B E"): _spec(20, None, None, None, "AMD_1988", "5-208", ten=20),
    ("AMPAL18P8", "A E"): _spec(30, None, None, None, "AMD_1988", "5-208", ten=30),
    ("AMPAL18P8", "AL E"): _spec(30, None, None, None, "AMD_1988", "5-208", ten=30),
    ("AMPAL18P8", "L E"): _spec(40, None, None, None, "AMD_1988", "5-208", ten=40),
    ("AMPAL18P8", "Q E"): _spec(40, None, None, None, "AMD_1988", "5-208", ten=40),

    # --- AMD/MMI PAL20RA10. The standard part needs 30 ns active low and 35 ns active high. ---
    ("PAL20RA10", "-20"): _spec(20, 20, 13, 30, "AMD_1990", "2-161", ten=20, tar=25),
    ("PAL20RA10", "STD"): _spec(35, 30, 20, 20, "AMD_1990", "2-161", ten=30, tar=40),

    # --- ICT PEEL18CV8 and PEEL22CV10A. tCO2 is a table row. The clock width limits two of the grades. ---
    ("PEEL18CV8", "-5"): _spec(5, 4, 3.5, 166.7, "ICT_1994", "3-12", tcf=2.5, tco2=7.5, ten=5, tar=5),
    ("PEEL18CV8", "-7"): _spec(7.5, 7, 5, 117.6, "ICT_1994", "3-9", tcf=3.5, tco2=10, ten=7.5, tar=7.5),
    ("PEEL18CV8", "-10"): _spec(10, 7, 5, 100, "ICT_1994", "3-9", tcf=4, tco2=12, ten=10, tar=10),
    ("PEEL18CV8", "-15"): _spec(15, 12, 12, 50, "ICT_1994", "3-9", tcf=8, tco2=25, ten=15, tar=15),
    ("PEEL18CV8", "-25"): _spec(25, 15, 20, 28.5, "ICT_1994", "3-9", tcf=15, tco2=35, ten=25, tar=25),
    ("PEEL22CV10A", "-7"): _spec(7.5, 5.5, 3, 142, "ICT_1994", "3-35", tcf=3.5, tco2=10, ten=7.5, tar=7.5),
    ("PEEL22CV10A", "-10"): _spec(10, 6, 5, 111, "ICT_1994", "3-35", tcf=4, tco2=12, ten=10, tar=10),
    ("PEEL22CV10A", "-15"): _spec(15, 8, 8, 76.9, "ICT_1994", "3-35", tcf=5, tco2=17, ten=15, tar=15),
    ("PEEL22CV10A", "L-15"): _spec(15, 10, 10, 62.5, "ICT_1994", "3-35", tcf=6, tco2=19, ten=15, tar=18),
    ("PEEL22CV10A", "-25"): _spec(25, 15, 15, 38.4, "ICT_1994", "3-35", tcf=9, tco2=35, ten=25, tar=25),

    # --- Signetics FPLAs. The 1981 book gives 55 ns (p. 65) and 60 ns (p. 63) for the S82S153. ---
    ("PLS153", "COM"): _spec(40, None, None, None, "SIG_1981", "65", ten=35),
    ("PLS153", "MIL"): _spec(60, None, None, None, "SIG_1981", "63", ten=45),
    ("PLS153", "PLS"): _spec(40, None, None, None, "SIG_1987", "4-12", ten=35),
    ("PLS153", "PLS A"): _spec(30, None, None, None, "SIG_1987", "4-18", ten=30),
    ("PLS100", "COM"): _spec(50, None, None, None, "SIG_1981", "5", ten=30),
    ("PLS100", "MIL"): _spec(80, None, None, None, "SIG_1981", "5", ten=50),
    ("PLS100", "PLS"): _spec(50, None, None, None, "SIG_1987", "6-6", ten=30),
}


def lookup_part(part):
    """Map an exact order code to (grade_label, spec_dict) or (grade_label, None) if unsourced."""
    p = part.upper()
    # Skip MIL-STD-883 /883 ceramic grades unless explicitly sourced.
    if "/883" in p:
        m = re.search(r"-(\d+)", p)
        return (f"-{m[1]}/883" if m else "/883"), None

    # ATF15xx CPLDs
    if m := re.match(r"^(ATF150[248]AS(?:VL|V|L)?)(-\d+)", p):
        fam, grade = m[1], m[2]
        return grade, SPECS.get((fam, grade))

    # Microchip / Atmel GAL-compatible
    if p.startswith("ATF"):
        m = re.match(r"^(ATF(?:16V8|20V8|22V10|22LV10)[A-Z]*)(-\d+)", p)
        if not m:
            return "", None
        dev, grade = m[1], m[2]
        fam_map = {
            "ATF16V8B": "ATF16V8B", "ATF16V8BQ": "ATF16V8B", "ATF16V8BQL": "ATF16V8B",
            "ATF16V8C": "ATF16V8C", "ATF16V8CZ": "ATF16V8CZ",
            "ATF20V8B": "ATF20V8B", "ATF20V8BQ": "ATF20V8B", "ATF20V8BQL": "ATF20V8B",
            "ATF22V10B": "ATF22V10B", "ATF22V10BQ": "ATF22V10B", "ATF22V10BQL": "ATF22V10B",
            "ATF22V10C": "ATF22V10C", "ATF22V10CQ": "ATF22V10C",
            "ATF22V10CZ": "ATF22V10CZ", "ATF22V10CQZ": "ATF22V10CZ",
            "ATF22LV10C": "ATF22LV10C",
            "ATF22LV10CZ": "ATF22LV10CZ", "ATF22LV10CQZ": "ATF22LV10CZ",
        }
        fam = fam_map.get(dev)
        if (fam, grade) == ("ATF22V10C", "-7") and p[m.end():].startswith("P"):
            return grade, SPECS[("ATF22V10C", "-7 DIP")]
        return grade, SPECS.get((fam, grade)) if fam else None

    # Lattice GAL / ispGAL
    if p.startswith(("GAL", "ISPGAL")):
        m = re.match(r"^((?:ISP)?GAL[0-9A-Z]+)(-\d+)", p)
        if not m:
            return "", None
        dev, grade = m[1], m[2]
        fam_map = {
            "GAL16V8C": "GAL16V8", "GAL16V8D": "GAL16V8",
            "GAL16LV8C": "GAL16LV8", "GAL16LV8D": "GAL16LV8",
            "GAL16V8Z": "GAL16V8Z", "GAL16V8ZD": "GAL16V8ZD",
            "GAL16VP8B": "GAL16VP8",
            "GAL18V10B": "GAL18V10",
            "GAL20V8C": "GAL20V8C", "GAL20V8B": "GAL20V8B",
            "GAL20LV8D": "GAL20LV8",
            "GAL20V8Z": "GAL20V8Z", "GAL20V8ZD": "GAL20V8ZD",
            "GAL20VP8B": "GAL20VP8",
            "GAL20RA10B": "GAL20RA10",
            "GAL20XV10B": "GAL20XV10",
            "GAL22V10D": "GAL22V10",
            "GAL22LV10C": "GAL22LV10", "GAL22LV10D": "GAL22LV10",
            "GAL22LV10Z": "GAL22LV10Z", "GAL22LV10ZD": "GAL22LV10ZD",
            "ISPGAL22V10C": "ISPGAL22V10", "ISPGAL22LV10": "ISPGAL22LV10",
            "GAL26CV12C": "GAL26CV12C", "GAL26CV12B": "GAL26CV12B",
            "GAL26CLV12D": "GAL26CLV12",
        }
        fam = fam_map.get(dev)
        return grade, SPECS.get((fam, grade)) if fam else None

    # AMD PALCE
    if p.startswith("PALCE"):
        m = re.match(r"^(PALCE(?:16V8|20V8|22V10)[HQZ])(-\d+)", p)
        if not m:
            return "", None
        dev, grade = m[1], m[2]
        fam_map = {
            "PALCE16V8H": "PALCE16V8HQ", "PALCE16V8Q": "PALCE16V8HQ", "PALCE16V8Z": "PALCE16V8Z",
            "PALCE20V8H": "PALCE20V8HQ", "PALCE20V8Q": "PALCE20V8HQ",
        }
        fam = fam_map.get(dev)
        return grade, SPECS.get((fam, grade)) if fam else None

    # TI TIBPAL16 / TIBPAL20
    if m := re.match(r"^TIBPAL(16|20)[LR]\d+(-\d+M)", p):
        fam = f"TIBPAL{m[1]}"
        return m[2], SPECS.get((fam, m[2]))

    # Bipolar PAL16 / PAL20 (AMD, Cypress and TI). The small PALs below share the prefix.
    if m := re.match(r"^(PAL16|PAL20)(?:L8|R[468])(.*)$", p):
        series, rest = m[1], m[2]
        if series == "PAL16" and rest.startswith("A-2M"):
            return "A-2M", SPECS[("PAL16AM", "A-2M")]
        if series == "PAL16" and rest.startswith("AM"):
            return "AM", SPECS[("PAL16AM", "AM")]
        for grade in ("-10/2", "D/2", "B-4", "B-2"):
            if rest.startswith(grade):
                return grade, SPECS.get((series, grade))
        if g := re.match(r"^([AB])[A-Z]", rest):
            return g[1], SPECS.get((series, g[1]))
        if g := re.match(r"^(-\d+)([DL]MB)?", rest):
            grade = g[1] + ("M" if g[2] else "")
            return grade, SPECS.get((series, grade))
        return "", None

    # ICT PEEL18CV8 / PEEL22CV10A. The industrial tables have the same limits.
    if m := re.match(r"^PEEL18CV8[PJS]I?(-\d+)$", p):
        return m[1], SPECS.get(("PEEL18CV8", m[1]))
    if m := re.match(r"^PEEL22CV10A[PJS](L)?I?(-\d+)$", p):
        g = f"L{m[2]}" if m[1] else m[2]
        return g, SPECS.get(("PEEL22CV10A", g))

    # AMD AmPAL18P8, commercial (C) and extended (E) temperature range
    if m := re.match(r"^AMPAL18P8(AL|[ABLQ])[PDJL]([CE])$", p):
        g = m[1] + (" E" if m[2] == "E" else "")
        return g, SPECS[("AMPAL18P8", g)]

    # AMD/MMI PAL20RA10
    if m := re.match(r"^PAL20RA10(-20)?(?:CNS|CJS|CFN|CNL)$", p):
        g = m[1] or "STD"
        return g, SPECS[("PAL20RA10", g)]

    # 24-pin PAL20L10 and PAL20X4/8/10: MMI and AMD order the temperature first, National last.
    if m := re.match(r"^PAL20(L10|X4|X8|X10)(A?)(?:CNS|CJS|CNL|[NJV]C)$", p):
        g = m[2] or "STD"
        return g, SPECS[("PAL20L10" if m[1] == "L10" else "PAL20X", g)]

    # 20-pin small combinational PALs
    if m := re.match(r"^PAL(10[HL]8|12[HL]6|14[HL]4|16[HL]2|16C1)(?:(C(?:N|J|NL|SG))|(A2|A)?[NJV]C)$", p):
        g = "STD MMI" if m[2] else m[3] or "STD"
        return g.split()[0], SPECS[("PAL16C1" if m[1] == "16C1" else "SMALLPAL20", g)]

    # 24-pin small combinational PALs
    if m := re.match(r"^PAL(?:12L10|14L8|16L6|18L4|20L2)(?:C[NJ]S|(A?)[NJV]C)$", p):
        g = m[1] or "STD"
        return g, SPECS[("SMALLPAL24", g)]

    # Signetics FPLAs (82S153/PLS153, 82S100/PLS100, 82S101/PLS101)
    for pattern, fam, g in (
        (r"^N82S153[NF]$", "PLS153", "COM"), (r"^S82S153F$", "PLS153", "MIL"),
        (r"^PLS153N$", "PLS153", "PLS"), (r"^PLS153A[NA]$", "PLS153", "PLS A"),
        (r"^N82S10[01][NFI]$", "PLS100", "COM"), (r"^S82S10[01][FI]$", "PLS100", "MIL"),
        (r"^PLS10[01][NA]$", "PLS100", "PLS"),
    ):
        if re.match(pattern, p):
            return {"PLS": "COM", "PLS A": "A"}.get(g, g), SPECS[(fam, g)]

    return "", None


def _floor_mhz(period):
    """Round down to 0.1 MHz, so the printed clock never exceeds the computed one."""
    return math.floor(10000.0 / period + 1e-6) / 10


def estimate_timing(part, fanin_by_node, registers, top_outputs, *,
                    extra_delay_by_node=None, spec_override=None,
                    enable_fanin=None, reset_fanin=None, preset_fanin=None, clock_fanin=None,
                    pad_feedback=(), slow_slew=False):
    """Bound the pin-to-pin delays, setup time and clock rate of a fitted design.

    Parameters:
      part: exact order code string
      fanin_by_node: dict {node_id -> iterable of source node_ids (pins or helpers)} of the data terms
      registers: set of registered node_ids (includes buried registers)
      top_outputs: set of top-level output pin node_ids
      extra_delay_by_node: optional dict {node_id -> extra_ns} for local cascade/foldback delay
      spec_override: optional (grade, spec_dict) tuple
      enable_fanin: {output -> sources} of product-term output enables
      reset_fanin: {register -> sources} of asynchronous reset and preset terms
      preset_fanin: {register -> sources} of synchronous preset terms
      clock_fanin: {register -> sources} of product-term clocks. Other registers use a global clock pin.
      pad_feedback: nodes that the array reads back from their package pin, which can also be an input
      slow_slew: the outputs use the slow slew setting

    Dedicated clock, output enable and chip enable pins of a device are not part of the result.

    Returns:
      (estimated_mhz_or_None, timing_dict)
      `estimated_mhz` is returned ONLY for clocked designs with register-to-register paths.
    """
    grade, spec = spec_override if spec_override is not None else lookup_part(part)
    if spec is None:
        return None, {
            "available": False,
            "grade": grade or None,
            "reason": "speed grade not sourced in verified primary datasheets",
        }

    registers = set(registers)
    top_outputs = set(top_outputs)
    extra = extra_delay_by_node or {}
    enables, resets, presets, clocks = ({n: set(v) for n, v in (d or {}).items() if v}
                                        for d in (enable_fanin, reset_fanin, preset_fanin, clock_fanin))
    pads = set(pad_feedback)
    slow = spec["slow_ns"] if slow_slew else 0.0
    ten = spec["ten_slow_ns" if slow_slew else "ten_ns"]
    tpd, tsu, tcf, tco, fmax = (spec[k] for k in ("tpd_ns", "tsu_ns", "tcf_ns", "tco_ns", "fmax_mhz"))
    tpd_fb, tar, tsa = spec["tpd_fb_ns"], spec["tar_ns"], spec["tsa_ns"]
    notes = []

    class Loop(Exception):
        pass

    def longest(launch, pin_start):
        """Return f(node): the latest (ns, passes) at which the array sees a node, or None.

        `launch` gives the start time of a register, `pin_start` that of an input pin.
        """
        memo, busy = {}, set()

        def arrival(node):
            if node in memo:
                return memo[node]
            if node in busy:
                if node not in registers:
                    raise Loop
                start = launch(node)  # its own pad enable
                return None if start is None else (start, 0)
            busy.add(node)
            found = []
            if node in registers:
                start = launch(node)
                if start is not None:
                    found.append((start, 0))
            elif node not in fanin_by_node:
                if pin_start is not None:
                    found.append((pin_start, 0))
            else:
                step = extra.get(node, 0.0) + (max(tpd_fb, tpd + slow) if node in pads else tpd_fb)
                found += [(t + step, n + 1) for t, n in reach(fanin_by_node[node])]
            if node in pads:
                if pin_start is not None:
                    found.append((pin_start, 0))
                # Without an enable time every delay that uses it is withheld below.
                found += [(t + (ten or 0.0), n + 1) for t, n in reach(enables.get(node, ()))]
            busy.discard(node)
            memo[node] = (max(t for t, _ in found), max(n for _, n in found)) if found else None
            return memo[node]

        def reach(sources):
            return [a for a in map(arrival, sources) if a is not None]
        return reach

    def worst(paths):
        paths = list(paths)
        return (max(t for t, _ in paths), max(n for _, n in paths)) if paths else (None, 0)

    def data_paths(reach, nodes, delay):
        """Arrivals at the data terms of `nodes`, plus one last pass of `delay`."""
        return [(t + delay + extra.get(n, 0.0), k + 1) for n in nodes for t, k in reach(fanin_by_node.get(n, ()))]

    def control_paths(reach, controls, nodes, delay):
        return [(t + delay, k + 1) for n in nodes for t, k in reach(controls.get(n, ()))]

    comb_outputs = top_outputs - registers
    reg_outputs = top_outputs & registers
    try:
        # Input pins to outputs and registers.
        from_pin = longest(lambda r: None, 0.0)
        comb = data_paths(from_pin, comb_outputs, tpd + slow)
        enable = control_paths(from_pin, enables, top_outputs, ten or 0.0)
        setup = [] if tsu is None else (data_paths(from_pin, registers, tsu)
                                        + control_paths(from_pin, presets, registers, spec["tsp_ns"]))

        # Asynchronous reset pins to outputs, also through later logic.
        reset_at = {r: worst(control_paths(from_pin, resets, [r], tar or 0.0))[0] for r in resets}
        from_reset = longest(reset_at.get, None)
        reset = [(reset_at[r] + slow, 1) for r in reg_outputs if reset_at.get(r) is not None]
        reset += data_paths(from_reset, comb_outputs, tpd + slow)
        reset += control_paths(from_reset, enables, top_outputs, ten or 0.0)

        # Clock pin to outputs.
        clock_at = {}
        same_clock = len({frozenset(clocks.get(r, ())) for r in registers}) <= 1
        for r in registers if tco is not None else ():
            if r in clocks:
                late = max((t for t, _ in from_pin(clocks[r])), default=0.0)
                clock_at[r] = late + spec["tacop_ns"]
            else:
                clock_at[r] = tco
        global_fb = 0.0 if tco is None else max(tcf, spec["tco2_ns"] - tpd)
        from_clock = longest(lambda r: max(global_fb, clock_at[r] + slow if r in clocks or r in pads else 0.0),
                             None)
        clock_out, reg_comb, reg_reg = [], [], []
        self_timed = False
        if tco is not None:
            reg_comb = data_paths(from_clock, comb_outputs, tpd + slow)
            clock_out = [(clock_at[r] + slow, 0) for r in reg_outputs] + reg_comb
            clock_out += control_paths(from_clock, enables, top_outputs, ten or 0.0)
            # Registers that clock or reset other registers have no data sheet limit here.
            self_timed = bool(from_clock(n for d in (clocks, resets) for v in d.values() for n in v))

            # Register to register: the fMAX row covers one pass between registers on the same clock.
            from_reg = longest(lambda r: max(tcf, clock_at[r] if r in clocks and not same_clock else 0.0,
                                             tco + slow if r in pads else 0.0), None)
            for paths, need in ((data_paths(from_reg, registers, 0.0), tsu),
                                (control_paths(from_reg, presets, registers, 0.0), spec["tsp_ns"])):
                reg_reg += [(max(1000.0 / fmax, tcf + need) + t - tcf, k) for t, k in paths]
    except Loop:
        return None, {"available": False, "grade": grade, "reason": "the combinational logic contains a loop"}

    comb_ns, comb_passes = worst(comb)
    setup_ns, setup_passes = worst(setup)
    clock_ns, _ = worst(clock_out)
    enable_ns, _ = worst(enable)
    reset_ns, _ = worst(reset)
    period, reg_passes = worst(reg_reg)
    in_out = [t for t in (comb_ns, enable_ns) if t is not None]
    in_out_ns = max(in_out) if in_out else None

    if enables and ten is None:
        enable_ns = in_out_ns = clock_ns = reset_ns = None
        notes.append("the data sheet gives no output enable time")
    if resets and tar is None:
        reset_ns = None
        notes.append("the data sheet gives no asynchronous reset time")
    if self_timed:
        clock_ns = reset_ns = period = None
        notes.append("a register clocks or resets another register, which is not estimated")
    if tsa:
        # A device in standby wakes up when an input changes.
        in_out_ns, enable_ns, reset_ns, setup_ns = (
            None if v is None else v + tsa for v in (in_out_ns, enable_ns, reset_ns, setup_ns))
        if clock_ns is not None and (reg_comb or clock_ns > tco + slow):
            clock_ns += tsa
        notes.append(f"input delays and setup include {tsa:g} ns to leave automatic standby")
    if slow:
        notes.append(f"output delays include {slow:g} ns for the slow slew setting")
    estimated_mhz = None if period is None else _floor_mhz(period)

    def show(value):
        return None if value is None else round(value, 2)

    ds_out = {"tpd_ns": tpd}
    for key in ("tco_ns", "tsu_ns"):
        if spec[key] is not None:
            ds_out[key] = spec[key]
    if tcf is not None and tcf != tco:
        ds_out["tcf_ns"] = tcf
    if fmax is not None:
        ds_out["fmax_mhz"] = fmax
    for key in ("tsexp_ns", "tpexp_ns"):
        if spec[key]:
            ds_out[key] = spec[key]

    timing = {
        "available": True,
        "grade": grade,
        "datasheet": ds_out,
        "passes": {
            "comb": comb_passes,
            "in_to_reg": setup_passes,
            "reg_to_reg": reg_passes,
            "reg_to_out_comb": worst(reg_comb)[1],
        },
        "input_to_output_ns": show(in_out_ns),
        "output_enable_ns": show(enable_ns),
        "reset_to_output_ns": show(reset_ns),
        "clock_to_output_ns": show(clock_ns),
        "setup_ns": show(setup_ns),
        "max_clock_mhz": estimated_mhz,
        "source": spec["source"],
    }
    if notes:
        timing["notes"] = notes
    return estimated_mhz, timing
