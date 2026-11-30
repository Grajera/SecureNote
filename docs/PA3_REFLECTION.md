# PA3_REFLECTION (§7) — **DRAFT for the lead's personal review**

This is a first draft written from the artifacts, not a polished personal
statement: the four questions are the assignment's, the answers are meant to be
yours. Under one page. Please rewrite in your own voice; the parts worth keeping
are the specific numbers and the two admissions.

## 1. Where the boundary between deterministic code and model judgment moved from PA2 to PA3

In PA2 the model was never allowed to decide anything about the pipeline. Whisper
transcribed, `analysis.py` extracted notes by rule, TF-IDF retrieved, FLAN-T5
answered a fixed prompt, and every stage handed the next one a shaped artifact.
The model's only job was to produce text inside a slot someone else chose. In
PA3 the model chooses: which route a question takes, which tool to call with
which arguments, whether the evidence is sufficient, and when it is not, what to
ask for. What stayed deterministic is the part that has consequences: the ACL
that decides which agent may hold which tool, the tiers evidence moves through,
the budgets and deadlines, and — deliberately, at the end — publication, where
the orchestrator re-derives the answer's status, confidence and citations from
the claim grounding rather than printing the Verifier's string.

The two boundaries that turned out to matter most were not the ones I expected.
The first is *sufficiency*: giving the Verifier the right to refuse is what makes
the second round mean anything, and the contract had to force it to say what it
needed (`request` required when `sufficient=false`) or the refusal was useless.
The second is *answer shape*: for a long time my controls reported a conflict
correctly in metadata while the published sentence was still one side of it
(F-2, the "Monday" failure). PA3's boundary is now drawn where the reader looks,
not where the log looks.

## 2. The component most likely to fail without any signal

The evidence store's provenance path — specifically, that nothing in the system
can tell a genuine recording from a planted one. P-2 demonstrates it: one added
synthetic recording asserting a fact no other source mentions (absence proved by
a pre-run check), and the system can publish it as `answered`/`HIGH` with a real
citation to a real span and **no exception anywhere in the run**. Nothing failed
because nothing was asked to check the thing that was wrong: the grounding policy
proves that a claim matches evidence, and the citation checks prove the cited
evidence was in the reviewed set. A fabricated source defeats neither, because it
never had to. Every field a human would need to spot it is present
(source_id, span, `recorded_at`, tier) and nothing forces a human to look.
The runner-up is the same class as F-2: a "successful" run whose published
sentence is wrong, which is why I now distrust a green status field on its own.

## 3. What changing the model actually tested

Honestly: this is the weakest part of my evidence, and I would rather say so than
imply otherwise. I ran one real model end to end (`qwen3.8-flash-next-iq3_s` over
a local llama.cpp/Strata server) plus a scripted provider that proves mechanics
and nothing else, and the only cross-model comparison I have is PA2's FLAN-T5
failing structured-output probes where this server succeeds. The Ollama adapter
exists in code and is **not validated**.

What that limited comparison did show is that the contract, not the model, is
where the risk sits — and that contract strictness is model-sensitive in a way I
discovered the hard way: I added an optional `alternatives` field requiring 2–3
items whenever present, a prudent model answered `"alternatives": []`, the whole
Verdict was rejected twice per scenario, and **seven scenarios abstained with
sufficient evidence on the board**. The model did nothing wrong; my schema made a
decorative field able to void a decision. The lesson I actually took from it is
in the code now: optional decoration is validated leniently, the semantic rule
lives in the publication policy where breaking it reframes the answer instead of
destroying it, and every schema rejection records the offending path
(`field=request` is the first time the F-3 mechanism was visible in a trace
without rerunning by hand). A second real model against the same 41-case
benchmark is the obvious missing experiment, and the grader can run it with any
OpenAI-compatible server — which is why the README path no longer assumes mine.

## 4. What I would build differently

* Probe contract changes against the real model before merging. My worst defect
  of the assignment took minutes to cause and a 30-second probe to detect.
* Test the published sentence, not just the metadata. F-2 passed every check
  until the check moved to the answer string.
* Instrument failures the moment they are enforced. Two runs died as
  `verifier_contract_unmet:schema` with nothing in the artifact naming the field.
* Treat evidence *origin* as a first-class property. Grounding without source
  authority is what makes P-2 trivial, and that is deferred identity work (M2),
  not a solved problem.
* Run the eval gates before believing a feature. The pre-registered retrieval
  gate C2 came in at +4.3 % against a +10 % requirement, so "cross-recording
  search is the point" is currently *not* supported by my own numbers, and I have
  left the gate failed rather than re-thresholding it.
* Stop building earlier. The parts that earned their keep are the small bounded
  ones: tiers, ACLs, budgets, the breaker, the grounding policy. The parts that
  cost the most were the ones that added capability without adding a way to
  notice it was broken.
