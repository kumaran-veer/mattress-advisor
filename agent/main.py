"""LLM agent with an MCP retrieval tool and optional no-RAG baseline.

Examples:
  python -m agent.main "What helps side sleepers with shoulder pressure?" --trace evidence/side.json
  python -m agent.main "What helps side sleepers with shoulder pressure?" --no-rag
"""
import argparse
import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from openai import AsyncOpenAI
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from agent.prompts import SYSTEM_PROMPT, BASELINE_PROMPT

load_dotenv()


def _tool_text(result):
    """MCP CallToolResult -> plain text; preserve errors for the caller."""
    parts = [getattr(part, "text", "") for part in result.content if getattr(part, "type", "") == "text"]
    return "\n".join(parts) or "No text returned by retrieval tool"


def _format_evidence(tool_output):
    """Add stable numbered source markers for the model and trace."""
    data = json.loads(tool_output)
    for i, item in enumerate(data.get("results", []), 1):
        item["citation_number"] = i
    return data


async def run(question: str, no_rag: bool = False, model: str | None = None):
    if not question.strip():
        raise ValueError("Question cannot be empty")
    model = model or os.getenv("CHAT_MODEL", "gpt-4.1-mini")
    client = AsyncOpenAI()
    messages = [
        {"role": "system", "content": BASELINE_PROMPT if no_rag else SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]
    trace = {"timestamp_utc": datetime.now(timezone.utc).isoformat(),
             "question": question, "model": model, "mode": "baseline" if no_rag else "rag",
             "tool_calls": [], "answer": None}
    if no_rag:
        response = await client.chat.completions.create(model=model, messages=messages, temperature=0)
        trace["answer"] = response.choices[0].message.content or ""
        return trace

    async with AsyncExitStack() as stack:
        params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"],
                                      env=dict(os.environ))
        read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        listed = await session.list_tools()
        tools = [{"type": "function", "function": {
            "name": t.name, "description": t.description or "",
            "parameters": t.inputSchema}} for t in listed.tools]
        if not tools:
            raise RuntimeError("MCP server exposed no tools")
        for _ in range(4):
            response = await client.chat.completions.create(
                model=model, messages=messages, tools=tools, tool_choice="auto", temperature=0)
            message = response.choices[0].message
            if not message.tool_calls:
                trace["answer"] = message.content or ""
                return trace
            messages.append(message.model_dump(exclude_none=True))
            for call in message.tool_calls:
                args = json.loads(call.function.arguments or "{}")
                result = await session.call_tool(call.function.name, arguments=args)
                if result.isError:
                    tool_output = json.dumps({"error": _tool_text(result)})
                    evidence = {"error": _tool_text(result)}
                else:
                    try:
                        evidence = _format_evidence(_tool_text(result))
                        tool_output = json.dumps(evidence, ensure_ascii=False)
                    except (ValueError, TypeError):
                        tool_output = _tool_text(result)
                        evidence = {"raw_output": tool_output}
                trace["tool_calls"].append({"name": call.function.name, "arguments": args,
                                            "evidence": evidence})
                messages.append({"role": "tool", "tool_call_id": call.id, "content": tool_output})
        raise RuntimeError("Agent exceeded four LLM tool-calling rounds")


def main():
    parser = argparse.ArgumentParser(description="MCP-backed mattress knowledge advisor")
    parser.add_argument("question", help="Customer question")
    parser.add_argument("--no-rag", action="store_true", help="Baseline without MCP or retrieval")
    parser.add_argument("--model", help="Override CHAT_MODEL")
    parser.add_argument("--trace", type=Path, help="Save JSON evidence to this file")
    args = parser.parse_args()
    trace = asyncio.run(run(args.question, no_rag=args.no_rag, model=args.model))
    print(trace["answer"])
    if args.trace:
        args.trace.parent.mkdir(parents=True, exist_ok=True)
        args.trace.write_text(json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nTrace saved: {args.trace}", file=sys.stderr)

if __name__ == "__main__":
    main()
