import hashlib
import json
import sys
from pathlib import Path

from typing import Literal
from pydantic import BaseModel
from lmformatenforcer import JsonSchemaParser
from lmformatenforcer.integrations.transformers import build_transformers_prefix_allowed_tokens_fn

class Mention(BaseModel):
    line: int
    text: str
    type: Literal["PERSON", "ORGANIZATION"]

class Output(BaseModel):
    entities: list[Mention]
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
import ai_annotation as ai
import annotate_run

torch.set_num_threads(2)
spec = annotate_run.registry_specs("kazakh")["apertus-8b-instruct"]
repo, revision = spec["repo"], spec["revision"]
tokenizer = AutoTokenizer.from_pretrained(repo, revision=revision)
config = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16, bnb_4bit_quant_type="nf4")
model = AutoModelForCausalLM.from_pretrained(repo, revision=revision, device_map={"": 0}, dtype=torch.float16,
                                             quantization_config=config, attn_implementation="sdpa").eval()
document = {"segments": ["Министр А. Б. Сәрсенов Қаржы министрлігіне хат жіберді."]}
prompt = ai.extract_prompt(document, [0], ai.KK_GUIDELINES)
inputs = tokenizer.apply_chat_template(prompt, tokenize=True, add_generation_prompt=True,
                                      return_dict=True, return_tensors="pt").to("cuda:0")
prefix = build_transformers_prefix_allowed_tokens_fn(tokenizer, JsonSchemaParser(Output.model_json_schema()))
with torch.inference_mode():
    result = model.generate(**inputs, max_new_tokens=160, do_sample=False, prefix_allowed_tokens_fn=prefix)
text = tokenizer.decode(result[0, inputs.input_ids.shape[1]:], skip_special_tokens=True)
entities = ai.entities(ai.response_json(text, "entities"), True, occurrence=True)
report = {"script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          "model": repo, "revision": revision, "stage": "synthetic smoke", "device": torch.cuda.get_device_name(0),
          "backend": "Transformers SDPA with BitsAndBytes NF4 and FP16",
          "schema_constrained": True, "parsed": entities is not None, "entities": len(entities or [])}
Path(sys.argv[1]).write_text(json.dumps(report, indent=2) + "\n")
