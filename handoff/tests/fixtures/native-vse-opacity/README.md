# Native VSE animated opacity regression fixture

One backdrop and one Multiply artwork source span two adjacent half-open intervals at opacity 1.0 and 0.4. The expected images were captured from Blender 5.3.0 Beta before adjacent same-resource exposures were consolidated, when HandOff authored two native Image Strips. They are the reference for unchanged appearance after replacing split strips with one strip and constant-interpolation `blend_alpha` keys.

The fixture is 64×49 RGBA, display-referred PNG. It validates strip organization and opacity timing, not Multiply alpha correctness; Blender issue #160912 remains independently documented.
