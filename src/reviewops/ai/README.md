# Complaint investigation workflow

investigate.py orchestrates SQL evidence preparation, a single configured model call and strict
citation checks. gemini.py is the default adapter; kimi.py remains optional; models.py defines its
bounded JSON output. The HTTP boundary remains in reviewops.contracts.

SQL metrics never come from the model. Unknown IDs, fabricated quotes, malformed
output and broken complaint references fail closed. Exact quotes are not proof of
semantic entailment; human evaluation remains necessary.

See [the investigation guide](../../../docs/INVESTIGATIONS.md) for setup and limits.
Tests mock the model and use synthetic fixtures; no API key is needed in CI.

This workflow uses deterministic orchestration without LangGraph. The workspace API
persists validated report snapshots, human review labels, and immutable action
decisions. No external action is executed. Durable background jobs and automated
full-corpus classification are outside the current release; see
[workspace boundaries](../../../docs/WORKSPACE.md).
