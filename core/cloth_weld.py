"""Quantized mesh preparation shared by the Blender cloth-bake variants."""
import bpy
import numpy as np


def weld_for_cloth(obj, collection, tolerance, *, average):
    """Build a mesh in local coordinates and return centers and original-to-welded indices.

    Quantized cells are ordered by NumPy's sorted unique keys. SSD historically
    uses coordinate sums, while the other variants divide by the cell size.
    """
    coords = np.array([vertex.co[:] for vertex in obj.data.vertices])
    keys = np.round(coords / tolerance).astype(np.int64)
    unique_keys, inverse = np.unique(keys, axis=0, return_inverse=True)
    inverse = inverse.ravel()
    centers = np.zeros((len(unique_keys), 3))
    np.add.at(centers, inverse, coords)
    if average:
        counts = np.zeros(len(unique_keys))
        np.add.at(counts, inverse, 1.0)
        centers /= counts[:, None]

    faces = []
    for polygon in obj.data.polygons:
        face = [int(inverse[index]) for index in polygon.vertices]
        if len(set(face)) >= 3:
            faces.append(face)
    mesh = bpy.data.meshes.new(obj.name + "_weld")
    mesh.from_pydata([tuple(center) for center in centers], [], faces)
    mesh.update()
    welded = bpy.data.objects.new(obj.name + "_WELD", mesh)
    welded.matrix_world = obj.matrix_world.copy()
    collection.objects.link(welded)
    return welded, centers, inverse
