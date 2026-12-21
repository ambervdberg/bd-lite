import ast
import unittest
from pathlib import Path


class NoEnvClearCase(unittest.TestCase):
    def test_no_environment_clearing_patches(self):
        violations = []
        for path in sorted(Path(__file__).parent.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if ast.unparse(node.func) not in ("mock.patch.dict", "patch.dict"):
                    continue
                if not node.args or ast.unparse(node.args[0]) != "os.environ":
                    continue
                if any(
                    keyword.arg == "clear"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value is True
                    for keyword in node.keywords
                ):
                    violations.append(f"{path.name}:{node.lineno}")
        self.assertFalse(violations, "Environment clearing patches found at " + ", ".join(violations))
