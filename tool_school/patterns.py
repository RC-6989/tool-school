r"""Bounded JSON Schema pattern search, with no untrusted backtracking regex.

Supports code-point literals, dot, classes, ASCII \d and \w, ECMA whitespace,
Unicode general categories L/M/N, anchors, grouping, alternation and repeats.
Lookahead and literal negative lookbehind are supported.
No flags, backreferences or capture results. Limits are 512 pattern characters,
32 group levels, repeat bounds of 4096, 65536 input characters and two million
position visits per search. Exhaustion raises ValueError, never a false match.
"""

import re
import unicodedata
from functools import lru_cache

_SPACE = "\t\n\v\f\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_CLASSES = {"d": "0-9", "w": "A-Za-z0-9_", "s": _SPACE}
_REPEAT = re.compile(r"\{([0-9]+)(?:,([0-9]*))?\}")
_INVALID = "invalid or unsupported pattern"


def _require(ok):
    if not ok:
        raise ValueError(_INVALID)


class _Parser:
    def __init__(self, pattern):
        self.text = pattern
        self.pos = 0
        self.names = set()

    def take(self, token):
        if self.text.startswith(token, self.pos):
            self.pos += len(token)
            return True
        return False

    def char(self):
        _require(self.pos < len(self.text))
        self.pos += 1
        return self.text[self.pos - 1]

    def unit(self, inside=False):
        """Return one literal or a single-character predicate."""
        c = self.char()
        if c != "\\":
            return c
        c = self.char()
        if c in "dDsSwW":
            negate = "^" if c.isupper() else ""
            return re.compile("[" + negate + _CLASSES[c.lower()] + "]").fullmatch
        if c in "pP":
            _require(self.take("{"))
            category = self.char()
            _require(category in "LMN" and self.take("}"))
            return lambda v: unicodedata.category(v).startswith(category) != (c == "P")
        if c in "xu":
            digits = "".join(self.char() for _ in range(2 if c == "x" else 4))
            _require(re.fullmatch("[0-9a-fA-F]+", digits))
            return chr(int(digits, 16))
        if c in "nrtvf":
            return dict(n="\n", r="\r", t="\t", v="\v", f="\f")[c]
        _require(c in r"^$\.*+?()[]{}|/" or (inside and c == "-"))
        return c

    def character_class(self):
        negative = self.take("^")
        tests = []
        while not self.take("]"):
            start = self.unit(True)
            if not self.text.startswith("-]", self.pos) and self.take("-"):
                end = self.unit(True)
                _require(isinstance(start, str) and isinstance(end, str) and start <= end)
                tests.append(lambda c, a=start, b=end: a <= c <= b)
            else:
                tests.append(start if callable(start) else start.__eq__)
        return lambda c: any(test(c) for test in tests) != negative

    def atom(self, depth):
        if self.take("^") or self.take(r"(?<![\s\S])"):
            return ("start",)
        if self.take("$") or self.take(r"(?![\s\S])"):
            return ("end",)
        if self.take("(?<!"):
            literal = self.char()
            _require(literal not in r"^$\.*+?()[]{}|" and self.take(")"))
            return ("behind", literal)
        if self.take("("):
            look = self.take("?=") or self.take("?!")
            if not look and self.take("?<"):
                name = re.compile("[a-zA-Z_][a-zA-Z_0-9]*>").match(self.text, self.pos)
                _require(name and name[0] not in self.names)
                self.names.add(name[0])
                self.pos = name.end()
            elif not look:
                self.take("?:")
            negative = self.text[self.pos - 1] == "!"
            node = self.expression(depth + 1)
            _require(self.take(")"))
            return ("look", node, negative) if look else node
        if self.take("["):
            return ("char", self.character_class())
        if self.take("."):
            return ("char", lambda c: c not in "\n\r\u2028\u2029")
        _require(self.text[self.pos] not in "*+?{}]")
        unit = self.unit()
        return ("char", unit if callable(unit) else unit.__eq__)

    def expression(self, depth):
        _require(depth <= 32)
        branches = [[]]
        while self.pos < len(self.text) and self.text[self.pos] != ")":
            if self.take("|"):
                branches.append([])
                continue
            atom = self.atom(depth)
            if self.pos < len(self.text) and self.text[self.pos] in "*+?{":
                _require(atom[0] not in ("start", "end", "look", "behind"))
                if self.take("*"):
                    low, high = 0, None
                elif self.take("+"):
                    low, high = 1, None
                elif self.take("?"):
                    low, high = 0, 1
                else:
                    match = _REPEAT.match(self.text, self.pos)
                    _require(match)
                    self.pos = match.end()
                    low = int(match[1])
                    high = None if match[2] == "" else int(match[2] or match[1])
                    _require(low <= 4096 and (high is None or low <= high <= 4096))
                self.take("?")  # Greediness cannot change whether a match exists.
                atom = ("repeat", atom, low, high)
            branches[-1].append(atom)
        return ("choice", branches)


@lru_cache(maxsize=128)
def _compile(pattern):
    parser = _Parser(pattern)
    node = parser.expression(0)
    _require(parser.pos == len(pattern))
    return node


def validate_pattern(pattern: str) -> None:
    """Reject malformed, unsupported or oversized expressions without echoing them."""
    _require(isinstance(pattern, str) and len(pattern) <= 512)
    _compile(pattern)


def matches(pattern: str, value: str) -> bool:
    """Search from all offsets simultaneously, propagating sets of end positions."""
    validate_pattern(pattern)
    if not isinstance(value, str) or len(value) > 65536:
        raise ValueError("invalid or oversized pattern input")
    budget = 2_000_000

    def advance(node, positions):
        nonlocal budget
        budget -= 1 + len(positions)
        if budget < 0:
            raise ValueError("pattern work limit exceeded")
        if not positions:
            return set()
        op = node[0]
        if op == "start":
            return positions & {0}
        if op == "end":
            return positions & {len(value)}
        if op == "behind":
            return {i for i in positions if i == 0 or value[i - 1] != node[1]}
        if op == "look":
            return {i for i in positions if bool(advance(node[1], {i})) != node[2]}
        if op == "char":
            return {i + 1 for i in positions if i < len(value) and node[1](value[i])}
        if op == "choice":
            result = set()
            for branch in node[1]:
                ends = positions
                for part in branch:
                    ends = advance(part, ends)
                    if not ends:
                        break
                result.update(ends)
            return result
        _, part, low, high = node
        for _ in range(low):
            positions = advance(part, positions)
            if not positions:
                return set()
        # Visit each newly reached offset only once after the minimum count.
        result = positions.copy()
        while positions and (high is None or low < high):
            positions = advance(part, positions) - result
            result.update(positions)
            low += 1
        return result

    return bool(advance(_compile(pattern), set(range(len(value) + 1))))
