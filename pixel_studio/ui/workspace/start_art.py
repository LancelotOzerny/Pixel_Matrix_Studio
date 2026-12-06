"""Voxel scene for the welcome panel."""

from pixel_studio.projects.previews import voxel_preview


def welcome_art():
    voxels = {}

    def box(x, y, z, width, depth, height, colors):
        for i in range(x, x + width):
            for j in range(y, y + depth):
                for k in range(z, z + height):
                    voxels[i, j, k] = colors[(i * 13 + j * 7 + k * 5) % len(colors)]

    grass = ('#537d34', '#638e39', '#416c31', '#779c42')
    stone = ('#7e7b80', '#a6a0a0', '#8d8789')
    wood = ('#70503a', '#8b6344', '#694731')
    roof = ('#7143aa', '#8d59c6', '#62339b', '#a363d2')
    box(9, 0, 0, 16, 11, 1, grass)
    box(10, 2, 1, 8, 7, 1, stone)
    box(10, 2, 2, 8, 7, 4, wood)
    box(17, 4, 2, 1, 2, 3, ('#493026',))
    for x, y, width, depth in ((17, 7, 1, 1), (12, 8, 2, 1), (15, 8, 2, 1)):
        box(x, y, 3, width, depth, 2, ('#ffcb71', '#ffac50'))
    for level in range(5):
        box(9, 1 + level, 6 + level, 10, 9 - 2 * level, 1, roof)
    box(12, 4, 9, 2, 2, 4, stone)
    box(21, 4, 1, 2, 2, 6, wood)
    leaves = ('#416e25', '#527f27', '#61962e', '#79ad3b')
    box(19, 2, 5, 6, 6, 2, leaves)
    box(20, 3, 7, 4, 4, 2, leaves)
    box(21, 4, 9, 2, 2, 1, leaves)
    box(2, 8, 0, 3, 3, 3, ('#8250bd',))
    box(6, 10, 0, 2, 2, 2, ('#65419a',))
    return voxel_preview(voxels, (344, 172))
