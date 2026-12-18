# Blind run record

The oracle corpus in tests/oracle_corpus.json was generated and frozen
before any resolver code existed (seed 20261219, node-semver 7.8.6:
6000 satisfies cases, 1500 compare cases, 600 resolve cases). The first
run of the freshly written parser and range engine against it, before any
fix, gave:

- satisfies: agree 5972 of 6000
- compare: agree 1500 of 1500

The 28 disagreements fell into two classes:

1. Our bug, 27 cases. With the include-prerelease option on, node-semver
   desugars a partial floor such as ^1.x to >=1.0.0-0, so a prerelease of
   the floor core itself is admitted. We desugared to >=1.0.0 and excluded
   it. Fixed by making desugaring aware of the option; the fix is proven
   on a fresh corpus with a different seed, not only on this one.
2. Oracle artifact, 1 case in this corpus. In a union with a star branch,
   for example ~2.2.4-dev.0 || x.x.x, node-semver collapses the whole
   range to a star and loses the prerelease opening of the other branch,
   so 2.2.4-rc-1 is rejected there and admitted here. The grammar gates
   per branch, so our answer stands and the case is recorded as a
   documented divergence in the README. The suite asserts that every
   remaining disagreement matches this class, with zero unexplained.
