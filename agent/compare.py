"""Run identical question with and without RAG, saving reproducible traces."""
import argparse
import asyncio
import json
from pathlib import Path
from agent.main import run

async def compare(question, model):
    baseline = await run(question, no_rag=True, model=model)
    grounded = await run(question, no_rag=False, model=model)
    return {"question": question, "baseline": baseline, "grounded": grounded}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--model")
    parser.add_argument("--out", type=Path, default=Path("evidence/comparison.json"))
    args = parser.parse_args()
    result = asyncio.run(compare(args.question, args.model))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print("=== WITHOUT RAG ===\n" + result["baseline"]["answer"])
    print("\n=== WITH RAG ===\n" + result["grounded"]["answer"])
    print(f"\nRetrieved tool calls: {len(result['grounded']['tool_calls'])}")
    print(f"Saved evidence: {args.out}")

if __name__ == "__main__":
    main()
