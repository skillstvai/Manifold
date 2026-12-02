"""The shipped code names an encoding for every text file it opens, so Windows reads and writes UTF-8."""
import ast
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "bin"


def text_calls_without_encoding(path):
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id == "open":
            mode = node.args[1] if len(node.args) > 1 else next(
                (k.value for k in node.keywords if k.arg == "mode"), None)
            if isinstance(mode, ast.Constant) and "b" in str(mode.value):
                continue
        elif not (isinstance(f, ast.Attribute) and f.attr in ("read_text", "write_text")):
            continue
        if "encoding" not in {k.arg for k in node.keywords}:
            out.append("%s:%d" % (path.name, node.lineno))
    return out


def test_every_text_open_in_bin_names_its_encoding():
    missing = [hit for p in sorted(BIN.glob("*.py")) for hit in text_calls_without_encoding(p)]
    assert missing == []
