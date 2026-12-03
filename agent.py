import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request

api_key = os.environ.get("GEMINI_API_KEY", "").strip()

models_url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
candidate_models = []

try:
    with urllib.request.urlopen(models_url, timeout=20) as resp:
        models_data = json.loads(resp.read().decode("utf-8"))
        for m in models_data.get("models", []):
            name = m.get("name", "")
            methods = m.get("supportedGenerationMethods", [])
            if (
                "generateContent" in methods
                and any(tag in name for tag in ["flash", "pro"])
                and not any(skip in name for skip in ["tts", "audio", "image", "embedding", "live"])
            ):
                candidate_models.append(name.replace("models/", ""))
except Exception as e:
    print("Model list check warning:", e)

for fallback in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest"]:
    if fallback not in candidate_models:
        candidate_models.append(fallback)

prompt = """
Create 1 viral short video concept about AI productivity.
Return strictly valid JSON (no markdown fences) with these exact keys:
{
  "title": "short catchy title (max 7 words)",
  "hook": "1 punchy opening line",
  "voiceover_text": "clear 20-30 second spoken script in simple Hindi/Hinglish or English",
  "mermaid_flowchart": "graph TD\\n  A[Start] --> B[AI Task] --> C[Done]"
}
"""

payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
ai_reply = None

for model_name in candidate_models[:5]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
    for attempt in range(1, 4):
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                result = json.loads(response.read().decode("utf-8"))
                ai_reply = result["candidates"][0]["content"]["parts"][0]["text"]
                print(f"Success using model: {model_name} (attempt {attempt})")
                break
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            print(f"Model {model_name} attempt {attempt} failed with HTTP {e.code}")
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(3 * attempt)
            else:
                print("Details:", body)
                break
        except Exception as e:
            print(f"Model {model_name} attempt {attempt} error: {e}")
            time.sleep(2)
    if ai_reply:
        break

if not ai_reply:
    raise RuntimeError("Gemini API did not return content.")

cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", ai_reply.strip(), flags=re.IGNORECASE)
try:
    parsed = json.loads(cleaned)
except Exception:
    parsed = {
        "title": "AI Productivity Boost",
        "hook": "Save hours every day with AI",
        "voiceover_text": cleaned[:400],
        "mermaid_flowchart": "graph TD\n  A[Idea] --> B[AI Script] --> C[Video]",
    }

with open("latest_content.json", "w", encoding="utf-8") as f:
    json.dump(parsed, f, ensure_ascii=False, indent=2)

title = str(parsed.get("title", "AI Productivity")).replace("'", "").replace(":", " -")[:60]
voice_text = str(parsed.get("voiceover_text", "AI tools can save hours of work every day."))

# 1. Voiceover audio generate karna (gTTS via python)
audio_ok = False
try:
    from gtts import gTTS
    lang = "hi" if re.search(r"[\u0900-\u097F]", voice_text) else "en"
    tts = gTTS(text=voice_text, lang=lang)
    tts.save("voiceover.mp3")
    audio_ok = os.path.exists("voiceover.mp3") and os.path.getsize("voiceover.mp3") > 0
    print("Voiceover generated:", audio_ok)
except Exception as e:
    print("Voiceover generation fallback:", e)

# 2. Video banana (voiceover ke saath agar audio ban gaya ho)
if audio_ok:
    subprocess.run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "color=c=#0f172a:s=1080x1920:r=25",
        "-i", "voiceover.mp3",
        "-vf", f"drawtext=text='{title}':fontcolor=white:fontsize=56:x=(w-text_w)/2:y=(h-text_h)/2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "output_reel.mp4"
    ], check=True)
else:
    subprocess.run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "color=c=#0f172a:s=1080x1920:d=12:r=25",
        "-vf", f"drawtext=text='{title}':fontcolor=white:fontsize=56:x=(w-text_w)/2:y=(h-text_h)/2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "output_reel.mp4"
    ], check=True)

print("Completed output_reel.mp4")
