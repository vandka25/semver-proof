"""semver-proof: a Semantic Versioning resolver that proves its answers.

Four small modules, standard library only:
  version   parsing and precedence (spec items 2, 9, 10, 11)
  ranges    npm style range grammar, desugared in the open, prerelease gate
  resolver  resolution with rejection certificates, verify with minimal
            conflict core, and an independent certificate checker
  cli       human text first, JSON on request, documented exit codes
"""

from .ranges import parse_range, satisfies
from .resolver import resolve, verify, verify_certificate
from .version import SemverError, Version, compare_versions, parse_version

__all__ = [
    "SemverError",
    "Version",
    "compare_versions",
    "parse_range",
    "parse_version",
    "resolve",
    "satisfies",
    "verify",
    "verify_certificate",
]
