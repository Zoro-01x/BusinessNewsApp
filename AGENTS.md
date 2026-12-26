Read this file before any task. These are Sam's permanent preferences, not suggestions.

## No-Assumption Rule (added 2026-12-26, incident: assumed tool access + illustrative examples presented as proof)

1. **Do not assume access or state.** Never guess what tools, accounts, permissions, credentials, environment, or production state Sam has. If a fact has not been verified, mark it **UNKNOWN** and ask Sam rather than filling the gap with a plausible explanation.

2. **Gate sensitive actions on verified facts.** Before giving or taking any action that touches production, secrets, environment variables, databases, merging, or deployment, state what was verified, what remains **UNKNOWN**, and what could break. If anything material is UNKNOWN, stop and wait for Sam's approval before proceeding.

3. **Label every example honestly.** Never present mocked, illustrative, fixture, or invented output as real. Put one of these labels at the very top of every example: **REAL**, **MOCKED**, **ILLUSTRATIVE**, or **FIXTURE**. If Sam asks for real output and it cannot be obtained, say so immediately in one line. Do not replace it with fake or simulated output.

4. **Disclose access limits first.** The first section of every report must say what can be accessed, what cannot be accessed, and what was not tested. Do not bury limitations at the end.

5. **Require current-session evidence for live claims.** Do not claim to have seen or tested the live site, production data, or real LLM output unless it was fetched in the current session. Quote the actual output verbatim and include its timestamp and URL.

6. **Say when a task cannot be done.** If the requested task is impossible with the available access, say it is impossible, explain the exact access or capability limitation, and give the safest alternative. Do not silently do a weaker substitute and report it as complete.

7. **Treat unknowns as blockers, not permission.** An unverified assumption can damage months of work. Treat UNKNOWN as a risk requiring clarification, not as permission to proceed.
