"""Single F4 intervention for the manual teacher-harness experiment."""
import ast
from collections import Counter
from copy import deepcopy
import json
import re

PATH = re.compile(r"/(?:mnt/cfd|share/project|Users|home|tmp|private/var|opt)/[^\s\"'\\\]\[),:;]+")
SENSITIVE = re.compile(r"/(?:mnt/cfd|share/project|Users|home)/|sk-[A-Za-z0-9_-]{18,}|BEGIN (?:RSA |OPENSSH )?PRIVATE KEY")
FINAL_NOTE = """Write a teachable, executable final circuit in this single notation.
First declare each electrical net with one plain binding n_<name> = Net("actual net name") and each device with one plain binding p_<ref> = Part("test", "exact catalog id", ref="...", value="..."). Use disjoint identifiers, avoid rebinding, and keep the required external net names and the actual electrical design. Use Python-safe local identifiers even when electrical names contain punctuation. NC is the existing SKiDL no-connect object.
Then wire one physical pin per statement, always in the direction p_<ref>["literal pin ID"] += n_<name> (or += NC for a deliberately unconnected pin). Use the exact pin identifier supplied for that part, including letters when present. Group statements by device so that a reader can check it against its pin table. A network shared by several pins uses the same declared Net on each of those lines. Avoid aliases, pin-to-pin shortcuts, multiple targets, index expressions, and loops. Before returning the JSON code action, check each symbol against its earlier binding and each used pin against its particular device. Preserve power, signal, interface, and protection connections required by the original task; a short executable placeholder is insufficient. Return only the usual complete code object."""

def counts(code):
    result = Counter()
    declared = {}
    try:
        tree = ast.parse(code)
    except (ValueError, TypeError, SyntaxError, RecursionError):
        return {"parse_error": 1}
    for row in tree.body:
        if isinstance(row, ast.ImportFrom):
            continue
        if isinstance(row, ast.Assign):
            value = row.value
            direct = (len(row.targets) == 1 and isinstance(row.targets[0], ast.Name)
                      and isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                      and value.func.id in {"Net", "Part"})
            if not direct:
                result["indirect_assignment"] += 1
                continue
            name = row.targets[0].id
            kind = value.func.id
            result["declarations"] += 1
            result["rebound"] += int(name in declared or name == "NC")
            result["typed_name"] += int(name.startswith("p_" if kind == "Part" else "n_"))
            declared[name] = kind
            continue
        if not isinstance(row, ast.AugAssign) or not isinstance(row.op, ast.Add):
            result["other_statement"] += 1
            continue
        result["wiring_statements"] += 1
        lhs, rhs = row.target, row.value
        if isinstance(lhs, ast.Subscript) and isinstance(lhs.value, ast.Name):
            owner = lhs.value.id
            keyed = isinstance(lhs.slice, ast.Constant) and type(lhs.slice.value) in (str, int)
            net = isinstance(rhs, ast.Name) and (rhs.id == "NC" or declared.get(rhs.id) == "Net")
            if keyed and declared.get(owner) == "Part" and net:
                result["direct_declared_pin_to_net"] += 1
                continue
        result["other_wiring"] += 1
        for name in {n.id for n in ast.walk(row) if isinstance(n, ast.Name)}:
            if name != "NC" and name not in declared:
                result["unbound_wiring_names"] += 1
    return {k:v for k,v in sorted(result.items()) if v}

def request(source, arm):
    if arm not in ("control","manual"):
        raise ValueError("Unknown F4 arm")
    prepared = deepcopy(source)
    messages = prepared["messages"]
    if [m["role"] for m in messages] != ["system","user","user","user"]:
        raise ValueError("Unexpected baseline F4 role sequence")
    original = json.loads(messages[1]["content"])
    if set(original) != {"original_task", "component_catalog"}:
        raise ValueError("Unexpected F4 public input")
    material = json.loads(messages[2]["content"])
    artifacts = material["provided_artifacts"]
    if [a["id"] for a in artifacts] != ["P1","G2","V2","C3"]:
        raise ValueError("Unexpected frozen ancestor sequence")
    # The public diagnostics are the same for both arms. Strip internal filesystem paths.
    for m in messages:
        m["content"] = PATH.sub("[runtime-path]", m["content"])
        if SENSITIVE.search(m["content"]):
            raise ValueError("Private material in source")
    if arm == "manual":
        try:
            code = json.loads(artifacts[1]["content"])["code"]
        except (ValueError, KeyError, TypeError):
            code = None
        stats = counts(code)
        hints = {k:stats.get(k,0) for k in ("parse_error","indirect_assignment","rebound","other_wiring","unbound_wiring_names")}
        messages[-1]["content"] += "\n\n" + FINAL_NOTE + "\nDraft syntax counts (a static check only): " + json.dumps(hints,sort_keys=True)
    if len(json.dumps(prepared,ensure_ascii=False).encode()) > 262144:
        raise ValueError("F4 request exceeds frozen byte cap")
    return prepared
