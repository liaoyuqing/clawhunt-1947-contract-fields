"""导出 OpenAPI 3.1 描述到 docs/openapi.json（交付物之一）。

用法：python scripts/export_openapi.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import create_app  # noqa: E402


def main() -> int:
    spec = create_app().openapi()
    target = ROOT / "docs" / "openapi.json"
    target.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    paths = sorted(spec["paths"])
    print(f"OpenAPI {spec['openapi']} written to {target.name}, {len(paths)} paths")
    for path in paths:
        print("  ", ",".join(sorted(spec["paths"][path].keys())).upper(), path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
