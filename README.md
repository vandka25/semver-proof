# semver-proof

Discipline: Precision. Code Olympics Winter Championship 2026.

A Semantic Versioning resolver that proves its answers. Given a range and a
list of candidate versions, it picks the winner and shows, for every losing
candidate, the exact comparator or rule that rejected it. Each rejection
reason is a certificate: an independent checker in the test suite re-evaluates
the stated reason from scratch and fails the suite if the reason is wrong.

Status: build in progress inside the competition window. Numbers in this
README are only ever copied from a real run, with the command that made them.

Run the tests (one command, offline, standard library only):

    python3 tests/run_all.py

Requires Python 3.9 or newer. No dependencies, no network, no install step.
