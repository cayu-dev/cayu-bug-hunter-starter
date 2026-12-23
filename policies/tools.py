"""Which tools the model sees, and which calls wait for a person."""

from cayu.runtime import ExecutionProfileBehaviorIdentity
from cayu.tools import (
    EveryCallRule,
    ParameterConstrainedToolPolicy,
    StaticToolExposurePolicy,
    ToolExposurePolicy,
    ToolPolicy,
    ToolPolicyDecision,
)


def build_tool_policy(external_tool_names: tuple[str, ...]) -> ToolPolicy:
    """Every call of a listed tool waits for a person's approval. The other tools run at once."""

    return ParameterConstrainedToolPolicy(
        {name: (EveryCallRule(),) for name in external_tool_names},
        decision=ToolPolicyDecision.REQUIRE_APPROVAL,
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="bug_hunter.tool_policy", behavior_version="1", implementation_version="1"
        ),
    )


def build_tool_exposure_policy(tools: tuple[str, ...]) -> ToolExposurePolicy:
    """Expose one explicit list; registration alone never grants model visibility."""

    return StaticToolExposurePolicy(profile_id="bug-hunter-v1", tools=tools)
