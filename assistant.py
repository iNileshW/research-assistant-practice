"""The research assistant — PROVIDED, and runnable. This is the payoff: it wires the
governed MCP tools (server.py) and your contained run_analysis tool (analysis_tool.py)
into one agent, so you can ask a real question and watch it work.

    python assistant.py "Which two processing offices are most in need of extra staff
                         this quarter, and what is the evidence?"

It follows the Week 5 pattern — bind_tools plus a manual loop, no framework agent. The
lookup tools answer questions about specific records; the guidance resource supplies the
service standard; and run_analysis handles every aggregate the model has to compute. It
needs ANTHROPIC_API_KEY (set on the lab VM). You should not need to edit this file.
"""
import os, sys, asyncio, json
from fastmcp import Client
from analysis_tool import run_analysis

MODEL = "claude-sonnet-4-5"
SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.py")

# The caseload schema, so the model can write correct pandas against applications.csv.
SCHEMA = ("applications.csv columns: application_id, office, service_type, "
          "submitted_date (YYYY-MM-DD), decided_date (YYYY-MM-DD, blank if still open), "
          "status (in_examination|approved|rejected|withdrawn), fraud_flag (yes|no).")

RUN_ANALYSIS_SPEC = {
    "name": "run_analysis",
    "description": (
        "Compute an aggregate over the WHOLE caseload by writing Python (pandas is "
        "available). The file 'applications.csv' is in the working directory. " + SCHEMA +
        " Your code MUST print the result. Runs in a locked-down sandbox: no network, "
        "capped CPU and memory. Use this for medians, counts, rates and backlogs — "
        "anything the lookup tools cannot answer directly."),
    "input_schema": {"type": "object",
                     "properties": {"code": {"type": "string",
                                             "description": "Python to run; print the answer."}},
                     "required": ["code"]},
}

SYSTEM = (
    "You are a research assistant over HM Passport Office casework. Answer with evidence. "
    "Use the lookup tools for specific applications; use run_analysis to COMPUTE any "
    "aggregate (medians, counts, backlogs, rates) — never estimate one yourself. Cite the "
    "service standard from the guidance below where it is relevant, and state the figures "
    "you computed.\n\nGUIDANCE:\n{guidance}")


def data_of(result):
    "Plain-Python tool output, independent of the FastMCP version (structured content)."
    sc = getattr(result, "structured_content", None)
    if sc is None:
        sc = getattr(result, "structuredContent", None)
    if sc is None:
        sc = json.loads(result.content[0].text) if result.content else None
    if isinstance(sc, dict) and list(sc.keys()) == ["result"]:
        sc = sc["result"]
    return sc


async def ask(question: str):
    from langchain_anthropic import ChatAnthropic
    from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage

    async with Client(SERVER) as client:
        mcp_specs = [{"name": t.name, "description": t.description or "",
                      "input_schema": t.inputSchema} for t in await client.list_tools()]
        # A resource is application-controlled: the host reads it and supplies it as context.
        guidance = (await client.read_resource("guidance://passport/processing"))[0].text

        model = ChatAnthropic(model=MODEL, temperature=0).bind_tools(mcp_specs + [RUN_ANALYSIS_SPEC])
        msgs = [SystemMessage(SYSTEM.format(guidance=guidance)), HumanMessage(question)]

        for _ in range(12):
            ai = await model.ainvoke(msgs); msgs.append(ai)
            if not ai.tool_calls:
                return ai.content
            for tc in ai.tool_calls:
                name, args = tc["name"], tc["args"]
                if name == "run_analysis":
                    r = run_analysis(args["code"])
                    print(f"  · run_analysis  [{r['tier']}]  ->  {r['stdout'][:70] or r['stderr'][:70]}")
                    out = r["stdout"] or f"ERROR: {r['stderr']}"
                else:
                    print(f"  · {name}({args})")
                    out = data_of(await client.call_tool(name, args))
                msgs.append(ToolMessage(str(out), tool_call_id=tc["id"]))
        return msgs[-1].content


if __name__ == "__main__":
    question = " ".join(sys.argv[1:]) or (
        "Which two processing offices are most in need of extra staff this quarter, "
        "and what is the evidence?")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY to run the assistant (it is set on the lab VM).")
    print(f"Q: {question}\n")
    answer = asyncio.run(ask(question))
    print(f"\nA: {answer}")
