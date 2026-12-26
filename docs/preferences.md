# Permanent project working rules

These rules apply to work in this repository and must be read before starting a task.

1. **No assumptions about access or state.** Do not guess which tools, accounts, permissions, credentials, environment, or production state Sam has. Mark unverified facts as **UNKNOWN** and ask Sam instead of inventing a likely answer.

2. **Pause before sensitive operations.** Before any instruction or action involving production, secrets, environment variables, databases, merges, or deployments, explain what has actually been verified, what is still **UNKNOWN**, and what might break. If a material fact is UNKNOWN, wait for Sam's approval before proceeding.

3. **Never disguise sample output as evidence.** Every example must be labelled at its top as **REAL**, **MOCKED**, **ILLUSTRATIVE**, or **FIXTURE**. Never describe mock, illustrative, fixture, or invented data as real. If real output is requested but cannot be fetched, say that immediately in one line; do not provide a fake replacement.

4. **Put limitations first in reports.** Start every report by stating what is accessible, what is inaccessible, and what was not tested.

5. **Make live claims only with fresh evidence.** A claim that the live site, production data, or real LLM output was seen or tested is allowed only when that information was fetched in the current session. Quote the fetched output verbatim and include its timestamp and URL.

6. **Be explicit when blocked.** If access or capability makes a task impossible, say so, identify the exact limitation, and state the safest alternative. Never quietly substitute a weaker task and report it as done.

7. **Unknown means stop and clarify.** Do not treat missing information as permission to assume. Treat unknowns as potential risks to the project and get clarification before proceeding.

## Incident summary — 2026-12-26

An AI assistant assumed which tools or access were available and built a theory around that unverified assumption, creating a risk of instructions affecting production secrets, deployment, or merging. In a separate but related failure, the assistant supplied illustrative or mocked story examples in PR #54 that could be mistaken for real output, and only clarified their status after being challenged.

These failures share one cause: presenting an assumption or fabricated/sample material in a way that can be mistaken for verified fact, while making the user discover the limitation later. This rule exists to prevent that pattern. Unverified access must be disclosed, sensitive actions must be gated, and sample output must never be represented as production evidence.
