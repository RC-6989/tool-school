"""Offline pattern examples from request schemas and matcher safety checks."""

import unittest

from tool_school.patterns import matches, validate_pattern


class PatternTests(unittest.TestCase):
    def test_github(self):
        examples = [
            (r"^https://", "https://example.test/path", "xhttps://example.test"),
            (r"^refs/(heads|tags|pull)/.*$", "refs/tags/v1", "refs/heads/x\n"),
            (r"^sha256:[a-f0-9]{64}$", "sha256:" + "a" * 64, "sha256:" + "F" * 64),
            (r"^(current|all|[0-9a-f]{40}(?:[0-9a-f]{24})?)$", "c" * 40, "d" * 41),
            (r"^\d+\.\d+\.\d+$", "3.14.15", "３.14.15"),
            (r"^[A-Za-z0-9.\-_]+$", "repo-1.2_3", "repo/path"),
            (r"^ssh-(rsa|dss|ed25519) |^ecdsa-sha2-nistp(256|384|521) ", "ssh-ed25519 key", "ssh-rsa"),
            (r"^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=|[A-Za-z0-9+/]{4})$",
             "YWJjZA==", "YWJjZA="),
        ]
        for pattern, good, bad in examples:
            with self.subTest(pattern=pattern):
                self.assertIsNone(validate_pattern(pattern))
                self.assertTrue(matches(pattern, good))
                self.assertFalse(matches(pattern, bad))

    def test_github_unicode_categories(self):
        pattern = r"(?<![\s\S])[\p{L}\p{N}]\p{M}*(?:[ ._-]*[\p{L}\p{N}]\p{M}*)*(?![\s\S])"
        for good in ("東京 ２", "e\u0301-a", "Å.1_Ⅴ"):
            self.assertTrue(matches(pattern, good))
        for bad in ("", "_x", "x-", "x\n", "🎞", "\u0301a"):
            self.assertFalse(matches(pattern, bad))

    def test_other_api_patterns(self):
        examples = [
            (r"^(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)$", "-10.4,20", "20.,30"),
            (r"^([01][0-9]|2[0-3])[0-5][0-9]$", "2359", "2400"),
            (r"^(?!-)(?:[a-z0-9-]{1,48})(?<!-)$", "a-b", "a-"),
            (r"^(?=(?:\D*\d){8,15}$)\+[1-9]\d{0,2}\.?\d+$", "+1.23456789", "+555"),
            (r"^(?<token_config_id>[a-z0-9\-]{32,36}):\$(?<json_path>.*?)$", "a" * 32 + ":$.x", "abc"),
        ]
        for pattern, good, bad in examples:
            with self.subTest(pattern=pattern):
                self.assertTrue(matches(pattern, good))
                self.assertFalse(matches(pattern, bad))

    def test_search_anchors_and_repetition(self):
        for pattern, value in (("ab", "xxabyy"), ("", ""), ("^$", ""), (r"^\w{3}$", "_01"),
                               (r"^[\s\S]$", "\n"), (r"^\s$", "\ufeff"), (r"^[^0-9]$", "ß"),
                               (r"^\x2e\u0031$", ".1"), ("^(?:a?|ab){2,4}$", "ab"),
                               ("^(?:|a)*$", "a" * 300), ("^a{0}b{2,}$", "bbb")):
            with self.subTest(pattern=pattern):
                self.assertTrue(matches(pattern, value))
        for pattern, value in ((".$", "\u2029"), (r"\s", "\x85"), (r"\w", "é"),
                               ("a$", "a\n"), ("^a{2,3}$", "aaaa"), ("^[a-z]$", "A")):
            self.assertFalse(matches(pattern, value))

    def test_invalid_patterns_do_not_echo_input(self):
        for pattern in (None, [], "(", ")", "a{3,2}", "a{4097}", "[z-a]", "abc[", "[a-",
                        "(?i)PRIVATE", "a++", "a**", r"(a)\1", "^?", r"\p{Script=Latin}",
                        "(?<=abc)", "x" * 513, "(" * 33 + ")" * 33):
            with self.subTest(pattern=pattern), self.assertRaises(ValueError) as error:
                validate_pattern(pattern)
            self.assertEqual(str(error.exception), "invalid or unsupported pattern")

    def test_no_exponential_backtracking_and_bounded_work(self):
        self.assertFalse(matches("^(a|aa)+$", "a" * 8000 + "!"))
        self.assertFalse(matches("^(a+)+$", "a" * 300 + "!"))
        with self.assertRaisesRegex(ValueError, "work limit"):
            matches("a{4096}", "a" * 4000 + "!")
        with self.assertRaisesRegex(ValueError, "oversized"):
            matches("^", "x" * 65537)
