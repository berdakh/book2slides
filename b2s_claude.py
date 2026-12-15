"""Anthropic Messages transport. No credentials are included in previews or projects."""
import http.client
import json
import re

HOST = "api.anthropic.com"
ROUTE = "/v1/messages"
VERSION = "2026-10-21"
PREFIX = "anthropic/"
DEFAULT = "claude-sonnet-5-5"
KEY = "ANTHROPIC_API_KEY"


def active(model):
    return isinstance(model,str) and model.startswith(PREFIX)


def provider(model):
    return "Anthropic (Claude)" if active(model) else "OpenAI"


def model_id(value):
    if not isinstance(value,str) or not re.fullmatch(r"claude-[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}",value):
        raise ValueError("Enter a Claude API model ID such as "+DEFAULT)
    return value


def normalize(args):
    if getattr(args,"claude",None) is not None:
        args.model = PREFIX+model_id(args.claude)
    elif active(getattr(args,"model",None)):
        raise ValueError("Choose Claude with --claude MODEL")


def request(model,prompt,content):
    return dict(model=model_id(model[len(PREFIX):]),max_tokens=8192,
                system=prompt+"\nReturn a single valid JSON object without Markdown fences or commentary.",
                messages=[dict(role="user",content=content)])


def post(body,token):
    if not token.isascii() or not token.isprintable() or any(c.isspace() for c in token):
        raise ValueError("Invalid Anthropic API key format.")
    connection = http.client.HTTPSConnection(HOST,timeout=180)
    try:
        connection.request("POST",ROUTE,body,{"x-api-key":token,"anthropic-version":VERSION,
                                             "content-type":"application/json"})
        response = connection.getresponse()
        if response.status==429 or 500<=response.status<600:
            raise TimeoutError
        if response.status!=200:
            hint = {401:"Check your Anthropic API key.",403:"Check workspace permissions.",
                    404:"Check the Claude model ID and account access.",
                    400:"Check model access, billing and input size.",413:"Choose a shorter chapter."}
            raise ValueError(f"Claude request failed (HTTP {response.status}). "+hint.get(response.status,""))
        return response.read(2_000_000)
    finally:
        connection.close()


class OutputLimit(ValueError):
    pass


def parse(raw):
    try:
        message = json.loads(raw)
        if message["stop_reason"]=="max_tokens":
            raise OutputLimit("Claude reached the output token limit. Select fewer pages or request a shorter response.")
        if message["stop_reason"]!="end_turn":
            raise ValueError
        text = "".join(b["text"] for b in message["content"] if b["type"]=="text").strip()
        fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```",text,re.S|re.I)
        result = json.loads(fence[1] if fence else text)
        if not isinstance(result,dict):
            raise ValueError
        return result
    except OutputLimit:
        raise
    except (ValueError,KeyError,TypeError,RecursionError):
        raise ValueError("Claude returned incomplete or invalid JSON. Try a shorter selection.") from None
