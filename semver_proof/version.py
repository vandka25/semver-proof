"""Version parsing and precedence. Semantic Versioning 2.0.0, items 2, 9, 10, 11.

Hand written, no regular expressions: a hostile string cannot make this
parser backtrack, and every rejection names the rule it broke.
"""

MAX_INPUT_LENGTH = 256
# Beyond 2**53 - 1 an integer is not exact in every tool that reads versions,
# so the tool refuses instead of comparing approximately (catalogue B21).
MAX_COMPONENT = 2**53 - 1
MAX_IDENTIFIERS = 64

_IDENT_CHARS = frozenset(
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-"
)
_DIGITS = frozenset("0123456789")


class SemverError(Exception):
    """A named, user-facing error. Never a traceback for user input."""

    def __init__(self, kind, message, value=None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.value = value

    def render(self):
        lines = ["Error: %s" % self.kind]
        if self.value is not None:
            lines.append("  input: %s" % safe_quote(self.value))
        lines.append("  rule: %s" % self.message)
        return "\n".join(lines)


def safe_quote(value):
    """Quote input for a terminal: control and non-ASCII bytes are escaped."""
    text = str(value)
    if len(text) > 120:
        text = text[:117] + "..."
    return ascii(text)


def _check_hygiene(text, kind):
    if len(text) > MAX_INPUT_LENGTH:
        raise SemverError(
            kind,
            "input is %d characters; the limit is %d" % (len(text), MAX_INPUT_LENGTH),
            text,
        )
    for ch in text:
        code = ord(ch)
        # Tab and newline are whitespace, handled by the outer-trim and
        # inner-whitespace rules in parse_version; other controls refuse.
        if (code < 0x20 and ch not in "\t\n\r") or code == 0x7F:
            raise SemverError(
                kind,
                "control characters are not allowed in a version or range",
                text,
            )


def _parse_identifiers(text, part, original):
    """Prerelease and build identifier lists share a charset, not zero rules."""
    if text == "":
        raise SemverError(
            "Invalid Version",
            "the %s part is present but empty (spec items 9 and 10)" % part,
            original,
        )
    identifiers = text.split(".")
    if len(identifiers) > MAX_IDENTIFIERS:
        raise SemverError(
            "Invalid Version",
            "the %s part has more than %d identifiers" % (part, MAX_IDENTIFIERS),
            original,
        )
    for ident in identifiers:
        if ident == "":
            raise SemverError(
                "Invalid Version",
                "an identifier in the %s part is empty (spec items 9 and 10)" % part,
                original,
            )
        for ch in ident:
            if ch not in _IDENT_CHARS:
                raise SemverError(
                    "Invalid Version",
                    "character %s is not allowed in the %s part; "
                    "ASCII letters, digits and hyphens only" % (ascii(ch), part),
                    original,
                )
        if part == "prerelease" and ident.isdigit():
            if len(ident) > 1 and ident[0] == "0":
                raise SemverError(
                    "Invalid Version",
                    "numeric prerelease identifier %s has a leading zero "
                    "(spec item 9; build metadata may, prerelease may not)" % ident,
                    original,
                )
            if int(ident) > MAX_COMPONENT:
                raise SemverError(
                    "Invalid Version",
                    "numeric prerelease identifier exceeds the exact integer "
                    "limit %d" % MAX_COMPONENT,
                    original,
                )
    return tuple(identifiers)


def _parse_core_number(text, part, original):
    if text == "" or any(ch not in _DIGITS for ch in text):
        raise SemverError(
            "Invalid Version",
            "the %s component %s is not a non-negative integer (spec item 2)"
            % (part, safe_quote(text)),
            original,
        )
    if len(text) > 1 and text[0] == "0":
        raise SemverError(
            "Invalid Version",
            "the %s component %s has a leading zero (spec item 2)"
            % (part, safe_quote(text)),
            original,
        )
    value = int(text)
    if value > MAX_COMPONENT:
        raise SemverError(
            "Invalid Version",
            "the %s component exceeds the exact integer limit %d; "
            "refusing to compare approximately" % (part, MAX_COMPONENT),
            original,
        )
    return value


class Version:
    """A parsed version. Build metadata is kept for display, never compared."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "original")

    def __init__(self, major, minor, patch, prerelease=(), build=(), original=None):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = tuple(prerelease)
        self.build = tuple(build)
        self.original = original if original is not None else str(self)

    @property
    def core(self):
        return (self.major, self.minor, self.patch)

    def __str__(self):
        text = "%d.%d.%d" % self.core
        if self.prerelease:
            text += "-" + ".".join(self.prerelease)
        if self.build:
            text += "+" + ".".join(self.build)
        return text

    def __repr__(self):
        return "Version(%s)" % safe_quote(str(self))

    def precedence_key(self):
        # A release outranks its own prereleases; numeric identifiers rank
        # below alphanumeric ones; a shorter identifier list that is a prefix
        # of a longer one ranks lower (tuple comparison gives that for free).
        if not self.prerelease:
            pre_key = (1,)
        else:
            pre_key = (0,) + tuple(
                (0, int(ident), "") if ident.isdigit() else (1, 0, ident)
                for ident in self.prerelease
            )
        return (self.major, self.minor, self.patch, pre_key)

    def compare(self, other):
        mine, theirs = self.precedence_key(), other.precedence_key()
        return (mine > theirs) - (mine < theirs)

    def __eq__(self, other):
        return isinstance(other, Version) and self.compare(other) == 0

    def __lt__(self, other):
        return self.compare(other) < 0

    def __hash__(self):
        return hash(self.precedence_key())


def parse_version(text):
    """Parse one version string. Raises SemverError with a named rule."""
    if not isinstance(text, str):
        raise SemverError("Invalid Version", "a version must be text", text)
    _check_hygiene(text, "Invalid Version")
    original = text
    # Outer whitespace is trimmed, as node-semver does: spaces, tabs,
    # newlines, and other Unicode spaces. Inner whitespace still refuses.
    stripped = text.strip()
    if stripped == "":
        raise SemverError(
            "Invalid Version",
            "the empty string is not a version (spec item 2); "
            "as a range it would mean any version, context decides",
            original,
        )
    if any(ch.isspace() for ch in stripped):
        raise SemverError(
            "Invalid Version",
            "whitespace inside a version is not allowed; only outer spaces are trimmed",
            original,
        )
    body = stripped
    if body.startswith("v") and len(body) > 1 and body[1].isdigit():
        body = body[1:]  # documented leniency, catalogue A12
    build = ()
    if "+" in body:
        body, build_text = body.split("+", 1)
        build = _parse_identifiers(build_text, "build", original)
    prerelease = ()
    if "-" in body:
        body, pre_text = body.split("-", 1)
        prerelease = _parse_identifiers(pre_text, "prerelease", original)
    parts = body.split(".")
    if len(parts) != 3:
        raise SemverError(
            "Invalid Version",
            "a version has exactly three numeric components, major.minor.patch "
            "(spec item 2); partial forms like 1.2 are ranges, not versions",
            original,
        )
    major = _parse_core_number(parts[0], "major", original)
    minor = _parse_core_number(parts[1], "minor", original)
    patch = _parse_core_number(parts[2], "patch", original)
    return Version(major, minor, patch, prerelease, build, original=original)


def compare_versions(a, b):
    return parse_version(a).compare(parse_version(b))
