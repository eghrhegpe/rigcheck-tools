// GLB 材质/贴图结构检查。口径对齐 tools/glb/glb_texture_peek.py 与 tools/glb/glb_uv_peek.py：
// 只读容器里的 PNG/JPEG 头，不解码像素；外链、扩展来源和未验证尺寸都必须显式进 skipped。

const SOF_MARKERS = new Set([0xC0,0xC1,0xC2,0xC3,0xC5,0xC6,0xC7,0xC9,0xCA,0xCB,0xCD,0xCE,0xCF]);
const PBR_SLOTS = [
  ['baseColor', [['pbrMetallicRoughness', 'baseColorTexture']]],
  ['metalRough', [['pbrMetallicRoughness', 'metallicRoughnessTexture']]],
  ['normal', [['normalTexture'], ['normalMap']]],
  ['emissive', [['emissiveTexture']]],
  ['occlusion', [['occlusionTexture']]],
];
const KNOWN_IMAGE_EXTENSIONS = new Set(['KHR_texture_basisu', 'EXT_texture_webp', 'MSFT_texture_dds']);

const uint = n => Number.isSafeInteger(n) && n >= 0;
const objectAt = (arr, i) => uint(i) && Array.isArray(arr) && i < arr.length ? arr[i] : null;
const isPowerOfTwo = n => n > 0 && Number.isInteger(n) && (n & (n - 1)) === 0;

function pngSize(data, offset, length) {
  if (length < 24) return null;
  const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  for (let i = 0; i < sig.length; i++) if (data.getUint8(offset + i) !== sig[i]) return null;
  if (data.getUint32(offset + 12, false) !== 0x49484452) return null;
  const w = data.getUint32(offset + 16, false), h = data.getUint32(offset + 20, false);
  return w > 0 && h > 0 ? {w, h} : null;
}

function jpegSize(data, offset, length) {
  if (length < 3 || data.getUint8(offset) !== 0xff || data.getUint8(offset + 1) !== 0xd8 ||
    data.getUint8(offset + 2) !== 0xff) return null;
  let i = 2;
  while (i + 9 < length) {
    if (data.getUint8(offset + i) !== 0xff) { i++; continue; }
    const marker = data.getUint8(offset + i + 1);
    if (marker === 0x00 || marker === 0xff) { i++; continue; }
    if (SOF_MARKERS.has(marker)) {
      const h = data.getUint16(offset + i + 5, false), w = data.getUint16(offset + i + 7, false);
      return w > 0 && h > 0 ? {w, h} : null;
    }
    if (marker === 0xd8 || (marker >= 0xd0 && marker <= 0xd9)) { i += 2; continue; }
    const seg = data.getUint16(offset + i + 2, false);
    i += 2 + Math.max(2, seg);
  }
  return null;
}

export function imageSize(data, offset, length) {
  if (length <= 0 || offset + length > data.byteLength) return null;
  return pngSize(data, offset, length) || jpegSize(data, offset, length);
}

function slotAt(material, paths) {
  for (const path of paths) {
    let cur = material;
    for (const key of path) {
      if (!cur || typeof cur !== 'object' || !(key in cur)) { cur = null; break; }
      cur = cur[key];
    }
    if (cur && typeof cur === 'object') return cur;
  }
  return null;
}

function slotImage(textures, images, required, textureIndex) {
  const tex = objectAt(textures, textureIndex);
  if (!tex) return {image: null, reason: 'texture_index'};
  if ('source' in tex) {
    const src = tex.source;
    return objectAt(images, src) ? {image: src, reason: null} : {image: null, reason: 'image_index'};
  }
  const extensions = tex.extensions;
  if (!extensions || typeof extensions !== 'object' || !Object.keys(extensions).length)
    return {image: null, reason: 'image_source'};
  const known = Object.keys(extensions).filter(name => KNOWN_IMAGE_EXTENSIONS.has(name));
  for (const name of known) {
    const binding = extensions[name];
    if (required.has(name) && binding && objectAt(images, binding.source))
      return {image: null, reason: 'extension_source'};
  }
  return {image: null, reason: known.length ? 'extension_source' : 'extension_reference'};
}

export function inspectMaterial(json, data, binStart, bufferLength) {
  const images = Array.isArray(json.images) ? json.images : [];
  const textures = Array.isArray(json.textures) ? json.textures : [];
  const materials = Array.isArray(json.materials) ? json.materials : [];
  const bufferViews = Array.isArray(json.bufferViews) ? json.bufferViews : [];
  const required = new Set((json.extensionsRequired || []).filter(x => (json.extensionsUsed || []).includes(x)));
  const imageInfo = [];
  const baseColors = new Map(), embedded = new Map();
  let externalImages = 0, unknownSizeImages = 0, totalTexels = 0;
  let potOk = true;
  const sizes = new Map();
  for (const im of images) {
    const external = !im || typeof im.uri === 'string' || !uint(im.bufferView);
    let size = null;
    if (external) {
      externalImages++;
    } else {
      const view = objectAt(bufferViews, im.bufferView);
      if (view && view.buffer === 0 && uint(view.byteOffset ?? 0) && uint(view.byteLength) &&
        (view.byteOffset ?? 0) + view.byteLength <= bufferLength) {
        size = imageSize(data, binStart + (view.byteOffset ?? 0), view.byteLength);
      }
    }
    const pot = size ? isPowerOfTwo(size.w) && isPowerOfTwo(size.h) : null;
    if (size && pot) totalTexels += size.w * size.h;
    if (size && pot === false) potOk = false;
    if (!size && !external) unknownSizeImages++;
    if (size) sizes.set(size.w + 'x' + size.h, size);
    imageInfo.push({external, size, pot});
  }
  const textureSizes = new Map();
  for (const [ti, tex] of textures.entries()) {
    const info = imageInfo[tex?.source];
    if (info?.size) textureSizes.set(ti, info.size);
  }
  const matTexSizes = new Map();
  const slotMissing = Object.fromEntries(PBR_SLOTS.map(([name]) => [name, 0]));
  const slotExternal = Object.fromEntries(PBR_SLOTS.map(([name]) => [name, 0]));
  let brokenTextureRefs = 0, unverifiedTextureRefs = 0, usedMaterials = 0;
  for (const mat of materials) {
    for (const [name, paths] of PBR_SLOTS) {
      const ref = slotAt(mat, paths);
      if (!ref) { slotMissing[name]++; continue; }
      const {image, reason} = slotImage(textures, images, required, ref.index);
      if (reason === 'extension_source') unverifiedTextureRefs++;
      else if (reason) brokenTextureRefs++;
      const info = image === null ? null : imageInfo[image];
      if (info?.external) slotExternal[name]++;
    }
  }
  for (const mesh of json.meshes || []) for (const prim of mesh.primitives || []) {
    if (uint(prim.material) && prim.material < materials.length) usedMaterials++;
  }
  return {
    materials: materials.length, textures: textures.length, images: images.length,
    usedMaterials, externalImages, unknownSizeImages, brokenTextureRefs, unverifiedTextureRefs,
    slotMissing, slotExternal, totalTexels,
    vramMb: Math.round(totalTexels * 4 / 1024 / 1024 * 10) / 10,
    potOk: images.length ? potOk : null,
    uniqueSizes: [...sizes.values()].sort((a, b) => b.w * b.h - a.w * a.h),
    textureSizes: Object.fromEntries(textureSizes),
    baseColors,
    materialTextureSizes: new Map(materials.map((mat, mi) => {
      const ref = slotAt(mat, [['pbrMetallicRoughness', 'baseColorTexture']]);
      const image = ref ? slotImage(textures, images, required, ref.index).image : null;
      const size = imageInfo[image]?.size;
      // Only overlay untransformed UV0. Keep external image references offline.
      const matchesUV0 = ref && (ref.texCoord ?? 0) === 0 && !ref.extensions?.KHR_texture_transform;
      if (size && size.w*size.h <= 33554432 && matchesUV0) {
        const bv = bufferViews[images[image].bufferView];
        if (!embedded.has(image)) embedded.set(image, new Uint8Array(data.buffer,
          data.byteOffset + binStart + (bv.byteOffset ?? 0), bv.byteLength));
        baseColors.set(mi, embedded.get(image));
      }
      return [mi, matchesUV0 && size ? size : null];
    })),
  };
}

export function materialFindings(material, {hasTextures = false} = {}) {
  const findings = [];
  const warn = (code, where = {}) => findings.push({code, level: 'WARN', where});
  const info = (code, where = {}) => findings.push({code, level: 'INFO', where});
  if (material.externalImages) warn('TEXTURE_EXTERNAL', {count: material.externalImages});
  if (material.brokenTextureRefs) warn('TEXTURE_REF_BROKEN', {count: material.brokenTextureRefs});
  if (material.unverifiedTextureRefs) warn('TEXTURE_REF_UNVERIFIED', {count: material.unverifiedTextureRefs});
  if (material.unknownSizeImages) warn('IMAGE_SIZE_UNKNOWN', {count: material.unknownSizeImages});
  if (material.potOk === false) warn('TEXTURE_NON_POT');
  if (hasTextures && (material.slotMissing.baseColor || material.slotMissing.metalRough))
    warn('PBR_INCOMPLETE', {count: material.slotMissing.baseColor + material.slotMissing.metalRough});
  if (material.materials > 50) warn('DRAWCALL_BAD', {count: material.materials});
  else if (material.materials > 20) warn('DRAWCALL_WARN', {count: material.materials});
  if (!material.images && material.materials) info('NO_TEXTURES', {count: material.materials});
  return findings;
}
