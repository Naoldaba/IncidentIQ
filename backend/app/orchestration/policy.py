"""Backend tool-authorization policy layer (SRS §6.7, §8.2, §12).

Agent-generated tool requests are **untrusted proposals** — the backend decides
what is permitted, never the model (§8.2, §12). Every tool request passes through
``evaluate_tool_request`` before any execution. The policy enforces, deterministically:

  - the requested tool is on the known allow-list (no arbitrary shell commands or
    arbitrary URLs from model output, §6.7);
  - read-only tools may run automatically only when their integration is connected
    and workspace policy permits (§6.7);
  - write/approval-gated tools (e.g. GitHub issue creation) are never auto-allowed
    here — they require the Phase 7 approval workflow (FR-27) and are reported as
    ``requires_approval`` so the orchestrator routes them to a human;
  - production-changing actions are not registered at all and are always denied
    (§3.3, §12).

Phase 3 wires the layer and its decisions into the trace/audit; the stub Triage
agent requests no tools. The actual tool executors land with their integrations
in later phases, but they must call this layer first.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Access classes for a tool.
ACCESS_READ_ONLY = "read_only"
ACCESS_APPROVAL_GATED = "approval_gated"


@dataclass(frozen=True)
class ToolDefinition:
    """A single permitted tool and the conditions under which it may run."""

    name: str
    access: str
    # The integration provider this tool needs connected, if any. ``None`` means
    # the tool needs no external integration (e.g. reading persisted evidence).
    required_integration: str | None = None
    description: str = ""


# The allow-list. Anything not here is denied outright (§6.7). Tools are declared
# now so the policy is complete and testable; their executors are added alongside
# the relevant integrations in later phases.
TOOL_REGISTRY: dict[str, ToolDefinition] = {
    "sentry.get_issue": ToolDefinition(
        name="sentry.get_issue",
        access=ACCESS_READ_ONLY,
        required_integration="sentry",
        description="Fetch permitted Sentry issue/event/stack-trace details (FR-18).",
    ),
    "github.get_commits": ToolDefinition(
        name="github.get_commits",
        access=ACCESS_READ_ONLY,
        required_integration="github",
        description="Read repository commits/PRs/changed files (FR-19/20).",
    ),
    "github.create_issue": ToolDefinition(
        name="github.create_issue",
        access=ACCESS_APPROVAL_GATED,
        required_integration="github",
        description="Create a GitHub issue — requires human approval (FR-27/28).",
    ),
    "knowledge.search": ToolDefinition(
        name="knowledge.search",
        access=ACCESS_READ_ONLY,
        required_integration=None,
        description="Semantic search over approved historical records (FR-21).",
    ),
}

# Policy decisions.
DECISION_ALLOW = "allow"
DECISION_DENY = "deny"
DECISION_REQUIRES_APPROVAL = "requires_approval"


@dataclass(frozen=True)
class ToolDecision:
    decision: str
    reason: str
    tool: str
    metadata: dict = field(default_factory=dict)

    @property
    def allowed(self) -> bool:
        return self.decision == DECISION_ALLOW


@dataclass(frozen=True)
class WorkspacePolicy:
    """Workspace-level gates applied on top of the registry (§6.7).

    ``connected_integrations`` is the set of providers the workspace has actually
    connected (read from ``Integration`` records). ``read_only_auto_enabled``
    reflects whether workspace policy permits read-only tools to run automatically;
    ``disabled_tools`` lets an admin turn off a specific tool without disabling
    event intake (FR-36).
    """

    connected_integrations: frozenset[str] = frozenset()
    read_only_auto_enabled: bool = True
    disabled_tools: frozenset[str] = frozenset()


def evaluate_tool_request(
    tool_name: str,
    policy: WorkspacePolicy,
    *,
    arguments: dict | None = None,
) -> ToolDecision:
    """Decide whether an agent's requested tool call may execute (§6.7, §12).

    Pure/deterministic. Returns ``allow``, ``deny``, or ``requires_approval``; it
    never executes anything. The caller audits the decision (FR-34).
    """
    definition = TOOL_REGISTRY.get(tool_name)
    if definition is None:
        # Unknown tool — no arbitrary shell/URL execution from model output (§6.7).
        return ToolDecision(
            decision=DECISION_DENY,
            reason=f"Tool '{tool_name}' is not on the permitted allow-list.",
            tool=tool_name,
        )

    if tool_name in policy.disabled_tools:
        return ToolDecision(
            decision=DECISION_DENY,
            reason=f"Tool '{tool_name}' is disabled by workspace policy (FR-36).",
            tool=tool_name,
        )

    if (
        definition.required_integration
        and definition.required_integration not in policy.connected_integrations
    ):
        return ToolDecision(
            decision=DECISION_DENY,
            reason=(
                f"Integration '{definition.required_integration}' is not connected; "
                f"'{tool_name}' cannot run."
            ),
            tool=tool_name,
        )

    if definition.access == ACCESS_APPROVAL_GATED:
        # Never auto-executed here; routed to the human approval workflow (FR-27).
        return ToolDecision(
            decision=DECISION_REQUIRES_APPROVAL,
            reason=f"'{tool_name}' is approval-gated and requires human approval.",
            tool=tool_name,
        )

    if definition.access == ACCESS_READ_ONLY and not policy.read_only_auto_enabled:
        return ToolDecision(
            decision=DECISION_DENY,
            reason="Workspace policy disallows automatic read-only tool execution.",
            tool=tool_name,
        )

    return ToolDecision(
        decision=DECISION_ALLOW,
        reason=f"'{tool_name}' permitted ({definition.access}).",
        tool=tool_name,
    )
