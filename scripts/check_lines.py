"""File length rule: Python ≤ 500 lines, frontend .ts/.tsx ≤ 200 lines (R1, R2).

Skips generated and vendor code: migrations, src/api/gen (Hey API), components/ui (shadcn).
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES = [
    (("services", "libs", "scripts"), (".py",), 500),
    (("frontend/src",), (".ts", ".tsx"), 200),
]
SKIP = ("/migrations/versions/", "/node_modules/", "/.venv/", "/src/api/gen/", "/components/ui/")


def main() -> int:
    bad = []
    for dirs, exts, limit in RULES:
        for d in dirs:
            for f in (ROOT / d).rglob("*"):
                if f.suffix not in exts or any(s in f.as_posix() for s in SKIP):
                    continue
                n = sum(1 for _ in f.open(encoding="utf-8"))
                if n > limit:
                    bad.append(f"{f.relative_to(ROOT)}: {n} lines (max {limit})")
    print("\n".join(bad) or "ok: all files within limits")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
