import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from tools.viewer.schema_constants import (VIEW_EVIDENCE_SCHEMA, SHOT_MANIFEST_SCHEMA,
                              CONTACT_INDEX_SCHEMA, FAMILY_SCHEMA,
                              SELFCHECK_SCHEMA, VRT_INDEX_SCHEMA,
                              RENDER_MANIFEST_SCHEMA_REV)
# -*- coding: utf-8 -*-
assert VIEW_EVIDENCE_SCHEMA == "view_evidence/v2"
assert SHOT_MANIFEST_SCHEMA == "shot_manifest/v2"
assert len({VIEW_EVIDENCE_SCHEMA, SHOT_MANIFEST_SCHEMA,
            CONTACT_INDEX_SCHEMA, FAMILY_SCHEMA}) == 4
assert (SELFCHECK_SCHEMA, VRT_INDEX_SCHEMA, RENDER_MANIFEST_SCHEMA_REV) == (1, 1, 1)
print("test_schema_constants 3/3 ok")
