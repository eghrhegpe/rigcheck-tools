#!/usr/bin/env bash
# 裙穿透批量跑表：一条命令跑完「变体 × 角度」，只吐一行一行的 SKIRT_ROW，便于汇总。
#
#   ./skirt_sweep.sh <base.blend> <workdir> <variant...>
#
# 变体语法（用逗号拼改造，按顺序执行）：
#   r=0.075        大腿胶囊半径
#   hip=0.09:0.03  髋球（半径:离髋偏移）
#   wf=0.49:0.54:0.6  腰口圈跟腿（zlo:zhi:W）
#   hf=0.41:0.47:0.5  hem 圈跟腿（同上，另一圈）
#   stiff=2.0      刚度倍数（求 SKIRT_* 链）
#   drag=0.95      阻尼下限
# 例：./skirt_sweep.sh base.blend work "r=0.075,hip=0.09:0.03,wf=0.49:0.54:0.6"
set -u

BASE=$1; W=$2; shift 2
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RIG=${RIG:-$SELF_DIR}
if [ -z "${B:-}" ]; then
  for cand in "$SELF_DIR/../.rigcheck-runtime"/blender-*/blender \
              "$SELF_DIR/../_tools"/blender-*/blender; do
    if [ -x "$cand" ]; then B="$cand"; break; fi
  done
fi
B=${B:-$(command -v blender 2>/dev/null || echo blender)}
DEGS=${DEGS:-45 60 90}
mkdir -p "$W/runs"

for V in "$@"; do
  tag=$(printf '%s' "$V" | tr ',=:.' '----' | cut -c1-40)
  cur="$W/v_$tag.blend"
  cp "$BASE" "$cur"
  IFS=',' read -ra OPS <<< "$V"
  ok=1
  for op in "${OPS[@]}"; do
    case $op in
      r=*)     R=${op#r=}
               timeout 240 "$B" -b --factory-startup -P "$RIG/tools/animation/spring_add_thigh_colliders.py" -- "$cur" "$cur.tmp.blend" "$R" 0.26 >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      hip=*)   RS=${op#hip=}; RH=${RS%%:*}; OFF=${RS##*:}
               timeout 240 "$B" -b --factory-startup -P "$RIG/tools/rig/add_sphere.py" -- "$cur" "$cur.tmp.blend" "$RH" "$OFF" >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      wf=*)    P=${op#wf=}; A=${P%%:*}; R2=${P#*:}; ZL=${A}; ZH=${R2%%:*}; WW=${R2##*:}
               timeout 240 "$B" -b "$cur" --factory-startup -P "$RIG/weight/weight_waist_follow.py" -- "$cur.tmp.blend" "$ZL" "$ZH" "$WW" >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      hf=*)    P=${op#hf=}; A=${P%%:*}; R2=${P#*:}; ZL=${A}; ZH=${R2%%:*}; WW=${R2##*:}
               timeout 240 "$B" -b "$cur" --factory-startup -P "$RIG/weight/weight_waist_follow.py" -- "$cur.tmp.blend" "$ZL" "$ZH" "$WW" >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      stiff=*) K=${op#stiff=}; DR=${DR:-0.95}
               STIFF=$K DRAG=$DR timeout 240 "$B" -b "$cur" --factory-startup -P "$W/tune3.py" -- "$cur.tmp.blend" >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      rt=*)    P=${op#rt=}; R=${P%%:*}; TAIL=${P##*:}
               timeout 240 "$B" -b --factory-startup -P "$RIG/tools/animation/spring_add_thigh_colliders.py" -- "$cur" "$cur.tmp.blend" "$R" "$TAIL" >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      hit=*)   HIT=${op#hit=}
               HIT=$HIT timeout 240 "$B" -b "$cur" --factory-startup -P "$W/tune3.py" -- "$cur.tmp.blend" >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      seg=*)   SE=${op#seg=}
               timeout 280 "$B" -b "$cur" --factory-startup -P "$RIG/skirt/skirt_chain5.py" -- "$cur.tmp.blend" "$SE" >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      sph=*)   SP="${op#sph=}"; SPHERES=$(printf '%s' "$SP" | tr '|' ',') SPHERES=$SPHERES \
               timeout 240 "$B" -b --factory-startup -P "$RIG/tools/rig/add_sphere.py" -- "$cur" "$cur.tmp.blend" 0.09 0.03 >/dev/null 2>&1 || ok=0
               mv "$cur.tmp.blend" "$cur" ;;
      *) echo "SKIRT_SWEEP unknown op $op"; ok=0 ;;
    esac
  done
  [ $ok -eq 1 ] || { echo "SKIRT_SWEEP build-fail $V"; continue; }

  for D in $DEGS; do
    out="$W/runs/${tag}_$D"
    DEG=$D timeout 260 "$B" -b --factory-startup -P "$RIG/skirt/skirt_spring_probe.py" -- "$cur" "$out" \
      SPRING=1 FRAMES=60 SHOTS=0 PEN_STEP=3 2>&1 | grep -E "SKIRT_PEN" >/dev/null
    python3 - "$out" "$tag" "$D" "$V" <<'PY'
import json, sys, os
import numpy as np
out, tag, deg, variant = sys.argv[1:5]
p = os.path.join(out, "pen_s.json")
if not os.path.exists(p):
    print("SKIRT_ROW %s %s NA" % (tag, deg)); raise SystemExit
c = json.load(open(p))["curve"]
hold = [r for r in c if 40 <= r["f"] <= 52]
print("SKIRT_ROW %s %s peak_n=%d peak_mm=%.1f hold_n=%.1f hold_mm=%.1f over10=%d var=%s" % (
    tag, deg, max(r["n"] for r in c), max(r["max_mm"] for r in c),
    np.mean([r["n"] for r in hold]), np.mean([r["max_mm"] for r in hold]),
    sum(1 for r in c if r["max_mm"] > 10), variant))
PY
  done
done
