'''Protocol failures must never silently change the selected publication.'''

import httpx
import pytest
from industrialize.ontology.sdk import Ontology


def test_sdk_fails_on_substituted_runs():
    def respond(request):
        row = {"run_id": 2, "rows": [], "truncated": False}
        if request.url.path.endswith("/batch"):
            return httpx.Response(200, json={"x": row, "y": {**row, "run_id": 3}})
        return httpx.Response(200, json=row)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        sdk = Ontology("http://ontology-api:8000", application_id="f6eb59a4-a677-47fa-b114-c897b47e812f", client=http)
        with pytest.raises(ValueError, match="different publication"):
            sdk.publication("subjects@1", run_id=1).query()
        with pytest.raises(ValueError, match="mixed publication"):
            sdk.publication("subjects@1").batch({"x": {}, "y": {}})
        with pytest.raises(ValueError, match="segment"):
            sdk.publication("../other")
