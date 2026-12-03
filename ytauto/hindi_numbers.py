"""Convert digits in Hindi narration into spoken Hindi words, so the TTS never reads numbers badly.
Example: "₹1,20,000 करोड़ 2024 में 12.5%" -> "एक लाख बीस हज़ार रुपये करोड़ दो हज़ार चौबीस में बारह दशमलव पाँच प्रतिशत"
"""
from __future__ import annotations

import re

_UNITS = ("शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
          "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस "
          "पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस "
          "सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ "
          "इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर "
          "पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी "
          "सत्तासी अट्ठासी नवासी नब्बे इक्यानबे बानबे तिरानबे चौरानबे पचानबे छियानबे सत्तानबे अट्ठानबे "
          "निन्यानबे").split()
assert len(_UNITS) == 100


def int_to_hindi(n: int) -> str:
    if n < 0:
        return "माइनस " + int_to_hindi(-n)
    if n < 100:
        return _UNITS[n]
    parts = []
    for value, name in ((10**7, "करोड़"), (10**5, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if n >= value:
            q, n = divmod(n, value)
            parts.append(f"{int_to_hindi(q)} {name}")
    if n:
        parts.append(_UNITS[n])
    return " ".join(parts)


def _num_to_words(token: str) -> str:
    token = token.replace(",", "")
    if "." in token:
        whole, frac = token.split(".", 1)
        frac_words = " ".join(_UNITS[int(d)] for d in frac if d.isdigit())
        return f"{int_to_hindi(int(whole or 0))} दशमलव {frac_words}"
    return int_to_hindi(int(token))


_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d+))?")


def numbers_to_hindi(text: str) -> str:
    # "₹500" -> "500 रुपये" (placed after the number)
    text = re.sub(r"₹\s*([\d,\.]+)(\s*(?:करोड़|लाख|हज़ार|crore|lakh))?",
                  lambda m: f"{m.group(1)}{m.group(2) or ''} रुपये", text)
    text = text.replace("%", " प्रतिशत")

    def repl(m: re.Match) -> str:
        whole = m.group(1)
        frac = m.group(2)
        return _num_to_words(whole + ("." + frac if frac else ""))

    return _NUM.sub(repl, text)
