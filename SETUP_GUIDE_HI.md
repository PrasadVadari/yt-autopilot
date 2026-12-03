# YT Autopilot — पूरी सेटअप गाइड (Windows, Asus VivoBook 14)

कुल खर्च: **₹0** (सिर्फ़ आपका Claude Pro)। पहली बार सेटअप में लगभग **1.5–2 घंटे** लगेंगे। उसके बाद हर वीडियो पर आपका काम सिर्फ़ **15 मिनट की जाँच** है।

---

## 1. यह सिस्टम क्या करता है

```
मंगल/शुक्र रात 1:30 (अपने-आप)
  Research → Topic → Script → Critic जाँच → Hindi Voice → Charts/Visuals → Video Edit
  → Subtitles → Thumbnail → SEO → 2 Shorts  →  डैशबोर्ड में "आपकी जाँच" का इंतज़ार

बुध/शनि सुबह (आप, 15 मिनट)
  डैशबोर्ड खोलें → वीडियो 1.5x पर देखें → Approve दबाएँ

हर शाम 7:30 (अपने-आप)
  Approved वीडियो YouTube पर upload + schedule → Analytics अपडेट

हर हफ़्ते (अपने-आप)
  Optimization agent analytics से सीखकर अगले topics/titles बेहतर करता है
```

हर हफ़्ते 2 लंबे वीडियो (8–12 मिनट) + 4 Shorts। लंबे वीडियो **बुध और शनि शाम 6:30** पर public होते हैं, Shorts अगले दिनों में **दोपहर 1:00** पर।

**12 agents कहाँ हैं:**

| Agent | फ़ाइल | काम |
|---|---|---|
| Niche Research | `agents/research.py` → `niche_review` | महीने में एक बार niche की जाँच |
| Trend Research | `agents/research.py` → `trend_signals` | YouTube पर हाल के टॉप वीडियो + outlier score |
| Content Strategy | `agents/research.py` → `propose_topics`, `choose_topic` | 8 topics में से सबसे अच्छा, दोहराव नहीं |
| Script Writing | `agents/script.py` | वेब रिसर्च + Hinglish script + अलग Critic जाँच |
| Voice-over | `agents/voice.py` | Kokoro Hindi voice, offline, मुफ़्त |
| Video Creation | `agents/visuals.py` | Animated charts, stats, timelines + Pexels/Pixabay clips |
| Editing | `agents/editor.py` | जोड़ना, music ducking, loudness, subtitles, chapters, Shorts |
| Thumbnail | `agents/package.py` | बड़ा text + चमकीला number card |
| SEO | `agents/package.py` | Title, description, tags, chapters, sources |
| Publishing | `agents/publisher.py` | YouTube API से upload + schedule + captions + AI disclosure |
| Analytics | `agents/analytics.py` → `refresh` | Views, watch time, subs, revenue |
| Optimization | `agents/analytics.py` → `optimize` | Data से सीख → `data/learnings.json` |

---

## 2. एक बार का सेटअप (क्रम से करें)

### Step 1 — फ़ोल्डर रखें
ZIP पर right-click → **Extract All** → जगह `C:\` चुनें। आपको `C:\yt-autopilot` फ़ोल्डर मिलेगा (छोटा path, बिना space के)। सारे commands इसी फ़ोल्डर से चलेंगे।

### Step 2 — Setup script चलाएँ
1. Start menu → **PowerShell** खोलें।
2. ये टाइप करें:
```powershell
cd C:\yt-autopilot
Set-ExecutionPolicy -Scope Process Bypass -Force
.\setup_windows.ps1
```
3. पहली बार यह Python, FFmpeg और Claude Code install करेगा, फिर कहेगा "CLOSE this PowerShell window"। PowerShell बंद करें, नया खोलें, और ऊपर के तीनों commands **दोबारा** चलाएँ।
4. दूसरी बार यह Python packages और voice model (~350 MB) डाउनलोड करेगा। 10–20 मिनट लग सकते हैं।

> अगर `winget` नहीं मिलता: Microsoft Store से **App Installer** अपडेट करें, फिर दोबारा चलाएँ।

### Step 3 — Claude Code में लॉग-इन (Pro प्लान से)
```powershell
claude
```
Browser खुलेगा → अपने Claude Pro अकाउंट से लॉग-इन करें → PowerShell में `/exit` टाइप करें।
**ज़रूरी:** अगर कभी पूछे कि API key इस्तेमाल करें, तो **No** चुनें। सिस्टम ख़ुद भी `ANTHROPIC_API_KEY` हटा देता है, ताकि कभी पैसे न कटें।

### Step 4 — आवाज़ चुनें
```powershell
.\.venv\Scripts\python.exe run.py voice-test
```
`output\voice_test\` में 8 फ़ाइलें बनेंगी (4 आवाज़ें × 2 स्पीड)। सुनें, फिर `config.yaml` में सबसे अच्छी लिखें:
```yaml
voice:
  voice: "hm_omega"   # या hf_alpha / hf_beta / hm_psi
  speed: 0.95
```
अगर कोई शब्द ग़लत बोला जाए, तो `config.yaml` के `lexicon` में जोड़ें (जैसे `"Zomato": "ज़ोमैटो"`)।

### Step 5 — Demo चलाएँ (बिना Claude, बिना upload)
```powershell
.\.venv\Scripts\python.exe run.py demo
```
लगभग 3–5 मिनट में 1.5 मिनट का demo वीडियो + 2 Shorts बनेंगे। फिर:
```powershell
.\dashboard.bat
```
Browser में `http://127.0.0.1:8050` खुलेगा। Demo वीडियो देखें, फिर उसे **Reject** कर दें (यह सिर्फ़ टेस्ट है)।

### Step 6 — YouTube चैनल बनाएँ
1. एक नया Google अकाउंट (सिर्फ़ इस बिज़नेस के लिए) → youtube.com → चैनल बनाएँ।
2. `config.yaml` में `channel.name` बदलें।
3. **Phone verify ज़रूर करें:** youtube.com/verify। इसके बिना custom thumbnails नहीं लगते।

### Step 7 — YouTube API (मुफ़्त) — सबसे लंबा step, ध्यान से
1. **console.cloud.google.com** पर उसी Google अकाउंट से जाएँ → ऊपर "Select project" → **New Project** → नाम `yt-autopilot` → Create।
2. बाएँ मेनू → **APIs & Services → Library** → इन दोनों को खोजकर **Enable** करें:
   - `YouTube Data API v3`
   - `YouTube Analytics API`
3. **APIs & Services → OAuth consent screen** (या "Google Auth Platform"):
   - User type: **External** → App name: `YT Autopilot` → अपना email → Save।
   - **Audience / Test users** में अपना वही Gmail जोड़ें।
   - फिर **Publish app → In production** दबाएँ। यह ज़रूरी है: "Testing" मोड में Google हर 7 दिन में लॉग-इन ख़त्म कर देता है और सिस्टम रुक जाएगा।
4. **Credentials → Create credentials → OAuth client ID** → Application type: **Desktop app** → Create → **Download JSON**।
5. उस फ़ाइल का नाम बदलकर `client_secret.json` करें और `C:\yt-autopilot\secrets\` में रखें।
6. अब:
```powershell
.\.venv\Scripts\python.exe run.py auth
```
Browser में "Google hasn't verified this app" आएगा। यह **आपका अपना ऐप** है, इसलिए **Advanced → Go to YT Autopilot (unsafe)** → सारी permissions Allow करें। Upload, analytics और captions के लिए ये ज़रूरी हैं।

### Step 8 — मुफ़्त stock footage keys
1. **pexels.com/api** → मुफ़्त अकाउंट → API key कॉपी करें।
2. (Backup) **pixabay.com/api/docs** → लॉग-इन → key दिखेगी।
3. `C:\yt-autopilot\.env` को Notepad में खोलें और लिखें:
```
PEXELS_API_KEY=आपकी_key
PIXABAY_API_KEY=आपकी_key
```

### Step 9 — Background music (मुफ़्त, copyright-safe)
YouTube Studio → **Audio Library** → ऐसे 8–10 calm/corporate tracks डाउनलोड करें जिन पर **"No attribution required"** लिखा हो → `C:\yt-autopilot\assets\music\` में रखें। Music के बिना भी सिस्टम चलता है।

### Step 10 — जाँच + automatic schedule चालू करें
```powershell
.\.venv\Scripts\python.exe run.py check
.\schedule_windows.ps1
```
`check` में सब **[OK]** होना चाहिए।

### Step 11 — पहला असली वीडियो (मैन्युअल, ताकि आप देख सकें)
```powershell
.\.venv\Scripts\python.exe run.py produce
```
इसमें 30–60 मिनट लगेंगे: Claude रिसर्च करेगा, फिर voice और render। फिर `dashboard.bat` → वीडियो देखें → Approve करें।

**पहले upload के बाद ये ज़रूर जाँचें:** YouTube Studio में वीडियो "Scheduled" दिखे। अगर वह **"Private (locked)"** दिखे, तो Google आपके API प्रोजेक्ट का मुफ़्त audit चाहता है। ऐसा हो तो मुझे बताएँ, मैं फ़ॉर्म भरने में मदद करूँगा। मौजूदा Google docs के मुताबिक़ अब यह lock नहीं लगता, लेकिन पहली बार पक्का कर लेना अच्छा है।

---

## 3. आपकी हफ़्ते की दिनचर्या

| दिन | आप क्या करें |
|---|---|
| **सोमवार और गुरुवार रात** | लैपटॉप **चार्जर में लगाकर Sleep** करें (Shut down नहीं)। रात 1:30 पर यह ख़ुद जागकर वीडियो बनाएगा। |
| **मंगल और शुक्र सुबह/दिन** | `dashboard.bat` खोलें → नया वीडियो → नीचे दी गई checklist → **Approve** |
| बाकी सब | अपने-आप होता है |

**15 मिनट की review checklist (डैशबोर्ड में भी दिखती है):**
1. वीडियो 1.5x स्पीड पर देखें। क्या आवाज़ ठीक है और कोई शब्द अटपटा तो नहीं?
2. "Sources" में 2–3 बड़े numbers खोलकर मिलाएँ।
3. Title ईमानदार है? Video वही देता है जो title कहता है?
4. Shorts अकेले समझ आते हैं?
5. कुछ ग़लत हो तो **Reject** करें और note में वजह लिखें।

अगर लैपटॉप रात को बंद रह गया, तो अगली बार चालू होने पर task अपने-आप चल जाएगा। अगर 4 वीडियो review के लिए रुके हैं, तो सिस्टम नए वीडियो बनाना रोक देता है, ताकि आपकी जाँच के बिना ढेर न लगे।

---

## 4. ईमानदारी से: क्या टेस्ट हुआ और क्या नहीं

**टेस्ट हो चुका है (मेरे Linux टेस्ट-कंप्यूटर पर):**
- पूरा pipeline चलता है: topic → script → असली Hindi Kokoro voice → animated visuals → 1080p video → subtitles → chapters → thumbnail → SEO → 2 vertical Shorts जिन पर Hindi captions burned हैं।
- Crash के बाद उसी step से resume होता है, शुरू से नहीं।
- Claude CLI wrapper (नकली `claude` के साथ), usage-limit पहचानना, scheduling slots, upload/analytics code (नकली YouTube के साथ) और dashboard: 9 automatic tests pass।

**अभी टेस्ट नहीं हुआ (आपके लैपटॉप/अकाउंट के बिना संभव नहीं):**
- असली Claude Pro के साथ रिसर्च और script। Prompts तैयार हैं, लेकिन पहला असली run आप Step 11 में करेंगे।
- असली YouTube upload, Pexels downloads और Windows Task Scheduler।
- आपके लैपटॉप पर speed। मेरे 2-core टेस्ट पर 10 मिनट की voice में लगभग 7 मिनट लगे; आपके लैपटॉप पर इसके आसपास या कम लगना चाहिए।

पहले real run में कोई error आए तो `logs\ytauto.log` की आख़िरी 50 लाइनें या dashboard का **Errors** पेज मुझे भेजें। मैं ठीक कर दूँगा।

---

## 5. मुफ़्त सीमाएँ (limits)

| चीज़ | सीमा | हमारा इस्तेमाल |
|---|---|---|
| Claude Pro | 5 घंटे की window + साप्ताहिक सीमा | ~6–10 calls/वीडियो। सीमा लगी तो सिस्टम रुककर अगली रात वहीं से चलता है। |
| YouTube Data API | 10,000 units/दिन + 100 uploads/दिन | ~1,500 units/दिन |
| Pexels / Pixabay | मुफ़्त, rate-limited | ~10–15 clips/वीडियो |
| Disk | — | ~1.5 GB/वीडियो (publish होने के 21 दिन बाद local files अपने-आप डिलीट) |
| RAM | Voice model ~1 GB | रात को Chrome वगैरह बंद रहें तो बेहतर |

---

## 6. आम समस्याएँ

| दिक्कत | हल |
|---|---|
| `claude` नहीं मिला | PowerShell बंद करके नया खोलें; या `winget install Anthropic.ClaudeCode` |
| "YouTube login expired" | Step 7.3 में **In production** किया? फिर `run.py auth` दोबारा |
| Thumbnail नहीं लगा | चैनल phone-verify करें (youtube.com/verify) |
| Usage limit | कुछ करने की ज़रूरत नहीं; अगली run में अपने-आप जारी |
| रात को task नहीं चला | लैपटॉप चार्जर में था? Sleep में था (shutdown नहीं)? Task Scheduler → YTAutopilot-Night → History |
| कोई शब्द ग़लत उच्चारण | `config.yaml` → `voice.lexicon` में जोड़ें |
| वीडियो रोकना | `.\schedule_windows.ps1 -Remove` |

---

## 7. ज़रूरी नियम (monetization बचाने के लिए)
- `require_review: true` ही रखें, कम से कम पहले 3 महीने।
- हफ़्ते में 2 से ज़्यादा लंबे वीडियो न बढ़ाएँ। ज़्यादा वीडियो "mass-produced" जोखिम बढ़ाते हैं।
- `contains_synthetic_media: true` रखें (AI voice disclosure)। YouTube के मुताबिक़ इससे reach या कमाई कम नहीं होती।
- Stock tips या "यह खरीदें" वाला content कभी नहीं। सिस्टम इसे रोकता है, फिर भी review में ध्यान रखें।
