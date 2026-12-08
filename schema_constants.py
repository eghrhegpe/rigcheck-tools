# -*- coding: utf-8 -*-
"""序列化对象的 schema 版本常量（唯一落位）。

版本独立演进：`view_evidence/v2` 与 `contact_index/v2` 不是同一个版本号，
不要因为改了版式就 bump 证据信封，反之亦然。加法字段不升版本；语义破坏才升。
`view_evidence/v2`：checks/check_meta 收归 manifest 顶层，view 内不再复制。
`contact_index/v2`：有 `info.selfcheck` 引用的，`info.views` 必须缺省（几何只有一份）。
"""

VIEW_EVIDENCE_SCHEMA = "view_evidence/v2"
SHOT_MANIFEST_SCHEMA = "shot_manifest/v2"
CONTACT_INDEX_SCHEMA = "contact_index/v2"
FAMILY_SCHEMA = "family/v1"
SELFCHECK_SCHEMA = 1
VRT_INDEX_SCHEMA = 1
RENDER_MANIFEST_SCHEMA_REV = 1
