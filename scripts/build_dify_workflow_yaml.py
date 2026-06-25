#!/usr/bin/env python3
"""根据代码节点与 Prompt 生成符合 Dify 0.6.0 DSL 的工作流 YAML（含 Loop 智能体闭环）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

# ── 节点 ID ──────────────────────────────────────────────────────────
ID_START = "1882000000001"
ID_HTTP_BUNDLE = "1882000000002"
ID_PARSE_BUNDLE = "1882000000003"
ID_GEN_ALL = "1882000000004"
ID_PARSE = "1882000000005"
ID_END = "1882000000006"
ID_BUILD_D4 = "1882000000007"
ID_EVAL_LLM = "1882000000008"
ID_PARSE_EVAL = "1882000000009"
ID_COMPOSE_PROMPT = "1882000000010"
ID_LOOP = "1882000000011"
ID_LOOP_START = "n1882000000011start"
ID_PREP_REVISION = "1882000000012"
ID_UPDATE_STATE = "1882000000013"
ID_ASSIGN = "1882000000014"
ID_FINALIZE = "1882000000015"

SYSTEM_PROMPT = (ROOT / "dify/prompts/system_pcb_8d.md").read_text(encoding="utf-8")
EVAL_SYSTEM_PROMPT = (ROOT / "dify/prompts/system_evaluate_8d.md").read_text(encoding="utf-8")
EVAL_USER_PROMPT = (ROOT / "dify/prompts/evaluate_report.md").read_text(encoding="utf-8")
PARSE_BUNDLE_CODE = (ROOT / "dify/code_nodes/parse_data_bundle.py").read_text(encoding="utf-8")
BUILD_D4_CODE = (ROOT / "dify/code_nodes/build_d4_context.py").read_text(encoding="utf-8")
PARSE_CODE = (ROOT / "dify/code_nodes/parse_8d_json.py").read_text(encoding="utf-8")
PARSE_EVAL_CODE = (ROOT / "dify/code_nodes/parse_evaluation_json.py").read_text(encoding="utf-8")
COMPOSE_PROMPT_CODE = (ROOT / "dify/code_nodes/compose_llm_prompt.py").read_text(encoding="utf-8")
PREP_REVISION_CODE = (ROOT / "dify/code_nodes/prepare_revision_brief.py").read_text(encoding="utf-8")
UPDATE_STATE_CODE = (ROOT / "dify/code_nodes/agent_update_loop_state.py").read_text(encoding="utf-8")
FINALIZE_CODE = (ROOT / "dify/code_nodes/finalize_agent_output.py").read_text(encoding="utf-8")
RULES_YAML_PATH = ROOT / "dify/rules/d4_defect_rules.yaml"

# Dify 1.13+ params 为 KeyValue 列表，勿用 key=value&… 字符串（会丢 part_no → 422）
BUNDLE_HTTP_PARAMS = ""
BUNDLE_HTTP_URL = (
    "https://{{#env.BASE_URL#}}/api/v1/mes/data-bundle"
    f"?part_no={{{{#{ID_START}.part_no#}}}}"
    f"&abnormal_reason={{{{#{ID_START}.abnormal_reason#}}}}"
)
BUNDLE_HTTP_HEADERS = (
    "Accept: application/json\n"
    "ngrok-skip-browser-warning: true\n"
    "X-API-Key: {{#env.API_KEY#}}"
)

LOOP_VAR_LABELS = (
    "agent_round",
    "revision_brief",
    "previous_report_json",
    "qualified",
    "report_json",
    "evaluation_json",
    "total_score",
    "parse_message",
)


def _strip_module_docstring(py_source: str) -> str:
    lines = py_source.splitlines()
    idx = 0
    if idx < len(lines) and lines[idx].startswith("#!"):
        idx += 1
    if idx < len(lines):
        stripped = lines[idx].lstrip()
        for quote in ('"""', "'''"):
            if stripped.startswith(quote):
                if stripped.count(quote) >= 2 and stripped.endswith(quote) and len(stripped) > len(quote) * 2:
                    idx += 1
                else:
                    idx += 1
                    while idx < len(lines):
                        if quote in lines[idx]:
                            idx += 1
                            break
                        idx += 1
                break
    body = "\n".join(lines[idx:]).strip()
    return f"\n{body}\n" if body else "\n"


def _edge(
    source: str,
    target: str,
    source_type: str,
    target_type: str,
    *,
    is_in_loop: bool = False,
    loop_id: str = "",
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "isInIteration": False,
        "isInLoop": is_in_loop,
        "sourceType": source_type,
        "targetType": target_type,
    }
    if is_in_loop:
        data["loop_id"] = loop_id
    return {
        "data": data,
        "id": f"{source}-source-{target}-target",
        "source": source,
        "sourceHandle": "source",
        "target": target,
        "targetHandle": "target",
        "type": "custom",
        "zIndex": 1002 if is_in_loop else 0,
    }


def _ensure_node_desc(data: dict[str, Any]) -> dict[str, Any]:
    """Dify 1.13 前端渲染要求节点 data 含 desc（可为空字符串）。"""
    if "desc" not in data:
        data = {**data, "desc": ""}
    return data


def _http_node_data(
    *,
    title: str,
    url: str,
    params: str,
    headers: str,
    x: int,
    y: int,
    node_id: str,
) -> dict[str, Any]:
    return _node_shell(
        node_id,
        _ensure_node_desc(
            {
                "authorization": {"config": None, "type": "no-auth"},
                "body": {"type": "none", "data": []},
                "headers": headers,
                "method": "get",
                "params": params,
                "retry_config": {"max_retries": 3, "retry_enabled": True, "retry_interval": 100},
                "selected": False,
                "ssl_verify": True,
                "timeout": {"max_connect_timeout": 10, "max_read_timeout": 60, "max_write_timeout": 10},
                "title": title,
                "type": "http-request",
                "url": url,
                "variables": [],
            }
        ),
        x,
        y,
        height=141,
    )


def _llm_node_data(
    *,
    title: str,
    system_text: str,
    user_text: str,
    system_id: str,
    user_id: str,
    temperature: float,
) -> dict[str, Any]:
    return _ensure_node_desc(
        {
            "context": {"enabled": False, "variable_selector": []},
            "model": {
                "completion_params": {"temperature": temperature},
                "mode": "chat",
                "name": "gpt-4o",
                "provider": "langgenius/openai_api_compatible/openai_api_compatible",
            },
            "prompt_template": [
                {"id": system_id, "role": "system", "text": system_text},
                {"id": user_id, "role": "user", "text": user_text},
            ],
            "selected": False,
            "structured_output_enabled": False,
            "title": title,
            "type": "llm",
            "variables": [],
            "vision": {"enabled": False},
        }
    )


def _workflow_wrapper(graph: dict[str, Any]) -> dict[str, Any]:
    return {
        **_env_and_features(),
        "rag_pipeline_variables": [],
        "graph": graph,
        "viewport": {"x": 0, "y": 0, "zoom": 1},
    }


def _node_shell(
    node_id: str,
    data: dict[str, Any],
    x: int,
    y: int,
    *,
    parent_id: str = "",
    loop_id: str = "",
    width: int = 242,
    height: int = 52,
    extent: str = "",
    z_index: int | None = None,
) -> dict[str, Any]:
    data = _ensure_node_desc(data)
    if loop_id:
        data = {**data, "isInLoop": True, "loop_id": loop_id}
    node: dict[str, Any] = {
        "data": data,
        "height": height,
        "id": node_id,
        "position": {"x": x, "y": y},
        "positionAbsolute": {"x": x, "y": y},
        "selected": False,
        "sourcePosition": "right",
        "targetPosition": "left",
        "type": "custom",
        "width": width,
    }
    if parent_id:
        node["parentId"] = parent_id
    if extent:
        node["extent"] = extent
    if z_index is not None:
        node["zIndex"] = z_index
    return node


def _loop_inner_shell(
    node_id: str,
    data: dict[str, Any],
    x: int,
    y: int,
    *,
    parent_id: str,
    loop_id: str,
    width: int = 242,
    height: int = 52,
) -> dict[str, Any]:
    """Loop 内子节点须带 extent=parent + zIndex=1002（与 Dify 官方 Iteration/Loop 导出一致）。"""
    return _node_shell(
        node_id,
        data,
        x,
        y,
        parent_id=parent_id,
        loop_id=loop_id,
        width=width,
        height=height,
        extent="parent",
        z_index=1002,
    )


def _code_node(
    node_id: str,
    title: str,
    code: str,
    outputs: dict[str, dict],
    variables: list[dict],
    x: int,
    y: int,
    *,
    parent_id: str = "",
    loop_id: str = "",
) -> dict[str, Any]:
    payload = {
        "code": code,
        "code_language": "python3",
        "outputs": outputs,
        "selected": False,
        "title": title,
        "type": "code",
        "variables": variables,
    }
    if parent_id and loop_id:
        return _loop_inner_shell(node_id, payload, x, y, parent_id=parent_id, loop_id=loop_id)
    return _node_shell(node_id, payload, x, y, parent_id=parent_id, loop_id=loop_id)


def _load_rules_pack_for_embed() -> dict:
    text = RULES_YAML_PATH.read_text(encoding="utf-8")
    try:
        import yaml

        pack = yaml.safe_load(text)
        if isinstance(pack, dict):
            return pack
    except ImportError:
        pass
    except Exception:
        pass
    raise RuntimeError("生成 Dify YAML 需要 PyYAML：pip install pyyaml")


def _inject_embedded_rules(py_source: str) -> str:
    pack = _load_rules_pack_for_embed()
    import json

    pack_literal = json.dumps(pack, ensure_ascii=False)
    marker = "_EMBEDDED_RULES_PACK: dict[str, Any] | None = None"
    if marker not in py_source:
        raise RuntimeError(f"build_d4_context.py 缺少注入标记: {marker}")
    return py_source.replace(marker, f"_EMBEDDED_RULES_PACK: dict[str, Any] | None = {pack_literal}", 1)


def _compose_build_d4_code(*, keep_docstring: bool = False) -> str:
    body = BUILD_D4_CODE if keep_docstring else _strip_module_docstring(BUILD_D4_CODE)
    return _inject_embedded_rules(body)


def _write_dify_paste_file(injected_code: str) -> Path:
    out = ROOT / "dify/code_nodes/build_d4_context.dify.py"
    banner = (
        "# AUTO-GENERATED — 勿手改。运行: python3 scripts/build_dify_workflow_yaml.py\n"
        "# 用法：复制本文件全部内容 → Dify 节点「构建 D4 上下文」\n"
        "# 规则源：dify/rules/d4_defect_rules.yaml\n\n"
    )
    out.write_text(banner + injected_code.lstrip(), encoding="utf-8")
    return out


def _loop_node_data(
    *,
    title: str,
    start_node_id: str,
    loop_count: int,
    break_variable_selector: list[str],
    break_value: str,
) -> dict[str, Any]:
    return _ensure_node_desc(
        {
            "break_conditions": [
                {
                    "comparison_operator": "is",
                    "id": "bc-qualified",
                    "value": break_value,
                    "varType": "string",
                    "variable_selector": break_variable_selector,
                }
            ],
            "error_handle_mode": "terminated",
            "logical_operator": "and",
            "loop_count": loop_count,
            "loop_variables": [
                _loop_var_init("agent_round", "number", 1),
                _loop_var_init("revision_brief", "string", ""),
                _loop_var_init("previous_report_json", "string", ""),
                _loop_var_init("qualified", "string", ""),
                _loop_var_init("report_json", "string", ""),
                _loop_var_init("evaluation_json", "string", ""),
                _loop_var_init("total_score", "string", "0"),
                _loop_var_init("parse_message", "string", ""),
            ],
            "selected": False,
            "start_node_id": start_node_id,
            "startNodeType": "loop-start",
            "title": title,
            "type": "loop",
        }
    )


def _loop_var_init(label: str, var_type: str, value: Any) -> dict[str, Any]:
    return {
        "id": f"lv-{label}",
        "label": label,
        "var_type": var_type,
        "value_type": "constant",
        "value": value,
    }


def _assigner_items() -> list[dict[str, Any]]:
    items = []
    for label in LOOP_VAR_LABELS:
        items.append(
            {
                "input_type": "variable",
                "operation": "over-write",
                "value": [ID_UPDATE_STATE, label],
                "variable_selector": [ID_LOOP, label],
            }
        )
    return items


def _dump_yaml(doc: dict[str, Any]) -> str:
    try:
        import yaml
    except ImportError:
        import subprocess
        import sys

        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyyaml", "-q"])
        import yaml

    return yaml.dump(doc, allow_unicode=True, default_flow_style=False, sort_keys=False, width=120)


def _app_meta(description: str, *, name: str = "PCB 8D 报告生成器") -> dict[str, Any]:
    """dependencies 留空：由 Dify 按 graph 内 model.provider 解析，避免插件 hash 不匹配导致导入后白屏。"""
    return {
        "app": {
            "description": description,
            "icon": "🤖",
            "icon_background": "#E4FBCC",
            "mode": "workflow",
            "name": name,
            "use_icon_as_answer_icon": False,
        },
        "dependencies": [],
        "kind": "app",
        "version": "0.6.0",
    }


def _env_and_features() -> dict[str, Any]:
    return {
        "conversation_variables": [],
        "environment_variables": [
            {
                "description": "FastAPI 域名（不含 https://）",
                "id": "a1000001-0001-4000-8000-000000000001",
                "name": "BASE_URL",
                "selector": ["env", "BASE_URL"],
                "value": "localhost:8000",
                "value_type": "string",
            },
            {
                "description": "FastAPI X-API-Key",
                "id": "a1000001-0002-4000-8000-000000000002",
                "name": "API_KEY",
                "selector": ["env", "API_KEY"],
                "value": "",
                "value_type": "string",
            },
        ],
        "features": {
            "file_upload": {"enabled": False},
            "opening_statement": "",
            "retriever_resource": {"enabled": False},
            "sensitive_word_avoidance": {"enabled": False},
            "speech_to_text": {"enabled": False},
            "suggested_questions": [],
            "suggested_questions_after_answer": {"enabled": False},
            "text_to_speech": {"enabled": False, "language": "", "voice": ""},
        },
    }


def _stub_code(source_file: str, outputs: dict[str, str]) -> str:
    """导入占位代码：保证 DSL 体积小、前端可打开；导入后粘贴 dify/code_nodes 下对应 .py。"""
    out_lines = ", ".join(f'"{k}": ""' for k in outputs)
    return (
        f"# IMPORT STUB — 请粘贴 dify/code_nodes/{source_file} 全文替换本代码\n"
        f"def main(**kwargs):\n"
        f"    return {{{out_lines}, \"message\": \"STUB: paste {source_file}\"}}\n"
    )


def _load_codes(*, slim: bool = False) -> dict[str, str]:
    if slim:
        return {
            "parse_bundle": _stub_code(
                "parse_data_bundle.py",
                {"problem_summary": "string", "mes_context_json": "string"},
            ),
            "build_d4": _stub_code(
                "build_d4_context.dify.py",
                {"d4_context_json": "string", "report_skeleton_json": "string"},
            ),
            "parse": _stub_code("parse_8d_json.py", {"report_json": "string"}),
            "parse_eval": _stub_code(
                "parse_evaluation_json.py",
                {"evaluation_json": "string", "total_score": "string", "qualified": "string"},
            ),
            "compose": _stub_code("compose_llm_prompt.py", {"llm_user_prompt": "string"}),
            "prep_revision": _stub_code("prepare_revision_brief.py", {"revision_brief": "string"}),
            "update_state": _stub_code("agent_update_loop_state.py", {"agent_round": "string"}),
            "finalize": _stub_code("finalize_agent_output.py", {"report_json": "string"}),
        }
    build_d4_code = _compose_build_d4_code(keep_docstring=False)
    _write_dify_paste_file(_compose_build_d4_code(keep_docstring=True))
    return {
        "parse_bundle": _strip_module_docstring(PARSE_BUNDLE_CODE),
        "build_d4": build_d4_code,
        "parse": _strip_module_docstring(PARSE_CODE),
        "parse_eval": _strip_module_docstring(PARSE_EVAL_CODE),
        "compose": _strip_module_docstring(COMPOSE_PROMPT_CODE),
        "prep_revision": _strip_module_docstring(PREP_REVISION_CODE),
        "update_state": _strip_module_docstring(UPDATE_STATE_CODE),
        "finalize": _strip_module_docstring(FINALIZE_CODE),
    }


def _start_variables(*, with_agent_inputs: bool = False) -> list[dict[str, Any]]:
    variables: list[dict[str, Any]] = [
        {"label": "料号", "required": True, "type": "text-input", "variable": "part_no"},
        {"label": "异常说明", "required": True, "type": "paragraph", "variable": "abnormal_reason"},
    ]
    if with_agent_inputs:
        variables.extend(
            [
                {"label": "智能体轮次", "required": False, "type": "number", "variable": "agent_round", "default": "1"},
                {"label": "最大轮次", "required": False, "type": "number", "variable": "max_agent_rounds", "default": "5"},
                {"label": "修订指令", "required": False, "type": "paragraph", "variable": "revision_brief", "default": ""},
                {"label": "上一轮报告 JSON", "required": False, "type": "paragraph", "variable": "previous_report_json", "default": ""},
            ]
        )
    return variables


def _compose_variables() -> list[dict[str, Any]]:
    return [
        {"value_selector": [ID_START, "part_no"], "value_type": "string", "variable": "part_no"},
        {"value_selector": [ID_START, "abnormal_reason"], "value_type": "string", "variable": "abnormal_reason"},
        {"value_selector": [ID_START, "agent_round"], "value_type": "number", "variable": "agent_round"},
        {"value_selector": [ID_START, "max_agent_rounds"], "value_type": "number", "variable": "max_agent_rounds"},
        {"value_selector": [ID_START, "revision_brief"], "value_type": "string", "variable": "revision_brief"},
        {"value_selector": [ID_START, "previous_report_json"], "value_type": "string", "variable": "previous_report_json"},
        {"value_selector": [ID_PARSE_BUNDLE, "mes_context_json"], "value_type": "string", "variable": "mes_context_json"},
        {"value_selector": [ID_BUILD_D4, "d4_context_json"], "value_type": "string", "variable": "d4_context_json"},
        {"value_selector": [ID_BUILD_D4, "report_skeleton_json"], "value_type": "string", "variable": "report_skeleton_json"},
    ]


def _linear_graph_nodes(codes: dict[str, str], eval_user_prompt: str) -> list[dict[str, Any]]:
    return [
        _node_shell(
            ID_START,
            {
                "selected": False,
                "title": "开始",
                "type": "start",
                "variables": _start_variables(with_agent_inputs=True),
            },
            80,
            280,
            height=160,
        ),
        _http_node_data(
            node_id=ID_HTTP_BUNDLE,
            title="HTTP data-bundle",
            url=BUNDLE_HTTP_URL,
            params=BUNDLE_HTTP_PARAMS,
            headers=BUNDLE_HTTP_HEADERS,
            x=380,
            y=280,
        ),
        _code_node(
            ID_PARSE_BUNDLE,
            "解析 data-bundle + D1/D2/D3",
            codes["parse_bundle"],
            {
                "problem_summary": {"children": None, "type": "string"},
                "mes_context": {"children": None, "type": "object"},
                "mes_context_json": {"children": None, "type": "string"},
                "message": {"children": None, "type": "string"},
            },
            [
                {"value_selector": [ID_HTTP_BUNDLE, "body"], "value_type": "string", "variable": "bundle_body"},
                {"value_selector": [ID_START, "part_no"], "value_type": "string", "variable": "part_no"},
                {"value_selector": [ID_START, "abnormal_reason"], "value_type": "string", "variable": "abnormal_reason"},
            ],
            680,
            280,
        ),
        _code_node(
            ID_BUILD_D4,
            "构建 D4 上下文",
            codes["build_d4"],
            {
                "d4_context": {"children": None, "type": "object"},
                "d4_context_json": {"children": None, "type": "string"},
                "report_skeleton_json": {"children": None, "type": "string"},
                "message": {"children": None, "type": "string"},
            },
            [
                {"value_selector": [ID_PARSE_BUNDLE, "mes_context"], "value_type": "object", "variable": "mes_context"},
                {"value_selector": [ID_START, "part_no"], "value_type": "string", "variable": "part_no"},
                {"value_selector": [ID_START, "abnormal_reason"], "value_type": "string", "variable": "abnormal_reason"},
            ],
            980,
            280,
        ),
        _code_node(
            ID_COMPOSE_PROMPT,
            "compose LLM prompt",
            codes["compose"],
            {"llm_user_prompt": {"children": None, "type": "string"}, "message": {"children": None, "type": "string"}},
            _compose_variables(),
            1180,
            280,
        ),
        _node_shell(
            ID_GEN_ALL,
            _llm_node_data(
                title="生成 D4-D8",
                system_text=SYSTEM_PROMPT,
                user_text=f"{{{{#{ID_COMPOSE_PROMPT}.llm_user_prompt#}}}}",
                system_id="a1000001-0000-4000-8000-000000000001",
                user_id="a1000001-0000-4000-8000-000000000002",
                temperature=0.3,
            ),
            1380,
            280,
            height=88,
        ),
        _code_node(
            ID_PARSE,
            "解析 JSON",
            codes["parse"],
            {"report_json": {"children": None, "type": "string"}, "message": {"children": None, "type": "string"}},
            [
                {"value_selector": [ID_GEN_ALL, "text"], "value_type": "string", "variable": "llm_output"},
                {"value_selector": [ID_PARSE_BUNDLE, "mes_context"], "value_type": "object", "variable": "mes_context"},
                {"value_selector": [ID_BUILD_D4, "d4_context"], "value_type": "object", "variable": "d4_context"},
                {"value_selector": [ID_START, "agent_round"], "value_type": "number", "variable": "agent_round"},
            ],
            1580,
            280,
        ),
        _node_shell(
            ID_EVAL_LLM,
            _llm_node_data(
                title="LLM 专业评估",
                system_text=EVAL_SYSTEM_PROMPT,
                user_text=eval_user_prompt,
                system_id="a1000001-0000-4000-8000-000000000010",
                user_id="a1000001-0000-4000-8000-000000000011",
                temperature=0.2,
            ),
            1780,
            280,
            height=88,
        ),
        _code_node(
            ID_PARSE_EVAL,
            "解析评估 JSON",
            codes["parse_eval"],
            {
                "evaluation_json": {"children": None, "type": "string"},
                "total_score": {"children": None, "type": "string"},
                "qualified": {"children": None, "type": "string"},
                "message": {"children": None, "type": "string"},
            },
            [
                {"value_selector": [ID_EVAL_LLM, "text"], "value_type": "string", "variable": "llm_output"},
                {"value_selector": [ID_PARSE, "report_json"], "value_type": "string", "variable": "report_json"},
            ],
            1980,
            280,
        ),
        _node_shell(
            ID_END,
            {
                "outputs": [
                    {"variable": "report_json", "value_selector": [ID_PARSE, "report_json"]},
                    {"variable": "message", "value_selector": [ID_PARSE, "message"]},
                    {"variable": "evaluation_json", "value_selector": [ID_PARSE_EVAL, "evaluation_json"]},
                    {"variable": "total_score", "value_selector": [ID_PARSE_EVAL, "total_score"]},
                    {"variable": "qualified", "value_selector": [ID_PARSE_EVAL, "qualified"]},
                    {"variable": "evaluation_message", "value_selector": [ID_PARSE_EVAL, "message"]},
                ],
                "selected": False,
                "title": "结束",
                "type": "end",
            },
            2180,
            280,
            height=116,
        ),
    ]


def _linear_edges() -> list[dict[str, Any]]:
    return [
        _edge(ID_START, ID_HTTP_BUNDLE, "start", "http-request"),
        _edge(ID_HTTP_BUNDLE, ID_PARSE_BUNDLE, "http-request", "code"),
        _edge(ID_PARSE_BUNDLE, ID_BUILD_D4, "code", "code"),
        _edge(ID_BUILD_D4, ID_COMPOSE_PROMPT, "code", "code"),
        _edge(ID_COMPOSE_PROMPT, ID_GEN_ALL, "code", "llm"),
        _edge(ID_GEN_ALL, ID_PARSE, "llm", "code"),
        _edge(ID_PARSE, ID_EVAL_LLM, "code", "llm"),
        _edge(ID_EVAL_LLM, ID_PARSE_EVAL, "llm", "code"),
        _edge(ID_PARSE_EVAL, ID_END, "code", "end"),
    ]


def build_linear(*, slim: bool = False) -> str:
    """单轮线性工作流。slim=True 时代码为占位符，专用于 Dify 导入（~20KB）。"""
    codes = _load_codes(slim=slim)
    eval_user_prompt = EVAL_USER_PROMPT.replace("{{part_no}}", f"{{{{#{ID_START}.part_no#}}}}")
    eval_user_prompt = eval_user_prompt.replace("{{abnormal_reason}}", f"{{{{#{ID_START}.abnormal_reason#}}}}")
    eval_user_prompt = eval_user_prompt.replace(
        "{{mes_context_json}}", f"{{{{#{ID_PARSE_BUNDLE}.mes_context_json#}}}}"
    )
    eval_user_prompt = eval_user_prompt.replace("{{report_json}}", f"{{{{#{ID_PARSE}.report_json#}}}}")

    desc = (
        "料号+异常 → MES → 单轮生成+评估（导入骨架，代码节点为 STUB，导入后粘贴 .py）"
        if slim
        else "料号+异常 → MES → 单轮生成+评估（稳定导入版，无 Loop）"
    )
    name = "PCB 8D 报告生成器（导入骨架）" if slim else "PCB 8D 报告生成器"

    doc = {
        **_app_meta(desc, name=name),
        "workflow": _workflow_wrapper(
            {
                "edges": _linear_edges(),
                "nodes": _linear_graph_nodes(codes, eval_user_prompt),
            }
        ),
    }
    return _dump_yaml(doc)


def build_loop(*, slim: bool = False) -> str:
    """Loop 智能体版 — 需 Dify ≥ 1.9 且支持 Loop/Assigner 节点。slim=True 为导入骨架。"""
    codes = _load_codes(slim=slim)
    eval_user_prompt = EVAL_USER_PROMPT.replace("{{part_no}}", f"{{{{#{ID_START}.part_no#}}}}")
    eval_user_prompt = eval_user_prompt.replace("{{abnormal_reason}}", f"{{{{#{ID_START}.abnormal_reason#}}}}")
    eval_user_prompt = eval_user_prompt.replace(
        "{{mes_context_json}}", f"{{{{#{ID_PARSE_BUNDLE}.mes_context_json#}}}}"
    )
    eval_user_prompt = eval_user_prompt.replace("{{report_json}}", f"{{{{#{ID_PARSE}.report_json#}}}}")

    # ── Loop 内节点 ─────────────────────────────────────────────────
    loop_nodes: list[dict[str, Any]] = [
        _loop_inner_shell(
            ID_LOOP_START,
            {"selected": False, "title": "", "type": "loop-start", "isLoopStart": True},
            40,
            80,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
            height=48,
            width=44,
        ),
        _code_node(
            ID_COMPOSE_PROMPT,
            "compose LLM prompt（首轮/修订）",
            codes["compose"],
            {
                "llm_user_prompt": {"children": None, "type": "string"},
                "message": {"children": None, "type": "string"},
            },
            [
                {"value_selector": [ID_LOOP, "agent_round"], "value_type": "number", "variable": "agent_round"},
                {"value_selector": [ID_LOOP, "revision_brief"], "value_type": "string", "variable": "revision_brief"},
                {"value_selector": [ID_START, "part_no"], "value_type": "string", "variable": "part_no"},
                {"value_selector": [ID_START, "abnormal_reason"], "value_type": "string", "variable": "abnormal_reason"},
                {"value_selector": [ID_START, "max_agent_rounds"], "value_type": "number", "variable": "max_agent_rounds"},
                {"value_selector": [ID_PARSE_BUNDLE, "mes_context_json"], "value_type": "string", "variable": "mes_context_json"},
                {"value_selector": [ID_BUILD_D4, "d4_context_json"], "value_type": "string", "variable": "d4_context_json"},
                {"value_selector": [ID_BUILD_D4, "report_skeleton_json"], "value_type": "string", "variable": "report_skeleton_json"},
                {"value_selector": [ID_LOOP, "previous_report_json"], "value_type": "string", "variable": "previous_report_json"},
                {"value_selector": [ID_LOOP, "report_json"], "value_type": "string", "variable": "report_json"},
            ],
            120,
            60,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
        ),
        _loop_inner_shell(
            ID_GEN_ALL,
            _llm_node_data(
                title="生成 D4-D8",
                system_text=SYSTEM_PROMPT,
                user_text=f"{{{{#{ID_COMPOSE_PROMPT}.llm_user_prompt#}}}}",
                system_id="a1000001-0000-4000-8000-000000000001",
                user_id="a1000001-0000-4000-8000-000000000002",
                temperature=0.3,
            ),
            320,
            60,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
            height=88,
        ),
        _code_node(
            ID_PARSE,
            "解析 JSON",
            codes["parse"],
            {"report_json": {"children": None, "type": "string"}, "message": {"children": None, "type": "string"}},
            [
                {"value_selector": [ID_GEN_ALL, "text"], "value_type": "string", "variable": "llm_output"},
                {"value_selector": [ID_PARSE_BUNDLE, "mes_context"], "value_type": "object", "variable": "mes_context"},
                {"value_selector": [ID_BUILD_D4, "d4_context"], "value_type": "object", "variable": "d4_context"},
                {"value_selector": [ID_LOOP, "agent_round"], "value_type": "number", "variable": "agent_round"},
                {"value_selector": [ID_LOOP, "previous_report_json"], "value_type": "string", "variable": "previous_report_json"},
                {"value_selector": [ID_LOOP, "revision_brief"], "value_type": "string", "variable": "revision_brief"},
            ],
            520,
            60,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
        ),
        _loop_inner_shell(
            ID_EVAL_LLM,
            _llm_node_data(
                title="LLM 专业评估",
                system_text=EVAL_SYSTEM_PROMPT,
                user_text=eval_user_prompt,
                system_id="a1000001-0000-4000-8000-000000000010",
                user_id="a1000001-0000-4000-8000-000000000011",
                temperature=0.2,
            ),
            720,
            60,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
            height=88,
        ),
        _code_node(
            ID_PARSE_EVAL,
            "解析评估 JSON",
            codes["parse_eval"],
            {
                "evaluation_json": {"children": None, "type": "string"},
                "total_score": {"children": None, "type": "string"},
                "qualified": {"children": None, "type": "string"},
                "message": {"children": None, "type": "string"},
            },
            [
                {"value_selector": [ID_EVAL_LLM, "text"], "value_type": "string", "variable": "llm_output"},
                {"value_selector": [ID_PARSE, "report_json"], "value_type": "string", "variable": "report_json"},
            ],
            920,
            60,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
        ),
        _code_node(
            ID_PREP_REVISION,
            "prepare revision brief",
            codes["prep_revision"],
            {
                "revision_brief": {"children": None, "type": "string"},
                "should_continue": {"children": None, "type": "string"},
                "agent_round_next": {"children": None, "type": "string"},
                "message": {"children": None, "type": "string"},
            },
            [
                {"value_selector": [ID_PARSE_EVAL, "evaluation_json"], "value_type": "string", "variable": "evaluation_json"},
                {"value_selector": [ID_PARSE_EVAL, "total_score"], "value_type": "string", "variable": "total_score"},
                {"value_selector": [ID_PARSE_EVAL, "qualified"], "value_type": "string", "variable": "qualified"},
                {"value_selector": [ID_LOOP, "agent_round"], "value_type": "number", "variable": "agent_round"},
                {"value_selector": [ID_START, "max_agent_rounds"], "value_type": "number", "variable": "max_agent_rounds"},
                {"value_selector": [ID_PARSE, "report_json"], "value_type": "string", "variable": "previous_report_json"},
            ],
            1120,
            60,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
        ),
        _code_node(
            ID_UPDATE_STATE,
            "update loop state",
            codes["update_state"],
            {label: {"children": None, "type": "string"} for label in LOOP_VAR_LABELS},
            [
                {"value_selector": [ID_PARSE, "report_json"], "value_type": "string", "variable": "report_json"},
                {"value_selector": [ID_PARSE_EVAL, "evaluation_json"], "value_type": "string", "variable": "evaluation_json"},
                {"value_selector": [ID_PARSE_EVAL, "total_score"], "value_type": "string", "variable": "total_score"},
                {"value_selector": [ID_PARSE_EVAL, "qualified"], "value_type": "string", "variable": "qualified"},
                {"value_selector": [ID_PARSE, "message"], "value_type": "string", "variable": "parse_message"},
                {"value_selector": [ID_PREP_REVISION, "agent_round_next"], "value_type": "string", "variable": "agent_round_next"},
                {"value_selector": [ID_PREP_REVISION, "revision_brief"], "value_type": "string", "variable": "revision_brief"},
                {"value_selector": [ID_PREP_REVISION, "should_continue"], "value_type": "string", "variable": "should_continue"},
                {"value_selector": [ID_LOOP, "previous_report_json"], "value_type": "string", "variable": "previous_report_json"},
            ],
            1320,
            60,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
        ),
        _loop_inner_shell(
            ID_ASSIGN,
            _ensure_node_desc(
                {
                    "items": _assigner_items(),
                    "selected": False,
                    "title": "写回 Loop 变量",
                    "type": "assigner",
                    "version": "2",
                }
            ),
            1520,
            60,
            parent_id=ID_LOOP,
            loop_id=ID_LOOP,
            height=88,
        ),
    ]

    loop_edges = [
        _edge(ID_LOOP_START, ID_COMPOSE_PROMPT, "loop-start", "code", is_in_loop=True, loop_id=ID_LOOP),
        _edge(ID_COMPOSE_PROMPT, ID_GEN_ALL, "code", "llm", is_in_loop=True, loop_id=ID_LOOP),
        _edge(ID_GEN_ALL, ID_PARSE, "llm", "code", is_in_loop=True, loop_id=ID_LOOP),
        _edge(ID_PARSE, ID_EVAL_LLM, "code", "llm", is_in_loop=True, loop_id=ID_LOOP),
        _edge(ID_EVAL_LLM, ID_PARSE_EVAL, "llm", "code", is_in_loop=True, loop_id=ID_LOOP),
        _edge(ID_PARSE_EVAL, ID_PREP_REVISION, "code", "code", is_in_loop=True, loop_id=ID_LOOP),
        _edge(ID_PREP_REVISION, ID_UPDATE_STATE, "code", "code", is_in_loop=True, loop_id=ID_LOOP),
        _edge(ID_UPDATE_STATE, ID_ASSIGN, "code", "assigner", is_in_loop=True, loop_id=ID_LOOP),
    ]

    desc = (
        "Loop 智能体骨架（STUB 代码）→ 导入后粘贴 .py，再在 UI 补全 Loop 内节点"
        if slim
        else "料号+异常 → MES → Loop 智能体（生成→评估→修订）→ 仅合格输出 report_json"
    )
    name = "PCB 8D 报告生成器（Loop 骨架）" if slim else "PCB 8D 报告生成器"

    doc: dict[str, Any] = {
        **_app_meta(desc, name=name),
        "workflow": _workflow_wrapper(
            {
                "edges": [
                    _edge(ID_START, ID_HTTP_BUNDLE, "start", "http-request"),
                    _edge(ID_HTTP_BUNDLE, ID_PARSE_BUNDLE, "http-request", "code"),
                    _edge(ID_PARSE_BUNDLE, ID_BUILD_D4, "code", "code"),
                    _edge(ID_BUILD_D4, ID_LOOP, "code", "loop"),
                    _edge(ID_LOOP, ID_FINALIZE, "loop", "code"),
                    _edge(ID_FINALIZE, ID_END, "code", "end"),
                    *loop_edges,
                ],
                "nodes": [
                    _node_shell(
                        ID_START,
                        {
                            "selected": False,
                            "title": "开始",
                            "type": "start",
                            "variables": [
                                {"label": "料号", "required": True, "type": "text-input", "variable": "part_no"},
                                {
                                    "label": "异常说明",
                                    "required": True,
                                    "type": "paragraph",
                                    "variable": "abnormal_reason",
                                },
                                {
                                    "label": "最大智能体轮次",
                                    "required": False,
                                    "type": "number",
                                    "variable": "max_agent_rounds",
                                    "default": "5",
                                },
                            ],
                        },
                        80,
                        280,
                        height=140,
                    ),
                    _http_node_data(
                        node_id=ID_HTTP_BUNDLE,
                        title="HTTP data-bundle",
                        url=BUNDLE_HTTP_URL,
                        params=BUNDLE_HTTP_PARAMS,
                        headers=BUNDLE_HTTP_HEADERS,
                        x=380,
                        y=280,
                    ),
                    _code_node(
                        ID_PARSE_BUNDLE,
                        "解析 data-bundle + D1/D2/D3",
                        codes["parse_bundle"],
                        {
                            "problem_summary": {"children": None, "type": "string"},
                            "mes_context": {"children": None, "type": "object"},
                            "mes_context_json": {"children": None, "type": "string"},
                            "message": {"children": None, "type": "string"},
                        },
                        [
                            {"value_selector": [ID_HTTP_BUNDLE, "body"], "value_type": "string", "variable": "bundle_body"},
                            {"value_selector": [ID_START, "part_no"], "value_type": "string", "variable": "part_no"},
                            {"value_selector": [ID_START, "abnormal_reason"], "value_type": "string", "variable": "abnormal_reason"},
                        ],
                        680,
                        280,
                    ),
                    _code_node(
                        ID_BUILD_D4,
                        "构建 D4 上下文",
                        codes["build_d4"],
                        {
                            "d4_context": {"children": None, "type": "object"},
                            "d4_context_json": {"children": None, "type": "string"},
                            "report_skeleton_json": {"children": None, "type": "string"},
                            "message": {"children": None, "type": "string"},
                        },
                        [
                            {"value_selector": [ID_PARSE_BUNDLE, "mes_context"], "value_type": "object", "variable": "mes_context"},
                            {"value_selector": [ID_START, "part_no"], "value_type": "string", "variable": "part_no"},
                            {"value_selector": [ID_START, "abnormal_reason"], "value_type": "string", "variable": "abnormal_reason"},
                        ],
                        980,
                        280,
                    ),
                    _node_shell(
                        ID_LOOP,
                        _loop_node_data(
                            title="智能体 Loop（生成→评估→修订）",
                            start_node_id=ID_LOOP_START,
                            loop_count=5,
                            break_variable_selector=[ID_LOOP, "qualified"],
                            break_value="合格",
                        ),
                        1280,
                        200,
                        height=280,
                        width=1680,
                        z_index=1,
                    ),
                    *loop_nodes,
                    _code_node(
                        ID_FINALIZE,
                        "finalize（仅合格出报告）",
                        codes["finalize"],
                        {
                            "report_json": {"children": None, "type": "string"},
                            "message": {"children": None, "type": "string"},
                            "evaluation_json": {"children": None, "type": "string"},
                            "total_score": {"children": None, "type": "string"},
                            "qualified": {"children": None, "type": "string"},
                            "evaluation_message": {"children": None, "type": "string"},
                            "agent_iterations": {"children": None, "type": "string"},
                        },
                        [
                            {"value_selector": [ID_LOOP, "qualified"], "value_type": "string", "variable": "qualified"},
                            {"value_selector": [ID_LOOP, "report_json"], "value_type": "string", "variable": "report_json"},
                            {"value_selector": [ID_LOOP, "total_score"], "value_type": "string", "variable": "total_score"},
                            {"value_selector": [ID_LOOP, "evaluation_json"], "value_type": "string", "variable": "evaluation_json"},
                            {"value_selector": [ID_LOOP, "parse_message"], "value_type": "string", "variable": "parse_message"},
                            {"value_selector": [ID_LOOP, "agent_round"], "value_type": "number", "variable": "agent_round"},
                            {"value_selector": [ID_START, "max_agent_rounds"], "value_type": "number", "variable": "max_agent_rounds"},
                        ],
                        3000,
                        280,
                    ),
                    _node_shell(
                        ID_END,
                        {
                            "outputs": [
                                {"variable": "report_json", "value_selector": [ID_FINALIZE, "report_json"]},
                                {"variable": "message", "value_selector": [ID_FINALIZE, "message"]},
                                {"variable": "evaluation_json", "value_selector": [ID_FINALIZE, "evaluation_json"]},
                                {"variable": "total_score", "value_selector": [ID_FINALIZE, "total_score"]},
                                {"variable": "qualified", "value_selector": [ID_FINALIZE, "qualified"]},
                                {"variable": "evaluation_message", "value_selector": [ID_FINALIZE, "evaluation_message"]},
                                {"variable": "agent_iterations", "value_selector": [ID_FINALIZE, "agent_iterations"]},
                            ],
                            "selected": False,
                            "title": "结束",
                            "type": "end",
                        },
                        3300,
                        280,
                        height=116,
                    ),
                ],
            }
        ),
    }

    return _dump_yaml(doc)


def main() -> None:
    import_path = ROOT / "dify/workflows/8d_report_generator_import.yml"
    loop_import_path = ROOT / "dify/workflows/8d_report_generator_loop_import.yml"
    linear_path = ROOT / "dify/workflows/8d_report_generator.yml"
    loop_path = ROOT / "dify/workflows/8d_report_generator_loop.yml"
    import_yaml = build_linear(slim=True)
    loop_import_yaml = build_loop(slim=True)
    linear = build_linear(slim=False)
    loop = build_loop(slim=False)
    import_path.write_text(import_yaml, encoding="utf-8")
    loop_import_path.write_text(loop_import_yaml, encoding="utf-8")
    linear_path.write_text(linear, encoding="utf-8")
    loop_path.write_text(loop, encoding="utf-8")
    paste = ROOT / "dify/code_nodes/build_d4_context.dify.py"
    print(f"Wrote {import_path} ({len(import_yaml)} bytes)       ← ★ 导入这个")
    print(f"Wrote {linear_path} ({len(linear)} bytes)            ← 单轮全量（含 agent 入参）")
    print(f"Wrote {loop_import_path} ({len(loop_import_yaml)} bytes)  ← Loop 骨架导入（粘贴代码后对照绑定单）")
    print(f"Wrote {loop_path} ({len(loop)} bytes)                ← Loop 全量 DSL（对照绑定，勿盲目全量导入）")
    print(f"Wrote {paste} ({paste.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
