"""One small picture to see what Cloudflare answers (status and message), e.g. after a 429."""
import os
import requests
acc, tok = os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_API_TOKEN"]
for model in ("@cf/black-forest-labs/flux-1-schnell",):
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}",
                      headers={"Authorization": f"Bearer {tok}"}, json={"prompt": "a red apple", "steps": 1}, timeout=60)
    print(model, r.status_code, dict((k, v) for k, v in r.headers.items() if "limit" in k.lower() or "retry" in k.lower()))
    print(r.text[:600] if r.status_code != 200 else "OK (image returned)")
