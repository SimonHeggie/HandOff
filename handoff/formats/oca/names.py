"""Restore document-global OCA names while preserving Blender display names.

Recovered from the earlier oca_project.identities publishing step. Existing layer
and frame IDs, asset names and hierarchy are intentionally left intact.
"""


def unique_layer_names(document):
    def nodes(items):
        for layer in items:
            yield layer
            yield from nodes(layer.get('childLayers', []))

    layers=list(nodes(document['layers']))
    originals={id(layer):layer.get('meta',{}).get('handoff',{}).get('originalName',layer['name'])
               for layer in layers}
    reserved=set(originals.values());used=set()
    # Identity determines which duplicate keeps the unsuffixed name. Reordering
    # an already identified document must not rename its artwork or references.
    for layer in sorted(layers,key=lambda item:(originals[id(item)],item['id'])):
        original=originals[id(layer)];name=original;index=2
        while name in used or (name!=original and name in reserved):
            name=f'{original} ({index})';index+=1
        used.add(name);layer['name']=name
        if name!=original:
            layer.setdefault('meta',{}).setdefault('handoff',{})['originalName']=original
    return document
