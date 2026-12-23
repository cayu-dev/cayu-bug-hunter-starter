"""Explicit agent, tool, policy, and runtime registration seam."""

from cayu import AgentSpec, CayuApp
from cayu.providers import ModelProvider
from cayu.context import (
    AdaptiveCompactionContextPolicy,
    ContextPolicy,
    ModelCompactor,
)
from cayu.evals import ScriptedModelProvider
from cayu.connections import ModelSlot
from cayu.runners import IsolatedBackendRegistry
import warnings

from agents.agent import AGENT
from configuration import resolve_configured_agent
from policies.context import build_compaction_policy
from domain.code import Code
from policies.tools import build_tool_exposure_policy, build_tool_policy
from prompts.agent import system_prompt
from tools.bug_issue import OpenBugIssue
from tools.registration import build_agent_tools

# Generated tool-backed slices add imports only inside this owned region.
# <cayu:generated-imports>
# </cayu:generated-imports>


def _agent_for_provider_override(
    agent: AgentSpec, provider: ModelProvider | None
) -> AgentSpec:
    agent = resolve_configured_agent(agent).model_copy(
        update={"system_prompt": system_prompt()}
    )
    if provider is None:
        return agent
    return agent.model_copy(update={"provider_name": provider.name})


def _primary_model_slot(app: CayuApp, model: str) -> str | None:
    """Declare the "primary" model slot, with the agent's own model as its default.

    In Cayu Cloud the Organization binds the slot to one of its approved models, and new
    sessions use it. A model id a slot can't hold (such as one with "@") runs without it.
    """

    if not ModelSlot.is_model_id(model):
        warnings.warn(
            f"The model {model!r} can't be a model slot's default, so the agent runs "
            "without the 'primary' slot and Cayu Cloud can't bind its model.",
            stacklevel=2,
        )
        return None
    app.require_model("primary", default=model, label="Primary model")
    return "primary"


def build_context_overflow_policy(
    app: CayuApp, agent: AgentSpec
) -> ContextPolicy | None:
    """How a step's request is rebuilt when the model says it is too long.

    Without this policy a context-window overflow fails the session. With it,
    Cayu rebuilds that request once: the agent's own model summarizes the older
    messages, and the newest messages that fit follow the summary. The summary is
    kept in the session checkpoint; the transcript itself is not changed. The
    summary is one extra model call, made only on overflow.

    How much recent context is kept comes from the model's context window and
    output limit in Cayu's model catalog, budgeted the way policies/context.py
    budgets compaction: the window less room for the reply and the summary, and
    at most half of that kept verbatim. A model the catalog doesn't list, or one
    whose window can't hold the reply, the summary and recent context, can't be
    budgeted, so this returns None (with a warning for a live provider) and an
    overflow fails the session. To recover for an unlisted model, pass
    model_catalog= with a ModelInfo for it to AdaptiveCompactionContextPolicy
    below; for a large output limit, cap the reply in the agent's provider
    options. Return None to turn recovery off.
    """

    provider = app.get_provider(agent.provider_name)
    try:
        budgeting = AdaptiveCompactionContextPolicy(
            compactor=ModelCompactor(provider=provider, model=agent.model)
        )
        budget = budgeting.resolve_agent_budget(agent, provider)
    except ValueError as error:
        # A scripted provider (in tests, or before a provider is set up) runs no
        # real model, so only a live one is worth a warning.
        if not isinstance(provider, ScriptedModelProvider):
            warnings.warn(
                "This agent does not recover from a context overflow "
                f"(see build_context_overflow_policy): {error}",
                stacklevel=2,
            )
        return None
    return budgeting.checkpoint_policy(budget)


def register_agents(
    app: CayuApp,
    *,
    provider_override: ModelProvider | None = None,
    code: Code | None = None,
    sandboxes: IsolatedBackendRegistry | None = None,
    bug_issue: OpenBugIssue | None = None,
) -> None:
    """Register every agent and its explicitly constructed capabilities."""

    starter_tools = list(build_agent_tools(code, sandboxes))
    # Every tool named here waits for a person's approval, in Cayu's Inbox (see policies/tools.py).
    starter_external_tool_names = ["open_bug_issue"]
    # <cayu:generated-starter-tools>
    # </cayu:generated-starter-tools>
    app.register_agent(
        _agent_for_provider_override(AGENT, provider_override),
        model_slot=_primary_model_slot(app, resolve_configured_agent(AGENT).model),
        tools=starter_tools,
        # Only a hunt raises this, never the model, and a person approves each one.
        proposal_tools=[bug_issue or OpenBugIssue()],
        # Model-aware compaction (policies/context.py).
        context_policy=build_compaction_policy(
            app, _agent_for_provider_override(AGENT, provider_override)
        ),
        context_overflow_policy=build_context_overflow_policy(
            app, _agent_for_provider_override(AGENT, provider_override)
        ),
        tool_exposure_policy=build_tool_exposure_policy(
            tuple(tool.spec.name for tool in starter_tools)
        ),
        tool_policy=build_tool_policy(tuple(starter_external_tool_names)),
    )
    # <cayu:generated-registrations>
    # </cayu:generated-registrations>
