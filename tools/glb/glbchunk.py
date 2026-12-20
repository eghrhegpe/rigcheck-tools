# -*- coding: utf-8 -*-
"""tools/glb/glbchunk.py — 兼容转发：GLB 容器解析唯一实现在 core/glbchunk.py。

旧路径 `from tools.glb import glbchunk` / `import glbchunk` 保持可用；新代码请使用 core.glbchunk。
"""
from core.glbchunk import (  # noqa: F401  兼容转发（旧路径）
    CHUNK_BIN,
    CHUNK_JSON,
    COMPONENT_FORMAT,
    MAGIC,
    NUM_COMPONENTS,
    GlbStreamError,
    MeshoptCompressed,
    _IDENTITY,
    _mat_mul,
    _node_local,
    _refuse_compressed,
    _split_chunks,
    compressed_views,
    embedded_image_bytes,
    encode_bytes,
    external_image,
    iter_chunks,
    load,
    load_bytes,
    mesh_cloud,
    mesh_primitives_world,
    node_world_matrices,
    object_at,
    parse_strict,
    read_accessor,
    read_stream_json,
    tri_count,
    write,
)
