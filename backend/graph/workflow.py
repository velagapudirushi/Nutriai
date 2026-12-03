from langgraph.graph import END, START, StateGraph

from .edges import cooking_edge, intent_edge
from .nodes import Nodes
from .state import AgentState


def meal_workflow(nodes: Nodes):
    graph = StateGraph(AgentState)
    graph.add_node("ask_to_cook", nodes.ask_to_cook)
    graph.add_node("recipes", nodes.recipes)
    graph.add_node("restaurants", nodes.restaurants)
    graph.add_node("select_meal", nodes.select_meal)
    graph.add_edge(START, "ask_to_cook")
    graph.add_conditional_edges("ask_to_cook", cooking_edge, {"recipes": "recipes", "restaurants": "restaurants"})
    graph.add_edge("recipes", "select_meal")
    graph.add_edge("restaurants", "select_meal")
    graph.add_edge("select_meal", END)
    return graph.compile()


def compile_workflow(nodes: Nodes, checkpointer):
    graph = StateGraph(AgentState)
    graph.add_node("supervisor", nodes.supervisor)
    graph.add_node("food_log", nodes.log_food)
    graph.add_node("goals", nodes.goals)
    graph.add_node("progress", nodes.progress)
    graph.add_node("meals", meal_workflow(nodes))
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", intent_edge, {
        "food_log": "food_log", "goals": "goals", "progress": "progress",
        "meals": "meals", "failed": END,
    })
    for name in ("food_log", "goals", "progress", "meals"):
        graph.add_edge(name, END)
    return graph.compile(checkpointer=checkpointer)
