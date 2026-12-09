import os
import time
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
client = OpenAI(
    base_url="https://integrate.api.nvidia.com/v1",
    api_key=os.environ["LLM_API_KEY"],
    timeout=120,
    max_retries=0,
)

t = time.time()
r = client.chat.completions.create(
    model=os.environ["LLM_MODEL"],
    messages=[{"role": "user", "content": "Say hi"}],
    max_tokens=20,
)
print(r.choices[0].message.content, f"({time.time() - t:.1f}s)")
