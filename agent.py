import asyncio
import csv
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from html import unescape
from pathlib import Path
import edge_tts
from PIL import Image, ImageDraw, ImageFont


WIDTH, HEIGHT = 1080, 1920
FPS = 24
OUTPUT_VIDEO = "output_reel.mp4"
OUTPUT_JSON = "latest_content.json"

PAYMENTS_CSV = os.getenv("PAYMENTS_FILE", "payments.csv")
DOCS_SHARE_URL = os.getenv("DOCS_SHARE_URL", "").strip()
TARGET_DAY = os.getenv("TARGET_DAY", "").strip()

HASHTAG_TEXT = os.getenv("HASHTAG_TEXT", "#PhoneUnder30K").strip()
TARGET_AMOUNT = float(os.getenv("TARGET_AMOUNT", "30000"))
TOTAL_DAYS = int(os.getenv("TOTAL_DAYS", "60"))
FOLLOWERS_TEXT = os.getenv("FOLLOWERS_TEXT", "740 FOLLOWERS").strip()
VIEWS_TEXT = os.getenv("VIEWS_TEXT", "163K VIEWS").strip()
QR_IMAGE_PATH = os.getenv("QR_IMAGE_PATH", "").strip()
VOICE_NAME = os.getenv("VOICE_NAME", "hi-IN-MadhurNeural").strip()

# Customizable theme colors (default warm cream + brown ground + dark blue hoodie)
BG_TOP_COLOR = (238, 214, 173)
BG_GROUND_COLOR = (138, 96, 60)
HOODIE_COLOR = (27, 46, 84)
HOODIE_DARK = (18, 30, 56)


def fmt_rs(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return f"Rs {int(round(val)):,}"
    return f"Rs {val:,.2f}"


def fmt_inr_short(val: float) -> str:
    if abs(val - round(val)) < 1e-6:
        return f"₹{int(round(val))}"
    return f"₹{val:.2f}"


def load_font(size: int, bold: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
        if bold
        else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def draw_centered_text(draw, text, center_x, y, font, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    w = bbox[2] - bbox[0]
    draw.text((center_x - w // 2, y), text, font=font, fill=fill)
    return bbox[3] - bbox[1]


def draw_wrapped_centered(draw, text, center_x, y, max_width, font, fill, line_gap=10):
    words = text.split()
    lines = []
    cur = ""
    for w in words:
        test = f"{cur} {w}".strip()
        bb = draw.textbbox((0, 0), test, font=font)
        if bb[2] - bb[0] <= max_width:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)

    cy = y
    for line in lines:
        h = draw_centered_text(draw, line, center_x, cy, font, fill)
        cy += h + line_gap
    return cy


def extract_doc_id(url: str) -> str:
    m = re.search(r"/document/d/([a-zA-Z0-9-_]+)", url)
    return m.group(1) if m else ""


def parse_payment_line(line: str):
    cleaned = line.strip()
    if not cleaned:
        return None
    m = re.match(
        r"^([^,:\-–—|]+?)\s*(?:,|:|\-|–—|\|)\s*(?:₹|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*$",
        cleaned,
        flags=re.IGNORECASE,
    )
    if not m:
        return None
    name = m.group(1).strip()
    raw_amt = m.group(2).strip()
    if name.lower() in {"name", "contributor", "naam"}:
        return None
    try:
        amt_val = float(raw_amt)
        if amt_val.is_integer():
            amt_val = int(amt_val)
        return {"name": name, "amount": amt_val}
    except ValueError:
        return None


def parse_day_sections(raw_text: str):
    sections: dict[int, list[dict]] = {}
    current_day: int | None = None
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        dm = re.match(r"^(?:day|din)\s*[-:#]?\s*(\d+)\b", s, flags=re.IGNORECASE)
        if dm:
            current_day = int(dm.group(1))
            sections.setdefault(current_day, [])
            continue
        entry = parse_payment_line(s)
        if entry:
            key = current_day if current_day is not None else 2
            sections.setdefault(key, []).append(entry)
    return sections


def fetch_payments_from_doc(doc_url: str, target_day_str: str = ""):
    if not doc_url:
        return [], None
    doc_id = extract_doc_id(doc_url)
    urls = []
    if doc_id:
        urls.append(f"https://docs.google.com/document/d/{doc_id}/export?format=txt")
    urls.append(doc_url)

    text = ""
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
            if "<html" in body.lower() or "<body" in body.lower():
                text = unescape(re.sub(r"<[^>]+>", "\n", body))
            else:
                text = body
            if text.strip():
                break
        except Exception:
            continue

    if not text.strip():
        return [], None

    sections = parse_day_sections(text)
    days = sorted([d for d, items in sections.items() if items])
    if not days:
        return [], None

    if target_day_str.isdigit():
        chosen = int(target_day_str)
        return sections.get(chosen, []), chosen

    latest = days[-1]
    return sections[latest], latest


def read_current_payments(csv_path: str):
    p = Path(csv_path)
    if not p.exists():
        return []
    entries = []
    with p.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames:
            lower = {k.lower().strip(): k for k in reader.fieldnames}
            ncol = lower.get("name") or lower.get("contributor")
            acol = lower.get("amount") or lower.get("rupees") or lower.get("inr")
            if ncol and acol:
                for row in reader:
                    nm = (row.get(ncol) or "").strip()
                    am = (row.get(acol) or "").replace("₹", "").replace(",", "").strip()
                    if nm and am:
                        try:
                            val = float(am)
                            if val.is_integer():
                                val = int(val)
                            entries.append({"name": nm, "amount": val})
                        except ValueError:
                            continue
                return entries
    with p.open("r", encoding="utf-8") as f:
        for line in f:
            e = parse_payment_line(line)
            if e:
                entries.append(e)
    return entries


def draw_character(draw, cx, base_y, mood="happy", wave_left=False):
    # Legs & shoes
    draw.rectangle([cx - 58, base_y - 170, cx - 18, base_y - 28], fill=HOODIE_COLOR, outline=(20, 20, 20), width=4)
    draw.rectangle([cx + 18, base_y - 170, cx + 58, base_y - 28], fill=HOODIE_COLOR, outline=(20, 20, 20), width=4)
    draw.rounded_rectangle([cx - 72, base_y - 34, cx - 10, base_y], radius=14, fill=(245, 245, 245), outline=(20, 20, 20), width=4)
    draw.rounded_rectangle([cx + 10, base_y - 34, cx + 72, base_y], radius=14, fill=(245, 245, 245), outline=(20, 20, 20), width=4)

    # Torso / Hoodie
    draw.rounded_rectangle([cx - 105, base_y - 390, cx + 105, base_y - 160], radius=36, fill=HOODIE_COLOR, outline=(20, 20, 20), width=5)
    draw.line([(cx, base_y - 350), (cx, base_y - 165)], fill=HOODIE_DARK, width=4)
    draw.rounded_rectangle([cx - 60, base_y - 235, cx + 60, base_y - 180], radius=14, fill=HOODIE_DARK)

    # Arms
    if wave_left:
        draw.line([(cx - 105, base_y - 345), (cx - 175, base_y - 470)], fill=HOODIE_COLOR, width=32)
        draw.ellipse([cx - 202, base_y - 505, cx - 148, base_y - 450], fill=(255, 214, 175), outline=(20, 20, 20), width=4)
        draw.line([(cx + 105, base_y - 345), (cx + 150, base_y - 245)], fill=HOODIE_COLOR, width=32)
        draw.ellipse([cx + 125, base_y - 265, cx + 175, base_y - 215], fill=(255, 214, 175), outline=(20, 20, 20), width=4)
    elif mood == "surprised":
        draw.line([(cx - 105, base_y - 345), (cx - 165, base_y - 260)], fill=HOODIE_COLOR, width=32)
        draw.ellipse([cx - 190, base_y - 280, cx - 140, base_y - 230], fill=(255, 214, 175), outline=(20, 20, 20), width=4)
        draw.line([(cx + 105, base_y - 345), (cx + 170, base_y - 455)], fill=HOODIE_COLOR, width=32)
        draw.ellipse([cx + 145, base_y - 485, cx + 195, base_y - 435], fill=(255, 214, 175), outline=(20, 20, 20), width=4)
        # Broken phone in right hand
        draw.rounded_rectangle([cx + 165, base_y - 575, cx + 245, base_y - 445], radius=14, fill=(32, 36, 48), outline=(15, 15, 15), width=4)
        draw.line([(cx + 175, base_y - 555), (cx + 235, base_y - 470)], fill=(235, 242, 255), width=3)
        draw.line([(cx + 232, base_y - 550), (cx + 180, base_y - 475)], fill=(235, 242, 255), width=3)
    else:
        draw.line([(cx - 105, base_y - 345), (cx - 155, base_y - 255)], fill=HOODIE_COLOR, width=32)
        draw.ellipse([cx - 180, base_y - 275, cx - 130, base_y - 225], fill=(255, 214, 175), outline=(20, 20, 20), width=4)
        draw.line([(cx + 105, base_y - 345), (cx + 155, base_y - 255)], fill=HOODIE_COLOR, width=32)
        draw.ellipse([cx + 130, base_y - 275, cx + 180, base_y - 225], fill=(255, 214, 175), outline=(20, 20, 20), width=4)

    # Head
    head_cy = base_y - 485
    draw.ellipse([cx - 92, head_cy - 95, cx + 92, head_cy + 95], fill=(255, 214, 175), outline=(20, 20, 20), width=5)

    # Spiky hair
    hair_pts = [
        (cx - 88, head_cy - 45),
        (cx - 75, head_cy - 125),
        (cx - 35, head_cy - 92),
        (cx - 5, head_cy - 140),
        (cx + 30, head_cy - 92),
        (cx + 75, head_cy - 125),
        (cx + 88, head_cy - 45),
    ]
    draw.polygon(hair_pts, fill=(24, 28, 38), outline=(15, 15, 15))

    # Eyes & expression
    if mood == "surprised":
        draw.ellipse([cx - 48, head_cy - 28, cx - 14, head_cy + 8], fill=(255, 255, 255), outline=(20, 20, 20), width=3)
        draw.ellipse([cx + 14, head_cy - 28, cx + 48, head_cy + 8], fill=(255, 255, 255), outline=(20, 20, 20), width=3)
        draw.ellipse([cx - 36, head_cy - 16, cx - 26, head_cy - 6], fill=(20, 20, 20))
        draw.ellipse([cx + 26, head_cy - 16, cx + 36, head_cy - 6], fill=(20, 20, 20))
        draw.ellipse([cx - 18, head_cy + 24, cx + 18, head_cy + 62], fill=(180, 55, 55), outline=(20, 20, 20), width=3)
    elif mood == "sad":
        draw.arc([cx - 52, head_cy - 22, cx - 14, head_cy + 8], start=190, end=350, fill=(20, 20, 20), width=4)
        draw.arc([cx + 14, head_cy - 22, cx + 52, head_cy + 8], start=190, end=350, fill=(20, 20, 20), width=4)
        draw.arc([cx - 32, head_cy + 34, cx + 32, head_cy + 66], start=190, end=350, fill=(20, 20, 20), width=4)
        # Rain cloud above head
        draw.rounded_rectangle([cx - 105, head_cy - 225, cx + 105, head_cy - 160], radius=32, fill=(95, 108, 128), outline=(30, 35, 45), width=4)
        for rx in [cx - 65, cx - 15, cx + 35, cx + 75]:
            draw.line([(rx, head_cy - 150), (rx - 10, head_cy - 115)], fill=(70, 155, 245), width=4)
    elif mood == "stressed":
        draw.line([(cx - 50, head_cy - 32), cx - 16, head_cy - 14], fill=(20, 20, 20), width=4)
        draw.line([(cx + 50, head_cy - 32), cx + 16, head_cy - 14], fill=(20, 20, 20), width=4)
        draw.ellipse([cx - 42, head_cy - 12, cx - 22, head_cy + 8], fill=(20, 20, 20))
        draw.ellipse([cx + 22, head_cy - 12, cx + 42, head_cy + 8], fill=(20, 20, 20))
        draw.rounded_rectangle([cx - 34, head_cy + 28, cx + 34, head_cy + 54], radius=10, fill=(255, 255, 255), outline=(20, 20, 20), width=3)
    else:
        draw.ellipse([cx - 42, head_cy - 22, cx - 18, head_cy + 4], fill=(20, 20, 20))
        draw.ellipse([cx + 18, head_cy - 22, cx + 42, head_cy + 4], fill=(20, 20, 20))
        draw.arc([cx - 36, head_cy + 14, cx + 36, head_cy + 54], start=15, end=165, fill=(20, 20, 20), width=5)


def draw_fund_jar(draw, x, y, collected_val):
    draw.rounded_rectangle([x, y, x + 170, y + 210], radius=24, fill=(245, 248, 252), outline=(35, 42, 58), width=5)
    draw.rounded_rectangle([x - 10, y - 24, x + 180, y + 12], radius=10, fill=(220, 58, 58), outline=(35, 42, 58), width=4)
    draw.rounded_rectangle([x + 14, y + 65, x + 156, y + 145], radius=12, fill=(255, 232, 165), outline=(80, 65, 30), width=3)
    f_lbl = load_font(22, bold=True)
    f_amt = load_font(24, bold=True)
    draw_centered_text(draw, "PHONE FUND", x + 85, y + 76, f_lbl, (30, 30, 30))
    draw_centered_text(draw, fmt_rs(collected_val), x + 85, y + 106, f_amt, (20, 20, 20))


def draw_qr_card(draw, cx, top_y):
    card_w, card_h = 540, 610
    x0 = cx - card_w // 2
    draw.rounded_rectangle([x0, top_y, x0 + card_w, top_y + card_h], radius=28, fill=(255, 236, 158), outline=(40, 40, 40), width=4)

    qr_box_size = 390
    qx0 = cx - qr_box_size // 2
    qy0 = top_y + 32
    draw.rectangle([qx0, qy0, qx0 + qr_box_size, qy0 + qr_box_size], fill=(255, 255, 255), outline=(30, 30, 30), width=3)

    if QR_IMAGE_PATH and os.path.exists(QR_IMAGE_PATH):
        qr_img = Image.open(QR_IMAGE_PATH).convert("RGB").resize((qr_box_size - 24, qr_box_size - 24))
        draw._image.paste(qr_img, (qx0 + 12, qy0 + 12))
    else:
        # Clean deterministic QR-like grid placeholder when no QR image is provided
        cells = 15
        cell_px = (qr_box_size - 32) // cells
        gx0, gy0 = qx0 + 16, qy0 + 16
        for r in range(cells):
            for c in range(cells):
                is_finder = (r < 5 and c < 5) or (r < 5 and c >= cells - 5) or (r >= cells - 5 and c < 5)
                if is_finder:
                    border = max(r, c) if r < 5 and c < 5 else 0
                    fill_cell = ((r in {0, 4, cells - 5, cells - 1} or c in {0, 4, cells - 5, cells - 1}) or (2 <= (r % cells) <= 2 and 2 <= (c % cells) <= 2))
                else:
                    fill_cell = ((r * 7 + c * 13) % 3 == 0)
                if fill_cell:
                    draw.rectangle(
                        [gx0 + c * cell_px, gy0 + r * cell_px, gx0 + (c + 1) * cell_px - 1, gy0 + (r + 1) * cell_px - 1],
                        fill=(24, 24, 24),
                    )

    f_cta = load_font(34, bold=True)
    draw_centered_text(draw, "SCAN KARO - Rs 10 BHEJO", cx, top_y + 450, f_cta, (25, 25, 25))
    f_sub = load_font(24, bold=True)
    draw_centered_text(draw, "UPI / QR CONTRIBUTION", cx, top_y + 505, f_sub, (75, 65, 35))


def render_top_hud(draw, day_num: int, collected_val: float):
    f_tag = load_font(34, bold=True)
    f_day = load_font(68, bold=True)
    f_prog = load_font(32, bold=True)

    draw_centered_text(draw, HASHTAG_TEXT, WIDTH // 2, 130, f_tag, (45, 45, 45))
    draw_centered_text(draw, f"DAY {day_num}/{TOTAL_DAYS}", WIDTH // 2, 175, f_day, (255, 204, 0))

    draw_centered_text(draw, f"{fmt_rs(collected_val)} / {fmt_rs(TARGET_AMOUNT)}", WIDTH // 2, 265, f_prog, (30, 30, 30))

    bar_x0, bar_y0, bar_x1, bar_y1 = 90, 315, WIDTH - 90, 352
    draw.rounded_rectangle([bar_x0, bar_y0, bar_x1, bar_y1], radius=18, fill=(255, 255, 255), outline=(45, 45, 45), width=3)
    ratio = max(0.0, min(1.0, collected_val / TARGET_AMOUNT)) if TARGET_AMOUNT > 0 else 0.0
    fill_x1 = bar_x0 + int((bar_x1 - bar_x0) * ratio)
    if fill_x1 > bar_x0 + 8:
        draw.rounded_rectangle([bar_x0 + 3, bar_y0 + 3, max(bar_x0 + 20, fill_x1 - 3), bar_y1 - 3], radius=15, fill=(72, 199, 116))


def render_caption_bar(draw, caption: str):
    box_x0, box_y0, box_x1, box_y1 = 55, 1525, WIDTH - 55, 1710
    draw.rounded_rectangle([box_x0, box_y0, box_x1, box_y1], radius=24, fill=(18, 20, 26))
    f_cap = load_font(44, bold=True)
    draw_wrapped_centered(draw, caption, WIDTH // 2, box_y0 + 26, box_x1 - box_x0 - 40, f_cap, (255, 224, 56), line_gap=10)


def render_scene_frame(beat: dict, day_num: int, out_path: str):
    collected_val = float(beat.get("collected", 0.0))
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_TOP_COLOR)
    draw = ImageDraw.Draw(img)

    # Brown ground strip in lower half
    ground_y = 1230
    draw.rectangle([0, ground_y, WIDTH, HEIGHT], fill=BG_GROUND_COLOR)
    draw.line([(0, ground_y), (WIDTH, ground_y)], fill=(95, 65, 38), width=5)

    render_top_hud(draw, day_num, collected_val)

    kind = beat.get("kind", "story")
    char_cx = WIDTH // 2
    char_base_y = ground_y + 18

    if kind == "day1_hook":
        f_h = load_font(62, bold=True)
        draw_centered_text(draw, "60 DIN. 1 PHONE.", WIDTH // 2, 390, f_h, (20, 20, 20))
        draw_character(draw, char_cx - 40, char_base_y, mood="surprised")

    elif kind == "day1_lag":
        draw_character(draw, char_cx - 40, char_base_y, mood="stressed")
        draw.polygon(
            [(220, 470), (265, 420), (310, 455), (360, 405), (395, 465), (445, 455), (410, 520), (445, 575), (380, 565), (335, 610), (295, 560), (225, 575), (260, 515)],
            fill=(255, 212, 48),
            outline=(30, 30, 30),
        )
        draw_centered_text(draw, "LAG!", 330, 482, load_font(44, bold=True), (210, 30, 30))

    elif kind == "day1_battery":
        draw_character(draw, char_cx - 40, char_base_y, mood="stressed")
        draw.rounded_rectangle([140, 450, 370, 555], radius=16, fill=(255, 255, 255), outline=(25, 25, 25), width=5)
        draw.rectangle([370, 482, 392, 523], fill=(25, 25, 25))
        draw.rounded_rectangle([152, 462, 210, 543], radius=10, fill=(225, 45, 45))
        draw_centered_text(draw, "1%", 285, 476, load_font(44, bold=True), (210, 30, 30))

    elif kind == "day1_thought":
        draw_character(draw, char_cx - 40, char_base_y, mood="stressed")
        draw.ellipse([590, 540, 622, 572], fill=(255, 255, 255), outline=(30, 30, 30), width=4)
        draw.ellipse([630, 495, 672, 537], fill=(255, 255, 255), outline=(30, 30, 30), width=4)
        draw.rounded_rectangle([665, 375, 975, 505], radius=36, fill=(255, 255, 255), outline=(30, 30, 30), width=4)
        draw_centered_text(draw, "Padhai • Videos • Sapne", 820, 420, load_font(26, bold=True), (25, 25, 25))

    elif kind == "day1_fund":
        draw_character(draw, char_cx - 65, char_base_y, mood="sad")
        draw_fund_jar(draw, 760, 995, collected_val)

    elif kind == "qr_cta":
        draw_qr_card(draw, WIDTH // 2, 375)
        draw_character(draw, 250, ground_y + 18, mood="happy", wave_left=True)

    elif kind == "day2_stats":
        f_big_day = load_font(54, bold=True)
        draw.rounded_rectangle([440, 372, 640, 492], radius=18, fill=(255, 255, 255), outline=(35, 35, 35), width=4)
        draw_centered_text(draw, "DAY", WIDTH // 2, 382, load_font(26, bold=True), (210, 50, 50))
        draw_centered_text(draw, str(day_num), WIDTH // 2, 412, f_big_day, (25, 25, 25))

        draw.rounded_rectangle([90, 515, WIDTH - 90, 670], radius=24, fill=(22, 25, 34), outline=(55, 62, 82), width=3)
        draw_centered_text(draw, f"{FOLLOWERS_TEXT} • {VIEWS_TEXT}", WIDTH // 2, 538, load_font(34, bold=True), (255, 255, 255))
        draw_centered_text(draw, f"sirf {beat.get('count', 0)} logon ne madad ki", WIDTH // 2, 595, load_font(34, bold=True), (110, 235, 155))

        draw_character(draw, 330, ground_y + 18, mood="happy", wave_left=True)
        draw_fund_jar(draw, 760, 995, collected_val)

    elif kind == "payment_popup":
        item = beat["item"]
        draw.rounded_rectangle([90, 375, WIDTH - 90, 525], radius=26, fill=(255, 255, 255), outline=(35, 35, 35), width=4)
        draw.ellipse([125, 405, 195, 475], fill=(64, 196, 112))
        draw_centered_text(draw, "✓", 160, 414, load_font(42, bold=True), (255, 255, 255))
        draw.text((220, 402), item["name"], font=load_font(42, bold=True), fill=(22, 22, 22))
        draw.text((220, 456), "payment received", font=load_font(28, bold=False), fill=(95, 102, 118))

        amt_str = f"+{fmt_inr_short(item['amount'])}"
        draw.rounded_rectangle([WIDTH - 295, 402, WIDTH - 125, 492], radius=20, fill=(212, 248, 224), outline=(45, 165, 88), width=3)
        draw_centered_text(draw, amt_str, WIDTH - 210, 424, load_font(38, bold=True), (20, 125, 60))

        draw_character(draw, 360, ground_y + 18, mood="happy", wave_left=(float(item["amount"]) >= 10))
        draw_fund_jar(draw, 760, 995, collected_val)

    elif kind == "top_payers":
        draw.rounded_rectangle([85, 372, WIDTH - 85, 1180], radius=28, fill=(255, 252, 244), outline=(40, 40, 40), width=4)
        draw_centered_text(draw, "TOP PAYERS", WIDTH // 2, 396, load_font(44, bold=True), (25, 25, 25))

        ranked = beat.get("ranked", [])[:6]
        row_y = 465
        for idx, person in enumerate(ranked, start=1):
            draw.rounded_rectangle([120, row_y, WIDTH - 120, row_y + 98], radius=18, fill=(246, 240, 226), outline=(180, 168, 142), width=2)
            badge_bg = (255, 196, 36) if idx == 1 else (210, 218, 232) if idx == 2 else (228, 172, 124) if idx == 3 else (235, 235, 235)
            draw.ellipse([142, row_y + 20, 212, row_y + 78], fill=badge_bg, outline=(35, 35, 35), width=3)
            draw_centered_text(draw, str(idx), 177, row_y + 30, load_font(30, bold=True), (25, 25, 25))
            draw.text((232, row_y + 28), person["name"], font=load_font(34, bold=True), fill=(25, 25, 25))
            amt_txt = fmt_inr_short(person["amount"])
            draw.text((WIDTH - 265, row_y + 28), amt_txt, font=load_font(34, bold=True), fill=(24, 130, 62))
            row_y += 112

    elif kind == "others_grid":
        draw.rounded_rectangle([75, 372, WIDTH - 75, 1210], radius=26, fill=(255, 252, 244), outline=(40, 40, 40), width=4)
        draw_centered_text(draw, "BAKI SABKA SHUKRIYA", WIDTH // 2, 395, load_font(40, bold=True), (25, 25, 25))

        others = beat.get("others", [])[:18]
        col_w = (WIDTH - 210) // 2
        start_y = 460
        for i, person in enumerate(others):
            col = i % 2
            row = i // 2
            x0 = 95 + col * (col_w + 20)
            y0 = start_y + row * 78
            draw.rounded_rectangle([x0, y0, x0 + col_w, y0 + 66], radius=14, fill=(244, 238, 224), outline=(190, 180, 158), width=2)
            label = f"{person['name']}  +{fmt_inr_short(person['amount'])}"
            draw.text((x0 + 16, y0 + 17), label[:26], font=load_font(25, bold=True), fill=(28, 28, 28))

    elif kind == "remaining_amount":
        rem = max(0.0, TARGET_AMOUNT - collected_val)
        draw.rounded_rectangle([90, 390, WIDTH - 90, 565], radius=26, fill=(22, 25, 34), outline=(55, 62, 82), width=3)
        draw_centered_text(draw, "ABHI BHI BAAKI HAIN", WIDTH // 2, 414, load_font(30, bold=True), (255, 204, 0))
        draw_centered_text(draw, fmt_rs(rem), WIDTH // 2, 464, load_font(50, bold=True), (255, 255, 255))
        draw_character(draw, 350, ground_y + 18, mood="happy")
        draw_fund_jar(draw, 760, 995, collected_val)

    render_caption_bar(draw, beat["caption"])
    img.save(out_path)


def build_beats(payments: list, day_num: int | None):
    total_collected = sum(float(p["amount"]) for p in payments)
    if abs(total_collected - round(total_collected)) < 1e-6:
        total_collected = int(round(total_collected))

    if len(payments) == 0:
        d = day_num if day_num else 1
        next_d = d + 1
        beats = [
            {"kind": "day1_hook", "collected": 0, "caption": f"Mujhe {TOTAL_DAYS} din mein naya phone chahiye!", "narration": f"{TOTAL_DAYS} din, 1 phone. Mujhe {TOTAL_DAYS} din mein naya phone chahiye."},
            {"kind": "day1_lag", "collected": 0, "caption": "Mera phone hang hota hai,", "narration": "Mera phone hang hota hai."},
            {"kind": "day1_battery", "collected": 0, "caption": "battery 1 ghante mein khatam.", "narration": "Camera toota-phoota, battery 1 ghante mein khatam."},
            {"kind": "day1_thought", "collected": 0, "caption": "Padhai, videos, sapne... sab isi phone se.", "narration": "Padhai, videos, sapne... sab isi phone se."},
            {"kind": "day1_fund", "collected": 0, "caption": f"Par {fmt_rs(TARGET_AMOUNT)} mere paas nahi hain.", "narration": f"Par {fmt_rs(TARGET_AMOUNT)} mere paas nahi hain. Akele mujhse nahi hoga."},
            {"kind": "qr_cta", "collected": 0, "caption": f"Aap bas Rs 10 bhejo. Kal Day {next_d} pe milte hain!", "narration": f"Aap bas 10 rupay bhejo. Chhoti si baat, meri badi umeed. Roz ka hisaab dunga. Kal Day {next_d} pe milte hain!"},
        ]
        return "day1", d, beats, total_collected

    d = day_num if day_num else 2
    next_d = d + 1
    count = len(payments)
    beats = [
        {
            "kind": "day2_stats",
            "collected": 0,
            "count": count,
            "caption": f"{FOLLOWERS_TEXT}, {VIEWS_TEXT}... lekin sirf {count} ne madad ki",
            "narration": f"{FOLLOWERS_TEXT}, {VIEWS_TEXT}, lekin sirf {count} logon ne madad ki. Kya baaki log is bande ki madad nahi kar sakte? Ek gareeb ka sapna poora ho jaye.",
        }
    ]

    running = 0.0
    for item in payments:
        running += float(item["amount"])
        if abs(running - round(running)) < 1e-6:
            running = int(round(running))
        amt_txt = fmt_inr_short(item["amount"])
        beats.append(
            {
                "kind": "payment_popup",
                "collected": running,
                "item": item,
                "caption": f"{amt_txt} {item['name']}",
                "narration": f"{amt_txt} {item['name']}",
            }
        )

    ranked = sorted(payments, key=lambda x: float(x["amount"]), reverse=True)
    top_leader = ranked[0]
    beats.append(
        {
            "kind": "top_payers",
            "collected": total_collected,
            "ranked": ranked,
            "caption": f"Top payers! Pehle number par {top_leader['name']}!",
            "narration": f"Top payers! Pehle number par {fmt_inr_short(top_leader['amount'])} {top_leader['name']}!",
        }
    )

    others = ranked[3:] if len(ranked) > 3 else ranked
    beats.append(
        {
            "kind": "others_grid",
            "collected": total_collected,
            "others": others,
            "caption": "Aur baaki sabka dil se shukriya!",
            "narration": "Aur baaki sabka dil se shukriya!",
        }
    )

    rem = max(0.0, TARGET_AMOUNT - float(total_collected))
    beats.append(
        {
            "kind": "remaining_amount",
            "collected": total_collected,
            "caption": f"Abhi bhi {fmt_rs(rem)} baaki hain...",
            "narration": f"Abhi bhi {fmt_rs(rem)} baaki hain.",
        }
    )

    beats.append(
        {
            "kind": "qr_cta",
            "collected": total_collected,
            "caption": f"Rs 10 bhi bahut hain. Kal Day {next_d} pe milte hain!",
            "narration": f"10 rupay bhi bahut hain. Kal Day {next_d} pe milte hain!",
        }
    )
    return "day_active", d, beats, total_collected


async def synth_voice(text: str, mp3_path: str):
    communicate = edge_tts.Communicate(text=text, voice=VOICE_NAME)
    await communicate.save(mp3_path)


def get_audio_duration(audio_path: str) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return max(1.0, float(res.stdout.strip()))


def main():
    channel_id = os.getenv("CHANNEL_ID", "fund_challenge").strip()
    payments, day_num = fetch_payments_from_doc(DOCS_SHARE_URL, TARGET_DAY)
    if not payments:
        payments = read_current_payments(PAYMENTS_CSV)

    mode, active_day, beats, total_collected = build_beats(payments, day_num)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        clips = []

        for idx, beat in enumerate(beats):
            img_p = str(tmp / f"beat_{idx}.png")
            mp3_p = str(tmp / f"voice_{idx}.mp3")
            clip_p = str(tmp / f"clip_{idx}.mp4")

            render_scene_frame(beat, active_day, img_p)
            asyncio.run(synth_voice(beat["narration"], mp3_p))
            dur = get_audio_duration(mp3_p) + 0.15

            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-loop",
                    "1",
                    "-i",
                    img_p,
                    "-i",
                    mp3_p,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-t",
                    f"{dur:.2f}",
                    "-pix_fmt",
                    "yuv420p",
                    "-r",
                    str(FPS),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-shortest",
                    clip_p,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            clips.append(clip_p)

        list_file = tmp / "clips.txt"
        with list_file.open("w", encoding="utf-8") as f:
            for c in clips:
                f.write(f"file '{c}'\n")

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c",
                "copy",
                OUTPUT_VIDEO,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    payload = {
        "channel_id": channel_id,
        "day": active_day,
        "total_days": TOTAL_DAYS,
        "target_amount": TARGET_AMOUNT,
        "total_amount": total_collected,
        "mode": mode,
        "voice": VOICE_NAME,
        "contributors_count": len(payments),
        "contributors": payments,
        "beats_count": len(beats),
    }
    Path(OUTPUT_JSON).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
