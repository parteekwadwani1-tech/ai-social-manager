import os
import subprocess
import time
import urllib.request
import urllib.error
import json

api_key = os.environ.get("GEMINI_API_KEY", "").strip()

models_url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
candidate_models = []

try:
    with urllib.request.urlopen(models_url) as resp:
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

# Default backup candidates
for fallback in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest"]:
    if fallback not in candidate_models:
        candidate_models.append(fallback)

prompt = """
Give me 1 viral short video idea about AI productivity.
Return strictly in JSON format with keys:
- 'title': short catchy title
- 'voiceover_text': 30-second engaging script
- 'mermaid_flowchart': simple mermaid graph TD code explaining the concept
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
    raise RuntimeError("All candidate models experienced temporary errors; please re-run shortly.")

print("AI Generated Content:\n", ai_reply)

# Vertical Reel/Short (9:16) sample generate karna
subprocess.run([
    "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=10",
    "-vf", "drawtext=text='AI Automated Reel':fontcolor=white:fontsize=64:x=(w-text_w)/2:y=(h-text_h)/2",
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "output_reel.mp4"
], check=True)

print("Video successfully generated: output_reel.mp4")
