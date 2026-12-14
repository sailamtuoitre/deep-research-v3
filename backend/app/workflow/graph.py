from uuid import UUID

from langgraph.graph import END, START, StateGraph

from .nodes import Steps, build_nodes
from .state import WorkflowState
from .transitions import (
    after_a1, after_a2, after_gap_check, after_reading, after_report,
    after_screening, after_search, after_synthesis, route_entry,
)


ENTRY_NODES = {
    "planning": "planning",
    "a1_gate": "a1_gate",
    "search": "search",
    "stop": "stop",
    "screening": "screening",
    "reading": "reading",
}


def build_graph(steps: Steps, *, actor_id: UUID):
    graph = StateGraph(WorkflowState)
    nodes = build_nodes(steps, actor_id=actor_id)
    for name, node in nodes.items():
        graph.add_node(name, node)

    graph.add_conditional_edges(START, route_entry, ENTRY_NODES)
    graph.add_edge("planning", "a1_gate")
    graph.add_conditional_edges(
        "a1_gate",
        after_a1,
        {"search": "search", "wait": END, "stop": "stop"},
    )
    graph.add_conditional_edges(
        "search", after_search,
        {"screening": ENTRY_NODES["screening"], "stop": "stop"},
    )
    graph.add_conditional_edges(
        "screening", after_screening, {"reading": ENTRY_NODES["reading"], "stop": "stop"},
    )
    graph.add_conditional_edges("reading", after_reading, {"gap_check": "gap_check", "stop": "stop"})
    graph.add_conditional_edges(
        "gap_check", after_gap_check, {"a2_gate": "a2_gate", "report_draft": "report_draft", "stop": "stop"},
    )
    graph.add_conditional_edges("a2_gate", after_a2, {"synthesis": "synthesis", "wait": END, "stop": "stop"})
    graph.add_conditional_edges("synthesis", after_synthesis, {"report_reviewed": "report_reviewed", "stop": "stop"})
    for node in ("report_draft", "report_reviewed"):
        graph.add_conditional_edges(node, after_report, {"done": END, "stop": "stop"})
    graph.add_edge("stop", END)
    return graph.compile()


async def run_workflow(run_id: UUID, *, actor_id: UUID, steps: Steps) -> WorkflowState:
    state = await steps.load_state(run_id, actor_id=actor_id)
    graph = build_graph(steps, actor_id=actor_id)
    return await graph.ainvoke(state)
