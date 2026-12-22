"""Two model jobs: write the deck from the real pages, then look at the rendered slides and fix them."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess

from pydantic import ValidationError

from bookdeck import keys
from bookdeck.deck import Deck, Review

MODEL = "claude-opus-5-6"
MODELS = {"claude-code": ["claude-opus-5-6", "claude-sonnet-5-6", "claude-fable-5-2"],
          "api": ["claude-opus-5-6", "claude-sonnet-5-6", "claude-fable-5-2"],
          "openai": ["gpt-6.2-sol", "gpt-6.3-astra", "gpt-6.1-terra"]}
PACE = 130    # spoken words per minute

FORMAT = r"""
Slide format
- kind "title" opens the deck; "section" marks a major turn and may hold one short text block; everything else is "content".
- A content slide has a `main` column. Put blocks in `side` only for a two-column slide, usually a figure beside its
  explanation. Leave `side` empty for a full-width slide.
- Blocks: bullets, text, callout (label such as Definition, Key idea, Watch out, Question), math (display LaTeX, label may be
  ""), steps (numbered working; each step has words and its LaTeX, or "" when there is none), figure, table.
- A slide holds roughly 60 words, or 3 to 5 bullets of up to 14 words, or 3 or 4 steps, or one figure with two or three
  points. Less when it also has display math. Text below 17 pt is reported as a fault, so split a full slide in two.
- Text fields accept **bold** and simple inline math in $...$: letters, Greek, sub/superscripts, \boldsymbol, \mathbb, \hat,
  \frac, \sqrt, \top, relations and named functions. Matrices, sums with limits, cases, aligned and nested scripts belong in a math block or
  a step's latex. LaTeX fields contain the expression alone, with no $ signs, \tag or \label.
- Figures: use an id from the figure sheets. If a figure you need is missing or badly cropped there, give
  "crop:PAGE:x0,y0,x1,y1", with PAGE the page of source.pdf and the corners in percent of the page from its top left.
  The caption says what to notice; include the book's figure number when it has one.
- pages: the pages of source.pdf (counted from 1) that support the slide. Empty for title and section slides.
"""

WRITE = r"""You are preparing a university lecture from a textbook. source.pdf holds the pages to teach: {name}, from {book}.
Read every page of it, including equations, figures, examples and margin notes. {sheets}
The audience: {audience}. Speaking time: about {minutes} minutes, which is usually {low} to {high} slides.
{extra}
Teach the material the way an excellent lecturer would, not as a summary of the text:
- Decide what students should be able to do afterwards, and choose content for that. Skip side remarks that do not serve it.
  If the excerpt starts or ends in the middle of a neighbouring section, ignore the neighbour's text.
- Open with a concrete problem or question that makes the topic necessary. Say what the lecture covers and why, early on.
- Build each idea in the order intuition, definition, why it is true, example. Show derivations as steps whose reasons are stated.
- Work at least one of the book's examples completely, with its actual numbers. Check every line of arithmetic yourself.
- Use the book's figures wherever they carry an idea, and explain what to look at.
- Add short questions for the class at points where a misconception is likely, and answer each on the next slide or in the notes.
- Close by returning to the opening problem, with the key results collected on one slide.
- A title states the point of its slide ("The error is orthogonal to the subspace"), at most about 60 characters.
- Keep the book's notation and transcribe equations exactly from the page images. Take facts, numbers and results only from the
  book. An analogy or illustration of your own is welcome when the notes call it that.

Notes are the words the lecturer says aloud on that slide, in natural spoken prose. Together they must come to about {words}
words, which is {minutes} minutes of speech; plan each slide's share before writing. They add the reasoning,
intuition and transitions rather than reading the slide out. They will be fed to a text-to-speech voice, so write mathematics in words
("lambda equals B transpose B inverse times B transpose x"), with no symbols, LaTeX, markup or stage directions.
""" + FORMAT + """
Return the whole deck."""

OUTLINE = r"""You are planning a university lecture from a textbook. source.pdf holds the pages to teach: {name}, from {book}.
Read every page of it, including equations, figures, examples and margin notes. {sheets}
The audience: {audience}. Speaking time: {minutes} minutes, which is usually {low} to {high} slides.
{extra}
Propose the outline only. The lecturer will edit and approve it before any slide is written, so make every choice visible.
- objectives: two to five things students will be able to do afterwards. prerequisites: what the lecture takes as known.
- slides: every slide in teaching order. Open with a concrete problem that makes the topic necessary, build each idea as intuition,
  definition, why it is true, example, work at least one of the book's examples completely, and close by returning to the opening problem.
  If the excerpt starts or ends in the middle of a neighbouring section, ignore the neighbour's text.
- title states the point of the slide in at most about 60 characters. covers says in one plain sentence what it shows, naming the
  book's example, figure or equation numbers it uses. Write mathematics there in words or simple Unicode, not LaTeX.
- pages: pages of source.pdf counted from 1; empty for slides without book content. minutes: speaking time; together about {minutes}.
- density: "standard" unless the lecturer asks for less (concise) or more (detailed) on each slide.
{change}"""

CHANGE = """
The lecturer has already seen an outline. outline.md holds it, including their own edits; its page numbers are the book's printed ones.
They now ask for this change:

{request}

Return the whole outline with that change made. Keep everything else, above all the lecturer's own wording, as it is."""

APPROVED = """
The lecturer edited and approved this outline. It takes precedence over the general advice below:

<outline>
{outline}
</outline>

Teach its slides in this order with these points, meet its objectives, and assume only what it says students know. Add no topics and
drop none. You may split a slide that would be too full. Its page numbers are the book's printed ones; its minutes show each
slide's share of the speaking time. Density: concise means at most about 30 words on a slide, standard about 60, and detailed
as much as fits without a layout fault.
"""

REVIEW = r"""You are the last person to check this lecture before it is taught. deck.json is the deck, source.pdf holds the book pages it
teaches, and {previews} show the slides as they will be projected.
Look at every slide image, then compare the content with the book pages. Look for:
1. Errors: equations, numbers, definitions or figure descriptions that differ from the book, and wrong algebra. Recompute the examples.
2. Slides that look wrong: overlapping or cut-off content, unreadably small text, a crop that misses part of a figure or includes stray
   text, large empty areas where a figure or example would help, raw LaTeX.
3. Teaching gaps: a symbol used before it is explained, a missing step students would stumble on, a slide with two unrelated ideas,
   repetition, a figure nobody explains.
4. Speaking time. {timing}
5. Notes that read the slide aloud, contain symbols, or do not match what is on the slide.

{outline}The layout program reported these faults, all of which need fixing:
{faults}

Fix what matters by returning edits. Each edit names a slide number from the deck you were given. "replace" gives the complete new slide,
or several slides when splitting one; "insert_after" adds slides (0 means at the start); "delete" removes one and has empty content. Edit a
slide only when the change is a real improvement, and leave good slides alone. An empty list is the right answer for a deck that is ready.
In the summary tell the lecturer, in a few plain sentences, what you corrected and what they should double-check.
""" + FORMAT

REVISE = r"""deck.json is a lecture deck made from the book pages in source.pdf. {sheets} {previews} show how the slides look now.
The lecturer asks for this change:

{request}

Return only the edits needed for it. Each edit names a slide number from deck.json. "replace" gives the complete new slide, or several
slides when splitting one; "insert_after" adds slides (0 means at the start); "delete" removes one and has empty content. Leave everything
else as it is, and take facts only from the book pages. In the summary say what you changed, in a sentence or two.
""" + FORMAT


OLD = """source.pdf holds the lecturer's old slides, not a book. The new deck improves on them on purpose, so corrected errors, shorter text and split
slides are right. Report only what the new slides get wrong or lost. Every slide keeps the old slides it is made from in pages.

"""


def lecture(name, book, sheets, audience, minutes, extra):
    return dict(name=name, book=book, audience=audience, minutes=minutes, low=max(5, round(minutes*.4)), high=max(8, round(minutes*.6)),
                sheets=sheet_text(sheets), extra=f"The lecturer also asks: {extra}\n" if extra else "")


COURSE = """course.md describes the course this lecture belongs to. Build on what it lists as already taught: refer back to it in a
sentence instead of teaching it again, and keep its notation. Do not teach what it lists as coming later. Facts still come only from source.pdf.
"""


def outline_prompt(*about, request=""):
    return OUTLINE.format(**lecture(*about), change=CHANGE.format(request=request) if request else "")


def write_prompt(*about, outline=""):
    values = lecture(*about)
    if outline:
        values["extra"] += APPROVED.format(outline=outline)
    return WRITE.format(**values, words=values["minutes"]*PACE)


def sheet_text(sheets):
    if not sheets:
        return "No figures were found automatically, so use crop ids for any figure you want."
    return ", ".join(p.name for p in sheets) + " show the figures found on those pages, each labelled with its id."


def claude():
    """The Claude Code program. A desktop icon may start with a short PATH, and older installs are only a shell alias."""
    usual = os.pathsep.join(str(Path.home()/place) for place in (".local/bin", ".claude/local", ".npm-global/bin"))
    return shutil.which("claude") or shutil.which("claude", path=usual)


class ClaudeCode:
    """Use the Claude Code login already on this computer. No API key."""
    name = "Claude Code"

    def __init__(self, model, effort):
        self.model, self.effort = model, effort

    def ask(self, folder, prompt, files, shape):
        names = ", ".join(p.name for p in files)
        guide = "" if not files else (f"The files are in the current directory: {names}. Read each one completely before answering. "
                 "The Read tool takes at most 20 PDF pages at a time, so read a longer source.pdf in several parts.\n\n")
        command = [claude(), "-p", "--model", self.model, "--effort", self.effort, "--tools", "Read", "--allowedTools", "Read",
                   "--setting-sources", "", "--no-session-persistence", "--output-format", "json",
                   "--json-schema", json.dumps(shape.model_json_schema())]
        # Claude Code would otherwise bill a key found here instead of using the login.
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        try:
            done = subprocess.run(command, input=guide+prompt, cwd=folder, env=env, capture_output=True, text=True, timeout=3600)
        except subprocess.TimeoutExpired:
            raise ValueError("Claude Code did not finish within an hour.") from None
        try:
            reply = json.loads(done.stdout)
        except ValueError:
            raise ValueError("Claude Code failed: " + (done.stderr or done.stdout).strip()[:500]) from None
        if reply.get("is_error") or reply.get("structured_output") is None:
            raise ValueError(f"Claude Code failed: {str(reply.get('result') or reply.get('subtype'))[:500]}")
        return reply["structured_output"], reply.get("total_cost_usd") or 0


class Api:
    """Use the Anthropic API with a saved key, ANTHROPIC_API_KEY or an 'ant auth login' profile."""
    name = "Claude API"
    RATES = {"claude-opus-5-6": (4, 20), "claude-sonnet-5-6": (2, 10), "claude-fable-5-2": (8, 40)}

    def __init__(self, model, effort):
        try:
            import anthropic
        except ImportError:
            raise ValueError("Install the API client first: pip install 'book2slides[api]'") from None
        self.sdk, self.model, self.effort = anthropic, model, effort
        self.client = anthropic.Anthropic(api_key=keys.find(keys.CLAUDE) or None)

    @staticmethod
    def block(path):
        if path.suffix in (".json", ".md"):
            return dict(type="text", text=f"{path.name}:\n{path.read_text(encoding='utf8')}")
        data = base64.standard_b64encode(path.read_bytes()).decode()
        kind, media = ("document", "application/pdf") if path.suffix == ".pdf" else ("image", "image/png")
        return dict(type=kind, source=dict(type="base64", media_type=media, data=data))

    def ask(self, folder, prompt, files, shape):
        size = sum(p.stat().st_size for p in files)*4/3/1e6
        if size > 31:
            raise ValueError(f"These pages make a {size:.0f} MB request; the API accepts 32 MB. Choose a shorter section or use Claude Code.")
        content = []
        for path in files:
            if path.suffix not in (".json", ".md"):
                content.append(dict(type="text", text=path.name))
            content.append(self.block(path))
        schema, spent = self.sdk.transform_schema(shape), 0
        # Now and then an answer never fits the schema and the API gives up. Asking again usually works. The last try goes without
        # the API's enforcement, because the answer is validated here anyway.
        for attempt in range(3):
            loose = attempt == 2
            words = prompt+(f"\n\nAnswer with one JSON object that follows this JSON schema, and nothing else:\n{json.dumps(schema)}" if loose else "")
            message, cost = self.send([*content, dict(type="text", text=words)], None if loose else schema)
            spent += cost
            if message.stop_reason != "schema_enforcement_failed":
                break
            print("  The answer did not fit the required format. Asking again...")
        if message.stop_reason == "max_tokens":
            raise ValueError("The answer was too long (max_tokens). Try a shorter section, fewer slides or fewer minutes.")
        if message.stop_reason == "refusal":
            raise ValueError("Claude declined this request. Try another model, or Claude Code under Settings > AI connection.")
        if message.stop_reason != "end_turn":
            raise ValueError(f"The model stopped early ({message.stop_reason}). Try again, or use another model.")
        text = next((b.text for b in reversed(message.content) if b.type == "text"), "")
        try:
            return json.loads(text[text.find("{"):text.rfind("}")+1]), spent
        except ValueError:
            raise ValueError("The model's answer was not in the required format. Try again, or use another model.") from None

    def send(self, content, schema):
        """One streamed request: the message and its cost."""
        output = dict(effort=self.effort, **(dict(format=dict(type="json_schema", schema=schema)) if schema else {}))
        try:
            # On a safety false positive the API retries with a fallback model inside the same call.
            with self.client.beta.messages.stream(
                    model=self.model, max_tokens=128000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                    output_config=output,
                    messages=[dict(role="user", content=content)]) as stream:
                message = stream.get_final_message()
        except TypeError as exc:
            if "authentication method" not in str(exc):
                raise
            raise ValueError("No Claude API key found. Add one under Settings > AI connection, or set ANTHROPIC_API_KEY.") from None
        except self.sdk.AuthenticationError:
            raise ValueError("Claude rejected the API key. Check it under Settings > AI connection.") from None
        except self.sdk.APIStatusError as exc:
            raise ValueError(f"The API returned an error ({exc.status_code}): {exc.message}") from exc
        except self.sdk.APIConnectionError as exc:
            raise ValueError("Could not reach the API. Check the network connection.") from exc
        into, out = self.RATES.get(self.model, (0, 0))
        usage = message.usage
        return message, (usage.input_tokens*into+usage.output_tokens*out)/1e6


class OpenAI:
    """Use the OpenAI Responses API. It gives the model both the text and an image of every PDF page."""
    name, priced = "OpenAI API", False    # Prices are not built in, so costs are shown as tokens.

    def __init__(self, model, effort):
        try:
            import openai
        except ImportError:
            raise ValueError("Install the API client first: pip install 'book2slides[api]'") from None
        key = keys.find(keys.OPENAI)
        if not key:
            raise ValueError("No OpenAI API key found. Add one under Settings > AI connection, or set OPENAI_API_KEY.")
        self.sdk, self.model, self.effort, self.client = openai, model, effort, openai.OpenAI(api_key=key, timeout=3600)

    @staticmethod
    def block(path):
        if path.suffix in (".json", ".md"):
            return dict(type="input_text", text=f"{path.name}:\n{path.read_text(encoding='utf8')}")
        data = base64.standard_b64encode(path.read_bytes()).decode()
        if path.suffix == ".pdf":
            return dict(type="input_file", filename=path.name, file_data=f"data:application/pdf;base64,{data}", detail="high")
        return dict(type="input_image", image_url=f"data:image/png;base64,{data}", detail="high")

    def ask(self, folder, prompt, files, shape):
        size = sum(p.stat().st_size for p in files)/1e6
        if size > 49:
            raise ValueError(f"These pages make a {size:.0f} MB request; OpenAI accepts 50 MB. Choose a shorter section.")
        content = []
        for path in files:
            if path.suffix == ".png":
                content.append(dict(type="input_text", text=path.name))
            content.append(self.block(path))
        content.append(dict(type="input_text", text=prompt))
        shape = dict(type="json_schema", name=shape.__name__.lower(), schema=shape.model_json_schema(), strict=True)
        reply = None
        try:
            for event in self.client.responses.create(
                    stream=True, model=self.model, input=[dict(role="user", content=content)], text=dict(format=shape),
                    reasoning=dict(effort=self.effort), max_output_tokens=64000, store=False):
                if event.type in ("response.completed", "response.incomplete", "response.failed"):
                    reply = event.response
        except self.sdk.AuthenticationError:
            raise ValueError("OpenAI rejected the API key. Check it under Settings > AI connection.") from None
        except self.sdk.APIStatusError as exc:
            raise ValueError(f"OpenAI returned an error ({exc.status_code}): {exc.message}") from exc
        except self.sdk.APIConnectionError as exc:
            raise ValueError("Could not reach OpenAI. Check the network connection.") from exc
        except self.sdk.APIError as exc:    # An error sent inside the stream has no status code.
            raise ValueError(f"OpenAI returned an error: {exc.message}") from exc
        if not reply:
            raise ValueError("The connection to OpenAI ended before the answer was complete. Try again.")
        if reply.usage:
            self.used = f"{reply.usage.input_tokens:,} tokens in, {reply.usage.output_tokens:,} out"
        parts = [c for item in reply.output if item.type == "message" for c in item.content]
        refused = next((c.refusal for c in parts if c.type == "refusal"), None)
        if refused:
            raise ValueError(f"OpenAI declined: {refused}")
        if reply.status != "completed":
            why = reply.error.message if reply.error else reply.incomplete_details.reason if reply.incomplete_details else reply.status
            raise ValueError(f"The model stopped early ({why}). Try a shorter section or fewer minutes.")
        return json.loads(reply.output_text), 0


def models(kind):
    """Models this connection can use. For an API key this asks the provider, which also tests the key."""
    client = backend(kind, MODELS[kind][0], "low")
    if kind == "claude-code":
        done = subprocess.run([claude(), "auth", "status"], capture_output=True, text=True, timeout=60)
        if '"loggedIn": false' in done.stdout:
            raise ValueError("Claude Code is installed but not logged in. Run 'claude' in a terminal once.")
        return MODELS[kind]
    try:
        found = [m.id for m in client.client.models.list()]
    except TypeError:
        raise ValueError("No Claude API key found.") from None
    except client.sdk.AuthenticationError:
        raise ValueError("The key was rejected. Check it and try again.") from None
    except client.sdk.APIConnectionError:
        raise ValueError("Could not connect. Check the network connection.") from None
    except client.sdk.APIStatusError as exc:
        raise ValueError(f"The provider returned an error ({exc.status_code}): {exc.message}") from None
    other = ("audio", "realtime", "image", "transcribe", "tts", "search", "chat", "codex", "instruct")
    if kind == "openai":
        found = sorted((m for m in found if m.startswith("gpt-") and not any(word in m for word in other)), reverse=True)
    return found


def backend(kind, model, effort):
    if kind == "auto":
        kind = "claude-code" if claude() else "api"
        if kind == "api" and not keys.find(keys.CLAUDE):
            raise ValueError("Claude Code was not found. Install it from https://claude.com/claude-code, run 'claude' once to log in, and try again. "
                             "Or add an API key under Settings > AI connection.")
    if kind == "claude-code" and not claude():
        raise ValueError("The 'claude' command was not found. Install Claude Code from https://claude.com/claude-code.")
    if model == MODEL and kind == "openai":
        model = MODELS["openai"][0]
    return {"claude-code": ClaudeCode, "api": Api, "openai": OpenAI}[kind](model, effort)


def validated(model, folder, prompt, files, shape, accept=lambda value: value):
    """One retry, telling the model what was wrong. The accepted value is returned with the total cost."""
    spent, note = 0, ""
    for attempt in range(2):
        data, cost = model.ask(Path(folder), prompt+note, files, shape)
        spent += cost
        try:
            return accept(shape.model_validate(data)), spent
        except (ValidationError, ValueError) as exc:
            error = str(exc)[:1500]
            note = f"\n\nYour previous answer was rejected: {error}\nReturn a corrected answer."
    raise ValueError(f"The model's answer was not usable: {error}")


__all__ = ["Deck", "Review", "backend", "outline_prompt", "validated", "write_prompt"]
