# 3D MVP

Open the 3D button in the header, load examples/voxel_chunk.json or edit JSON and click Построить. 2D returns to the original workspace. Size is [width, depth, height]; each z layer contains depth rows of width characters, bottom to top. Missing layers are empty. Palette keys are single characters; null means empty. OBJ and MTL export the complete model with internal faces removed. Drag to rotate and scroll to zoom. No new dependencies. Direct voxel painting and GLB are not included yet.

## Partial voxels
Optional top-level `heights` maps palette symbols to 0.25, 0.5, 0.75 or 1. Unspecified symbols are full-height. Each block starts at its integer Z layer and extends upwards by its height. Use separate symbols for the same color at different heights. See `examples/voxel_heights.json`. Preview and OBJ support exposed partial faces; old JSON remains valid.
