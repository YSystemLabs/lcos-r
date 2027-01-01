"""Remove independent background facts only. The object table stays unchanged."""
from src.experiment.early_cases import workload


def inputs(family, seed, background, size=1000):
    model, tasks = workload(family, size, seed)
    if not background:
        for task in tasks:
            if family == "packing":
                keys = {p.args[0] for p in task["init"] if p.name == "supports"}
                task["init"] = [p for p in task["init"] if p.name != "charged" or p.args[0] in keys]
            else:
                # All query edges are in the undirected component of the source.
                connected = {p.args[0] for p in task["init"] if p.name == "seen"}
                edges = [p.args for p in task["init"] if p.name == "link"]
                while True:
                    before = len(connected)
                    for x, y in edges:
                        if x in connected or y in connected:
                            connected.update((x, y))
                    if len(connected) == before:
                        break
                task["init"] = [p for p in task["init"] if p.name != "link" or p.args[0] in connected]
    return model, tasks
