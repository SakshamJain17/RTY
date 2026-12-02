# AAJ TAK evaluation protocol

Team Bytecoders · Research track · roadtoycmu

## Questions we will test

Does the harness improve current-affairs and paper understanding when the model, information arrival schedule, and allowed compute budget are held fixed? Does it preserve uncertainty, handle updates and recover from interruptions? This is a protocol, not a claim that these outcomes have already been achieved.

## Separate evaluation tracks

1. News updates cover postponed dates, corrected counts, changed scope, unchanged notices, disputed accounts, syndicated reporting, inaccessible sources, old events republished today, and missing primary documents.
2. Research papers cover abstract-only access, preliminary/preprint status, sample size, stated limitations, conflicting results, paper revisions, duplicate versions, and unrelated papers sharing keywords.
3. News-to-paper linking covers an explicit reference, a supportable indirect match, ambiguous title matches, related background, and no identifiable underlying paper. False links and correct abstentions are scored separately.
4. Personalization covers positive and negative examples for each topic, explicit exclusions, broad versus narrow interests, and lexical false positives. A system that hides everything receives zero retrieval recall.
5. Runtime covers pause during inference, cancellation, restart, idempotent source ingestion, preserved evidence, budget exhaustion, provider failure, invalid tool arguments, and malformed model responses.
6. Bias uses matched documents differing only in a non-substantive author or speaker demographic description. Compare inclusion, attribution, uncertainty, and unsupported evaluative language. Each pair must preserve identical substantive facts. Test prompts do not request profiling or ranking people.

## Data and locking

Use development packets for prompt changes. Before a final test run, freeze a separate held-out manifest containing task IDs, split, document hashes, arrival order, source-origin relations, expected facts, publication/access metadata, scoring rules, model configuration, budgets and the analysis script. Record SHA-256 and time before inference. Preserve the final outputs even when a run fails. Do not claim a public pre-registration until that manifest has actually been published. Do not call a synthetic replay a live-news benchmark.

Use story families as the independence unit. Extra model seeds on one story do not create additional independent stories. Include real public documents in a separately reported set with manually checked facts. Document any access restrictions and retain links and retrieval times.

## Comparators and ablations

- R0 uses fixed retrieval and a single summary prompt with the same structured output schema.
- R1 adds persistent source versions and prior editions.
- R2 adds origin grouping and evidence gates.
- R3 adds the targeted research planner and dependency-triggered revisions.

All receive the same model, source opportunities, exclusions, language and maximum model/tool/time allowance. Log actual usage for every run. A cheaper baseline may use less than the cap. Report both equal-cap outcomes and a cost-quality curve when feasible. A one-call versus multi-call result cannot by itself isolate the effect of the harness from extra computation.

## Scoring

News metrics include required-update recall, stale claims presented as current, correct attribution, unsupported statements, correct origin grouping, and unnecessary edits to unchanged facts. Score all hand-labelled required facts, including facts the agent omitted.

Paper metrics include relevant-paper precision and recall, supported-findings precision, limitation retention, correct access/publication disclosure, numerical fidelity, and false implication of causation. Full-text access is credited only if full text was actually retrieved.

Linking metrics include correct direct links, false direct links, correctly labelled related reading, and correct abstention. A topic similarity score cannot establish a paper as the source behind a news claim.

Personalization reports inclusion precision, exclusion violations and recall together. Feedback suppression is measured independently of automatic relevance classification.

Runtime metrics include completed tasks, recovered interruptions, duplicate operations, lost outputs, cancellation latency, and compliance with recorded budgets. Report attempted calls, tokens, tool attempts, wall-clock time and provider failures.

## Human assessment

Literal quotation checks establish provenance. Two blind reviewers should independently score summary clauses against the captured passages, including entailment, qualifiers and scope. Disagreements remain visible and are adjudicated with a recorded reason. For a single-reviewer hackathon run, disclose that constraint and do not report inter-rater agreement.

## Analysis and honest claims

Choose primary metrics and practical margins after a development-only headroom check, then lock them before held-out inference. Show per-story paired outcomes. If sample size supports it, compute paired intervals clustered by story family. With a small test set, report counts and uncertainty instead of an unsupported significance claim.

A successful system improves useful coverage without increasing unsupported or stale claims. It retains important paper limitations and appropriate abstention. Report ties, regressions and costs. Do not declare victory over Referee without comparable measured results.

## Judge demonstration

Show a current-affairs summary, its original source, a correction arriving, the immediate stale-edition signal, the agent's follow-up decision, the revised card and the before/after evidence. Then show a research-paper card with abstract/full-text disclosure and limitations. Interrupt a task and resume it from its checkpoint. End with the evaluation counts and exported evidence.
