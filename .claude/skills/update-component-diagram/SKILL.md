---
name: update-component-diagram
description: Keep docs/architecture/component-diagram.md in sync with the service. Use after changing what whale-auth-tools consists of or how it connects to other systems, such as adding or removing a component, storage, endpoint group, caller, or Helm-deployed workload, or changing how Open WebUI, the ALTCHA gate or the dashboard use the API. Not needed for internal refactors, bug fixes or questionnaire field changes.
---

# Update the component diagram

`docs/architecture/component-diagram.md` gives a quick overview: what this
service consists of and how it fits into OpenLLM. Keep it that way.

## When to update

Only when the big picture changes: a component, data store, caller or
external dependency is added, removed or connected differently. If a reader
of the diagram would not notice the change, leave the file alone.

## How

1. Check the current picture against the code and chart: `src/whale_auth_tools/`,
   `charts/whale-auth-tools/`, and, for the Open WebUI side, the
   `openllm-charts` repository (`altchaGate`, `registrationQuestionnaire`) if
   it is available locally.
2. Edit the Mermaid diagram and the "How it fits together" notes so they match.
3. Show the user the change before committing.

## Keep it brief

- One box per deployed component or data store, not per module, route,
  Secret or config value.
- Label arrows with what flows, in a few words.
- About 10–15 nodes at most. If it grows past that, merge boxes.
- Notes: one short paragraph per topic, plain language, no config keys,
  ports or default values.
- Do not add implementation detail. Point to the README or code instead.
