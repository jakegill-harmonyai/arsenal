"""Shared Arrow response for installation and application publication reads."""

from fastapi import Response

EXTRACT_RESPONSES = {
    200: {
        "content": {"application/vnd.apache.arrow.stream": {"schema": {"type": "string", "format": "binary"}}},
        "headers": {
            "X-Ontology-Run-Id": {"schema": {"type": "integer"}},
            "X-Ontology-Snapshot-Id": {"schema": {"type": "string"}},
        },
    },
    413: {"description": "The complete selection exceeds the row or byte limit"},
}


def arrow_response(run_id: int, snapshot_id: int, data: memoryview) -> Response:
    return Response(
        data,
        media_type="application/vnd.apache.arrow.stream",
        headers={"X-Ontology-Run-Id": str(run_id), "X-Ontology-Snapshot-Id": str(snapshot_id), "Cache-Control": "no-store"},
    )
