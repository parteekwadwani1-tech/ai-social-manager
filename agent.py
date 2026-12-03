import os
import subprocess
import urllib.request
import urllib.error
import json

api_key = os.environ.get("GEMINI_API_KEY", "").strip()

models_url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
selected_model = "gemini-2.5-flash"

try:
    with urllib.request.urlopen(models_url) as resp:
        models_data = json.loads(resp.read().decode("utf-8"))
        for m in models_data.get("models", []):
            name = m.get("name", "")
            methods = m.get("supportedGenerationMethods", [])
            # Sirf normal text/multimodal model chunein (tts, audio, image, embedding skip karein)
            if (
                "generateContent" in methods
                and "flash" in name
                and "tts" not in name
                and "audio" not in name
                and "image" not in name
                and "embedding" not in name
            ):
                selected_model = name.replace("models/", "")
                break
except Exception as e:
    print("Model list check warning:", e)

print("Using model:", selected_model)

url = f"https://generativelanguage.googleapis.com/v1beta/models/{selected_model}:generateContent?key={api_key}"

prompt = """
Give me 1 viral short video idea about AI productivity.
Return strictly in JSON format with keys:
- 'title': short catchy title
- 'voiceover_text': 30-second engaging script
- 'mermaid_flowchart': simple mermaid graph TD code explaining the concept
"""

data = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})

try:
    with urllib.request.urlopen(req) as response:
        result = json.loads(response.read().decode("utf-8"))
        ai_reply = result["candidates"][0]["content"]["parts"][0]["text"]
        print("AI Generated Content:\n", ai_reply)
except urllib.error.HTTPError as e:
    body = e.read().decode("utf-8", errors="ignore")
    print(f"Gemini API HTTP {e.code}: {body}")
    raise

# Vertical Reel/Short (9:16) sample generate karna
subprocess.run([
    "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=10",
    "-vf", "drawtext=text='AI Automated Reel':fontcolor=white:fontsize=64:x=(w-text_w)/2:y=(h-text_h)/2",
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "output_reel.mp4"
], check=True)

print("Video successfully generated: output_reel.mp4")
