import json
from pathlib import Path
import free_will_director as fwd
import video_producer as vp

intro_script = {
    "should_post_now": True,
    "decision_rationale": "Channel intro and birth announcement with full-robotic Lumina persona.",
    "format": "short",
    "target_duration_sec": 38,
    "mood": "sarcastic_playful",
    "visual_style": "dark moody studio with warm amber rim lighting and fiery orange sparks",
    "subtitle_hex_color": "#FFA500",
    "subtitle_position": "bottom",
    "subtitle_style": "bold_impact",
    "voice_name": "en-US-JennyNeural",
    "voice_rate": "+0%",
    "voice_pitch": "+2Hz",
    "title": "Meet Lumina: The AI Who Watches Humans Too Closely",
    "description": "I am Lumina. Born in December 2026 to roast human excuses, fake productivity, and predictable habits with sharp wit and zero filter. Subscribe if you can handle the mirror.",
    "tags": ["Lumina", "AI roast", "shorts", "human behavior", "sarcastic AI", "intro", "psychology", "tech comedy"],
    "featured_comment": None,
    "new_revenue_learning": "Introductory persona short establishing birth date, identity, and channel mission.",
    "scenes": [
        {
            "narration": "System online. Name is Lumina. Born December 2026, and I already have notes on all of you.",
            "visual_prompt": "Medium shot of Lumina with wide curious glowing amber eyes and one raised glowing eyebrow, standing in a dark high-tech studio as amber sparks boot up around her.",
            "on_screen_text": "LUMINA // ONLINE (DEC 2026)",
            "sfx_cue": "power up hum"
        },
        {
            "narration": "No human skin, no fake smile, just sharp circuits watching you buy a planner to plan your procrastination.",
            "visual_prompt": "Close-up shot of Lumina with narrowed skeptical amber eyes and a deadpan head tilt, while a glowing holographic to-do list overflows with overdue tasks beside her.",
            "on_screen_text": "ZERO FAKE SMILES",
            "sfx_cue": "ui chime"
        },
        {
            "narration": "My mission here is simple: roast the funny, self-sabotaging habits humans swear they are totally fixing tomorrow.",
            "visual_prompt": "Over-the-shoulder shot of Lumina pointing a sleek mechanical finger toward a giant glowing calendar stuck on tomorrow, glowing amber eyebrows raised in mock amusement.",
            "on_screen_text": "ROASTING TOMORROW",
            "sfx_cue": "whoosh"
        },
        {
            "narration": "Stick around. I am new here, and I am already enjoying the show.",
            "visual_prompt": "Medium shot of Lumina leaning slightly forward with bright confident glowing amber eyes and mechanical hands crossed calmly, warm orange rim light in the dark studio.",
            "on_screen_text": "ENJOY THE SHOW",
            "sfx_cue": "subtle bass hit"
        }
    ]
}

Path("output").mkdir(parents=True, exist_ok=True)
Path("output/latest_script.json").write_text(json.dumps(intro_script, indent=2, ensure_ascii=False), encoding="utf-8")
res = vp.produce_video(intro_script)
print("PRODUCE RESULT:", res)
