from agent.main import _format_evidence

def test_numbered_evidence():
    result = _format_evidence('{"results":[{"chunk_id":"abc"},{"chunk_id":"def"}]}')
    assert [r["citation_number"] for r in result["results"]] == [1, 2]
