"""Lists Gemini models this key can use for generateContent (names only)."""
import os

import requests

r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": os.environ["GEMINI_API_KEY"], "pageSize": 200}, timeout=30)
r.raise_for_status()
for m in r.json().get("models", []):
    if "generateContent" in m.get("supportedGenerationMethods", []):
        print(m["name"], "|", m.get("inputTokenLimit"))
