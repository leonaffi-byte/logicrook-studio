#!/usr/bin/env python3
"""Experimental vendor-free Spartan-3E and Spartan-6 bitstream builder.

Drives a pinned `silinx-fpga` installation (Apache-2.0) via Node.js with zero
vendor tools (no Xilinx ISE required). Uses Yosys (WASM),
nextpnr-himbaechel-spartan3e / nextpnr-himbaechel-spartan6 (WASM), Silinx
static timing analysis (with speed-grade models on Spartan-6: -2 and -3),
deterministic multi-seed timing-driven placement & routing, and Silinx
bitstream generation with independent header, IDCODE, startup clock (COR/COR1),
and CRC readback verification.

Required CLI interface:
  python scripts/open_experimental_spartan.py \\
    --toolchain PATH --device XC3S250E-CP132-4 \\
    --source a.v [--source b.v] --top top --ucf pins.ucf --out NEW_DIR

Exports `<out>/design.bit` ONLY when all synthesis, UCF pin/period, PnR,
routing, placed-pin, timing, header, IDCODE, COR/COR1 startup clock, and CRC
checks pass.

Exit codes:
  0  design.bit exported and verified
  1  refused or build failed (no design.bit exported)
  3  timing constraints not met (no design.bit exported unless --allow-timing-fail)
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_tristate

ROOT = Path(__file__).resolve().parent.parent
PARTS_TSV = ROOT / "lib" / "open_spartan.tsv"

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
PART_RE = re.compile(r"^(X[CA](?:3S\d+E|6SLX\d+))-([A-Z0-9]+)-([0-9]+[A-Z]*)$")
XILINX_SYNC_WORD = bytes([0xAA, 0x99, 0x55, 0x66])

EXPECTED_IDCODES: dict[str, int] = {
    "xc3s100e": 0x01C10093,
    "xc3s250e": 0x01C1A093,
    "xc3s500e": 0x01C22093,
    "xc3s1200e": 0x01C2E093,
    "xc6slx4": 0x04000093,
    "xc6slx9": 0x04001093,
    "xc6slx16": 0x04002093,
    "xc6slx45": 0x04008093,
}

STARTUP_CLK_CANONICAL: dict[str, str] = {
    "cclk": "Cclk",
    "jtagclk": "JtagClk",
    "userclk": "UserClk",
}

RUNNER_MJS = r"""
import { execFile } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import { pathToFileURL } from 'node:url';
import { Worker } from 'node:worker_threads';
import zlib from 'node:zlib';

const tNodeStart = performance.now();
const cfg = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const pkgRoot = path.join(cfg.toolchain, 'node_modules', 'silinx-fpga');
const imp = rel => import(pathToFileURL(path.join(pkgRoot, rel)).href);

const [
  api,
  s3eBit,
  s6Bit,
  ucfMod,
  constraintsMod,
  xdlMod,
  netlistMod,
  nextpnrIoMod,
  openFlowCore,
  flowReports,
  s6Pack,
  s6Phys,
  s6SitesMod,
  s6FixedSitesMod,
  s6XdlMod,
  s6RouteChk,
  s6Timing,
  s6Nextpnr,
  s6NextpnrPack,
  s6Bitgen,
  s6RegionsMod,
  s6RouteNetsMod,
  deviceMod,
] = await Promise.all([
  imp('src/node.js'),
  imp('src/fpga/bitstream.js'),
  imp('src/fpga/s6/bitstream.js'),
  imp('src/ucf.js'),
  imp('src/constraints.js'),
  imp('src/xdl.js'),
  imp('src/fpga/netlist.js'),
  imp('src/nextpnr-io.js'),
  imp('src/open-flow-core.js'),
  imp('src/open-flow-reports.js'),
  imp('src/fpga/s6/pack.js'),
  imp('src/fpga/s6/phys.js'),
  imp('src/fpga/s6/sites.js'),
  imp('src/fpga/s6/fixed-sites.js'),
  imp('src/fpga/s6/xdl.js'),
  imp('src/fpga/s6/route-check.js'),
  imp('src/fpga/s6/timing.js'),
  imp('src/fpga/s6/nextpnr.js'),
  imp('src/fpga/s6/nextpnr-pack.js'),
  imp('src/fpga/s6/bitgen.js'),
  imp('src/fpga/s6/bitgen-regions.js'),
  imp('src/fpga/s6/route-nets.js'),
  imp('src/fpga/device.js'),
]);
const tAfterImport = performance.now();

const {
  runFlow, findDeviceGraph, loadDeviceCache, loadDb, loadBitDbS6,
  yosysNode, nextpnrNode, nextpnrS6Node, checkUcf, parseUcf,
} = api;
const { loadDevice, PIP_ROUTETHRU } = deviceMod;
const { readBit, S3E_DEVICES } = s3eBit;
const { readBit6, writeBit6, emptyFdri, FRAME_WORDS, S6_DEVICES } = s6Bit;
const { portAssignments } = ucfMod;
const { UCF, readConstraints } = constraintsMod;
const { parseXdl, writeXdl } = xdlMod;
const { readYosysJson } = netlistMod;
const { loadChipdb } = nextpnrIoMod;
const { StepError } = openFlowCore;
const { mountFlowReports } = flowReports;
const { packS6 } = s6Pack;
const { physS6 } = s6Phys;
const { s6Sites } = s6SitesMod;
const { fixedSitesS6 } = s6FixedSitesMod;
const { placedXdlS6 } = s6XdlMod;
const { checkRoutingS6 } = s6RouteChk;
const { analyzeTimingS6 } = s6Timing;
const { placementOf, routedDesignS6, siteNetlist } = s6Nextpnr;
const { packInput, samePacking, sortedNetlistText } = s6NextpnrPack;
const { bitstreamS6, predictDesign, bramRewrites, knownPipS6 } = s6Bitgen;
const { tileRegion } = s6RegionsMod;
const { routingResources, routeThruSite, FREE_ROUTETHRU } = s6RouteNetsMod;

const silinxPart = `${cfg.device}${cfg.pkg}-${cfg.speed}`;
const graphPath = findDeviceGraph(silinxPart);
if (!graphPath) {
  console.error(`ERROR: No shipped device graph for ${silinxPart}`);
  process.exit(1);
}

const sources = cfg.sources.map(s => ({
  path: s.virtualName,
  lang: 'verilog',
  text: fs.readFileSync(s.absPath, 'utf8'),
}));
const originalUcf = fs.readFileSync(cfg.ucf, 'utf8');
// Preserve all non-LOC constraints. Parse both versions below to check every
// translated bit against the physical bond, including wildcard assignments.
const ucf = cfg.pinMap ? originalUcf.replace(
  /#[^\n]*|\bLOC\s*=\s*(?:"([A-Z]+\d+)"|([A-Z]+\d+)\b)/gi,
  (raw, quoted, bare) => {
    if (raw.startsWith('#')) return raw;
    const pin = (quoted || bare).toUpperCase();
    return Object.hasOwn(cfg.pinMap, pin) ? 'LOC = "' + cfg.pinMap[pin].router_pin + '"' : raw;
  }
) : originalUcf;
if (cfg.pinMap) fs.writeFileSync(path.join(cfg.workDir, 'router.ucf'), ucf);

let deviceCache = null;
let bitDbCache = null;
let unpackedDevicePath = null;
const timingsMs = {
  node_import: +(tAfterImport - tNodeStart).toFixed(1),
  device_load: 0,
  bitdb_load: 0,
  chipdb_load: 0,
  synth: 0,
  pnr_total: 0,
};
const logLines = [];
const logGlobal = line => {
  const s = String(line);
  logLines.push(s);
  process.stdout.write(s + '\n');
};

function cacheUnpackedGz(gzPath, cacheSubdir, outName) {
  if (!cfg.cacheDir || !gzPath || !fs.existsSync(gzPath)) return null;
  try {
    const st = fs.statSync(gzPath);
    const key = `${outName}.${st.size}.${Math.trunc(st.mtimeMs)}.bin`;
    const dir = path.join(cfg.cacheDir, cacheSubdir);
    const dst = path.join(dir, key);
    if (fs.existsSync(dst)) return dst;
    fs.mkdirSync(dir, { recursive: true });
    const raw = zlib.gunzipSync(fs.readFileSync(gzPath));
    const tmp = `${dst}.${process.pid}.tmp`;
    fs.writeFileSync(tmp, raw);
    try { fs.renameSync(tmp, dst); } catch { fs.rmSync(tmp, { force: true }); }
    return fs.existsSync(dst) ? dst : null;
  } catch {
    return null;
  }
}

const getDevice = () => {
  if (!deviceCache) {
    const t0 = performance.now();
    unpackedDevicePath = cacheUnpackedGz(graphPath, 'devices', path.basename(graphPath, '.gz'));
    if (unpackedDevicePath) {
      deviceCache = loadDevice(JSON.parse(fs.readFileSync(unpackedDevicePath, 'utf8')));
    } else {
      deviceCache = loadDeviceCache(graphPath);
    }
    timingsMs.device_load = +(performance.now() - t0).toFixed(1);
  }
  return deviceCache;
};
function shiftS6Coord(s, delta) {
  const [f, b] = s.split(',').map(Number);
  const n = f * 1040 + b + delta;
  return `${Math.floor(n / 1040)},${n % 1040}`;
}

function patchUnbondedBitDb(db) {
  const u = cfg.unbondedPads;
  if (!u || !Object.keys(u).length) return db;
  if (cfg.family === 'spartan6') {
    const pads = { ...(db.iob?.pads || {}) };
    const refEntry = Object.values(pads)[0];
    if (!refEntry) return db;
    const refB0 = Math.min(...refEntry.base.map(x => {
      const [f, b] = x.split(',').map(Number);
      return f * 1040 + b;
    }));
    for (const [site, [tile, _bank, targetB0]] of Object.entries(u)) {
      if (pads[site]) continue;
      const delta = targetB0 - refB0;
      const variants = {};
      for (const [vk, vv] of Object.entries(refEntry.variants || {})) {
        variants[vk] = {
          set: (vv.set || []).map(x => shiftS6Coord(x, delta)),
          clear: (vv.clear || []).map(x => shiftS6Coord(x, delta)),
        };
      }
      pads[site] = {
        tile,
        base: refEntry.base.map(x => shiftS6Coord(x, delta)),
        input: refEntry.input.map(x => shiftS6Coord(x, delta)),
        variants,
      };
    }
    return { ...db, iob: { ...db.iob, pads } };
  }
  const pads = { ...(db.pads || {}) };
  const padFeats = { ...(db.padFeats || {}) };
  for (const [site, info] of Object.entries(u)) {
    if (!pads[site]) pads[site] = [info.tile, info.idx];
    if (!padFeats[site]) padFeats[site] = info.feats;
  }
  return { ...db, pads, padFeats };
}

const getBitDb = () => {
  if (!bitDbCache) {
    const t0 = performance.now();
    const rawDb = cfg.family === 'spartan6'
      ? loadBitDbS6(silinxPart)
      : loadDb(`${cfg.device}${cfg.pkg}`, { graph: getDevice() });
    bitDbCache = patchUnbondedBitDb(rawDb);
    timingsMs.bitdb_load = +(performance.now() - t0).toFixed(1);
  }
  return bitDbCache;
};

function makeNativeYosys(exe, maxParallel) {
  const exeDir = path.dirname(exe);
  let active = 0;
  const queue = [];
  const next = () => {
    if (active >= maxParallel || !queue.length) return;
    active++;
    const job = queue.shift();
    runOne(job).finally(() => { active--; next(); });
  };
  async function runOne({ args, files, onLine, resolve, reject }) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lr-nat-yosys-'));
    try {
      for (const [rel, content] of Object.entries(files || {})) {
        const dst = path.join(dir, rel);
        fs.mkdirSync(path.dirname(dst), { recursive: true });
        if (typeof content === 'string') fs.writeFileSync(dst, content, 'utf8');
        else fs.writeFileSync(dst, Buffer.from(content));
      }
      // Yosys on Windows picks predictable temporary names. Builds that share TEMP can mix their logic.
      const env = { ...process.env, TEMP: dir, TMP: dir, PATH: `${exeDir}${path.delimiter}${process.env.PATH || ''}` };
      await new Promise((res, rej) => {
        execFile(exe, args, { cwd: dir, env, maxBuffer: 64 * 1024 * 1024, windowsHide: true }, (err, stdout, stderr) => {
          const all = (stdout || '') + (stderr ? '\n' + stderr : '');
          for (const ln of all.split(/\r?\n/)) {
            if (ln) onLine(ln.replace(/\x1b\[[0-9;]*[A-Za-z]/g, ''));
          }
          if (err) {
            rej(Object.assign(new Error(`Yosys failed (exit code ${err.code})`), { code: err.code }));
          } else {
            res();
          }
        });
      });
      const out = {};
      const walk = (d, pref = '') => {
        for (const ent of fs.readdirSync(d, { withFileTypes: true })) {
          const rel = pref ? `${pref}/${ent.name}` : ent.name;
          const full = path.join(d, ent.name);
          if (ent.isDirectory()) walk(full, rel);
          else out[rel] = fs.readFileSync(full, 'utf8');
        }
      };
      walk(dir);
      resolve(out);
    } catch (e) {
      reject(e);
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
  const fn = (args, files, onLine = () => {}) => new Promise((resolve, reject) => {
    queue.push({ args, files, onLine, resolve, reject });
    next();
  });
  fn.parallel = maxParallel;
  return fn;
}

const yosysParallel = Math.max(1, Math.min(4, cfg.yosysJobs || 4));
const yosysEngine = cfg.nativeYosys ? makeNativeYosys(cfg.nativeYosys, yosysParallel) : yosysNode;

function loadCachedChipdb(raw, family, part) {
  const pkgName = family === 'spartan6' ? 'nextpnr-himbaechel-spartan6' : 'nextpnr-himbaechel-spartan3e';
  const gzPath = path.join(cfg.toolchain, 'node_modules', '@silinx', pkgName, 'chipdb', `chipdb-${cfg.device}.bin.gz`);
  const t0 = performance.now();
  const cached = cacheUnpackedGz(gzPath, 'chipdb', `chipdb-${cfg.device}.bin`);
  if (cached) {
    const buf = fs.readFileSync(cached);
    timingsMs.chipdb_load = +(performance.now() - t0).toFixed(1);
    return new Uint8Array(buf.buffer, buf.byteOffset, buf.byteLength);
  }
  return raw.chipdb(part).then(u8 => {
    timingsMs.chipdb_load = +(performance.now() - t0).toFixed(1);
    return u8;
  });
}

function rewriteS3eUnbondedDesignJson(text, unbonded) {
  if (!unbonded || !Object.keys(unbonded).length || typeof text !== 'string') return text;
  const j = JSON.parse(text);
  let touched = false;
  for (const mod of Object.values(j.modules || {})) {
    for (const [cname, c] of Object.entries(mod.cells || {})) {
      const loc = c.attributes?.LOC ? String(c.attributes.LOC).toUpperCase() : null;
      if (!loc || !Object.hasOwn(unbonded, loc)) continue;
      const info = unbonded[loc];
      if (info.ibuf && !/^IBUFG?$/.test(c.type)) {
        throw new Error(`Pin '${loc}' (${cname}, ${c.type}) is an input-only IBUF site`);
      }
      delete c.attributes.LOC;
      c.attributes.BEL = info.bel;
      touched = true;
    }
  }
  return touched ? JSON.stringify(j) : text;
}

function wrapCachedNextpnr(raw, family) {
  const chipdbCache = new Map();
  return {
    chipdb: async part => {
      if (!chipdbCache.has(part)) chipdbCache.set(part, await loadCachedChipdb(raw, family, part));
      return chipdbCache.get(part);
    },
    run: (args, files, onLine) => {
      const aug = [...args];
      let f = files;
      if (family === 'spartan3e') {
        if (aug.includes('--freq') && !aug.includes('--router2-tmg-ripup')) {
          aug.push('--router2-tmg-ripup');
        }
        if (cfg.unbondedPads && f?.['design.json']) {
          f = { ...f, 'design.json': rewriteS3eUnbondedDesignJson(f['design.json'], cfg.unbondedPads) };
        }
      }
      return raw.run(aug, f, onLine);
    },
  };
}

const nextpnrEngine = cfg.family === 'spartan6'
  ? { spartan6: wrapCachedNextpnr(nextpnrS6Node(), 'spartan6') }
  : { spartan3e: wrapCachedNextpnr(nextpnrNode(), 'spartan3e') };

const synthFiles = new Map();
const synthIo = {
  log: logGlobal,
  sources: () => sources,
  ucf,
  ucfName: path.basename(cfg.ucf),
  device: getDevice,
  bitDb: getBitDb,
  yosys: yosysEngine,
  nextpnr: nextpnrEngine,
  write: (name, data) => {
    const buf = Buffer.isBuffer(data) || data instanceof Uint8Array
      ? Buffer.from(data)
      : Buffer.from(String(data), 'utf8');
    synthFiles.set(name, buf);
    const outPath = path.join(cfg.workDir, name);
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.writeFileSync(outPath, buf);
    return outPath;
  },
  read: name => {
    if (synthFiles.has(name)) return synthFiles.get(name).toString('utf8');
    const p = path.join(cfg.workDir, name);
    return fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : null;
  },
  save: () => {},
};

function failCheck(errors, ucfReport = null, extra = {}) {
  for (const e of errors) console.error(`UCF/CHECK ERROR: ${e}`);
  fs.writeFileSync(cfg.summaryPath, JSON.stringify({
    ok: false,
    checkErrors: errors,
    ucfReport,
    logLines,
    ...extra,
  }, null, 2));
  process.exit(1);
}

// Step 1: Run synthesis once with properly wired synthEffort & synthGoal.
const tSynth0 = performance.now();
const synthRes = await runFlow({
  top: cfg.top,
  part: silinxPart,
  device: cfg.device,
  pkg: cfg.pkg,
  family: cfg.family,
  synthEffort: cfg.effort,
  synthGoal: cfg.optGoal,
  startupClk: cfg.startupClk,
  seed: cfg.seed,
  steps: ['synth'],
}, synthIo);
timingsMs.synth = +(performance.now() - tSynth0).toFixed(1);

if (!synthRes?.ok) {
  failCheck(['Synthesis failed before UCF validation']);
}

const netlistRel = `open/${cfg.top}.json`;
if (!synthFiles.has(netlistRel)) {
  failCheck([`Synthesized netlist not found: ${netlistRel}`]);
}
const netlistText = synthFiles.get(netlistRel).toString('utf8');
const netlist = JSON.parse(netlistText);
const topMod = netlist.modules?.[cfg.top];
if (!topMod) {
  failCheck([`Top module '${cfg.top}' not found in synthesized netlist`]);
}

// Extract top-level ports and expand to UCF net bit names.
const ports = [];
const portBits = [];
const oneBitBuses = [];
const portDirByBit = {};
const portWireToName = new Map();
for (const [pname, pinfo] of Object.entries(topMod.ports || {})) {
  const width = (pinfo.bits || []).length;
  const offset = pinfo.offset ?? 0;
  const upto = Boolean(pinfo.upto);
  const dir = pinfo.direction === 'input' ? 'in' : pinfo.direction === 'output' ? 'out' : 'inout';
  if (width <= 1) {
    ports.push({ name: pname, dir, width: 1, msb: null, lsb: null });
    portBits.push(pname);
    portWireToName.set(pinfo.bits[0], pname);
    oneBitBuses.push(pname);
    portDirByBit[pname] = dir;
  } else {
    const msb = upto ? offset : offset + width - 1;
    const lsb = upto ? offset + width - 1 : offset;
    ports.push({ name: pname, dir, width, msb, lsb });
    const step = msb >= lsb ? 1 : -1;
    for (let i = lsb; ; i += step) {
      const bname = `${pname}<${i}>`;
      portWireToName.set(pinfo.bits[Math.abs(i - lsb)], bname);
      portBits.push(bname);
      portDirByBit[bname] = dir;
      if (i === msb) break;
    }
  }
}

const triPads = new Map();
for (const [name, cell] of Object.entries(topMod.cells || {})) {
  if (cell.type !== 'OBUFT' && cell.type !== 'IOBUF') continue;
  const wire = cell.connections[cell.type === 'IOBUF' ? 'IO' : 'O']?.[0];
  triPads.set(portWireToName.get(wire) || name, cell);
}

// Detect sequential / clocked cells in the synthesized netlist.
const SEQ_RE = /(?:\$s?dffe?|\$adffe?|\$dlatch|FDCE|FDPE|FDRE|FDSE|FDE|FDR|FDS|FDC|FDP|FD|LDCE|RAMB|DSP48|DCM|PLL)/i;
let seqCellCount = 0;
for (const mod of Object.values(netlist.modules || {})) {
  for (const cell of Object.values(mod.cells || {})) {
    if (SEQ_RE.test(String(cell.type || ''))) seqCellCount++;
  }
}

// Collect exact valid bonded physical pad names for this exact target device + package.
const bdb = getBitDb();
const padDict = cfg.family === 'spartan6' ? (bdb?.iob?.pads || {}) : (bdb?.pads || {});
const validPads = new Set(Object.keys(padDict).map(k => k.toUpperCase()));
if (validPads.size === 0) {
  failCheck([`Target bit database has no bonded I/O pads for ${silinxPart}`]);
}

// Step 2: Strict UCF pin and period quality checks.
const ucfErrors = [];
if (!ucf.trim()) {
  ucfErrors.push('UCF file is empty');
}

const diags = checkUcf(originalUcf, { top: cfg.top, ports, lang: 'verilog', package: cfg.targetPkg || cfg.pkg });
for (const d of diags) {
  if (d.severity === 'error') {
    ucfErrors.push(`UCF line ${d.line}:${d.col}: ${d.message}`);
  }
}

const parsed = parseUcf(ucf, { ports });
const { assignments, unmatched } = portAssignments(parsed, portBits, { oneBitBuses });
for (const pat of unmatched) {
  ucfErrors.push(`UCF wildcard '${pat}' matches no top-level port`);
}

for (const stmt of parsed.other || []) {
  if (/\b(?:PERIOD|TIMESPEC)\b/i.test(stmt)) {
    ucfErrors.push(`Malformed or unresolved timing constraint in UCF: ${stmt}`);
  }
}

const portBitByLower = new Map(portBits.map(b => [b.toLowerCase(), b]));
const assignedLocByPort = {};
const usedPins = new Map();

for (const [net, attrs] of Object.entries(assignments)) {
  const canonical = portBitByLower.get(net.toLowerCase());
  if (!canonical) {
    ucfErrors.push(`UCF references unknown top-level port '${net}'`);
    continue;
  }
  if (attrs?.loc) {
    const loc = String(attrs.loc).toUpperCase();
    if (!validPads.has(loc)) {
      ucfErrors.push(`Pin '${loc}' for port '${canonical}' is not a valid bonded I/O pad on ${cfg.exactPart}`);
    }
    if (usedPins.has(loc) && usedPins.get(loc) !== canonical) {
      ucfErrors.push(`Duplicate pin LOC '${loc}' assigned to both '${usedPins.get(loc)}' and '${canonical}'`);
    } else {
      usedPins.set(loc, canonical);
    }
    assignedLocByPort[canonical] = loc;
  }
}

const requestedPins = {};
if (cfg.pinMap) {
  if (Object.values(cfg.pinMap).some(pad => !validPads.has(pad.router_pin))) {
    failCheck(['Silinx pad coverage differs from the audited reference package']);
  }
  const source = portAssignments(parseUcf(originalUcf, { ports }), portBits, { oneBitBuses });
  for (const [net, attrs] of Object.entries(source.assignments)) {
    if (!attrs.loc) continue;
    const pin = String(attrs.loc).toUpperCase();
    const target = Object.hasOwn(cfg.pinMap, pin) ? cfg.pinMap[pin] : null;
    const port = portBitByLower.get(net.toLowerCase());
    if (!target || !port || target.router_pin !== assignedLocByPort[port]) {
      ucfErrors.push("No verified route for pin " + pin + " on " + cfg.exactPart);
      continue;
    }
    requestedPins[port] = { pin, ...target };
  }
  if (Object.keys(requestedPins).length !== portBits.length) {
    ucfErrors.push('Every requested pin must have a verified reference-package site');
  }
}

const missingPins = portBits.filter(b => !assignedLocByPort[b]);
if (missingPins.length > 0) {
  ucfErrors.push(`Missing UCF pin LOC assignment for top-level port(s): ${missingPins.join(', ')}`);
}

const validClocks = [];
for (const clk of parsed.clocks || []) {
  const net = String(clk.net || '');
  const canonical = portBitByLower.get(net.toLowerCase());
  if (!canonical) {
    ucfErrors.push(`PERIOD constraint references unknown top-level port '${net}'`);
    continue;
  }
  const per = Number(clk.period);
  if (!Number.isFinite(per) || per <= 0) {
    ucfErrors.push(`Invalid PERIOD value '${clk.period}' on clock '${canonical}'`);
    continue;
  }
  validClocks.push({ net: canonical, period_ns: per });
}
if (seqCellCount > 0 && validClocks.length === 0) {
  ucfErrors.push(`Design has ${seqCellCount} sequential cell(s) but UCF defines no valid PERIOD constraint`);
}

const ucfReport = {
  port_bits: portBits.length,
  assigned_pins: Object.keys(assignedLocByPort).length,
  valid_device_pads: cfg.pinMap ? Object.keys(cfg.pinMap).length : validPads.size,
  requestedPins,
  sequential_cells: seqCellCount,
  clocks: validClocks,
  diagnostics: diags,
};

if (ucfErrors.length > 0) {
  failCheck(ucfErrors, ucfReport);
}

// Helper: verify routed XDL pins, bitstream header/IDCODE/COR/CRC, and extract timing metrics.
const isLx4 = cfg.targetDevice === 'xc6slx4';
const expectedIdcode = isLx4
  ? 0x04000093
  : (cfg.family === 'spartan6'
    ? (S6_DEVICES[cfg.device]?.idcode ?? null)
    : (S3E_DEVICES[cfg.device]?.idcode ?? null));
const expectedBitDevice = cfg.targetDevice || cfg.device;

function decodeS3eStartupClk(cor) {
  if (cor == null) return null;
  const bits = (cor >>> 15) & 3;
  return bits === 0 ? 'Cclk' : bits === 1 ? 'UserClk' : bits === 2 ? 'JtagClk' : null;
}

function verifyCandidate({ seed, xdlText, bitBytes, timingObj, timingText, candLogs, pips, mapReport }) {
  const errors = [];

  // 1. Verify placed I/O pads in routed.xdl against UCF LOC assignments.
  if (!xdlText) {
    errors.push('routed.xdl was not generated');
  } else {
    const placedPads = new Map();
    const instRe = /inst\s+"([^"]+)"\s+"([^"]+)"\s*,\s*placed\s+\S+\s+(\S+)\s*,/g;
    let m;
    while ((m = instRe.exec(xdlText)) !== null) {
      const [, iname, itype, site] = m;
      if (/^(?:IOB|IBUF|IBUFG|OBUF|OBUFT|IOBUF)$/i.test(itype)) {
        placedPads.set(iname.toLowerCase(), site.toUpperCase());
      }
    }
    const matchedPlaced = new Set();
    for (const [portBit, expectedLoc] of Object.entries(assignedLocByPort)) {
      const k = portBit.toLowerCase();
      let actualLoc = placedPads.get(k);
      let matchedKey = actualLoc ? k : null;
      if (!actualLoc && oneBitBuses.includes(portBit)) {
        const alt = `${k}<0>`;
        if (placedPads.has(alt)) {
          actualLoc = placedPads.get(alt);
          matchedKey = alt;
        }
      }
      if (matchedKey) matchedPlaced.add(matchedKey);
      if (actualLoc && actualLoc !== expectedLoc) {
        errors.push(`Placed pin mismatch for '${portBit}': routed to ${actualLoc}, UCF requested ${expectedLoc}`);
      } else if (!actualLoc && (cfg.pinMap || portDirByBit[portBit] !== 'in')) {
        errors.push(`Required ${portDirByBit[portBit]} port '${portBit}' (LOC ${expectedLoc}) not found in routed.xdl`);
      }
    }
    for (const [placedName, placedSite] of placedPads.entries()) {
      if (!matchedPlaced.has(placedName)) {
        errors.push(`Unexpected IOB '${placedName}' placed on pad ${placedSite} without UCF assignment`);
      }
    }
  }

  // 2. Reject any unmapped / unknown bitstream features in logs.
  if (candLogs.some(ln => /\bnot in the bit database\b|\bunknown feature/i.test(ln))) {
    errors.push('bitgen reported unmapped/unknown features');
  }

  // 3. Readback and verify generated bitstream (IDCODE, COR/COR1 startup clock, CRC).
  let parsedBit = null;
  if (!bitBytes || bitBytes.length === 0) {
    errors.push('bitstream was not generated');
  } else {
    const raw = Buffer.isBuffer(bitBytes) ? bitBytes : Buffer.from(bitBytes);
    try {
      if (cfg.family === 'spartan6') {
        const rb = readBit6(raw);
        const idcode = rb.registers?.IDCODE
          ? (((rb.registers.IDCODE[0] << 16) | rb.registers.IDCODE[1]) >>> 0)
          : null;
        parsedBit = {
          bytes: raw.length,
          header: rb.header || {},
          crcEnabled: rb.crc,
          crcChecks: rb.crcChecks || [],
          idcode,
          cor: rb.cor1 ?? null,
          startupClk: rb.startupClk ?? null,
          device: idcode === 0x04000093 ? 'xc6slx4' : (rb.device?.device || null),
          fdriWords: rb.fdri?.length ?? 0,
          packets: rb.packets?.length ?? 0,
        };
        if (parsedBit.device !== expectedBitDevice || (expectedIdcode !== null && idcode !== expectedIdcode)) {
          errors.push(`Spartan-6 IDCODE mismatch: got ${idcode} (${parsedBit.device}), expected ${expectedIdcode} (${expectedBitDevice})`);
        }
        if (!parsedBit.crcEnabled) {
          errors.push('Spartan-6 bitstream has CRC disabled');
        }
        if (parsedBit.startupClk !== cfg.startupClk) {
          errors.push(`Spartan-6 startupClk mismatch: got ${parsedBit.startupClk}, expected ${cfg.startupClk}`);
        }
        if (parsedBit.crcChecks.length < 2) {
          errors.push(`Spartan-6 bitstream reported ${parsedBit.crcChecks.length} CRC checks (expected >= 2)`);
        }
        for (const chk of parsedBit.crcChecks) {
          if (chk.expected !== chk.computed) {
            errors.push(`Spartan-6 CRC mismatch: expected ${chk.expected}, computed ${chk.computed}`);
          }
        }
      } else {
        const rb = readBit(raw);
        const idPkt = (rb.packets || []).find(p => p.reg === 'IDCODE');
        const idcode = idPkt?.words?.[0] !== undefined ? (idPkt.words[0] >>> 0) : null;
        const cor = rb.cor ?? null;
        const crcEnabled = cor !== null ? ((cor & 0x20000000) === 0) : false;
        const startupClk = decodeS3eStartupClk(cor);
        parsedBit = {
          bytes: raw.length,
          header: rb.header || {},
          crcEnabled,
          crcChecks: rb.crcChecks || [],
          idcode,
          cor,
          startupClk,
          device: cfg.device,
          frames: rb.frames?.length ?? 0,
          packets: rb.packets?.length ?? 0,
        };
        if (expectedIdcode !== null && idcode !== expectedIdcode) {
          errors.push(`Spartan-3E IDCODE mismatch: got ${idcode}, expected ${expectedIdcode}`);
        }
        if (!crcEnabled) {
          errors.push('Spartan-3E bitstream has CRC disabled in COR');
        }
        if (startupClk !== cfg.startupClk) {
          errors.push(`Spartan-3E startupClk mismatch: got ${startupClk}, expected ${cfg.startupClk}`);
        }
        if (parsedBit.crcChecks.length < 1) {
          errors.push('Spartan-3E bitstream reported zero CRC checks');
        }
        for (const chk of parsedBit.crcChecks) {
          if (chk.expected !== chk.computed) {
            errors.push(`Spartan-3E CRC mismatch: expected ${chk.expected}, computed ${chk.computed}`);
          }
        }
      }
    } catch (e) {
      errors.push(`Bitstream readback failed: ${e?.message ?? e}`);
    }
  }

  // 4. Extract structured timing metrics.
  const constraints = timingObj?.constraints || [];
  const clocks = timingObj?.clocks || [];
  const timingErrors = timingObj?.timingErrors ?? 0;
  let timingMet = false;
  if (timingObj && typeof timingObj.met === 'boolean') {
    timingMet = timingObj.met && timingErrors === 0;
  } else if (seqCellCount === 0 && validClocks.length === 0) {
    timingMet = true;
  }
  if (/constraint PERIOD .+?: NOT met/i.test(timingText || '')) {
    timingMet = false;
  }
  const minPeriodNs = typeof timingObj?.minPeriodNs === 'number' && Number.isFinite(timingObj.minPeriodNs)
    ? timingObj.minPeriodNs
    : null;
  const maxFreqMHz = typeof timingObj?.maxFreqMHz === 'number' && Number.isFinite(timingObj.maxFreqMHz)
    ? timingObj.maxFreqMHz
    : (minPeriodNs && minPeriodNs > 0 ? +(1000 / minPeriodNs).toFixed(3) : null);

  let worstSlackNs = null;
  let worstSlackRatio = null;
  for (const c of constraints) {
    if (typeof c.slackNs === 'number' && Number.isFinite(c.slackNs)) {
      if (worstSlackNs === null || c.slackNs < worstSlackNs) worstSlackNs = c.slackNs;
    }
    if (typeof c.required === 'number' && c.required > 0 && typeof c.minPeriodNs === 'number' && c.minPeriodNs > 0) {
      const r = c.required / c.minPeriodNs;
      if (worstSlackRatio === null || r < worstSlackRatio) worstSlackRatio = r;
    }
  }

  const mapSummary = mapReport?.summary || {};
  const utilization = {
    slices: mapSummary.slices?.used ?? null,
    luts: mapSummary.luts?.used ?? null,
    ffs: mapSummary.ffs?.used ?? null,
    iobs: mapSummary.iobs?.used ?? null,
    pips: pips ?? null,
  };

  return {
    seed,
    checkedOk: errors.length === 0,
    errors,
    timingMet,
    timingErrors,
    minPeriodNs,
    maxFreqMHz,
    worstSlackNs,
    worstSlackRatio,
    timingObj: timingObj || null,
    timingText: timingText || '',
    xdlText: xdlText || '',
    bitBytes: bitBytes ? Buffer.from(bitBytes) : null,
    bit: parsedBit,
    pips: pips ?? 0,
    utilization,
    logs: candLogs,
  };
}

// Deterministic candidate comparator (strictly better => true).
function isBetterCandidate(a, b) {
  if (!b) return true;
  if (a.timingMet !== b.timingMet) return a.timingMet;
  if (validClocks.length > 1 && a.worstSlackRatio !== null && b.worstSlackRatio !== null) {
    if (Math.abs(a.worstSlackRatio - b.worstSlackRatio) > 1e-9) {
      return a.worstSlackRatio > b.worstSlackRatio;
    }
  }
  if (a.minPeriodNs !== null && b.minPeriodNs !== null) {
    if (Math.abs(a.minPeriodNs - b.minPeriodNs) > 1e-6) {
      return a.minPeriodNs < b.minPeriodNs;
    }
  }
  if (a.worstSlackNs !== null && b.worstSlackNs !== null) {
    if (Math.abs(a.worstSlackNs - b.worstSlackNs) > 1e-6) {
      return a.worstSlackNs > b.worstSlackNs;
    }
  }
  if (a.pips !== b.pips) return a.pips < b.pips;
  return a.seed < b.seed;
}

// Safe hardware-equivalent Yosys JSON netlist transforms (zero silicon guessing,
// all outputs remain verified by Silinx packer, checkRouting, STA, bitgen, and readback CRC).
const LUT_CELL_RE = /^(?:LUT[1-6]|INV|BUF)$/;
const CLOCK_INPUT_PIN_RE = /^(?:C|G|CLK|CLKA|CLKB|CLKAWRCLK|CLKBRDCLK|WCLK|CLKIN|CLK0|CLK1|C0|C1)$/;

function collectConstBitMap(mod) {
  const cMap = new Map();
  for (const cell of Object.values(mod.cells || {})) {
    if (cell.type === 'GND' || cell.type === 'VCC') {
      const val = cell.type === 'VCC' ? '1' : '0';
      for (const bits of Object.values(cell.connections || {})) {
        for (const b of bits) {
          if (typeof b === 'number') cMap.set(b, val);
        }
      }
    }
  }
  return cMap;
}

function constValOf(b, constMap) {
  if (b === undefined || b === null || b === 'x' || b === 'z' || b === '0') return '0';
  if (b === '1') return '1';
  return constMap.has(b) ? constMap.get(b) : null;
}

function replaceInputBit(mod, oldBit, newBit) {
  for (const cell of Object.values(mod.cells || {})) {
    for (const [pin, bits] of Object.entries(cell.connections || {})) {
      if (cell.port_directions?.[pin] === 'output') continue;
      for (let i = 0; i < bits.length; i++) {
        if (bits[i] === oldBit) bits[i] = newBit;
      }
    }
  }
}

function maxWireBit(mod) {
  let maxBit = 1;
  for (const p of Object.values(mod.ports || {})) {
    for (const b of p.bits || []) if (typeof b === 'number' && b > maxBit) maxBit = b;
  }
  for (const n of Object.values(mod.netnames || {})) {
    for (const b of n.bits || []) if (typeof b === 'number' && b > maxBit) maxBit = b;
  }
  for (const c of Object.values(mod.cells || {})) {
    for (const bits of Object.values(c.connections || {})) {
      for (const b of bits) if (typeof b === 'number' && b > maxBit) maxBit = b;
    }
  }
  return maxBit;
}

function normalizeS3eNetlist(nlObj, topName) {
  const mod = nlObj.modules?.[topName];
  if (!mod?.cells) return { changed: false, notes: [] };
  const constMap = collectConstBitMap(mod);
  const notes = [];
  let changed = false;

  for (const [cname, cell] of Object.entries({ ...mod.cells })) {
    if (cell.type === 'BUFH') {
      cell.type = 'BUFG';
      notes.push(`S3E BUFH ${cname} -> BUFG`);
      changed = true;
      continue;
    }
    if (cell.type !== 'BUFGCE' && cell.type !== 'BUFGCE_1') continue;
    const isHighDisable = cell.type === 'BUFGCE_1';
    const iConn = cell.connections?.I ? [...cell.connections.I] : ['0'];
    const ceConn = cell.connections?.CE ? [...cell.connections.CE] : ['1'];
    const oConn = cell.connections?.O ? [...cell.connections.O] : [];
    const ceConst = constValOf(ceConn[0], constMap);
    if (ceConst === '1') {
      cell.type = 'BUFG';
      cell.parameters = {};
      cell.connections = { I: iConn, O: oConn };
      cell.port_directions = { I: 'input', O: 'output' };
      notes.push(`S3E ${isHighDisable ? 'BUFGCE_1' : 'BUFGCE'} ${cname} (CE=1) -> BUFG`);
      changed = true;
    } else if (ceConst === '0') {
      if (typeof oConn[0] === 'number') {
        replaceInputBit(mod, oConn[0], isHighDisable ? '1' : '0');
      }
      delete mod.cells[cname];
      notes.push(`S3E ${isHighDisable ? 'BUFGCE_1' : 'BUFGCE'} ${cname} (CE=0) -> constant ${isHighDisable ? '1' : '0'}`);
      changed = true;
    } else {
      // Xilinx UG331: BUFGCE is implemented in a BUFGMUX site with I0=GND, I1=I, S=CE
      // (DISABLE_ATTR=LOW); BUFGCE_1 in a BUFGMUX_1 site with I0=VCC, I1=I, S=CE (DISABLE_ATTR=HIGH).
      cell.type = isHighDisable ? 'BUFGMUX_1' : 'BUFGMUX';
      cell.parameters = { ...(cell.parameters || {}), DISABLE_ATTR: isHighDisable ? 'HIGH' : 'LOW' };
      cell.connections = { I0: [isHighDisable ? '1' : '0'], I1: iConn, S: ceConn, O: oConn };
      cell.port_directions = { I0: 'input', I1: 'input', S: 'input', O: 'output' };
      notes.push(`S3E ${isHighDisable ? 'BUFGCE_1' : 'BUFGCE'} ${cname} -> ${cell.type}`);
      changed = true;
    }
  }
  return { changed, notes };
}

function s6ClkcInfo(device) {
  const clkcTile = device.tileNames.find(t => t.startsWith('CLKC_'));
  if (!clkcTile) return null;
  const clkcK = device.tile(clkcTile);
  const tp = device.templates[device.tileTemplate[clkcK]];
  const sites = new Map();
  const byI0Wire = new Map();
  for (const s of device.sites('BUFGMUX')) {
    const oNode = device.sitePinNode(s.name, 'O');
    const sNode = device.sitePinNode(s.name, 'S');
    const i0Node = device.sitePinNode(s.name, 'I0');
    const i1Node = device.sitePinNode(s.name, 'I1');
    let idx = -1;
    for (let j = device.nodeStart[oNode]; j < device.nodeStart[oNode + 1]; j++) {
      const w = device.nodeWires[j];
      if (device.wireTile[w] !== clkcK) continue;
      const wn = device.names[tp.wires[w - device.tileWireBase[clkcK]]];
      const m = /^O_GCLK_SITE(\d+)$/.exec(wn);
      if (m) { idx = +m[1]; break; }
    }
    let sFrom = null, sTo = null, i0From = null, i1From = null, i1To = null;
    for (let i = 0; i < tp.from.length; i++) {
      const p = device.pip(clkcK, i);
      const toN = device.node(clkcK, p.to);
      if (toN === sNode) { sFrom = p.from; sTo = p.to; }
      else if (toN === i0Node) { i0From = p.from; }
      else if (toN === i1Node) { i1From = p.from; i1To = p.to; }
    }
    const rec = {
      site: s.name,
      idx,
      clkcTile,
      clkcK,
      sFrom,
      sTo,
      sFromNode: sFrom ? device.node(clkcK, sFrom) : -1,
      i0From,
      i1From,
      i1To,
      i1FromNode: i1From ? device.node(clkcK, i1From) : -1,
      partnerSite: null,
    };
    sites.set(s.name, rec);
    if (i0From) byI0Wire.set(i0From, s.name);
  }
  for (const rec of sites.values()) {
    if (rec.i1From && byI0Wire.has(rec.i1From)) rec.partnerSite = byI0Wire.get(rec.i1From);
  }
  const mCoord = /^CLKC_X(\d+)Y(\d+)$/.exec(clkcTile);
  const intTile = mCoord ? `INT_X${mCoord[1]}Y${+mCoord[2] + 1}` : null;
  return { clkcTile, clkcK, intTile, sites };
}

function normalizeS6Netlist(nlObj, topName, s6SiteInfo, bitDb, assignedLocs, clkcInfo) {
  const mod = nlObj.modules?.[topName];
  if (!mod?.cells) return { changed: false, notes: [], errors: [], dynBufgs: new Map() };
  const notes = [];
  const errors = [];
  const dynBufgs = new Map();
  let changed = false;

  const constMap = collectConstBitMap(mod);
  for (const [pad, cell] of triPads) {
    const t = cell.connections.T?.[0];
    if (constValOf(t, constMap) === '1' || t === undefined || t === 'x' || t === 'z') {
      errors.push(`Pin '${pad}' (${assignedLocs[pad]}): permanently disabled or undefined Spartan-6 output enable`);
    }
  }

  const isDedicatedGclkPad = loc => Boolean(
    loc && s6SiteInfo.pads.get(loc)?.bufg?.length && bitDb?.clocks?.pads?.[loc]
  );

  // Build driver map to inspect clock & select sources.
  const rebuildDrivers = () => {
    const drv = new Map();
    const loads = new Map();
    for (const [cname, cell] of Object.entries(mod.cells)) {
      for (const [pin, bits] of Object.entries(cell.connections || {})) {
        const isOut = cell.port_directions?.[pin] === 'output';
        for (let i = 0; i < bits.length; i++) {
          const b = bits[i];
          if (typeof b !== 'number') continue;
          if (isOut) {
            drv.set(b, { cellName: cname, cell, pin, idx: i });
          } else {
            if (!loads.has(b)) loads.set(b, []);
            loads.get(b).push({ cellName: cname, cell, pin, idx: i });
          }
        }
      }
    }
    return { drv, loads };
  };

  const padLocOfWire = (wireBit, drv) => {
    const src = typeof wireBit === 'number' ? drv.get(wireBit) : null;
    if (!src || (src.cell.type !== 'IBUF' && src.cell.type !== 'IBUFG')) return null;
    const padWire = src.cell.connections?.I?.[0];
    const portName = typeof padWire === 'number' ? portWireToName.get(padWire) : null;
    return portName ? { portName, loc: assignedLocs[portName] || null } : null;
  };

  let { drv, loads } = rebuildDrivers();

  // Step A: Normalize clock buffers (BUFH, constant or dynamic BUFGCE/BUFGCE_1/BUFGMUX/BUFGMUX_1).
  for (const [cname, cell] of Object.entries({ ...mod.cells })) {
    if (cell.type === 'BUFH') {
      cell.type = 'BUFG';
      notes.push(`S6 BUFH ${cname} -> BUFG`);
      changed = true;
    } else if (cell.type === 'BUFGCE' || cell.type === 'BUFGCE_1') {
      const ceBit = cell.connections?.CE?.[0];
      const ceConst = constValOf(ceBit, constMap);
      if (ceConst === '1') {
        cell.type = 'BUFG';
        cell.parameters = {};
        cell.connections = { I: cell.connections?.I || ['0'], O: cell.connections?.O || [] };
        cell.port_directions = { I: 'input', O: 'output' };
        notes.push(`S6 ${cname} (CE=1) -> BUFG`);
        changed = true;
      } else if (ceConst === '0') {
        const oBit = cell.connections?.O?.[0];
        const val = cell.type === 'BUFGCE_1' ? '1' : '0';
        if (typeof oBit === 'number') replaceInputBit(mod, oBit, val);
        delete mod.cells[cname];
        notes.push(`S6 ${cname} (CE=0) -> constant ${val}`);
        changed = true;
      } else {
        const iBit = cell.connections?.I?.[0];
        const pad0 = padLocOfWire(iBit, drv);
        if (!pad0 || !isDedicatedGclkPad(pad0.loc)) {
          errors.push(`Spartan-6 dynamic ${cell.type} '${cname}' requires input I from a dedicated GCLK pad`);
          continue;
        }
        const sDrv = drv.get(ceBit);
        if (!sDrv) {
          errors.push(`Spartan-6 dynamic ${cell.type} '${cname}' has undriven CE input`);
          continue;
        }
        const origType = cell.type;
        const legalSites = [...(s6SiteInfo.pads.get(pad0.loc)?.bufg || [])];
        dynBufgs.set(cname, {
          origType,
          sInv: true,
          initHigh: origType === 'BUFGCE_1',
          asyncSel: false,
          sDrvCell: sDrv.cellName,
          sDrvType: sDrv.cell.type,
          sDrvPin: sDrv.pin,
          sDrvPad: padLocOfWire(ceBit, drv),
          i0Pad: pad0,
          i1Pad: null,
          legalSites,
        });
        cell.type = 'BUFG';
        cell.parameters = {};
        cell.connections = { I: cell.connections?.I || ['0'], O: cell.connections?.O || [] };
        cell.port_directions = { I: 'input', O: 'output' };
        notes.push(`S6 dynamic ${origType} ${cname} (I=${pad0.loc}, CE<-${sDrv.cellName}) lowered via CLKC bits`);
        changed = true;
      }
    } else if (cell.type === 'BUFGMUX' || cell.type === 'BUFGMUX_1') {
      const sBit = cell.connections?.S?.[0];
      const sConst = constValOf(sBit, constMap);
      if (sConst === '0' || sConst === '1') {
        const selIn = sConst === '1' ? (cell.connections?.I1 || ['0']) : (cell.connections?.I0 || ['0']);
        cell.type = 'BUFG';
        cell.parameters = {};
        cell.connections = { I: selIn, O: cell.connections?.O || [] };
        cell.port_directions = { I: 'input', O: 'output' };
        notes.push(`S6 ${cname} (constant S=${sConst}) -> BUFG`);
        changed = true;
      } else {
        const i0Bit = cell.connections?.I0?.[0];
        const i1Bit = cell.connections?.I1?.[0];
        const pad0 = padLocOfWire(i0Bit, drv);
        const pad1 = padLocOfWire(i1Bit, drv);
        if (!pad0 || !isDedicatedGclkPad(pad0.loc) || !pad1 || !isDedicatedGclkPad(pad1.loc)) {
          errors.push(`Spartan-6 dynamic ${cell.type} '${cname}' requires both I0 and I1 from dedicated GCLK pads`);
          continue;
        }
        const sDrv = drv.get(sBit);
        if (!sDrv) {
          errors.push(`Spartan-6 dynamic ${cell.type} '${cname}' has undriven S input`);
          continue;
        }
        const bufgs0 = new Set(s6SiteInfo.pads.get(pad0.loc)?.bufg || []);
        const bufgs1 = new Set(s6SiteInfo.pads.get(pad1.loc)?.bufg || []);
        const legalSites = [];
        if (clkcInfo) {
          for (const [bSite, rec] of clkcInfo.sites.entries()) {
            if (bufgs0.has(bSite) && rec.partnerSite && bufgs1.has(rec.partnerSite)) {
              legalSites.push(bSite);
            }
          }
        }
        if (!legalSites.length) {
          errors.push(
            `Spartan-6 dynamic ${cell.type} '${cname}': no BUFGMUX site accepts both I0 pad ${pad0.loc} and I1 pad ${pad1.loc}`
          );
          continue;
        }
        const origType = cell.type;
        const clkSelType = String(cell.parameters?.CLK_SEL_TYPE ?? 'SYNC').replace(/^"|"$/g, '').toUpperCase();
        if (clkSelType !== 'SYNC' && clkSelType !== 'ASYNC') {
          errors.push(`Spartan-6 ${origType} '${cname}': unsupported CLK_SEL_TYPE '${clkSelType}'`);
          continue;
        }
        dynBufgs.set(cname, {
          origType,
          sInv: false,
          initHigh: origType === 'BUFGMUX_1',
          asyncSel: clkSelType === 'ASYNC',
          sDrvCell: sDrv.cellName,
          sDrvType: sDrv.cell.type,
          sDrvPin: sDrv.pin,
          sDrvPad: padLocOfWire(sBit, drv),
          i0Pad: pad0,
          i1Pad: pad1,
          legalSites,
        });
        cell.type = 'BUFG';
        cell.parameters = {};
        cell.connections = { I: cell.connections?.I0 || ['0'], O: cell.connections?.O || [] };
        cell.port_directions = { I: 'input', O: 'output' };
        notes.push(`S6 dynamic ${origType} ${cname} (I0=${pad0.loc}, I1=${pad1.loc}, S<-${sDrv.cellName}, CLK_SEL_TYPE=${clkSelType}) lowered via CLKC bits`);
        changed = true;
      }
    }
  }
  if (errors.length) return { changed, notes, errors, dynBufgs };

  ({ drv, loads } = rebuildDrivers());

  // Bypass BUFG on non-GCLK pads or fabric-generated clocks (e.g. clock dividers, secondary I/O clocks),
  // and keep global BUFG outputs restricted to clock pins only (redirecting any non-clock loads to BUFG.I).
  for (const [cname, cell] of Object.entries({ ...mod.cells })) {
    if (cell.type !== 'BUFG') continue;
    const inBit = cell.connections?.I?.[0];
    const outBit = cell.connections?.O?.[0];
    if (typeof inBit !== 'number' || typeof outBit !== 'number') continue;
    const src = drv.get(inBit);
    // Leave CMT-driven BUFGs untouched so bitgen's strict CMT check still applies.
    if (src && /^(?:DCM|PLL)/i.test(src.cell.type)) continue;

    let dedicatedGclk = false;
    let srcDesc = src ? src.cell.type : 'port/unknown';
    if (src && (src.cell.type === 'IBUF' || src.cell.type === 'IBUFG')) {
      const padWire = src.cell.connections?.I?.[0];
      const portName = typeof padWire === 'number' ? portWireToName.get(padWire) : null;
      const loc = portName ? assignedLocs[portName] : null;
      srcDesc = `${src.cell.type}(${portName || '?'}/${loc || '?'})`;
      dedicatedGclk = isDedicatedGclkPad(loc);
    }

    if (!dedicatedGclk) {
      replaceInputBit(mod, outBit, inBit);
      delete mod.cells[cname];
      notes.push(`S6 bypassed BUFG ${cname} on non-GCLK/fabric source ${srcDesc} -> general routing`);
      changed = true;
      ({ drv, loads } = rebuildDrivers());
    } else {
      // Redirect any non-clock loads off BUFG.O onto BUFG.I so the global clock stays strictly on GCLK routes.
      let redirected = 0;
      for (const load of loads.get(outBit) || []) {
        if (CLOCK_INPUT_PIN_RE.test(load.pin)) continue;
        const arr = load.cell.connections[load.pin];
        if (arr && arr[load.idx] === outBit) {
          arr[load.idx] = inBit;
          redirected++;
        }
      }
      if (redirected > 0) {
        notes.push(`S6 redirected ${redirected} non-clock load(s) of BUFG ${cname} to pre-buffer net`);
        changed = true;
        ({ drv, loads } = rebuildDrivers());
      }
    }
  }

  // Step B: Resolve dynamic CYINIT/DI[0] AX-pin conflicts (and non-carry dynamic CI) on CARRY4 cells
  // by prepending an exact 1-stage CARRY4 carry-in adapter:
  //   pre: CI=0, CYINIT=0, S=4'b0000, DI={inBit, 0, 0, 0} => pre.CO[3] = S[3] ? pre.CO[2] : DI[3] = inBit
  //   orig: CI=pre.CO[3], CYINIT=0 (dedicated COUT->CIN, AX completely free for DI[0]).
  ({ drv, loads } = rebuildDrivers());
  const lutInputsOfCell = cell => {
    const ins = new Set();
    for (const [pin, bits] of Object.entries(cell.connections || {})) {
      if (!/^I\d?$/.test(pin)) continue;
      for (const b of bits) {
        if (typeof b === 'number' && constValOf(b, constMap) === null) ins.add(b);
      }
    }
    return ins;
  };

  let nextBit = maxWireBit(mod);
  const allocBit = () => ++nextBit;
  let adapterIdx = 0;

  const addCarryAdapter = (cname, cell, inBit, reason) => {
    const linkBit = allocBit();
    const u0 = allocBit(), u1 = allocBit(), u2 = allocBit();
    const o0 = allocBit(), o1 = allocBit(), o2 = allocBit(), o3 = allocBit();
    while (mod.cells[`$lr_cyinit_pre_${adapterIdx}`] || mod.netnames?.[`$lr_cyinit_link_${adapterIdx}`]) adapterIdx++;
    const preName = `$lr_cyinit_pre_${adapterIdx}`;
    const linkName = `$lr_cyinit_link_${adapterIdx}`;
    adapterIdx++;
    if (!mod.netnames) mod.netnames = {};
    mod.netnames[linkName] = { hide_name: 1, bits: [linkBit], attributes: {} };
    mod.cells[preName] = {
      hide_name: 1,
      type: 'CARRY4',
      parameters: {},
      attributes: {},
      port_directions: {
        CI: 'input',
        CYINIT: 'input',
        DI: 'input',
        S: 'input',
        CO: 'output',
        O: 'output',
      },
      connections: {
        CI: ['0'],
        CYINIT: ['0'],
        DI: ['0', '0', '0', inBit],
        S: ['0', '0', '0', '0'],
        CO: [u0, u1, u2, linkBit],
        O: [o0, o1, o2, o3],
      },
    };
    cell.connections.CI = [linkBit];
    cell.connections.CYINIT = ['0'];
    notes.push(`S6 CARRY4 ${cname}: prepended 1-stage carry-in adapter ${preName} (${reason})`);
    changed = true;
  };

  for (const [cname, cell] of Object.entries({ ...mod.cells })) {
    if (cell.type !== 'CARRY4') continue;
    const ciBit = cell.connections?.CI?.[0];
    const cyBit = cell.connections?.CYINIT?.[0];
    const di0Bit = cell.connections?.DI?.[0];
    const s0Bit = cell.connections?.S?.[0];

    const ciConst = constValOf(ciBit, constMap);
    const cyConst = constValOf(cyBit, constMap);
    // CARRY4 consumes CI | CYINIT. Dropping either active leg while
    // adapting the other changes both the sum and the carry out.
    if (ciConst === '1' || cyConst === '1') {
      if (ciConst !== '0' || cyConst !== '1') {
        cell.connections.CI = ['0'];
        cell.connections.CYINIT = ['1'];
        changed = true;
      }
      continue;
    }
    if (ciConst === null && cyConst === null) {
      if (ciBit !== cyBit) {
        errors.push(`Spartan-6 CARRY4 '${cname}' has independent dynamic CI and CYINIT. Combine them with OR before the carry input.`);
        continue;
      }
      cell.connections.CYINIT = ['0'];
      changed = true;
    }
    if (ciConst === null) {
      const ciDrv = drv.get(ciBit);
      const fromCarry = ciDrv && ciDrv.cell.type === 'CARRY4' && ciDrv.pin === 'CO' && ciDrv.idx === 3;
      if (!fromCarry) {
        addCarryAdapter(cname, cell, ciBit, 'non-carry dynamic CI');
      }
      continue;
    }

    const di0Const = constValOf(di0Bit, constMap);
    if (cyConst !== null || di0Const !== null || di0Bit === cyBit) continue;

    // Check if packS6 would hit the CYINIT/DI<0> AX-pin conflict.
    const s0Drv = constValOf(s0Bit, constMap) === null ? drv.get(s0Bit) : null;
    if (!s0Drv || !LUT_CELL_RE.test(s0Drv.cell.type)) continue;

    const s0Ins = lutInputsOfCell(s0Drv.cell);
    const diDrv = drv.get(di0Bit);
    let diFitsInO5Lut = false;
    if (diDrv && LUT_CELL_RE.test(diDrv.cell.type) && diDrv.cellName !== s0Drv.cellName) {
      const diLoads = loads.get(di0Bit) || [];
      if (diLoads.every(l => l.cellName === cname)) {
        const diIns = lutInputsOfCell(diDrv.cell);
        if (diIns.size <= 5 && new Set([...s0Ins, ...diIns]).size <= 5) {
          diFitsInO5Lut = true;
        }
      }
    }
    if (diFitsInO5Lut) continue;

    const thruInputs = new Set([...s0Ins, di0Bit]);
    if (thruInputs.size > 5) {
      addCarryAdapter(cname, cell, cyBit, `dynamic CYINIT/DI[0] AX conflict (${thruInputs.size} LUT inputs)`);
    }
  }

  // Step C: Sanitize DSP48A1 cascade-only / constant CARRYIN pins that have no TIEOFF reach
  // in Spartan-6 (UG389: PCIN/BCIN/CARRYCASCIN are cascade-only; CARRYIN is unused when
  // CARRYINSEL == "OPMODE5" (default), and when CARRYINSEL == "CARRYIN" a constant 0/1
  // needs a LUT1 constant driver if no free slice LUT exists in small designs).
  for (const [cname, cell] of Object.entries({ ...mod.cells })) {
    if (cell.type !== 'DSP48A1') continue;
    const conns = cell.connections || {};
    for (const cpin of ['PCIN', 'BCIN', 'CARRYCASCIN']) {
      if (!conns[cpin]) continue;
      if (conns[cpin].every(b => constValOf(b, constMap) !== null)) {
        delete conns[cpin];
        changed = true;
      }
    }
    if (conns.CARRYIN && conns.CARRYIN.length === 1) {
      const cval = constValOf(conns.CARRYIN[0], constMap);
      if (cval !== null) {
        const csel = String(cell.parameters?.CARRYINSEL ?? 'OPMODE5').replace(/^"|"$/g, '').toUpperCase();
        if (csel !== 'CARRYIN') {
          delete conns.CARRYIN;
          notes.push(`S6 DSP48A1 ${cname}: omitted unused constant CARRYIN (CARRYINSEL=${csel})`);
          changed = true;
        } else {
          const constBit = allocBit();
          const lutName = `$lr_dsp_cin_${adapterIdx++}`;
          mod.cells[lutName] = {
            hide_name: 1,
            type: 'LUT1',
            parameters: { INIT: cval === '1' ? '11' : '00' },
            attributes: {},
            port_directions: { I0: 'input', O: 'output' },
            connections: { I0: ['0'], O: [constBit] },
          };
          conns.CARRYIN = [constBit];
          notes.push(`S6 DSP48A1 ${cname}: drove constant CARRYIN=${cval} via LUT1 ${lutName}`);
          changed = true;
        }
      }
    }
  }

  return { changed, notes, errors, dynBufgs };
}

// Determine deterministic seed list.
const requestedSeeds = cfg.seeds > 0
  ? cfg.seeds
  : (seqCellCount === 0 && validClocks.length === 0 ? 1 : (cfg.effort === 'high' ? 8 : 4));
const seedList = Array.from({ length: requestedSeeds }, (_, i) => cfg.seed + i);
const pnrWorkerCount = seedList.length > 1 ? Math.max(1, Math.min(cfg.pnrJobs || 1, seedList.length)) : 1;
logGlobal(`=== SILINX MULTI-SEED SEARCH (${cfg.exactPart}, effort=${cfg.effort}, optGoal=${cfg.optGoal}, startupClk=${cfg.startupClk}, seeds=${seedList.join(',')}, yosys=${cfg.nativeYosys ? 'native' : 'wasm'}, workers=${pnrWorkerCount}) ===`);

const tPnr0 = performance.now();
const candidates = [];

if (cfg.family === 'spartan3e') {
  const s3eNorm = normalizeS3eNetlist(netlist, cfg.top);
  if (s3eNorm.changed) {
    const updatedText = JSON.stringify(netlist);
    synthFiles.set(netlistRel, Buffer.from(updatedText, 'utf8'));
    fs.writeFileSync(path.join(cfg.workDir, netlistRel), updatedText, 'utf8');
    for (const note of s3eNorm.notes) logGlobal(`NETLIST TRANSFORM: ${note}`);
  }

  const runS3eSeed = async seed => {
    const candFiles = new Map(synthFiles);
    const candLogs = [];
    const candIo = {
      log: l => candLogs.push(String(l)),
      sources: () => sources,
      ucf,
      ucfName: path.basename(cfg.ucf),
      device: getDevice,
      bitDb: getBitDb,
      yosys: yosysEngine,
      nextpnr: nextpnrEngine,
      write: (name, data) => {
        const buf = Buffer.isBuffer(data) || data instanceof Uint8Array
          ? Buffer.from(data)
          : Buffer.from(String(data), 'utf8');
        candFiles.set(name, buf);
        return name;
      },
      read: name => (candFiles.has(name) ? candFiles.get(name).toString('utf8') : null),
      save: () => {},
    };

    let res = null;
    let flowErr = null;
    try {
      res = await runFlow({
        top: cfg.top,
        part: silinxPart,
        device: cfg.device,
        pkg: cfg.pkg,
        family: 'spartan3e',
        synthEffort: cfg.effort,
        synthGoal: cfg.optGoal,
        startupClk: cfg.startupClk,
        seed,
        placements: 1,
        steps: ['translate', 'map', 'par', 'trce', 'bitgen'],
      }, candIo);
    } catch (e) {
      flowErr = e?.message ?? String(e);
    }

    if (flowErr || !res?.ok) {
      const errMsg = flowErr || res?.error || 'Spartan-3E flow failed';
      return {
        seed,
        checkedOk: false,
        errors: [errMsg],
        timingMet: false,
        minPeriodNs: null,
        maxFreqMHz: null,
        worstSlackNs: null,
        pips: 0,
        logs: candLogs,
      };
    }

    const xdlText = candFiles.get('open/routed.xdl')?.toString('utf8') || '';
    let bitBytes = candFiles.get(`${cfg.top}.bit`) || null;
    if (cfg.pinMap && bitBytes) {
      const { bitgen } = await imp('src/fpga/bitgen.js');
      const packed = bitgen(xdlText, bdb, {
        name: cfg.top + '.ncd', crc: true, startupClk: cfg.startupClk, part: cfg.targetPart,
      });
      const a = readBit(bitBytes).frames, b = readBit(packed.bytes).frames;
      if (packed.unknown.length || !a.length || a.length !== b.length || a.some((v, i) => v !== b[i])) {
        failCheck(['Package-specific Spartan-3E image changed the reference frames'], ucfReport);
      }
      bitBytes = packed.bytes;
    }
    return verifyCandidate({
      seed,
      xdlText,
      bitBytes,
      timingObj: res.report?.timing || null,
      timingText: candFiles.get('open/timing.txt')?.toString('utf8') || '',
      candLogs,
      pips: res.report?.par?.pips ?? 0,
      mapReport: res.report?.map || null,
    });
  };

  if (pnrWorkerCount > 1) {
    const partNoSpeed = `${cfg.device}${cfg.pkg}`;
    const chipdb = await nextpnrEngine.spartan3e.chipdb(partNoSpeed);
    const chipdbSab = new SharedArrayBuffer(chipdb.byteLength);
    new Uint8Array(chipdbSab).set(chipdb);
    const synthFileEntries = [...synthFiles.entries()].map(([k, v]) => [k, v.toString('utf8')]);
    const queue = [...seedList];
    const resultsBySeed = new Map();
    const runWorker = () => new Promise((resolve, reject) => {
      const w = new Worker(cfg.workerPath, {
        workerData: {
          mode: 'spartan3e',
          cfg,
          silinxPart,
          graphPath,
          unpackedDevicePath,
          ucf,
          sources,
          chipdbSab,
          synthFileEntries,
        },
      });
      const dispatch = () => {
        if (!queue.length) { w.postMessage({ done: true }); return; }
        w.postMessage({ seed: queue.shift() });
      };
      w.on('message', msg => {
        if (msg.ready) { dispatch(); return; }
        if (msg.seed !== undefined) {
          if (msg.error) {
            resultsBySeed.set(msg.seed, {
              seed: msg.seed, checkedOk: false, errors: [msg.error],
              timingMet: false, minPeriodNs: null, maxFreqMHz: null, worstSlackNs: null, pips: 0, logs: msg.logs || [],
            });
          } else {
            let bitBytes = msg.bitBytes ? Buffer.from(msg.bitBytes) : null;
            if (cfg.pinMap && bitBytes && msg.repackedBytes) {
              bitBytes = Buffer.from(msg.repackedBytes);
            }
            const cand = verifyCandidate({
              seed: msg.seed,
              xdlText: msg.xdlText || '',
              bitBytes,
              timingObj: msg.timingObj || null,
              timingText: msg.timingText || '',
              candLogs: msg.logs || [],
              pips: msg.pips ?? 0,
              mapReport: msg.mapReport || null,
            });
            resultsBySeed.set(msg.seed, cand);
          }
          dispatch();
        }
      });
      w.on('error', reject);
      w.on('exit', code => {
        if (code !== 0) reject(new Error(`S3E worker exited with code ${code}`));
        else resolve();
      });
    });
    await Promise.all(Array.from({ length: pnrWorkerCount }, () => runWorker()));
    for (const seed of seedList) {
      const cand = resultsBySeed.get(seed);
      candidates.push(cand);
      if (!cand.checkedOk && !cand.bit) {
        logGlobal(`Seed ${seed}: FAILED (${cand.errors.join('; ')})`);
      } else {
        logGlobal(
          `Seed ${seed}: ${cand.checkedOk ? 'CHECKED' : 'REJECTED'} ` +
          `timing_met=${cand.timingMet} minPeriod=${cand.minPeriodNs ?? 'n/a'} ns ` +
          `fmax=${cand.maxFreqMHz ?? 'n/a'} MHz pips=${cand.pips}` +
          (cand.errors.length ? ` errors=[${cand.errors.join('; ')}]` : '')
        );
      }
    }
  } else {
    for (const seed of seedList) {
      const cand = await runS3eSeed(seed);
      candidates.push(cand);
      if (!cand.checkedOk && !cand.bit) {
        logGlobal(`Seed ${seed}: FAILED (${cand.errors.join('; ')})`);
      } else {
        logGlobal(
          `Seed ${seed}: ${cand.checkedOk ? 'CHECKED' : 'REJECTED'} ` +
          `timing_met=${cand.timingMet} minPeriod=${cand.minPeriodNs ?? 'n/a'} ns ` +
          `fmax=${cand.maxFreqMHz ?? 'n/a'} MHz pips=${cand.pips}` +
          (cand.errors.length ? ` errors=[${cand.errors.join('; ')}]` : '')
        );
      }
    }
  }
} else {
  // Spartan-6: apply safe equivalent netlist transforms, pack once (with automatic
  // LUT-combining area fallback if needed), preload chipdb once, then evaluate each
  // deterministic seed with full routing, pin, timing (speed-grade-aware S6_SPEED_2/S6_SPEED_3),
  // bitgen, and readBit6 checks.
  const device = getDevice();
  const s6SiteInfo = s6Sites(device);
  if (cfg.unbondedPads) {
    for (const [site, [tile, bank]] of Object.entries(cfg.unbondedPads)) {
      if (s6SiteInfo.pads.has(site)) continue;
      const k = device.tile(tile);
      if (k === undefined) continue;
      s6SiteInfo.pads.set(site, {
        name: site,
        tile,
        px: device.tileCol[k],
        py: device.rows - 1 - device.tileRow[k],
        bank,
        bufg: [],
      });
    }
  }
  const clkcInfo = s6ClkcInfo(device);
  const ucfModel = readConstraints(UCF, ucf, path.basename(cfg.ucf));

  const s6Norm = normalizeS6Netlist(netlist, cfg.top, s6SiteInfo, bdb, assignedLocByPort, clkcInfo);
  if (s6Norm.errors.length) {
    failCheck(s6Norm.errors, ucfReport);
  }
  const dynBufgs = s6Norm.dynBufgs || new Map();
  let effectiveNetlistText = netlistText;
  if (s6Norm.changed) {
    effectiveNetlistText = JSON.stringify(netlist);
    synthFiles.set(netlistRel, Buffer.from(effectiveNetlistText, 'utf8'));
    fs.writeFileSync(path.join(cfg.workDir, netlistRel), effectiveNetlistText, 'utf8');
    for (const note of s6Norm.notes) logGlobal(`NETLIST TRANSFORM: ${note}`);
  }

  const sortedText = sortedNetlistText(effectiveNetlistText);
  const nl = readYosysJson(sortedText);

  const countTypeOf = (ph, re) => ph.insts.filter(i => re.test(i.type)).length;
  const pct = (u, t) => (t ? Math.round((100 * u) / t) : 0);
  const utilRow = (id, name, used, total) => ({ id, name, used, total, percent: pct(used, total) });
  const lx4SliceTotal = 600, lx4BramTotal = 12, lx4DspTotal = 8;
  const buildMapRows = (pk, ph) => {
    const slTot = isLx4 ? lx4SliceTotal : s6SiteInfo.slices.size;
    const brTot = isLx4 ? lx4BramTotal : s6SiteInfo.brams.length;
    const dpTot = isLx4 ? lx4DspTotal : s6SiteInfo.dsps.length;
    const rows = [
      utilRow('ffs', 'Number of Slice Registers', pk.stats.ffs, 8 * slTot),
      utilRow('luts', 'Number of Slice LUTs', pk.stats.luts, 4 * slTot),
      utilRow('slices', 'Number of occupied Slices', pk.stats.slices, slTot),
      utilRow('iob', 'Number of bonded IOBs', countTypeOf(ph, /^IOB$/), cfg.pinMap ? Object.keys(cfg.pinMap).length : s6SiteInfo.pads.size),
      utilRow('ramb16', 'Number of RAMB16BWERs', countTypeOf(ph, /^RAMB16/), brTot),
      utilRow('ramb8', 'Number of RAMB8BWERs', countTypeOf(ph, /^RAMB8/), 2 * brTot),
      utilRow('dsp48a1', 'Number of DSP48A1s', countTypeOf(ph, /^DSP48A1$/), dpTot),
      utilRow('bufg', 'Number of BUFG/BUFGMUXs', countTypeOf(ph, /^BUFG/), s6SiteInfo.bufgs.length),
    ];
    if (isLx4) {
      const lmUsed = countTypeOf(ph, /^SLICE[LM]$/);
      if (lmUsed > 300) rows.push(utilRow('slicelm', 'Number of SLICEL/SLICEMs', lmUsed, 300));
    }
    return rows;
  };

  let combineMode = cfg.optGoal === 'area' ? 'area' : 'off';
  let packed, phys, mapRows;
  try {
    packed = packS6(nl, { combine: combineMode });
    phys = physS6(nl, packed, { ucf: ucfModel });
    mapRows = buildMapRows(packed, phys);
    // If combine='off' exceeds slice capacity, automatically retry with combine='area'.
    if (combineMode === 'off' && mapRows.some(r => r.id === 'slices' && r.used > r.total)) {
      const pkArea = packS6(nl, { combine: 'area' });
      const phArea = physS6(nl, pkArea, { ucf: ucfModel });
      const rowsArea = buildMapRows(pkArea, phArea);
      if (!rowsArea.some(r => r.used > r.total)) {
        logGlobal(
          `PACKING: Auto-enabled Spartan-6 LUT combining (combine=area) to fit device slices ` +
          `(${packed.stats.slices} -> ${pkArea.stats.slices} slices)`
        );
        packed = pkArea;
        phys = phArea;
        mapRows = rowsArea;
        combineMode = 'area';
      }
    }
  } catch (e) {
    failCheck([`Spartan-6 packing failed: ${e?.message ?? e}`], ucfReport);
  }

  const over = mapRows.filter(r => r.used > r.total);
  if (over.length) {
    failCheck(over.map(r => `${r.name}: ${r.used} exceeds ${cfg.targetDevice || cfg.device} capacity ${r.total}`), ucfReport);
  }
  const byId = Object.fromEntries(mapRows.map(r => [r.id, r]));
  const mapReport = {
    utilization: mapRows,
    summary: { slices: byId.slices, ffs: byId.ffs, luts: byId.luts, iobs: byId.iob, bufg: byId.bufg },
    warnings: (packed.warnings || []).length,
    errors: 0,
  };

  // Pin dynamic BUFGCE/BUFGMUX instances to verified legal BUFGMUX sites (needed for I1 pairing).
  const dynBufgByInst = new Map();
  const dynFixedBufg = new Map();
  if (dynBufgs.size > 0) {
    const takenSites = new Set();
    for (const inst of phys.insts) {
      if (inst.kind !== 'bufg') continue;
      const cellName = nl.cells[inst.cell]?.name;
      const info = dynBufgs.get(cellName) || dynBufgs.get(inst.name);
      if (!info) continue;
      dynBufgByInst.set(inst.name, info);
      const chosen = info.legalSites.find(s => !takenSites.has(s));
      if (!chosen) {
        failCheck([`Spartan-6 ${info.origType} '${inst.name}': no free legal BUFGMUX site available`], ucfReport);
      }
      takenSites.add(chosen);
      dynFixedBufg.set(inst.name, chosen);
    }
  }

  const usesUnbondedS6 = Boolean(
    cfg.unbondedPads && Object.values(assignedLocByPort).some(loc => Object.hasOwn(cfg.unbondedPads, loc))
  );
  const forceSitePlace = combineMode === 'area' || usesUnbondedS6 || dynBufgs.size > 0;

  // XC6SLX4 (CHIP1 in spartan6.txt): identical physical silicon to XC6SLX9 except disabled CLB/BRAM/DSP regions.
  const LX4_DISABLED_CLB_X = new Set([2, 5, 8, 10, 11, 12, 15]);
  function isDisabledLx4Tile(tileName) {
    if (!tileName) return false;
    const m = /^([A-Z0-9_]+)_X(\d+)Y(\d+)$/.exec(tileName);
    if (!m) return false;
    const [, pref, xs, ys] = m;
    const x = +xs, y = +ys, reg = Math.floor(y / 16);
    if (/^CLEX[LM]$/.test(pref)) return LX4_DISABLED_CLB_X.has(x);
    if (pref === 'BRAMSITE2') return x === 13 || (x === 3 && reg === 0);
    if (pref === 'MACCSITE2') return x === 6 && (reg === 0 || reg === 3);
    return false;
  }

  function relocateLx4Placement(placement) {
    if (!isLx4) return placement;
    const site = [...placement.site];
    const tile = [...placement.tile];
    const pos = placement.pos.map(p => [...p]);
    const occupied = new Set(site);
    const occupiedBramTiles = new Set();
    for (let i = 0; i < phys.insts.length; i++) {
      if (phys.insts[i].kind === 'bram') occupiedBramTiles.add(tile[i]);
    }

    const sliceCompat = (needType, siteKind) => (
      needType === 'SLICEX' ? true : needType === 'SLICEL' ? (siteKind === 'L' || siteKind === 'M') : siteKind === 'M'
    );
    const setInstSite = (idx, newSite, newTile, newPx, newPy) => {
      occupied.delete(site[idx]);
      site[idx] = newSite;
      tile[idx] = newTile;
      pos[idx] = [newPx, newPy];
      occupied.add(newSite);
    };

    // 1. Relocate carry chains intact if any stage lies in a disabled CLB column.
    const chainMembers = new Set();
    for (const ch of phys.chains) {
      if (ch.length <= 1) continue;
      for (const idx of ch) chainMembers.add(idx);
      if (!ch.some(idx => isDisabledLx4Tile(tile[idx]))) continue;
      for (const idx of ch) occupied.delete(site[idx]);
      const origPx = pos[ch[0]][0], origPy = pos[ch[0]][1];
      let bestRun = null, bestDist = Infinity;
      for (const s0 of s6SiteInfo.slices.values()) {
        if (isDisabledLx4Tile(s0.tile) || occupied.has(s0.name)) continue;
        const run = [];
        let cur = s0, ok = true;
        for (let k = 0; k < ch.length; k++) {
          if (!cur || isDisabledLx4Tile(cur.tile) || occupied.has(cur.name) || !sliceCompat(phys.insts[ch[k]].type, cur.kind)) {
            ok = false;
            break;
          }
          run.push(cur);
          cur = cur.above ? s6SiteInfo.slices.get(cur.above) : null;
        }
        if (!ok) continue;
        const d = Math.abs(s0.px - origPx) + Math.abs(s0.py - origPy);
        if (d < bestDist) { bestDist = d; bestRun = run; }
      }
      if (!bestRun) throw new Error(`XC6SLX4: no free enabled carry-chain run of length ${ch.length}`);
      for (let k = 0; k < ch.length; k++) {
        const s = bestRun[k];
        site[ch[k]] = s.name;
        tile[ch[k]] = s.tile;
        pos[ch[k]] = [s.px, s.py];
        occupied.add(s.name);
      }
    }

    // 2. Relocate remaining single slices in disabled CLB columns.
    const enabledSlices = [...s6SiteInfo.slices.values()].filter(s => !isDisabledLx4Tile(s.tile));
    for (let i = 0; i < phys.insts.length; i++) {
      if (phys.insts[i].kind !== 'slice' || chainMembers.has(i) || !isDisabledLx4Tile(tile[i])) continue;
      const need = phys.insts[i].type;
      const [ox, oy] = pos[i];
      let best = null, bestDist = Infinity;
      for (const s of enabledSlices) {
        if (occupied.has(s.name) || !sliceCompat(need, s.kind)) continue;
        const d = Math.abs(s.px - ox) + Math.abs(s.py - oy) + (need === 'SLICEX' && s.kind === 'M' ? 0.5 : 0);
        if (d < bestDist) { bestDist = d; best = s; }
      }
      if (!best) throw new Error(`XC6SLX4: no free enabled ${need} site`);
      setInstSite(i, best.name, best.tile, best.px, best.py);
    }

    // 3. Relocate disabled BRAM tiles (keeping RAMB8 pairs in the same tile).
    const enabledBrams = s6SiteInfo.brams.filter(b => !isDisabledLx4Tile(b.tile));
    const bramByTile = new Map();
    for (let i = 0; i < phys.insts.length; i++) {
      if (phys.insts[i].kind !== 'bram' || !isDisabledLx4Tile(tile[i])) continue;
      if (!bramByTile.has(tile[i])) bramByTile.set(tile[i], []);
      bramByTile.get(tile[i]).push(i);
    }
    for (const [oldTile, idxs] of bramByTile.entries()) {
      occupiedBramTiles.delete(oldTile);
      const [ox, oy] = pos[idxs[0]];
      let best = null, bestDist = Infinity;
      for (const b of enabledBrams) {
        if (occupiedBramTiles.has(b.tile)) continue;
        const d = Math.abs(b.px - ox) + Math.abs(b.py - oy);
        if (d < bestDist) { bestDist = d; best = b; }
      }
      if (!best) throw new Error('XC6SLX4: no free enabled BRAM tile');
      occupiedBramTiles.add(best.tile);
      let r8i = 0;
      for (const idx of idxs) {
        const ns = phys.insts[idx].type === 'RAMB16BWER' ? best.r16 : best.r8[r8i++];
        setInstSite(idx, ns, best.tile, best.px, best.py);
      }
    }

    // 4. Relocate disabled DSP48A1 instances (keeping DSP cascades intact if present).
    const enabledDsps = s6SiteInfo.dsps.filter(d => !isDisabledLx4Tile(d.tile));
    for (let i = 0; i < phys.insts.length; i++) {
      if (phys.insts[i].kind !== 'dsp' || !isDisabledLx4Tile(tile[i])) continue;
      const [ox, oy] = pos[i];
      let best = null, bestDist = Infinity;
      for (const d of enabledDsps) {
        if (occupied.has(d.name)) continue;
        const dist = Math.abs(d.px - ox) + Math.abs(d.py - oy);
        if (dist < bestDist) { bestDist = dist; best = d; }
      }
      if (!best) throw new Error('XC6SLX4: no free enabled DSP48A1 site');
      setInstSite(i, best.name, best.tile, best.px, best.py);
    }

    for (let i = 0; i < phys.insts.length; i++) {
      if (isDisabledLx4Tile(tile[i])) {
        throw new Error(`XC6SLX4: instance '${phys.insts[i].name}' remained in disabled tile ${tile[i]}`);
      }
    }
    return { site, tile, pos };
  }

  // Project Combine spartan6.txt (revision and digest in open_spartan_decode.py),
  // IOI_WE and IOI_SN. T1 uses IMUX_LOGICIN[24/45]. Like D1 it bypasses
  // rank 1 and selects the combinational output. Silinx numbers the band
  // MSB first (63 - MAIN bit). D1 already sets OLOGIC.ENABLE and the pad's
  // OUTPUT_ENABLE. There is no separate IOB tri-state mode bit.
  const hasTri = triPads.size > 0;
  if (hasTri) {
    const pips = bdb.other.pips;
    for (const tile of ['LIOI', 'RIOI', 'TIOI_INNER', 'TIOI_OUTER', 'BIOI_INNER', 'BIOI_OUTER']) {
      const prefix = /^[LR]/.test(tile) ? tile + '_IOB' : tile;
      for (const [idx, suffix, input, bypass, mux] of [[0, '', 24, 19, 22], [1, '_S', 45, 1, 41]]) {
        const t = 'T1_OLOGIC_SITE' + suffix, q = 'TQ_OLOGIC_SITE' + suffix;
        pips[`${tile} IOI_LOGICINB${input} -> ${t}`] = [];
        pips[`${tile} ${t} -> ${q}`] = [`27,${63 - bypass}`, `28,${63 - mux}`];
        pips[`${tile} ${q} -> ${prefix}_T${idx}`] = [];
      }
    }
    for (const tile of ['TIOB', 'BIOB', 'LIOB', 'RIOB', 'LIOB_PCI', 'RIOB_PCI', 'LIOB_RDY', 'RIOB_RDY']) {
      for (let j = 0; j < 4; j++) {
        const wire = tile.slice(0, 4) + '_T' + j;
        pips[`${tile} ${wire} -> ${wire}_PINW`] = [];
      }
    }
  }

  // Keep T sinks in placement and STA. Only the nextpnr route pass uses
  // this projection because its chipdb omits the four T-path switches.
  function deferTri(placed) {
    if (!hasTri) return placed;
    const pads = new Set(placed.insts.filter(i => i.type === 'IOB').map(i => i.name));
    const deferred = [];
    const nets = placed.nets.map(n => {
      const inpins = n.inpins.filter(p => {
        if (p.pin !== 'T' || !pads.has(p.inst)) return true;
        deferred.push([n.name, p]);
        return false;
      });
      return { ...n, inpins };
    });
    return { ...placed, nets, deferred };
  }

  // Post-nextpnr BFS for Spartan-6 IOB.T and dynamic BUFG S and I1 pins
  // over unoccupied device-graph nodes using verified knownPipS6 switches + 0-bit CLKC fixed wires.
  function routeDeferredS6(routed) {
    if (!dynBufgByInst.size && !routed.deferred?.length) return routed;
    if (dynBufgByInst.size && !clkcInfo) throw new Error('Spartan-6 CLKC tile not found in device graph');
    const res = routingResources(device);
    const known = knownPipS6(device, bdb);
    const instByName = new Map(routed.insts.map(i => [i.name, i]));
    const instAtSite = new Map(routed.insts.filter(i => i.placed).map(i => [i.site, i]));
    const GENERAL_TILE_RE = /^(INT|IOI_INT|INT_BRAM|INT_TERM|CLEX|IOI$|LIOI|RIOI|TIOI|BIOI)/;

    // Collect every node already used by each net to avoid any routing short.
    const nodeOwner = new Map();
    const netNodes = new Map();
    for (const net of routed.nets) {
      const s = new Set();
      for (const op of net.outpins || []) {
        const ins = instByName.get(op.inst);
        if (!ins?.placed) continue;
        const n = device.sitePinNode(ins.site, op.pin);
        if (n >= 0) { s.add(n); nodeOwner.set(n, net.name); }
      }
      for (const p of net.pips || []) {
        const k = device.tile(p.tile);
        if (k === undefined) continue;
        const i = device.findPip(k, p.from, p.to);
        if (i < 0) continue;
        const [a, b] = device.pipNodes(k, i);
        s.add(a); s.add(b);
        nodeOwner.set(a, net.name); nodeOwner.set(b, net.name);
      }
      netNodes.set(net.name, s);
    }

    const ensureDummyRt = (siteName, rtType, fromPin, toPin) => {
      const existing = instAtSite.get(siteName);
      const item = { attr: '_ROUTETHROUGH', name: fromPin, value: toPin };
      if (existing) {
        existing.cfg = existing.cfg || [];
        if (!existing.cfg.some(c => c.attr === '_ROUTETHROUGH' && c.name === fromPin && c.value === toPin)) {
          existing.cfg.push(item);
        }
        return;
      }
      const s = device.site(siteName);
      const d = {
        name: `XDL_DUMMY_${s.tileName}_${siteName}`,
        type: rtType,
        placed: true,
        tile: s.tileName,
        site: siteName,
        cfg: [{ attr: '_NO_USER_LOGIC', name: '', value: '' }, item],
      };
      routed.insts.push(d);
      instByName.set(d.name, d);
      instAtSite.set(siteName, d);
    };

    const findDriverInRouted = info => {
      if (info.sDrvPad?.loc) {
        const iob = instAtSite.get(info.sDrvPad.loc);
        if (iob) return { inst: iob.name, pin: 'I', site: iob.site };
      }
      const cname = info.sDrvCell;
      for (const ins of routed.insts) {
        if (!ins.placed || !/^SLICE/.test(ins.type)) continue;
        for (const c of ins.cfg || []) {
          if (c.name !== cname) continue;
          const mFf = /^([A-D])5?FF$/.exec(c.attr);
          if (mFf) return { inst: ins.name, pin: c.attr.includes('5') ? `${mFf[1]}MUX` : `${mFf[1]}Q`, site: ins.site };
          const mLut = /^([A-D])([56])LUT$/.exec(c.attr);
          if (mLut) return { inst: ins.name, pin: mLut[2] === '6' ? mLut[1] : `${mLut[1]}MUX`, site: ins.site };
        }
      }
      throw new Error(`Could not locate routed driver '${cname}' for ${info.origType} select pin`);
    };

    // Share the graph and scratch storage across sinks. Use the same
    // tile-template/PIP key as knownPipS6, without strings on every edge.
    const {edgeStart, edgeTo, edgeTile, edgePip, edgeFlags} = device.routingEdges();
    const usable = device.templates.map(tp => new Int8Array(tp.from.length));
    const prev = new Int32Array(device.nodeCount);
    const via = new Int32Array(device.nodeCount);
    const queue = new Int32Array(device.nodeCount);
    const bfsRoute = (startNodes, targetNode, ownerName, { dedicatedClockOnly = false } = {}) => {
      if (targetNode < 0) return null;
      prev.fill(-1);
      let head = 0, tail = 0;
      for (const sn of startNodes) {
        if (sn < 0) continue;
        prev[sn] = sn;
        queue[tail++] = sn;
      }
      while (head < tail && prev[targetNode] < 0) {
        const cur = queue[head++];
        for (let e = edgeStart[cur]; e < edgeStart[cur + 1]; e++) {
          const to = edgeTo[e];
          if (prev[to] >= 0) continue;
          const k = edgeTile[e], i = edgePip[e], tpl = device.tileTemplate[k];
          if (dedicatedClockOnly && GENERAL_TILE_RE.test(device.tileType(k))) continue;
          if (!usable[tpl][i]) usable[tpl][i] = known(k, i) ? 1 : -1;
          if (usable[tpl][i] < 0) continue;
          const own = nodeOwner.get(to);
          if (own && own !== ownerName) continue;
          if (edgeFlags[e] & PIP_ROUTETHRU) {
            if (dedicatedClockOnly) continue;
            const site = routeThruSite(device, res, k, i);
            const rt = res.rtPins[device.templates[tpl].rt[i]];
            if (!site || !rt || !FREE_ROUTETHRU.has(rt.type)) continue;
            const exist = instAtSite.get(site);
            if (exist && !exist.name.startsWith('XDL_DUMMY_')) continue;
          }
          prev[to] = cur;
          via[to] = e;
          if (to === targetNode) break;
          queue[tail++] = to;
        }
      }
      if (prev[targetNode] < 0) return null;
      const pathPips = [];
      for (let cur = targetNode; prev[cur] !== cur; cur = prev[cur]) {
        const e = via[cur], k = edgeTile[e], i = edgePip[e];
        const {tile, from, dir, to} = device.pip(k, i);
        let rtInfo = null;
        if (edgeFlags[e] & PIP_ROUTETHRU) {
          const rt = res.rtPins[device.templates[device.tileTemplate[k]].rt[i]];
          rtInfo = { rtSite: routeThruSite(device, res, k, i), rtType: rt.type, from: rt.from, to: rt.to };
        }
        pathPips.push({tile, from, dir, to, rtInfo, nodes: [prev[cur], cur]});
      }
      return pathPips.reverse();
    };

    for (const [name, pin] of routed.deferred || []) {
      const net = routed.nets.find(n => n.name === name);
      const pad = instByName.get(pin.inst);
      const nodes = netNodes.get(name);
      const target = device.sitePinNode(pad.site, 'T');
      const steps = nodes?.size && bfsRoute(nodes, target, name);
      if (!steps) throw new Error(`Pin '${pin.inst}' (${pad.site}): cannot route Spartan-6 enable '${name}' to T`);
      for (const {tile, from, dir, to, rtInfo, nodes: pathNodes} of steps) {
        net.pips.push({tile, from, dir, to});
        if (rtInfo) ensureDummyRt(rtInfo.rtSite, rtInfo.rtType, rtInfo.from, rtInfo.to);
        for (const node of pathNodes) {
          nodes.add(node);
          nodeOwner.set(node, name);
        }
      }
      net.inpins.push(pin);
    }

    const extraZeroBitPips = [];
    for (const [instName, info] of dynBufgByInst.entries()) {
      const bufgInst = instByName.get(instName);
      if (!bufgInst?.placed) throw new Error(`Dynamic ${info.origType} '${instName}' is not placed`);
      const rec = clkcInfo.sites.get(bufgInst.site);
      if (!rec || rec.idx < 0 || !rec.sFrom || rec.sFromNode < 0) {
        throw new Error(`Invalid CLKC mapping for BUFGMUX site ${bufgInst.site}`);
      }

      // 1. Route S (CE / S) pin.
      const drv = findDriverInRouted(info);
      let sNet = routed.nets.find(n =>
        n.outpins?.length && n.outpins[0].inst === drv.inst && n.outpins[0].pin === drv.pin
      );
      if (!sNet) {
        const sNode = device.sitePinNode(drv.site, drv.pin);
        sNet = {
          name: `$lr_bufg_s_${instName}`,
          type: 'wire',
          outpins: [{ inst: drv.inst, pin: drv.pin }],
          inpins: [],
          pips: [],
        };
        routed.nets.push(sNet);
        netNodes.set(sNet.name, new Set([sNode]));
        nodeOwner.set(sNode, sNet.name);
      }
      const startSet = netNodes.get(sNet.name);
      const sPath = bfsRoute(startSet, rec.sFromNode, sNet.name, { dedicatedClockOnly: false });
      if (!sPath) {
        throw new Error(`Failed to route ${info.origType} '${instName}' select pin from ${drv.inst}.${drv.pin} to ${rec.sFrom}`);
      }
      for (const step of sPath) {
        sNet.pips.push({ tile: step.tile, from: step.from, dir: step.dir, to: step.to });
        if (step.rtInfo) ensureDummyRt(step.rtInfo.rtSite, step.rtInfo.rtType, step.rtInfo.from, step.rtInfo.to);
        startSet.add(step.nodes[0]); startSet.add(step.nodes[1]);
        nodeOwner.set(step.nodes[0], sNet.name); nodeOwner.set(step.nodes[1], sNet.name);
      }
      sNet.pips.push({ tile: rec.clkcTile, from: rec.sFrom, dir: '->', to: rec.sTo });
      const sPinNode = device.sitePinNode(bufgInst.site, 'S');
      startSet.add(sPinNode); nodeOwner.set(sPinNode, sNet.name);
      sNet.inpins.push({ inst: bufgInst.name, pin: 'S' });
      extraZeroBitPips.push(`CLKC ${rec.sFrom} -> ${rec.sTo}`);

      // 2. Route I1 pin (for BUFGMUX / BUFGMUX_1).
      if (info.i1Pad) {
        const i1Iob = instAtSite.get(info.i1Pad.loc);
        if (!i1Iob) throw new Error(`Dynamic ${info.origType} '${instName}': I1 pad ${info.i1Pad.loc} not placed`);
        let i1Net = routed.nets.find(n =>
          n.outpins?.length && n.outpins[0].inst === i1Iob.name && n.outpins[0].pin === 'I'
        );
        const i1Start = device.sitePinNode(i1Iob.site, 'I');
        if (!i1Net) {
          i1Net = {
            name: `$lr_bufg_i1_${instName}`,
            type: 'wire',
            outpins: [{ inst: i1Iob.name, pin: 'I' }],
            inpins: [],
            pips: [],
          };
          routed.nets.push(i1Net);
          netNodes.set(i1Net.name, new Set([i1Start]));
          nodeOwner.set(i1Start, i1Net.name);
        }
        const i1Set = netNodes.get(i1Net.name);
        const i1Path = bfsRoute([i1Start], rec.i1FromNode, i1Net.name, { dedicatedClockOnly: true });
        if (!i1Path) {
          throw new Error(`Failed to route ${info.origType} '${instName}' I1 clock from ${info.i1Pad.loc} to ${rec.i1From}`);
        }
        for (const step of i1Path) {
          i1Net.pips.push({ tile: step.tile, from: step.from, dir: step.dir, to: step.to });
          i1Set.add(step.nodes[0]); i1Set.add(step.nodes[1]);
          nodeOwner.set(step.nodes[0], i1Net.name); nodeOwner.set(step.nodes[1], i1Net.name);
        }
        i1Net.pips.push({ tile: rec.clkcTile, from: rec.i1From, dir: '->', to: rec.i1To });
        const i1PinNode = device.sitePinNode(bufgInst.site, 'I1');
        i1Set.add(i1PinNode); nodeOwner.set(i1PinNode, i1Net.name);
        i1Net.inpins.push({ inst: bufgInst.name, pin: 'I1' });
        extraZeroBitPips.push(`CLKC ${rec.i1From} -> ${rec.i1To}`);
      }

      // 3. Annotate XDL cfg with exact silicon attributes for inspection.
      bufgInst.cfg = [
        ...(bufgInst.cfg || []),
        { attr: 'SINV', name: '', value: info.sInv ? 'S_B' : 'S' },
        { attr: 'DISABLE_ATTR', name: '', value: info.initHigh ? 'HIGH' : 'LOW' },
        { attr: 'CLK_SEL_TYPE', name: '', value: info.asyncSel ? 'ASYNC' : 'SYNC' },
      ];
    }
    routed._extraZeroBitPips = extraZeroBitPips;
    return routed;
  }

  const partNoSpeed = `${cfg.device}${cfg.pkg}`;
  const chipdb = await loadChipdb(nextpnrEngine.spartan6, partNoSpeed, logGlobal, StepError);
  const netlistIn = packInput(sortedText, phys, device);
  const generalOkOf = site => new Set(
    phys.insts
      .filter((inst, i) => inst.kind === 'iob' && site[i] && !s6SiteInfo.pads.get(site[i])?.bufg.length)
      .map(i => i.name)
  );
  const s6Chains = phys.chains.filter(c => c.length > 1).map(c => c.map(i => phys.insts[i].name));
  let sitePlaceInputCache = null;
  const getSitePlaceInput = () => {
    if (!sitePlaceInputCache) {
      const fx = fixedSitesS6(phys, s6SiteInfo);
      for (const [bName, bSite] of dynFixedBufg.entries()) {
        fx.fixed.set(bName, bSite);
      }
      const unplaced = placedXdlS6(nl, packed, phys, { site: [], tile: [], pos: [] }, { part: silinxPart, name: cfg.top });
      const gOk = generalOkOf(phys.insts.map(inst => fx.fixed.get(inst.name)));
      sitePlaceInputCache = siteNetlist(unplaced, {
        top: cfg.top,
        fixed: fx.fixed,
        chains: s6Chains,
        generalOk: gOk,
        device,
      });
    }
    return sitePlaceInputCache;
  };

  const mhz = validClocks.length ? (1000 / Math.min(...validClocks.map(c => c.period_ns))) : null;
  // Deterministic per-seed placement/routing options depending ONLY on (seed, effort, mhz)
  // so single-seed replay (--seed N --seeds 1) reproduces the exact same bitstream.
  const placeArgsFor = seed => {
    const targetMhz = mhz
      ? (cfg.effort === 'high' && seed % 2 === 0 ? mhz * 1.12 : mhz)
      : null;
    return [
      '--no-route',
      '--seed', String(seed),
      ...(targetMhz ? ['--freq', targetMhz.toFixed(3)] : []),
      '--timing-allow-fail',
    ];
  };
  const routeArgsFor = seed => {
    const targetMhz = mhz
      ? (cfg.effort === 'high' && seed % 2 === 0 ? mhz * 1.12 : mhz)
      : null;
    return [
      '--no-place',
      '--seed', String(seed),
      ...(targetMhz ? ['--freq', targetMhz.toFixed(3), '--router2-tmg-ripup'] : []),
      ...(cfg.effort === 'high' && seed % 2 === 0 ? ['--router2-alt-weights'] : []),
      '--timing-allow-fail',
    ];
  };

  async function runNextpnrS6(what, args, inputObj) {
    const lines = [];
    const errors = () => lines.filter(l => /^ERROR:/.test(l)).slice(0, 20);
    let files;
    try {
      files = await nextpnrEngine.spartan6.run(
        ['--device', partNoSpeed, '--chipdb', 'chipdb.bin', '--json', 'design.json', '--write', 'out.json', ...args],
        { 'design.json': JSON.stringify(inputObj), 'chipdb.bin': chipdb },
        l => lines.push(l),
      );
    } catch (e) {
      throw new StepError(`nextpnr ${what} failed: ${e?.message ?? 'error'}`, errors());
    }
    const out = files?.['out.json'];
    if (!out) throw new StepError(`nextpnr ${what} wrote no design`, errors());
    return {
      json: JSON.parse(typeof out === 'string' ? out : new TextDecoder().decode(out)),
      lines,
    };
  }

  const s6ReportsSpec = {
    analyze: analyzeTimingS6,
    switching: () => [],
    model: `fpga/s6/timing.js (speed -${cfg.speed}, fitted to ISE trce)`,
    bitstream({ io, top, routedText, StepError: SE }, sc) {
      const baseDb = io.bitDb();
      const baseDev = S6_DEVICES[cfg.device];
      const outDev = isLx4
        ? { ...baseDev, device: 'xc6slx4', part: cfg.targetPart, idcode: 0x04000093 }
        : baseDev;
      const design = parseXdl(routedText());
      for (const i of design.insts) {
        if (i.type !== 'IOB' || !i.cfg.some(c => c.attr === 'TUSED' && c.value === '0')) continue;
        const pad = baseDb.iob.pads[i.site];
        if (pad) pad.variants.tri ??= { set: [], clear: [] };
      }
      const otherPips = { ...(baseDb.other?.pips || {}) };
      if (clkcInfo && dynBufgByInst.size > 0) {
        for (const rec of clkcInfo.sites.values()) {
          if (rec.sFrom && rec.sTo) otherPips[`CLKC ${rec.sFrom} -> ${rec.sTo}`] = [];
          if (rec.i1From && rec.i1To) otherPips[`CLKC ${rec.i1From} -> ${rec.i1To}`] = [];
        }
      }
      const targetDb = {
        ...baseDb,
        part: `${cfg.device}${cfg.pkg}-${cfg.speed}`,
        other: { ...baseDb.other, pips: otherPips },
      };
      // Filter out BUFG.S inpins on the shallow copy passed to predictDesign so an IOB driving
      // BUFGCE.CE / BUFGMUX.S is not misidentified as a GCLK pad (all routing PIPs are preserved).
      const instMap = new Map(design.insts.map(i => [i.name, i]));
      const predDesign = dynBufgByInst.size > 0
        ? {
          ...design,
          nets: design.nets.map(n => ({
            ...n,
            inpins: (n.inpins || []).filter(p => !(p.pin === 'S' && /^BUFG/.test(instMap.get(p.inst)?.type || ''))),
          })),
        }
        : design;
      const { bits, unknown } = predictDesign(predDesign, io.device(), baseDev, targetDb);
      for (const i of design.insts) {
        if (/^(DCM|PLL_ADV)$/.test(i.type) && i.placed) {
          unknown.set(`${i.type} ${i.site}: a clock manager's bits not measured for every configuration (#2025)`, 1);
        }
      }
      // Apply Project Combine verified CLKC configuration bits for dynamic BUFGCE/BUFGCE_1/BUFGMUX/BUFGMUX_1.
      if (dynBufgByInst.size > 0 && clkcInfo?.intTile) {
        const clkcF0 = tileRegion(baseDev, clkcInfo.intTile)[0];
        for (const [bName, info] of dynBufgByInst.entries()) {
          const bInst = instMap.get(bName);
          const rec = bInst?.placed ? clkcInfo.sites.get(bInst.site) : null;
          if (!rec || rec.idx < 0) {
            unknown.set(`BUFGMUX ${bName}: missing CLKC site index`, 1);
            continue;
          }
          if (!info.sInv) bits.add(`${clkcF0 + 28},${1039 - rec.idx}`);
          if (info.initHigh) bits.add(`${clkcF0 + 27},${1039 - (16 + rec.idx)}`);
          if (info.asyncSel) bits.add(`${clkcF0 + 26},${1039 - rec.idx}`);
        }
      }
      const fdri = emptyFdri(baseDev).slice();
      for (const x of bits) {
        const [f, b] = x.split(',').map(Number);
        fdri[f * FRAME_WORDS + (b >> 4)] ^= 1 << (15 - (b & 15));
      }
      const again = bramRewrites(design, io.device(), baseDev, fdri);
      for (const u of again.unknown) unknown.set(u, (unknown.get(u) || 0) + 1);
      for (const [i, m] of again.clears) fdri[i] &= ~m;
      if (unknown.size) {
        throw new SE(
          `${unknown.size} feature(s) of the design are not in the bit database: no bitstream`,
          [...unknown.keys()].slice(0, 50),
        );
      }
      const bytes = writeBit6({
        fdri,
        rewrites: again.rewrites,
        name: `${top}.ncd;UserID=0xFFFFFFFF`,
        part: cfg.targetPart,
        crc: true,
        startupClk: sc,
        device: outDev,
      });
      return { bytes };
    },
  };

  const finishS6Seed = (seed, routedJson, placed, candLogs) => {
    const candFiles = new Map(synthFiles);
    const candIo = {
      log: l => candLogs.push(String(l)),
      device: getDevice,
      bitDb: getBitDb,
      write: (name, data) => {
        const buf = Buffer.isBuffer(data) || data instanceof Uint8Array
          ? Buffer.from(data)
          : Buffer.from(String(data), 'utf8');
        candFiles.set(name, buf);
        return name;
      },
      read: name => (candFiles.has(name) ? candFiles.get(name).toString('utf8') : null),
    };
    const routed = routeDeferredS6(routedDesignS6(routedJson, deferTri(placed), device));
    const xdlText = writeXdl(routed);
    const chk = checkRoutingS6(parseXdl(xdlText), device);
    // Silinx assumes one route-through per site. An OLOGIC2 has two
    // independent paths. Permit only that exact pair, retaining all of
    // its reachability, node ownership and route-through config checks.
    const allowed = new Set();
    if (!chk.ok && hasTri) {
      const uses = new Map(), res = routingResources(device);
      for (const n of routed.nets) for (const p of n.pips) {
        const k = device.tile(p.tile), i = device.findPip(k, p.from, p.to);
        const tp = device.templates[device.tileTemplate[k]];
        if (!(tp.flags[i] & PIP_ROUTETHRU)) continue;
        const rt = res.rtPins[tp.rt[i]];
        if (rt?.type !== 'OLOGIC2') continue;
        const site = routeThruSite(device, res, k, i);
        if (!uses.has(site)) uses.set(site, []);
        uses.get(site).push({net: n.name, path: rt.from + '-' + rt.to});
      }
      for (const [site, pair] of uses) {
        if (pair.map(u => u.path).sort().join() === 'D1-OQ,T1-TQ') {
          allowed.add(`${site}: the route-throughs of ${pair[0].net} and ${pair[1].net}`);
        }
      }
    }
    const errors = chk.problems.filter(e => !allowed.has(e));
    if (errors.length) throw new Error(`routing check failed: ${errors.slice(0, 5).join('; ')}`);
    candIo.write('open/routed.xdl', xdlText);
    const pips = routed.nets.reduce((n, x) => n + x.pips.length, 0);
    const candReport = {
      files: { routed: 'open/routed.xdl' },
      map: mapReport,
      par: { routed: true, unroutedSignals: 0, nets: routed.nets.length, pips, done: true, engine: 'nextpnr' },
    };
    const repMod = mountFlowReports({
      io: candIo,
      spec: {
        top: cfg.top,
        part: silinxPart,
        device: cfg.device,
        pkg: cfg.pkg,
        family: 'spartan6',
        startupClk: cfg.startupClk,
      },
      log: candIo.log,
      report: candReport,
      reports: s6ReportsSpec,
      StepError,
      routedOrEarlier: () => {},
      routedText: () => xdlText,
      netlistText: () => sortedText,
      top: cfg.top,
      constraints: () => ucfModel,
    });
    repMod.runTiming();
    candReport.bit = repMod.bitfile(`${cfg.top}.bit`, cfg.startupClk);
    return verifyCandidate({
      seed,
      xdlText,
      bitBytes: candFiles.get(`${cfg.top}.bit`) || null,
      timingObj: candReport.timing || null,
      timingText: candFiles.get('open/timing.txt')?.toString('utf8') || '',
      candLogs,
      pips,
      mapReport,
    });
  };

  if (pnrWorkerCount > 1) {
    // Run nextpnr S6 placement & routing across parallel worker threads sharing the
    // unpacked chipdb via SharedArrayBuffer, then finish timing/bitgen deterministically.
    const chipdbSab = new SharedArrayBuffer(chipdb.byteLength);
    new Uint8Array(chipdbSab).set(chipdb);
    const netlistInJson = JSON.stringify(netlistIn);
    const sitePlaceInJson = JSON.stringify(getSitePlaceInput());
    const queue = [...seedList];
    const resultsBySeed = new Map();

    const runS6Worker = () => new Promise((resolve, reject) => {
      const w = new Worker(cfg.workerPath, {
        workerData: {
          mode: 'spartan6',
          cfg,
          partNoSpeed,
          chipdbSab,
        },
      });
      let pending = null;
      const sendNext = () => {
        if (!queue.length) { w.postMessage({ done: true }); return; }
        const seed = queue.shift();
        const candLogs = [];
        pending = { seed, candLogs, phase: 'place', usedFallback: forceSitePlace };
        w.postMessage({
          phase: 'place',
          seed,
          args: placeArgsFor(seed),
          inputJson: forceSitePlace ? sitePlaceInJson : netlistInJson,
        });
      };
      w.on('message', msg => {
        if (msg.ready) { sendNext(); return; }
        if (!pending) return;
        const { seed, candLogs } = pending;
        if (msg.phase === 'place') {
          if (msg.error) {
            if (!pending.usedFallback) {
              candLogs.push(`nextpnr packing failed (${msg.error}); retrying with Silinx site placement`);
              pending.usedFallback = true;
              w.postMessage({ phase: 'place', seed, args: placeArgsFor(seed), inputJson: sitePlaceInJson });
              return;
            }
            resultsBySeed.set(seed, {
              seed, checkedOk: false, errors: [msg.error],
              timingMet: false, minPeriodNs: null, maxFreqMHz: null, worstSlackNs: null, pips: 0, logs: candLogs,
            });
            pending = null;
            sendNext();
            return;
          }
          try {
            const placedJson = JSON.parse(msg.outJson);
            if (!pending.usedFallback) {
              const differ = samePacking(placedJson, phys);
              if (differ.length) {
                candLogs.push(`nextpnr packing differed in ${differ.length} site(s); falling back to Silinx site placement`);
                pending.usedFallback = true;
                w.postMessage({ phase: 'place', seed, args: placeArgsFor(seed), inputJson: sitePlaceInJson });
                return;
              }
            }
            const placement = relocateLx4Placement(placementOf(placedJson, phys, device));
            const placed = placedXdlS6(nl, packed, phys, placement, { part: silinxPart, name: cfg.top, device });
            pending.placed = placed;
            pending.phase = 'route';
            const routeIn = siteNetlist(deferTri(placed), { top: cfg.top, generalOk: generalOkOf(placement.site), chains: [], device });
            w.postMessage({ phase: 'route', seed, args: routeArgsFor(seed), inputJson: JSON.stringify(routeIn) });
          } catch (e) {
            resultsBySeed.set(seed, {
              seed, checkedOk: false, errors: [e?.message ?? String(e)],
              timingMet: false, minPeriodNs: null, maxFreqMHz: null, worstSlackNs: null, pips: 0, logs: candLogs,
            });
            pending = null;
            sendNext();
          }
        } else if (msg.phase === 'route') {
          if (msg.error) {
            resultsBySeed.set(seed, {
              seed, checkedOk: false, errors: [msg.error],
              timingMet: false, minPeriodNs: null, maxFreqMHz: null, worstSlackNs: null, pips: 0, logs: candLogs,
            });
          } else {
            try {
              const routedJson = JSON.parse(msg.outJson);
              const cand = finishS6Seed(seed, routedJson, pending.placed, candLogs);
              resultsBySeed.set(seed, cand);
            } catch (e) {
              const m = e?.message ?? String(e);
              const d = Array.isArray(e?.list) && e.list.length ? ` (${e.list.slice(0, 3).join('; ')})` : '';
              resultsBySeed.set(seed, {
                seed, checkedOk: false, errors: [`${m}${d}`],
                timingMet: false, minPeriodNs: null, maxFreqMHz: null, worstSlackNs: null, pips: 0, logs: candLogs,
              });
            }
          }
          pending = null;
          sendNext();
        }
      });
      w.on('error', reject);
      w.on('exit', code => {
        if (code !== 0) reject(new Error(`S6 worker exited with code ${code}`));
        else resolve();
      });
    });

    await Promise.all(Array.from({ length: pnrWorkerCount }, () => runS6Worker()));
    for (const seed of seedList) {
      const cand = resultsBySeed.get(seed);
      candidates.push(cand);
      if (!cand.checkedOk && !cand.bit) {
        logGlobal(`Seed ${seed}: FAILED (${cand.errors.join('; ')})`);
      } else {
        logGlobal(
          `Seed ${seed}: ${cand.checkedOk ? 'CHECKED' : 'REJECTED'} ` +
          `timing_met=${cand.timingMet} minPeriod=${cand.minPeriodNs ?? 'n/a'} ns ` +
          `fmax=${cand.maxFreqMHz ?? 'n/a'} MHz pips=${cand.pips}` +
          (cand.errors.length ? ` errors=[${cand.errors.join('; ')}]` : '')
        );
      }
    }
  } else {
    for (const seed of seedList) {
      const candLogs = [];
      try {
        let placedRun;
        if (forceSitePlace) {
          placedRun = await runNextpnrS6('placement', placeArgsFor(seed), getSitePlaceInput());
        } else {
          try {
            placedRun = await runNextpnrS6('packing', placeArgsFor(seed), netlistIn);
            const differ = samePacking(placedRun.json, phys);
            if (differ.length) {
              candLogs.push(`nextpnr packing differed in ${differ.length} site(s); falling back to Silinx site placement`);
              placedRun = await runNextpnrS6('placement', placeArgsFor(seed), getSitePlaceInput());
            }
          } catch (packErr) {
            candLogs.push(`nextpnr packing failed (${packErr?.message ?? packErr}); retrying with Silinx site placement`);
            placedRun = await runNextpnrS6('placement', placeArgsFor(seed), getSitePlaceInput());
          }
        }
        const placement = relocateLx4Placement(placementOf(placedRun.json, phys, device));
        const placed = placedXdlS6(nl, packed, phys, placement, { part: silinxPart, name: cfg.top, device });
        const routedRun = await runNextpnrS6(
          'routing',
          routeArgsFor(seed),
          siteNetlist(deferTri(placed), { top: cfg.top, generalOk: generalOkOf(placement.site), chains: [], device }),
        );
        const cand = finishS6Seed(seed, routedRun.json, placed, candLogs);
        candidates.push(cand);
        logGlobal(
          `Seed ${seed}: ${cand.checkedOk ? 'CHECKED' : 'REJECTED'} ` +
          `timing_met=${cand.timingMet} minPeriod=${cand.minPeriodNs ?? 'n/a'} ns ` +
          `fmax=${cand.maxFreqMHz ?? 'n/a'} MHz pips=${cand.pips}` +
          (cand.errors.length ? ` errors=[${cand.errors.join('; ')}]` : '')
        );
      } catch (e) {
        const msg = e?.message ?? String(e);
        const details = Array.isArray(e?.list) && e.list.length ? ` (${e.list.slice(0, 3).join('; ')})` : '';
        logGlobal(`Seed ${seed}: FAILED (${msg}${details})`);
        candidates.push({
          seed,
          checkedOk: false,
          errors: [`${msg}${details}`],
          timingMet: false,
          minPeriodNs: null,
          maxFreqMHz: null,
          worstSlackNs: null,
          pips: 0,
          logs: candLogs,
        });
      }
    }
  }
}

timingsMs.pnr_total = +(performance.now() - tPnr0).toFixed(1);
timingsMs.total = +(performance.now() - tNodeStart).toFixed(1);

const passing = candidates.filter(c => c.checkedOk);
let best = null;
for (const c of passing) {
  if (isBetterCandidate(c, best)) best = c;
}

const seedSummary = candidates.map(c => ({
  seed: c.seed,
  checked_ok: c.checkedOk,
  timing_met: c.timingMet,
  min_period_ns: c.minPeriodNs,
  max_freq_mhz: c.maxFreqMHz,
  worst_slack_ns: c.worstSlackNs,
  pips: c.pips,
  ...(c.errors.length ? { errors: c.errors } : {}),
}));

if (!best) {
  const failed = candidates.find(c => c.errors?.length);
  const firstErrs = failed?.errors || ['All candidate seeds failed'];
  if (triPads.size && failed) {
    const pads = [...triPads.keys()].map(p => `${p} (${requestedPins[p]?.pin || assignedLocByPort[p]})`);
    const logs = failed.logs || [];
    const idx = logs.findIndex(l => l.startsWith('ERROR:Silinx - '));
    const details = idx < 0 ? [] : logs.slice(idx + 1, idx + 4).filter(l => l.startsWith('  '));
    firstErrs[0] = `Tri-state pins ${pads.join(', ')}: ${[firstErrs[0], ...details].join('; ')}`;
  }
  failCheck(firstErrs, ucfReport, { seedSearch: { requested_seeds: requestedSeeds, candidates: seedSummary } });
}

// Write winning candidate artifacts to cfg.workDir.
const written = {};
const writeFinal = (rel, data) => {
  const dst = path.join(cfg.workDir, rel);
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  fs.writeFileSync(dst, data);
  written[rel] = Buffer.isBuffer(data) ? data.length : Buffer.byteLength(String(data), 'utf8');
};
writeFinal('open/routed.xdl', best.xdlText);
writeFinal('open/timing.txt', best.timingText);
writeFinal(`${cfg.top}.bit`, best.bitBytes);

// Append winner's detailed logs to output for diagnostics.
logGlobal(`=== SELECTED BEST CHECKED SEED: ${best.seed} (timing_met=${best.timingMet}, minPeriod=${best.minPeriodNs ?? 'n/a'} ns, fmax=${best.maxFreqMHz ?? 'n/a'} MHz, pips=${best.pips}) ===`);
for (const ln of best.logs) logLines.push(`[seed ${best.seed}] ${ln}`);

const baseline = passing[0];
const periodImprovementPct = (
  baseline?.minPeriodNs && best.minPeriodNs && baseline.minPeriodNs > 0
    ? +(((baseline.minPeriodNs - best.minPeriodNs) / baseline.minPeriodNs) * 100).toFixed(3)
    : 0
);
const fmaxGainPct = (
  baseline?.maxFreqMHz && best.maxFreqMHz && baseline.maxFreqMHz > 0
    ? +(((best.maxFreqMHz - baseline.maxFreqMHz) / baseline.maxFreqMHz) * 100).toFixed(3)
    : 0
);

const summary = {
  ok: true,
  checkErrors: [],
  ucfReport,
  timing: {
    met: best.timingMet,
    timing_errors: best.timingErrors,
    min_period_ns: best.minPeriodNs,
    max_freq_mhz: best.maxFreqMHz,
    worst_slack_ns: best.worstSlackNs,
    clocks: best.timingObj?.clocks || [],
    constraints: best.timingObj?.constraints || [],
  },
  utilization: best.utilization,
  seedSearch: {
    requested_seeds: requestedSeeds,
    tried_seeds: candidates.length,
    checked_passing_seeds: passing.length,
    selected_seed: best.seed,
    baseline_seed: baseline?.seed ?? null,
    baseline_min_period_ns: baseline?.minPeriodNs ?? null,
    best_min_period_ns: best.minPeriodNs,
    baseline_max_freq_mhz: baseline?.maxFreqMHz ?? null,
    best_max_freq_mhz: best.maxFreqMHz,
    baseline_pips: baseline?.pips ?? null,
    best_pips: best.pips,
    period_improvement_pct: periodImprovementPct,
    fmax_gain_pct: fmaxGainPct,
    candidates: seedSummary,
  },
  written,
  bit: best.bit,
  timingsMs,
  yosysBackend: cfg.nativeYosys ? 'native' : 'wasm',
  pnrWorkers: pnrWorkerCount,
  logLines,
};
fs.writeFileSync(cfg.summaryPath, JSON.stringify(summary, null, 2));
"""

WORKER_MJS = r"""
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { parentPort, workerData } from 'node:worker_threads';

const { mode, cfg } = workerData;
const pkgRoot = path.join(cfg.toolchain, 'node_modules', 'silinx-fpga');
const imp = rel => import(pathToFileURL(path.join(pkgRoot, rel)).href);

if (mode === 'spartan6') {
  const api = await imp('src/node.js');
  const np6 = api.nextpnrS6Node();
  const chipdb = new Uint8Array(workerData.chipdbSab);
  const { partNoSpeed } = workerData;
  parentPort.on('message', async msg => {
    if (msg.done) { process.exit(0); return; }
    const lines = [];
    try {
      const files = await np6.run(
        ['--device', partNoSpeed, '--chipdb', 'chipdb.bin', '--json', 'design.json', '--write', 'out.json', ...msg.args],
        { 'design.json': msg.inputJson, 'chipdb.bin': chipdb },
        l => lines.push(l),
      );
      const out = files?.['out.json'];
      if (!out) {
        parentPort.postMessage({ phase: msg.phase, seed: msg.seed, error: `nextpnr ${msg.phase} wrote no design` });
      } else {
        const outJson = typeof out === 'string' ? out : new TextDecoder().decode(out);
        parentPort.postMessage({ phase: msg.phase, seed: msg.seed, outJson });
      }
    } catch (e) {
      const errs = lines.filter(l => /^ERROR:/.test(l)).slice(0, 5);
      parentPort.postMessage({
        phase: msg.phase,
        seed: msg.seed,
        error: `nextpnr ${msg.phase} failed: ${e?.message ?? 'error'}${errs.length ? ` (${errs.join('; ')})` : ''}`,
      });
    }
  });
  parentPort.postMessage({ ready: true });
} else {
  const [api, s3eBit, deviceMod, bitgenMod] = await Promise.all([
    imp('src/node.js'),
    imp('src/fpga/bitstream.js'),
    imp('src/fpga/device.js'),
    imp('src/fpga/bitgen.js'),
  ]);
  const { runFlow, loadDeviceCache, loadDb, nextpnrNode } = api;
  const { readBit } = s3eBit;
  const { loadDevice } = deviceMod;
  const { bitgen } = bitgenMod;
  const { silinxPart, graphPath, unpackedDevicePath, ucf, sources, synthFileEntries } = workerData;
  const device = unpackedDevicePath
    ? loadDevice(JSON.parse(fs.readFileSync(unpackedDevicePath, 'utf8')))
    : loadDeviceCache(graphPath);
  const rawBdb = loadDb(`${cfg.device}${cfg.pkg}`, { graph: device });
  const bdb = (() => {
    const u = cfg.unbondedPads;
    if (!u || !Object.keys(u).length) return rawBdb;
    const pads = { ...(rawBdb.pads || {}) };
    const padFeats = { ...(rawBdb.padFeats || {}) };
    for (const [site, info] of Object.entries(u)) {
      if (!pads[site]) pads[site] = [info.tile, info.idx];
      if (!padFeats[site]) padFeats[site] = info.feats;
    }
    return { ...rawBdb, pads, padFeats };
  })();
  const chipdb = new Uint8Array(workerData.chipdbSab);
  const rawNp = nextpnrNode();
  const npWrap = {
    chipdb: async () => chipdb,
    run: (args, files, onLine) => {
      const aug = [...args];
      let f = files;
      if (aug.includes('--freq') && !aug.includes('--router2-tmg-ripup')) aug.push('--router2-tmg-ripup');
      if (cfg.unbondedPads && Object.keys(cfg.unbondedPads).length && typeof f?.['design.json'] === 'string') {
        const j = JSON.parse(f['design.json']);
        let touched = false;
        for (const mod of Object.values(j.modules || {})) {
          for (const [cname, c] of Object.entries(mod.cells || {})) {
            const loc = c.attributes?.LOC ? String(c.attributes.LOC).toUpperCase() : null;
            if (!loc || !Object.hasOwn(cfg.unbondedPads, loc)) continue;
            const info = cfg.unbondedPads[loc];
            if (info.ibuf && !/^IBUFG?$/.test(c.type)) {
              throw new Error(`Pin '${loc}' (${cname}, ${c.type}) is an input-only IBUF site`);
            }
            delete c.attributes.LOC;
            c.attributes.BEL = info.bel;
            touched = true;
          }
        }
        if (touched) f = { ...f, 'design.json': JSON.stringify(j) };
      }
      return rawNp.run(aug, f, onLine);
    },
  };
  parentPort.on('message', async msg => {
    if (msg.done) { process.exit(0); return; }
    const seed = msg.seed;
    const candFiles = new Map(synthFileEntries.map(([k, v]) => [k, Buffer.from(v, 'utf8')]));
    const candLogs = [];
    const candIo = {
      log: l => candLogs.push(String(l)),
      sources: () => sources,
      ucf,
      ucfName: path.basename(cfg.ucf),
      device: () => device,
      bitDb: () => bdb,
      yosys: () => { throw new Error('unexpected yosys in worker'); },
      nextpnr: { spartan3e: npWrap },
      write: (name, data) => {
        const buf = Buffer.isBuffer(data) || data instanceof Uint8Array
          ? Buffer.from(data)
          : Buffer.from(String(data), 'utf8');
        candFiles.set(name, buf);
        return name;
      },
      read: name => (candFiles.has(name) ? candFiles.get(name).toString('utf8') : null),
      save: () => {},
    };
    try {
      const res = await runFlow({
        top: cfg.top,
        part: silinxPart,
        device: cfg.device,
        pkg: cfg.pkg,
        family: 'spartan3e',
        synthEffort: cfg.effort,
        synthGoal: cfg.optGoal,
        startupClk: cfg.startupClk,
        seed,
        placements: 1,
        steps: ['translate', 'map', 'par', 'trce', 'bitgen'],
      }, candIo);
      if (!res?.ok) {
        parentPort.postMessage({ seed, error: res?.error || 'Spartan-3E flow failed', logs: candLogs });
        return;
      }
      const xdlText = candFiles.get('open/routed.xdl')?.toString('utf8') || '';
      const bitBuf = candFiles.get(`${cfg.top}.bit`) || null;
      let repackedBytes = null;
      if (cfg.pinMap && bitBuf) {
        const packed = bitgen(xdlText, bdb, {
          name: cfg.top + '.ncd', crc: true, startupClk: cfg.startupClk, part: cfg.targetPart,
        });
        const a = readBit(bitBuf).frames, b = readBit(packed.bytes).frames;
        if (packed.unknown.length || !a.length || a.length !== b.length || a.some((v, i) => v !== b[i])) {
          parentPort.postMessage({ seed, error: 'Package-specific Spartan-3E image changed the reference frames', logs: candLogs });
          return;
        }
        repackedBytes = Uint8Array.from(packed.bytes);
      }
      parentPort.postMessage({
        seed,
        xdlText,
        bitBytes: bitBuf ? Uint8Array.from(bitBuf) : null,
        repackedBytes,
        timingObj: res.report?.timing || null,
        timingText: candFiles.get('open/timing.txt')?.toString('utf8') || '',
        pips: res.report?.par?.pips ?? 0,
        mapReport: res.report?.map || null,
        logs: candLogs,
      });
    } catch (e) {
      parentPort.postMessage({ seed, error: e?.message ?? String(e), logs: candLogs });
    }
  });
  parentPort.postMessage({ ready: true });
}
"""


class Refused(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_supported_parts() -> dict[str, tuple[str, str, str, str, str]]:
    """Load exact supported parts from lib/open_spartan.tsv.

    Returns map: EXACT_PART_UPPER -> (base_device, family, device_lower, pkg_lower, speed_lower)
    """
    if not PARTS_TSV.is_file():
        raise Refused(f"Supported parts table not found: {PARTS_TSV}")
    data = PARTS_TSV.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != "9433b4354eb61bd73d0eea144e7a312e2d65657caa9b892ea65fd3cea721ab11":
        raise Refused("Unexpected Spartan parts table")
    parts: dict[str, tuple[str, str, str, str, str]] = {}
    with PARTS_TSV.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        if reader.fieldnames != ["device", "part"]:
            raise Refused(
                f"Invalid header in {PARTS_TSV}: expected ['device', 'part'], got {reader.fieldnames}"
            )
        for row in reader:
            base = (row.get("device") or "").strip().upper()
            exact = (row.get("part") or "").strip().upper()
            if not base or not exact:
                continue
            m = PART_RE.fullmatch(exact)
            if not m or m.group(1) != base:
                raise Refused(f"Malformed row in {PARTS_TSV}: device={base!r}, part={exact!r}")
            family = "spartan3e" if base[2:].startswith("3S") else "spartan6"
            parts[exact] = (base, family, m.group(1).lower(), m.group(2).lower(), m.group(3).lower())
    if not parts:
        raise Refused(f"No supported parts listed in {PARTS_TSV}")
    return parts


def resolve_device(raw: str) -> tuple[str, str, str, str, str, str]:
    """Strictly resolve an exact part code against lib/open_spartan.tsv."""
    parts = load_supported_parts()
    key = raw.strip().upper()
    if key not in parts:
        supported = ", ".join(sorted(parts))
        raise Refused(
            f"Unsupported or non-exact target device '{raw}'. "
            f"Supported exact part codes: {supported}"
        )
    base, family, dev_l, pkg_l, speed_l = parts[key]
    return key, base, family, dev_l, pkg_l, speed_l


DERIVED_ROUTER_DEVICE: dict[str, str] = {
    "xc6slx4": "xc6slx9",
}


def load_unbonded_pads(family: str, router_dev_l: str) -> dict[str, object] | None:
    """Load Project-Combine-verified unbonded-pad descriptors for a die, if any."""
    gz_path = PARTS_TSV.with_name("open_spartan_unbonded.json.gz")
    if not gz_path.is_file():
        raise Refused(f"Missing Spartan unbonded pad table: {gz_path}")
    raw_gz = gz_path.read_bytes()
    if hashlib.sha256(raw_gz).hexdigest() != "4de7972eb8f2d9209e18b76f0b838ef8de870383662821594783fc7305b472f0":
        raise Refused("Unexpected Spartan unbonded pad table")
    db = json.loads(gzip.decompress(raw_gz).decode("utf-8"))
    fam_map = db.get(family) or {}
    die_map = fam_map.get(router_dev_l)
    return die_map if die_map else None


def package_mapping(device, pkg):
    """Return all audited IOB sites for the exact package and its reference router package."""
    file = PARTS_TSV.with_name("open_spartan_pins.tsv")
    if not file.is_file():
        raise Refused("Missing Spartan bond table")
    data = file.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != "dfa55865dc4181a81d75b5b765c27fe33d7eabe6b87ee62faf96ac416690efde":
        raise Refused("Unexpected Spartan bond table")
    for line in data.decode("ascii").splitlines()[1:]:
        model, package, reference, total, entries = line.split("\t")
        if (device, pkg.upper()) != (model, package):
            continue
        pins = {}
        for entry in entries.split(","):
            pin, site, pad = entry.split(":")
            pins[pin] = {"site": site, "router_pin": pad}
        return reference.lower(), int(total), pins
    if device.startswith("XA"):
        raise Refused(f"Missing Spartan bonds for {device} {pkg}")
    return pkg, None, None


def resolve_startup_clk(raw: str) -> str:
    key = raw.strip().lower()
    if key not in STARTUP_CLK_CANONICAL:
        raise Refused(
            f"Invalid --startup-clk '{raw}'. Choose one of: Cclk, JtagClk, UserClk"
        )
    return STARTUP_CLK_CANONICAL[key]


def check_toolchain(toolchain: Path) -> dict[str, str]:
    pkg_json = toolchain / "node_modules" / "silinx-fpga" / "package.json"
    if not pkg_json.is_file():
        raise Refused(
            f"silinx-fpga not found under {toolchain}. "
            "Run: python scripts/setup_spartan.py --prefix <dir>"
        )
    pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
    deps = pkg.get("dependencies", {})
    versions = {
        "silinx-fpga": str(pkg.get("version", "unknown")),
        "@silinx/nextpnr-himbaechel-spartan3e": str(
            deps.get("@silinx/nextpnr-himbaechel-spartan3e", "unknown")
        ),
        "@silinx/nextpnr-himbaechel-spartan6": str(
            deps.get("@silinx/nextpnr-himbaechel-spartan6", "unknown")
        ),
        "@yowasp/yosys": str(deps.get("@yowasp/yosys", "unknown")),
    }
    stamp = toolchain / "spartan-toolchain.json"
    if stamp.is_file():
        try:
            meta = json.loads(stamp.read_text(encoding="utf-8"))
            if "silinx_commit" in meta:
                versions["silinx_commit"] = str(meta["silinx_commit"])
        except (OSError, json.JSONDecodeError):
            pass
    return versions


def node_flags(node_exe: str) -> list[str]:
    probe = subprocess.run(
        [node_exe, "--experimental-wasm-exnref", "-e", "process.exit(0)"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    return ["--experimental-wasm-exnref"] if probe.returncode == 0 else []


def parse_xilinx_bit_header(raw: bytes) -> tuple[dict[str, str], int]:
    """Parse standard Xilinx .bit TLV header fields (a, b, c, d, e) independently."""
    if len(raw) < 16 or raw[0:2] != b"\x00\x09":
        raise Refused("Invalid Xilinx .bit magic header")
    idx = 2 + int.from_bytes(raw[0:2], "big")
    if idx + 2 > len(raw) or raw[idx : idx + 2] != b"\x00\x01":
        raise Refused("Truncated or malformed Xilinx .bit header prefix")
    idx += 2
    fields: dict[str, str] = {}
    payload_offset = -1
    while idx < len(raw):
        tag = chr(raw[idx])
        idx += 1
        if tag == "e":
            if idx + 4 > len(raw):
                raise Refused("Truncated .bit payload length")
            payload_len = int.from_bytes(raw[idx : idx + 4], "big")
            fields["e_len"] = str(payload_len)
            payload_offset = idx + 4
            break
        if tag not in ("a", "b", "c", "d") or idx + 2 > len(raw):
            raise Refused(f"Unexpected .bit header tag {tag!r}")
        flen = int.from_bytes(raw[idx : idx + 2], "big")
        idx += 2
        val = raw[idx : idx + flen].rstrip(b"\x00").decode("ascii", errors="replace")
        fields[tag] = val
        idx += flen
    if payload_offset < 0:
        raise Refused("Missing 'e' payload section in .bit header")
    actual_payload = len(raw) - payload_offset
    if actual_payload != int(fields["e_len"]):
        raise Refused(
            f"Bitstream payload length mismatch: header says {fields['e_len']} bytes, "
            f"actual payload is {actual_payload} bytes"
        )
    return fields, payload_offset


def expected_header_prefix(family: str, device_lower: str, pkg_lower: str) -> str:
    # Xilinx .bit header field 'b': e.g. '3s250ecp132' for S3E, '6slx16csg324' / '6slx9tqg144' for S6.
    short_dev = device_lower[2:] if device_lower.startswith("xc") else device_lower
    return f"{short_dev}{pkg_lower}"


def check_timing_met(
    timing_obj: dict[str, object] | None,
    log_lines: list[str],
    timing_text: str,
    seq_cells: int,
    clock_count: int,
) -> bool:
    if timing_obj is not None and isinstance(timing_obj.get("met"), bool):
        if not timing_obj["met"] or int(timing_obj.get("timing_errors", 0) or 0) != 0:
            return False
    combined = "\n".join(log_lines) + "\n" + timing_text
    if re.search(r"constraint PERIOD .+?: NOT met", combined, re.IGNORECASE):
        return False
    if timing_obj is not None and timing_obj.get("met") is True:
        return True
    if "All constraints were met." in combined:
        return True
    if re.search(r"constraint PERIOD .+?: met\b", combined):
        return True
    if seq_cells == 0 and clock_count == 0:
        return True
    return False


def resolve_native_yosys(raw: str | None) -> str | None:
    """Resolve native Yosys executable if available (None -> use @yowasp/yosys WASM)."""
    if raw is not None:
        v = raw.strip()
        if v.lower() in ("wasm", "none", ""):
            return None
        if v.lower() != "auto":
            p = Path(v)
            if p.is_file():
                return str(p.resolve())
            found = shutil.which(v)
            if found:
                return found
            raise Refused(f"Native Yosys executable not found: {raw}")
    env_yosys = os.environ.get("FPGAFLOW_YOSYS")
    if env_yosys and Path(env_yosys).is_file():
        return str(Path(env_yosys).resolve())
    for cand in (
        ROOT.parent.parent / "toolchain" / "bin" / "fpgaflow-synth.exe",
        ROOT.parent.parent / "toolchain" / "bin" / "fpgaflow-synth",
        ROOT / "toolchain" / "bin" / "fpgaflow-synth.exe",
        ROOT / "toolchain" / "bin" / "fpgaflow-synth",
    ):
        if cand.is_file():
            return str(cand.resolve())
    for name in ("fpgaflow-synth", "yosys"):
        found = shutil.which(name)
        if found:
            return found
    return None


def private_cache_dir() -> Path | None:
    """A cache folder that only this user can change. Node runs code from it, so a shared folder is no option."""
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        return Path(local) / "LogicRook" / "spartan-cache" if local else None
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    folder = base / "logicrook" / "spartan"
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = folder.lstat()
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        return None
    return folder


def resolve_cache_dir(raw: str | None, toolchain: Path) -> Path | None:
    if raw is not None:
        if raw.strip().lower() in ("none", "off", ""):
            return None
        p = Path(raw).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p
    for cand in (
        toolchain / ".cache" / "lr-v1",
        private_cache_dir(),
    ):
        if cand is None:
            continue
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / f".probe_{os.getpid()}"
            probe.write_bytes(b"ok")
            probe.unlink(missing_ok=True)
            return cand
        except OSError:
            continue
    return None


def build(args: argparse.Namespace) -> int:
    exact_part, base_device, family, dev_l, pkg_l, speed_l = resolve_device(args.device)
    router_pkg, bond_count, pin_map = package_mapping(base_device, pkg_l)
    target_dev_l = "xc" + dev_l[2:]
    router_dev_l = DERIVED_ROUTER_DEVICE.get(target_dev_l, target_dev_l)
    unbonded_pads = load_unbonded_pads(family, router_dev_l) if pin_map else None
    target = expected_header_prefix(family, target_dev_l, pkg_l)
    if not NAME_RE.fullmatch(args.top):
        raise Refused(f"Invalid top module name: {args.top!r}")
    if args.seed < 1:
        raise Refused(f"--seed must be >= 1, got {args.seed}")
    if args.seeds < 0:
        raise Refused(f"--seeds must be >= 0 (0 = auto), got {args.seeds}")
    if args.jobs < 0:
        raise Refused(f"--jobs must be >= 0 (0 = auto), got {args.jobs}")
    startup_clk = resolve_startup_clk(args.startup_clk)

    toolchain = Path(args.toolchain).resolve()
    tool_versions = check_toolchain(toolchain)
    native_yosys = resolve_native_yosys(args.yosys)
    cache_dir = resolve_cache_dir(args.cache_dir, toolchain)
    auto_jobs = min(4, max(1, os.cpu_count() or 1))
    pnr_jobs = auto_jobs if args.jobs == 0 else min(4, args.jobs)
    yosys_jobs = auto_jobs if args.jobs == 0 else min(4, args.jobs)

    ucf = Path(args.ucf).resolve()
    if not ucf.is_file():
        raise Refused(f"UCF file not found: {ucf}")

    sources = [Path(s).resolve() for s in args.sources]
    if not sources:
        raise Refused("At least one Verilog source file is required")
    source_specs = []
    seen_names: set[str] = set()
    for idx, s in enumerate(sources):
        if not s.is_file():
            raise Refused(f"Source file not found: {s}")
        if s.suffix.lower() not in (".v", ".sv"):
            raise Refused(f"Only Verilog/SystemVerilog sources are supported, got {s.name}")
        if re.search(r'["\r\n]', str(s)):
            raise Refused(f"A quote or a line break in a path would end its name in the Yosys script. Rename {str(s)!r}")
        ext = s.suffix.lower()
        vname = s.name if re.fullmatch(r"\w[\w.-]*", s.name, re.A) else f"src{idx}{ext}"
        if vname.lower() in seen_names:
            vname = f"src{idx}_{vname}"
        seen_names.add(vname.lower())
        source_specs.append({"absPath": str(s), "virtualName": vname})

    node_exe = shutil.which(args.node)
    if not node_exe:
        raise Refused(f"Node.js executable not found: {args.node}")
    node_ver = subprocess.run(
        [node_exe, "-v"], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True
    ).stdout.strip()
    flags = node_flags(node_exe)

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    # Remove any stale design.bit / design.bin so a failed run never leaves old images behind.
    final_bit = out_dir / "design.bit"
    final_bin = out_dir / "design.bin"
    for stale in (final_bit, final_bin):
        if stale.exists():
            stale.unlink()

    with tempfile.TemporaryDirectory(prefix="open_exp_spartan_") as tmp_str:
        tmp = Path(tmp_str)
        work_dir = tmp / "work"
        work_dir.mkdir()
        silinx_cfg_dir = tmp / "silinx_cfg"
        silinx_cfg_dir.mkdir()
        runner_path = tmp / "runner.mjs"
        worker_path = tmp / "worker.mjs"
        cfg_path = tmp / "cfg.json"
        summary_path = tmp / "summary.json"
        runner_path.write_text(RUNNER_MJS, encoding="utf-8")
        worker_path.write_text(WORKER_MJS, encoding="utf-8")
        reads = [f'read_verilog -sv "{s.as_posix()}"' for s in sources]
        try:
            if open_tristate.floats(tmp, reads):
                if not native_yosys:
                    raise Refused("A source with a z literal needs a native Yosys. Supply it with --yosys")
                if open_tristate.resolve(native_yosys, tmp, reads, args.top, verilog=True) != reads:
                    source_specs = [{"absPath": str(tmp / "resolved.v"), "virtualName": "resolved.v"}]
        except ValueError as error:
            raise Refused(str(error)) from error
        cfg_path.write_text(
            json.dumps(
                {
                    "toolchain": str(toolchain),
                    "exactPart": exact_part,
                    "family": family,
                    "device": router_dev_l,
                    "targetDevice": target_dev_l,
                    "pkg": router_pkg,
                    "targetPkg": pkg_l,
                    "targetPart": target,
                    "pinMap": pin_map,
                    "unbondedPads": unbonded_pads,
                    "speed": speed_l,
                    "top": args.top,
                    "ucf": str(ucf),
                    "sources": source_specs,
                    "effort": args.effort,
                    "optGoal": args.opt_goal,
                    "startupClk": startup_clk,
                    "seed": args.seed,
                    "seeds": args.seeds,
                    "pnrJobs": pnr_jobs,
                    "yosysJobs": yosys_jobs,
                    "nativeYosys": native_yosys,
                    "cacheDir": str(cache_dir) if cache_dir else None,
                    "workerPath": str(worker_path),
                    "workDir": str(work_dir),
                    "summaryPath": str(summary_path),
                }
            ),
            encoding="utf-8",
        )

        # Hermetic environment: never read or write user's ~/.silinx directory.
        env = dict(os.environ)
        env.pop("NODE_OPTIONS", None)
        env.pop("NODE_PATH", None)
        env["SILINX_CONFIG_DIR"] = str(silinx_cfg_dir)
        if cache_dir is not None:
            v8_cache = cache_dir / "v8-compile-cache"
            v8_cache.mkdir(parents=True, exist_ok=True)
            env["NODE_COMPILE_CACHE"] = str(v8_cache)

        cmd = [node_exe, *flags, str(runner_path), str(cfg_path)]
        proc = subprocess.run(
            cmd,
            cwd=str(toolchain),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=args.timeout,
        )
        log_text = proc.stdout + ("\n--- STDERR ---\n" + proc.stderr if proc.stderr else "")
        (out_dir / "tools.log").write_text(log_text, encoding="utf-8")

        summary = None
        if summary_path.is_file():
            summary = json.loads(summary_path.read_text(encoding="utf-8"))

        if proc.returncode != 0 or not summary or not summary.get("ok"):
            check_errors = (summary or {}).get("checkErrors") or []
            if check_errors:
                raise Refused("; ".join(check_errors))
            raise Refused(
                f"silinx-fpga flow failed (exit {proc.returncode}). See {out_dir / 'tools.log'}"
            )

        built_bit = work_dir / f"{args.top}.bit"
        if not built_bit.is_file():
            raise Refused("silinx-fpga completed without writing a .bit file")

        raw = built_bit.read_bytes()
        hdr, payload_offset = parse_xilinx_bit_header(raw)
        if XILINX_SYNC_WORD not in raw[payload_offset : payload_offset + 512]:
            raise Refused("Generated .bit missing Xilinx sync word 0xAA995566")

        if hdr.get("b", "").lower() != target:
            raise Refused(
                f"Bitstream header part {hdr.get('b')!r} does not match expected target {target!r}"
            )

        bit_info = summary.get("bit") or {}
        crc_checks = bit_info.get("crcChecks") or []
        expected_id = EXPECTED_IDCODES.get(target_dev_l)
        if expected_id is not None and bit_info.get("idcode") != expected_id:
            raise Refused(
                f"Bitstream IDCODE {bit_info.get('idcode')} does not match expected "
                f"0x{expected_id:08x} for {target_dev_l}"
            )
        if not bit_info.get("crcEnabled"):
            raise Refused("Generated bitstream has CRC disabled")
        if bit_info.get("startupClk") != startup_clk:
            raise Refused(
                f"Bitstream startup clock {bit_info.get('startupClk')!r} != requested {startup_clk!r}"
            )
        min_crcs = 2 if family == "spartan6" else 1
        if len(crc_checks) < min_crcs:
            raise Refused(
                f"Bitstream readback reported {len(crc_checks)} CRC checks (expected >= {min_crcs})"
            )
        for chk in crc_checks:
            if chk.get("expected") != chk.get("computed"):
                raise Refused(f"Bitstream CRC mismatch: {chk}")
        if family == "spartan6" and bit_info.get("device") != target_dev_l:
            raise Refused(
                f"Spartan-6 bitstream IDCODE device {bit_info.get('device')!r} "
                f"does not match requested {target_dev_l!r}"
            )

        timing_src = work_dir / "open" / "timing.txt"
        timing_text = timing_src.read_text(encoding="utf-8") if timing_src.is_file() else ""
        ucf_report = summary.get("ucfReport") or {}
        timing_info = summary.get("timing") or {}
        timing_met = check_timing_met(
            timing_info,
            summary.get("logLines", []),
            timing_text,
            int(ucf_report.get("sequential_cells", 0)),
            len(ucf_report.get("clocks", [])),
        )

        for rel, dst_name in (
            ("open/routed.xdl", "routed.xdl"),
            ("open/timing.txt", "timing.txt"),
            (f"open/{args.top}.json", f"{args.top}.json"),
        ):
            src = work_dir / rel
            if src.is_file():
                shutil.copy2(src, out_dir / dst_name)

        cor_val = bit_info.get("cor")
        result = {
            "experimental": True,
            "verified_on_hardware": False,
            "device": base_device,
            "part": exact_part,
            "family": family,
            "top": args.top,
            "effort": args.effort,
            "opt_goal": args.opt_goal,
            "startup_clk": startup_clk,
            "node_version": node_ver,
            "node_flags": flags,
            "tool_versions": tool_versions,
            "sources": {s.name: sha256_file(s) for s in sources},
            "ucf": {"name": ucf.name, "sha256": sha256_file(ucf)},
            "ucf_check": {
                "port_bits": ucf_report.get("port_bits", 0),
                "assigned_pins": ucf_report.get("assigned_pins", 0),
                "valid_device_pads": ucf_report.get("valid_device_pads", 0),
                "sequential_cells": ucf_report.get("sequential_cells", 0),
                "clocks": ucf_report.get("clocks", []),
            },
            "timing_met": timing_met,
            "timing": timing_info,
            "utilization": summary.get("utilization") or {},
            "seed_search": summary.get("seedSearch") or {},
            "timings_ms": summary.get("timingsMs") or {},
            "yosys_backend": summary.get("yosysBackend", "wasm"),
            "pnr_workers": summary.get("pnrWorkers", 1),
            "exported": False,
            "bitstream_bytes": len(raw),
            "bitstream_header": hdr,
            "idcode": f"0x{bit_info['idcode']:08x}" if bit_info.get("idcode") is not None else None,
            "cor_register": (
                f"0x{cor_val:04x}" if family == "spartan6" else f"0x{cor_val:08x}"
            )
            if cor_val is not None
            else None,
            "crc_checks": crc_checks,
            "routed_xdl_bytes": (out_dir / "routed.xdl").stat().st_size
            if (out_dir / "routed.xdl").is_file()
            else 0,
        }

        if pin_map:
            report = ucf_report.get("requestedPins", {})
            if not report or len(report) != ucf_report.get("port_bits"):
                raise Refused("Missing package translation report")
            result["package_mapping"] = {
                "router_part": f"{router_dev_l}-{router_pkg}-{speed_l}".upper(),
                "bonded": bond_count,
                "available": len(pin_map),
                "ports": report,
            }
            shutil.copyfile(work_dir / "router.ucf", out_dir / "router.ucf")
        if not timing_met and not args.allow_timing_fail:
            (out_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            print(f"Timing not met for {exact_part}; design.bit withheld.", file=sys.stderr)
            return 3

        shutil.copy2(built_bit, final_bit)
        result["exported"] = True
        result["bitstream_file"] = "design.bit"
        result["bitstream_sha256"] = sha256_file(final_bit)
        if args.prom_bin:
            raw_bin = raw[payload_offset:]
            final_bin.write_bytes(raw_bin)
            result["prom_bin_file"] = "design.bin"
            result["prom_bin_bytes"] = len(raw_bin)
            result["prom_bin_sha256"] = sha256_file(final_bin)
        (out_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        ss = result["seed_search"]
        fmax_str = (
            f"{timing_info['max_freq_mhz']:.2f} MHz"
            if isinstance(timing_info.get("max_freq_mhz"), (int, float))
            else "n/a"
        )
        print(
            f"Exported {final_bit} ({len(raw)} bytes, part={exact_part}, "
            f"startup={startup_clk}, seed={ss.get('selected_seed')}/{ss.get('tried_seeds')}, "
            f"fmax={fmax_str}, crc_checks={len(crc_checks)}, timing_met={timing_met})"
        )
        return 0


def parse_cli(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build an experimental vendor-free Spartan-3E or Spartan-6 design.bit using silinx-fpga."
    )
    p.add_argument("--toolchain", required=True, help="Directory created by scripts/setup_spartan.py")
    p.add_argument(
        "--device",
        required=True,
        help="Exact target part code from lib/open_spartan.tsv (e.g. XC3S250E-CP132-4)",
    )
    p.add_argument(
        "--source",
        dest="sources",
        action="append",
        required=True,
        help="Verilog/SystemVerilog source file (pass multiple times for multi-file designs)",
    )
    p.add_argument("--top", required=True, help="Top module name")
    p.add_argument(
        "--ucf",
        "--constraints",
        dest="ucf",
        required=True,
        help="UCF pin/period constraint file",
    )
    p.add_argument(
        "--out",
        required=True,
        help="Output directory (design.bit exported here ONLY on success)",
    )
    p.add_argument(
        "--effort",
        choices=("normal", "high"),
        default="normal",
        help="Optimization effort (wires synthEffort and default seed count: normal=4, high=8)",
    )
    p.add_argument(
        "--opt-goal",
        choices=("speed", "area", "fast"),
        default="speed",
        help="Synthesis optimization goal (default: speed)",
    )
    p.add_argument(
        "--startup-clk",
        default="Cclk",
        help="Configuration startup clock: Cclk (default, PROM/flash), JtagClk, or UserClk",
    )
    p.add_argument(
        "--prom-bin",
        action="store_true",
        help="Also export header-stripped raw configuration binary <out>/design.bin on success",
    )
    p.add_argument("--seed", type=int, default=1, help="Deterministic starting PnR seed (default: 1)")
    p.add_argument(
        "--seeds",
        type=int,
        default=0,
        help="Number of deterministic PnR seeds to evaluate (0 = auto: 4 normal, 8 high, 1 combinational)",
    )
    p.add_argument("--node", default="node", help="Node.js binary name or path")
    p.add_argument(
        "--yosys",
        default="auto",
        help="Native Yosys executable path, 'auto' (default: native if found, else WASM), or 'wasm'",
    )
    p.add_argument(
        "--jobs",
        type=int,
        default=0,
        help="Max parallel workers for multi-seed PnR and native Yosys (0 = auto up to 4)",
    )
    p.add_argument(
        "--cache-dir",
        default=None,
        help="Directory for unpacked chipdb/device/V8 compile caches (default: <toolchain>/.cache/lr-v1, else a private folder of the user, or 'off')",
    )
    p.add_argument("--timeout", type=int, default=300, help="Subprocess timeout in seconds")
    p.add_argument(
        "--allow-timing-fail",
        action="store_true",
        help="Export design.bit even if timing constraints are not met",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        return build(parse_cli(argv))
    except Refused as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired:
        print("ERROR: silinx-fpga build timed out", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
