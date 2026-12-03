# Cloud Setup — laptop ke bina, mobile se chalana

Is setup ke baad video **GitHub ke free cloud computer** par banega. Review aur approve aap **mobile** se karoge.
Ek baar laptop chahiye (~20 minute). Uske baad laptop band rahe to bhi system chalega.

---

## Part A — Laptop par ek baar (~20 min)

### A1. Claude ka token banayein
PowerShell kholein:
```powershell
cd C:\yt-autopilot\yt-autopilot
claude setup-token
```
Browser khulega → apne Claude Pro account se login → **Authorize**.
PowerShell mein ek lamba token dikhega (`sk-ant-oat01-...` se shuru). Use **copy** karein.
⚠️ Yeh password jaisa hai — kisi ko mat bhejna (mujhe bhi nahi). Yeh 1 saal chalta hai.

### A2. GitHub mein 3 secrets daalein
Browser mein kholein: `https://github.com/PrasadVadari/yt-autopilot/settings/secrets/actions`
Har ek ke liye **New repository secret** → Name + Secret bharein → **Add secret**:

| Name (bilkul aise hi likhein) | Secret mein kya daalna hai |
|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | A1 wala token |
| `YOUTUBE_TOKEN_JSON` | `C:\yt-autopilot\yt-autopilot\secrets\token.json` ko **Notepad** mein kholein → **Ctrl+A** → **Ctrl+C** → yahan paste |
| `GOOGLE_CLIENT_SECRET_JSON` | `secrets\client_secret.json` ko Notepad mein kholein → Ctrl+A → Ctrl+C → paste |

(Optional, baad mein: `PIXABAY_API_KEY` — jab Pixabay key mil jaye.)

### A3. Laptop wale automatic tasks band karein (warna do video banenge)
```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\schedule_windows.ps1 -Remove
```
"Scheduled tasks removed." dikhna chahiye. Laptop ka kaam khatam ✅

---

## Part B — Mobile par (~5 min)

1. Play Store se **GitHub** app install karein → **PrasadVadari** se login.
2. App mein **Notifications** chalu rakhein (Settings → Notifications → Push notifications: On).
3. Repo kholein: **PrasadVadari / yt-autopilot**. Yahan **Issues** tab mein aapka dashboard aur review notes aayenge.
4. **YouTube Studio** app bhi phone mein ho, channel wali Gmail se login.

---

## Ab har hafte kya hoga

| Kab | Kya |
|---|---|
| **Mangal + Shukra, ~10 PM** | Cloud mein video banega (~30–40 min). Laptop ki zaroorat nahi. |
| **~10:45 PM** | GitHub app mein notification: **"Review #N: ..."** |
| Aap (15 min) | Issue mein **Studio link** kholein → YouTube Studio app mein video dekhein (abhi Private hai) → sources check karein |
| Faisla | Usi issue par comment likhein: **`approve`** ya **`reject`** |
| 1–2 min baad | Bot reply karega: kab public hoga (India time). Reject par video delete. |
| **Roz 11:30 PM** | **"📊 Channel status"** issue update hota hai = aapka mobile dashboard |

`reject` ke saath wajah bhi likh sakte ho: `reject numbers purane hain`

---

## Zaroori: YouTube login har hafte (jab tak Google app "Testing" mode mein hai)

Google ka app abhi "Testing" mode mein hai, isliye YouTube login ~7 din mein expire hota hai.
Jab Channel status issue mein **"YouTube login expired"** jaisa error dikhe:
1. Laptop par: `.\.venv\Scripts\python.exe run.py auth` (browser mein Allow)
2. `secrets\token.json` Notepad mein kholein → copy → GitHub secret **`YOUTUBE_TOKEN_JSON`** → **Update** → paste.

Isse hamesha ke liye khatam karne ke liye Google app ko "In production" karna hai — Claude ke saath alag se karenge.

---

## Test karna ho to (optional)
GitHub (browser ya app) → repo → **Actions** → **Make video** → **Run workflow**:
- `Demo only` ✅ = sirf test (kuch upload nahi hota, ~5 min)
- `Demo only` ☐ = asli video banake review issue khol dega (~35 min)

## Kharcha
Sab free: GitHub Free plan mein private repo ke liye har mahine ~2,000 minute milte hain; hamara use ~300–400 minute/mahina.
Account mein card nahi juda, isliye bina bataye paise nahi kat sakte.
