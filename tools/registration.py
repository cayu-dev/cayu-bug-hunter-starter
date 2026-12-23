"""The tools the model has. None of them changes anything outside a throwaway sandbox."""

from cayu import Tool
from cayu.runners import IsolatedBackendRegistry

from domain.code import Code
from tools.code import ReadCode, RunCode, SearchCode


def build_agent_tools(code: Code | None, sandboxes: IsolatedBackendRegistry | None) -> tuple[Tool, ...]:
    return ReadCode(code), SearchCode(code), RunCode(code, sandboxes)
