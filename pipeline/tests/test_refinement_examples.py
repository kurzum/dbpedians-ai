import json
from pathlib import Path

import pytest

from dbpedians.transform.export import account_label

EXAMPLES = Path(__file__).resolve().parents[2] / "refinement/examples/candidate-labels.json"


@pytest.mark.parametrize("example", json.loads(EXAMPLES.read_text(encoding="utf-8")))
def test_existing_candidate_labels(example):
    assert account_label(example["url"]) == example["label"]
