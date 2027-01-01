"""Check an object substitution independently of any similarity or bucket index."""


def equivalent(old, new, mapping, constants):
    """Both task keys are taken from validated, private source inputs.

    Require an exact typed bijection, with any model-level names fixed.
    Predicates, argument order, repeated variables, groups and signs matter.
    """
    if type(mapping) is not dict or any(type(k) is not str or type(v) is not str
                                        for k, v in mapping.items()):
        return False
    left, right = dict(old[0]), dict(new[0])
    if len(left) != len(right) or mapping.keys() != left.keys() or set(mapping.values()) != right.keys():
        return False
    for x, y in mapping.items():
        if left[x] != right[y] or (x != y and (x in constants or y in constants)):
            return False
    # Bijection makes literal substitution injective. Matching cardinalities
    # and inclusion therefore check both directions, including unused objects.
    for source, target in ((old[1], new[1]), (old[2], new[2])):
        if len(source) != len(target):
            return False
        for name, args, sign in source:
            if (name, tuple(mapping[x] for x in args), sign) not in target:
                return False
    return True
