# Exposure conversion contract

The shared hold key accepts only flattened `AnimationDocument` display state.
`formats/oca/sequence.py` calls the separate OCA adapter. Neither side
implicitly translates field names.

| Meaning | Shared field | Existing OCA field | Conversion rule |
|---|---|---|---|
| Artwork resource | `resource_id`, `exact_identity` | `fileName` | Resolve to a verified resource and its digest before constructing shared state. A filename alone is not a stable artwork identity. |
| Colour context | `colour_identity` | `meta` and job settings | Derive from source precision, colour context and destination conversion; changes invalidate display-state holds. |
| Authored visibility | `visible` | `_blank` name and layer settings | Preserve authored visibility separately from an empty resource; use an explicit boolean. |
| Blend | `blend_mode` | layer `composite`/blend metadata | Map using `core/blends.py`; reject an unmapped mode. |
| Opacity | `opacity` | `opacity` (optional, default 1 in OCA) | Flatten effective exposure opacity only after keeping authored layer/group values for editing. |
| Canvas placement | `position` | `position` | Shared coordinates use top-left canvas pixels. Validate crop origin and output scaling at the format boundary. |
| Dimensions/registration | `dimensions`, `trim_registration` | `width`, `height`, trim/padding metadata | Keep actual resource dimensions and registration separately. No inferred registration from an alpha bound. |
| Layer/group identity | `layer_id`, `group_id` | layer IDs/hierarchy | Preserve stable IDs; names are labels and may duplicate. |
| Group compositing | `group_blend_mode`, `group_opacity`, `group_visible` | authored group metadata | Include the effective group contribution when deciding displayed-state equivalence. |
| Frame interval | `start`, `end` | frame and duration | Shared intervals are integer half-open; OCA frame ranges are inclusive at input. Convert explicitly. |
| Source timing | `source_start`, `source_step` | original Blender frame/sample step | Retain original frame numbering and rational frame rate; do not fold source time into local playback time. |
| Additional display state | `metadata` | `meta` | Admit only documented, JSON-serializable display-affecting data; avoid silent dropping. |

The legacy OCA hold key deliberately remains the exact pre-Stage-C tuple:
`(fileName, position, width, height, opacity_or_one, blank_name, canonical_meta)`.
Changing its interpretation would alter OCA publication and requires separate
pixel/exposure parity evidence. The shared key demands all display fields and
rejects OCA names. Resource reuse after rendering is distinct from pre-render
Cycles scheduling.
