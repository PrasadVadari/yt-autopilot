"""30-second style samples for the ₹1 crore flat hook: style B (motion graphics) and C (whiteboard).
Every element is drawn by code, so there is no copyright question. Timings follow the narration."""
import json
import math
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, "/home/claude/yt-repo")

W, H, FPS = 1920, 1080, 30
STYLE = sys.argv[1]  # motion | whiteboard
OUT = sys.argv[2]
VOICE = json.load(open("/tmp/samples/voice.json"))
DUR = VOICE["duration"]
S = [(s["start"], s["end"]) for s in VOICE["sentences"]]

FD = "/home/claude/yt-repo/assets/fonts/"
if STYLE == "whiteboard":
    BG, INK, MUTED = (250, 249, 244), (25, 25, 30), (120, 120, 125)
    ACC, ACC2, GOOD, BAD, LAND, BRICK, BANK = (230, 150, 20), (40, 120, 200), (60, 160, 90), (210, 70, 60), (120, 180, 90), (200, 110, 70), (70, 110, 190)
    F_HI = lambda s: ImageFont.truetype("/home/claude/yt-repo/assets/fonts/Kalam-Bold.ttf", s)
    F_NUM = F_HI
else:
    BG, INK, MUTED = (14, 23, 38), (244, 241, 234), (154, 168, 189)
    ACC, ACC2, GOOD, BAD, LAND, BRICK, BANK = (245, 184, 61), (61, 214, 198), (91, 214, 138), (240, 106, 106), (98, 178, 104), (214, 120, 80), (92, 140, 230)
    F_HI = lambda s: ImageFont.truetype(FD + "NotoSansDevanagari-Bold.ttf", s)
    F_NUM = lambda s: ImageFont.truetype(FD + "Poppins-ExtraBold.ttf", s)


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(t):
    t = clamp(t)
    return 1 - (1 - t) ** 3


def back(t):  # overshoot pop
    t = clamp(t)
    c = 1.70158
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


def prog(t, start, dur=0.6):
    return clamp((t - start) / dur)


def mix(c1, c2, a):
    return tuple(int(x + (y - x) * a) for x, y in zip(c1, c2))


def fade(c, a):
    return mix(BG, c, clamp(a))


# ---------------------------------------------------------------- drawing primitives
def wobble(pts, seed):
    """Whiteboard: hand-drawn look = tiny deterministic jitter."""
    if STYLE != "whiteboard":
        return pts
    out = []
    for i, (x, y) in enumerate(pts):
        out.append((x + 2.4 * math.sin(seed * 7.1 + i * 0.45), y + 2.4 * math.cos(seed * 3.3 + i * 0.4)))
    return out


def partial(pts, p):
    """First fraction p of a polyline (by length)."""
    if p >= 1:
        return pts
    seg = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
    total = sum(seg) * p
    out = [pts[0]]
    for (a, b), L in zip(zip(pts, pts[1:]), seg):
        if total >= L:
            out.append(b)
            total -= L
        else:
            f = total / L if L else 0
            out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
            break
    return out


def rect_pts(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def shape(d, pts, p, fill=None, width=6, color=INK, seed=1, alpha=1.0):
    """Motion style: shape fades/pops in (p = 0..1). Whiteboard: outline is drawn progressively, fill after."""
    if p <= 0:
        return
    pts = wobble(pts, seed)
    if STYLE == "whiteboard":
        if fill and p > 0.85:
            d.polygon(pts, fill=mix(BG, fill, 0.55 * (p - 0.85) / 0.15 * alpha))
        d.line(partial(pts, min(1, p / 0.85)), fill=fade(color, alpha), width=width, joint="curve")
    else:
        if fill:
            d.polygon(pts, fill=fade(fill, p * alpha))
        else:
            d.line(pts, fill=fade(color, p * alpha), width=width, joint="curve")


def circle_pts(cx, cy, r, n=40):
    return [(cx + r * math.cos(2 * math.pi * i / n - math.pi / 2), cy + r * math.sin(2 * math.pi * i / n - math.pi / 2)) for i in range(n + 1)]


def text(d, xy, s, size, color, a=1.0, anchor="mm", num=False):
    if a <= 0:
        return
    f = (F_NUM if num else F_HI)(int(size))
    d.text(xy, s, font=f, fill=fade(color, a), anchor=anchor)


def person(d, cx, cy, sc, p, color, hat=False, seed=3):
    shape(d, circle_pts(cx, cy - 95 * sc, 34 * sc), p, fill=color, seed=seed)
    body = [(cx - 52 * sc, cy + 70 * sc), (cx - 52 * sc, cy - 20 * sc), (cx - 30 * sc, cy - 48 * sc),
            (cx + 30 * sc, cy - 48 * sc), (cx + 52 * sc, cy - 20 * sc), (cx + 52 * sc, cy + 70 * sc), (cx - 52 * sc, cy + 70 * sc)]
    shape(d, body, p, fill=color, seed=seed + 1)
    if hat:
        hp = [(cx - 46 * sc, cy - 112 * sc), (cx - 40 * sc, cy - 140 * sc), (cx, cy - 152 * sc),
              (cx + 40 * sc, cy - 140 * sc), (cx + 46 * sc, cy - 112 * sc), (cx - 46 * sc, cy - 112 * sc)]
        shape(d, hp, p, fill=ACC, seed=seed + 2)


def building(d, cx, base, w, floors, p_floors, color, seed=5):
    fh = 62
    n = floors * ease(p_floors)
    full = int(n)
    for i in range(full + (1 if n - full > 0.05 else 0)):
        y1 = base - i * fh
        y0 = y1 - fh + 6
        pf = 1 if i < full else (n - full)
        shape(d, rect_pts(cx - w / 2, y0, cx + w / 2, y1), pf, fill=color, seed=seed + i)
        if pf >= 1:
            for k in range(3):
                wx = cx - w / 2 + 22 + k * (w - 44) / 3
                shape(d, rect_pts(wx, y0 + 14, wx + (w - 44) / 3 - 18, y1 - 16), 1, fill=fade(BG, 0.0) if STYLE != "whiteboard" else (255, 236, 160),
                      width=3, seed=seed + i * 3 + k)
    return base - n * fh


def bank(d, cx, base, sc, p, seed=40):
    roof = [(cx - 150 * sc, base - 230 * sc), (cx, base - 320 * sc), (cx + 150 * sc, base - 230 * sc), (cx - 150 * sc, base - 230 * sc)]
    shape(d, roof, p, fill=BANK, seed=seed)
    for k in range(4):
        x = cx - 120 * sc + k * 80 * sc
        shape(d, rect_pts(x, base - 220 * sc, x + 36 * sc, base - 30 * sc), p, fill=mix(BANK, INK if STYLE == "whiteboard" else (255, 255, 255), 0.25), seed=seed + k + 1)
    shape(d, rect_pts(cx - 165 * sc, base - 30 * sc, cx + 165 * sc, base), p, fill=BANK, seed=seed + 9)
    text(d, (cx, base - 255 * sc), "BANK", 40 * sc, (255, 255, 255) if STYLE != "whiteboard" else INK, a=p, num=True)


def note(d, cx, cy, sc, a=1.0, rot=0.0):
    w, h = 90 * sc, 48 * sc
    pts = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2), (-w / 2, -h / 2)]
    c, s = math.cos(rot), math.sin(rot)
    pts = [(cx + x * c - y * s, cy + x * s + y * c) for x, y in pts]
    d.polygon(pts, fill=fade(GOOD, a), outline=fade(INK if STYLE == "whiteboard" else (20, 60, 35), a))
    text(d, (cx, cy), "₹", 30 * sc, fade(INK if STYLE == "whiteboard" else (20, 60, 35), 1.0), a=a, num=True)


def bricks(d, x0, y0, p, seed=60):
    for r in range(3):
        for c in range(4 - (r % 2)):
            k = r * 4 + c
            pk = clamp(p * 12 - k)
            x = x0 + c * 70 + (35 if r % 2 else 0)
            y = y0 - r * 40
            shape(d, rect_pts(x, y - 34, x + 64, y), pk, fill=BRICK, width=4, seed=seed + k)


def land(d, cx, cy, p, seed=80):
    pts = [(cx - 170, cy + 30), (cx - 120, cy - 30), (cx - 40, cy - 45), (cx + 60, cy - 38), (cx + 150, cy - 50),
           (cx + 185, cy + 10), (cx + 150, cy + 50), (cx + 20, cy + 60), (cx - 110, cy + 55), (cx - 170, cy + 30)]
    shape(d, pts, p, fill=LAND, seed=seed)
    for k in range(3):
        tx = cx - 90 + k * 90
        shape(d, [(tx, cy + 5), (tx, cy - 25)], p, width=5, color=mix(LAND, INK, 0.5), seed=seed + k)


def arrow(d, a, b, p, color, width=8, seed=90):
    if p <= 0:
        return
    end = (a[0] + (b[0] - a[0]) * ease(p), a[1] + (b[1] - a[1]) * ease(p))
    shape(d, [a, end], 1, width=width, color=color, seed=seed)
    ang = math.atan2(end[1] - a[1], end[0] - a[0])
    hd = [(end[0] + 26 * math.cos(ang), end[1] + 26 * math.sin(ang)),
          (end[0] + 22 * math.cos(ang + 2.4), end[1] + 22 * math.sin(ang + 2.4)),
          (end[0] + 22 * math.cos(ang - 2.4), end[1] + 22 * math.sin(ang - 2.4))]
    d.polygon(hd, fill=color)


def stack(d, cx, base, amount_l, p, color=GOOD, label=None, a=1.0):
    """Stack of notes; height ∝ lakh amount (₹100 L = 420 px)."""
    h = 4.2 * amount_l * ease(p)
    shape(d, rect_pts(cx - 95, base - h, cx + 95, base), 1 if p > 0 else 0, fill=color, width=5, alpha=a)
    for y in range(int(base - 12), int(base - h), -22):
        d.line([(cx - 95, y), (cx + 95, y)], fill=fade(mix(color, INK if STYLE == "whiteboard" else BG, 0.35), a), width=2)
    if label and p > 0.3:
        text(d, (cx, base - h - 40), label, 52, INK, a=a * prog(p, 0.3, 0.5), num=True)
    return base - h


# ---------------------------------------------------------------- the 30-second story
def frame(t):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    if STYLE != "whiteboard":  # subtle vignette grid for depth
        for x in range(0, W, 96):
            d.line([(x, 0), (x, H)], fill=mix(BG, MUTED, 0.05), width=1)
    base = 860
    s0, s1, s2, s3, s4, s5, s6, s7, s8, s9, s10, s11 = [a for a, _ in S]
    e11 = S[11][1]

    # Act 1: Rohit + the flat (0 - 7.3 s)
    if t < s2 + 0.4:
        out = 1 - prog(t, s2, 0.4)
        px = 420 - 300 * (1 - ease(prog(t, 0.0, 0.7)))
        person(d, px, base - 70, 1.3, prog(t, 0.0, 0.7) * out, ACC2, seed=3)
        text(d, (px, base + 60), "रोहित", 54, INK, a=prog(t, 0.4) * out)
        top = building(d, 1000, base, 300, 6, prog(t, 0.2, 2.2) * (1 if out > 0 else 0), mix(MUTED, BG, 0.35) if STYLE != "whiteboard" else (205, 215, 235), seed=10)
        pt = back(prog(t, 1.6, 0.6)) * out
        if pt > 0:
            tag = [(1000 - 150 * pt, top - 120), (1000 + 150 * pt, top - 120), (1000 + 150 * pt, top - 30), (1000 - 150 * pt, top - 30), (1000 - 150 * pt, top - 120)]
            shape(d, tag, 1, fill=ACC, seed=20)
            text(d, (1000, top - 75), "₹1 CRORE", 50 * max(pt, 0.1), BG if STYLE != "whiteboard" else INK, num=True)
        # builder + flying notes (s1)
        pb = prog(t, s1, 0.6) * out
        person(d, 1560, base - 70, 1.3, pb, BRICK, hat=True, seed=30)
        text(d, (1560, base + 60), "बिल्डर", 54, INK, a=pb)
        if t > s1 + 0.4:
            for k in range(7):
                q = ((t - s1 - 0.4) * 0.8 + k / 7) % 1
                x = px + 80 + (1480 - px - 80) * q
                y = base - 200 - 160 * math.sin(math.pi * q)
                note(d, x, y, 0.9, a=out * (1 if q < 0.9 else (1 - q) * 10), rot=q * 3)
            bub = prog(t, s1 + 0.8, 0.5) * out
            if bub > 0:
                shape(d, circle_pts(px + 170, base - 430, 150 * bub), 1, fill=(255, 255, 255) if STYLE == "whiteboard" else mix(BG, INK, 0.12), seed=41)
                text(d, (px + 170, base - 452), "सारा पैसा", 40, INK, a=bub)
                text(d, (px + 170, base - 400), "बिल्डर को?", 40, INK, a=bub)

    # Act 2: split the ₹1 crore (7.3 - 19.8 s)
    if s2 <= t < s8 + 0.4:
        out = 1 - prog(t, s8, 0.4)
        pin = prog(t, s2 + 0.1, 0.8)
        text(d, (W / 2, 120), "एक करोड़ कहाँ जाता है?", 66, INK, a=pin * out)
        text(d, (W / 2, 190), "एक आम हिसाब (illustrative)", 34, MUTED, a=pin * out)
        cx_total, cx_b, cx_l, cx_p = 330, 830, 1230, 1630
        # remaining stack shrinks as slices leave
        left = 100.0
        p_b, p_l, p_p = ease(prog(t, s3, 1.2)), ease(prog(t, s5, 1.0)), ease(prog(t, s6 + 0.8, 0.8))
        left -= 30 * p_b + 40 * p_l + 7 * p_p
        stack(d, cx_total, base, left, pin, label=f"₹{left:.0f} L", a=out)
        text(d, (cx_total, base + 60), "बाकी: GST, मंज़ूरी, मार्केटिंग" if p_p > 0.5 else "कुल", 34, MUTED, a=out)
        if p_b > 0:
            bricks(d, cx_b - 140, base - 470, prog(t, s3, 1.5))
            stack(d, cx_b, base, 30, p_b, color=BRICK, label=f"₹{30 * p_b:.0f} L", a=out)
            text(d, (cx_b, base + 60), "ईंट-सीमेंट-मज़दूरी", 38, INK, a=out * p_b)
        if p_l > 0:
            land(d, cx_l, base - 560, prog(t, s5, 0.8))
            stack(d, cx_l, base, 40, p_l, color=LAND, label=f"₹{40 * p_l:.0f} L", a=out)
            text(d, (cx_l, base + 60), "ज़मीन", 40, INK, a=out * p_l)
        pb = prog(t, s6, 0.6) * out
        if pb > 0:
            person(d, cx_p, base - 330, 0.9, pb, BRICK, hat=True, seed=50)
            stack(d, cx_p, base, 7, p_p, color=ACC, label=f"₹{7 * p_p:.0f} L", a=out)
            text(d, (cx_p, base + 60), "बिल्डर का मुनाफ़ा", 38, INK, a=out * pb)
            if p_p > 0.9:
                text(d, (cx_p, base - 120), "बस इतना!", 44, BAD, a=out * prog(t, s7 + 0.6, 0.4))

    # Act 3: the big question + the bank (19.8 - 34 s)
    if t >= s8:
        pq = prog(t, s8, 0.5) * (1 - prog(t, s9, 0.4))
        if pq > 0:
            sz = 380 * back(pq) * (1 + 0.04 * math.sin(t * 8))
            text(d, (W / 2, H / 2 - 40), "?", sz, ACC, num=True)
            text(d, (W / 2, H / 2 + 230), "असली कमाई किसकी?", 64, INK, a=pq)
    if t >= s9:
        pin = prog(t, s9, 0.8)
        out = 1 - prog(t, s11, 0.5)
        bank(d, 1500, base, 1.25, pin * out)
        person(d, 380, base - 70, 1.3, pin * out, ACC2, seed=3)
        text(d, (380, base + 60), "रोहित", 54, INK, a=pin * out)
        pa = prog(t, s9 + 0.9, 1.0) * out
        arrow(d, (1290, base - 330), (560, base - 330), pa, BANK)
        text(d, (925, base - 395), "लोन ₹80 L", 56, BANK, a=pa, num=False)
        # interest flows back for 20 years
        if t > s10:
            pf = out
            for k in range(9):
                q = ((t - s10) * 0.7 + k / 9) % 1
                x = 520 + (1300 - 520) * q
                y = base - 140 - 90 * math.sin(math.pi * q)
                note(d, x, y, 0.75, a=pf * (1 if q < 0.9 else (1 - q) * 10))
            pc = clamp((t - s10) / (S[10][1] - s10))
            yrs = 2026 + int(20 * pc)
            amt = 87 * ease(pc)
            text(d, (925, 220), f"{yrs}", 64, MUTED, a=pf, num=True)
            text(d, (925, 330), f"ब्याज: ₹{amt:.0f} लाख", 92, BAD, a=pf)
    # Act 4: flat vs interest (31.3 s - end)
    if t >= s11:
        p = prog(t, s11, 1.2)
        text(d, (W / 2, 140), "फ़्लैट बनाम ब्याज", 70, INK, a=prog(t, s11, 0.5))
        for i, (lab, val, col) in enumerate([("फ़्लैट की कीमत", 100, MUTED), ("बैंक का ब्याज", 87, BAD)]):
            x = 720 + i * 480
            top = stack(d, x, base, val * 1.2, p, color=col, label=f"₹{val * ease(p):.0f} L")
            text(d, (x, base + 60), lab, 44, INK, a=prog(t, s11, 0.5))
        text(d, (W / 2, 215), "₹80 L loan · 20 yrs · 8.5% · illustrative estimate", 30, MUTED, a=prog(t, s11 + 0.8, 0.5), num=True)
    return img


def main():
    n = int(DUR * FPS)
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                             "-pix_fmt", "yuv420p", OUT], stdin=subprocess.PIPE)
    for i in range(n):
        proc.stdin.write(frame(i / FPS).tobytes())
    proc.stdin.close()
    proc.wait()


if __name__ == "__main__":
    if len(sys.argv) > 3:  # preview single frames: anim.py style out.png t1 t2 ...
        for tt in sys.argv[3:]:
            frame(float(tt)).save(OUT.replace(".png", f"_{tt}.png"))
    else:
        main()
