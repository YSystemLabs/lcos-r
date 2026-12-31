"""P1 work. Keep all objects, action schemas and guards in the P0 path."""


def apply(sigma, task):
    return sigma, {"pass": 3, "skipped": True, "verified": False,
                   "reason": "No certified relevance slice. P0 preserves the complete model."}
