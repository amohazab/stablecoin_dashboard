---
name: round
description: Run one Step 11 build round end to end - execute the round, write its read-back, have the design-reviewer rule on it, apply the rulings, and append/suite/commit/push when the reviewer confirms, or stop at a GATE for Amin. Use for `/round <round id>` in the stable_dashboard repo.
---

# /round — the Step 11 build loop

`/round <id>` runs one round (one topic, one commit). The round's content comes from the Step 11 kickoff (PROGRESS.md P-11.01 and the standing rulings R1–R5) and from the previous round's rulings. All existing rules hold: stop on mismatch, read-back before append, a measuring script on every entry, the suite last, CDP outputs byte-identical unless an entry says otherwise, terminate only processes you started (by PID), no hand-editing of outputs, nothing in `docs/context/` without a ruling that allows it.

## State on disk (so a stop or a usage limit loses nothing)
`out/reports/step11-state.json`: `{round, phase, status, readback, draft, draft_sha256, next_gate, last_commit}`. Update it after every step below. At a usage limit or a context limit: write the state, say where you stopped, end the turn; a later `/round` resumes from the state and the files.

## Steps
1. **Orient.** Read `CLAUDE.md`, the last entries of `PROGRESS.md`, and the state file. Record tokens per round from the local session logs in every read-back (`uv run python tools/session_tokens.py --since <round start ISO>`, Amin's ruling of 2026-11-28); no `/usage` paste is needed, and never invent a plan percentage (Amin checks `/usage` himself).
2. **Execute** the round as scoped: propose → implement what the precedents decide → test. Defaults the rulings leave open are *named* in code and docs (scope discipline P-3.03). Use the `researcher` agent for any public-source value (R3); its markers are applied only where an amendment already allows the `[AGENT-SUPPLIED …]` form.
3. **Read-back.** Write `out/reports/step11-<round>-readback.md`: what was done, counts from the measuring scripts and from this turn's runs (suite count last), every stop or mismatch as `verified value was X (source, date); live read is Y`, every implementer default taken, files changed, the entry draft path and its `tools/measure_entry.py` output, `/usage` as pasted. A read-back over ~120 lines is the file; the chat carries path + ten lines.
4. **Review.** Invoke the `design-reviewer` agent (Agent tool, `subagent_type: design-reviewer`, model Opus) with the read-back path. Nothing else is sent; it reads the repo itself.
5. **Apply.** Act on its reply exactly:
   - `REVISE` → make the numbered changes, rewrite the read-back, call it again. At most three review calls per round; a third REVISE is a template/design defect, not a patch: stop and report it (no gate number) rather than patch a fourth time.
   - `CONFIRMED <sha256>` → recompute the sha256 of your draft; if it differs, stop (the review does not cover this text). If equal: append the entry to `PROGRESS.md` (CRLF, one blank line before it), prove the append (slice equals the draft, both sha256 reported), run the full suite and ruff **last**, commit with the round's message and the attribution line, push. Reviewer confirmation is the signature for everything that is not one of the four gates (below). From P-11.05 the entry header reads `Confirmed by: Amin (standing /round ruling, P-11.04); reviewed by design-reviewer on <sha256>` (gate 5, A).
   - `GATE <n>` → step 6.
6. **GATE.** Write `out/reports/step11-gate-<n>.md`: the question, the options, the reviewer's recommendation, the files to read, and the state. Notify: `uv run python tools/notify.py "stable_dash gate <n>" "<three lines: gate <n>, round id, path of the gate file>"` (no values, keys or quotes in the body). Set the state to `waiting_gate`. Stop. Amin answers in the chat as `gate <n>: <letter or text>`; record the answer verbatim at the end of the gate file, set state `running`, and resume from step 2 or 5 with that answer as the ruling.
7. **Notify** (same script, title `stable_dash <what>`) only on a gate (including a Level-2 or Level-3 quarantine) and at a step close (Amin, 2026-11-28: "notify me only on a gate").

## GATES — exactly four (Amin, 2026-11-28; replaces B4's list)
(a) a new archetype memo or a new memo section; (b) a threshold change; (c) a Level-2 or Level-3 quarantine (firing, closing, waiving); (d) the first publication of a new token's page (Amin reads it). Nothing else is a gate and you do not stop for it.
Everything else is decided without Amin:
- **Implementer default** (yours, named in the entry): page wording that changes no figure, no table value and no rubric literal; a config row a ruled gate needs, from a chain read.
- **Reviewer decision, overrulable by Amin** (the reviewer's, recorded with its reasoning in the entry under "Reviewer decisions, overrulable by Amin"): any point with no exact precedent, a rubric amendment that extends an existing rule to another archetype or token, a signed-sheet value refresh, a premise the live state contradicts, a failing suite the round did not cause.
- Builder work stays on Sonnet; anything non-mechanical goes to the reviewer, not to Amin.
Also stop, without a gate number, when the reviewer cannot be reached or returns a reply outside its format: report and wait.

## Limits
Main session on Sonnet, the reviewer on Opus (R5). One commit per round. A provider 429 is a retry or failover, never a blocked round; a Groq per-day cap stops the LLM stage with the existing notice. No background probes while a model run is in progress (memory).
