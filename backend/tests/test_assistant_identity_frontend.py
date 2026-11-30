"""MSG-2a §4 and §10: no user-visible "Aria" is hard-coded in the frontend.

Every in-app "Aria" comes from `useAssistantName()`, so a renamed assistant is renamed everywhere. The only
exceptions are exact lines in fixtures/msg2/frontend_allowed_aria.json, each with a reason. There are no
file-wide exemptions. The board-meeting lines are listed for MSG-2b and removed there.

Not user-visible, and so skipped:
- code identifiers (AriaHero, ariaX), which don't match the word-boundary pattern;
- comments (line, block, and JSX {/* */});
- import lines.

The hook's behaviour is tested by Vitest (frontend/client/src/hooks/useAssistantName.test.tsx).
"""
import json
import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "client" / "src"
ALLOWED = json.loads((pathlib.Path(__file__).parent / "fixtures" / "msg2" / "frontend_allowed_aria.json")
                     .read_text(encoding="utf-8"))
WORD = re.compile(r"\bAria\b")
IMPORT = re.compile(r"^\s*import\s")


def _strip_comments(source: str) -> list:
    """The source's lines with comments blanked, keeping line numbers. Strings containing // (URLs) are
    kept: a // only starts a comment outside quotes."""
    out, in_block = [], False
    for line in source.splitlines():
        kept, i, quote = [], 0, None
        while i < len(line):
            two = line[i:i + 2]
            if in_block:
                if two == "*/":
                    in_block, i = False, i + 2
                else:
                    i += 1
                continue
            ch = line[i]
            if quote:
                kept.append(ch)
                if ch == "\\" and i + 1 < len(line):
                    kept.append(line[i + 1])
                    i += 2
                    continue
                if ch == quote:
                    quote = None
                i += 1
                continue
            if ch in "'\"`":
                quote = ch
            elif two == "/*":
                in_block, i = True, i + 2
                continue
            elif two == "//":
                break
            kept.append(ch)
            i += 1
        out.append("".join(kept))
    return out


def offenders(files: dict, allowed: list) -> list:
    """files: {relative path: source}. Returns 'path:line: text' for each disallowed user-visible Aria."""
    allow = {(a["file"], a["line"]) for a in allowed}
    found = []
    for rel, source in sorted(files.items()):
        if ".test." in rel:
            continue
        raw_lines = source.splitlines()
        for n, code in enumerate(_strip_comments(source), 1):
            if IMPORT.match(code) or not WORD.search(code):
                continue
            if (rel, raw_lines[n - 1].strip()) in allow:
                continue
            found.append(f"{rel}:{n}: {raw_lines[n - 1].strip()[:100]}")
    return found


def _tree():
    return {p.relative_to(SRC).as_posix(): p.read_text(encoding="utf-8") for p in sorted(SRC.rglob("*.ts*"))}


def test_no_hard_coded_user_visible_aria_in_the_frontend():
    found = offenders(_tree(), ALLOWED)
    assert not found, f"{len(found)} hard-coded 'Aria' strings; use useAssistantName():\n" + "\n".join(found[:60])


def test_every_allow_list_entry_still_matches_a_line():
    """A stale entry would silently allow a future line with the same text."""
    tree = _tree()
    stale = [a for a in ALLOWED
             if a["file"] not in tree or a["line"] not in (l.strip() for l in tree[a["file"]].splitlines())]
    assert not stale, stale
    assert all(a.get("reason") for a in ALLOWED)


# --------------------------------------------------------- the scanner itself ---

def test_scanner_flags_visible_text_and_skips_comments_imports_and_identifiers():
    src = "\n".join([
        "import { AriaHero } from './AriaHero';",
        "// Aria in a line comment",
        "/* Aria in a",
        "   block comment */",
        "{/* Aria in a JSX comment */}",
        "const ariaState = useAriaThing();",
        "<AriaHero />",
        "const url = 'https://example.com/a'; // Aria after code",
        "<p>Ask Aria</p>",
        "title: 'Aria says hi',",
    ])
    found = offenders({"pages/X.tsx": src}, [])
    assert [f.split(":")[1] for f in found] == ["9", "10"]


def test_scanner_allows_only_the_exact_listed_line():
    allowed = [{"file": "components/AssistantNameField.tsx", "line": "Reset to Aria", "reason": "r"}]
    src = "\n".join(["Reset to Aria", "Reset to Aria — or ask Aria", "<b>Reset to Aria</b>"])
    found = offenders({"components/AssistantNameField.tsx": src}, allowed)
    assert [f.split(":")[1] for f in found] == ["2", "3"]
    assert offenders({"pages/AriaAutomationsSettings.tsx": "Reset to Aria"}, allowed)   # same text, other file
    real = [e for e in ALLOWED if e["line"] == "Reset to Aria"]
    assert real == [{"file": "components/AssistantNameField.tsx", "line": "Reset to Aria",
                     "reason": "the reset button's copy (§10)"}]


def test_scanner_flags_business_text_on_an_admin_page_that_is_not_listed():
    allowed = [{"file": "pages/AdminDashboard.tsx", "line": '<ListItemText primary="Aria\'s AI models" />',
                "reason": "r"}]
    src = '<ListItemText primary="Aria\'s AI models" />\n<p>Aria answered 3 calls for this business</p>'
    found = offenders({"pages/AdminDashboard.tsx": src}, allowed)
    assert [f.split(":")[1] for f in found] == ["2"]
