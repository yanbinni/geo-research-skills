"""Example only: independent audit of a non-empty, row-preserving CSV conversion."""
import csv
import json
import sys
from pathlib import Path

root, run = map(Path, sys.argv[1:3])
paths = json.loads((run/"paths.json").read_text(encoding="utf-8"))
plan = json.loads((run/"task_config.json").read_text(encoding="utf-8-sig"))
stage = next(s for s in plan["stages"] if s["id"] == sys.argv[3])


def inspect(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, strict=True)
        fields = next(reader)
        rows = malformed = 0
        for row in reader:
            rows += 1
            malformed += len(row) != len(fields)
        return rows, malformed, fields


a, bad_a, before = inspect(root/paths["inputs"]["source"])
b, bad_b, after = inspect(root/stage["outputs"][0])
print(json.dumps(dict(checks=dict(readable=bool(after) and bad_b == 0, row_count=a == b),
                      metrics=dict(source_rows=a, result_rows=b, malformed=bad_b),
                      quality=b > 0, guard=bad_a == 0 and before == after)))
