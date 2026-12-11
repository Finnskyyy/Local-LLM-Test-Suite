"""Execute one LiveCodeBench candidate in the disposable Linux container."""
import base64
import json
import pickle
import sys
import zlib

from testing_util import run_test

case = json.load(sys.stdin)
private = case["private_test_cases"]
try:
    private = json.loads(private)
except json.JSONDecodeError:
    private = json.loads(pickle.loads(zlib.decompress(base64.b64decode(private))))
tests = json.loads(case["public_test_cases"]) + private
if not tests:
    raise ValueError("Keine Testfälle im Datensatz")
sample = {"input_output": json.dumps({"inputs": [t["input"] for t in tests],
                                      "outputs": [t["output"] for t in tests],
                                      "fn_name": json.loads(case["metadata"]).get("func_name")})}
results, _ = run_test(sample, test=case["candidate"], timeout=6)
passed = len(results) == len(tests) and all(value == True for value in results)
print(json.dumps({"passed": bool(passed), "tests": len(tests)}))

