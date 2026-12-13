"""Construct chronological source views before resolving aliases across documents."""
from types import SimpleNamespace

from kg_check import build_graph


def prefix_graph(checked, sources):
    """Project the curation inputs, then align only when every required paper is present."""
    present = {s['alias'] for s in sources}

    def grounded(item):
        return all(ev['source'] in present for ev in item['evidence'])

    entities = {
        key: item for key, item in checked.ents.items()
        if item['source'] in present and grounded(item)
    }
    relations = [
        item for item in checked.rels
        if item['src'] in entities and item['dst'] in entities and grounded(item)
        and set(item['source'].split('+')) <= present
    ]
    alignments = [
        item for item in checked.align
        if set(item['ids']) <= entities.keys() and grounded(item)
    ]
    projected = SimpleNamespace(ents=entities, rels=relations, align=alignments)
    return build_graph(projected, sources)


def scientific_ids(graph):
    return {key for key, item in graph['nodes'].items() if item['type'] != 'Researcher'}


def scientific_edges(graph):
    return [e for e in graph['edges'] if e['strength'] != 'metadata']


def counts(graph):
    return {'nodes': len(scientific_ids(graph)), 'edges': len(scientific_edges(graph))}


def timeline(checked, sources, final, save_snapshot):
    """Describe each paper's additions and deferred identity decisions in ingestion order."""
    if not sources:
        return {'steps': [], 'note': 'No indexed sources.'}
    prior = prefix_graph(checked, sources[:1])
    first = save_snapshot(1, sources[:1], prior)
    log = {'base': sources[0]['alias'], 'v1': counts(prior), 'v2': counts(final),
           'counts': 'Scientific graph, excluding researcher metadata. v2 is the final cumulative graph.',
           'ids_preserved': True, 'steps': [], 'first_snapshot': first}
    if len(sources) == 1:
        log['note'] = 'Only the first source is present.'
    for index, paper in enumerate(sources[1:], 2):
        current = final if index == len(sources) else prefix_graph(checked, sources[:index])
        source = paper['alias']
        old_ids = scientific_ids(prior)
        new_ids = scientific_ids(current)
        introduced = sorted(new_ids - old_ids)
        merges = []
        redirects = {}
        for node_id in sorted(new_ids):
            members = current['nodes'][node_id]['members']
            predecessors = sorted(old_ids.intersection(members))
            additions = [k for k in members if k.startswith(source + '.')]
            if predecessors and (additions or len(predecessors) > 1):
                merges.append({'node': node_id, 'new_members': additions, 'previous_ids': predecessors})
                redirects.update({old: node_id for old in predecessors if old != node_id})
        edges = [e for e in scientific_edges(current) if source in e['source'].split('+')]
        kept = [[e['src'], e['type'], e['dst'], e.get('reason', '')] for e in edges
                if e['type'] in ('distinct_from', 'related_to')]
        conflicts = [e['id'] for e in edges if e['type'] == 'contradicts' or e['strength'] == 'source-conflict']
        log['steps'].append({
            'added_paper': source, 'source_id': paper['source_id'], 'new_nodes': len(introduced),
            'snapshot': 'graph.json' if index == len(sources) else save_snapshot(index, sources[:index], current),
            'new_node_ids': introduced, 'merged_into_existing': merges,
            'redirected_ids': redirects, 'kept_separate_or_related': kept, 'new_edges': len(edges),
            'conflict_edges': conflicts, 'cumulative': counts(current),
        })
        log['ids_preserved'] &= old_ids <= new_ids
        prior = current
    return log
