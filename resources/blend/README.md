# HandOff examples

[Download Nodes.blend](./Nodes.blend) for the two compositor groups shown in the HandOff v0.8.1 Hatshepsut walkthrough:

- **Solidify Holes** repairs colour at the cut edges of a part, using the Surface Front and Surface Back AOVs.
- **Alpha Denoise** cleans noisy alpha edges. By default it denoises colour and alpha. Turn on **Alpha Only** if you already denoise on render.

In Blender 5.3, append either group from the **NodeTree** section of Nodes.blend. You can also save Nodes.blend in a Blender asset library and find the marked groups in the Asset Browser.
