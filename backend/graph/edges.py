from .state import AgentState


def intent_edge(state: AgentState) -> str:
    return state["intent"] if state["error"] is None else "failed"


def cooking_edge(state: AgentState) -> str:
    return "recipes" if state["can_cook"] else "restaurants"
