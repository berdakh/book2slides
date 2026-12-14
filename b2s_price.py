"""Local USD estimates, standard uncached text rates per million tokens.
Checked 2026-12-14 against https://platform.claude.com/docs/en/about-claude/pricing
and https://developers.openai.com/api/docs/pricing/ and individual model cards.
"""
import json
import math
import re
from dataclasses import dataclass

import b2s_claude as claude

RATES = {
    "anthropic/claude-sonnet-5-5": (2,10), "anthropic/claude-opus-5-5": (4,20),
    "anthropic/claude-haiku-5-5": (.10,.50), "anthropic/claude-sonnet-5": (2,10),
    "anthropic/claude-opus-5": (5,25), "anthropic/claude-fable-5-2": (8,40),
    "anthropic/claude-sonnet-4-6": (3,15), "anthropic/claude-sonnet-4-5": (3,15),
    "anthropic/claude-sonnet-4": (3,15), "anthropic/claude-haiku-4-5": (1,5),
    "anthropic/claude-opus-4-8": (5,25), "anthropic/claude-opus-4-7": (5,25),
    "anthropic/claude-opus-4-6": (5,25), "anthropic/claude-opus-4-5": (5,25),
    "gpt-6.3-astra": (8,40), "gpt-6.2-sol": (2,10), "gpt-6.1-terra": (1,5),
    "gpt-6-luna": (.10,.50), "gpt-5.4": (2.5,15), "gpt-5.4-mini": (.75,4.5),
    "gpt-5.2": (1.75,14), "gpt-5": (1.25,10), "gpt-5-mini": (.25,2),
    "gpt-4.1": (2,8), "gpt-4.1-mini": (.4,1.6), "gpt-4o": (2.5,10),
    "gpt-4o-mini": (.15,.6)
}


def cost(model,inputs,outputs):
    if model.startswith("ollama/") or model=="offline-fixture":
        return 0
    name = re.sub(r"-(?:20\d{6}|20\d\d-\d\d-\d\d)$","",model)
    if name not in RATES or inputs>100000:
        return None
    incoming,outgoing = RATES[name]
    return (inputs*incoming+outputs*outgoing)/1_000_000


def dollars(value):
    if value is None:
        return "price unavailable"
    if value==0:
        return "$0.00"
    return "under $0.0001" if value<.0001 else f"${value:.4f}"


@dataclass(frozen=True)
class Estimate:
    model: str
    inputs: int
    outputs: int

    @property
    def amount(self):
        return cost(self.model,self.inputs,self.outputs)

    def describe(self):
        return f"{dollars(self.amount)} USD   ·   ~{self.inputs:,} input + ~{self.outputs:,} output tokens"


def estimate(model,body,selection):
    # Include the actual system prompt and serialized user payload. No API calls.
    request = json.loads(body)
    size = len(request.get("system","").encode())+sum(len(m["content"].encode()) for m in request["messages"])
    inputs = 12+math.ceil(size/(3 if claude.active(model) else 3.5))
    n = len(selection.get("passages",[]))
    if "selected" in selection:
        outputs = 20+math.ceil(len(selection["selected"].encode())/3)
    elif "target_words" in selection:
        words = selection["target_words"]
        slides = 1 if "replace" in selection else max(2,math.ceil(words/65))
        outputs = math.ceil(words*1.6)+slides*100+n*14
    elif "audience" in selection:
        outputs = 30+max(1,math.ceil(n/5))*125+n*16
    else:
        outputs = 110  # single-slide diagram
    return Estimate(model,inputs,min(outputs,request.get("max_tokens",outputs)))


def total(estimates):
    values = [item.amount for item in estimates]
    return dollars(None if None in values else sum(values))
