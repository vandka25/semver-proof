#!/usr/bin/env node
/*
 * Oracle corpus generator. Written and run BEFORE the resolver exists, so the
 * first run against the frozen corpus is a blind run.
 *
 * The oracle is node-semver, used only here, only during the build window.
 * The product and the test suite never import it and never need Node: the
 * suite reads the frozen JSON corpus this script writes.
 *
 * Usage:
 *   npm install semver@7.8.6   (anywhere; point NODE_PATH at it if needed)
 *   node tools/generate_oracle_corpus.js <seed> <output.json>
 *
 * The generator deliberately avoids the three documented divergences of this
 * tool (leading v, space between operator and version, numeric component
 * after a wildcard), so every disagreement is a real bug or a new finding.
 */
'use strict';
const fs = require('fs');
const semver = require('semver');

const seed = parseInt(process.argv[2] || '20261219', 10);
const outPath = process.argv[3] || 'tests/oracle_corpus.json';

// mulberry32: small deterministic PRNG, same corpus on every machine.
let state = seed >>> 0;
function rnd() {
  state = (state + 0x6d2b79f5) >>> 0;
  let t = state;
  t = Math.imul(t ^ (t >>> 15), t | 1);
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
function pick(arr) { return arr[Math.floor(rnd() * arr.length)]; }
function int(n) { return Math.floor(rnd() * n); }
function chance(p) { return rnd() < p; }

const PRE = ['alpha', 'beta', 'rc', 'dev', 'pre', 'x', '0', '1', '2', '11', 'a1', 'rc-1'];
function prerelease() {
  const n = 1 + int(3);
  const parts = [];
  for (let i = 0; i < n; i++) parts.push(pick(PRE));
  return parts.join('.');
}
function core(majorBias) {
  const major = majorBias !== undefined ? majorBias : pick([0, 0, 1, 1, 1, 2, 3, 5]);
  return [major, int(6), int(8)];
}
function version(majorBias) {
  const [a, b, c] = core(majorBias);
  let v = `${a}.${b}.${c}`;
  if (chance(0.38)) v += '-' + prerelease();
  if (chance(0.15)) v += '+' + pick(['build', '001', 'sha.5114f85', 'exp-42']);
  return v;
}
function partial() {
  const [a, b, c] = core();
  const shape = pick(['full', 'full', 'minor', 'major', 'xpatch', 'xminor', 'star']);
  if (shape === 'full') {
    let v = `${a}.${b}.${c}`;
    if (chance(0.3)) v += '-' + prerelease();
    if (chance(0.1)) v += '+build';
    return v;
  }
  if (shape === 'minor') return `${a}.${b}`;
  if (shape === 'major') return `${a}`;
  if (shape === 'xpatch') return `${a}.${b}.x`;
  if (shape === 'xminor') return `${a}.x`;
  return '*';
}
function simpleRange() {
  const kind = pick([
    'exact', 'primitive', 'primitive', 'caret', 'caret', 'tilde',
    'partial', 'xrange', 'hyphen', 'set', 'star',
  ]);
  if (kind === 'exact') return version();
  if (kind === 'primitive') return pick(['>', '>=', '<', '<=', '=']) + partial();
  if (kind === 'caret') return '^' + partial();
  if (kind === 'tilde') return '~' + partial();
  if (kind === 'partial') return partial();
  if (kind === 'xrange') {
    const [a, b] = core();
    return pick([`${a}.x`, `${a}.${b}.x`, `${a}.X`, `${a}.${b}.*`, 'x', 'x.x.x']);
  }
  if (kind === 'hyphen') return `${partial()} - ${partial()}`;
  if (kind === 'set') {
    const [a, b, c] = core();
    return `>=${a}.${b}.${c} <${a + 1 + int(2)}.0.0`;
  }
  return '*';
}
function range() {
  if (chance(0.22)) return simpleRange() + ' || ' + simpleRange();
  return simpleRange();
}
// Candidate near the range base, so boundary behaviour is exercised, not just
// far-away versions that every implementation gets right.
function candidateNear(r) {
  const m = r.match(/(\d+)\.(\d+)\.(\d+)/) || r.match(/(\d+)\.(\d+)/) || r.match(/(\d+)/);
  if (!m || chance(0.3)) return version();
  const a = Math.max(0, parseInt(m[1], 10) + pick([-1, 0, 0, 0, 1]));
  const b = Math.max(0, parseInt(m[2] || '0', 10) + pick([-1, 0, 0, 1]));
  const c = Math.max(0, parseInt(m[3] || '0', 10) + pick([-1, 0, 0, 1, 2]));
  let v = `${a}.${b}.${c}`;
  if (chance(0.4)) v += '-' + prerelease();
  if (chance(0.1)) v += '+b1';
  return v;
}

const satisfiesCases = [];
let guard = 0;
while (satisfiesCases.length < 6000 && guard++ < 200000) {
  const r = range();
  const v = candidateNear(r);
  const includePrerelease = chance(0.15);
  let expected;
  try {
    expected = semver.satisfies(v, r, { includePrerelease });
  } catch (e) {
    continue; // oracle rejects it; not a corpus case
  }
  satisfiesCases.push({ range: r, version: v, include_prerelease: includePrerelease, satisfies: expected });
}

const compareCases = [];
guard = 0;
while (compareCases.length < 1500 && guard++ < 100000) {
  const a = version();
  const b = chance(0.5) ? candidateNear(a) : version();
  compareCases.push({ a, b, compare: semver.compare(a, b) });
}

const resolveCases = [];
guard = 0;
while (resolveCases.length < 600 && guard++ < 100000) {
  const r = range();
  const candidates = [];
  for (let i = 0; i < 8; i++) {
    let v = candidateNear(r);
    v = v.split('+')[0]; // no build metadata: ties would be order-defined, not oracle-defined
    candidates.push(v);
  }
  const includePrerelease = chance(0.15);
  let expected;
  try {
    expected = semver.maxSatisfying(candidates, r, { includePrerelease });
  } catch (e) {
    continue;
  }
  resolveCases.push({ range: r, candidates, include_prerelease: includePrerelease, winner: expected });
}

const corpus = {
  provenance: {
    oracle: 'node-semver',
    oracle_version: require('semver/package.json').version,
    seed,
    generated: new Date().toISOString(),
    note: 'Generated before the resolver was written. Frozen. The suite reads this file offline; Node is not needed to run the tests.',
  },
  satisfies: satisfiesCases,
  compare: compareCases,
  resolve: resolveCases,
};
fs.writeFileSync(outPath, JSON.stringify(corpus, null, 1) + '\n');
console.log(`wrote ${outPath}: satisfies=${satisfiesCases.length} compare=${compareCases.length} resolve=${resolveCases.length} seed=${seed} oracle=${corpus.provenance.oracle_version}`);
