"""探针集策略测试：钉住「role 决定弯臂，权重不参与」。"""
import probe_policy as pp


def test_sleeve_gets_arms_even_without_arm_weights():
    """再现 unicorn cloth_top：窄基底把臂骨摘了，探针也必须仍是 7 根。"""
    # bones=None = 不知道骨架有哪些骨 → 不下裁剪，按 role 给全
    p = pp.probes_for("cloth_upper", side="L", bones=None)
    assert len(p) == 7
    assert "DEF-upper_arm.L" in p and "DEF-forearm.R" in p


def test_non_arm_roles_stay_torso_only():
    p = pp.probes_for("cloth_skirt", bones={"DEF-spine.002", "DEF-upper_arm.L"})
    assert p == ("DEF-spine.002",)


def test_bones_argument_only_clips_to_armature():
    p = pp.probes_for("accessory_sleeve", bones={"DEF-spine.003", "DEF-upper_arm.L"})
    assert p == ("DEF-spine.003", "DEF-upper_arm.L")


if __name__ == "__main__":
    fns = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for k, v in fns:
        v()
        print("ok  " + k)
    print(f"{len(fns)} 项全过")
