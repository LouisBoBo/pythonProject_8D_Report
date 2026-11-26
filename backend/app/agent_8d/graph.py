"""编译 LangGraph：MES → D1–D3 → D4 → Loop(compose/writer/parse/eval/revise) → finalize。"""

from __future__ import annotations

from functools import lru_cache

from langgraph.graph import END, START, StateGraph

from app.agent_8d.checkpointer import get_checkpointer
from app.agent_8d.nodes import deterministic as det
from app.agent_8d.nodes.kg import enrich_fmea_graph
from app.agent_8d.nodes.llm_evaluator import evaluator_node
from app.agent_8d.nodes.llm_writer import writer_node
from app.agent_8d.nodes.mes import fetch_mes
from app.agent_8d.state import Agent8DState


def build_graph():
    g = StateGraph(Agent8DState)

    g.add_node("fetch_mes", fetch_mes)
    g.add_node("parse_data_bundle", det.parse_data_bundle)
    g.add_node("enrich_fmea_graph", enrich_fmea_graph)
    g.add_node("build_d4_context", det.build_d4_context)
    g.add_node("compose", det.compose_prompt)
    g.add_node("writer", writer_node)
    g.add_node("parse_8d", det.parse_8d)
    g.add_node("evaluator", evaluator_node)
    g.add_node("parse_evaluation", det.parse_evaluation)
    g.add_node("prepare_revision", det.prepare_revision)
    g.add_node("update_loop", det.update_loop_state)
    g.add_node("finalize", det.finalize)

    g.add_edge(START, "fetch_mes")
    g.add_conditional_edges(
        "fetch_mes",
        det.route_after_mes,
        {"parse_data_bundle": "parse_data_bundle", "finalize": "finalize"},
    )
    g.add_conditional_edges(
        "parse_data_bundle",
        det.route_after_parse_bundle,
        {"enrich_fmea_graph": "enrich_fmea_graph", "finalize": "finalize"},
    )
    g.add_edge("enrich_fmea_graph", "build_d4_context")
    g.add_conditional_edges(
        "build_d4_context",
        det.route_after_d4,
        {"compose": "compose", "finalize": "finalize"},
    )
    g.add_conditional_edges(
        "compose",
        det.route_after_compose,
        {"writer": "writer", "finalize": "finalize"},
    )
    g.add_edge("writer", "parse_8d")
    g.add_edge("parse_8d", "evaluator")
    g.add_edge("evaluator", "parse_evaluation")
    g.add_edge("parse_evaluation", "prepare_revision")
    g.add_edge("prepare_revision", "update_loop")
    g.add_conditional_edges(
        "update_loop",
        det.route_after_update,
        {"compose": "compose", "finalize": "finalize"},
    )
    g.add_edge("finalize", END)
    return g


@lru_cache
def get_compiled_graph():
    return build_graph().compile(checkpointer=get_checkpointer())
