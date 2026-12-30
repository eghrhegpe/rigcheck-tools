// spring_probe 的无头 node 运行时测量实现（docs/1114 T5 固化件）。
//
// 两层输出（JSON 打到 stdout，日志走 stderr）：
//   parse   引擎读回：humanoid 命中骨、spring 链/节/参数（stiffness/dragForce/
//           gravityPower/gravityDir/hitRadius）、collider 数与分组——与纯 Python
//           解析层交叉核对用。
//   runtime 固定步长 N 帧：前 staticFrames 帧静止量重力垂落；第 staticFrames+1
//           帧 driveBone 绕 Z 阶跃 stepDeg；再跑 stepFrames 帧逐帧记录 tip 世界坐标；
//           另起一个 no-update 实例作纯 FK rigid 参考轨，算超调/残余。
//
// 不引 GPU / 渲染：只 new 场景树 + springBoneManager 求解，不建 renderer。
//
// 依赖：three、@pixiv/three-vrm（版本见 README / baseline.json）。模块目录由
// Python 侧按 `--modules` 传入（--node-modules 参数 → RIGCHECK_SPRING_NODE_MODULES
// 环境变量 → 仓内 .work/spring_node_deps/node_modules），本文件不写死 node_modules 路径。
//
// 用法（一般不直跑，由 spring_probe.py 调起）：
//   node measure.mjs --glb x.vrm.glb --modules <node_modules 绝对路径>
//     [--tip hair_3] [--drive-bone hips] [--static-frames 60] [--step-frames 120]
//     [--step-deg 20] [--dt 0.0166667]
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));

function argvFlag(name, fallback) {
  const i = process.argv.indexOf(`--${name}`);
  if (i < 0 || i + 1 >= process.argv.length) return fallback;
  return process.argv[i + 1];
}

const GLB = argvFlag('glb', '');
const MODULES = argvFlag('modules', '');
const TIP_NAME = argvFlag('tip', '');
const DRIVE_BONE = argvFlag('drive-bone', 'hips');
const STATIC_FRAMES = Number(argvFlag('static-frames', '60'));
const STEP_FRAMES = Number(argvFlag('step-frames', '120'));
const STEP_DEG = Number(argvFlag('step-deg', '20'));
const DT = Number(argvFlag('dt', String(1 / 60)));
const TOTAL = STATIC_FRAMES + STEP_FRAMES;
const ALL_TIPS = process.argv.includes('--all-tips');

if (!GLB) {
  console.error('用法错误：缺少 --glb <vrm.glb>');
  process.exit(2);
}
if (!MODULES) {
  console.error('用法错误：缺少 --modules <node_modules 绝对路径>');
  process.exit(2);
}

function depPath(...parts) {
  const p = path.join(MODULES, ...parts);
  if (!fs.existsSync(p)) {
    console.error(`找不到依赖：${p}\n请先在仓内安装：` +
      `npm --prefix .work/spring_node_deps install three@0.187.0 @pixiv/three-vrm@3.6.1`);
    process.exit(2);
  }
  return pathToFileURL(p).href;
}

globalThis.self ??= globalThis;  // GLTFLoader 在 node 下引用 self
const THREE = await import(depPath('three', 'build', 'three.module.js'));
const { GLTFLoader } = await import(
  depPath('three', 'examples', 'jsm', 'loaders', 'GLTFLoader.js'));
const { VRMLoaderPlugin } = await import(
  depPath('@pixiv', 'three-vrm', 'lib', 'three-vrm.module.js'));

const REQUIRED_BONES = [
  'hips', 'spine', 'head',
  'leftUpperLeg', 'leftLowerLeg', 'leftFoot',
  'rightUpperLeg', 'rightLowerLeg', 'rightFoot',
  'leftUpperArm', 'leftLowerArm', 'leftHand',
  'rightUpperArm', 'rightLowerArm', 'rightHand',
];

function readJsonChunk(glbPath) {
  const b = fs.readFileSync(glbPath);
  if (b.length < 20 || b.subarray(0, 4).toString() !== 'glTF') {
    throw new Error(`不是 GLB：${glbPath}`);
  }
  const jlen = b.readUInt32LE(12);
  return JSON.parse(b.subarray(20, 20 + jlen).toString('utf-8'));
}

// 无头 node 下 GLTFLoader 会尝试解码 103 张内嵌贴图（self 未定义直接崩）。
// 测量只需要节点/蒙皮/spring，贴图与采样器一律剥掉：JSON 段重建，BIN 原样保留。
function stripTextures(buf) {
  if (buf.subarray(0, 4).toString() !== 'glTF') return buf;
  const total = buf.readUInt32LE(8);
  const jlen = buf.readUInt32LE(12);
  const doc = JSON.parse(buf.subarray(20, 20 + jlen).toString('utf-8'));
  const off = 20 + jlen;
  let bin = Buffer.alloc(0);
  if (off + 8 <= total) {
    const clen = buf.readUInt32LE(off);
    if (buf.readUInt32LE(off + 4) === 0x004E4942) bin = buf.subarray(off + 8, off + 8 + clen);
  }
  delete doc.images; delete doc.textures; delete doc.samplers;
  for (const m of doc.materials || []) {
    for (const k of Object.keys(m)) {
      const v = m[k];
      if (v && typeof v === 'object' && ('index' in v)) delete m[k];
    }
    if (m.pbrMetallicRoughness) {
      for (const k of Object.keys(m.pbrMetallicRoughness)) {
        const v = m.pbrMetallicRoughness[k];
        if (v && typeof v === 'object' && ('index' in v)) delete m.pbrMetallicRoughness[k];
      }
    }
  }
  if (doc.extensionsUsed) doc.extensionsUsed = doc.extensionsUsed.filter((e) => !e.startsWith('KHR_texture'));
  let txt = Buffer.from(JSON.stringify(doc), 'utf-8');
  while (txt.length % 4) txt = Buffer.concat([txt, Buffer.from(' ')]);
  const chunks = [Buffer.alloc(8), txt];
  chunks[0].writeUInt32LE(txt.length, 0); chunks[0].writeUInt32LE(0x4E4F534A, 4);
  if (bin.length) {
    const pad = (4 - (bin.length % 4)) % 4;
    const body = pad ? Buffer.concat([bin, Buffer.alloc(pad)]) : bin;
    const h = Buffer.alloc(8);
    h.writeUInt32LE(body.length, 0); h.writeUInt32LE(0x004E4942, 4);
    chunks.push(h, body);
  }
  const body = Buffer.concat(chunks);
  const head = Buffer.alloc(12);
  head.write('glTF', 0, 'ascii'); head.writeUInt32LE(2, 4); head.writeUInt32LE(12 + body.length, 8);
  return Buffer.concat([head, body]);
}

async function loadVrm(glbPath) {
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));
  const buf = stripTextures(fs.readFileSync(glbPath));
  const gltf = await new Promise((resolve, reject) => {
    const ab = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
    loader.parse(ab, '', resolve, reject);
  });
  return gltf;
}

function tipWorld(vrm, tipName) {
  const tip = vrm.scene.getObjectByName(tipName);
  if (!tip) throw new Error(`场景内找不到 tip 节点 ${tipName}`);
  const v = new THREE.Vector3();
  tip.getWorldPosition(v);
  return { x: v.x, y: v.y, z: v.z };
}

function distMm(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z) * 1000;
}

// ── 解析层证据（引擎读回 + GLB JSON 交叉核对）─────────────────────────────────
function parseEvidence(gltf, vrm, glbPath) {
  const doc = readJsonChunk(glbPath);
  const nodes = doc.nodes || [];

  const boneHits = REQUIRED_BONES.map((name) => ({
    bone: name,
    hit: Boolean(vrm.humanoid && vrm.humanoid.getRawBoneNode(name)),
  }));
  const hitCount = boneHits.filter((b) => b.hit).length;

  const manager = vrm.springBoneManager;
  const joints = manager ? [...manager.joints] : [];
  const engineJoints = joints.map((j) => ({
    bone: j.bone?.name ?? null,
    child: j.child?.name ?? null,
    settings: {
      stiffness: j.settings.stiffness,
      dragForce: j.settings.dragForce,
      gravityPower: j.settings.gravityPower,
      gravityDir: j.settings.gravityDir.toArray(),
      hitRadius: j.settings.hitRadius,
    },
  }));

  const sb = doc.extensions?.VRMC_springBone ?? {};
  const jsonSprings = sb.springs ?? [];
  const chains = jsonSprings.map((s) => ({
    name: s.name ?? null,
    jointCount: (s.joints ?? []).length,
    joints: (s.joints ?? []).map((j) => {
      const nm = (typeof j.node === 'number' && nodes[j.node]) ? nodes[j.node].name : null;
      return {
        node: j.node,
        name: nm,
        stiffness: j.stiffness,
        dragForce: j.dragForce,
        gravityPower: j.gravityPower,
        gravityDir: j.gravityDir,
        hitRadius: j.hitRadius,
      };
    }),
    colliderGroups: s.colliderGroups ?? [],
  }));

  const colliders = (sb.colliders ?? []).map((c) => ({
    node: c.node,
    name: (typeof c.node === 'number' && nodes[c.node]) ? nodes[c.node].name : null,
    shape: c.shape ?? null,
  }));
  const colliderGroups = (sb.colliderGroups ?? []).map((g) => ({
    name: g.name ?? null,
    colliders: (g.colliders ?? []).map((ref) => {
      const c = colliders[Number.isInteger(ref) ? ref : ref?.collider];
      return c ? c.name : null;
    }),
  }));

  return {
    glb: path.basename(glbPath),
    humanoid: { requiredTotal: REQUIRED_BONES.length, hitCount, bones: boneHits },
    spring: {
      chainCount: chains.length,
      engineJointCount: joints.length,
      chains,
      engineJoints,
      colliderCount: colliders.length,
      colliders,
      colliderGroups,
    },
    meta: vrm.meta ? {
      name: vrm.meta.name,
      authors: vrm.meta.authors,
      licenseUrl: vrm.meta.licenseUrl,
    } : null,
  };
}

function resolveTipName(vrm, parse) {
  if (TIP_NAME) return TIP_NAME;
  // 默认取首链末节 joint（JSON 链顺序即悬挂顺序；引擎 joints 数组顺序不保证）。
  const last = parse.spring.chains[0]?.joints.at(-1);
  if (last?.name) return last.name;
  throw new Error('未指定 --tip，且 JSON 里读不到 spring joint 节点名');
}

// ── 单实例扫描：mode=update 跑 spring 求解；mode=no-update 只刷新世界矩阵（FK 参考）─
async function runInstance(glbPath, tipName, mode) {
  const gltf = await loadVrm(glbPath);
  const vrm = gltf.userData.vrm;
  vrm.scene.updateMatrixWorld(true);
  const p0 = tipWorld(vrm, tipName);
  const series = [{ frame: 0, ...p0 }];

  const stepOnce = () => {
    if (mode === 'update') {
      vrm.update(DT);
    } else {
      vrm.scene.updateMatrixWorld(true);
    }
  };

  for (let f = 1; f <= STATIC_FRAMES; f += 1) {
    stepOnce();
    series.push({ frame: f, ...tipWorld(vrm, tipName) });
  }

  // 阶跃：driveBone 绕 Z +STEP_DEG。autoUpdateHumanBones 默认 true，raw 骨每帧被
  // normalized rig 回写，故走 setNormalizedPose 通道；no-update 参考轨直接写 raw 四元数。
  // 2026-12-11：VRM 导出件里 humanoid 常是**代理骨架**（head / hips / leftUpperArm …），
  // 与蒙皮骨（Head / Hip / L_Upperarm）不是同一批节点 —— 驱动代理，网格纹丝不动，
  // 阶跃读数恒 0.00mm（莲实测，JSON 里 humanBones.head→node 6 'head'，真骨 'Head'→node 47）。
  // 先按真节点名取，取不到再退回 humanoid 通道。
  const bone = vrm.scene.getObjectByName(DRIVE_BONE) || vrm.humanoid.getRawBoneNode(DRIVE_BONE);
  if (!bone) throw new Error(`找不到驱动骨 ${DRIVE_BONE}`);
  const q = new THREE.Quaternion().setFromAxisAngle(
    new THREE.Vector3(0, 0, 1),
    THREE.MathUtils.degToRad(STEP_DEG),
  );
  // 关掉 humanoid 回写，否则每帧 update() 会用 normalized 覆盖我们写进 raw 的旋转
  if (vrm.humanoid) vrm.humanoid.autoUpdateHumanBones = false;
  bone.quaternion.copy(q);

  for (let f = STATIC_FRAMES + 1; f <= TOTAL; f += 1) {
    stepOnce();
    series.push({ frame: f, ...tipWorld(vrm, tipName) });
  }
  return { mode, series, p0 };
}

function metricsOf(run, rigidRun) {
  // 兼容两种入参：{series} 包装 或 裸 series 数组（--all-tips 逐 tip 复用）
  const series = run.series ?? run;
  const rigidSeries = rigidRun.series ?? rigidRun;
  const at = (f) => series.find((s) => s.frame === f);
  const p0 = at(0);
  const pStep = at(STATIC_FRAMES);

  const droopMm = distMm(at(STATIC_FRAMES), p0);
  const droopYMm = (p0.y - at(STATIC_FRAMES).y) * 1000;

  const post = series.filter((s) => s.frame > STATIC_FRAMES);
  const disp = post.map((s) => ({ frame: s.frame, mm: distMm(s, pStep) }));
  const maxDisp = disp.reduce((a, b) => (b.mm > a.mm ? b : a), { frame: -1, mm: 0 });

  const rigidAt = (f) => rigidSeries.find((s) => s.frame === f);
  const residual = post.map((s) => ({ frame: s.frame, mm: distMm(s, rigidAt(s.frame)) }));
  const finalResidualMm = residual[residual.length - 1].mm;

  // 稳定帧：峰值之后，残余进入最终值 ±band 带且之后不再出带的第一帧
  const band = Math.max(2.0, 0.05 * finalResidualMm);
  let settleFrame = null;
  outer: for (let i = 0; i < residual.length; i += 1) {
    if (residual[i].frame <= maxDisp.frame) continue;
    for (let j = i; j < residual.length; j += 1) {
      if (Math.abs(residual[j].mm - finalResidualMm) > band) continue outer;
    }
    settleFrame = residual[i].frame;
    break;
  }

  // 收敛帧：tip 进入阶跃后最终位置 ±2mm 带且之后不再出带的第一帧（滞后收敛口径）
  const finalPost = at(TOTAL);
  let lagSettleFrame = null;
  outer2: for (const s of post) {
    for (let k = s.frame; k <= TOTAL; k += 1) {
      const sk = series.find((x) => x.frame === k);
      if (distMm(sk, finalPost) > 2.0) continue outer2;
    }
    lagSettleFrame = s.frame;
    break;
  }

  const rigidMax = rigidSeries
    .filter((s) => s.frame > STATIC_FRAMES)
    .map((s) => distMm(s, rigidAt(STATIC_FRAMES)))
    .reduce((a, b) => (b > a ? b : a), 0);

  return {
    droopMm,
    droopYMm,
    stepMaxDispMm: maxDisp.mm,
    stepPeakFrame: maxDisp.frame,
    overshootVsRigidMm: maxDisp.mm - rigidMax,
    settleFrame,
    lagSettleFrame,
    finalResidualVsRigidMm: finalResidualMm,
  };
}

function pkgVersion(pkgDir) {
  try {
    return JSON.parse(fs.readFileSync(path.join(pkgDir, 'package.json'))).version;
  } catch {
    return null;
  }
}

// ── 多 tip 扫描（--all-tips）：一次装配，同帧记录所有链梢，逐链出读数 ──────────
async function runMultiTips(glbPath, tipNames, mode) {
  const gltf = await loadVrm(glbPath);
  const vrm = gltf.userData.vrm;
  vrm.scene.updateMatrixWorld(true);
  const series = Object.fromEntries(tipNames.map((t) => [t, [{ frame: 0, ...tipWorld(vrm, t) }]]));
  const stepOnce = () => {
    if (mode === 'update') vrm.update(DT);
    else vrm.scene.updateMatrixWorld(true);
  };
  for (let f = 1; f <= STATIC_FRAMES; f += 1) {
    stepOnce();
    for (const t of tipNames) series[t].push({ frame: f, ...tipWorld(vrm, t) });
  }
  const bone = vrm.scene.getObjectByName(DRIVE_BONE) || vrm.humanoid.getRawBoneNode(DRIVE_BONE);
  if (!bone) throw new Error(`找不到驱动骨 ${DRIVE_BONE}`);
  const q = new THREE.Quaternion().setFromAxisAngle(
    new THREE.Vector3(0, 0, 1), THREE.MathUtils.degToRad(STEP_DEG));
  if (vrm.humanoid) vrm.humanoid.autoUpdateHumanBones = false;
  bone.quaternion.copy(q);
  for (let f = STATIC_FRAMES + 1; f <= TOTAL; f += 1) {
    stepOnce();
    for (const t of tipNames) series[t].push({ frame: f, ...tipWorld(vrm, t) });
  }
  return series;
}

async function main() {
  const glbPath = path.resolve(GLB);
  const gltf = await loadVrm(glbPath);
  const vrm = gltf.userData.vrm;
  const parse = parseEvidence(gltf, vrm, glbPath);
  const tipName = resolveTipName(vrm, parse);

  const exp = await runInstance(glbPath, tipName, 'update');
  const rigid = await runInstance(glbPath, tipName, 'no-update');
  const metrics = metricsOf(exp, rigid);

  let perTip = null;
  if (ALL_TIPS) {
    const tipNames = parse.spring.chains.map((c) => c.joints.at(-1)?.name).filter(Boolean);
    const expAll = await runMultiTips(glbPath, tipNames, 'update');
    const rigidAll = await runMultiTips(glbPath, tipNames, 'no-update');
    perTip = parse.spring.chains.map((c, i) => {
      const t = c.joints.at(-1)?.name;
      return {
        chain: c.name,
        tip: t,
        jointCount: c.jointCount,
        ...metricsOf(expAll[t], rigidAll[t]),
      };
    });
  }

  const version = {
    node: process.version,
    three: pkgVersion(path.join(MODULES, 'three')),
    threeVrm: pkgVersion(path.join(MODULES, '@pixiv', 'three-vrm')),
  };

  const out = {
    version,
    config: {
      dt: DT,
      staticFrames: STATIC_FRAMES,
      stepFrames: STEP_FRAMES,
      totalFrames: TOTAL,
      stepDeg: STEP_DEG,
      driveBone: DRIVE_BONE,
      tip: tipName,
    },
    parse,
    runtime: {
      metrics,
      perTip,
      series: exp.series,
      rigidSeries: rigid.series,
    },
  };
  process.stdout.write(JSON.stringify(out) + '\n');
}

main().catch((e) => {
  console.error(e && e.stack ? e.stack : String(e));
  process.exit(1);
});
