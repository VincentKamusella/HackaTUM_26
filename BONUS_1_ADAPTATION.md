# Level 3, Bonus 1: improvement over time

Delia, the tutor, changes how she explains based on what the student can already do, on the mistakes the system
has seen, and on the student's feedback. No model is trained or fine-tuned. The adaptation is a learner state that
is read new for every answer.

## What the agent learns from

| Signal | Where it comes from | Stored as |
|---|---|---|
| Progress | The student's own estimate per map node: No idea, Partly, Got it. Asked once at the start when the map is empty, changeable at any time. | `concept_states.state`, `self_rating` |
| Proof | A right answer to a node's check question. | evidence source `check question` |
| Mistakes | Gaps found in an uploaded solution, or in the tutor chat after Delia's quick check. | evidence source `exam upload`, `tutor chat` |
| Feedback | Which kind of explanation the student keeps asking for (Simpler, Go deeper, Show an example) and a thumbs-down on the last answer. | `tutor_messages.meta.style`, `meta.feedback` |

## How the learner context is kept

The knowledge map is the learner model. Every student has one state per node. Nothing is cached in the chat:
`learner_profile.load()` reads the map and the last 12 tutor answers again for every question. A rating changed a
second ago already counts for the next answer.

## What triggers a change

1. **Empty map.** All nodes grey: Delia asks once in her speech bubble what the student can already do. The student
   picks per topic or writes it in their own words. The words are mapped onto the map as a proposal, the student
   confirms it. "Reset map" in the ⋯ menu of the map makes Delia ask again.
2. **State of the nodes a question touches.** The tutor gets the block `LEARNER STATE` and these rules:
   - Can do: start from it, do not re-explain it.
   - Partly: one sentence of refresher.
   - Cannot yet: explain it first, from the ground up, small steps, a concrete example, before using it.
   - Not rated: normal level.
3. **Mistakes.** A wrong quick-check answer or a diagnosed upload turns a node into a gap. The next explanation
   that needs this node starts there.
4. **Feedback.** Two requests for "Simpler" (or "Deeper", "Example") within the last 12 answers make that the
   default. A thumbs-down tells the tutor to take a different angle.

The state changes the path and the depth of an explanation. It never changes the facts or the citations.
Own estimates can be wrong: if a question shows that the student lacks something marked "Got it", Delia explains
it anyway and says so.

## The adaptation is visible and checked

The model returns, as a structured field, which map nodes shaped its answer. The backend keeps only nodes the
student really rated and takes the state from the database, not from the model (`learner_profile.confirm()`).
The chat shows the result under the answer as "Adapted to your map". A click opens the node on the map.

## Comparison: one question, two learner states

Course Thermodynamics I, real model, same account, same question:
"Wie berechne ich den thermischen Wirkungsgrad eines Kreisprozesses?"

| | Learner A | Learner B |
|---|---|---|
| Map | "First law for cycles" and its concepts: No idea. "Work in closed systems": Got it. | Everything rated Got it. |
| Level | mixed | advanced |
| First sentence | "Ich baue auf dem ersten Hauptsatz für geschlossene Systeme auf und gehe die Wärmesummen langsam durch." | Starts directly with the formula. |
| Path | 4 steps. Derives W_net = -Q_net from ΔU = 0. Explains the sign of every heat. Ends with the typical mistake (input heat, not net heat, in the denominator). | 3 steps. Uses the cycle energy balance as known. No derivation, no warning. |
| Length | about 1,250 characters | about 800 characters |
| Adapted to | First law for cycles (gap): derived from the first law for closed systems. Thermal efficiency (gap): explained from the ground up. Net heat with signs (gap): explained with an example. First law for closed systems (can do): used as the starting point. | Thermal efficiency (can do): started directly with the definition. First law for cycles (can do): used to get the work. Two more nodes, all "can do". |
| Result | 40 %, cites slides S6, S8, S9 and the old exam | 40 %, cites slide S9 and the old exam |

Both answers reach the same result with the same example from the old exam. Only the path differs.

Without a model (offline mode) the same switch exists in a small form: a question that names one of the student's
gaps is answered in the short, simple form.

## Why this makes the agent more useful

- A beginner is not handed a formula that rests on something they marked as unknown.
- An advanced student is not slowed down by basics.
- The student sees why an answer looks the way it does and can correct the map with one click. The estimate stays
  theirs: Delia supports the thinking, she does not decide for the student what they know.
- Students who skip the start lose nothing: the tutor answers at the normal level and the map still fills through
  check questions and diagnosed uploads.

## Demo (about 2 minutes)

1. Knowledge map, ⋯ menu, "Reset map". Open the AI tutor: Delia asks what you can already do.
2. "Tell Delia": write a sentence, "Fill in for me", check the proposal, "Save".
3. Ask a question on a topic marked "No idea". Read "Adapted to your map" under the answer.
4. On the map, set that topic to "Got it". Ask the same question in a new chat. The answer is shorter and builds on it.
5. Click "Simpler" on two answers. The next normal answer is simple by default.

## Logic and data

- `backend/app/services/learner_profile.py`: profile (`load`), prompt block (`render`), check of the model's claim
  (`confirm`), own words to ratings (`draft`), saving a self-assessment (`assess`).
- `backend/app/agents/tutor.py`: `ADAPT_RULES`, the `adapted` field of `TutorAnswer`, the `LEARNER STATE` block.
- `frontend/js/onboarding.js`: Delia's question and the self-assessment dialog.
- `backend/tests/test_learner_profile.py`: the same question in three learner states gives three different
  prompts, made-up nodes are dropped, feedback changes the default, the offline switch.

## Limits

- The self-assessment is an estimate. Only a right check answer counts as proven.
- Study Pal and the spoken mode do not read the learner state yet.
- The comparison above is one run. Wording varies between runs, the direction of the adaptation does not.
