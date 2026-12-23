'''Run the same inspection workflow for one installed example through the HTTP API.'''

import argparse
import json
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import yaml


def request(url: str, body: dict | None = None) -> dict:
    '''Surface API error details when an example request fails.'''
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urlopen(Request(url, data=data, headers={"Content-Type": "application/json"}), timeout=15) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"{url} returned {error.code} {error.read().decode()}") from error


def demo(base: str, example: str) -> None:
    '''Resolve each inspection's subject through its installed published relationship.'''
    root = base.rstrip("/") + "/ontology"
    subjects, ref = ("vehicles", "a") if example == "fleet" else ("batches", "42")
    for name in [example, subjects, f"{example}_observations"]:
        body = yaml.safe_load(Path(__file__).with_name(f"{name}.yaml").read_text())
        request(f"{root}/bindings/validate", body)
        revision = request(f"{root}/bindings", body)
        run = request(f"{root}/runs", {"binding_id": revision["id"], "request_id": str(uuid4())})
        deadline = monotonic() + 90
        while run["status"] in ("queued", "running"):
            if monotonic() > deadline:
                raise TimeoutError(f"Check worker logs for run {run['id']}")
            sleep(0.25)
            run = request(f"{root}/runs/{run['id']}")
        if run["status"] != "succeeded":
            raise RuntimeError(run)
        result = request(f"{root}/publications/{run['pipeline']}/query", {})
        print(name, json.dumps(result, indent=2))
    print(request(f"{root}/objects/Inspection/{ref}/relationships/subject"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8010")
    parser.add_argument("--example", choices=["fleet", "manufacturer"], default="fleet")
    args = parser.parse_args()
    demo(args.url, args.example)
