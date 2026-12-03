import csv
import json
import os
import subprocess
import tempfile
from pathlib import Path
from gtts import gTTS
from PIL import Image, ImageDraw, ImageFont


WIDTH, HEIGHT = 1080, 1920
FPS = 24
OUTPUT_VIDEO = "output_reel.mp4"
OUTPUT_JSON = "latest_content.json"
PAYMENTS_CSV = os.getenv("PAYMENTS_FILE", "payments.csv")

# Time ke saath nayi IDs/channels banate waqt yahan unka purpose aur mode add karein
CHANNELS_CONFIG = {
    "fund_challenge": {
        "purpose": (
            "Yeh safar sirf ek number ya target ka nahi hai, balki ek strong foundation banane ka kadam hai. "
            "Jab log saath judte hain toh har chhota contribution ek badi umeed aur bharosa ban jaata hai."
        ),
        "mode": "day0_payments",
    },
    "why_concept": {
        "purpose": (
            "Har cheez ke peeche ek clear reason aur mechanism hota hai. Is channel ka maksad complex topics aur "
            "phenomena ko aasaan bhasha mein samjhana hai taaki viewer ko asli 'kyun' samajh aaye."
        ),
        "mode": "concept",
    },
}


def get_active_channel() -> tuple[str, dict]:
    channel_id = os.getenv("CHANNEL_ID", "fund_challenge").strip()
    cfg = CHANNELS_CONFIG.get(channel_id)
    if not cfg:
        cfg = {
            "purpose": os.getenv(
                "PURPOSE_TEXT",
                "Is channel ka maksad clear purpose ke saath impactful aur helpful reels banana hai.",
            ).strip(),
            "mode": os.getenv("CHANNEL_MODE", "day0_payments").strip(),
        }
    return channel_id, cfg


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


def draw_wrapped_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    x: int,
    y: int,
    max_width: int,
    font,
    fill,
    line_gap: int = 12,
):
    words = text.split()
    lines = []
    current = ""
    for word in words:
        test = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)

    cursor_y = y
    for line in lines:
        draw.text((x, cursor_y), line, font=font, fill=fill)
        bbox = draw.textbbox((0, 0), line, font=font)
        cursor_y += (bbox[3] - bbox[1]) + line_gap
    return cursor_y


def read_current_payments(csv_path: str):
    """Bina kisi date filter ke current sheet/file ki sabhi entries padhta hai."""
    path = Path(csv_path)
    if not path.exists():
        return []

    entries = []
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames:
            lower_fields = {k.lower().strip(): k for k in reader.fieldnames}
            name_col = lower_fields.get("name") or lower_fields.get("contributor")
            amt_col = lower_fields.get("amount") or lower_fields.get("rupees") or lower_fields.get("inr")
            if name_col and amt_col:
                for row in reader:
                    raw_name = (row.get(name_col) or "").strip()
                    raw_amt = (row.get(amt_col) or "").replace("₹", "").replace(",", "").strip()
                    if raw_name and raw_amt:
                        try:
                            amt_val = float(raw_amt)
                            if amt_val.is_integer():
                                amt_val = int(amt_val)
                            entries.append({"name": raw_name, "amount": amt_val})
                        except ValueError:
                            continue
                return entries

    with path.open("r", encoding="utf-8") as f:
        for line in f:
            parts = [p.strip() for p in line.strip().split(",")]
            if len(parts) >= 2:
                raw_name = parts[0]
                raw_amt = parts[1].replace("₹", "").replace(",", "").strip()
                if raw_name.lower() in {"name", "contributor"}:
                    continue
                try:
                    amt_val = float(raw_amt)
                    if amt_val.is_integer():
                        amt_val = int(amt_val)
                    entries.append({"name": raw_name, "amount": amt_val})
                except ValueError:
                    continue
    return entries


def build_scenes(channel_id: str, channel_cfg: dict, payments: list):
    custom_purpose = os.getenv("PURPOSE_TEXT", "").strip()
    purpose_line = custom_purpose or channel_cfg.get("purpose", "").strip()
    channel_mode = channel_cfg.get("mode", "day0_payments")

    if channel_mode == "concept":
        topic = os.getenv("TOPIC_TEXT", "Yeh Phenomenon Aisa Kyun Hota Hai?").strip()
        scenes = [
            {
                "label": channel_id.upper(),
                "badge": "CONCEPT HOOK",
                "headline": topic,
                "body": purpose_line,
                "narration": f"{topic}. Aaj iske peeche ka asli reason simple aur clear tarike se samajhte hain.",
            },
            {
                "label": "PHENOMENON & REASON",
                "badge": "ASLI WAJAH",
                "headline": "Iske Peeche Ka Mechanism Kya Hai?",
                "body": "Jab conditions aapas mein interact karti hain, toh wahi result banta hai jo humein bahar se dikhta hai.",
                "narration": "Iske peeche ek clear mechanism kaam karta hai. Jab sahi conditions milti hain, tab yeh asar dikhai deta hai.",
            },
            {
                "label": "TAKEAWAY",
                "badge": "MAIN POINT",
                "headline": "Short Conclusion",
                "body": "Sirf surface dekhne ke bajay uski asal wajah samajhna har concept ko strong banata hai.",
                "narration": "Sirf upar ki baat dekhne ke bajay uski asal wajah samajhna sabse zaroori hai.",
            },
        ]
        return "concept", scenes, 0, purpose_line

    forced_mode = os.getenv("DAY_MODE", "").strip().lower()
    is_day_zero = (forced_mode == "day0") or (forced_mode != "payments" and len(payments) == 0)

    if is_day_zero:
        scenes = [
            {
                "label": f"{channel_id.upper()} • DAY 0",
                "badge": "NEW START",
                "headline": "Aaj Day 0 Hai — Shuruat Ka Din!",
                "body": "Abhi koi payment list start nahi hui hai. Sabse pehle samajhte hain is ID aur journey ka asli purpose kya hai.",
                "narration": "Aaj Day 0 hai, aur is safar ki bilkul pehli shuruat. Pehle iska asli purpose samajhte hain.",
            },
            {
                "label": "PURPOSE",
                "badge": "MEANINGFUL WHY",
                "headline": "Is Journey Ka Purpose Kya Hai?",
                "body": purpose_line,
                "narration": purpose_line,
            },
            {
                "label": "NEXT UPDATE",
                "badge": "STAY CONNECTED",
                "headline": "Aage Ki Updates Yahan Milengi",
                "body": "Agle din se jo contributions aayenge, unki summary aur details aage ki reels mein share honge.",
                "narration": "Agle din se jo contributions aayenge, unki details aage ki reels mein share hongi.",
            },
        ]
        return "day0", scenes, 0, purpose_line

    total_amount = sum(item["amount"] for item in payments)
    if isinstance(total_amount, float) and total_amount.is_integer():
        total_amount = int(total_amount)
    count = len(payments)

    scenes = [
        {
            "label": f"{channel_id.upper()} • BATCH",
            "badge": f"{count} CONTRIBUTIONS",
            "headline": f"Is List Mein {count} Logon Ne Pay Kiya!",
            "body": f"Current batch ka total jama amount ₹{total_amount} hai. Har ek support is purpose ko aage badhata hai.",
            "narration": f"Is list mein {count} logon ne pay kiya hai, aur total amount ₹{total_amount} hua hai.",
        }
    ]

    for idx, item in enumerate(payments, start=1):
        name = item["name"]
        amt = item["amount"]
        scenes.append(
            {
                "label": f"CONTRIBUTOR #{idx}",
                "badge": f"+₹{amt}",
                "headline": f"{name} — ₹{amt}",
                "body": f"{name} ne ₹{amt} ka contribution diya. Dil se shukriya is saath ke liye!",
                "narration": f"₹{amt} {name} ki taraf se. Bahut bahut shukriya.",
            }
        )

    scenes.append(
        {
            "label": "TOTAL SUMMARY",
            "badge": f"TOTAL ₹{total_amount}",
            "headline": f"Total Collected: ₹{total_amount}",
            "body": f"Kul {count} entries ke saath total ₹{total_amount} record hua. Agle update ke liye jude rahein!",
            "narration": f"Kul {count} entries ke saath total ₹{total_amount} jama hua hai.",
        }
    )
    return "payments", scenes, total_amount, purpose_line


def render_scene_image(scene: dict, mode: str, total_amount: int, out_path: str):
    img = Image.new("RGB", (WIDTH, HEIGHT), (16, 19, 28))
    draw = ImageDraw.Draw(img)

    font_small = load_font(34, bold=True)
    font_badge = load_font(38, bold=True)
    font_title = load_font(64, bold=True)
    font_body = load_font(42, bold=False)
    font_sub = load_font(38, bold=True)

    draw.rounded_rectangle([60, 70, WIDTH - 60, 175], radius=28, fill=(28, 34, 49))
    draw.text((95, 102), scene["label"], font=font_small, fill=(130, 200, 255))
    if mode == "payments":
        draw.text((WIDTH - 360, 102), f"TOTAL ₹{total_amount}", font=font_small, fill=(110, 240, 165))
    elif mode == "day0":
        draw.text((WIDTH - 290, 102), "DAY 0", font=font_small, fill=(255, 205, 85))
    else:
        draw.text((WIDTH - 310, 102), "CONCEPT", font=font_small, fill=(185, 160, 255))

    draw.rounded_rectangle([60, 320, WIDTH - 60, 1340], radius=44, fill=(24, 30, 44), outline=(58, 72, 102), width=3)

    badge_text = scene["badge"]
    bbox = draw.textbbox((0, 0), badge_text, font=font_badge)
    badge_w = (bbox[2] - bbox[0]) + 60
    draw.rounded_rectangle([110, 380, 110 + badge_w, 455], radius=36, fill=(255, 196, 48))
    draw.text((140, 396), badge_text, font=font_badge, fill=(18, 20, 28))

    next_y = draw_wrapped_text(draw, scene["headline"], 110, 510, WIDTH - 220, font_title, (255, 255, 255), line_gap=18)
    draw_wrapped_text(draw, scene["body"], 110, next_y + 45, WIDTH - 220, font_body, (205, 215, 235), line_gap=16)

    draw.rounded_rectangle([60, 1460, WIDTH - 60, 1740], radius=32, fill=(255, 212, 59))
    draw_wrapped_text(draw, scene["narration"], 100, 1500, WIDTH - 200, font_sub, (18, 20, 28), line_gap=12)

    img.save(out_path)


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
    return max(1.5, float(res.stdout.strip()))


def main():
    channel_id, channel_cfg = get_active_channel()
    payments = read_current_payments(PAYMENTS_CSV)
    mode, scenes, total_amount, purpose_line = build_scenes(channel_id, channel_cfg, payments)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        clip_paths = []

        for idx, scene in enumerate(scenes):
            img_path = str(tmp / f"scene_{idx}.png")
            mp3_path = str(tmp / f"voice_{idx}.mp3")
            clip_path = str(tmp / f"clip_{idx}.mp4")

            render_scene_image(scene, mode, total_amount, img_path)
            gTTS(text=scene["narration"], lang="hi", slow=False).save(mp3_path)
            duration = get_audio_duration(mp3_path) + 0.35

            cmd = [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                img_path,
                "-i",
                mp3_path,
                "-c:v",
                "libx264",
                "-t",
                f"{duration:.2f}",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(FPS),
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                clip_path,
            ]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            clip_paths.append(clip_path)

        concat_list = tmp / "clips.txt"
        with concat_list.open("w", encoding="utf-8") as f:
            for cp in clip_paths:
                f.write(f"file '{cp}'\n")

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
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
        "purpose": purpose_line,
        "mode": mode,
        "total_amount": total_amount,
        "contributors_count": len(payments),
        "contributors": payments,
        "scenes_count": len(scenes),
    }
    Path(OUTPUT_JSON).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
