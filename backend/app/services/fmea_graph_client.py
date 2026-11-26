"""PCB 不良缺陷知识图谱客户端（http://175.178.238.31/ · PCB FMEA Graph API）。

对接：
  GET /api/graph/defects
  GET /api/defect/query?name=
  GET /api/process/query?name=
  GET /api/graph/subgraph?name=&type=
  GET /api/entity/detail?name=&type=
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

_TOKEN_SPLIT = re.compile(r"[\s,，、/;；|+\-—_（）()【】\[\]]+")

# 常见 8D 异常描述 / 短语 → 图谱缺陷名（精确优先）
_ALIAS: dict[str, str] = {
    "钉床压伤": "压伤板面",
    "钉床压伤icpad": "压伤板面",
    "压伤": "压伤板面",
    "pad位偏移": "偏位",
    "pad偏移": "偏位",
    "bga偏位": "偏位",
    "对偏位": "对偏位",
    # 钻孔孔位类（禁止泛匹配「偏位」→阻焊/图形话术）
    "钻孔偏位": "孔位精度超差",
    "孔位偏位": "孔位精度超差",
    "孔位超差": "孔位精度超差",
    "孔位不准": "孔位精度超差",
    "孔到孔间距": "孔位精度超差",
    "孔位精度超差": "孔位精度超差",
    "孔偏": "孔位精度超差",

    "周期错误": "周期错误",
    "漏锣": "漏锣",
    "槽孔漏锣": "漏锣",
    "显影不净": "显影不净",
    "菲林印": "菲林印",
    "刮伤": "刮伤",
    "刮花": "刮花",
    "阻焊断桥": "阻焊断桥",
    "断阻焊桥": "断阻焊桥",
    "阻焊入孔": "阻焊入孔",
    # 蚀刻 / 线路类（缺口=过蚀，禁止误配欠蚀残铜）
    "线路缺口": "蚀刻过度",
    "缺口": "蚀刻过度",
    "过蚀": "蚀刻过度",
    "蚀刻过度": "蚀刻过度",
    "蚀刻过蚀": "蚀刻过度",
    "线细": "蚀刻过度",
    "线路开路": "开路",
    "开路": "开路",
    "蚀刻开路": "开路",
    "蚀刻不净": "蚀刻不净",
    "残铜": "蚀刻不净",
    "欠蚀": "蚀刻不净",
}

# 从长异常说明中抽取可匹配短语（按优先级）
_PHRASE_PRIORITY: tuple[str, ...] = (
    "线路缺口",
    "蚀刻过度",
    "蚀刻不净",
    "线路开路",
    "钻孔偏位",
    "孔位精度超差",
    "孔到孔间距",
    "孔位超差",
    "钉床压伤",
    "显影不净",
    "阻焊断桥",
    "阻焊入孔",
    "过蚀",
    "开路",
    "残铜",
    "欠蚀",
    "线细",
    "缺口",
)

_MIN_ACCEPT_SCORE = 0.65


@dataclass
class FmeaGraphHit:
    matched_name: str
    score: float
    query: str
    payload: dict[str, Any] = field(default_factory=dict)
    candidates: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.matched_name) and "error" not in self.payload


class FmeaGraphClient:
    def __init__(self) -> None:
        settings = get_settings()
        self.base_url = (settings.fmea_graph_base_url or "").rstrip("/")
        self.enabled = bool(settings.fmea_graph_enabled and self.base_url)
        self.timeout = settings.fmea_graph_timeout_seconds
        self._defect_cache: list[str] | None = None
        self._defect_cache_at: float = 0.0
        self._cache_ttl = 600.0

    def health(self) -> dict[str, Any]:
        if not self.base_url:
            return {"ok": False, "error": "未配置 FMEA_GRAPH_BASE_URL"}
        try:
            with httpx.Client(timeout=min(self.timeout, 10)) as client:
                resp = client.get(f"{self.base_url}/health")
            # 不回传上游 body / 异常串，避免经 API 泄露内网细节
            return {"ok": resp.status_code == 200, "status_code": resp.status_code}
        except Exception as exc:
            logger.warning("fmea graph health failed: %s", type(exc).__name__)
            return {"ok": False, "error": "图谱不可达"}

    def list_defects(self, *, force: bool = False) -> list[str]:
        now = time.time()
        if (
            not force
            and self._defect_cache is not None
            and now - self._defect_cache_at < self._cache_ttl
        ):
            return self._defect_cache
        data = self._get_json("/api/graph/defects")
        raw = data.get("defects") if isinstance(data, dict) else None
        names = [str(x).strip() for x in (raw or []) if str(x).strip() and str(x).strip() != ","]
        self._defect_cache = names
        self._defect_cache_at = now
        return names

    def query_defect(self, name: str) -> dict[str, Any]:
        name = (name or "").strip()
        if not name:
            return {"error": "缺陷名为空"}
        return self._get_json("/api/defect/query", params={"name": name})

    def query_process(self, name: str) -> dict[str, Any]:
        name = (name or "").strip()
        if not name:
            return {"error": "工序名为空"}
        return self._get_json("/api/process/query", params={"name": name})

    def subgraph(self, name: str, node_type: str = "Defect") -> dict[str, Any]:
        return self._get_json(
            "/api/graph/subgraph",
            params={"name": name, "type": node_type or "Defect"},
        )

    def entity_detail(self, name: str, node_type: str) -> dict[str, Any]:
        return self._get_json(
            "/api/entity/detail",
            params={"name": name, "type": node_type},
        )

    @staticmethod
    def _extract_phrases(query: str) -> list[str]:
        """长异常说明拆成短语，优先命中图谱缺陷名。"""
        q = (query or "").strip()
        if not q:
            return []
        phrases: list[str] = []
        for p in _PHRASE_PRIORITY:
            if p in q and p not in phrases:
                phrases.append(p)
        # 别名键出现在原文中
        for key in _ALIAS:
            if key and key in q and key not in phrases:
                phrases.append(key)
        phrases.append(q)
        return phrases

    def resolve(
        self,
        abnormal_reason: str,
        *,
        top_k: int = 5,
        process: str = "",
    ) -> FmeaGraphHit:
        """按异常描述模糊匹配图谱缺陷并拉取 query 结果。

        策略：短语别名 → 分词打分；拒绝弱 bigram 误配（如「中和不良」）。
        """
        query = (abnormal_reason or "").strip()
        if not query:
            return FmeaGraphHit(matched_name="", score=0.0, query="", payload={"error": "空查询"})
        if not self.enabled:
            return FmeaGraphHit(
                matched_name="",
                score=0.0,
                query=query,
                payload={"error": "FMEA 图谱未启用"},
            )

        # 缺口/过蚀优先于残铜类；若同时出现「残铜/欠蚀」则走蚀刻不净
        prefer_over_etch = any(k in query for k in ("缺口", "过蚀", "蚀刻过度", "线细"))
        prefer_under_etch = any(k in query for k in ("残铜", "欠蚀", "蚀刻不净")) and not prefer_over_etch
        prefer_drill_offset = any(
            k in query for k in ("钻孔偏位", "孔位超差", "孔位精度", "孔到孔", "孔偏")
        ) or ("钻孔" in (process or "") and "偏位" in query)
        proc = (process or "").strip()
        # 工序词优先：钻孔偏位 → 偏好名称含「钻孔」/「孔位」的图谱节点，避免泛匹配「偏位」
        proc_keys = [
            k
            for k in ("钻孔", "孔位", "蚀刻", "阻焊", "沉铜", "图电", "压合", "成型")
            if k in (proc + query)
        ]

        merged: dict[str, dict[str, Any]] = {}
        for phrase in self._extract_phrases(query):
            alias = _ALIAS.get(phrase.lower()) or _ALIAS.get(phrase)
            if alias:
                prev = merged.get(alias)
                if not prev or float(prev.get("score") or 0) < 1.0:
                    merged[alias] = {"name": alias, "score": 1.0, "reason": f"alias:{phrase}"}
            for row in self._rank_defects(phrase, top_k=top_k):
                name = str(row.get("name") or "")
                if not name:
                    continue
                score = float(row.get("score") or 0)
                # 弱 bigram 不进入候选（易误配）
                if score < _MIN_ACCEPT_SCORE and str(row.get("reason") or "").startswith("bigram"):
                    continue
                # 名称含工序词时轻量加分（同 score 时更靠前）
                if proc_keys and any(k in name for k in proc_keys):
                    score = min(1.0, score + 0.08)
                prev = merged.get(name)
                if not prev or score > float(prev.get("score") or 0):
                    merged[name] = {
                        "name": name,
                        "score": score,
                        "reason": f"{row.get('reason')}|phrase:{phrase[:24]}",
                    }

        ranked = sorted(merged.values(), key=lambda x: (-float(x["score"]), len(str(x["name"]))))
        if prefer_over_etch:
            ranked.sort(
                key=lambda x: (
                    0 if x["name"] in ("蚀刻过度", "开路") else 1,
                    -float(x["score"]),
                    len(str(x["name"])),
                )
            )
        elif prefer_under_etch:
            ranked.sort(
                key=lambda x: (
                    0 if x["name"] == "蚀刻不净" else 1,
                    -float(x["score"]),
                    len(str(x["name"])),
                )
            )
        elif prefer_drill_offset:
            ranked.sort(
                key=lambda x: (
                    0 if x["name"] in ("孔位精度超差", "钻孔偏位", "孔偏") else 1,
                    -float(x["score"]),
                    -len(str(x["name"])),
                )
            )
        elif proc_keys:
            ranked.sort(
                key=lambda x: (
                    0 if any(k in str(x["name"]) for k in proc_keys) else 1,
                    -float(x["score"]),
                    -len(str(x["name"])),
                )
            )

        ranked = [r for r in ranked if float(r.get("score") or 0) >= _MIN_ACCEPT_SCORE][: max(1, top_k)]
        if not ranked:
            return FmeaGraphHit(
                matched_name="",
                score=0.0,
                query=query,
                payload={"error": f"未匹配到缺陷：{query}"},
                candidates=[],
            )

        best = ranked[0]
        payload = self.query_defect(best["name"])
        if isinstance(payload, dict) and payload.get("error"):
            for cand in ranked[1:3]:
                alt = self.query_defect(cand["name"])
                if isinstance(alt, dict) and not alt.get("error"):
                    best = cand
                    payload = alt
                    break

        return FmeaGraphHit(
            matched_name=str(best["name"]),
            score=float(best["score"]),
            query=query,
            payload=payload if isinstance(payload, dict) else {"raw": payload},
            candidates=ranked,
        )

    def to_similar_case(self, hit: FmeaGraphHit) -> dict[str, Any] | None:
        if not hit.ok:
            return None
        p = hit.payload
        causes = p.get("root_causes") if isinstance(p.get("root_causes"), list) else []
        measures = p.get("countermeasures") if isinstance(p.get("countermeasures"), list) else []
        processes = p.get("processes") if isinstance(p.get("processes"), list) else []
        root_bits: list[str] = []
        for c in causes[:4]:
            if isinstance(c, dict):
                cat = str(c.get("category") or "").strip()
                cause = str(c.get("cause") or "").strip()
                if cause:
                    root_bits.append(f"【{cat}】{cause}" if cat else cause)
        fix_bits: list[str] = []
        for m in measures[:4]:
            if isinstance(m, dict):
                measure = str(m.get("measure") or "").strip()
                standard = str(m.get("standard") or "").strip()
                if measure:
                    fix_bits.append(f"{measure}" + (f"（{standard}）" if standard else ""))
        direct = p.get("direct_solutions") if isinstance(p.get("direct_solutions"), list) else []
        for d in direct[:2]:
            t = str(d or "").strip()
            if t and t not in fix_bits:
                fix_bits.append(t)
        return {
            "source": "fmea_graph",
            "ref_id": f"KG:{hit.matched_name}",
            "part_no": "",
            "phenomenon": hit.matched_name,
            "occurrence_process": "、".join(str(x) for x in processes[:3] if x) or "",
            "root_cause_summary": "；".join(root_bits)[:240],
            "corrective_summary": "；".join(fix_bits)[:240],
            "match_reason": f"图谱匹配 score={hit.score:.2f} query={hit.query[:40]}",
            "complaint_date": "",
        }

    def to_brief_pack(self, hit: FmeaGraphHit) -> dict[str, Any]:
        case = self.to_similar_case(hit)
        return {
            "enabled": self.enabled,
            "matched": hit.ok,
            "query": hit.query,
            "matched_name": hit.matched_name,
            "score": hit.score,
            "candidates": hit.candidates[:5],
            "defect": hit.payload.get("defect") if hit.ok else "",
            "root_causes": hit.payload.get("root_causes") if hit.ok else [],
            "countermeasures": hit.payload.get("countermeasures") if hit.ok else [],
            "direct_solutions": hit.payload.get("direct_solutions") if hit.ok else [],
            "processes": hit.payload.get("processes") if hit.ok else [],
            "similar_case": case,
            "portal": self.base_url,
            "error": hit.payload.get("error") if not hit.ok else "",
        }

    def _rank_defects(self, query: str, *, top_k: int) -> list[dict[str, Any]]:
        names = self.list_defects()
        q = query.strip()
        q_low = q.lower()
        q_tokens = [t for t in _TOKEN_SPLIT.split(q) if len(t) >= 2]
        scored: list[dict[str, Any]] = []
        for name in names:
            n = name.strip()
            if not n:
                continue
            score = 0.0
            reason = ""
            if n == q or n.lower() == q_low:
                score, reason = 1.0, "exact"
            elif n in q or q in n:
                score = 0.92 if n in q else 0.88
                reason = "contain"
            else:
                hit_tokens = [t for t in q_tokens if t in n]
                if hit_tokens:
                    score = min(0.85, 0.45 + 0.15 * len(hit_tokens))
                    reason = "tokens:" + ",".join(hit_tokens[:3])
                else:
                    # 单字关键词弱匹配（压伤/偏位等）
                    for t in q_tokens:
                        if len(t) >= 2 and any(t[i : i + 2] in n for i in range(len(t) - 1)):
                            score = 0.55
                            reason = f"bigram:{t}"
                            break
            if score > 0:
                scored.append({"name": n, "score": round(score, 3), "reason": reason})
        scored.sort(key=lambda x: (-x["score"], len(x["name"])))
        return scored[: max(1, top_k)]

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.base_url:
            return {"error": "未配置 FMEA_GRAPH_BASE_URL"}
        url = f"{self.base_url}{path}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, params=params or {})
            if resp.status_code >= 400:
                return {"error": f"HTTP {resp.status_code}: {resp.text[:200]}"}
            data = resp.json()
            return data if isinstance(data, dict) else {"data": data}
        except Exception as exc:
            logger.warning("fmea graph request failed %s: %s", path, exc)
            return {"error": str(exc)}


@lru_cache
def get_fmea_graph_client() -> FmeaGraphClient:
    return FmeaGraphClient()


def enrich_mes_context_with_fmea_graph(mes_context: dict[str, Any]) -> dict[str, Any]:
    """就地增强 mes_context：写入 fmea_graph + similar_cases(source=fmea_graph)。"""
    ctx = dict(mes_context or {})
    client = get_fmea_graph_client()
    if not client.enabled:
        ctx["fmea_graph"] = {"enabled": False, "matched": False}
        return ctx

    abnormal = str(ctx.get("abnormal_reason") or ctx.get("problem_desc") or "").strip()
    process = str(ctx.get("process") or ctx.get("occurrence_process") or "").strip()
    hit = client.resolve(abnormal, process=process)
    pack = client.to_brief_pack(hit)
    ctx["fmea_graph"] = pack
    case = pack.get("similar_case")
    if case:
        existing = ctx.get("similar_cases")
        cases = list(existing) if isinstance(existing, list) else []
        # 去重同 ref_id
        cases = [c for c in cases if not (isinstance(c, dict) and c.get("ref_id") == case["ref_id"])]
        cases.insert(0, case)
        ctx["similar_cases"] = cases[:8]
        sources = list(ctx.get("data_sources") or [])
        if "fmea_graph" not in sources:
            sources.append("fmea_graph")
        ctx["data_sources"] = sources
    return ctx
