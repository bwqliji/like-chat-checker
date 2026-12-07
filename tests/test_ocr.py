import unittest
from ocr import extract_candidates, match_roster

class OCRTextMatchingTests(unittest.TestCase):
    def test_extracts_usernames_and_ignores_common_ui_words(self):
        found=extract_candidates("Instagram\\nFollowing\\n@alice.chan\\n@bob_2026\\nMessage")
        self.assertIn("alice.chan",found)
        self.assertIn("bob_2026",found)
        self.assertNotIn("instagram",found)
        self.assertNotIn("following",found)

    def test_matches_exact_roster_names(self):
        matched, uncertain=match_roster("Liked by alice and @bob_2026",["alice","bob_2026","charlie"])
        self.assertIn("alice",matched)
        self.assertIn("bob_2026",matched)
        self.assertNotIn("charlie",matched)
        self.assertEqual(uncertain,{})

if __name__=="__main__": unittest.main()
