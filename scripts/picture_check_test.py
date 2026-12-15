"""Runs the free Gemini picture check on sample pictures and prints the verdicts."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ytauto import picture_check  # noqa: E402
import logging  # noqa: E402
logging.basicConfig(level=logging.INFO)

for p in sorted(Path(sys.argv[1]).glob("*.jpg")):
    r = picture_check.check(p)
    print(p.name, "->", json.dumps(r and {"ok": r["ok"], "problems": r["problems"], "model": r["model"],
                                          "notes": r["raw"].get("notes")}))
