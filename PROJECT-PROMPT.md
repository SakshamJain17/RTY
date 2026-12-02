# AAJ TAK implementation prompt

Build AAJ TAK for Team Bytecoders, Saksham Jain, in the RTY Buildathon Research track. Read RTY-BRIEF.md and preserve it unchanged. Prioritize a working end-to-end product within the organizer's build window.

## Product
Create a fresh responsive web app and a native SwiftUI iPhone app sharing a backend. Users choose current-affairs topics and receive concise, cited developments. They can investigate sources, ask follow-up questions, follow stories, save items, and export a briefing. Use original interface designs with concise reading cards.

## Reader workflow
1. Select topics, exclusions, English or Hindi, and explanation depth.
2. Browse paginated news, research, and combined feeds. Group coverage of one event and retain publisher attribution.
3. Open a story to see its summary, timeline, sources, unresolved questions, and changes between editions.
4. Ask a follow-up question. The agent plans searches, retrieves evidence, researches missing context, and returns a cited answer.
5. Follow meaningful updates, save material, and export a briefing with citations and its generation time.

## Research sources
Use public sources and permitted APIs. Seek original announcements, public records, datasets, technical reports, and papers when appropriate. Clearly distinguish original research from related reading. Identify abstract-only summaries, available preprint status, inaccessible sources, and missing evidence. An exhausted feed must show that state.

## Harness
Implement permitted retrieval tools, persistent topic and story memory, immutable source snapshots, attributed claims with exact supporting passages, and versioned summaries. The model chooses follow-up research within explicit call, tool, and time budgets. Validate actions before execution. Support checkpoints, stop/cancel, recoverable retries, and resumable tasks. Detect source changes, identify dependent summaries, and research affected claims before storing a new edition. Expose readable research activity and detailed traces.

## Clients
Web navigation covers Feed, Explore, Topic, Story, Research Task, Library, and Preferences. SwiftUI uses Feed, Explore, Following, and Library tabs with standard navigation, accessible text, source sheets, and saved offline summaries. Research continues on the backend when the phone closes. Cross-device account sync and notifications follow the core workflow as time permits.

## Honest output and guardrails
Preserve attribution and conflicting accounts. Quote containment establishes provenance and does not certify truth or semantic support. Never invent articles, sources, results, or confidence scores. Store only permitted data and keep credentials outside Git. Include an explicit human stop mechanism. Ask for approval before paid actions, external publication, or modifying external data. Test for different treatment based on protected traits using matched inputs and document actual outcomes.

## Evaluation
Freeze held-out developing-story packets and expected updates before final evaluation. Include corrections, unchanged notices, copied reporting, conflicts, inaccessible sources, and missing research links. Compare a fixed retrieval-and-summary baseline, persistent-source memory, and the full harness using the same model, source arrival schedule, output format, and comparable compute caps. Score required-update recall, stale claims, attribution, evidence support, duplicate grouping, unnecessary edits, latency, calls, and tokens. Report failures and ties.

## Demo and submission
Demonstrate an initial announcement, repeated coverage, a source clarification, a stale-summary signal, a revised card with evidence, a real follow-up research action, and a cited export. Clearly label replay fixtures. Publish a working demo or the permitted one-command fallback. Put the live link and public 1–2 minute video at the top of README.md when available. Include team, track, harness explanation, usage, dependencies, bias checks, and roadtoycmu.

## Implementation constraints
Prefer free public retrieval and local Ollama where feasible. The hosted demo must have reachable inference or a clearly disclosed reproducible mode. Any code written before the official window requires organizer clarification before inclusion in a competition submission. Keep existing Git history and truthful timestamps.
