"""Fake Claude replies for `python run.py demo` — tests the whole machine without using your Claude limits.
The demo numbers are illustrative only (titles say DEMO); never publish the demo video."""
from __future__ import annotations

import copy

DEMO_SCRIPT = {
    "working_title": "DEMO: How quick commerce makes money",
    "summary": "Demo script used to test the pipeline. Explains the cost structure of a 10-minute delivery order.",
    "scenes": [
        {"id": 1, "section": "Hook", "narration": "दस मिनट में दूध और ब्रेड आपके दरवाज़े पर। सुनने में जादू लगता है, लेकिन हर ऑर्डर के पीछे एक पूरा हिसाब चलता है। सवाल यह है कि इस जादू का बिल कौन भरता है?",
         "visual": {"type": "title", "text": "Who pays for 10-minute delivery?", "subtitle": "Demo episode"}},
        {"id": 2, "section": "Hook", "narration": "मान लीजिए आपका ऑर्डर पाँच सौ रुपये का है। कंपनी के हाथ में इसमें से सिर्फ़ एक छोटा हिस्सा आता है।",
         "visual": {"type": "stat", "value": "₹500", "label": "Average order (demo)", "trend": "none"}},
        {"id": 3, "section": "The money trail", "narration": "पहला खर्च है सामान ख़ुद। दूसरा है डार्क स्टोर का किराया। तीसरा है डिलीवरी पार्टनर का भुगतान। और चौथा, वो डिस्काउंट जो आपको ऐप पर दिखता है।",
         "visual": {"type": "list", "title": "Where your rupee goes", "items": ["Product cost", "Dark store rent", "Rider payout", "Discounts"]}},
        {"id": 4, "section": "The money trail", "narration": "अगर इसे ग्राफ़ में देखें, तो सबसे बड़ा हिस्सा सामान की कीमत का है। बाकी खर्च छोटे दिखते हैं, लेकिन मिलकर मुनाफ़ा खा जाते हैं।",
         "visual": {"type": "chart", "kind": "bar", "title": "Cost per ₹100 order (demo data)", "labels": ["Product", "Rider", "Store", "Discount", "Margin"], "values": [78, 8, 6, 5, 3], "unit": "₹", "highlight": 4}},
        {"id": 5, "section": "Growth", "narration": "फिर भी कंपनियाँ तेज़ी से बढ़ रही हैं, क्योंकि जितने ज़्यादा ऑर्डर, उतना कम खर्च प्रति ऑर्डर।",
         "visual": {"type": "chart", "kind": "line", "title": "Orders per store per day (demo)", "labels": ["Y1", "Y2", "Y3", "Y4"], "values": [400, 900, 1500, 2100], "unit": "orders"}},
        {"id": 6, "section": "Growth", "narration": "यही वजह है कि शहरों में हर कुछ किलोमीटर पर नए डार्क स्टोर खुल रहे हैं।",
         "visual": {"type": "stock", "query": "warehouse shelves delivery", "caption": "Dark stores everywhere"}},
        {"id": 7, "section": "Two models", "narration": "पुराने ई-कॉमर्स और क्विक कॉमर्स में फ़र्क़ साफ़ है। एक में बड़ा गोदाम और लंबा इंतज़ार, दूसरे में छोटा स्टोर और तुरंत डिलीवरी।",
         "visual": {"type": "compare", "title": "Two ways to deliver", "left": {"name": "E-commerce", "points": ["Big warehouses", "1-3 day delivery", "Huge range"]}, "right": {"name": "Quick commerce", "points": ["Small dark stores", "10-minute delivery", "Daily essentials"]}}},
        {"id": 8, "section": "Two models", "narration": "इस सफ़र को एक टाइमलाइन में देखें, तो बदलाव बहुत तेज़ी से आया है।",
         "visual": {"type": "timeline", "title": "How it changed (demo)", "items": [{"when": "Y1", "what": "First dark stores"}, {"when": "Y2", "what": "Ten-minute promise"}, {"when": "Y3", "what": "Price war"}, {"when": "Y4", "what": "Focus on profit"}]}},
        {"id": 9, "section": "Takeaway", "narration": "तो अगली बार जब ऑर्डर दस मिनट में आए, तो याद रखिए, असली खेल ऑर्डर की संख्या और हर रुपये के हिसाब का है। यह जानकारी सिर्फ़ समझने के लिए है, निवेश सलाह नहीं।",
         "visual": {"type": "quote", "text": "Speed is the product, but volume pays the bills.", "by": "Demo narrator"}},
    ],
    "sources": [{"title": "Demo source (replace in real runs)", "url": "https://example.com/demo", "used_for": "demo numbers"}],
    "shorts": [{"scene_ids": [2, 3, 4], "hook_narration": "पाँच सौ रुपये के ऑर्डर में कंपनी को कितना मिलता है?", "hook_text": "WHO GETS YOUR ₹500?"},
               {"scene_ids": [7, 8], "hook_narration": "ई-कॉमर्स और क्विक कॉमर्स में असली फ़र्क़ क्या है?", "hook_text": "10 MIN VS 3 DAYS"}],
    "thumbnail_idea": {"text": "10 MIN DELIVERY KA SACH", "highlight": "SACH", "visual_scene_id": 4},
}


IMAGE_QUERIES = ["delivery rider scooter city", "grocery warehouse shelves", "milk bread kitchen table",
                 "smartphone shopping app hand", "city traffic evening", "cash notes counting"]


def to_v2(script: dict) -> dict:
    """Demo shot list: each sentence becomes one beat (image / the scene's graphic / punchline)."""
    import re
    out = copy.deepcopy(script)
    out["open_loop"] = "Who really pays for the magic?"
    for i, sc in enumerate(out["scenes"]):
        parts = [p.strip() + " " for p in re.split(r"(?<=[।?])\s+", sc["narration"]) if p.strip()]
        vis = sc.pop("visual", {"type": "title", "text": sc.get("section", "")})
        if vis.get("type") == "stock":
            vis = {"type": "image", "query": vis.get("query", ""), "caption": vis.get("caption", "")}
        beats = []
        for k, txt in enumerate(parts):
            if k == 0:
                v = vis
            elif k % 2 == 1:
                v = {"type": "image", "query": IMAGE_QUERIES[(i + k) % len(IMAGE_QUERIES)], "caption": "",
                     "motion": ["zoom_in", "pan_left", "zoom_out", "pan_right"][(i + k) % 4]}
            else:
                v = {"type": "kinetic", "words": "WHO PAYS THE BILL", "accent": "PAYS"}
            beats.append({"text": txt, "visual": v})
        sc["beats"] = beats
        sc["emphasis"] = [w for w in sc["narration"].split()[:12] if len(w) > 4][:2]
    return out


def handler(task: str, prompt: str):
    if task in ("script", "fix_script", "critic", "retention") and ("SHOT LIST RULES" in prompt or '"beats"' in prompt):
        v2 = to_v2(DEMO_SCRIPT)
        if task == "critic":
            return {"issues_found": ["demo: none"], "script": v2}
        if task == "retention":
            return {"changes": ["demo: none"], "script": v2}
        return v2
    if task == "topics":
        return {"candidates": [
            {"topic": "DEMO: How quick commerce makes money", "angle": "follow one ₹500 order", "why_now": "demo",
             "demand": 5, "competition_gap": 4, "data_availability": 4, "evergreen": 4, "advertiser_value": 4,
             "risk_notes": "none", "key_sources": ["https://example.com/demo"]}]}
    if task in ("script", "fix_script"):
        return copy.deepcopy(DEMO_SCRIPT)
    if task == "critic":
        return {"issues_found": ["demo: none"], "script": copy.deepcopy(DEMO_SCRIPT)}
    if task == "seo":
        return {"titles": ["DEMO: 10 Minute Delivery Ka Asli Hisaab | Quick Commerce Explained"], "best": 0,
                "description_intro": "Demo video: quick commerce ka business model simple Hinglish mein.",
                "tags": ["quick commerce", "business model hindi", "demo"], "hashtags": ["#Business", "#Hindi", "#Demo"],
                "pinned_comment": "Aap kitni baar 10-minute delivery use karte ho?", "thumbnail_text": "10 MIN KA SACH",
                "thumbnail_highlight": "SACH", "short_titles": ["₹500 order mein company ko kya milta hai?", "10 min vs 3 din delivery"]}
    if task == "optimize":
        return {"insights": ["demo"], "do_more": [], "avoid": [], "title_patterns": [], "best_structures": [],
                "hook_advice": "demo", "ideal_length_minutes": 10, "confidence": "low"}
    if task == "niche_review":
        return {"verdict": "keep", "reasoning": "demo", "new_seed_keywords": [], "subniches_to_test": [], "warnings": []}
    raise ValueError(f"no mock for task {task}")


DEMO_OVERRIDES = {
    "claude.mock": True,
    "quality.min_scenes": 5,
    "quality.min_words": 50,
    "quality.min_sources": 1,
    "quality.max_similarity": 1.0,
    "stock.max_stock_share": 0.5,
}
