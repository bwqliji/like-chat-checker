import ast
import unittest
from pathlib import Path


BOT_SOURCE = Path(__file__).resolve().parents[1] / "bot.py"


class BotWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = BOT_SOURCE.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_registered_handlers_request_fsm_state_when_they_use_it(self):
        for node in ast.walk(self.tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            registered = any(
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Attribute)
                and dec.func.attr in {"message", "callback_query"}
                for dec in node.decorator_list
            )
            if not registered:
                continue
            uses_state = any(
                isinstance(child, ast.Name) and child.id == "state"
                for child in ast.walk(node)
            )
            args = {arg.arg for arg in node.args.args + node.args.kwonlyargs}
            if uses_state:
                self.assertIn(
                    "state",
                    args,
                    f"Handler {node.name} uses FSM state but does not accept state",
                )

    def test_persistent_main_menu_has_all_three_sections(self):
        self.assertIn("ReplyKeyboardMarkup", self.source)
        for label in ("❤️ Like Chat", "🔁 Chat Subscriptions", "🗃 Архив"):
            self.assertIn(label, self.source)
        self.assertIn('F.text == "❤️ Like Chat"', self.source)
        self.assertIn('F.text == "🔁 Chat Subscriptions"', self.source)
        self.assertIn('F.text == "🗃 Архив"', self.source)

    def test_menu_shortcut_is_available(self):
        self.assertIn('Command("menu")', self.source)


if __name__ == "__main__":
    unittest.main()
