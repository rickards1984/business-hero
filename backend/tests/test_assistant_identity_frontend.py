"""MSG-2 §4: no user-visible "Aria" is hard-coded in the frontend. Every one
comes from `useAssistantName()` (default "Aria"), so a renamed assistant is
renamed everywhere. Code identifiers (AriaHero, ariaX), comments, imports and
CSS classes aren't user-visible and don't match the word-boundary pattern or
are skipped. Allowed: the hook's own default, the "Reset to Aria" copy, and
the platform-admin pages, where "Aria" is the product's name for staff."""
import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "client" / "src"
WORD = re.compile(r"\bAria\b")
SKIP_LINE = re.compile(r"^\s*(//|\*|/\*|import\s)")
ALLOWED_FILES = {
    "hooks/useAssistantName.ts",                 # DEFAULT_ASSISTANT_NAME = 'Aria'
    "pages/AdminAIModels.tsx", "pages/AdminDashboard.tsx", "pages/AdminBusinessDetail.tsx",
}
ALLOWED_TEXT = ("Reset to Aria",)


def offenders():
    out = []
    for path in sorted(SRC.rglob("*.ts*")):
        rel = path.relative_to(SRC).as_posix()
        if rel in ALLOWED_FILES or ".test." in rel:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if SKIP_LINE.match(line) or not WORD.search(line):
                continue
            code = line.split("//")[0] if "//" in line and "://" not in line else line
            if not WORD.search(code) or any(a in code for a in ALLOWED_TEXT):
                continue
            out.append(f"{rel}:{n}: {line.strip()[:100]}")
    return out


def test_no_hard_coded_user_visible_aria_in_the_frontend():
    found = offenders()
    assert not found, f"{len(found)} hard-coded 'Aria' strings; use useAssistantName():\n" + "\n".join(found[:40])


def test_the_hook_exists_and_defaults_to_aria():
    hook = (SRC / "hooks" / "useAssistantName.ts").read_text(encoding="utf-8")
    assert "DEFAULT_ASSISTANT_NAME = 'Aria'" in hook
    assert "assistant_name" in hook
