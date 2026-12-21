"""Optional offline adapter for an installed MLX chat model."""
import json
import os
from pathlib import Path
import sys

os.environ["HF_HUB_OFFLINE"] = "1"
from mlx_lm import load, stream_generate
from mlx_lm.sample_utils import make_sampler

model_path = Path(sys.argv[1]).resolve(strict=True)
model, tokenizer = load(str(model_path), tokenizer_config={"trust_remote_code": False})
prompt = tokenizer.apply_chat_template(json.load(sys.stdin), tokenize=False, add_generation_prompt=True)
# Some chat templates open a reasoning block. Start the structured answer
# explicitly so the small response budget goes to the protocol action.
if prompt.rstrip().endswith("<think>"):
    prompt += "</think>\n\n"
# End the turn at the first complete action, even if the model continues.
answer = "{"
for chunk in stream_generate(model, tokenizer, prompt=prompt + "{",
                             sampler=make_sampler(temp=0), max_tokens=384):
    answer += chunk.text
    if "}" in chunk.text:
        try:
            action, _ = json.JSONDecoder().raw_decode(answer)
        except json.JSONDecodeError:
            continue
        print(json.dumps(action))
        break
else:
    print("{}")
