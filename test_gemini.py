import os, sys
from dotenv import load_dotenv
from google import genai

load_dotenv()
key = os.environ.get("GEMINI_API_KEY", "")
model = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else os.environ.get("GEMINI_MODEL", "")

def mask(text):
    return str(text).replace(key, "XXXX") if key else str(text)

print("Key found:", bool(key), "| Model:", model or "(not set)")
client = genai.Client(api_key=key)

if "--list" in sys.argv:
    try:
        for m in client.models.list():
            print(m.name)
    except Exception as e:
        print("LIST ERROR:", type(e).__name__, mask(e))
    sys.exit()

try:
    r = client.models.generate_content(model=model, contents="Say hello in one short sentence.")
    print("OK:", r.text)
except Exception as e:
    print("ERROR TYPE:", type(e).__name__)
    print("STATUS:", getattr(e, "code", None) or getattr(e, "status_code", None))
    print("MESSAGE:", mask(e)[:1500])
