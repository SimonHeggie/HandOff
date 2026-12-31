"""AutoMesh: a meshed, weighted, animated 2D rig from the rendered layers and the 3D scene.

The export keeps a copy of the scene beside its cache. This module lays the rendered layer
pictures out as full-canvas files, runs ``automesh_scene.py`` on that copy in a background
Blender, and reads the result into the neutral rig, so any 2D Rig document type can be written.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

MODES = ('MOVEMENT', 'GENERAL')
SCRIPT = Path(__file__).with_name('automesh_scene.py')


def options(mode, spacing, first, last, step=1):
    """Builder arguments for one optimise mode.

    MOVEMENT keeps a picture only where the look changes (action starts and ends, where motion
    starts, stops or turns back). GENERAL keeps every rendered frame's picture that differs.
    Bones that never move are folded afterwards by ``refine.fold_still_bones``, for every
    document type alike, so the builder always keeps them all.
    Both space mesh points on a grid of ``spacing`` pixels.
    Pictures go in as rendered: shadows are never relit or removed (``lift=0``).
    In GENERAL, ``step`` keeps a picture every that many frames, counted from the first; bones are keyed on every frame.
    """
    if mode not in MODES:
        raise ValueError(f'unknown AutoMesh optimise mode {mode!r}')
    out = {'frames': f'{first}-{last}', 'ref': str(first), 'weld': str(max(1, int(spacing))), 'budget': '1000000', 'fade': '1', 'draworder': '0', 'lift': '0',
           'deform': '0'}       # bones and weights only: the builder's per-frame point corrections lose track on surfaces that turn
    out.update({'poses': 'auto', 'trim': '0'} if mode == 'MOVEMENT' else {'poses': 'all', 'trim': '0'})
    if mode == 'GENERAL' and int(step) > 1:
        out['poses'] = ','.join(str(frame) for frame in range(first, last + 1, int(step)))
    return out


def frame_spans(numbers):
    """'3 to 6' or '1, 4 to 6' for a list of frame numbers."""
    numbers = sorted(set(int(n) for n in numbers))
    spans, start = [], None
    for k, n in enumerate(numbers):
        if start is None:
            start = n
        if k + 1 == len(numbers) or numbers[k + 1] != n + 1:
            spans.append(str(start) if start == n else f'{start} to {n}')
            start = None
    return ', '.join(spans)


def lay_out(frames, canvas, folder, name):
    """Full-canvas ``<name>_<layer>_<frame>.png`` files from the collected rows. Returns the layer labels written."""
    from PIL import Image
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    labels = []
    cut = {}
    for number, rows in frames:
        seen = set()
        for row in rows:
            label = row['label']
            if label in seen or row.get('empty') or not row.get('visible', True):
                continue
            seen.add(label)
            if label not in labels:
                labels.append(label)
            sheet = Image.new('RGBA', tuple(canvas), (0, 0, 0, 0))
            with Image.open(row['file']) as picture:
                left = int(round(row['centre'][0] - row['width'] / 2.0))
                top = int(round(row['centre'][1] - row['height'] / 2.0))
                sheet.paste(picture.convert('RGBA'), (left, top))
            sheet.save(folder / f'{name}_{label}_{int(number):04d}.png')
            alpha = sheet.getchannel('A')
            width, height = sheet.size
            edges = ((0, 0, width, 1), (0, height - 1, width, height), (0, 0, 1, height), (width - 1, 0, width, height))
            if any(alpha.crop(edge).getextrema()[1] > 127 for edge in edges):
                cut.setdefault(label, []).append(int(number))
    (folder / 'handoff-layers.json').write_text(json.dumps({'name': name, 'labels': labels, 'cut_by_frame': cut}))
    return labels


def _alpha(keys, time, rest):
    """Alpha of a slot's rgba keys at ``time`` (straight blend between keys, as the builder writes them)."""
    if not keys:
        return rest
    if time <= keys[0]['time']:
        return int(keys[0]['color'][6:8], 16) / 255.0
    for one, two in zip(keys, keys[1:]):
        if time <= two['time']:
            a, b = int(one['color'][6:8], 16) / 255.0, int(two['color'][6:8], 16) / 255.0
            span = two['time'] - one['time']
            return b if span <= 0 or 'curve' in one and one['curve'] == 'stepped' else a + (b - a) * (time - one['time']) / span
    return int(keys[-1]['color'][6:8], 16) / 255.0


def unfold_sequences(document):
    """Replace picture sequences by one slot per picture.

    The builder gives a layer one mesh whose picture is chosen by a sequence key. The neutral rig
    has no sequences, so each picture gets its own slot with the same mesh and mesh keys, and its
    opacity is the layer's own while its picture is the chosen one and zero otherwise.
    """
    import copy
    skin = next(s for s in document['skins'] if s.get('name', 'default') == 'default')
    slots, names = [], {}
    for slot in document['slots']:
        part = skin['attachments'].get(slot['name'], {}).get(slot.get('attachment'))
        sequence = part.get('sequence') if part else None
        if not sequence:
            slots.append(slot)
            continue
        whole = skin['attachments'].pop(slot['name'])
        names[slot['name']] = (slot.get('attachment'), sequence, [])
        rest = slot.get('color', 'ffffffff')
        for k in range(int(sequence['count'])):
            name = slot['name'] if k == 0 else f"{slot['name']}.{k:02d}"
            piece = copy.deepcopy(part)
            piece.pop('sequence')
            piece['path'] = f"{part.get('path', slot['attachment'])}{int(sequence.get('start', 0)) + k:0{int(sequence.get('digits', 0))}d}"
            shown = k == int(sequence.get('setup', 0))
            slots.append(dict(slot, name=name, attachment=name, color=rest if shown else rest[:6] + '00'))
            skin['attachments'][name] = {name: piece}
            names[slot['name']][2].append(name)
        del whole
    document['slots'] = slots
    for animation in document.get('animations', {}).values():
        if animation.get('drawOrder') or animation.get('draworder'):
            raise NotImplementedError('AutoMesh: animated draw order with picture sequences is not carried')
        tracks = animation.get('attachments', {}).get('default', {})
        for old, (attachment, sequence, pieces) in names.items():
            keyed = tracks.pop(old, {}).get(attachment, {})
            timeline = animation.get('slots', {}).pop(old, {})
            rgba = timeline.get('rgba', [])
            chosen = sorted(keyed.get('sequence', []), key=lambda key: key.get('time', 0.0))
            rest = int(next(s for s in slots if s['name'] == pieces[int(sequence.get('setup', 0))])['color'][6:8], 16) / 255.0
            times = sorted({key.get('time', 0.0) for key in rgba} | {key.get('time', 0.0) for key in chosen} | {0.0})

            def index_at(time):
                index = int(sequence.get('setup', 0))
                for key in chosen:
                    if key.get('time', 0.0) <= time + 1e-9:
                        index = int(key.get('index', index))
                return index
            for k, name in enumerate(pieces):
                if keyed.get('deform'):
                    tracks.setdefault(name, {})[name] = {'deform': copy.deepcopy(keyed['deform'])}
                keys = []
                for i, time in enumerate(times):
                    here = index_at(time) == k
                    value = _alpha(rgba, time, rest) if here else 0.0
                    before = i > 0 and index_at(times[i - 1]) == k
                    if before and not here and _alpha(rgba, time, rest) > 0.004:
                        # Shown right up to the switch: hold the last value until just before it.
                        keys.append({'time': round(max(times[i - 1], time - 0.0005), 4), 'color': 'ffffff%02x' % round(255 * _alpha(rgba, time, rest))})
                    key = {'time': time, 'color': 'ffffff%02x' % round(255 * value)}
                    after = i + 1 < len(times) and index_at(times[i + 1]) == k
                    if not (here and after):
                        key['curve'] = 'stepped'
                    keys.append(key)
                if any(key['color'] != keys[0]['color'] for key in keys) or keys[0]['color'][6:8] != next(s for s in slots if s['name'] == name)['color'][6:8]:
                    animation.setdefault('slots', {}).setdefault(name, {})['rgba'] = keys
    # A picture that is never shown (a cross-fade slot's unused turns) is left out.
    unfolded = {name for _, _, pieces in names.values() for name in pieces}
    used = {name for animation in document.get('animations', {}).values() for name, timeline in animation.get('slots', {}).items()
            if any(key['color'][6:8] != '00' for key in timeline.get('rgba', []))}
    for slot in list(document['slots']):
        if slot['name'] in unfolded and slot['name'] not in used and slot.get('color', 'ffffffff')[6:8] == '00':
            document['slots'].remove(slot)
            skin['attachments'].pop(slot['name'], None)
            for animation in document.get('animations', {}).values():
                animation.get('slots', {}).pop(slot['name'], None)
                animation.get('attachments', {}).get('default', {}).pop(slot['name'], None)
    return document


def run(blender, scene_file, pictures, name, out, arguments, canvas, log=None, timeout=6 * 3600, node=''):
    """Run the scene builder. Returns the skeleton JSON path; raises RuntimeError with the builder's last lines on failure."""
    out = Path(out)
    command = [str(blender), '-b', '--factory-startup', '-noaudio', str(scene_file), '--python-exit-code', '1',
               '--python', str(SCRIPT), '--', str(pictures), name, str(out), f'canvas={canvas[0]}x{canvas[1]}']
    command += [f'{key}={value}' for key, value in arguments.items()] + ([f'node={node}'] if node else [])
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    text = (done.stdout or '') + (done.stderr or '')
    if log is not None:
        Path(log).write_text(text)
    result = out / f'{name}.json'
    if done.returncode != 0 or not result.exists():
        tail = '\n'.join(line for line in text.splitlines()[-25:])
        raise RuntimeError('AutoMesh could not build the rig from the scene copy.\n' + tail)
    report = [line[6:] for line in text.splitlines() if line.startswith('RIG2D ')]
    return result, report


def build(job_name, frames, canvas, scene_file, blender, mode, spacing, work, log=None, node='', fps=None, step=1):
    """(rig, report, IK limbs, unmoved bones) for the collected frames. ``work`` is a folder that must outlive the writing of the rig's pictures.

    The IK limbs are the builder's findings in the form ``refine.add_ik`` takes. The unmoved bones are the ones
    the 3D rig never moves against their parent, for ``refine.fold_still_bones``."""
    from . import spine
    numbers = [int(number) for number, _ in frames]
    work = Path(work)
    labels = lay_out(frames, canvas, work / 'pictures', 'layer')
    if not labels:
        raise ValueError('2D Rig: every layer is empty; nothing was written.')
    result, report = run(blender, scene_file, work / 'pictures', 'layer', work / 'build',
                         options(mode, spacing, min(numbers), max(numbers), step), canvas, log, node=node)
    result.write_text(json.dumps(unfold_sequences(json.loads(result.read_text()))))
    cut = json.loads((work / 'pictures' / 'handoff-layers.json').read_text()).get('cut_by_frame', {})
    report = list(report) + [f'CUT {label} ' + frame_spans(found) for label, found in cut.items()]
    rig = spine.read(result)
    rig.name = job_name
    if fps:
        rig.fps = float(fps)
    extra = result.with_name(result.stem + '.rig2d-extra.json')
    facts = json.loads(extra.read_text()) if extra.exists() else {}
    return rig, report, facts.get('ik', []), facts.get('unmoved', [])
