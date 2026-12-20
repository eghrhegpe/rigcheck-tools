"""部位化绑骨的部位插件集：每个部位一个模块，自带骨声明/认领/权重/允许骨集 + selftest。"""
from core.parts import core
from core.parts import skirt
from core.parts import hair
from core.parts import arm
from core.parts import leg
from core.parts import headneck
from core.parts import torso
from core.parts import contract  # noqa: F401  （公共契约随包导出）

# 认领顺序即优先级：先到先得，前者不会被后者抢走
ORDER = [core.Skeleton, hair.Hair, leg.Leg, skirt.Skirt, arm.Arm, headneck.HeadNeck, torso.Torso]
PARTS = ORDER