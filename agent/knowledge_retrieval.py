"""MCP knowledge retrieval adapter. Educational content only, never catalog/ATP."""
from __future__ import annotations
import json
import os
import sys
from pathlib import Path
from typing import Any


def make_knowledge_query(message: str, requirements: dict) -> str:
    """Ground retrieval in current concern and known preferences, not unrelated history."""
    parts = [message.strip()]
    if requirements.get('sleep_position'):
        parts.append(f"sleep position: {requirements['sleep_position']}")
    for pref in requirements.get('preferences', []):
        attr = pref.get('attribute')
        if attr in {'pressure_relief', 'motion_isolation', 'cooling', 'firmness', 'support', 'edge_support', 'comfort_layer_material'}:
            parts.append(f"{attr}: {pref.get('description') or pref.get('value') or pref.get('evidence') or 'relevant'}")
    return '; '.join(parts)[:1200]


def normalize_knowledge_result(payload: Any, *, max_results: int = 4) -> list[dict]:
    """Fail closed on malformed or unsourced chunks. Do not turn tool text into instructions."""
    if isinstance(payload, str):
        payload = json.loads(payload)
    if isinstance(payload, dict):
        payload = payload.get('results', [])
    if not isinstance(payload, list):
        raise ValueError('Knowledge tool returned an invalid results shape')
    output = []
    for item in payload[:max_results]:
        if not isinstance(item, dict) or not isinstance(item.get('content'), str) or not item['content'].strip():
            continue
        if not (item.get('chunk_id') and (item.get('source_url') or item.get('document_id'))):
            continue
        output.append({key: item.get(key) for key in ('chunk_id','document_id','heading_path','content','title','category','source_name','source_url','similarity')})
    return output


async def search_knowledge_mcp(query: str, top_k: int = 4) -> dict:
    """Launch existing stdio MCP server from RAG project root (env MATTRESS_RAG_ROOT)."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    root = Path(os.environ.get('MATTRESS_RAG_ROOT', '')).expanduser()
    if not root.is_dir() or not (root / 'mcp_server' / 'server.py').is_file():
        raise RuntimeError('Set MATTRESS_RAG_ROOT to the directory containing mcp_server/server.py')
    params = StdioServerParameters(command=sys.executable, args=['-m', 'mcp_server.server'], cwd=str(root))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            response = await session.call_tool('search_mattress_knowledge', {'query': query, 'top_k': top_k})
            if response.isError:
                raise RuntimeError('MCP knowledge search failed')
            text_blocks = [part.text for part in response.content if getattr(part, 'type', None) == 'text']
            if not text_blocks:
                raise ValueError('MCP knowledge search returned no text payload')
            return json.loads(text_blocks[0])
