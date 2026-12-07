import unittest
from roster import parse_like_roster, parse_subscription_roster


class RosterTests(unittest.TestCase):
    def test_like_roster_accepts_rest_and_at_prefix(self):
        self.assertEqual(parse_like_roster("@Alice\nBob — rest\nCarol - REST"), [
            ("Alice", 0), ("Bob", 1), ("Carol", 1)
        ])

    def test_like_roster_rejects_duplicate_case_insensitive_nicks(self):
        with self.assertRaisesRegex(ValueError, "повторный ник"):
            parse_like_roster("Alice\n@alice")

    def test_like_roster_rejects_long_nick_with_line_number(self):
        with self.assertRaisesRegex(ValueError, "Строка 1"):
            parse_like_roster("x" * 65)

    def test_subscription_roster_accepts_optional_privacy(self):
        self.assertEqual(parse_subscription_roster("Lika | @lika_main | @lika_private | закрытый"), [
            ("Lika", "lika_main", "lika_private", "закрытый")
        ])
        self.assertEqual(parse_subscription_roster("Matsuo | source | target"), [
            ("Matsuo", "source", "target", "не указан")
        ])

    def test_subscription_roster_rejects_duplicate_nicks(self):
        with self.assertRaisesRegex(ValueError, "повторный ник"):
            parse_subscription_roster("Lika | source1 | target1\nlika | source2 | target2")

    def test_subscription_roster_reports_bad_columns(self):
        with self.assertRaisesRegex(ValueError, "3 или 4 поля"):
            parse_subscription_roster("nick | source")


if __name__ == "__main__":
    unittest.main()
