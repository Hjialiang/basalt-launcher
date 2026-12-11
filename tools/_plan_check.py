import json
import sys
import urllib.parse
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
BASE = "http://127.0.0.1:8799"
st = json.loads(urllib.request.urlopen(BASE + "/api/state", timeout=15).read().decode())
model = st["engine"].get("model_path") or r"C:\AI-Models\basalt_model\Qwen4-35B-A3B-Abliterated-NVFP4.basalt"
print("engine:", st["engine"]["phase"], "| model:", st["engine"].get("model"))
plan = json.loads(urllib.request.urlopen(
    BASE + "/api/plan?model=" + urllib.parse.quote(model), timeout=120).read().decode())
v = plan.get("verdict") or {}
print("verdict:", v.get("level"), "|", v.get("title"))
print("message:", v.get("message"))
for tip in v.get("tips", []):
    print("  tip:", tip)
hw = plan.get("hw", {})
print("hw:", {k: hw.get(k) for k in ("vram_total_mib", "vram_other_mib", "ram_available_gib")})
for tier in plan.get("tiers", []):
    print(" tier", tier["key"], f"{tier['used_gib']}/{tier['total_gib']} GiB")
