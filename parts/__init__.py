"""部位化绑骨的部位插件集：每个部位一个模块，自带骨声明/认领/权重/允许骨集 + selftest。"""
from . import core, skirt, hair, arm, leg, headneck, torso

# 认领顺序即优先级：先到先得，前者不会被后者抢走
ORDER = [core.Skeleton, skirt.Skirt, hair.Hair, arm.Arm, leg.Leg, headneck.HeadNeck, torso.Torso]
PARTS = ORDER
