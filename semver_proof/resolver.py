"""Resolution with proof, and verify with a minimal conflict core.

The resolver does not just pick a winner. Every losing candidate carries a
certificate: for each branch of the range, the binding comparator or gate
rule that rejected it. The certificate is generated from the same evaluation
record that made the decision, and verify_certificate below re-checks it
from the strings alone, through a separate code path. A certificate that
lies fails our own suite.

Verify answers a different question with the same machinery: given several
requirements on one package, are they consistent? If yes, it shows a witness
version or the computed overlap. If no, it shows a minimal conflict core:
a subset that is already inconsistent, and where removing any one member
makes it consistent.
"""

from .ranges import parse_range
from .version import SemverError, Version, parse_version, safe_quote

MAX_REQUIREMENTS = 64
MAX_BRANCH_COMBOS = 4096


def resolve(range_text, candidate_texts, include_prerelease=False,
            mode="max", strict=False):
    """Pick the highest (or lowest) satisfying candidate, with proof."""
    rng = parse_range(range_text, include_prerelease)
    entries = []
    invalid = []
    seen = set()
    duplicates = 0
    for text in candidate_texts:
        try:
            version = parse_version(text)
        except SemverError as err:
            invalid.append({"input": text, "error": err.kind, "detail": err.message})
            continue
        key = str(version)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        entries.append({"input": text, "version": version})
    if strict and invalid:
        names = ", ".join(safe_quote(i["input"]) for i in invalid)
        raise SemverError(
            "Invalid Version",
            "strict mode refuses the whole candidate list; invalid: %s" % names,
            None,
        )

    satisfying = []
    for entry in entries:
        ok, reports = rng.evaluate(entry["version"])
        entry["satisfies"] = ok
        entry["certificate"] = reports
        if ok:
            satisfying.append(entry)

    winner = None
    if satisfying:
        # First in input order wins a precedence tie: build metadata is
        # ignored, so the tie is named instead of hidden (catalogue M6).
        best = satisfying[0]
        for entry in satisfying[1:]:
            cmp = entry["version"].compare(best["version"])
            if (mode == "max" and cmp > 0) or (mode == "min" and cmp < 0):
                best = entry
        winner = best

    candidates_out = []
    for entry in entries:
        version = entry["version"]
        if winner is not None and entry is winner:
            status = "winner"
            reason = "highest satisfying version" if mode == "max" else \
                "lowest satisfying version"
            tied = [
                str(e["version"]) for e in satisfying
                if e is not entry and e["version"].compare(version) == 0
            ]
            if tied:
                # Name a few, count the rest: a 100000-way build tie must
                # not turn the reason into a second candidate list.
                shown = ", ".join(tied[:3])
                if len(tied) > 3:
                    shown += " and %d more" % (len(tied) - 3)
                reason += (
                    "; tied on precedence with %s because build metadata is "
                    "ignored, first in input order wins" % shown
                )
        elif entry["satisfies"]:
            status = "satisfying"
            cmp = version.compare(winner["version"])
            if cmp == 0:
                reason = (
                    "satisfies, and ties the winner on precedence because "
                    "build metadata is ignored; the winner came first in "
                    "input order"
                )
            elif mode == "max":
                reason = "satisfies, but ranks below the winner %s" % winner["version"]
            else:
                reason = "satisfies, but ranks above the winner %s" % winner["version"]
        else:
            status = "rejected"
            reason = "rejected; certificate below"
        candidates_out.append(
            {
                "input": entry["input"],
                "version": str(version),
                "status": status,
                "reason": reason,
                "certificate": entry["certificate"] if status == "rejected" else [],
            }
        )

    return {
        "range": range_text,
        "desugared": str(rng),
        "include_prerelease": include_prerelease,
        "mode": mode,
        "strict": strict,
        "winner": str(winner["version"]) if winner else None,
        "candidates": candidates_out,
        "invalid_candidates": invalid,
        "duplicates_ignored": duplicates,
    }


def verify_certificate(certificate, range_text, candidate_text,
                       include_prerelease=False):
    """Independently re-check a rejection certificate from strings alone.

    Returns (True, []) only if every branch of the range is accounted for
    and each stated binding reason really does reject the candidate. This
    deliberately re-parses everything instead of trusting resolver objects.
    """
    problems = []
    try:
        rng = parse_range(range_text, include_prerelease)
        candidate = parse_version(candidate_text)
    except SemverError as err:
        return False, ["unparseable input: %s" % err.message]
    if len(certificate) != len(rng.sets):
        problems.append(
            "certificate covers %d branches, range has %d"
            % (len(certificate), len(rng.sets))
        )
        return False, problems
    for report, branch in zip(certificate, rng.sets):
        if report.get("branch") != str(branch):
            problems.append(
                "branch mismatch: certificate says %s, range desugars to %s"
                % (safe_quote(report.get("branch")), safe_quote(str(branch)))
            )
            continue
        binding = report.get("binding") or {}
        if binding.get("candidate") != str(candidate):
            problems.append("binding reason names a different candidate")
            continue
        if binding.get("kind") == "bound":
            comparator_text = binding.get("comparator", "")
            if comparator_text not in [str(c) for c in branch.comparators]:
                problems.append(
                    "comparator %s is not in branch %s"
                    % (safe_quote(comparator_text), safe_quote(str(branch)))
                )
                continue
            reparsed = parse_range(comparator_text, include_prerelease)
            comparator = reparsed.sets[0].comparators[0]
            if comparator.test(candidate):
                problems.append(
                    "claimed binding comparator %s actually admits %s"
                    % (comparator_text, candidate)
                )
        elif binding.get("kind") == "prerelease-gate":
            # A gate binding names its whole branch in the comparator
            # field. Checkpoint hour 24 mutation audit: a lying value
            # there passed unchecked, so the field is verified too.
            if binding.get("comparator") != str(branch):
                problems.append(
                    "gate binding names comparator %s, branch is %s"
                    % (safe_quote(binding.get("comparator")),
                       safe_quote(str(branch)))
                )
            elif include_prerelease:
                problems.append("gate claimed while include-prerelease is on")
            elif not candidate.prerelease:
                problems.append("gate claimed for a release candidate")
            elif candidate.core in branch.opened_tuples():
                problems.append(
                    "gate claimed but branch opens tuple %d.%d.%d"
                    % candidate.core
                )
            elif not all(c.test(candidate) for c in branch.comparators):
                problems.append(
                    "gate claimed as binding but a bound already rejects; "
                    "the binding reason must be the bound"
                )
        else:
            problems.append("unknown binding kind %s" % safe_quote(binding.get("kind")))
    return (not problems, problems)


def _witness_pool(branch_sets):
    """Candidate witnesses derived from the bounds themselves."""
    pool = []
    seen = set()

    def add(version):
        key = str(version)
        if key not in seen:
            seen.add(key)
            pool.append(version)

    add(Version(0, 0, 0))
    add(Version(0, 0, 0, ("0",)))
    add(Version(1, 0, 0))
    for branch in branch_sets:
        for comp in branch.comparators:
            v = comp.version
            add(Version(v.major, v.minor, v.patch))
            add(Version(v.major, v.minor, v.patch + 1))
            add(Version(v.major, v.minor + 1, 0))
            add(Version(v.major + 1, 0, 0))
            add(Version(v.major, v.minor, v.patch, ("0",)))
            add(Version(v.major, v.minor, v.patch, ("0", "0")))
            add(Version(v.major, v.minor, v.patch, ("alpha",)))
            if v.prerelease:
                add(v)
                add(Version(v.major, v.minor, v.patch, v.prerelease + ("0",)))
                add(Version(v.major, v.minor, v.patch, v.prerelease + ("0", "0")))
                if len(v.prerelease) > 1:
                    add(Version(v.major, v.minor, v.patch, v.prerelease[:-1]))
                last = v.prerelease[-1]
                if last.isdigit() and int(last) > 0:
                    add(Version(
                        v.major, v.minor, v.patch,
                        v.prerelease[:-1] + (str(int(last) - 1),),
                    ))
                if last.isdigit():
                    add(Version(
                        v.major, v.minor, v.patch,
                        v.prerelease[:-1] + (str(int(last) + 1),),
                    ))
    return pool


def _combo_consistent(branch_sets, include_prerelease):
    """One branch chosen per requirement. Return a witness or None."""
    for candidate in _witness_pool(branch_sets):
        if all(
            branch.evaluate(candidate, include_prerelease)[0]
            for branch in branch_sets
        ):
            return candidate
    return None


def _effective_bounds(branch_sets):
    """The tightest lower and upper bound across merged branches, for display."""
    lower = None
    upper = None
    for branch in branch_sets:
        for comp in branch.comparators:
            if comp.op in (">", ">=", "="):
                key = (comp.version.precedence_key(), comp.op == ">")
                if lower is None or key > lower[0]:
                    lower = (key, comp)
            if comp.op in ("<", "<=", "="):
                key = (comp.version.precedence_key(), comp.op == "<")
                if upper is None or key < upper[0]:
                    upper = (key, comp)
    parts = []
    if lower:
        parts.append(str(lower[1]))
    if upper and (not lower or str(upper[1]) != str(lower[1])):
        parts.append(str(upper[1]))
    return " ".join(parts)


def _bounds_contradict(lower, upper):
    """lower/upper are (version, strict) or None. True when no version can
    sit between them, so a whole subtree of branch combinations is dead."""
    if lower is None or upper is None:
        return False
    cmp = lower[0].compare(upper[0])
    return cmp > 0 or (cmp == 0 and (lower[1] or upper[1]))


def _consistent(parsed_ranges, include_prerelease):
    """Return (witness, branch_sets) for some branch combination, or (None, None).

    Identical requirements are deduplicated first: they constrain nothing
    twice. The branch search then goes depth-first, fewest branches first,
    pruning any partial choice whose merged bounds already contradict.
    Without the pruning, twelve two-branch requirements in conflict with
    one more requirement took seconds of pool scans; with it, the single
    branch requirement is placed first and every union branch dies at
    depth two. The combination cap still refuses by name past 4096.
    """
    if not parsed_ranges:
        return Version(0, 0, 0), []
    unique = []
    seen = set()
    for rng in parsed_ranges:
        key = str(rng)
        if key not in seen:
            seen.add(key)
            unique.append(rng)
    combos = 1
    for rng in unique:
        combos *= len(rng.sets)
    if combos > MAX_BRANCH_COMBOS:
        raise SemverError(
            "Invalid Range",
            "requirements expand to more than %d branch combinations"
            % MAX_BRANCH_COMBOS,
            None,
        )
    ordered = sorted(unique, key=lambda rng: len(rng.sets))

    def search(index, chosen, lower, upper):
        if index == len(ordered):
            witness = _combo_consistent(chosen, include_prerelease)
            return (witness, list(chosen)) if witness is not None else (None, None)
        for branch in ordered[index].sets:
            new_lower, new_upper = lower, upper
            for comp in branch.comparators:
                if comp.op in (">", ">=", "="):
                    cand = (comp.version, comp.op == ">")
                    if new_lower is None or cand[0].compare(new_lower[0]) > 0 or (
                        cand[0].compare(new_lower[0]) == 0 and cand[1]
                    ):
                        new_lower = cand
                if comp.op in ("<", "<=", "="):
                    cand = (comp.version, comp.op == "<")
                    if new_upper is None or cand[0].compare(new_upper[0]) < 0 or (
                        cand[0].compare(new_upper[0]) == 0 and cand[1]
                    ):
                        new_upper = cand
            if _bounds_contradict(new_lower, new_upper):
                continue
            witness, combo = search(
                index + 1, chosen + [branch], new_lower, new_upper
            )
            if witness is not None:
                return witness, combo
        return None, None

    return search(0, [], None, None)


def verify(requirement_texts, candidate_texts=None, include_prerelease=False):
    """Check requirements on one package for consistency, with proof."""
    if len(requirement_texts) > MAX_REQUIREMENTS:
        raise SemverError(
            "Invalid Range",
            "at most %d requirements per verify" % MAX_REQUIREMENTS,
            None,
        )
    if not requirement_texts:
        return {
            "status": "empty",
            "detail": "no requirements supplied; nothing to check",
            "requirements": [],
            "invalid": [],
            "invalid_candidates": [],
            "witness": None,
            "overlap": None,
            "conflict_core": [],
        }
    parsed = []
    invalid = []
    for index, text in enumerate(requirement_texts):
        try:
            rng = parse_range(text, include_prerelease)
            parsed.append({"index": index, "text": text, "range": rng})
        except SemverError as err:
            invalid.append(
                {"index": index, "input": text, "error": err.kind,
                 "detail": err.message}
            )
    # The conflict-core deletion loop re-asks about overlapping subsets;
    # memoise by desugared form so each distinct subset is searched once.
    cache = {}

    def consistent(ranges):
        key = tuple(sorted(str(rng) for rng in ranges))
        if key not in cache:
            cache[key] = _consistent(ranges, include_prerelease)
        return cache[key]

    witness, combo = consistent([p["range"] for p in parsed])
    supplied_witness = None
    invalid_candidates = []
    if candidate_texts:
        for text in candidate_texts:
            try:
                candidate = parse_version(text)
            except SemverError as err:
                invalid_candidates.append(
                    {"input": text, "error": err.kind, "detail": err.message}
                )
                continue
            if supplied_witness is None and all(
                p["range"].satisfies(candidate) for p in parsed
            ):
                supplied_witness = str(candidate)

    result = {
        "requirements": [
            {"index": p["index"], "text": p["text"], "desugared": str(p["range"])}
            for p in parsed
        ],
        "invalid": invalid,
        "invalid_candidates": invalid_candidates,
        "include_prerelease": include_prerelease,
        "witness": supplied_witness or (str(witness) if witness else None),
        "witness_from_candidates": supplied_witness is not None,
        "overlap": _effective_bounds(combo) if combo else None,
        "conflict_core": [],
    }
    if witness is not None and not invalid:
        result["status"] = "consistent"
        result["detail"] = "a version exists that satisfies every requirement"
        return result

    if witness is None and parsed:
        # Deletion-based minimal core: drop any requirement whose removal
        # keeps the set inconsistent. What remains is inconsistent, and
        # removing any one member of it is consistent.
        core = list(parsed)
        for entry in list(core):
            trial = [p for p in core if p is not entry]
            trial_witness, _ = consistent([p["range"] for p in trial])
            if trial_witness is None:
                core = trial
        result["conflict_core"] = [
            {"index": p["index"], "text": p["text"],
             "desugared": str(p["range"])}
            for p in core
        ]
    if invalid:
        result["status"] = "invalid"
        result["detail"] = (
            "%d requirement(s) are invalid syntax and are named below; "
            "the rest were still checked against each other" % len(invalid)
        )
        result["consistent_subset"] = witness is not None
        # No witness is claimed while a requirement is invalid: a witness
        # for the parseable subset would read as a witness for the whole.
        result["witness"] = None
        result["witness_from_candidates"] = False
        result["overlap"] = None
        return result
    core = result["conflict_core"]
    result["status"] = "conflict"
    result["detail"] = (
        "no version satisfies every requirement; the %d requirement(s) in "
        "the conflict core already conflict on their own, and removing any "
        "one of them makes the rest consistent" % len(core)
    )
    result["witness"] = None
    result["overlap"] = None
    return result
