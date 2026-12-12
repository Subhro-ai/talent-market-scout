from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph

from src import nodes
from src.state import ScoutState

# Pydantic models live in state, so the checkpointer has to be told they are
# safe to deserialize; newer langgraph versions refuse unregistered types.
SAFE_TYPES = [("src.schemas", name) for name in ("HiringRequest", "SearchPlan", "Brief")]


def make_checkpointer() -> InMemorySaver:
    return InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=SAFE_TYPES))


def build_graph(checkpointer=None):
    g = StateGraph(ScoutState)
    g.add_node("intake", nodes.intake)
    g.add_node("clarify", nodes.clarify)
    g.add_node("plan_search", nodes.plan_search)
    g.add_node("review_plan", nodes.review_plan)
    g.add_node("fetch", nodes.fetch)
    g.add_node("broaden", nodes.broaden)
    g.add_node("analyze_batch", nodes.analyze_batch)
    g.add_node("merge", nodes.merge)
    g.add_node("write_brief", nodes.write_brief)

    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", nodes.route_after_intake, ["clarify", "plan_search"])
    g.add_edge("clarify", "intake")
    g.add_edge("plan_search", "review_plan")
    g.add_edge("review_plan", "fetch")
    g.add_conditional_edges("fetch", nodes.route_after_fetch, ["broaden", "analyze_batch", "merge"])
    g.add_edge("broaden", "fetch")
    g.add_edge("analyze_batch", "merge")
    g.add_edge("merge", "write_brief")
    g.add_edge("write_brief", END)
    return g.compile(checkpointer=checkpointer or make_checkpointer())
