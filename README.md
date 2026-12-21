# semver-proof

Discipline: Precision. Code Olympics Winter Championship 2026.

A Semantic Versioning resolver that proves its answers. Given a range and a
list of candidate versions, it picks the winner and shows, for every losing
candidate, the exact comparator or rule that rejected it. Each rejection is
a certificate, not prose: an independent checker in the test suite
re-evaluates the stated reason from the strings alone and fails the suite if
the reason is wrong. A second mode, verify, checks several requirements on
one package and, when they conflict, shows the minimal subset that already
conflicts on its own.

## Money shot

    $ python3 -m semver_proof resolve '^1.2.0' 1.2.3 1.9.0 2.0.0-beta 1.10.0-alpha 0.9.9
    range: ^1.2.0
    desugared: >=1.2.0 <2.0.0-0
    mode: highest satisfying, prerelease gate on, candidate list lenient
    winner: 1.9.0
      1.2.3: satisfies, but ranks below the winner 1.9.0
      1.9.0: highest satisfying version
      2.0.0-beta: rejected; certificate below
        branch >=1.2.0 <2.0.0-0 rejects it: 2.0.0-beta does not satisfy <2.0.0-0
      1.10.0-alpha: rejected; certificate below
        branch >=1.2.0 <2.0.0-0 rejects it: 1.10.0-alpha carries a prerelease tag, and no comparator in this branch has core 1.10.0 with a prerelease tag, so the prerelease gate excludes it
      0.9.9: rejected; certificate below
        branch >=1.2.0 <2.0.0-0 rejects it: 0.9.9 does not satisfy >=1.2.0

Note the precision in the 2.0.0-beta line: it is rejected by the ceiling
only. The prerelease gate does not also apply, because the ceiling
comparator <2.0.0-0 itself carries a prerelease on tuple 2.0.0, which
opens that tuple. The binding reason is the one that actually decided it.

Verify, with a minimal conflict core:

    $ python3 -m semver_proof verify '^1.0.0' '~1.5.0' '^2.0.0'
    requirement 1: ^1.0.0  (desugared: >=1.0.0 <2.0.0-0)
    requirement 2: ~1.5.0  (desugared: >=1.5.0 <1.6.0-0)
    requirement 3: ^2.0.0  (desugared: >=2.0.0 <3.0.0-0)
    result: conflict
      no version satisfies every requirement; the 2 requirement(s) in the conflict core already conflict on their own, and removing any one of them makes the rest consistent
      minimal conflict core:
        requirement 2: ~1.5.0  (desugared: >=1.5.0 <1.6.0-0)
        requirement 3: ^2.0.0  (desugared: >=2.0.0 <3.0.0-0)

## Run it

Requires Python 3.9 or newer. No dependencies, no network, no install step.

    python3 -m semver_proof resolve '^1.2.0' 1.2.3 1.9.0 2.0.0
    python3 -m semver_proof check '>1.2.3-alpha.3' 1.2.4-alpha
    python3 -m semver_proof compare 1.0.0+build1 1.0.0+build2
    python3 -m semver_proof sort 1.0.0 1.0.0-alpha 0.9.9
    python3 -m semver_proof verify '^1.2.0' '~1.5.0' --candidates 1.5.3 1.9.0

Options: --include-prerelease disables the prerelease gate, --json gives
structured output with certificates, --min picks the lowest satisfying
version, --strict refuses a candidate list containing an invalid version,
and -- marks everything after it as data.

## Run the tests

One command, offline, from a clean checkout:

    python3 tests/run_all.py

It prints the catalogue count, every measured number below, and the total
case count, and exits nonzero if anything fails.

## Strictness we chose

Libraries are allowed in this lane. We chose not to use any.

| Choice | What it means |
|---|---|
| Standard library only | Nothing to install; the suite runs offline from a clean clone |
| Hand written parsers, no regex | No backtracking blow-up on hostile input |
| Desugaring in the open | Every range prints its comparator sets before answering |
| Gate as a named step | Prerelease exclusion is reported as its own reason |
| Named errors, fixed exit codes | No traceback for user input, ever |
| Documented size limits | Oversized input is refused by name, not ground through |

## Three measured numbers

Every number is counted by the suite from a real run. Reproduce all three
with python3 tests/run_all.py.

1. Oracle agreement. Against node-semver 7.8.6, on two frozen corpora of
   6000 satisfies cases, 1500 compare cases and 600 resolve cases each:
   satisfies agree 5999 of 6000 on both corpora, compare agree 1500 of
   1500 on both, resolve agree 600 of 600 on both. The one disagreement
   per satisfies corpus is a documented divergence (below). Unexplained
   disagreements: 0. The first corpus was generated and frozen before the
   resolver existed; the blind run and its failures are recorded in
   docs/BLIND-RUN.md. The second corpus, different seed, proves the fixes
   on unseen cases. Node is only used by tools/generate_oracle_corpus.js
   during the build; the suite reads the frozen JSON and needs no Node.
2. Hostile input. 30000 mutated strings (insert, delete, replace, duplicate
   on valid versions and ranges, alphabet includes control characters,
   shell metacharacters and non-ASCII), each fed to both parsers, 60000
   parse attempts: 7130 accepted, 52870 named errors, 0 crashes. Plus the
   200-case catalogue, groups A to N, all passing.
3. Explanation coverage. 6154 of 6154 rejected candidates across both
   oracle resolve corpora carry a binding rejection reason that passes the
   independent certificate checker. A plain resolver gives 0 reasons. The
   checker is itself tested: an honest certificate passes and 4 corrupted
   certificates (lying comparator, gate claimed for a release, missing
   branch, lying comparator on a gate binding) fail.

Supporting properties, same command: ordering over 400 versions with 3160
pairs and 2000 triples, round-trip 2000 of 2000, resolution invariants over
840 trials, verify minimality over 300 requirement sets (122 consistent
with a checked witness, 178 conflicts with a checked minimal core), and a
100000-candidate resolve in about 0.6 seconds on the build machine for the
suite shape, which contains duplicates; 100000 fully unique candidates took
a median of 1.63 seconds in the hour 36 checkpoint. The suite prints its
own timing each run.

## Rubric map

| Criterion | Where the evidence is |
|---|---|
| Functionality 30 | One command from a clean clone; money shot above; exit codes below, all exercised in the suite |
| Discipline Mastery 30 | 200-case catalogue A to N in tests/catalogue.py; oracle corpora; properties; hostile fuzz |
| Code Quality 20 | Four small modules: version, ranges, resolver, cli; comments say why |
| Innovation 20 | Rejection certificates with an independent checker; verify minimal conflict core |

## Edge case families

Each family is named in the catalogue and tested under the same numbering
in tests/catalogue.py: valid versions (A), invalid versions (B), core
precedence (C), prerelease precedence including the canonical spec chain
(D), build metadata (E), primitive comparators and partials (F), x-ranges
(G), caret including the zero-major and zero-minor traps (H), tilde (I),
hyphen ranges including the hyphen that is not a hyphen (J), comparator
sets and unions (K), the prerelease gate case by case (L), resolution,
explanation and verify behaviour (M), hostile input (N).

## Divergences and leniencies, decided in advance

- A leading v on a version and outer whitespace are accepted and
  normalised; whitespace includes tabs, newlines and non-breaking spaces,
  in ranges as comparator separators too. A space between an operator
  and its version, ">= 1.2.3", is accepted. An empty range means any
  version, while an empty version is an error; context decides. All of
  these match node-semver.
- A numeric component after a wildcard, 1.x.3, is rejected by name.
  Silently discarding part of a requirement is worse than refusing it.
- A dangling union operator, "1.2.3 ||" or "||" alone, is rejected.
  node-semver reads these as any version; we treat a dangling operator as
  a typo until proven otherwise.
- Stacked or foreign operators such as ~=1.2, ~>1.2 and [1.0,2.0) are
  rejected with an error that names the likely confusion. One grammar,
  implemented completely, nothing translated silently.
- Glued tokens node-semver silently repairs by dropping characters,
  such as 0.0.3*, *>0.0.0-0, <==1.2 and an operator on a hyphen endpoint
  (=1.2 - 2.0.0), are rejected by name. Found by a token-soup differential
  against node-semver at a fresh seed in the second attack round: 20000
  satisfies cases, 8000 validity cases and 3000 resolve cases, with every
  disagreement in this class or the documented ones above, and none where
  both sides answered and differed.
- Star-union collapse: in a union with a star branch, for example
  ~2.2.4-dev.0 || x.x.x, node-semver collapses the whole range to a star
  and loses the other branch's prerelease opening, so 2.2.4-rc-1 is
  rejected there and admitted here. The grammar gates per branch, so our
  answer stands. This is the 1 documented divergence in each oracle
  satisfies corpus.

## Not handled, stated plainly

- No registry client, lockfile, or package manager. One verb: resolve and
  prove. Verify is the same verb on several requirements.
- No other ecosystem's range syntax. It is rejected, not translated.
- Size limits: version input 256 characters, range input 8192 characters,
  at most 1024 comparators and 128 union branches after desugaring, at
  most 64 identifiers in a prerelease or build part, core and numeric
  prerelease components at most 2^53 - 1 (beyond that, comparison would
  stop being exact in other tools, so we refuse instead of comparing
  approximately; build identifiers are never compared, so they are bounded
  only by the length and count limits), at most 64 requirements per verify
  and at most 4096 branch combinations across them after identical
  requirements are deduplicated. Every limit refuses with a named error.
- The conflict core is deletion-minimal: removing any one member makes it
  consistent. It is not guaranteed to be the smallest possible core by
  cardinality when several different cores exist.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success: a winner, a satisfied check, a consistent verify |
| 2 | No satisfying version, or a check that does not satisfy |
| 3 | Verify found a conflict |
| 4 | Invalid input, named, with the rule it broke |
| 5 | Empty input: nothing to check |
| 64 | Usage error |

## Key design decisions

- Desugar first, answer second. Caret, tilde, hyphen, x-ranges and partial
  comparators all become explicit comparator sets, printed in every
  answer. A surprising result comes with its derivation.
- The prerelease gate is a separate step after bound checking, applied per
  union branch, and reported as its own rejection reason. Folding it into
  the bounds is how resolvers become unexplainable.
- Certificates come from the evaluation record that made the decision,
  never from separate prose. The checker re-parses the certificate strings
  and re-evaluates the binding reason through a different code path.
- Include-prerelease changes desugaring, not just the gate: partial floors
  move to the -0 form and hyphen endpoints widen. The blind run caught
  the floor half of this; the fresh corpus caught the hyphen half. Both
  stories are in docs/BLIND-RUN.md and the regression tests.
- Invalid candidates are reported by name and excluded by default, because
  a resolver that dies on one bad row is not useful; --strict refuses the
  whole list for callers who want that. The mode in force is printed.
- Build metadata ties keep input order and say so. Equal precedence has no
  spec winner, so determinism is documented, not faked.

## AI use disclosure

This project was built with an AI coding assistant (Muse, by Meta) working
under the captain's direction inside the competition window: strategy and
the edge-case catalogue were prepared as prose before the window, all code
was written inside it, and the commit history shows the build. The captain
reviewed the design decisions, the divergences, and the measured numbers,
and can explain every module: version parsing and precedence, range
desugaring and the gate, certificate generation and checking, and the
minimal-core deletion algorithm.

## Team

Solo entry. Muhammad Alfathus Surur, selenabucok@gmail.com.
Discipline: Precision.
