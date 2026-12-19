"""Command line surface. Human text first, JSON on request.

Exit codes, fixed and documented:
  0  success: a winner, a satisfied check, a consistent verify
  2  no satisfying version, or a check that does not satisfy
  3  verify found a conflict
  4  invalid input, named, with the rule it broke
  5  empty input: nothing to check
  64 usage error
No user input ever produces a traceback.
"""

import json
import sys

from .ranges import parse_range
from .resolver import resolve, verify
from .version import SemverError, parse_version, safe_quote

EXIT_OK = 0
EXIT_NO_MATCH = 2
EXIT_CONFLICT = 3
EXIT_INVALID = 4
EXIT_EMPTY = 5
EXIT_USAGE = 64

USAGE = """semver-proof: a Semantic Versioning resolver that proves its answers

usage:
  python3 -m semver_proof resolve <range> <candidate>... [--min] [--strict]
  python3 -m semver_proof check <range> <version>
  python3 -m semver_proof compare <version> <version>
  python3 -m semver_proof sort <version>...
  python3 -m semver_proof verify <requirement>... [--candidates <version>...]

options:
  --include-prerelease   disable the prerelease gate
  --json                 structured output; certificates included
  --min                  resolve picks the lowest satisfying version
  --strict               resolve refuses the list if any candidate is invalid
  --                     everything after this is data, even if it looks
                         like a flag

exit codes: 0 success, 2 no satisfying version, 3 conflict,
            4 invalid input, 5 empty input, 64 usage error
"""


class _Args:
    def __init__(self, argv):
        self.positional = []
        self.candidates = []
        self.include_prerelease = False
        self.json = False
        self.minimum = False
        self.strict = False
        mode = "positional"
        index = 0
        while index < len(argv):
            arg = argv[index]
            if mode == "candidates":
                self.candidates.append(arg)
            elif arg == "--":
                mode = "positional-data"
            elif mode == "positional-data":
                self.positional.append(arg)
            elif arg == "--candidates":
                mode = "candidates"
            elif arg == "--include-prerelease":
                self.include_prerelease = True
            elif arg == "--json":
                self.json = True
            elif arg == "--min":
                self.minimum = True
            elif arg == "--strict":
                self.strict = True
            elif arg.startswith("--"):
                raise SemverError(
                    "Usage", "unknown option %s; values that begin with a "
                    "hyphen go after --" % safe_quote(arg), arg
                )
            else:
                self.positional.append(arg)
            index += 1


def _hyphen_note(range_text):
    """The classic trap, named: 1.2.3-2.3.4 with no spaces around the
    hyphen is one version with a prerelease, not a hyphen range. The
    note fires only for that shape, a bare version whose prerelease
    itself looks like a version. A comparator such as >1.2.3-alpha.3
    carries an ordinary prerelease and gets no note."""
    stripped = range_text.strip()
    if " " in stripped or "\t" in stripped:
        return None
    try:
        version = parse_version(stripped)
    except SemverError:
        return None
    if len(version.prerelease) >= 2 and all(
        ident.isdigit() for ident in version.prerelease
    ):
        core = "%d.%d.%d" % version.core
        tail = ".".join(version.prerelease)
        return (
            "no spaces around the hyphen, so this was read as a single "
            "version with a prerelease tag, not as a hyphen range; "
            "write %s - %s with spaces for a range" % (core, tail)
        )
    return None


def _print_resolve(result):
    print("range: %s" % result["range"])
    print("desugared: %s" % result["desugared"])
    print(
        "mode: %s satisfying, prerelease gate %s, candidate list %s"
        % (
            "lowest" if result["mode"] == "min" else "highest",
            "off (include-prerelease)" if result["include_prerelease"] else "on",
            "strict" if result["strict"] else "lenient",
        )
    )
    if result["winner"]:
        print("winner: %s" % result["winner"])
    else:
        print("winner: none")
        print("result: No Satisfying Version")
    for cand in result["candidates"]:
        print("  %s: %s" % (cand["version"], cand["reason"]))
        for branch in cand["certificate"]:
            binding = branch["binding"]
            print(
                "    branch %s rejects it: %s"
                % (branch["branch"], binding["detail"])
            )
            for extra in branch["additional"]:
                print("    also: %s" % extra["detail"])
    note = _hyphen_note(result["range"])
    if note:
        print("note: %s" % note)
    for bad in result["invalid_candidates"]:
        print(
            "  %s: not a valid version, excluded (%s)"
            % (safe_quote(bad["input"]), bad["detail"])
        )
    if result["duplicates_ignored"]:
        print("  duplicates ignored: %d" % result["duplicates_ignored"])


def _print_verify(result):
    for req in result["requirements"]:
        print("requirement %d: %s  (desugared: %s)"
              % (req["index"] + 1, req["text"], req["desugared"]))
    for bad in result["invalid"]:
        print("requirement %d: %s is invalid: %s"
              % (bad["index"] + 1, safe_quote(bad["input"]), bad["detail"]))
    print("result: %s" % result["status"])
    print("  %s" % result["detail"])
    if result["status"] == "consistent":
        print("  witness: %s%s" % (
            result["witness"],
            " (from your candidates)" if result["witness_from_candidates"]
            else " (computed)",
        ))
        if result["overlap"]:
            print("  overlap: %s" % result["overlap"])
    if result["conflict_core"]:
        print("  minimal conflict core:")
        for req in result["conflict_core"]:
            print("    requirement %d: %s  (desugared: %s)"
                  % (req["index"] + 1, req["text"], req["desugared"]))
    for bad in result.get("invalid_candidates", []):
        print(
            "  candidate %s: not a valid version, excluded (%s)"
            % (safe_quote(bad["input"]), bad["detail"])
        )


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return EXIT_OK if argv else EXIT_USAGE
    command = argv[0]
    try:
        args = _Args(argv[1:])
        if command == "resolve":
            if len(args.positional) < 1:
                print(USAGE, file=sys.stderr)
                return EXIT_USAGE
            result = resolve(
                args.positional[0],
                args.positional[1:],
                include_prerelease=args.include_prerelease,
                mode="min" if args.minimum else "max",
                strict=args.strict,
            )
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                _print_resolve(result)
            return EXIT_OK if result["winner"] else EXIT_NO_MATCH
        if command == "check":
            if len(args.positional) != 2:
                print(USAGE, file=sys.stderr)
                return EXIT_USAGE
            rng = parse_range(args.positional[0], args.include_prerelease)
            candidate = parse_version(args.positional[1])
            ok, reports = rng.evaluate(candidate)
            if args.json:
                print(json.dumps({
                    "range": args.positional[0],
                    "desugared": str(rng),
                    "version": str(candidate),
                    "satisfies": ok,
                    "certificate": reports,
                }, indent=2))
            else:
                print("range: %s" % args.positional[0])
                print("desugared: %s" % rng)
                print("version: %s" % candidate)
                print("satisfies: %s" % ("yes" if ok else "no"))
                for branch in reports:
                    print("  branch %s rejects it: %s"
                          % (branch["branch"], branch["binding"]["detail"]))
                    for extra in branch["additional"]:
                        print("  also: %s" % extra["detail"])
                note = _hyphen_note(args.positional[0])
                if note:
                    print("  note: %s" % note)
            return EXIT_OK if ok else EXIT_NO_MATCH
        if command == "compare":
            if len(args.positional) != 2:
                print(USAGE, file=sys.stderr)
                return EXIT_USAGE
            a = parse_version(args.positional[0])
            b = parse_version(args.positional[1])
            cmp = a.compare(b)
            word = "equal precedence" if cmp == 0 else (
                "lower" if cmp < 0 else "higher"
            )
            if args.json:
                print(json.dumps(
                    {"a": str(a), "b": str(b), "compare": cmp}, indent=2))
            else:
                print("%s is %s than %s" % (a, word, b) if cmp else
                      "%s and %s have equal precedence "
                      "(build metadata is ignored)" % (a, b))
                print("compare: %d" % cmp)
            return EXIT_OK
        if command == "sort":
            if not args.positional:
                print("result: Empty Input; no versions supplied")
                return EXIT_EMPTY
            versions = [parse_version(text) for text in args.positional]
            ordered = sorted(versions, key=lambda v: v.precedence_key())
            if args.json:
                print(json.dumps([str(v) for v in ordered], indent=2))
            else:
                for version in ordered:
                    print(version)
            return EXIT_OK
        if command == "verify":
            result = verify(
                args.positional,
                candidate_texts=args.candidates or None,
                include_prerelease=args.include_prerelease,
            )
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                _print_verify(result)
            return {
                "consistent": EXIT_OK,
                "conflict": EXIT_CONFLICT,
                "invalid": EXIT_INVALID,
                "empty": EXIT_EMPTY,
            }[result["status"]]
        print("unknown command %s\n" % safe_quote(command), file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return EXIT_USAGE
    except SemverError as err:
        if err.kind == "Usage":
            print(err.render(), file=sys.stderr)
            print(USAGE, file=sys.stderr)
            return EXIT_USAGE
        print(err.render(), file=sys.stderr)
        return EXIT_INVALID
    except BrokenPipeError:
        return EXIT_OK
