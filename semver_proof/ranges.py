"""Range grammar: npm style ranges, desugared in the open.

Every range is turned into comparator sets before any candidate is looked
at. The desugared form can be printed, and the explanation layer quotes it,
so a surprising answer always comes with its derivation. The prerelease
gate is a separate named step after bound checking, never folded into the
bounds where nobody can see it.
"""

from .version import (
    MAX_COMPONENT,
    SemverError,
    Version,
    _parse_identifiers,
    safe_quote,
)

MAX_RANGE_LENGTH = 8192
MAX_COMPARATORS = 1024
MAX_BRANCHES = 128

_OPERATORS = (">=", "<=", ">", "<", "=")
_WILDCARDS = frozenset(["x", "X", "*"])


class Comparator:
    __slots__ = ("op", "version")

    def __init__(self, op, version):
        self.op = op
        self.version = version

    def __str__(self):
        return "%s%s" % (self.op, self.version)

    def test(self, candidate):
        cmp = candidate.compare(self.version)
        if self.op == "=":
            return cmp == 0
        if self.op == ">":
            return cmp > 0
        if self.op == ">=":
            return cmp >= 0
        if self.op == "<":
            return cmp < 0
        return cmp <= 0


class ComparatorSet:
    """One branch of a union. A candidate must pass every comparator and
    then the prerelease gate for this branch."""

    __slots__ = ("comparators", "source")

    def __init__(self, comparators, source=""):
        self.comparators = tuple(comparators)
        self.source = source

    def __str__(self):
        return " ".join(str(c) for c in self.comparators)

    def opened_tuples(self):
        """Core tuples whose prereleases this branch admits."""
        return frozenset(
            c.version.core for c in self.comparators if c.version.prerelease
        )

    def evaluate(self, candidate, include_prerelease=False):
        """Return (ok, failures). Each failure is a certificate fragment:
        the comparator or gate rule that rejected the candidate, in a form
        an independent checker can re-evaluate from the strings alone."""
        failures = []
        for comp in self.comparators:
            if not comp.test(candidate):
                failures.append(
                    {
                        "kind": "bound",
                        "comparator": str(comp),
                        "candidate": str(candidate),
                        "detail": "%s does not satisfy %s" % (candidate, comp),
                    }
                )
        if candidate.prerelease and not include_prerelease:
            if candidate.core not in self.opened_tuples():
                failures.append(
                    {
                        "kind": "prerelease-gate",
                        "comparator": str(self),
                        "candidate": str(candidate),
                        "detail": (
                            "%s carries a prerelease tag, and no comparator in "
                            "this branch has core %d.%d.%d with a prerelease tag, "
                            "so the prerelease gate excludes it"
                            % ((candidate,) + candidate.core)
                        ),
                    }
                )
        return (not failures, failures)


class Range:
    __slots__ = ("sets", "original", "include_prerelease")

    def __init__(self, sets, original, include_prerelease=False):
        self.sets = tuple(sets)
        self.original = original
        self.include_prerelease = include_prerelease

    def __str__(self):
        return " || ".join(str(s) for s in self.sets)

    def satisfies(self, candidate, include_prerelease=None):
        if include_prerelease is None:
            include_prerelease = self.include_prerelease
        return any(
            s.evaluate(candidate, include_prerelease)[0] for s in self.sets
        )

    def evaluate(self, candidate, include_prerelease=None):
        if include_prerelease is None:
            include_prerelease = self.include_prerelease
        """Return (ok, branch_reports). On rejection every branch reports a
        binding reason: the first bound failure if there is one, otherwise
        the gate. Binding means the reason that decides it; other failures
        are listed as additional, never hidden."""
        reports = []
        for branch in self.sets:
            ok, failures = branch.evaluate(candidate, include_prerelease)
            if ok:
                return True, []
            binding = next(
                (f for f in failures if f["kind"] == "bound"), failures[0]
            )
            reports.append(
                {
                    "branch": str(branch),
                    "binding": binding,
                    "additional": [f for f in failures if f is not binding],
                }
            )
        return False, reports


def _version(major, minor, patch, prerelease=()):
    return Version(major, minor, patch, prerelease)


def _below(major, minor, patch):
    """Exclusive ceiling that also excludes prereleases of the ceiling core,
    the -0 form the npm desugaring table uses."""
    return _version(major, minor, patch, ("0",))


class _Partial:
    """A possibly incomplete version inside a range: 1, 1.2, 1.2.x, 1.2.3-beta.
    None means the component was missing or a wildcard. Whether a component
    was written matters for caret: ^0.0.x and ^0.x have different ceilings."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = prerelease
        self.build = build

    @property
    def level(self):
        if self.major is None:
            return "star"
        if self.minor is None:
            return "major"
        if self.patch is None:
            return "minor"
        return "full"

    def floor(self, include_prerelease=False):
        # With include-prerelease on, a partial floor admits prereleases of
        # the floor core itself, so it desugars to the -0 form. An explicit
        # full floor such as >=1.2.3 does not move. Blind run, docs/BLIND-RUN.md.
        if self.level == "full":
            prerelease = self.prerelease
        elif include_prerelease:
            prerelease = ("0",)
        else:
            prerelease = ()
        return _version(
            self.major or 0, self.minor or 0, self.patch or 0, prerelease
        )

    def line_ceiling(self):
        """First core above the line this partial names, as a -0 bound."""
        if self.level == "minor":
            return _below(self.major, self.minor + 1, 0)
        return _below(self.major + 1, 0, 0)

    def line_top(self):
        """The same ceiling as a plain release, for strict greater-than."""
        if self.level == "minor":
            return _version(self.major, self.minor + 1, 0)
        return _version(self.major + 1, 0, 0)


def _parse_partial(text, original):
    if text == "":
        raise SemverError(
            "Invalid Range",
            "an operator must be followed by a version, for example >=1.2.3",
            original,
        )
    body = text
    if body.startswith("v") and len(body) > 1 and (body[1].isdigit() or body[1] in _WILDCARDS):
        body = body[1:]
    build = ()
    if "+" in body:
        body, build_text = body.split("+", 1)
        build = _parse_identifiers(build_text, "build", original)
    prerelease = ()
    if "-" in body:
        body, pre_text = body.split("-", 1)
        prerelease = _parse_identifiers(pre_text, "prerelease", original)
    parts = body.split(".")
    if len(parts) > 3:
        raise SemverError(
            "Invalid Range",
            "a partial version has at most three components; %s has %d"
            % (safe_quote(text), len(parts)),
            original,
        )
    values = []
    seen_wildcard = False
    for part in parts:
        if part in _WILDCARDS:
            seen_wildcard = True
            values.append(None)
            continue
        if seen_wildcard:
            raise SemverError(
                "Invalid Range",
                "numeric component %s after a wildcard is ambiguous and is "
                "refused rather than silently discarded (catalogue G11)"
                % safe_quote(part),
                original,
            )
        if part == "" or not part.isdigit() or not part.isascii():
            raise SemverError(
                "Invalid Range",
                "component %s is not a number or a wildcard (x, X, *)"
                % safe_quote(part),
                original,
            )
        if len(part) > 1 and part[0] == "0":
            raise SemverError(
                "Invalid Range",
                "component %s has a leading zero; range partials follow the "
                "same rule as versions" % safe_quote(part),
                original,
            )
        value = int(part)
        if value > MAX_COMPONENT:
            raise SemverError(
                "Invalid Range",
                "component exceeds the exact integer limit %d" % MAX_COMPONENT,
                original,
            )
        values.append(value)
    while len(values) < 3:
        values.append(None)
    partial = _Partial(values[0], values[1], values[2], prerelease, build)
    if prerelease and partial.level != "full":
        raise SemverError(
            "Invalid Range",
            "a prerelease tag needs a full version; %s is a partial"
            % safe_quote(text),
            original,
        )
    return partial


def _desugar_primitive(op, partial, include_prerelease=False):
    level = partial.level
    if level == "star":
        if op in (">", "<"):
            return [Comparator("<", _below(0, 0, 0))]
        floor = _below(0, 0, 0) if include_prerelease else _version(0, 0, 0)
        return [Comparator(">=", floor)]
    if level == "full":
        version = partial.floor()
        if partial.build:
            version = Version(
                version.major, version.minor, version.patch,
                version.prerelease, partial.build,
            )
        return [Comparator(op, version)]
    floor = partial.floor(include_prerelease)
    if op in ("=", ""):
        return [Comparator(">=", floor), Comparator("<", partial.line_ceiling())]
    if op == ">=":
        return [Comparator(">=", floor)]
    if op == ">":
        # >1.2 means above the whole 1.2 line, not above 1.2.0 (catalogue F7).
        top = partial.line_top()
        if include_prerelease:
            top = _below(top.major, top.minor, top.patch)
        return [Comparator(">=", top)]
    if op == "<":
        return [Comparator("<", _below(floor.major, floor.minor, floor.patch))]
    # op == "<=": the whole named line is admitted, nothing above it.
    return [Comparator("<", partial.line_ceiling())]


def _desugar_caret(partial, include_prerelease=False):
    if partial.level == "star":
        floor = _below(0, 0, 0) if include_prerelease else _version(0, 0, 0)
        return [Comparator(">=", floor)]
    floor = partial.floor(include_prerelease)
    major, minor, patch = partial.major, partial.minor, partial.patch
    if partial.level == "major":
        ceiling = _below(major + 1, 0, 0)
    elif partial.level == "minor":
        # ^0.0.x stops below 0.1.0; ^1.2.x goes to below 2.0.0.
        ceiling = _below(major + 1, 0, 0) if major > 0 else _below(0, minor + 1, 0)
    elif major > 0:
        ceiling = _below(major + 1, 0, 0)
    elif minor > 0:
        ceiling = _below(0, minor + 1, 0)
    else:
        # ^0.0.3 admits exactly one release.
        ceiling = _below(0, 0, patch + 1)
    return [Comparator(">=", floor), Comparator("<", ceiling)]


def _desugar_tilde(partial, include_prerelease=False):
    if partial.level == "star":
        floor = _below(0, 0, 0) if include_prerelease else _version(0, 0, 0)
        return [Comparator(">=", floor)]
    floor = partial.floor(include_prerelease)
    if partial.level == "major":
        ceiling = _below(partial.major + 1, 0, 0)
    else:
        # Tilde raises the minor whenever a minor was written, even at
        # 0.0.3, where caret pins the patch instead (catalogue I10).
        ceiling = _below(partial.major, partial.minor + 1, 0)
    return [Comparator(">=", floor), Comparator("<", ceiling)]


def _desugar_hyphen(left, right, include_prerelease=False):
    # With include-prerelease on, a hyphen range widens both ends to admit
    # prereleases of the endpoint cores: 1.2.3 - 2.0.0 becomes
    # >=1.2.3-0 <2.0.1-0. An endpoint that already carries a prerelease
    # stays exact. Found by the fresh oracle corpus, seed 20261220.
    if include_prerelease and not left.prerelease:
        floor = left.floor()
        comparators = [Comparator(">=", _below(floor.major, floor.minor,
                                               floor.patch))]
    else:
        comparators = [Comparator(">=", left.floor(include_prerelease))]
    if right.level == "full":
        if include_prerelease and not right.prerelease:
            comparators.append(
                Comparator("<", _below(right.major, right.minor,
                                       right.patch + 1)))
        else:
            comparators.append(Comparator("<=", right.floor()))
    elif right.level in ("minor", "major"):
        comparators.append(Comparator("<", right.line_ceiling()))
    # A star on the right means no ceiling.
    return comparators


def _parse_simple(token, original, include_prerelease=False):
    # Foreign and stacked operators are refused by name, never translated.
    # node-semver silently accepts some of these by dropping characters;
    # a requirement that needs characters dropped is a typo until proven
    # otherwise (round 2 token-soup differential, seed 20261221).
    if token.startswith("~="):
        raise SemverError(
            "Invalid Range",
            "~= is Python specifier syntax, not this grammar; "
            "did you mean ~%s or >=%s?" % (token[2:], token[2:]),
            original,
        )
    if token.startswith("~>"):
        raise SemverError(
            "Invalid Range",
            "~> is Ruby pessimistic-operator syntax, not this grammar; "
            "did you mean ~%s?" % token[2:],
            original,
        )
    for stacked in ("==", "=>", "=<", "<>", "<==", ">==", ">>", "<<",
                    "^^", "~~", "~^", "^~"):
        if token.startswith(stacked):
            raise SemverError(
                "Invalid Range",
                "stacked operators in %s are not this grammar; the "
                "operators are <, >, <=, >=, =, ^ and ~, one per comparator"
                % safe_quote(token),
                original,
            )
    if token.startswith("^"):
        return _desugar_caret(_parse_partial(token[1:], original), include_prerelease)
    if token.startswith("~"):
        return _desugar_tilde(_parse_partial(token[1:], original), include_prerelease)
    for op in _OPERATORS:
        if token.startswith(op):
            return _desugar_primitive(
                op, _parse_partial(token[len(op):], original), include_prerelease
            )
    if token[0] in "<>=!":
        raise SemverError(
            "Invalid Range",
            "the operators are <, >, <=, >= and =; %s is not one of them"
            % safe_quote(token),
            original,
        )
    return _desugar_primitive("=", _parse_partial(token, original), include_prerelease)


def parse_range(text, include_prerelease=False):
    """Parse a range string into desugared comparator sets."""
    if not isinstance(text, str):
        raise SemverError("Invalid Range", "a range must be text", text)
    if len(text) > MAX_RANGE_LENGTH:
        raise SemverError(
            "Invalid Range",
            "range is %d characters; the limit is %d" % (len(text), MAX_RANGE_LENGTH),
            text,
        )
    for ch in text:
        code = ord(ch)
        if (code < 0x20 and ch not in "\t\n\r") or code == 0x7F:
            raise SemverError(
                "Invalid Range",
                "control characters are not allowed in a range",
                text,
            )
    original = text
    stripped = text.strip()
    if stripped == "":
        # An empty range means any version. An empty version is an error.
        # Context decides, and both sides are tested (catalogue G2, B17).
        floor = _below(0, 0, 0) if include_prerelease else _version(0, 0, 0)
        return Range(
            [ComparatorSet([Comparator(">=", floor)], source=text)],
            original,
            include_prerelease,
        )
    if "," in stripped:
        raise SemverError(
            "Invalid Range",
            "commas are not separators in this grammar; separate comparators "
            "with spaces, for example >=1.0.0 <2.0.0",
            original,
        )
    if stripped[0] in "[(":
        raise SemverError(
            "Invalid Range",
            "bracket ranges belong to another ecosystem's grammar; here a "
            "range looks like >=1.0.0 <2.0.0",
            original,
        )
    branches = stripped.split("||")
    if len(branches) > MAX_BRANCHES:
        raise SemverError(
            "Invalid Range",
            "range has more than %d union branches" % MAX_BRANCHES,
            original,
        )
    sets = []
    total_comparators = 0
    for branch_text in branches:
        branch_text = branch_text.strip()
        if branch_text == "":
            raise SemverError(
                "Invalid Range",
                "the union operator || needs a range on both sides; "
                "a dangling || is treated as a typo, not as any version",
                original,
            )
        if "|" in branch_text:
            raise SemverError(
                "Invalid Range",
                "a single | is not an operator here; unions use ||",
                original,
            )
        tokens = branch_text.split()
        comparators = []
        if "-" in tokens:
            if len(tokens) != 3 or tokens[1] != "-":
                raise SemverError(
                    "Invalid Range",
                    "a hyphen range is exactly two partial versions with "
                    "spaces around the hyphen, for example 1.2.3 - 2.3.4; "
                    "without spaces the hyphen is a prerelease marker",
                    original,
                )
            left = _parse_partial(tokens[0], original)
            right = _parse_partial(tokens[2], original)
            comparators = _desugar_hyphen(left, right, include_prerelease)
        else:
            index = 0
            while index < len(tokens):
                token = tokens[index]
                if token in _OPERATORS or token in ("^", "~"):
                    # Documented leniency: ">= 1.2.3" reads as ">=1.2.3".
                    if index + 1 >= len(tokens):
                        raise SemverError(
                            "Invalid Range",
                            "operator %s has no version after it" % token,
                            original,
                        )
                    token = token + tokens[index + 1]
                    index += 1
                comparators.extend(_parse_simple(token, original, include_prerelease))
                index += 1
        total_comparators += len(comparators)
        if total_comparators > MAX_COMPARATORS:
            raise SemverError(
                "Invalid Range",
                "range desugars to more than %d comparators; refusing "
                "rather than grinding" % MAX_COMPARATORS,
                original,
            )
        sets.append(ComparatorSet(comparators, source=branch_text))
    return Range(sets, original, include_prerelease)


def satisfies(version_text, range_text, include_prerelease=False):
    from .version import parse_version

    return parse_range(range_text, include_prerelease).satisfies(
        parse_version(version_text)
    )
