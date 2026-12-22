# Book2Slides

> **Start here: [bookdeck](bookdeck/README.md)** turns a chapter into a finished lecture with one command,
> `bookdeck make book.pdf 3.8`. The [audit](docs/audit.md) explains why it replaces the workflow described below,
> which is still installed.

Book2Slides turns an approved chapter outline into an ordered set of lectures with native PowerPoint speaker notes. Start with [installation](#quick-install-on-pop_os-or-ubuntu-2204), then try the [two-lecture walkthrough](#offline-course-walkthrough) or [draft with a model](#draft-one-approved-lesson). The [development brief](docs/development.md) tracks broader goals.

## Desktop: unified Developer Workspace

The standard `book2slides-desktop` launcher (including the Linux installer and
the Windows launcher) now opens directly into the Developer Workspace, with
**Step 1 · Import** through **Step 6 · Export** in one window. Use the Course
navigator to choose a textbook, choose an output folder, and open or resume a
`textbook.json` project. **File → Recent projects** remembers these
projects. In Step 2, use **Select PDF pages…** to open a separate maximizable
PDF window. Check individual pages, mark a range by navigating from its start to
its end, or add ranges such as `6-12,20`. Click **Use selected pages**, then
**Build course outline**. The new outline is local, uses only those physical PDF
pages, and is created in a separate project folder if another course is open.
In Step 4 or Step 6, **Export available slides…** snapshots any
saved slide drafts as separate lecture and (in Book mode) chapter PowerPoints,
even while other lectures or agent stages are unfinished. Missing narration,
visuals and review stages are identified; pending narration is only a placeholder.
Pause generation before local export. Use **Open intermediate export** to reopen
the latest snapshot. Previously exported files remain in their own folders.

When exiting, confirm **Are you sure you want to close the app?** If production is
running, the confirmation pauses after the current request and then closes. On
reopening the same project, Step 4 restores its lecture/chapter/course scope and
continues from missing agent stages only after you approve the remaining requests.
A request interrupted before its response was saved may require a paid retry.
Intermediate export never consumes AI credits or enables final-course video by itself.

Invalid agent responses are checked for safe local repairs first (for example,
tabs or carriage returns in prose and missing curriculum objectives recoverable
from the approved outline). The original response is archived and all existing
validation still applies. Unrepairable results remain failed with their
checkpoint. When approving a production run with a positive budget, optionally
authorize one additional same-provider corrective call per failed stage;
the extra request is separately estimated and reserved. No automatic paid retry
is enabled by default.

**Settings → Claude API… / OpenAI API…** uses the same desktop keyring
as before; choose the provider in Step 4. The Research IDE, Markdown studio,
math OCR and Colab ZIP diagnostics remain available in Tools / View.

The Developer Workspace is the **only installed desktop GUI**. Old launcher
arguments no longer open the retired wizard. Open either project format via
**File → Open project…** or **Recent projects**.

- Existing `textbook.json` projects open in place with their saved revisions,
  exports and agent checkpoints.
- Older `project.b2s` projects open a read-only saved-project inspector. You can
  view saved outlines and drafts and open existing PDF/PPTX files without changing
  the original project. **Create editable copy…** validates the original source
  and compatible lecture scope, then creates a separate textbook directory. It
  retains an unchanged approval revision and matching six-agent checkpoints
  (and their budget) when available. Incompatible outlines, modified sources,
  symlinked state or interrupted worker receipts are not silently migrated.
  Prior direct-draft slides and exports remain in the original project, rather
  than being marked as six-agent completion. Close other Book2Slides instances
  before creating a copy.

Historical descriptions of the previous interface below document earlier releases;
for current workflow and shortcuts see the [Developer Workspace guide](docs/research-workspace.md).

## Book2Slides 3.0 — textbook-scale production

On **Generate slides**, select an unfinished lecture in an existing course run and choose **Repair or move lecture to Colab**. If Book2Slides saved a rejected response, you can edit and validate its JSON locally. To generate the lecture with Qwen on a Colab GPU, export its notebook, upload it to Colab, and run the three cells. The notebook contains the selected lecture’s source passages. It uses temporary runtime storage and uploads no files automatically. Download its draft JSON and import it into the same lecture. Resume the course using its existing provider settings after importing as many individual lecture drafts as you want to use. Valid saved drafts are reused.

For a long textbook, use **Import → Book mode · Segment textbook locally** (automatically suggested for a large reading when the previous method was local headings). Select the page range or entire book. This stage needs no API key and sends no text to a provider.

- The planner preserves source IDs, pages, figures and equations, using chapter headings/file boundaries and bounded lecture units (target: 1,050 words, 20 blocks and 18 KB). It cannot split an indivisible source block; review oversized blocks and OCR warnings before generating. Chapter detection is heuristic; inspect the chapter/lecture sequence before approval.
- Review and edit the outline, then approve it. In **Generate slides → Course production**, select Claude or OpenAI. The optional lower-cost routing uses Claude Haiku or GPT-4o mini for curriculum and assessment, with your selected model for slides, notes, visuals and review. The actual model IDs are listed in the approval preview. Confirm availability in your account.
- Set a **Project production budget** in USD. It persists in `production-budget.sqlite3` across sessions and outline revisions within the same project. Estimates are reserved before dispatch, then replaced with the reported usage cost when available. Failed, stopped and interrupted requests remain conservatively estimated if usage is missing. Unpriced calls pause limited runs. This tracks **3.0 Course production calls only**; prior releases, independent Agent Studio/outline/API calls, other projects and provider charges are not included. It is an estimated spend guard, not a hard provider billing cap.
- Select **Review and run → Preview request data** before approving. Each lecture uses up to six generation calls; each individual slide-generation batch still has 2–10 slides. The job includes bounded context from nearby and relevant earlier lectures. No source image bytes or API keys are sent in the preview. Relevant cited text and previous output are sent to the explicitly approved provider.
- Reopen the same project after interruption. Completed agent checkpoints and recoverable worker responses are reused. A request interrupted before its response was written cannot be known to have completed and may require a paid retry. Inspect remaining calls and uncertainty before resuming.
- **Export course** retains lecture PowerPoints and produces combined chapter PowerPoints for Book mode using reviewed slide canvases and their native notes. There is no fixed chapter/course slide-count cap; practical limits include CPU, memory, storage and rendering time. Each lecture still has its own assessments and video workflow.
- The production dashboard reports chapter/slide totals, citation coverage, completed agents, remaining calls, projected spending, tracked spend and uncertain calls. `batch-quality.json` maps every source block to slide references and contains local teaching/visual/QA checks. `knowledge-index.json` records the lecture sequence, objectives, prerequisites and slide titles. Citation coverage and lexical QA are not proof of factual accuracy: review all outputs before teaching.
- Use **Produce videos** to send individual lecture decks to SlideStudio and package the narrated course.

CLI for local outline preparation:

```bash
book2slides plan textbook.pdf outline.json --book --audience "University students"
book2slides approve textbook.pdf outline.json approved.json
```

Use the desktop project workflow to generate and review a complete course. Begin with one chapter before approving the entire textbook budget.

### Mathematical PDF preparation with Colab

To reopen a downloaded results ZIP, choose **Import Colab results** on the Import screen. Select the ZIP and its original PDF. Book2Slides verifies the PDF checksum and opens review using the range saved in the ZIP.

With 3.0.1, export a fresh notebook for corrected page-level equation mapping and converter-specific checkpoints. To reopen a preparation session, select the same PDF and choose **Resume saved job** with its `.book2slides.json` file. The results ZIP must match the selected pages. Reviewed exports use separate asset folders beside their Markdown files.

For a PDF whose equations do not extract cleanly, select the page range and choose **Prepare equations · Colab** before planning the outline. The preparation window creates a notebook and matching job sidecar tied to the PDF SHA-256 checksum. Upload the notebook to Colab and run its five numbered cells one at a time. If the upload fails verification, retry step 3 with the exact original PDF.

Upload the PDF directly from your laptop in step 3. The notebook processes 5–100 pages per batch (20 by default) and stores checkpoints in temporary Colab storage. You can resume completed batches within the same runtime. A runtime reset clears these files. **Marker** handles math and layout, with **PyMuPDF** as the fast fallback for text, previews, embedded images and tables. Download the results ZIP before closing or resetting the runtime.

Import that ZIP in the same Book2Slides window. Book2Slides verifies that it belongs to the selected PDF, rejects unsafe paths and missing or reordered pages, and lists detected equations beside the original page. Correct the LaTeX, then choose **Use reviewed source**. The resulting Markdown and `prepared-assets` folder become the input to the normal Book mode outline and slide workflow.

The preparation window tracks **Notebook → Colab → Results → Equations** in its job sidecar. Its quality gate blocks the handoff when pages are missing or blank or when an equation cannot be rendered locally. A score also accounts for uncertain page boundaries and low-confidence equations, but the score is only a triage aid: rendered LaTeX can still express the wrong mathematics. Equation review opens the detected PDF crop when available, with the full page as fallback.

Choose **Test one chapter first** to limit the first preparation run to the next chapter boundary or at most 20 pages. This prepares a safe pilot range; it does not authorize or launch paid generation. After reviewing the prepared source, continue through Book mode and approve the normal model-request preview.

Equation detection is a review aid, not a mathematical correctness guarantee. Marker may return batch-level Markdown when it cannot recover exact page boundaries, and the window flags this for review. PyMuPDF cannot convert arbitrary equation images into reliable LaTeX; use Marker on Colab for equation-heavy or scanned books.

### Sharing and Moodle

Share only `study-course.zip` or `narrated-course.zip` with learners. Extract the ZIP and open `index.html` locally, or add it as an IMS content package resource in Moodle. Both include decks, transcripts, flashcards and practice guides with self-checks. The narrated option adds MP4 and SRT files. Review slides and notes before sharing. For graded questions, import `moodle-questions.xml` separately in the question bank using Moodle XML, then add the questions to a quiz. Keep this file private because it contains answer keys. Test in a practice course before distributing.

## Lecture Director in 2.7

Open **Export → Video production → SlideStudio** on a published course, or **Create video** on a reviewed Agent Studio lecture. Select **Lecture Director** to review slide previews, narration, questions, numerical results and consistency across the queue. The course window stays open independently, so you can work elsewhere in Book2Slides during production. Keep the app running until the queue finishes. **Generate all** processes lectures in order with the same voice, speed, resolution and direction settings. A subsequent run can reuse matching results.

1. Use a common course theme and brand when publishing. The Director compares theme, mode, brand and logo metadata across available design files. Resolve any differences by publishing with the same design. It leaves approved decks untouched.
2. For each worked example, ask students to predict the result. Give each step a separate sentence, naming the operation. For example, use “Which score wins? Start with these logits. Subtract the largest value. Exponentiate each difference. Divide by the total.”
3. Apply settings to the queue. The optional question pause uses SlideStudio's 0.8-second Storytelling pause after the first supported English question per slide. Explicit pause cues take priority. Automatic questions come from the Agent Studio narration prompt. The Director never rewrites approved notes.
4. After rendering, reopen **Lecture Director** to see local times in seconds and step or reveal markers for the selected result. Each take contains a director.json timing report with frame indices at 30 fps. Replaced decks do not inherit old timing data.

The Director uses actual sentence boundaries and ordered English keywords for the ten AI scenes. Unmatched steps share the time between anchors. Other simulations retain their slide-length timing. Editable Book2Slides formulas reveal at equals signs. Rendered equation images appear as a unit. Camera focus uses a gentle zoom on the first recognized figure, equation or simulation. Turn off **Direct timing and equation reveals** for the previous playback behavior. Use **Animate simulations and diagrams** to enable moving simulations.

The review flags selected conflicting English numerical claims for backpropagation, 2 × 2 matrix products and softmax. It also checks plain numeric equations in the review dialog. Values displayed above the narration are calculated references. An unflagged claim can still be wrong if its wording or calculation is unsupported. Review before distributing.

**Illustrated pipeline** draws a native vector sequence from two to four labels, with shapes for signals, arrays, networks, predictions and text. Try a cited source line such as “Input vector → Neural network → Prediction”. Select the illustrated option in **Cited visuals** or ask the visual designer to organize the cited concepts. The result is editable in PowerPoint.

## Animated AI and machine learning explanations in 2.6

On an unlocked slide, open **Visual studio → Visual → Scientific animation**. Select an animation, adjust its inputs and use **Previous step** and **Next step** to examine each calculation. **Play** previews the sequence. **Apply animation** keeps the text, citations and native speaker notes. Undo restores the prior visual.

| Scene | Teaching example |
| --- | --- |
| Tokenization | Build a lowercase, punctuation-free word vocabulary from “Cats chase mice. Mice chase cats.” Repeated words reuse IDs. |
| Embedding lookup | Look up IDs 10–12 in an illustrative two-dimensional table and plot the rows. |
| Positional encoding | Add the position vector [sin p, cos p] to each row. Shift the starting position to compare results. |
| Transformer block | Trace up to four pre-norm decoder blocks with masked attention, feed-forward layers and residual connections. |
| Query, key and value | Multiply a selected row by three different projection matrices. |
| Multi-head attention | Compare two unmasked heads using identity and swapped query projections, shared keys and scalar values [1, 4, 2]. Each head applies softmax to scaled scores. The final projection is schematic. |
| Matrix multiplication | Change two inputs and calculate each output cell of a 2 × 2 product. |
| Backpropagation | Evaluate a single-weight model, half squared loss, the chain rule and one weight update with target 1. |
| Next-token generation | Follow greedy selection through three fixed example distributions. Temperature affects probability shares while preserving the winner. |
| Softmax derivation | Set three logits, subtract the maximum, exponentiate and divide by the sum. |

These independent examples use illustrative data and fixed vocabulary. The attention demonstration is bidirectional, while the decoder diagram is causal. Treat each scene as a separate worked example. For a consistent tokenization and lookup sequence, keep the first ID at 10 and the vector scale at 1. Use the 2.4 attention story for your own token labels and score table.

Agent Studio offers matching scenes from cited passages and checks proposed parameters against their ranges. Check that the illustration matches your teaching example and narration. AI suggestions do not run model code or extract weights from a trained model.

For motion, export with **Animate simulations and diagrams** enabled in Video production. Each animation spans the narrated slide and pauses briefly on its last step. Check alignment with speech before distributing. PowerPoint retains a static poster, its animation recipe and the speaker notes. The MP4 and SlideStudio project contain the motion.

## Generative scientific animations in 2.5

Open **Visual studio → Visual → Scientific animation** on an unlocked slide. Choose a simulation and adjust its parameters. Press **Play** or drag the slider to inspect intermediate states. Edit the annotation to explain what students should notice. **Apply animation** replaces the current visual, preserving the title, slide text, notes and citations. Undo restores the previous visual.

| Simulation | What to try |
| --- | --- |
| Gradient descent on L(x) = x² | Start at −3. Compare rates 0.1, 0.85 and 1. The last case alternates between −3 and 3 at constant loss. |
| Loss contours on L(x, y) = x² / r + y² | Compare r = 1 with r = 5. The starting position is (−3.6, 2.4). |
| Harmonic motion | Follow the vertical projection of uniform circular motion as the angle increases. |
| Wave superposition | Set both cycle counts to 2. Change the second phase from 0 to 180 degrees for complete cancellation. |

The optimization marker interpolates between discrete updates. The readout shows the most recently completed update. The preview runs for ten seconds. The video fits the simulation to the narrated slide and holds the final state briefly. Timing follows overall slide length, so check the timing of any spoken references to individual steps.

Agent Studio offers simulations for matching concepts in cited passages. Its visual designer can select a scene and propose bounded numerical parameters. Review the illustrative settings against the lesson. The renderer computes each frame locally with Python and Pillow. It accepts only the listed simulations and never executes provider-supplied code. No diffusion model, paid image service or GPU is required.

The PowerPoint file contains a static poster and stores the recipe in the picture name. Keep this name intact for video export. The visuals folder includes JSON, an SVG containing the raster poster, and CSV trajectories for the two optimization models. In **Video production**, keep **Animate simulations and diagrams** checked. The SlideStudio runtime needs Pillow, DejaVu Sans Bold and FFmpeg with libx264. Each simulation becomes a silent video layer in the exported SlideStudio project. Disable animation to use just the posters. Existing 2.4 story motion uses the same switch.

## Visual storytelling in 2.4

Open **Visual studio → Visual → Visual story · Attention** on the first of four unlocked slides. Preview scores, softmax, a query-by-key heatmap and a weighted output. **Replace four visuals** updates those slides together and clears their previous visual layouts. Undo restores all four. Reopen the sequence to change all four inputs together. **Scientific visuals** also lets you use or edit a single scene independently. Check your notes after edits. The editor preserves narration and citations even when numbers change.

The built-in example illustrates one unmasked self-attention head. Its numbers are teaching inputs, not measured model activations. For a source-driven example, put this marked table in one source passage.

```text
Attention table [Cats,2,1,0,1; chase,1,0,1,4; mice,0,2,1,2]
```

Use 3–5 unique labels starting with a letter, up to eight characters. Each row contains a label, one already scaled logit per key in row order, then one coordinate of that token's value vector. Enter numbers from −99 through 99. The focus query is the last row. Book2Slides subtracts the row maximum before exponentiation, normalizes each row and multiplies the weights by the values. Displayed numbers are rounded. The exported `visuals/` folder includes editable input JSON, SVG artwork and a CSV of weights and outputs.

Agent Studio supplies the calculation to the agents when it finds one valid marked table. The visual designer can select a scene only from a slide's cited passages. Review the proposed sequence before publishing. For prose without a table the agents can still suggest qualitative diagrams.

**Animate simulations and diagrams** in Video production adds moving signals to dense networks and timed underlines to attention scenes, process flows, concept maps, block diagrams and LSTM gates. Book2Slides matches labels in order to narration sentences, falling back to evenly distributed cues when timing or wording differs. These cues take precedence over automatic pointer tracking on supported slides. Preview the timing before distribution. PowerPoint keeps editable static artwork and native speaker notes. Motion lives in the SlideStudio project and MP4.

## Video production in 2.3

### Standalone video in Book2Slides

On Ubuntu or Pop!_OS, run `./install.sh --with-video` to install the optional
Kokoro runtime and verified voice files in Book2Slides’ own environment and
user data directory. The setup downloads the models once. SlideStudio is
optional for this workflow.

Import a PDF, approve the outline, generate the slides and speaker notes,
then publish the course. On **Export**, select a lecture and click
**Generate selected video in Book2Slides**. Choose an English Kokoro voice
and 720p or 1080p. Each take contains a narrated MP4 with a selectable
caption track, a separate SRT and a transcript. SlideStudio remains
available for its timeline, pointer motion and animated diagrams.


### One-command PDF-to-video setup on Linux

After cloning Book2Slides, run `bash install-video-workflow.sh` on Ubuntu or Pop!_OS amd64. It reuses an existing SlideStudio 2.2.0 runtime or calls SlideStudio’s own installer on a fresh machine. Both private repositories require GitHub access. The setup installs Kokoro through SlideStudio’s model installer and checks the Book2Slides connection. Use `--with-pointer` to add MiniLM, or `--no-launch` to verify setup without opening Book2Slides. Initial setup requires internet access.


Book2Slides can produce narrated lectures locally through an existing [SlideStudio Professional](https://github.com/berdakh/slidestudio) installation. This optional integration targets SlideStudio 2.2 on Linux. SlideStudio keeps its own Python and model files. Book2Slides does not install or patch it.

1. Launch SlideStudio once after installation and install **Kokoro** in its model manager. Install **MiniLM** for pointer tracking and zoom. Make sure FFmpeg, ffprobe and LibreOffice Impress are available. Close SlideStudio if you want to free memory.
2. For one reviewed Agent Studio lecture, select **Create video** and approve the package. For a published course, select **Export → Video production → SlideStudio**. The course queue uses the approved numbered decks.
3. Choose a voice matching your script language. **Preview first 38 words** creates a local WAV and opens it in your system player. Set speech speed and resolution. Rendered slides preserve PowerPoint layout. Simplified editable import is optional and can change complex diagrams.
4. Select **Generate selected** or **Generate all**. Production uses the approved speaker notes without redrafting or added introductions. A slide with missing notes fails that lecture. Remaining lectures continue. If you stop, rerun with **Reuse completed work** checked. Completed matching videos are reused, and SlideStudio can reuse unchanged slides on a rebuild. An unfinished lecture restarts. The displayed percentage estimates progress from slide and frame counts.
5. **Play video**, **Files** and **Open in SlideStudio** work after production. The project's `videos/` folder holds versioned takes. Each includes an H.264 MP4 with AAC audio, selectable captions and chapters, a separate SRT, chapter list, transcript, build report, and the SlideStudio project. Keep the manifest and assets together. Check visual focus, captions, timing and pronunciation before distribution.

**Runtime discovery.** The desktop app checks `BOOK2SLIDES_SLIDESTUDIO_PYTHON`, your saved selection, the SlideStudio 2.2 desktop environment under `$XDG_DATA_HOME/slidestudio/app-2.2.0/bin/python` (normally under `~/.local/share`), and `~/slidestudio/.venv/bin/python`. Use **Locate Python** to choose a trusted SlideStudio environment's `bin/python` if needed. The adapter uses internal SlideStudio interfaces. Check compatibility when upgrading SlideStudio. Video production does not require a cloud account or pass the OpenAI and Anthropic keys to the worker.

**Hardware.** Auto lets SlideStudio probe NVENC, Quick Sync and VA-API before CPU encoding. Local inference uses CUDA only when available in SlideStudio's ONNX runtime. CPU mode requests CPU inference and x264. Start with 720p on a laptop, then try 1080p or 2160p. Pointer placement is estimated from spoken sentences and slide labels. Zoom can crop slide edges.

**Integration test.** With both apps configured, run `B2S_TEST_VIDEO=1 QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest -v test_video` from Book2Slides. This generates a short real CPU video and checks a second run for reuse. The optional importer test uses `TEST_SLIDESTUDIO=1` and requires SlideStudio to be importable by the test interpreter.

## Visual teaching in 2.2.3

In **Generate → Agent Studio**, the slide designer uses a passage index of extracted figures and equations to plan the deck. The target is a short title and up to eight words of body text per slide. Keep the full explanation and an intuitive example in speaker notes.

The visual designer aims for one useful visual on every slide. It prioritizes relevant extracted textbook pictures, plots for quantitative comparisons and diagrams for processes or relationships. It can leave a slide text-only when the source cannot support a useful illustration. Check that captions match the extracted pictures before presenting.

**Visual designer → Output** and the exported teaching plan list visual coverage, text-only slides and slides over the body word target. The reviewer checks these against the final canvas. These checks guide revision without truncating notes or changing existing decks.

## Text-only lessons, long outlines and saved keys in 2.2.2

**Saved keys on Linux.** Run `./install.sh` to install `libsecret-tools`. Open **Claude API** or **OpenAI API**, enter your key once and choose **Save key**. The desktop app retrieves it from your login keyring after restarts and updates. The saved value takes priority over that provider's environment variable in the desktop app. The CLI continues to use environment variables. **Use for session** overrides the current value temporarily. **Clear key** also deletes the saved entry when available. It cannot remove an external environment variable. If the keyring is unavailable, unlock your desktop keyring and restart or use a temporary key. No plaintext fallback file is created. Older session keys must be entered again once.

**Long outlines.** Claude and OpenAI planning split long selections into ordered requests of at most 24 passages each, targeting at most 50,000 bytes of passage data per request. A single oversized passage stays intact. Review the number of requests, estimated total, per-batch costs and text before approving. The app validates the returned IDs for each batch and combines the results into one draft. Check the transitions between batches during approval. A failed batch stops planning. Restarting planning sends previous batches again and may incur additional charges.

**From prose to slides.** Import a UTF-8 `.txt` file with blank lines between paragraphs. After outline approval, use **Generate → Agent Studio**. Slide designer can turn related ideas into two bullets. Visual designer can draw flows, block diagrams and concept maps from cited text, or propose a symbolic equation when the text specifies the relationship. Verify proposed symbols and assumptions against the source before export. These suggestions need human review.

**Narration.** Automatic timing targets at least 120 words per slide on average, up to 3,600 words per lecture. The initial estimate uses six slides when the count is unknown. The target adjusts to the actual slide count, with more time for worked examples. Explicit minutes take precedence. Leave **Add an intuitive example where helpful** enabled to request an explanation followed by a source example or a clearly framed analogy. Check short scripts in **Narration desk**. These are generation targets, so inspect the script before recording.

## Classroom narration in 2.2.1

In **Generate → Agent Studio → Teaching brief**, Professor is the default style. Set speaking time and pace to give the Narrator room to explain the reasoning. Each slide gets a delivery cue based on its purpose. For a worked example the professor walks through the inputs, explains each step and interprets the answer. Only the spoken words go into PowerPoint notes.

For an existing lecture, use **Narrator → Run again**, inspect the script in **Narration desk**, then rerun **Reviewer** before export. Rerunning the Narrator uses the slide agent's original output and can replace active canvas edits. For a manually edited deck, use the Narration desk to edit scripts locally while keeping the canvas intact. Read-aloud hints flag slide reading, presentation directions, very short explanations and long sentences. They never rewrite your text or block saving.

## Scientific visual intelligence in 2.2

After approving an outline, open **Generate → Agent Studio → Visual designer**. The designer can select a figure, a renderable equation or a suggested scientific template from the passages cited by each slide. Claude and OpenAI receive text descriptions and slide-specific references. The app resolves references locally and rejects choices belonging to another slide. The designer can also propose a process flow, concept map or block diagram.

Open **Slide canvas → Cited visuals** to compare candidates against the source, preview the result and apply a replacement without another API request. Your citations and native PowerPoint speaker notes stay intact. Use Undo to revert the replacement. For custom diagrams, open **Scientific visuals** in the visual controls.

- **Dense network** accepts 2–6 layers with 1–6 units each. A passage such as `dense network 3 → 5 → 4 → 2` supplies the widths. In the editor enter `3, 5, 4, 2`.
- **LSTM cell** shows a standard cell with forget, input, candidate and output paths. Check the architecture against your source before using it for a variant.
- **Activation curves** plots sigmoid, tanh and ReLU locally over inputs from −4 to 4. Choose one or more functions, one per line.
- **Equation checks** compare simple numeric equalities using exact fractions and flag unequal values or division by zero. Check symbolic formulas, units and rounding manually.

Network and LSTM diagrams use editable PowerPoint shapes and connectors. Plots and textbook figures appear as images. The exported `visuals/` folder includes an index, SVG files for scientific templates and equations, template JSON, plot samples in CSV and equation source in TeX. Original textbook figures are not vectorized.

## Teaching brief and narration desk in 2.1

Open **Generate → Agent Studio → Teaching brief** after approving the outline. Choose the academic level and teaching style. Set a slide target (automatic or 2–10), speaking time (automatic or 1–20 minutes), speaking pace (60–200 words per minute), worked examples and comprehension questions. The settings apply to the selected lecture. Saving a changed brief resets the active agent outputs after confirmation. **Restore previous draft** swaps back to the last archived brief and outputs. Existing exports remain in place.

All agents see the brief. The slide designer links slides to numbered approved objectives and identifies each slide’s purpose. The narrator gets a per-slide word target with extra time for examples. The reviewer receives a timing and alignment report. Duration and slide count are targets. Check the coverage of each objective yourself. Older decks and some manually rewritten slides can show unmapped objectives.

Once the narrator finishes, open **Narration desk** to compare speaker notes with the cited passages, review the objective map and adjust the script. Estimates use word count and speaking pace without accounting for pauses. Edits require no API call. Changing the narration clears the reviewer result. Run the reviewer again before exporting. The learning package includes an instructor file named `teaching-plan.html` with teaching sequence, objective coverage, pacing and scripts. The PowerPoint deck contains the final notes in each slide’s native Notes area.

## Agent Studio in 2.0

Import your source, review the plan and approve it. On **Generate**, select an approved lecture and open **Agent Studio**. The standard **Generate slides** button still runs the original course workflow, including local Ollama. Agent Studio works on one approved lecture at a time and keeps separate files.

1. Enter an API key with **Claude API** or **OpenAI API**. In Agent Studio, select any agent on the workflow canvas. Under **Settings**, choose a provider, enter a compatible model ID, and save. Use **Use this model for all six** to work with one key. Settings apply to that lecture. The settings tab also accepts teaching guidance and an optional estimated spending limit per run.
2. **Run team** walks through the pending agents in sequence. **Run agent** requests only the selected step. Preview the lecture text, recipients, prompts and estimated charges before authorizing. This approval permits intermediate work generated during this run to go to the listed providers. For exact control over each handoff, run one agent at a time. No provider receives the other provider’s API key.
3. Curriculum develops a teaching sequence within the approved outline. Slide designer cites the selected passages. Narrator writes one spoken script per slide. Visual designer supplies flow, block or concept diagrams. Assessment prepares retrieval cards, a study guide and multiple-choice questions. Reviewer checks the assembled slides, notes and assessments against the source. Inspect the results yourself, including scientific accuracy and the quiz answer key.
4. If a request fails, inspect the agent. **Edit output** lets you repair structured JSON when available. **Resume team** reuses completed work. Select a finding in Reviewer to send feedback to that agent with **Run again**. Each new call needs approval. Updating an upstream result resets dependent agents. Use **Slide canvas** after the slide, narration and visual steps to edit individual slides, diagrams and notes. Saved canvas edits require a fresh review. If an upstream rerun replaces edited slides, the previous canvas is archived locally.
5. **Export package** asks for your approval and writes a new folder under `agents/<outline revision>/lecture-NNN/package-…` inside the project. PowerPoint scripts are stored in each slide’s native Notes field and checked against the saved deck in presentation order. A separate Markdown copy is included. The export also contains a study guide with answers, a two-column flashcard CSV, a Canvas LMS QTI 1.2 quiz ZIP, and instructor files including cited text, solutions, quality checks and agent output. Import only `canvas-quiz.zip` as a quiz in Canvas and check the preview before publication. The full folder is for instructors.

Agent Studio uses the existing Claude Messages and OpenAI Chat Completions connections. Choose an OpenAI model that accepts JSON object responses. Agent Studio estimates use the bundled price table and heuristic token counts. The limit pauses requests based on estimates and available reported usage, and cannot cap actual provider billing. Activity shows reported tokens for this lecture. A stopped or failed call may still incur charges. Intermediate data is stored locally in the project, so protect the project like the source textbook.

## Resume after a slide length error in 1.5.5

If a course stopped with “Shorten the title or body”, open the existing `project.b2s` and click **Resume generation** with the original model and settings. The app reuses saved lecture drafts. It generates the unfinished lecture again and continues with the rest of the course.

Book2Slides reflows oversized AI-generated text locally. If the title still exceeds 38 characters or the body needs more than two lines of 52 characters, it adds an ellipsis and keeps the original in **Review → Sources**. Check that shortened text still conveys your intended meaning. Use **Edit slide** to revise it. The adjustment leaves speaker notes and citations intact and requires no additional AI request. Manual edits still use the original length limits.

## Review omitted passages in 1.5.4

Ollama receives short passage IDs during planning. Book2Slides restores the original IDs and removes repeated references within a local lesson. For any provider, if an otherwise valid outline omits passages, the app attaches each omission to the closest original citation in reading order, preferring the same PDF page. This requires no second model request. The run log reports how many passages were assigned locally.

In **Plan**, open each lecture marked **Check sources**. Review the **AUTO-ASSIGNED** passages against the title and objectives. Placement depends on proximity and can be wrong. Complete source coverage does not guarantee the model discussed each passage. To change a placement, close the project, move that ID between the lessons’ `source_ids` and `restored_ids` lists in the draft `outline.json`, then reopen the project. Approval checks every reference and rejects missing coverage. Malformed replies, unknown IDs and outlines without any usable citations still fail.

To skip local inference for planning, select **Local · Use chapter headings** during import. You can still choose Ollama or a cloud model for slide generation.

## Correct outline numbers in 1.5.3

If a generated lesson contains a number missing from its cited passages, Book2Slides now saves the otherwise valid outline as a draft. In **Plan**, select a lecture marked **Check numbers**. The amber panel lists the affected fields and values. Compare them with **Source passages**, then correct or remove the unsupported numbers, including any added numbering in review notes. Edits save locally. **Approve outline** checks the source again without calling the model.

For CLI use, edit the flagged fields in the saved draft and run `book2slides approve` with the original chapter, draft and a new output file. Earlier versions discarded these rejected outlines, so a failed 1.5.2 run requires a new outline.

## Test a key and estimate costs in 1.5.2

Open **Claude API** or **OpenAI API** in the top bar. Paste a key or leave the field blank to test the current key. Click **Test connection** to request the provider’s model list. This sends no textbook text and generates no tokens ($0.00 estimated generation cost). Success confirms permission to list models. Billing, quota and access to a specific generation model can still affect a request. Click **Save key** to remember it or **Use for session** to keep a new key in memory only.

Before sending a cloud request, check the estimated USD cost and token counts. Course previews show each lecture and the sum for pending calls. Cached lectures cost $0.00 to reuse. After an outline or course request, **Run log** shows token counts and estimated charges when the provider reports usage.

Estimates use prompt size, expected output length and standard uncached text rates from [Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) and [OpenAI](https://developers.openai.com/api/docs/pricing/) checked December 14, 2026. The app shows “price unavailable” for unlisted models or over 100,000 estimated input tokens per request. Actual charges can vary with output length, reasoning, caching, retries, account terms and price changes. The estimate sets no spending limit.

## Progress and troubleshooting in 1.5.1

While planning an outline or building a course, the bottom bar shows the current stage, estimated percentage, elapsed time and estimated time left. For local Ollama requests, the desktop app reads streamed output and estimates progress from the amount of text generated. Before enough output arrives, or when the estimate runs out, it shows “estimating…”. A long pause can mean the model is loading or processing the prompt. Course progress also uses the number of lectures drafted, rendered and exported. Only a completed worker reaches 100%.

Click **Run log** during or after a task. Click **Copy log** in that window or directly in a worker error dialog. Review the text before sharing. Logs include timestamps, the operation, software versions, provider, local model tag, selected PDF range when available, stages, exit status and recognized error categories. They omit the manuscript, generated text, raw server errors, document paths and API keys. Nothing is uploaded automatically. **Open folder** shows the last 30 main workflow logs under `~/.local/state/book2slides/logs/` or the equivalent XDG state directory. If the directory is unavailable, copy the in-memory report before starting another task.

## Anthropic Claude API

Use **Claude API** in the top bar to enter an Anthropic Developer API key. The field masks the key. **Clear key** removes the active key and its saved keyring entry when available. Alternatively set `ANTHROPIC_API_KEY` in the launching environment. An environment variable set outside the app will be available again on the next launch. Keep keys out of model fields and projects.

Choose **Claude · Anthropic API** in Import for outlines or Generate for approved lectures and speaker notes. The default model ID is `claude-sonnet-5-5`. You can enter another supported Claude model ID. Claude slides also support regeneration, guided improvements, selection rewrites and single-slide diagram suggestions. Batch diagram generation remains local to Ollama.

The preview shows the target service and selected text before transmission. Review the selection carefully, especially for confidential sources. Course confirmation covers the missing lectures in that run. Requests go to the [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create) and may incur charges. A ChatGPT subscription does not provide Anthropic API credit.

For the CLI, set the key in the environment and use `--claude MODEL` on plan, draft, course or regenerate. For example, preview an outline from the repository root with the following command.

```bash
.venv/bin/book2slides plan examples/course.md claude-outline.json --audience "Engineering students" --claude claude-sonnet-5-5
```

After checking the text, repeat the command with the printed `--consent` value. The approval is specific to the provider, model, prompt and selection. The model identifier in saved boards starts with `anthropic/`. No key is saved in the board.

## Lecture visual coverage in 1.5

Open **Review → Open visual studio → Visual coverage**. This checks every slide in the current lecture. Opening the panel uses local rules only. Locked slides, existing figures, equations and scientific visuals are preserved.

1. Select a slide to compare the proposed visual with its cited passages and inputs. The coverage bar counts slides with existing or selected visuals. It measures coverage, not factual accuracy. Check the warning for repeated suggestions.
2. Optionally choose **Generate diagrams with Ollama**. The app runs one request at a time for unselected diagram candidates on local-model slides. Each request includes the slide title and cited passages. Plots keep their extracted data. Stop preserves completed proposals for review. If a local rule already proposed a diagram, switch between the original and AI versions before selecting one. Switching clears that slide's selection.
3. Choose **Include this visual** for each proposal you want. **Apply selected** updates the studio in one undoable step. Click any new visual for detailed editing. **Save and review** rebuilds the previews before publication. Canceling the coverage panel discards its proposals.

### What can be extracted

The planner uses English patterns in the slide's own citations. It recognizes labeled sample lists with an explicit moving-average window size, full quadratic expressions such as `f(x) = 2x^2 - 3x + 1`, and unit sine waves with explicit frequencies in Hz sampled at 256 Hz for one second. The slide title and body guide the choice between time and frequency views. It also recognizes arrow sequences, short component lists and equal-weight moving-average processes.

These rules cover a limited set of textbook formats. Check assumptions and units, especially when a passage contains multiple examples. Use **Visual → Scientific visuals** for manual corrections or other data. Batch generation is local to Ollama. The single-slide tool still supports individually confirmed Claude and OpenAI requests.

## Scientific visuals in 1.4

In **Review → Open visual studio → Visual**, choose **Scientific visuals**. Select a template and compare the live slide with its cited passages. **Apply to slide** replaces the current visual. Click that diagram or plot on the canvas to edit it again. Undo works within the studio session. **Save and review** rebuilds the previews and adds a reminder to verify scientific content.

- **Process flow, concept map and block diagram** use native PowerPoint shapes, arrows and text. Write up to four labels, one per line. A map uses the first label as the root. On an unlocked AI slide, **Suggest from sources** asks the original model for three labels and an annotation. The request includes the slide title and cited passages. Both cloud providers require confirmation. Inspect the proposed diagram and adjust its labels before applying.
- **Moving average** accepts 2–128 comma-separated samples and a window size. A mean is plotted at the final sample of each full window. No padding is added.
- **Signal in time and frequency spectrum** simulate one second at 256 Hz. Enter up to four distinct whole frequencies from 1 to 60 Hz. Each sine has unit amplitude and zero phase. The spectrum shows the one-sided FFT magnitude scaled by 2/N over 0–64 Hz.
- **Quadratic function** plots ax² + bx + c on [−4, 4] from three coefficients.

Plots are calculated locally and exported as PNGs. Parameters remain editable in the storyboard. Changing inputs leaves the annotation under your control, so check it after changing values. **Save visual** and **Open visual** reuse a JSON template across lectures. The file includes labels, numbers and the annotation. It excludes source passages and notes. Check new citations when reusing it.

Try the [two-tone storyboard](examples/tones.json) and its [sample source](examples/tones.md). From the repository root, run the following with a new output folder.

```bash
.venv/bin/book2slides examples/tones.json tones-output
```

## Visual studio in 1.3

In **Review**, select a slide and choose **Open visual studio**. Changes stay in a private working copy of that lecture until **Save and review** (Ctrl+S). Cancel discards the session after confirmation. Use Ctrl+Z and Ctrl+Shift+Z for undo and redo within the session.

- Drag thumbnails to reorder. Add starts with the current citations. Copy retains the slide contents, so give the copy distinct narration. Unlock a slide before deleting it. Keep at least two slides and use **Sources** to reassign any lost coverage.
- Click a title or text block to edit it in the inspector. Use up to 38 characters for the title and two lines of 52 characters each for slide text. Edit speaker notes under the canvas. Timing uses the approved words per minute.
- In **Visual**, choose a textbook figure, crop it and drag it inside its layout frame. Resize with the lower right handle. Position percentages refer to the free space, so reduce Size first if the figure fills its frame.
- Select a source equation or write one MathText expression without dollar signs. **Restore source** resets a sourced equation. Check instructor edits manually in Lecture quality. Complex equations are exported as images with expressions retained in the storyboard.
- For unlocked AI slides, select text in an editor, choose a rewrite action and inspect or edit the proposal before applying. The original model receives the selection and cited passages. Each cloud provider requires a separate preview and confirmation for each request. Offline sample slides support manual editing.
- Press F5 to rehearse from the selected slide. Use arrows to navigate, N to hide or show notes and the next slide, F to toggle full screen and Esc to exit. Presenter view uses one window. Hide the notes panel before sharing your screen.

Saving checks citations, narration and layout, then rebuilds the lecture previews. Review the result and publish again to get the updated PowerPoint.

## Lecture authoring and quality review in 1.2

In **Generate**, choose Ollama, Claude or OpenAI to enable academic level, teaching style, worked examples and questions. Levels include introductory, undergraduate and graduate, or keep the audience from the approved outline. Styles include professor, tutor, seminar and standard narration. Duration is a target based on words per minute. Offline sample scripts stay fixed. Settings persist with the course and are frozen once drafting starts.

Open **Review → Lecture quality** to inspect the current lecture. Choose a slide to see its narration, cited passages and suggested checks. Use **Go to slide** to inspect the rendered result or **Edit slide** to make a correction. For an unlocked AI slide, **Improve with AI** proposes a revision with the original provider. Compare the wording and findings, then keep the original or apply the revision. The application preserves the cited source set and visual. Findings limited to narration leave the heading and slide text intact. Applying changes triggers a new review. Earlier exports remain available.

The local quality report compares planned and estimated speaking time. It checks for short or repeated narration, reading the slide verbatim, lengthy sentences, unusual vocabulary, uncited numbers, simple arithmetic errors and requested teaching elements. Some checks are English-specific. Similarity and vocabulary checks can flag correct paraphrases and miss incorrect statements that reuse the same words. Questions and examples are requested from the model and checked heuristically. The tool does not verify general mathematical derivations or guarantee factual accuracy. Inspect flagged passages and calculations before publishing.

Each new lecture review and export includes a machine-readable `quality.json`, a summary in `qa.md` and an expandable section in `review.html`. The course overview lists finding counts. Quality suggestions are advisory. Existing mandatory checks for invalid citations, numeric literals, notes and layouts remain active.

### Command line

```bash
book2slides course examples/chapter.md local-approved.json teaching-course \
  --ollama qwen2.5:3b --level undergraduate --style professor \
  --worked-example --questions --minutes 0.75
```

Use the same options for approval or resuming a course. Single-lesson `draft` also accepts these options. For a guided revision, supply the original AI provider and use a separate output file.

```bash
book2slides regenerate examples/chapter.md local-approved.json \
  teaching-course/drafts/lecture-001.json proposed.json \
  --slide s1 --ollama qwen2.5:3b --improve
```

## Local generation with Ollama in 1.1

Install Ollama separately and start its local service. If it is already running, open **Local models** in Book2Slides. Otherwise run `ollama serve` in another terminal. Book2Slides uses the fixed loopback address `127.0.0.1:11434`. The built-in Ollama client uses the Python standard library.

1. Choose **Local models → Refresh connection**. Check installed tags, model file sizes, quantization and available Linux RAM. File size alone cannot predict runtime memory use.
2. Enter a local model tag such as `qwen2.5:3b` and click **Download or update**. This operation contacts the model registry through Ollama and can download several GB. The progress bar tracks individual layers. **Stop** closes the client request. Refresh to see the service's current state. **Remove** asks for confirmation before deleting a local tag.
3. Select an installed instruction model, click **Test generation**, then **Use selected model**. The test asks an arithmetic question without sending book text. The desktop remembers the selected local tag.
4. Import your source. Under **Outline method**, choose Ollama for a generated plan or use the existing heading-based outline. Inspect objectives, source coverage and pacing before approving. Short local selections of up to six blocks are grouped into a single lesson.
5. On **Generate**, choose **Ollama · Local AI**, check the tag and duration, then generate. Review the actual slides, citations and narration before exporting. A slide can be regenerated with the same provider and model. Completed course drafts can be reviewed and exported with Ollama stopped.

Local inference checks installed models and rejects recognized remote tags and remote model metadata. There is no automatic cloud fallback. Use a trusted local Ollama installation with cloud features disabled for private manuscripts. The OpenAI provider remains a separate choice with a request preview and explicit consent. Editing the settings of an existing course requires a new output folder.

### Command line

```bash
book2slides models list
book2slides models pull qwen2.5:3b
book2slides models test qwen2.5:3b
book2slides plan examples/chapter.md local-plan.json --audience Students --ollama qwen2.5:3b
# Inspect and edit local-plan.json before approval.
book2slides approve examples/chapter.md local-plan.json local-approved.json
book2slides course examples/chapter.md local-approved.json local-course --ollama qwen2.5:3b
```

After review, repeat the course command with `--approve` and the printed revision. The individual `draft` and `regenerate` commands also accept `--ollama TAG`. For intentional model removal, use `book2slides models remove TAG --yes`.

Local drafting assigns consecutive passages to two through eight slides per lesson and keeps the original citation IDs. Standalone visuals also receive a neighboring passage for context. The target duration guides slide count and narration length. For longer lectures, split the outline into smaller lessons. Check automatic visual choices in Review. Local generation requests an 8,192-token context and limits each serialized input to 18,000 UTF-8 bytes. Choose fewer pages or split long lessons if necessary. Generation on CPU can take several minutes. Small models can produce weak lessons or violate the slide constraints even after passing the connectivity test. Invalid drafts are rejected. Always check the generated text against the textbook.

## Import a PDF textbook in 1.0

Install the desktop extra below, then click **PDF sample** to try the three-page signal processing booklet with prepared scripts. For your own textbook, open an unlocked PDF with selectable text. Choose the first and last physical PDF pages and use the page dropdown to preview the source. Printed page labels may differ. Inspect the lecture order, extracted text and OCR warnings before approving the outline.

In **Review**, use **Compare PDF** to see the cited page alongside the rendered slide and narration. For slides citing several pages, switch between them with the page dropdown. Use **Figures** to choose or crop a detected visual. The exported slides include page references. The lecture folder retains the selected PNG crops and records their PDF coordinates in `figures.json`. Keep the source PDF in place. Changes anywhere in the PDF invalidate the approved source.

For CLI use, install `python -m pip install '.[pdf]'`. The optional `--pages` flag accepts one-based ranges and individual pages, including nonconsecutive ranges. Omit it to inspect the entire book.

```bash
book2slides inspect textbook.pdf --pages 3-7,10
book2slides plan textbook.pdf outline.json --pages 3-7,10 --audience "Engineering students"
# Review and edit the outline before approval.
book2slides approve textbook.pdf outline.json approved.json
book2slides course textbook.pdf approved.json course --model "$MODEL"
```

The last command previews the cloud request for a configured model. Review the text and captions before authorizing it. The original PDF and page images stay local. The bundled offline scripts cover only the sample chapters.

### PDF reader boundaries

The reader uses bookmarks and prominent headings to group pages, with page-level fallbacks. It can recognize embedded images, some captioned vector drawings, ruled tables and short or centered equations with common math operators. These visuals are page crops. Complex math, borderless tables, two-column text and several sections on one page may require manual review. The reader does not perform OCR. Apply OCR separately to scanned books. The desktop inspects the whole file before selection, so for a large textbook try a limited CLI page range first.

## Textbook figures in 0.9

Open **LaTeX sample**, generate the lectures, then select the second slide in **Review → Figures**. Pick an image from this lesson, trim margins, adjust its size and compare automatic, side-by-side, wide and full-screen placement. Apply the change and inspect the refreshed slide before approval. Full screen hides the heading, body and theme header to maximize space for the figure. The script and storyboard text remain intact. Use **Remove figure** to return to a text slide. Slides containing equations keep their equation.

For new drafts, Book2Slides looks for unused local PNG and JPEG figures in the approved lesson. It ranks explicit figure references, cited source blocks and shared words from captions or alternative text. A text-only match needs at least three shared terms. Only a unique best match in both directions is applied. The draft gains the figure citation and a review flag. Check every suggestion, especially where captions mention details outside a crop. Existing drafts retain their selections.

Published lecture folders include the original selected images. The file `figures.json` records captions, source lines, checksums and placement settings. Long captions may be shortened on the slide. The full text is retained in the picture description and manifest. Image files stay local during drafting. For Markdown and LaTeX sources, convert linked vector artwork or diagrams drawn with TeX commands to PNG or JPEG first.

For CLI editing, add an optional `figure_view` object to a draft slide with a cited figure or a legacy JSON figure row. Crop percentages run left, top, right, bottom. Keep at least 5% of each dimension. Scale ranges from 25 to 100 percent of the fitted size. Placement accepts `auto`, `side`, `wide` or `full`.

```json
{"placement":"full","crop":[0,4,0,4],"scale":100}
```

## Academic themes in 0.8

Open **Slide design** in Generate or Review to compare sample layouts. Atlas uses teal accents, Signal uses blue, and Folio and Grove pair serif headings with warm ivory or green. The default Atlas mixed mode uses dark title and recap slides with light content slides. Choose light or dark for a consistent background. Check the actual rendered slides in Review before approving.

Add a course or institution name of up to 40 characters and an optional local PNG or JPEG logo (up to 8 MiB and 16 megapixels). Branding stays local during drafting. Changing design reuses existing course drafts and creates a new review revision. Previous course exports remain available.

```bash
book2slides examples/design.json out/signal --theme signal --mode dark --brand "Digital Signal Processing"
```

The storyboard exporter, course command and single-lesson review and publish commands accept the same options. Use `--theme atlas|folio|signal|grove`, `--mode mixed|light|dark`, `--brand` and `--logo path/to/logo.png`. Repeat the same settings when publishing so the approval matches the reviewed slides. The export records the settings in `design.json` and includes a normalized `brand.png` when supplied.

## Import a LaTeX textbook or chapter folder

Use **LaTeX sample** to try the bundled [Digital Signal Processing textbook](examples/textbook/book.tex). The book includes three chapter files, a local figure, cross-references and equations. Keep local outline generation selected to use the prepared sample scripts. Check any chapters, edit the lesson objectives and proceed through Review and Export. Each checked chapter in this sample produces a separate deck. For your own source, lesson boundaries follow the headings or the approved AI outline.

- **Browse files** opens a standalone chapter or a main .tex file. Choose the main file for books with includes. The importer follows braced input and include commands within the main file's folder. It checks the book root first, then the including file's directory. The .tex extension is optional.
- **Chapter folder** reads the visible top-level .tex, .md and .markdown files in filename order. Use a dedicated folder with standalone chapters, for example 01-intro.tex and 02-method.md. Avoid combining a master and its included chapters in the same collection. Markdown files require Pandoc.
- **Chapters** selects any combination in source order. With a single chapter, use the section selector. Selecting a chapter includes subordinate headings. If you exclude a referenced chapter, the preview flags that reference. Inspect the sources and warnings before drafting.
- Keep the original project tree available. File paths and line ranges appear in Plan, Sources and the exported review. Changing selected chapter content or a figure invalidates the previous approval. Keep course output outside a standalone chapter folder.

### Command line

Run these commands from the checkout. The sample requires no API key or TeX distribution.

~~~bash
book2slides inspect examples/textbook/book.tex
book2slides plan examples/textbook/book.tex out/tex-plan.json --audience "Engineering students"
# Check the objectives and chapter order before approval.
book2slides approve examples/textbook/book.tex out/tex-plan.json out/tex-approved.json
book2slides course examples/textbook/book.tex out/tex-course --fixture --minutes 0.65
~~~

After reviewing the HTML index, repeat the course command with --approve and the printed digest. To import a subset, pass --section with comma-separated heading IDs from inspect to the plan command. Use the same master file for approval and generation. For standalone files, pass a directory in place of the master file.

### Reader boundaries

This reader scans UTF-8 LaTeX source locally without compiling the document or executing commands. It handles common structural headings, paragraphs, simple lists and verbatim blocks, figure captions, labels, references, inline math and display math. Common equation environments include equation, displaymath, align, gather and multline. MathText renders supported single expressions only. Split multiline expressions for rendering. Figure paths may use a simple graphicspath declaration. Supply PNG or JPEG for PowerPoint.

Only literal braced local includes are supported. The reader restricts included text to 16 levels, 256 file visits and 16 MiB per main file. It rejects cycles and missing or escaping include paths. No package loading, macro expansion, conditional evaluation, bibliography resolution, includeonly filtering or TeX typesetting occurs. Preamble inputs are ignored. Complex macros, nested environments, unusual comments and literal command examples may require cleanup. Check all source warnings and compare imported content with the original before cloud use. The cloud preview may contain raw TeX.

Version 0.7 passed 41 tests, including GUI chapter selection, source changes, file boundaries, mixed folders and duplicate labels. The installed offscreen desktop app exported three sample decks. The SlideStudio importer preserved all six scripts in editable and rendered modes. This demonstration used prepared scripts. Live AI, a full external textbook and narrated video production remain unverified.

## Desktop app

Book2Slides 1.5 includes a native PySide6 window for **Import → Plan → Generate → Review → Export**. The CLI remains available without Qt.

### Quick install on Pop!_OS or Ubuntu 22.04

With Git installed, run these commands as your regular user.

```bash
git clone https://github.com/berdakh/book2slides.git ~/book2slides
cd ~/book2slides
./install.sh
```

The script asks for sudo only for missing Linux packages. It creates or reuses the repository's Python environment, installs the desktop app, tests the sample reader and opens the app in a graphical session. If the system Pandoc cannot parse the bundled sample, the installer adds a private Pandoc inside the environment. The offline sample works without Ollama or an API key.

To reopen the installed app, run `~/book2slides/.venv/bin/book2slides-desktop`. For updates, close the app first and run the following.

```bash
cd ~/book2slides
git pull --ff-only
./install.sh
```

Use `./install.sh --no-launch` to install and check without opening the app. Use `--skip-apt` if you already have the Linux packages. For a new virtual environment the default interpreter is `/usr/bin/python3`. Set `BOOK2SLIDES_PYTHON` to select another Python 3.10+ executable.

### Manual installation on Linux

From the repository root, use a Python 3.10+ virtual environment. The GUI was tested with Python 3.12.16 and PySide6 6.12.1. Install Pandoc with CommonMark source positions and sandbox support (tested with 3.1.11.1), DejaVu Sans, LibreOffice Impress and Poppler utilities. On Pop!_OS 22.04, check the Pandoc version since older repository builds may lack the required reader extensions. The desktop app requires a graphical session.

```bash
git pull --ff-only
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install '.[desktop]'
.venv/bin/book2slides-desktop
```

If you already have a working virtual environment, use that Python and skip creating another environment. Start the installed app again with `.venv/bin/book2slides-desktop`. After pulling changes, repeat the pip install command before relaunching.

### Try it without an API key

Use Step 1 to import `examples/course.md` or a PDF of your choice. Build and review
the outline locally (Steps 2–3), then open Step 4 to preview generation scope and
costs. No cloud request is sent without approval. For local sample drafting and
export, use the existing CLI sample workflow or the Research IDE; saved textbook
projects can be reopened and resumed directly.


### Use your own material

Choose a PDF, Markdown, LaTeX or text textbook from Step 1. Set the source
scope, build and approve the outline in Steps 2–3, then open Step 4 to choose
Claude or OpenAI and review estimated requests. Use the Research IDE for
local PDF processing and the Markdown Studio for local Markdown exports.
No key is stored in the project. LibreOffice and Poppler provide local previews.


### Desktop verification

Run `QT_QPA_PLATFORM=offscreen python -m unittest -v test_desktop_entry test_legacy_project test_professional test_intermediate_export` in the desktop environment. These tests cover the single GUI, project reopening, old-format preservation, PDF controls, checkpoint recovery and intermediate export. Historical compatibility tests use a non-installed test fixture. Tests used the offscreen Qt platform on Debian Linux. A physical Pop!_OS desktop, application associations and live model responses still need verification.

## Build a course from a chapter

The course command takes an approved source outline and processes every lesson in the approved order. It creates an offline review page, then writes a separate editable PowerPoint with native speaker notes for each lecture after your approval. Try this two-lecture example after [installation](#run-locally).

| Lesson | SlideStudio deck | Spoken script | Estimate at 135 wpm |
|---|---|---|---|
| Calculate the first average | [Lecture 001](examples/course-demo/lecture-001.pptx) | [Notes](examples/course-demo/lecture-001.md) | 33 s |
| Slide the window forward | [Lecture 002](examples/course-demo/lecture-002.pptx) | [Notes](examples/course-demo/lecture-002.md) | 36 s |

### Offline course walkthrough

The [chapter](examples/course.md) and its two lessons are hand-authored fixtures. The fixture matches the supplied block groups. You can reorder the two lessons before approving the outline. Use a model for other chapters or custom groupings.

```bash
book2slides plan examples/course.md out/course-plan.json --audience "Engineering students"
# Check lesson boundaries, titles and objectives in out/course-plan.json.
book2slides approve examples/course.md out/course-plan.json out/course-approved.json
book2slides course examples/course.md out/course-approved.json out/course --fixture --minutes 0.65
```

Open out/course/index.html locally. Read the scripts, inspect the slide previews and check the cited source passages. To edit, change the slide text or notes in drafts/lecture-001.json or drafts/lecture-002.json and repeat the course command. A changed lecture gets a new review folder. Leave the settings and generated review files intact.

When satisfied, substitute the approval digest printed after the latest review.

```bash
book2slides course examples/course.md out/course-approved.json out/course --fixture --minutes 0.65 --approve DIGEST
```

The command verifies the first deck's slide-to-notes relationships before exporting the next lecture. The final index links to each deck and script. Import the numbered PPTX files from the printed slidestudio folder in ascending order. First check one lecture in Lecture Director with rewriting disabled. Confirm timing and pronunciation in a pilot video before starting a narration batch. No videos are created or published by Book2Slides.

### Use your own chapter

Follow [Plan a chapter](#plan-a-chapter) and approve the outline. Use the same chapter and approved file in this command. Replace MODEL_NAME with your chosen model.

```bash
book2slides course chapter.md out/approved.json out/my-course --model MODEL_NAME --minutes 10
```

This first run shows each lesson's selected source text, caption metadata, objectives, glossary, model and request size. The preview can contain sensitive text. Review it privately. Set OPENAI_API_KEY in the environment and repeat with `--consent DIGEST` to authorize the listed set. Each pending lesson uses a separate request. Retries can incur additional charges. The model receives no figure files. The glossary is optional via `--glossary terms.json`. Omit `--minutes` to use the individual source estimates.

After reviewing index.html, run the same command with `--approve DIGEST` using the new course approval digest. Completed drafts need no cloud credentials or consent for local review and export. Cloud consent and local approval serve different purposes.

### Resume and revisions

- Resume after Ctrl+C, a timeout or an interrupted export by repeating the same command with the same settings and destination. Keep the original consent digest for any pending model requests. A request interrupted before its draft was saved may need to run again.
- progress.json records the phase and completed count. course.json lists lecture order, objectives, paths and duration estimates. The index and manifest reflect the most recent completed review or publication. An interrupted job can leave the previous index visible.
- A saved draft is reused. Review and export folders have revision IDs. Edits change the approval digest. Previous published manifests and SlideStudio folders remain available. A new chapter, outline revision, provider or target duration needs a fresh course folder.
- Completed lecture files have checksums. A changed deck stops the run and remains untouched. Keep manual PowerPoint edits in a separate copy. Use a new output directory if you need to rebuild around a modified export.
- Keep the entire output private. It includes selected manuscript excerpts, local figures and scripts. Use a local Linux filesystem with directory locks and atomic renames.

## Slide design and equations

[Download the six-slide PowerPoint](examples/showcase/lecture.pptx) · [Inspect the source](examples/design.json) · [Read the speaker notes](examples/showcase/speaker-notes.md)

![Six slides about moving averages rendered by LibreOffice](examples/showcase/overview.jpg)

After installing the project, run this offline example.

```bash
book2slides examples/design.json out/showcase
```

The 16:9 theme uses editable headings, body text, geometric shapes and progress bars. The exporter chooses title, concept and recap by position. An original figure or equation takes precedence. Set the optional `layout` in a draft slide or legacy row to select a compatible layout. Use `worked-example` for a calculation or walkthrough. Set it before review and keep slide IDs and citations intact.

| Layout | Intended use |
|---|---|
| title | Opening question and brief context |
| concept | A principle and its explanation |
| figure | Local image at its original aspect ratio |
| equation | Centered expression with a short explanation |
| worked-example | Calculation, diagram or text walkthrough |
| recap | Closing question or takeaway |

For a legacy JSON row, put the math expression in `equation` without dollar delimiters. Escape each backslash for JSON. For example, `"equation": "\\frac{1}{N} \\sum_{k=0}^{N-1} x_{t-k}"`. In the approved workflow, visuals reference original source blocks. The reader retains the math source in sources.json. To change a source equation, edit the chapter and reapprove the changed plan.

Short basic arithmetic remains editable text. Other single expressions use Matplotlib MathText and are embedded as transparent PNGs. No external TeX shell is invoked. Supported examples include fractions, sums, Greek symbols, roots, superscripts and subscripts. Custom macros, full LaTeX documents, multiline environments and oversized expressions require revision. Check notation against the original after rendering.

Install LibreOffice Impress and Poppler utilities for slide images. On Ubuntu the packages are `libreoffice-impress`, `poppler-utils` and `fonts-dejavu-core`. The exporter uses a temporary LibreOffice profile, writes preview/001.png and subsequent pages, and records preview status in qa.md. The review page includes rendered images when available and falls back to HTML if conversion is unavailable. Review keeps the temporary PowerPoint private to the staging directory. Publish writes the final deck.

The fitter measures DejaVu Sans, wraps text and checks content boxes for overlap and off-slide placement. Body text stays at 24 points or larger. If a slide cannot fit, split the content and narration manually to preserve their alignment. Inspect diagram labels and mathematical details visually. Text inside supplied images is not measured.

## Plan a chapter

Install the Python project below and put Pandoc on PATH. The Markdown reader uses the Pandoc 3.1.11.1 CommonMark syntax tree with source positions and dollar math. Older system packages may lack these extensions. Check with `pandoc --version`. The original PowerPoint command works without Pandoc.

```bash
book2slides inspect examples/sections.md
book2slides plan examples/sections.md out/plan.json --audience "Engineering students"
# Review the lessons in out/plan.json before approval.
book2slides approve examples/sections.md out/plan.json out/approved.json
```

Use `--section b-434c2ed872e8-1` on inspect or plan for just the first Window section of the example. IDs distinguish repeated headings. Selecting a parent includes child sections. The summary shows direct content per heading. Use `inspect examples/sections.md --json` for exact blocks, line ranges and diagnostics. Estimates use source word counts at 135 words per minute. Adjust with `--wpm`. Recalculate from narration once scripts exist.

The offline template groups blocks under headings. It provides placeholder objectives and leaves prerequisite lists empty for the author. Review every title, objective, prerequisite and warning. Edit the lessons array to reorder entries, split one by distributing source_ids, or merge entries by combining their IDs. Retain every selected block and leave sources intact. Approval rechecks the chapter and local asset hashes, validates lesson fields and coverage, recomputes estimates and ranges, and writes a separate revision. Existing files are protected. Store plans privately because they contain the selected manuscript.

### Optional AI outline

Use a model supporting JSON object responses through OpenAI Chat Completions. Replace MODEL_NAME with the model available to you.

```bash
book2slides plan examples/sections.md out/ai.json --audience "Engineering students" --model MODEL_NAME
```

This previews the selected source text, captions, audience, model, request size and consent digest locally. Review the terminal output privately. Raw Markdown includes embedded paths and any inline data. No image files are attached. To send, set OPENAI_API_KEY in the environment and repeat the command with `--consent DIGEST` using the displayed digest. Any change to the request requires a fresh preview. Cancel with Ctrl+C. Transient errors retry twice. A retry can incur another charge. There is no fallback. Use approve locally without another model request.

Validation checks structure, references to selected blocks, coverage and unsupported numeric literals. It cannot prove scientific accuracy. Review claims and mathematical meaning against the cited lines.

### Markdown boundaries

Keep local figures under the chapter directory. Remote images and paths escaping that directory are flagged. Use inline image syntax with optional quoted caption, dollar-delimited math, labels such as `{#fig:window}` or `\label{eq:mean}`, and references such as `@fig:window` or `\eqref{eq:mean}`. The reader preserves code and lists. Tables and raw markup require review. Inputs with unmapped lines, including some metadata and reference definitions, stop with a location.

## Draft one approved lesson

After installation and outline approval, run the following with your chapter and approved plan. Replace MODEL_NAME with a model supporting JSON object responses on OpenAI Chat Completions.

```bash
book2slides draft examples/sections.md out/approved.json out/slides.json --lesson 1 --minutes 1 --model MODEL_NAME
```

The first run only previews the request. Check the selected lesson, audience, objectives, glossary and passages. Set OPENAI_API_KEY in your environment and repeat the command with the printed `--consent DIGEST` to send it. Only the selected lesson's passages and relevant metadata are sent. Raw Markdown can contain paths, embedded data and references. Figure files stay local. Model calls may incur charges. A failed or malformed response does not automatically trigger another provider. Review factual accuracy, including spoken numbers, yourself.

Lesson numbers start at one. The default target uses the estimated source duration. Choose a realistic target for the available material. Pass `--glossary terms.json` for a JSON map such as `{"BPE":"byte pair encoding"}`. Glossary entries guide terminology. Preview pronunciation in Kokoro before applying substitutions. Book2Slides does not synthesize speech.

### Review and publish

```bash
book2slides review examples/sections.md out/approved.json out/slides.json out/review
# Open out/review/review.html locally and inspect all scripts and citations.
book2slides publish examples/sections.md out/approved.json out/slides.json out/lecture --approve DIGEST
```

Replace DIGEST with the exact value printed by review after checking that version. Publication here writes local files only. The output folder contains lecture.pptx, speaker-notes.md, storyboard.json, sources.json, review.html, qa.md and referenced images. Each script is written into the slide's native notes and checked independently against the original text. Reuse the approved deck without another model request.

Review flags, source links, duration estimates and glossary text stay outside the spoken script. A deviation above 20 percent triggers a length warning. Simple short equations remain editable text. MathText equations are rasterized with source retained. Figures must be local PNG or JPEG files. Inspect long lines and formulas in your presentation application.

### Edit, lock or regenerate

Edit title, body or notes in the draft JSON. Preserve IDs and source links. Set a slide's locked field to true to protect it from regeneration. To replace only the second slide, use the same model and a fresh destination.

```bash
book2slides regenerate examples/sections.md out/approved.json out/slides.json out/revised.json --slide s2 --model MODEL_NAME
```

Preview and consent again. The replacement request includes the target slide, its position and the selected lesson's source context. Other scripts are excluded. Review out/revised.json in a new folder before publishing. Changes invalidate the old approval digest. Keep the original draft and approved outline for revisions.

### Offline walkthrough

The hand-authored fixture is specific to examples/chapter.md. It exercises the complete local workflow without calling a model. It does not adapt to custom objectives or generate new content. See the [exported example](examples/pilot/lecture.pptx) and [script](examples/pilot/speaker-notes.md).

```bash
book2slides plan examples/chapter.md out/demo/plan.json --audience "Engineering students"
book2slides approve examples/chapter.md out/demo/plan.json out/demo/approved.json
book2slides draft examples/chapter.md out/demo/approved.json out/demo/slides.json --fixture --minutes 0.75
book2slides review examples/chapter.md out/demo/approved.json out/demo/slides.json out/demo/review
# After reviewing the HTML, substitute the printed digest below.
book2slides publish examples/chapter.md out/demo/approved.json out/demo/slides.json out/demo/deck --approve DIGEST
```

## Run locally

Use Python 3.12 with venv and DejaVu Sans. The lock covers the tested Python 3.12 runtime. For Python 3.10 use pip install -e . without the lock until a compatible lock is tested.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock -e .
book2slides examples/storyboard.json out/v1
python -m unittest -v
```

### Legacy storyboard exporter

Edit one notes field in examples/storyboard.json, leaving the other entries intact. Keep the figure next to the input. Run the same command with out/v2 and compare speaker-notes.md against v1. Existing folders are protected. This rebuilds the whole deck from JSON. Manual PowerPoint edits do not round-trip. For AI regeneration and slide locks use the approved lesson workflow above.

Each slide needs a title, body and spoken notes. Optionally supply a local figure or a short plain-text equation. The sample equation is editable text. Keep copy short and inspect the layout manually. Read qa.md for layout details.

## Manual SlideStudio handoff

1. Open Home → Lecture Director. Add examples/lecture.pptx as the only deck and select a fresh output folder.
2. Choose editable import. Preserve existing notes and disable rewriting. Compare all three scripts in order with examples/speaker-notes.md before synthesis. The companion file is only for review.
3. Check the first slide's paragraph break, the shaded region on slide two and the arithmetic on slide three. Preview Kokoro, then review the exported MP4 and SRT for pronunciation, timing and complete opening and closing audio.

## Verification

Version 0.5 passed 29 tests (six course, five layout, seven drafting, six planning and five handoff tests) with Python 3.12.16 and SlideStudio 1.7.0 at 8723b4f. Ran the installed CLI in a virtual environment using preinstalled packages. The original three scripts matched the editable importer manifest exactly. The writer normalizes line endings to LF and strips outer whitespace. The independent XML check follows presentation order, forward and reverse notes relationships and only the body placeholder. SlideStudio tools.deck also strips outer whitespace.

To include the optional SlideStudio tests, make SlideStudio's dependencies available and run from this checkout with the appropriate source path.

```bash
TEST_SLIDESTUDIO=1 PYTHONPATH=../slidestudio/src python -m unittest -v
```

The six-slide showcase passed both editable and rendered imports using the SlideStudio tools.deck worker with pypdfium2 5.13.0. Every script matched in order. All six rendered pages retained their heading and body text. Reviewed all six LibreOfficeDev 26.8 preview images. Full Lecture Director GUI testing requires PySide6 and remains pending.

Untested • clean Ubuntu and Pop!_OS 22.04 installation, real textbook pilot, Kokoro, video and caption export, Microsoft PowerPoint rendering, and OS-level network isolation.

The 0.4 CLI smoke test used Python 3.12.16 with preinstalled dependencies on Debian 13 and Pandoc 3.1.11.1. Verified chapter and section planning, approval, offline drafting, review, publication and legacy PPTX export. SlideStudio imported all three new scripts in order. The selected-lesson test verified that lesson two excluded lesson one from the request preview. Cloud tests used a mock transport for consent scope, failure handling and retries. Live model output and billing were not tested.


### Course verification

The two-lecture offline walkthrough produced six slides. The SlideStudio 1.7.0 import worker preserved the six approved scripts in order in both editable and rendered modes. The automated course tests cover simulated cloud interruption, interrupted export, order and asset isolation, changed drafts, manual edits and source changes. Cloud responses are simulated. Real model quality, the Lecture Director GUI and a complete narrated course still need a real chapter pilot.


## Book2Slides 4.0 — Markdown lecture authoring

The unified desktop now offers a Markdown Studio beside the existing visual slide
editor, Research IDE and AI production workspace. Import an existing selected
lecture or a completed research plan as a separate Markdown draft, edit LaTeX
math and speaker notes, and render with Pandoc or Quarto to PowerPoint, Beamer PDF
or Reveal.js. No model call is needed for rendering.

See [Markdown Studio](docs/markdown-studio.md) for the optional Linux installation,
supported syntax, CLI, render revisions and equation compatibility.

### Windows x64 (preview)

Use the separately prepared Windows setup ZIP with `Install-Book2Slides.cmd`.
Its wheel and checksum must be alongside the PowerShell scripts.
See [Windows installation](windows/README-Windows.txt) for the prerequisites,
optional video/Ollama switches, and validation and recovery instructions.
Native Windows validation is required; the Linux installer is unchanged.
