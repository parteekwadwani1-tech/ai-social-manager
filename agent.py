import os
import subprocess
import urllib.request
import json

# 1. Google Gemini API se trending topic, script aur flowchart lena
api_key = os.environ.get("GEMINI_API_KEY")
url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"

prompt = """
Give me 1 viral short video idea about AI productivity.
Return strictly in JSON format with keys:
- 'title': short catchy title
- 'voiceover_text': 30-second engaging script
- 'mermaid_flowchart': simple mermaid graph TD code explaining the concept
"""

data = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})

with urllib.request.urlopen(req) as response:
    result = json.loads(response.read().decode("utf-8"))
    ai_reply = result["candidates"][0]["content"]["parts"][0]["text"]
    print("AI Generated Content:\n", ai_reply)

# 2. FFmpeg se ek sample vertical Reel/Short (9:16) banana
subprocess.run([
    "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=10",
    "-vf", "drawtext=text='AI Automated Reel':fontcolor=white:fontsize=64:x=(w-text_w)/2:y=(h-text_h)/2",
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "output_reel.mp4"
], check=True)

print("Video successfully generated: output_reel.mp4")
