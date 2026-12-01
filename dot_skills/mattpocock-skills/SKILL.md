---
name: mattpocock-skills
description: Use when the user asks about Matt Pocock skills, wants their installed inventory, or asks which Matt Pocock workflow fits a task.
---

# Matt Pocock skills

Installed from mattpocock/skills, engineering and productivity directories, on 2026-11-20.
Read the selected skill before using it. Local names use `mattpocock-` to avoid collisions.
Provenance and source commit are recorded in each skill's `UPSTREAM.json`.

## Current upstream collection (27)

- `mattpocock-ask-matt`: Ask which skill or flow fits your situation. A router over the skills in this repo.
- `mattpocock-code-review`: Review the changes since a fixed point (commit, branch, tag, or merge-base) along two axes: Standards (does the code follow this repo's documented coding standards?) and Spec (does the code match what the originating issue/spec asked for?). Runs both reviews in parallel sub-agents and reports them side by side. Use when the user wants to review a branch, a PR, work-in-progress changes, or asks to \"review since X\".
- `mattpocock-codebase-design`: Shared vocabulary for designing deep modules. Use when the user wants to design or improve a module's interface, find deepening opportunities, decide where a seam goes, make code more testable or AI-navigable, or when another skill needs the deep-module vocabulary.
- `mattpocock-diagnosing-bugs`: Diagnosis loop for hard bugs and performance regressions. Use when the user says "diagnose"/"debug this", or reports something broken/throwing/failing/slow.
- `mattpocock-domain-modeling`: Build and sharpen a project's domain model. Use when discussing codebase terminology, writing or editing a GLOSSARY.md, or recording or editing an ADR.
- `mattpocock-grill-me`: A relentless interview to sharpen a plan or design.
- `mattpocock-grill-with-docs`: A relentless interview to sharpen a plan or design, which also creates docs (ADR's and glossary) as we go.
- `mattpocock-grilling`: Grill the user relentlessly about a plan, decision, or idea. Use when the user wants to stress-test their thinking, or uses any 'grill' trigger phrases.
- `mattpocock-handoff`: Compact the current conversation into a handoff document for another agent to pick up.
- `mattpocock-implement`: Implement a piece of work based on a spec or set of tickets.
- `mattpocock-implement-spec`: Implement the result of /to-spec and /to-tickets in code.
- `mattpocock-improve-codebase-architecture`: Scan a codebase for deepening opportunities, present them as a visual HTML report, then grill through whichever one you pick.
- `mattpocock-pr`: Use when writing a PR body.
- `mattpocock-prototype`: Build a throwaway prototype to answer a design question. Use when the user wants to sanity-check whether a state model or logic feels right, or explore what a UI should look like.
- `mattpocock-research`: Investigate a question against high-trust primary sources and capture the findings as a Markdown file in the repo. Use when the user wants a topic researched, docs or API facts gathered, or reading legwork delegated to a background agent.
- `mattpocock-retro`: Conduct a retrospective on a coding session.
- `mattpocock-setup-matt-pocock-skills`: Configure this repo for the engineering skills: set up its issue tracker, triage label vocabulary, and domain doc layout. Run once before first use of the other engineering skills.
- `mattpocock-tdd`: Test-driven development. Use when the user wants to build features or fix bugs test-first, mentions "red-green-refactor", or wants integration tests.
- `mattpocock-teach`: Teach the user a new skill or concept, within this workspace.
- `mattpocock-to-questionnaire`: Turn a decision you can't fully answer into a questionnaire for someone else to fill in.
- `mattpocock-to-spec`: Turn the current conversation into a spec and publish it to the project issue tracker: no interview, just synthesis of what you've already discussed.
- `mattpocock-to-tickets`: Break a plan, spec, or the current conversation into a set of tracer-bullet tickets, each declaring its blocking edges, published to the configured tracker (edges as text in one file per ticket locally, or native blocking links on a real tracker).
- `mattpocock-triage`: Move issues and external PRs through a state machine of triage roles, categorise, verify, grill if needed, and write agent-ready briefs.
- `mattpocock-wait-what`: Stop. That last message did not land: re-pitch it.
- `mattpocock-wayfinder`: Plan a huge chunk of work (more than one agent session can hold) as a shared map of decision tickets on your issue tracker, and resolve them one at a time until the way to the destination is clear.
- `mattpocock-wizard`: Generate an interactive bash wizard that walks a human through steps only they can perform. Use when provisioning infrastructure, setting up credentials or CI secrets, walking an unfamiliar third-party dashboard, or running a one-off migration or cutover. Don't invoke this for steps the agent can perform itself.
- `mattpocock-writing-for-agents`: Writing documents for agents. Use when creating or editing skills, or modifying AGENTS.md or CLAUDE.md.

## Invocation and project setup

Preserve upstream invocation policy: a skill whose agents/openai.yaml sets
allow_implicit_invocation to false requires an explicit user request; the index
may recommend it, but does not automatically launch that workflow.
For a first engineering workflow in a specific repository, use
`mattpocock-setup-matt-pocock-skills` to configure its tracker and domain docs.
Installing this collection does not initialize a project, create issues, change
permissions, or send messages. Normal user authorization rules still apply.

## Legacy entries kept for compatibility

These existing files were preserved unchanged. Prefer the current counterparts
for new work. Keep the user's existing wording available.

- `mattpocock-diagnose`: current counterpart is `mattpocock-diagnosing-bugs`.
- `mattpocock-to-prd`: current spec workflow is `mattpocock-to-spec`; PRD and spec are not identical artifacts.
- `mattpocock-to-issues`: current counterpart is `mattpocock-to-tickets`.
- `mattpocock-zoom-out`, `mattpocock-caveman`, `mattpocock-write-a-skill`: previous collection entries, retained unchanged.
