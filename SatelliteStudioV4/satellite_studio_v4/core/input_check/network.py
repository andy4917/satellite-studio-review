from datetime import datetime
from .models import issue


def check_network(pairs):
    adjacency = {}
    seen = {}
    messages = []
    baselines = []
    for pair in pairs:
        dates = pair['dates']
        try:
            if len(dates) != 2:
                raise ValueError()
            first, second = [datetime.strptime(x, '%Y%m%d') for x in dates]
        except ValueError:
            messages.append(issue('INVALID_DATE', 'Cannot read two valid acquisition dates.', pair['path']))
            continue
        if first == second:
            messages.append(issue('SAME_DATE_PAIR', 'Reference and secondary dates are identical.', pair['path']))
            continue
        key = tuple(sorted(dates))
        if key in seen:
            messages.append(issue('DUPLICATE_PAIR', f'Duplicate or reversed pair; also present in {seen[key]}.', pair['path'],
                                  action='Keep only one valid product for each acquisition pair in the selected group.'))
        else:
            seen[key] = pair['path']
        if first > second:
            messages.append(issue('REVERSED_DATES', 'Reference date is later than secondary date.', pair['path']))
        adjacency.setdefault(dates[0], set()).add(dates[1])
        adjacency.setdefault(dates[1], set()).add(dates[0])
        baselines.append(abs((second-first).days))
    components = []
    remaining = set(adjacency)
    while remaining:
        stack = [min(remaining)]; component = set()
        while stack:
            node = stack.pop()
            if node in component:
                continue
            component.add(node); stack.extend(adjacency[node]-component)
        remaining -= component
        components.append(sorted(component))
    if len(components) != 1:
        messages.append(issue('DISCONNECTED_NETWORK', f'The acquisition network has {len(components)} separate components.',
                              action='Add connecting interferograms or analyze a connected observation subset.'))
    return {'status': 'PASS' if not messages else 'BLOCKED', 'acquisition_count': len(adjacency),
            'pair_count': len(pairs), 'unique_pair_count': len(seen), 'dates': sorted(adjacency),
            'components': components, 'component_count': len(components), 'messages': messages,
            'temporal_baseline_days': {'min': min(baselines, default=0), 'max': max(baselines, default=0)},
            'isolated_acquisitions': [], 'scope': 'Acquisitions present in pair metadata; no external acquisition inventory or period filter is applied.'}
