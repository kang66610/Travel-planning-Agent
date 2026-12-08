"""
eval.py — Agent 评估回归脚本

对 golden set（eval_golden.json）逐条运行 Agent，验证：
1. 工具选择正确性：expected_tools 是否全部命中、forbidden_tools 是否被误调
2. 回答质量：LLM judge 按 rubric 打分（1-5），可用 --no-judge 跳过（省钱快速模式）

注意：评估会真实调用天气/地图/LLM API，会消耗 API 额度。

用法：
    python eval.py                    # 全量 + judge
    python eval.py --no-judge         # 只验证工具选择，不做质量打分
    python eval.py --category 天气    # 只跑某个分类
    python eval.py --limit 3          # 只跑前 N 条
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

# Windows GBK 控制台兼容：避免 ✅/❌ 等字符打印崩溃
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from backend import db as user_db
from backend.agent.graph import agent_graph
from backend.agent.prompt import SYSTEM_PROMPT
from backend.config import MAX_ITERATIONS, MODEL_NAME
from backend.context import bind_user_context
from backend.llm import llm

GOLDEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_golden.json")
RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_results")

# 评估使用独立系统用户，避免污染真实用户记忆，并让定位/记忆类工具有上下文
user_db.init_db()
_EVAL_UID = user_db.ensure_system_user("eval")
bind_user_context(_EVAL_UID)

JUDGE_PROMPT = """你是一个严格的评估者。根据评估标准给 Agent 的回答打分（1-5 整数）。

用户问题: {query}
Agent 回答: {reply}
Agent 调用的工具: {tools}
评估标准: {rubric}

打分标准:
5 = 完全满足标准，数据准确无编造
4 = 基本满足，有小瑕疵
3 = 部分满足
2 = 明显偏离标准
1 = 完全不符合或编造数据

只输出一个数字（1-5），不要输出其他内容。"""


def run_case(case: dict, use_judge: bool) -> dict:
    """运行单条评估用例"""
    query = case["query"]
    started = time.time()
    bind_user_context(_EVAL_UID)

    messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=query)]
    config = {"recursion_limit": (MAX_ITERATIONS * 2) + 2}

    tools_called = []
    final_reply = ""
    error = None
    try:
        state = agent_graph.invoke({"messages": messages}, config=config)
        for msg in state["messages"]:
            if isinstance(msg, ToolMessage):
                tools_called.append(msg.name)
            elif getattr(msg, "tool_calls", None):
                for tc in msg.tool_calls:
                    name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", None)
                    if name and name not in tools_called:
                        tools_called.append(name)
            if getattr(msg, "type", None) == "ai" and msg.content:
                final_reply = msg.content
    except Exception as e:
        error = str(e)

    elapsed = time.time() - started

    # 工具选择验证（保持调用顺序去重）
    seen = set()
    tools_ordered = [t for t in tools_called if not (t in seen or seen.add(t))]
    expected = case.get("expected_tools", [])
    forbidden = case.get("forbidden_tools", [])
    missing = [t for t in expected if t not in tools_ordered]
    # expected_tools_any: 多组等价工具，命中其中任意一个即可（如 穿衣 可用 forecast/plan_multi_day_clothing）
    for group in case.get("expected_tools_any", []):
        if not any(t in tools_ordered for t in group):
            missing.append(f"{'/'.join(group)}")
    violated = [t for t in forbidden if t in tools_ordered]
    tool_pass = not missing and not violated and error is None

    # LLM judge
    judge_score = None
    if use_judge and final_reply:
        try:
            resp = llm.invoke(JUDGE_PROMPT.format(
                query=query, reply=final_reply[:1200],
                tools=", ".join(tools_ordered) or "无", rubric=case.get("rubric", "")))
            digits = "".join(ch for ch in resp.content.strip() if ch.isdigit())
            judge_score = int(digits[0]) if digits else None
        except Exception as e:
            print(f"  [judge] 打分失败: {e}")

    return {
        "id": case["id"], "category": case["category"], "query": query,
        "tools_called": tools_ordered, "expected_tools": expected,
        "missing_tools": missing, "forbidden_hit": violated,
        "tool_pass": tool_pass, "judge_score": judge_score,
        "reply_preview": final_reply[:200], "elapsed_s": round(elapsed, 1),
        "error": error,
    }


def main():
    parser = argparse.ArgumentParser(description="Agent 评估回归")
    parser.add_argument("--no-judge", action="store_true", help="跳过 LLM judge 打分")
    parser.add_argument("--category", type=str, default="", help="只跑指定分类")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条")
    args = parser.parse_args()

    with open(GOLDEN_FILE, "r", encoding="utf-8") as f:
        cases = json.load(f)
    if args.category:
        cases = [c for c in cases if c["category"] == args.category]
    if args.limit:
        cases = cases[: args.limit]
    if not cases:
        print("没有匹配的评估用例")
        return

    print(f"共 {len(cases)} 条用例，judge={'关' if args.no_judge else '开'}\n")

    results = []
    for case in cases:
        r = run_case(case, use_judge=not args.no_judge)
        results.append(r)
        mark = "✅" if r["tool_pass"] else "❌"
        score_str = f"judge={r['judge_score']}" if r["judge_score"] is not None else ""
        print(f"{mark} #{r['id']:>2} [{r['category']}] {r['query'][:24]:<26} "
              f"工具={','.join(r['tools_called']) or '无'} {score_str} ({r['elapsed_s']}s)")
        if r["missing_tools"]:
            print(f"      └ 缺少工具: {r['missing_tools']}")
        if r["forbidden_hit"]:
            print(f"      └ 误调工具: {r['forbidden_hit']}")
        if r["error"]:
            print(f"      └ 异常: {r['error'][:100]}")

    # 汇总
    total = len(results)
    passed = sum(1 for r in results if r["tool_pass"])
    scores = [r["judge_score"] for r in results if r["judge_score"] is not None]
    avg_score = sum(scores) / len(scores) if scores else None

    print("\n" + "=" * 50)
    print(f"工具选择通过率: {passed}/{total} ({passed / total * 100:.0f}%)")
    if avg_score is not None:
        print(f"judge 平均分: {avg_score:.2f}/5 (n={len(scores)})")

    os.makedirs(RESULTS_DIR, exist_ok=True)
    report = {
        "time": datetime.now().isoformat(),
        "model": MODEL_NAME,
        "tool_pass_rate": passed / total,
        "judge_avg": avg_score,
        "results": results,
    }
    report_path = os.path.join(RESULTS_DIR, f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"报告已保存: {report_path}")

    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
