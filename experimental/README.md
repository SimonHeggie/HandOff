# Experimental

Work that is not part of the HandOff add-on. Nothing in this folder is installed, shipped in a release ZIP or covered by the release tests. It is kept here so it can be picked up again later.

| Folder | What it is | State |
| --- | --- | --- |
| `render-scheduler/` | Selective rendering: render only the frames and layers that change, and crop the render to the area that holds artwork (AutoCrop RenderRegion). | Removed from the add-on in v0.9.0. It worked on small supported scenes but never showed a reliable speed-up. |
