import os, re, sys, glob, json, shutil, datetime, concurrent.futures, subprocess, unicodedata
import urllib.error, urllib.parse, urllib.request
import zipfile as zf_mod

# ==============================================================================
# AUTO_SYNC_SAPO.PY (v60 - FIX MODEL GEMINI 3.1/2.5 IMAGE 2026 + TU DONG LISTMODELS & CHAN DOAN TRANG THAI API KEY TRUC TIEP)
# Chi loc & hien thi duy nhat ma PK Giay Dep tren Sapo • An thanh danh muc thua
# ==============================================================================

MIN_TOTAL_STOCK = 4  # Tong ton thuc te tai 5 kho (3 cua hang + Kho tong Havana + Kho Havana Online) > 3 (tuc >= 4)
MIN_VARIANT_STOCK = 1
VALID_5_WAREHOUSES = {'wh_havana', 'wh_online', 'wh_pct', 'wh_auco', 'wh_leduan'}
COMMON_PK_DISCOUNT_PCT = 0  # Doi thanh 10, 15, 20... neu muon ap % giam chung toan bo PK
DOMAIN = os.environ.get("SAPO_DOMAIN", "havanago.mysapogo.com").strip()
PK_CODE_RX = re.compile(r"\b(PK\d{1,5})\b", re.I)
SKU_REGEX = re.compile(r"^([A-Z]{1,5}\d{1,5})", re.I)
EXCLUDED_SKUS = {"LEN374", "QJ358"}
SUFFIX_COLOR_MAP = {
    "D": "Đen", "DEN": "Đen", "DE": "Đen", "T": "Trắng", "TR": "Trắng",
    "XDU": "Xanh Dương", "XDE": "Xanh Đen", "XLA": "Xanh Lá", "XA": "Xám",
    "XM": "Xám", "XAM": "Xám", "H": "Hồng", "V": "Vàng", "N": "Nâu",
    "NN": "Nâu Nhạt", "NB": "Nâu Bò", "ND": "Nâu Đậm", "K": "Kem", "G": "Ghi",
    "DO": "Đỏ", "TI": "Tím", "R": "Rêu", "REU": "Rêu", "B": "Be", "BE": "Be",
    "C": "Cam", "BAC": "Bạc", "VANG": "Vàng",
}
SAPO_IMG_RX = re.compile(r"(dktcdn\.net|mysapogo\.com|sapo\.vn|sapogo\.com|sapocdn\.net|amazonaws\.com|cloudfront\.net)", re.I)
IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".jfif", ".avif", ".gif", ".bmp")
VID_EXTS = (".mp4", ".mov", ".webm", ".m4v")
SKIP_DIRS = {".git", ".github", "functions", "__pycache__", "node_modules"}
PK_KNOWN_SUBTYPES = {
    "PK822": "Mũ", "PK887": "Túi xách", "PK893": "Mũ", "PK894": "Mũ",
    "PK897": "Phụ kiện", "PK898": "Túi xách", "PK976": "Túi xách", "PK995": "Túi xách",
    "PK997": "Túi xách", "PK999": "Túi xách", "PK1006": "Giày", "PK1027": "Túi xách", "PK1032": "Giày",
}

CF_STOCK_JS_V42 = r"""// Cloudflare Pages Function: /api/stock (v42 ONLY PK Accessories 10-13/12)
const MIN_TOTAL_STOCK = 4; // Tong 5 kho > 3 (>= 4)
const MIN_VARIANT_STOCK = 1;
const VALID_5_WAREHOUSES = new Set(["wh_havana", "wh_online", "wh_pct", "wh_auco", "wh_leduan"]);
const EXCLUDED_SKUS = new Set(["LEN374", "QJ358"]);
const GITHUB_REPO_SLUG = "moonchuyensi-cmd/havana-sale";

function isPkSku(code) {
  return /^PK\d{1,5}$/i.test(String(code || "").trim());
}

function classifyPkSub(name, sub, variants) {
  const szJoin = Array.isArray(variants) ? variants.map((v) => String((v && v.size) || "")).join(" ") : "";
  const h = (String(sub || "") + " " + String(name || "")).toLowerCase();
  const hasShoeWord = /(giày|giay|dép|dep|guốc|guoc|sandal|xăng\s*đan|sục|suc|boot|bốt|cao\s*gót|búp\s*bê|bup\s*be|sneaker|loafer|mary\s*jane|oxford|mule|slip[\s\-]*on|slingback|tông|lê\s*nơ|quai\s*ngang|quai\s*hậu|đế\s*bệt|mũi\s*vuông|mũi\s*nhọn)/i.test(h);
  const hasBagHatWord = /(túi|\bví\b|balo|ba lô|clutch|tote|đeo chéo|kẹp nách|cầm tay|cardholder|\bmũ\b|\bnón\b|kẹp tóc|băng đô|khăn|thắt lưng|\btất\b|\bvớ\b|kính|vòng|nhẫn|bông tai|dây chuyền|cài áo)/i.test(h);
  const hasShoeSize = /(^|\D)(35|36|37|38|39|40)(\D|$)/.test(szJoin);
  if (hasShoeWord || (!hasBagHatWord && hasShoeSize)) return ["PK_GIAY_DEP", "Giày dép"];
  return ["OTHER_PK", "Khác"];
}

function varStore3Sum(stObj) {
  if (!stObj || typeof stObj !== "object") return 0;
  let s = 0;
  for (const k of VALID_5_WAREHOUSES) s += Math.max(0, Number(stObj[k]) || 0);
  return s;
}

function filterVars(arr) {
  if (!Array.isArray(arr)) return [];
  const ord = [], mp = {};
  for (const v of arr) {
    if (!v) continue;
    const sz = String(v.size || "Freesize").trim() || "Freesize";
    if (!mp[sz]) { ord.push(sz); mp[sz] = {}; }
    for (const [w, q] of Object.entries(v.stocks || {})) {
      mp[sz][w] = (mp[sz][w] || 0) + Math.max(0, Number(q) || 0);
    }
  }
  return ord.filter((sz) => varStore3Sum(mp[sz]) >= MIN_VARIANT_STOCK)
            .map((sz) => ({ size: sz, stocks: mp[sz] }));
}

function calcTot(p) {
  return (p && Array.isArray(p.variants))
    ? p.variants.reduce((s, v) => s + varStore3Sum(v.stocks || {}), 0)
    : 0;
}

export async function onRequestGet(context) {
  const { request, env } = context;
  const baseAsset = await env.ASSETS.fetch(new URL("/sapo_5_kho.json", request.url));
  if (!baseAsset.ok) {
    return new Response(JSON.stringify({ error: "Missing sapo_5_kho.json" }), {
      status: 404, headers: { "content-type": "application/json; charset=utf-8" }
    });
  }
  const payload = await baseAsset.json();
  let saleRules = null;
  try {
    const rAsset = await env.ASSETS.fetch(new URL("/sale_rules.json", request.url));
    if (rAsset.ok) saleRules = await rAsset.json();
  } catch (_) {}

  try {
    const ghRes = await fetch(`https://api.github.com/repos/${GITHUB_REPO_SLUG}/releases/tags/live-stock`, {
      headers: { "Accept": "application/vnd.github+json", "User-Agent": "havana-cf-v42" }
    });
    if (ghRes.ok) {
      const rel = await ghRes.json();
      const feed = rel && rel.body ? JSON.parse(rel.body) : null;
      if (feed && feed.items && Array.isArray(feed.warehouses)) {
        const fEp = Number(feed.synced_epoch || 0), bEp = Number(payload.synced_epoch || 0);
        if (fEp >= bEp && Array.isArray(payload.products)) {
          const whIds = feed.warehouses.map((w) => w.id);
          payload.warehouses = feed.warehouses;
          const seen = new Set();
          for (const it of payload.products) {
            const c = String(it.sku || "").trim().toUpperCase().split("-")[0];
            seen.add(c);
            const fe = feed.items[c];
            if (fe && Array.isArray(fe.v)) {
              const built = fe.v.map(([sz, qa]) => {
                const st = {};
                whIds.forEach((w, i) => { st[w] = Number((qa && qa[i]) || 0); });
                return { size: sz || "Freesize", stocks: st };
              });
              if (built.length > 0 || !it.excel_override) it.variants = built;
              if (fe.n) it.name = fe.n;
              if (fe.p > 0 && !(saleRules && saleRules[c] && saleRules[c].salePrice > 0)) {
                it.salePrice = Number(fe.p);
                it.origPrice = Math.max(Number(fe.op || fe.p), it.salePrice);
              }
              if (Array.isArray(fe.si) && fe.si.length && (!Array.isArray(it.sapoImages) || !it.sapoImages.length)) {
                it.sapoImages = fe.si;
              }
            }
          }
          for (const [c, fe] of Object.entries(feed.items)) {
            if (!seen.has(c) && isPkSku(c) && !EXCLUDED_SKUS.has(c) && Array.isArray(fe.v) && fe.v.length) {
              const r = (saleRules && saleRules[c]) || {};
              const sp = Number(r.salePrice || fe.p || r.origPrice || 0);
              if (sp <= 0) continue;
              const op = Math.max(Number(r.origPrice || fe.op || sp), sp);
              const dp = op > sp ? Math.max(1, Math.round((1 - sp / op) * 100)) : 0;
              const nm = fe.n || ("Phụ kiện Havana " + c);
              const built = fe.v.map(([sz, qa]) => {
                const st = {};
                whIds.forEach((w, i) => { st[w] = Number((qa && qa[i]) || 0); });
                return { size: sz || "Freesize", stocks: st };
              });
              const [catId, subLbl] = classifyPkSub(nm, r.subType || "", built);
              if (catId !== "PK_GIAY_DEP") continue;
              const itemObj = {
                sku: c, name: nm, subType: r.subType || subLbl, category: catId, section: "PK",
                origPrice: op, salePrice: sp, discountPct: dp,
                image: (fe.si && fe.si[0]) || "", images: fe.si || [], sapoImages: fe.si || [],
                video: "", sizeChart: "", variants: built
              };
              if (r.varPrices) itemObj.varPrices = r.varPrices;
              payload.products.push(itemObj);
            }
          }
          payload.synced_at = feed.synced_at || payload.synced_at;
          payload.synced_epoch = fEp || bEp;
          payload.sapo_cookie_expired = Boolean(feed.cookie_expired);
        }
      }
    }
  } catch (_) {}

  if (Array.isArray(payload.products)) {
    payload.products = payload.products.filter((p) => {
      const c = String(p.sku || "").trim().toUpperCase().split("-")[0];
      if (!isPkSku(c) || EXCLUDED_SKUS.has(c)) return false;
      p.section = "PK";
      const r = saleRules && saleRules[c];
      if (r) {
        const sp = Number(r.salePrice || p.salePrice || 0);
        const op = Math.max(Number(r.origPrice || 0), Number(p.origPrice || 0), sp);
        if (sp > 0) p.salePrice = sp;
        if (op > 0) p.origPrice = op;
        if (r.varPrices) p.varPrices = r.varPrices;
        if (r.subType) p.subType = r.subType;
      }
      if (!(Number(p.origPrice) > Number(p.salePrice))) p.origPrice = Number(p.salePrice || 0);
      p.discountPct = (p.origPrice > p.salePrice && p.salePrice > 0)
        ? Math.max(1, Math.round((1 - p.salePrice / p.origPrice) * 100))
        : 0;
      const [catId, subLbl] = classifyPkSub(p.name, p.subType, p.variants);
      if (catId !== "PK_GIAY_DEP") return false;
      p.category = "PK_GIAY_DEP";
      p.subType = "Giày dép";
      p.variants = filterVars(p.variants);
      return p.salePrice > 0 && p.variants.length > 0 && calcTot(p) >= MIN_TOTAL_STOCK;
    });
  }
  payload.sync_source = "v45_only_pk_footwear";
  return new Response(JSON.stringify(payload), {
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store, max-age=0" }
  });
}
"""


CF_TRYON_JS_V57 = r"""// Cloudflare Pages Function: /api/tryon (v60 AI Footwear Virtual Try-On + Auto ListModels + API Key Diagnostic)
// Uses GEMINI_API_KEY configured in Cloudflare Pages Variables & Secrets (or optional X-Gemini-Api-Key header)

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, X-Gemini-Api-Key"
};

const PREFERRED_IMAGE_MODELS_2026 = [
  "gemini-3.1-flash-lite-image",
  "gemini-3.1-flash-image",
  "gemini-3.1-flash-image-preview",
  "gemini-2.5-flash-image",
  "gemini-3-pro-image-preview",
  "gemini-2.5-flash-image-preview"
];

export async function onRequestOptions() {
  return new Response(null, { status: 204, headers: CORS_HEADERS });
}

function cleanApiKey(raw) {
  return String(raw || "").trim().replace(/^["']+|["']+$/g, "").trim();
}

function resolveApiKey(request, env) {
  const headerKey = cleanApiKey(request.headers.get("X-Gemini-Api-Key"));
  if (headerKey) return { apiKey: headerKey, source: "BROWSER_KEY" };
  const envKey = cleanApiKey(env && (env.GEMINI_API_KEY || env.GOOGLE_API_KEY));
  if (envKey) return { apiKey: envKey, source: "CLOUDFLARE_ENV" };
  return { apiKey: "", source: "NONE" };
}

function maskKey(k) {
  if (!k || k.length < 10) return "Chưa có";
  return `${k.slice(0, 6)}...${k.slice(-4)} (${k.length} ký tự)`;
}

function stripDataUri(dataUri) {
  const s = String(dataUri || "").trim();
  const m = s.match(/^data:([^;]+);base64,(.+)$/s);
  if (m) return { mimeType: m[1], data: m[2] };
  return { mimeType: "image/webp", data: s };
}

function formatFriendlyGeminiError(status, rawText, modelName) {
  const txt = String(rawText || "");
  if (status === 400 && /API_KEY_INVALID|API key not valid/i.test(txt)) {
    return {
      code: "INVALID_API_KEY",
      friendly: "Mã GEMINI_API_KEY không hợp lệ hoặc bị cop dư khoảng trắng/ký tự lạ. Hãy tạo lại key AIza... trên Google AI Studio."
    };
  }
  if (status === 403 || /PERMISSION_DENIED|API_KEY_SERVICE_BLOCKED|referer|ip address/i.test(txt)) {
    return {
      code: "PERMISSION_DENIED",
      friendly: `API Key bị chặn quyền truy cập (${status}). Hãy kiểm tra trên Google Cloud/AI Studio xem key có bị giới hạn domain/IP hoặc tắt Generative Language API không.`
    };
  }
  if (status === 429 || /RESOURCE_EXHAUSTED|quota/i.test(txt)) {
    if (/FreeTier|limit:\s*0\b|billing/i.test(txt)) {
      return {
        code: "FREE_TIER_ZERO_IMAGE_QUOTA",
        friendly: "API Key hợp lệ & đã kết nối thành công, nhưng Project trên Google AI Studio đang ở gói Free Tier (Google khóa hạn mức tạo ảnh API = 0 với key miễn phí). Cách mở: vào aistudio.google.com/apikey -> bấm 'Set up Billing' (nâng lên Tier 1) cho Project chứa key này."
      };
    }
    return {
      code: "RATE_LIMITED",
      friendly: `Vượt giới hạn tốc độ gọi ảnh tạm thời trên model ${modelName} (429). Vui lòng đợi 10-15 giây rồi bấm Thử lại.`
    };
  }
  return {
    code: `HTTP_${status}`,
    friendly: `${modelName} (${status}): ${txt.slice(0, 220)}`
  };
}

async function discoverImageModelsForKey(apiKey) {
  try {
    const url = `https://generativelanguage.googleapis.com/v1beta/models?pageSize=100&key=${encodeURIComponent(apiKey)}`;
    const res = await fetch(url, { method: "GET" });
    const txt = await res.text();
    if (!res.ok) {
      const diag = formatFriendlyGeminiError(res.status, txt, "ListModels");
      return { ok: false, status: res.status, error: diag.friendly, code: diag.code, models: [] };
    }
    const data = JSON.parse(txt);
    const allModels = Array.isArray(data && data.models) ? data.models : [];
    const genModels = allModels
      .filter((m) => Array.isArray(m.supportedGenerationMethods) && m.supportedGenerationMethods.includes("generateContent"))
      .map((m) => String(m.name || "").replace(/^models\//, ""))
      .filter(Boolean);

    // Filter image-capable Gemini models (excluding retired 2.0-exp if not returned, keeping all *-image* or *banana* models)
    const discoveredImg = genModels.filter((id) => /image|banana/i.test(id) && !/2\.0-flash-exp/i.test(id));

    // Order by PREFERRED_IMAGE_MODELS_2026 first, then any newly released image models from ListModels
    const ordered = [];
    for (const pref of PREFERRED_IMAGE_MODELS_2026) {
      if (genModels.includes(pref) && !ordered.includes(pref)) ordered.push(pref);
    }
    for (const d of discoveredImg) {
      if (!ordered.includes(d)) ordered.push(d);
    }
    if (!ordered.length) {
      for (const pref of PREFERRED_IMAGE_MODELS_2026) {
        if (!ordered.includes(pref)) ordered.push(pref);
      }
    }
    return { ok: true, status: 200, models: ordered, totalModels: genModels.length };
  } catch (err) {
    return {
      ok: true,
      status: 200,
      models: PREFERRED_IMAGE_MODELS_2026.slice(),
      totalModels: 0,
      note: String((err && err.message) || err)
    };
  }
}

// GET /api/tryon -> Live API Key & Model Availability Diagnostic
export async function onRequestGet(context) {
  const { request, env } = context;
  const { apiKey, source } = resolveApiKey(request, env);
  if (!apiKey) {
    return new Response(JSON.stringify({
      ok: false,
      code: "MISSING_API_KEY",
      keySource: source,
      maskedKey: "Chưa cấu hình",
      message: "Cloudflare chưa nhận được biến GEMINI_API_KEY (hoặc bạn chưa Retry deployment sau khi lưu biến). Bạn cũng có thể dán trực tiếp API Key vào ô bên dưới để dùng ngay."
    }), {
      status: 200,
      headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
    });
  }

  const disc = await discoverImageModelsForKey(apiKey);
  if (!disc.ok) {
    return new Response(JSON.stringify({
      ok: false,
      code: disc.code || "KEY_CHECK_FAILED",
      keySource: source,
      maskedKey: maskKey(apiKey),
      message: disc.error
    }), {
      status: 200,
      headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
    });
  }

  // Probe the top image model with a lightweight text+image-modality ping to verify whether image quota is unlocked (Tier 1) or locked at FreeTier limit=0
  const probeModel = disc.models[0] || "gemini-3.1-flash-lite-image";
  let probeStatus = "READY";
  let probeDetail = `API Key hợp lệ (${maskKey(apiKey)} • Nguồn: ${source === "CLOUDFLARE_ENV" ? "Cloudflare Variables" : "Trình duyệt"}). Đã mở ${disc.models.length} model tạo ảnh: ${disc.models.slice(0, 4).join(", ")}.`;

  try {
    const pUrl = `https://generativelanguage.googleapis.com/v1beta/models/${probeModel}:generateContent?key=${encodeURIComponent(apiKey)}`;
    const pRes = await fetch(pUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        contents: [{ parts: [{ text: "Generate a tiny 16x16 plain white square icon." }] }],
        generationConfig: { responseModalities: ["TEXT", "IMAGE"] }
      })
    });
    if (!pRes.ok) {
      const pTxt = await pRes.text();
      const diag = formatFriendlyGeminiError(pRes.status, pTxt, probeModel);
      probeStatus = diag.code;
      probeDetail = diag.friendly;
    }
  } catch (_) {}

  return new Response(JSON.stringify({
    ok: probeStatus === "READY",
    code: probeStatus,
    keySource: source,
    maskedKey: maskKey(apiKey),
    imageModels: disc.models,
    testedModel: probeModel,
    message: probeDetail
  }), {
    status: 200,
    headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
  });
}

export async function onRequestPost(context) {
  const { request, env } = context;
  try {
    const body = await request.json();
    const { apiKey, source } = resolveApiKey(request, env);

    if (!apiKey) {
      return new Response(JSON.stringify({
        ok: false,
        code: "MISSING_API_KEY",
        error: "Chưa cấu hình GEMINI_API_KEY trên Cloudflare Pages (Settings -> Variables and secrets) hoặc trong tab Prompt 1:1."
      }), {
        status: 200,
        headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
      });
    }

    const refImg = stripDataUri(body.refImageBase64);
    const shoeImg = stripDataUri(body.shoeImageBase64);
    const colorHint = String(body.colorHint || "").trim();
    const sku = String(body.sku || "").trim();
    const prodName = String(body.productName || "").trim();
    const customPrompt = String(body.prompt || "").trim();

    if (!refImg.data || !shoeImg.data) {
      return new Response(JSON.stringify({
        ok: false,
        code: "MISSING_IMAGES",
        error: "Thiếu dữ liệu ảnh tham chiếu hoặc ảnh giày sản phẩm."
      }), {
        status: 400,
        headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
      });
    }

    const strictPrompt = customPrompt || [
      "STRICT 1:1 FOOTWEAR VIRTUAL TRY-ON & PRODUCT INTEGRITY LOCK:",
      "Image 1 is the locked lifestyle reference photo (young woman's lower legs wearing cream ribbed socks with tiny white lace bows, resting by a speckled confetti bedsheet over a textured beige ribbed carpet).",
      `Image 2 is the exact footwear product (${sku} ${prodName}${colorHint ? " — Focus strictly on the '" + colorHint + "' color variant if multiple color pairs appear in Image 2" : ""}).`,
      "TASK: Replace ONLY the pink-and-black striped platform sneakers on both feet in Image 1 with the exact footwear from Image 2.",
      "ABSOLUTE CONSTRAINTS (ZERO HALLUCINATION, ZERO DISTORTION):",
      "1. Preserve 100% of Image 1's legs, skin tone, ankle pose, cream ruffled socks with tiny white lace bows, speckled confetti bedsheet, beige ribbed carpet, natural lighting, and camera angle.",
      "2. Preserve 100% of Image 2's footwear design details: exact toe shape, vamp cut, straps, buckles, bows, lace/piping trim, heel/sole height, sole color, material texture/sheen, and stitching. Do NOT invent extra straps, logos, stripes, or thicker soles.",
      "3. If Image 2 contains handwritten/printed size numbers on the floor (e.g. 35, 36, 37, 38, 39) or shows multiple color pairs side-by-side, ignore all text overlays and put ONLY one matching pair of the requested color naturally onto the left and right feet.",
      "4. Render realistic contact shadows under the soles on the beige ribbed carpet and natural sock-into-shoe fit."
    ].join("\n");

    const disc = await discoverImageModelsForKey(apiKey);
    if (!disc.ok) {
      return new Response(JSON.stringify({
        ok: false,
        code: disc.code || "INVALID_API_KEY",
        keySource: source,
        error: disc.error
      }), {
        status: 200,
        headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
      });
    }

    const candidateModels = disc.models;
    let primaryError = null;
    let fallback404Error = "";

    for (const modelName of candidateModels) {
      const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${modelName}:generateContent?key=${encodeURIComponent(apiKey)}`;
      const payload = {
        contents: [{
          parts: [
            { text: strictPrompt },
            { inlineData: { mimeType: refImg.mimeType, data: refImg.data } },
            { inlineData: { mimeType: shoeImg.mimeType, data: shoeImg.data } }
          ]
        }],
        generationConfig: {
          responseModalities: ["TEXT", "IMAGE"]
        }
      };

      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });

      if (!res.ok) {
        const errTxt = await res.text();
        const diag = formatFriendlyGeminiError(res.status, errTxt, modelName);
        if (diag.code === "INVALID_API_KEY" || diag.code === "PERMISSION_DENIED") {
          return new Response(JSON.stringify({
            ok: false,
            code: diag.code,
            error: diag.friendly
          }), {
            status: 200,
            headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
          });
        }
        if (res.status === 404) {
          fallback404Error = diag.friendly;
        } else if (!primaryError) {
          primaryError = diag;
        }
        continue;
      }

      const data = await res.json();
      const parts = (data && data.candidates && data.candidates[0] && data.candidates[0].content && data.candidates[0].content.parts) || [];
      const imgPart = parts.find((pt) => pt.inlineData && pt.inlineData.data);
      if (imgPart) {
        const outMime = imgPart.inlineData.mimeType || "image/png";
        return new Response(JSON.stringify({
          ok: true,
          model: modelName,
          imageDataUri: `data:${outMime};base64,${imgPart.inlineData.data}`
        }), {
          status: 200,
          headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
        });
      }
      if (!primaryError) {
        primaryError = { code: "NO_IMAGE_PART", friendly: `${modelName}: Model không trả về dữ liệu ảnh.` };
      }
    }

    const finalErr = primaryError ? primaryError.friendly : (fallback404Error || "Không tìm thấy model tạo ảnh khả dụng trên API Key này.");
    const finalCode = primaryError ? primaryError.code : "MODEL_NOT_AVAILABLE";

    return new Response(JSON.stringify({
      ok: false,
      code: finalCode,
      testedModels: candidateModels,
      error: finalErr
    }), {
      status: 200,
      headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
    });
  } catch (err) {
    return new Response(JSON.stringify({
      ok: false,
      code: "SERVER_ERROR",
      error: String((err && err.message) || err)
    }), {
      status: 200,
      headers: { ...CORS_HEADERS, "content-type": "application/json; charset=utf-8" }
    });
  }
}
"""

V44_INDEX_JS_ADDON = r"""/* === v60: HAVANA LUXURY BOUTIQUE + GEMINI 3.1/2.5 IMAGE AUTO-DISCOVERY + LIVE API KEY DIAGNOSTIC === */
    (() => {
    const MIN_STOCK_V44 = 4; // Tong ton thuc te tai 5 kho (3 cua hang + Kho tong Havana + Kho Havana Online) > 3 (tuc >= 4)
    const MIN_VAR_STOCK_V51 = 1; // Moi mau/size hien thi cho khach chon phai con ton thuc te >= 1 tai 5 kho
    const VALID_5_WAREHOUSES_V52 = ["wh_havana", "wh_online", "wh_pct", "wh_auco", "wh_leduan"];
    const FREESHIP_THRESHOLD_V44 = 299000;
    const EXCLUDED_SKUS_V44 = new Set(["LEN374", "QJ358"]);
    const HAVANA_PK_LOGO_URI = "data:image/webp;base64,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";
    const HAVANA_STICKER_BAG_URI = "data:image/webp;base64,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";
    const HAVANA_PK_DEFAULT_POSTER_URI = HAVANA_STICKER_BAG_URI;
    const REPO_DETECTED_POSTER_V44 = "__REPO_POSTER_REL__";
    const PK_POSTER_CANDIDATES_V44 = [
      REPO_DETECTED_POSTER_V44,
      "./images/poster_pk.jpg",
      "./images/poster_pk.jpeg",
      "./images/poster_pk.jpg.jpeg",
      "./images/poster_pk.png",
      "./images/poster_pk.webp",
      "./poster_pk.jpg",
      "./poster_pk.jpeg",
      "./poster_pk.jpg.jpeg",
      "./poster_pk.png",
      "./poster_pk.webp"
    ].filter(Boolean);
    const PK_CATEGORY_DEFS_V44 = [
      { id: "PK_TUI_XACH", vi: "👜 Túi xách", en: "👜 Bags" },
      { id: "PK_GIAY_DEP", vi: "👠 Giày dép", en: "👠 Footwear" },
      { id: "PK_PHU_KIEN", vi: "🧢 Mũ & Phụ kiện", en: "🧢 Hats & Accessories" }
    ];
    const BILL_NOTE_VI_V44 = "📌 Lưu ý: Chương trình Tuần Lễ Giày Dép được tặng miễn phí sản phẩm 0đ là sản phẩm có giá thấp nhất trong đơn. Số lượng mỗi mẫu có hạn nên có thể lệch so với tồn thực tế, nhắn tin lại cho sale bên dưới để được hỗ trợ đặt hàng sớm nhất!";
    const BILL_NOTE_EN_V44 = "📌 Note: During Footwear Week, the free 0đ gift item is the lowest-priced item in your order. Quantities per style are limited and may vary from actual stock — please message our sales rep below for the fastest order support!";
    let v44SyncBusy = false;
    let v44ResolvedPosterUrl = HAVANA_PK_DEFAULT_POSTER_URI;

    if (location.hash || location.search.toLowerCase().includes("tab=")) {
      try { history.replaceState(null, "", location.pathname); } catch (_) {}
    }

    if (!document.getElementById("v47BeVietnamFont")) {
      const fl = document.createElement("link");
      fl.id = "v47BeVietnamFont";
      fl.rel = "stylesheet";
      fl.href = "https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:ital,wght@0,500;0,600;0,700;0,800;0,900;1,700&display=swap";
      document.head.appendChild(fl);
    }

    if (!document.getElementById("v44PkLaunchStyle")) {
      ["v37CleanUiStyle", "v38CleanUiStyle", "v39CleanUiStyle", "v41AthOnlyStyle", "v42PkOnlyStyle", "v43PkLaunchStyle"].forEach((id) => document.getElementById(id)?.remove());
      const st = document.createElement("style");
      st.id = "v44PkLaunchStyle";
      st.textContent = `
        :root {
          --havana-mint: #8AD2D1 !important;
          --havana-mint-soft: #EEF9F8 !important;
          --havana-cream: #F5F5E8 !important;
          --havana-teal: #3B9B96 !important;
          --havana-teal-dark: #155E59 !important;
          --font-sans: 'Be Vietnam Pro', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif !important;
        }
        html, body, button, input, select, textarea,
        .v44-poster-dialog, .v44-poster-dialog *,
        .v46-gif-stage, .v46-gif-stage * {
          font-family: 'Be Vietnam Pro', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif !important;
          -webkit-font-smoothing: antialiased;
          text-rendering: optimizeLegibility;
        }
        body {
          background: linear-gradient(180deg, #F4FBF9 0%, #F9FAF6 42%, #F2F9F8 100%) !important;
        }
        header, .topbar, .site-header {
          background: rgba(255, 255, 255, 0.94) !important;
          border-bottom: 1.5px solid rgba(138, 210, 209, 0.65) !important;
          backdrop-filter: blur(12px);
        }
        #mainBrandTitle { color: #155E59 !important; font-weight: 900 !important; letter-spacing: -0.01em; }
        #subBrandText { color: #0F766E !important; font-weight: 700 !important; }
        #mainCatalogTabs, #catFilters, #tierFilters, #v37CountdownBadge, #v38CountdownBadge, #v39CountdownBadge { display: none !important; }

        .v44-brand-logo-img {
          width: 46px; height: 46px; border-radius: 50%; object-fit: cover;
          box-shadow: 0 4px 12px rgba(59, 155, 150, 0.28);
          border: 2px solid #F5F5E8; flex-shrink: 0; background: #8AD2D1;
        }

        .v44-promo-banner {
          margin: 4px 0 10px; padding: 9px 14px; border-radius: 14px;
          background: linear-gradient(135deg, #EEF9F8 0%, #FAF9F2 100%);
          border: 1.5px solid #8AD2D1;
          box-shadow: 0 4px 14px rgba(21, 94, 89, 0.05);
          display: flex; flex-direction: column; gap: 7px;
        }
        .v44-promo-top {
          display: flex; align-items: center; justify-content: center; gap: 7px; flex-wrap: wrap;
        }
        .v44-promo-pills {
          display: flex; align-items: center; justify-content: center; gap: 6px; flex-wrap: wrap;
        }
        .v44-badge-main {
          background: linear-gradient(135deg, #2B8A85 0%, #155E59 100%);
          color: #F5F5E8; font-weight: 800; font-size: 12px; padding: 4px 11px;
          border-radius: 999px; white-space: nowrap;
        }
        .v44-badge-sub {
          background: #FFFFFF; color: #155E59; border: 1px solid #8AD2D1;
          font-weight: 700; font-size: 11.8px; padding: 3.5px 10px; border-radius: 999px; white-space: nowrap;
        }
        .v44-badge-ship {
          background: #FEF3C7; color: #92400E; border: 1px solid #FCD34D;
          font-weight: 800; font-size: 11.8px; padding: 3.5px 10px; border-radius: 999px; white-space: nowrap;
        }
        .v44-progress-slim {
          display: flex; flex-direction: column; gap: 5px;
          padding-top: 6px; border-top: 1px dashed rgba(138, 210, 209, 0.75);
        }
        .v44-prog-slim-row {
          display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
          font-size: 12px; font-weight: 700; color: #155E59;
        }
        .v44-prog-bar-bg {
          width: 100%; height: 5px; border-radius: 999px; background: #E2E8F0; overflow: hidden;
        }
        .v44-prog-bar-fill {
          height: 100%; border-radius: 999px;
          background: linear-gradient(90deg, #8AD2D1 0%, #2B8A85 60%, #155E59 100%);
          transition: width 0.3s ease;
        }

        #catFilters { display: none !important; }
        #catFilters .pill-btn {
          border-radius: 999px !important; font-weight: 800 !important;
          border: 1.5px solid rgba(138, 210, 209, 0.85) !important;
          background: #FFFFFF !important; color: #155E59 !important;
          transition: all 0.2s ease !important;
        }
        #catFilters .pill-btn.active {
          background: linear-gradient(135deg, #3B9B96 0%, #155E59 100%) !important;
          color: #F5F5E8 !important; border-color: #155E59 !important;
          box-shadow: 0 6px 16px rgba(21, 94, 89, 0.24) !important;
        }
        #tierFilters.v44-tier-hidden { display: none !important; }
        #custNoteInput { display: none !important; }
        #scrollSentinel { display: none !important; }
        /* Ẩn nút gạt "Còn tồn" thừa trên thanh tìm kiếm & ẩn hoàn toàn khung Tồn 5 kho trên thẻ sản phẩm */
        label:has(#onlyInStockText), button:has(#onlyInStockText), #onlyInStockToggle,
        .stock-panel, .stock-box, .stock-list, .warehouse-stock, .wh-list, .stock-breakdown {
          display: none !important;
        }

        .v44-card-pk-tag {
          display: inline-flex; align-items: center; gap: 4px;
          margin-top: 4px; padding: 2px 8px; border-radius: 6px;
          background: #EEF9F8; border: 1px solid #8AD2D1;
          color: #155E59; font-size: 11px; font-weight: 800;
        }

        .v44-poster-backdrop {
          position: fixed; inset: 0; z-index: 2147483000;
          background: rgba(13, 42, 40, 0.76); backdrop-filter: blur(6px);
          display: none; align-items: center; justify-content: center; padding: 14px;
          animation: v44FadeIn 0.22s ease;
        }
        .v44-poster-backdrop.open { display: flex !important; }
        @keyframes v44FadeIn { from { opacity: 0; } to { opacity: 1; } }
        .v44-poster-dialog {
          position: relative; width: 100%; max-width: 420px;
          background: #F5F5E8; border-radius: 22px; overflow: hidden;
          border: 2.5px solid #8AD2D1;
          box-shadow: 0 24px 60px rgba(0, 0, 0, 0.45);
          display: flex; flex-direction: column;
          max-height: 92vh;
        }
        .v44-poster-close {
          position: absolute; top: 10px; right: 10px; z-index: 10;
          width: 34px; height: 34px; border-radius: 50%; border: 1.5px solid rgba(255,255,255,0.7);
          background: rgba(21, 94, 89, 0.88); color: #fff; font-size: 17px; font-weight: 900;
          cursor: pointer; display: flex; align-items: center; justify-content: center;
          box-shadow: 0 4px 12px rgba(0,0,0,0.28);
        }
        .v44-poster-body {
          overflow-y: auto; flex: 1; background: #fff; display: flex; align-items: center; justify-content: center;
        }
        .v44-poster-img {
          width: 100%; max-height: calc(92vh - 68px); height: auto; display: block; object-fit: contain;
        }
        .v44-poster-cta-bar {
          padding: 11px 14px; background: #FFFFFF; border-top: 1px solid rgba(138,210,209,0.65);
          display: flex; align-items: center; justify-content: center;
        }
        .v44-poster-cta-btn {
          width: 100%; padding: 12px 16px; border-radius: 14px; border: none;
          background: linear-gradient(135deg, #3B9B96 0%, #155E59 100%);
          color: #F5F5E8; font-size: 15px; font-weight: 900; cursor: pointer;
          box-shadow: 0 6px 18px rgba(21, 94, 89, 0.3);
        }

        .v44-bill-combo-box {
          margin-top: 8px; padding: 11px 13px; border-radius: 12px;
          background: linear-gradient(135deg, #EEF9F8 0%, #F5F5E8 100%);
          border: 1.5px solid #8AD2D1; color: #155E59; font-size: 13px; line-height: 1.5;
        }

        @media (max-width: 768px) {
          .brand > div > div:last-child { flex-wrap: wrap !important; row-gap: 3px !important; }
          .brand-title { font-size: 15px !important; }
          .v44-brand-logo-img { width: 40px; height: 40px; }
          .v44-promo-banner { padding: 11px 12px; border-radius: 16px; margin: 8px 0 10px; }
          .v44-badge-main { font-size: 11.5px; padding: 4px 10px; }
          .v44-badge-sub, .v44-badge-ship { font-size: 11px; padding: 3px 9px; }
          .v44-poster-dialog { max-width: 370px; border-radius: 20px; }
          #catFilters { flex-wrap: nowrap !important; overflow-x: auto !important; padding-bottom: 4px; -webkit-overflow-scrolling: touch; }
          #catFilters .pill-btn { flex: 0 0 auto; white-space: nowrap; }
        }
      `;
      document.head.appendChild(st);
    }

    // Stop-Motion Collage GIF Style Popup (v46 Cute Animated Cutout Stage)
    if (!document.getElementById("v46CuteGifStyle")) {
      const gs = document.createElement("style");
      gs.id = "v46CuteGifStyle";
      gs.textContent = `
        .v44-poster-dialog {
          max-width: 400px !important; background: #FAF9F4 !important;
          border: 3px solid #FFFFFF !important; outline: 2px solid #8AD2D1 !important;
          border-radius: 26px !important;
          box-shadow: 0 26px 65px rgba(0, 0, 0, 0.46), 0 0 0 6px rgba(138, 210, 209, 0.22) !important;
          animation: v46PopIn 0.46s cubic-bezier(0.34, 1.56, 0.64, 1) !important;
          user-select: none;
        }
        @keyframes v46PopIn {
          0% { opacity: 0; transform: scale(0.82) translateY(22px) rotate(-2deg); }
          70% { opacity: 1; transform: scale(1.02) translateY(-3px) rotate(0.4deg); }
          100% { opacity: 1; transform: scale(1) translateY(0) rotate(0deg); }
        }
        .v46-gif-stage {
          position: relative; width: 100%; overflow: hidden; cursor: pointer;
          padding: 14px 0 0;
          background-color: #FAF9F4;
          background-image:
            linear-gradient(to right, rgba(21,94,89,0.055) 1px, transparent 1px),
            linear-gradient(to bottom, rgba(21,94,89,0.055) 1px, transparent 1px);
          background-size: 22px 22px;
        }
        .v46-mint-wedge1 {
          position: absolute; inset: 0; pointer-events: none; z-index: 1;
          background: linear-gradient(142deg, #4BA39E 0%, #76C7C4 54%, #94D8D6 100%);
          clip-path: polygon(0 43%, 100% 52%, 100% 100%, 0 100%);
        }
        .v46-mint-wedge2 {
          position: absolute; inset: 0; pointer-events: none; z-index: 1;
          background: rgba(21, 94, 89, 0.14);
          clip-path: polygon(0 88%, 42% 62%, 100% 100%, 0 100%);
        }
        .v46-head {
          position: relative; z-index: 8; text-align: center; padding: 0 14px;
          display: flex; flex-direction: column; align-items: center;
        }
        .v46-logo-box {
          position: relative; margin-bottom: 5px;
          animation: v46Bob 1.9s ease-in-out infinite;
        }
        @keyframes v46Bob {
          0%, 100% { transform: translateY(0) rotate(-2deg); }
          50% { transform: translateY(-4px) rotate(2deg); }
        }
        .v46-logo-box img {
          width: 54px; height: 54px; border-radius: 50%; border: 3px solid #FFFFFF;
          box-shadow: 0 5px 14px rgba(21,94,89,0.22); background: #8AD2D1; display: block;
        }
        .v46-twinkle {
          position: absolute; font-size: 15px; color: #F59E0B;
          text-shadow: 0 1px 0 #fff, 0 -1px 0 #fff, 1px 0 0 #fff, -1px 0 0 #fff;
          animation: v46StepTwinkle 0.85s steps(2, end) infinite;
        }
        .v46-twinkle.t1 { left: -17px; top: 2px; }
        .v46-twinkle.t2 { right: -17px; bottom: 2px; color: #EC4899; animation-delay: 0.42s; }
        @keyframes v46StepTwinkle {
          0%, 100% { transform: scale(1) rotate(-12deg); }
          50% { transform: scale(1.35) rotate(18deg); }
        }

        .v46-ribbon {
          background: #3B9B96; color: #FFFFFF; font-size: 13px; font-weight: 900;
          padding: 3.5px 15px; border-radius: 7px; border: 2px solid #FFFFFF; letter-spacing: 0.05em;
          box-shadow: 0 4px 10px rgba(21,94,89,0.18);
          animation: v46RibbonStep 1.05s steps(2, end) infinite;
        }
        @keyframes v46RibbonStep {
          0%, 100% { transform: rotate(-1.5deg) scale(1); }
          50% { transform: rotate(1.5deg) scale(1.03); }
        }
        .v46-main-h {
          font-size: 24px; font-weight: 900; color: #114B47; margin: 5px 0 4px;
          line-height: 1.12; letter-spacing: -0.02em;
          text-shadow: 2px 2px 0 #FFFFFF, -1px -1px 0 #FFFFFF;
        }
        .v46-date-chip {
          background: #134E4A; color: #F5F5E8; font-size: 10.8px; font-weight: 800;
          padding: 3.5px 13px; border-radius: 999px; border: 1.5px solid #FFFFFF;
          box-shadow: 0 3px 8px rgba(19, 78, 74, 0.2);
        }

        .v46-bubs {
          position: relative; z-index: 9;
          display: grid; grid-template-columns: 1.15fr 0.85fr; gap: 9px;
          padding: 9px 14px 0;
        }
        .v46-bub {
          position: relative; background: #FFFFFF; border: 2.2px solid #2B8A85; border-radius: 17px;
          padding: 6.5px 8px; text-align: center;
          box-shadow: 0 4px 0 #8AD2D1, 0 8px 15px rgba(21,94,89,0.15);
        }
        .v46-bub::after {
          content: ""; position: absolute; bottom: -7px; left: 50%;
          width: 11px; height: 11px; background: #FFFFFF;
          border-right: 2.2px solid #2B8A85; border-bottom: 2.2px solid #2B8A85;
          transform: rotate(45deg);
        }
        .v46-bub.b1 { animation: v46Wig1 0.94s steps(2, end) infinite; }
        .v46-bub.b2 { animation: v46Wig2 0.94s steps(2, end) infinite; }
        @keyframes v46Wig1 {
          0%, 100% { transform: rotate(-2.6deg) translateY(0); }
          50% { transform: rotate(1.8deg) translateY(-3px); }
        }
        @keyframes v46Wig2 {
          0%, 100% { transform: rotate(2.6deg) translateY(-2px); }
          50% { transform: rotate(-2deg) translateY(1px); }
        }
        .v46-b-t1 { font-size: 13.5px; font-weight: 900; color: #114B47; line-height: 1.15; }
        .v46-b-t2 { font-size: 11px; font-weight: 800; color: #be123c; margin-top: 2px; line-height: 1.15; }

        /* Collage Scene with Die-Cut Transparent Sticker Bag + Yellow Starburst */
        .v46-collage-scene {
          position: relative; z-index: 6;
          width: 100%; aspect-ratio: 520 / 400;
          margin-top: 2px; overflow: hidden;
        }
        .v46-starburst {
          position: absolute; left: 16%; top: -4%; width: 68%; z-index: 2; pointer-events: none;
          filter: drop-shadow(0 4px 10px rgba(250, 204, 21, 0.26));
          animation: v46StarStep 1.24s steps(1, end) infinite;
        }
        @keyframes v46StarStep {
          0%   { transform: rotate(0deg) scale(1); }
          25%  { transform: rotate(9deg) scale(1.05); }
          50%  { transform: rotate(-6deg) scale(0.98); }
          75%  { transform: rotate(13deg) scale(1.04); }
          100% { transform: rotate(0deg) scale(1); }
        }
        .v46-bow-stk {
          position: absolute; left: 4%; top: 5%; width: 52px; height: 52px; z-index: 9; pointer-events: none;
          filter: drop-shadow(0 5px 9px rgba(21,94,89,0.22));
          animation: v46BowStep 1s steps(2, end) infinite;
        }
        @keyframes v46BowStep {
          0%, 100% { transform: rotate(-13deg) scale(1) translateY(0); }
          50% { transform: rotate(8deg) scale(1.1) translateY(-4px); }
        }
        .v46-ship-stk {
          position: absolute; right: 3%; top: 1%; width: 95px; height: 95px; z-index: 11;
          display: flex; flex-direction: column; align-items: center; justify-content: center;
          text-align: center; pointer-events: none;
          animation: v46ShipBounce 1.18s cubic-bezier(0.34, 1.56, 0.64, 1) infinite;
        }
        @keyframes v46ShipBounce {
          0%, 100% { transform: rotate(-11deg) scale(1); }
          50% { transform: rotate(-4deg) scale(1.08) translateY(-4px); }
        }
        .v46-ship-stk svg {
          position: absolute; inset: 0; width: 100%; height: 100%;
          filter: drop-shadow(0 6px 12px rgba(15,45,43,0.28));
        }
        .v46-sh-t1 { position: relative; z-index: 2; color: #FEF08A; font-size: 12px; font-weight: 900; line-height: 1.05; }
        .v46-sh-t2 { position: relative; z-index: 2; color: #FFFFFF; font-size: 9.8px; font-weight: 900; margin-top: 2px; }

        .v46-script-tag {
          position: absolute; right: 3.5%; top: 31%; z-index: 10;
          background: #FFFDF8; color: #114B47; border: 2px solid #8AD2D1;
          padding: 4px 11px; border-radius: 999px;
          font-family: 'Be Vietnam Pro', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif !important;
          font-style: normal !important; font-size: 11.5px; font-weight: 800;
          letter-spacing: 0; line-height: 1.25; white-space: nowrap;
          box-shadow: 0 4px 10px rgba(21,94,89,0.18);
          animation: v46Wig2 1.3s steps(2, end) infinite;
        }

        .v46-charm {
          position: absolute; z-index: 10; pointer-events: none; font-size: 15px;
          filter: drop-shadow(0 2px 0 #fff) drop-shadow(0 -1px 0 #fff) drop-shadow(1px 0 0 #fff) drop-shadow(-1px 0 0 #fff);
          animation: v46CharmStep 1.2s steps(2, end) infinite;
        }
        @keyframes v46CharmStep {
          0%, 100% { transform: translateY(0) scale(1) rotate(-10deg); }
          50% { transform: translateY(-6px) scale(1.22) rotate(12deg); }
        }

        .v46-hero-bag-wrap {
          position: absolute; left: -2%; bottom: -6px; width: 95%; z-index: 7;
          transform-origin: 4% 24%;
          animation: v46BagGroove 2.05s cubic-bezier(0.37, 0, 0.63, 1) infinite;
          filter: drop-shadow(0 14px 22px rgba(13, 59, 56, 0.30));
          will-change: transform;
        }
        @keyframes v46BagGroove {
          0%   { transform: rotate(-2.2deg) translateY(0px) scale(1); }
          28%  { transform: rotate(2.4deg) translateY(-6px) scale(1.016); }
          55%  { transform: rotate(-1.2deg) translateY(-2px) scale(1); }
          80%  { transform: rotate(2.0deg) translateY(-5px) scale(1.012); }
          100% { transform: rotate(-2.2deg) translateY(0px) scale(1); }
        }
        .v46-hero-bag-wrap.v46-jump {
          animation: v46JumpPop 0.46s cubic-bezier(0.34, 1.56, 0.64, 1) !important;
        }
        @keyframes v46JumpPop {
          0% { transform: scale(0.95) rotate(-3deg); }
          45% { transform: scale(1.06) translateY(-12px) rotate(3deg); }
          100% { transform: scale(1) translateY(0) rotate(0deg); }
        }
        .v46-hero-bag-img { width: 100%; height: auto; display: block; pointer-events: none; }

        .v46-burst-ico {
          position: absolute; z-index: 25; pointer-events: none; font-size: 19px;
          animation: v46FlyOut 0.85s cubic-bezier(0.16, 1, 0.3, 1) forwards;
        }
        @keyframes v46FlyOut {
          0% { opacity: 1; transform: translate(0, 0) scale(0.5) rotate(0deg); }
          100% { opacity: 0; transform: translate(var(--dx), var(--dy)) scale(1.35) rotate(var(--rot, 25deg)); }
        }
        .v44-poster-cta-btn {
          position: relative; overflow: hidden;
        }
        .v44-poster-cta-btn::after {
          content: ""; position: absolute; top: 0; left: -120%; width: 60%; height: 100%;
          background: linear-gradient(90deg, transparent, rgba(255,255,255,0.38), transparent);
          transform: skewX(-22deg);
          animation: v46Sheen 2.6s ease-in-out infinite;
        }
        @keyframes v46Sheen { 0% { left: -120%; } 45%, 100% { left: 150%; } }

        @media (max-width: 768px) {
          .v44-poster-dialog { max-width: 358px !important; border-radius: 22px !important; }
          .v46-logo-box img { width: 48px; height: 48px; }
          .v46-ribbon { font-size: 11.8px; padding: 3px 12px; }
          .v46-main-h { font-size: 21.5px; }
          .v46-b-t1 { font-size: 12.5px; }
          .v46-b-t2 { font-size: 10.2px; }
          .v46-ship-stk { width: 85px; height: 85px; right: 2%; }
          .v46-sh-t1 { font-size: 11.2px; }
          .v46-sh-t2 { font-size: 8.8px; }
          .v46-bow-stk { width: 45px; height: 45px; }
        }
      `;
      document.head.appendChild(gs);
    }

    window.v46PopConfetti = function(ev) {
      const stg = document.getElementById("v46GifStage");
      const bag = document.getElementById("v46HeroBagWrap");
      if (!stg) return;
      if (bag) {
        bag.classList.remove("v46-jump");
        void bag.offsetWidth;
        bag.classList.add("v46-jump");
        setTimeout(() => bag.classList.remove("v46-jump"), 480);
      }
      const r = stg.getBoundingClientRect();
      const x = ev && ev.clientX ? ev.clientX - r.left : r.width * 0.5;
      const y = ev && ev.clientY ? ev.clientY - r.top : r.height * 0.62;
      ["🎀", "✨", "💖", "👠", "🎁", "✦"].forEach((ic, i) => {
        const el = document.createElement("span");
        el.className = "v46-burst-ico";
        el.textContent = ic;
        const a = (Math.PI * 2 * i) / 6 - Math.PI / 2;
        const dist = 44 + Math.random() * 32;
        el.style.left = (x - 9) + "px";
        el.style.top = (y - 9) + "px";
        el.style.setProperty("--dx", Math.round(Math.cos(a) * dist) + "px");
        el.style.setProperty("--dy", Math.round(Math.sin(a) * dist - 20) + "px");
        el.style.setProperty("--rot", Math.round((Math.random() - 0.5) * 70) + "deg");
        stg.appendChild(el);
        setTimeout(() => el.remove(), 860);
      });
    };

    window.openPkCampaignPoster = function() {
      document.getElementById("v43PosterModal")?.remove();
      let bd = document.getElementById("v44PosterModal");
      if (!bd) {
        bd = document.createElement("div");
        bd.id = "v44PosterModal";
        bd.className = "v44-poster-backdrop";
        bd.addEventListener("click", (e) => { if (e.target === bd) window.closePkCampaignPoster(); });
        document.body.appendChild(bd);
      }
      bd.innerHTML = `
        <div class="v44-poster-dialog" role="dialog" aria-modal="true">
          <button type="button" class="v44-poster-close" onclick="closePkCampaignPoster()" aria-label="Đóng">✕</button>
          <div class="v46-gif-stage" id="v46GifStage" onclick="v46PopConfetti(event)" title="Chạm nhẹ vào túi giày để thả tim & nơ ✨">
            <div class="v46-mint-wedge1"></div>
            <div class="v46-mint-wedge2"></div>

            <div class="v46-head">
              <div class="v46-logo-box">
                <span class="v46-twinkle t1">✦</span>
                <img src="${HAVANA_PK_LOGO_URI}" alt="HAVANA">
                <span class="v46-twinkle t2">✦</span>
              </div>
              <div class="v46-ribbon">TUẦN LỄ GIÀY DÉP</div>
              <div class="v46-main-h">TIỆC SALE ƯU ĐÃI</div>
              <div class="v46-date-chip">✨ 10.12 – 13.12 • TOÀN HỆ THỐNG ✨</div>
            </div>

            <div class="v46-bubs">
              <div class="v46-bub b1">
                <div class="v46-b-t1">MUA 2 TẶNG 1</div>
                <div class="v46-b-t2">4 TẶNG 2 • 6 TẶNG 3</div>
              </div>
              <div class="v46-bub b2">
                <div class="v46-b-t1">QUÀ TẶNG</div>
                <div class="v46-b-t2">HẤP DẪN 🎁</div>
              </div>
            </div>

            <div class="v46-collage-scene">
              <svg class="v46-starburst" viewBox="0 0 300 300" xmlns="http://www.w3.org/2000/svg">
                <polygon fill="#FEF08A" stroke="#FFFFFF" stroke-width="5.5" stroke-linejoin="round"
                  points="150,8 173,96 248,36 198,114 292,112 208,152 282,212 192,184 224,278 158,204 118,290 124,196 36,246 98,166 10,148 102,126 42,52 126,102"/>
              </svg>

              <svg class="v46-bow-stk" viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
                <g stroke="#FFFFFF" stroke-width="10" stroke-linejoin="round">
                  <path d="M50 50 C22 22, 6 36, 18 58 C28 72, 44 60, 50 50 Z" fill="#FBCFE8"/>
                  <path d="M50 50 C78 22, 94 36, 82 58 C72 72, 56 60, 50 50 Z" fill="#FBCFE8"/>
                  <path d="M46 54 L26 88 L39 84 L49 62 Z" fill="#F9A8D4"/>
                  <path d="M54 54 L74 88 L61 84 L51 62 Z" fill="#F9A8D4"/>
                  <circle cx="50" cy="50" r="9" fill="#F472B6"/>
                </g>
                <path d="M50 50 C22 22, 6 36, 18 58 C28 72, 44 60, 50 50 Z" fill="#FBCFE8" stroke="#DB2777" stroke-width="2.2"/>
                <path d="M50 50 C78 22, 94 36, 82 58 C72 72, 56 60, 50 50 Z" fill="#FBCFE8" stroke="#DB2777" stroke-width="2.2"/>
                <path d="M46 54 L26 88 L39 84 L49 62 Z" fill="#F9A8D4" stroke="#DB2777" stroke-width="2.2"/>
                <path d="M54 54 L74 88 L61 84 L51 62 Z" fill="#F9A8D4" stroke="#DB2777" stroke-width="2.2"/>
                <circle cx="50" cy="50" r="8" fill="#F472B6" stroke="#DB2777" stroke-width="2.2"/>
              </svg>

              <div class="v46-ship-stk">
                <svg viewBox="0 0 120 120" xmlns="http://www.w3.org/2000/svg">
                  <path fill="#134E4A" stroke="#FFFFFF" stroke-width="6" stroke-linejoin="round"
                    d="M60,6 L71,14 L85,11 L91,23 L105,27 L105,41 L115,51 L109,64 L113,78 L101,86 L99,100 L85,102 L77,113 L63,109 L51,115 L40,105 L26,105 L22,91 L10,85 L13,71 L6,59 L15,47 L15,33 L28,27 L34,14 L48,16 Z"/>
                </svg>
                <span class="v46-sh-t1">FREESHIP</span>
                <span class="v46-sh-t2">TỪ ĐƠN 299K</span>
              </div>

              <div class="v46-script-tag">Tặng 0đ đôi giá thấp nhất ✨</div>
              <span class="v46-charm" style="left:22%;top:9%;animation-delay:0.2s;">✨</span>
              <span class="v46-charm" style="right:24%;top:13%;animation-delay:0.65s;">💖</span>
              <span class="v46-charm" style="right:5%;bottom:22%;animation-delay:0.4s;">🎀</span>

              <div class="v46-hero-bag-wrap" id="v46HeroBagWrap">
                <img class="v46-hero-bag-img" src="${HAVANA_STICKER_BAG_URI}" alt="Giày Dép Havana Ưu Đãi">
              </div>
            </div>
          </div>
          <div class="v44-poster-cta-bar">
            <button type="button" class="v44-poster-cta-btn" onclick="closePkCampaignPoster()">✨ Khám phá & Chọn Giày Dép ngay</button>
          </div>
        </div>
      `;
      bd.classList.add("open");
      setTimeout(() => window.v46PopConfetti(), 360);
    };

    window.closePkCampaignPoster = function() {
      const bd = document.getElementById("v44PosterModal");
      if (bd) bd.classList.remove("open");
      try { sessionStorage.setItem("havana_pk_poster_seen_v47", "1"); } catch (_) {}
    };

    const v44InitAndShowPoster = () => {
      try {
        ["havana_pk_poster_seen_v43", "havana_pk_poster_seen_v44", "havana_pk_poster_seen_v45", "havana_pk_poster_seen_v46"].forEach((k) => sessionStorage.removeItem(k));
        if (!sessionStorage.getItem("havana_pk_poster_seen_v47")) {
          window.openPkCampaignPoster();
        }
      } catch (_) {
        window.openPkCampaignPoster();
      }
    };

    setTimeout(v44InitAndShowPoster, 60);

    const v44FmtVnd = (n) => Math.max(0, Math.round(Number(n) || 0)).toLocaleString("vi-VN") + "đ";

    const v44CalcCombo = (cartArr) => {
      const safeCart = Array.isArray(cartArr) ? cartArr : [];
      const units = [];
      const freeCountByRow = safeCart.map(() => 0);
      safeCart.forEach((c, rowIdx) => {
        const qty = Math.max(0, Number(c && c.qty) || 0);
        const unitP = Math.max(0, Number((c && (c.finalPrice || c.salePrice || c.origPrice)) || 0));
        for (let i = 0; i < qty; i++) {
          units.push({
            rowIdx, unitIdx: i,
            sku: c.sku, size: c.size, name: c.name || c.sku, price: unitP
          });
        }
      });
      const totalQty = units.length;
      const rawSubtotal = units.reduce((s, u) => s + u.price, 0);
      const freeCount = Math.floor(totalQty / 3);
      // Quy tac: San pham tang 0d la san pham co gia THAP NHAT trong don;
      // neu bang gia nhau thi uu tien gan nhan Qua tang vao dong khach chon sau cung (VD dong thu 3)!
      const sortedAsc = units.slice().sort((a, b) => (a.price - b.price) || (b.rowIdx - a.rowIdx) || (b.unitIdx - a.unitIdx));
      const freeItems = sortedAsc.slice(0, freeCount);
      freeItems.forEach((u) => { freeCountByRow[u.rowIdx] = (freeCountByRow[u.rowIdx] || 0) + 1; });
      const minUnitPrice = units.length ? sortedAsc[0].price : 0;
      const giftDiscount = freeItems.reduce((s, u) => s + u.price, 0);
      const payable = Math.max(0, rawSubtotal - giftDiscount);
      const isFreeship = payable >= FREESHIP_THRESHOLD_V44 && totalQty > 0;
      const shipNeed = Math.max(0, FREESHIP_THRESHOLD_V44 - payable);
      const mod3 = totalQty % 3;
      return {
        totalQty, rawSubtotal, freeCount, freeItems, freeCountByRow,
        minUnitPrice, giftDiscount, payable, isFreeship, shipNeed, mod3
      };
    };

    try { ["havana_gh_tree_v13","havana_live_rel_v37","havana_live_rel_v38","havana_live_rel_v39","havana_live_rel_v41","havana_live_rel_v42"].forEach((k) => sessionStorage.removeItem(k)); } catch (_) {}
    if (typeof MEDIA_CACHE_VERSION !== "undefined" && MEDIA_CACHE_VERSION < 44) MEDIA_CACHE_VERSION = 44;

    const v45IsFootwearItem = (p) => {
      if (!p) return false;
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      if (!/^PK\d{1,5}$/i.test(code) || EXCLUDED_SKUS_V44.has(code.toUpperCase())) return false;
      const hint = (String(p.subType || "") + " " + String(p.name || "")).toLowerCase();
      const hasShoeWord = /(giày|giay|dép|dep|guốc|guoc|sandal|xăng\s*đan|sục|suc|boot|bốt|cao\s*gót|búp\s*bê|bup\s*be|sneaker|loafer|mary\s*jane|oxford|mule|slip[\s\-]*on|slingback|tông|lê\s*nơ|quai\s*ngang|quai\s*hậu|đế\s*bệt|mũi\s*vuông|mũi\s*nhọn)/i.test(hint);
      const hasBagHatWord = /(túi|\bví\b|balo|ba lô|clutch|tote|đeo chéo|kẹp nách|cầm tay|cardholder|\bmũ\b|\bnón\b|kẹp tóc|băng đô|khăn|thắt lưng|\btất\b|\bvớ\b|kính|vòng|nhẫn|bông tai|dây chuyền|cài áo)/i.test(hint);
      const szJoin = Array.isArray(p.variants) ? p.variants.map((v) => String((v && v.size) || "")).join(" ") : "";
      const hasShoeSize = /(^|\D)(35|36|37|38|39|40)(\D|$)/.test(szJoin);
      if (p.category === "PK_GIAY_DEP" && !hasBagHatWord) return true;
      return Boolean(hasShoeWord || (!hasBagHatWord && hasShoeSize));
    };
    const v44IsPkItem = v45IsFootwearItem;

    classifyProduct = function() {
      return "PK_GIAY_DEP";
    };

    const v44NormVarKey = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[đĐ]/g, "d").toUpperCase().replace(/[^A-Z0-9]+/g, " ").trim();
    const v44GetVarPricePair = (p, rawSize) => {
      if (!p) return null;
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      const r = SALE_RULES_MASTER && SALE_RULES_MASTER[code];
      const vp = (r && r.varPrices) || p.varPrices;
      if (!vp) return null;
      const szKey = v44NormVarKey(rawSize !== undefined ? rawSize : selectedVariantBySku[p.sku]);
      if (!szKey) return null;
      if (vp[szKey]) return vp[szKey];
      const padded = " " + szKey + " ";
      for (const [k, pair] of Object.entries(vp).sort((a, b) => b[0].length - a[0].length)) {
        if (padded.includes(" " + k + " ")) return pair;
      }
      return null;
    };

    getProductSalePrice = function(p) {
      if (!p) return 0;
      const pair = v44GetVarPricePair(p);
      if (pair && pair[1] > 0) return Number(pair[1]);
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      const r = SALE_RULES_MASTER && SALE_RULES_MASTER[code];
      const sp = Number((r && r.salePrice) || p.salePrice || p.origPrice || 0);
      return sp > 0 ? sp : 0;
    };

    getProductDiscountPct = function(p) {
      if (!p) return 0;
      const pair = v44GetVarPricePair(p);
      if (pair && pair[0] > pair[1] && pair[1] > 0) return Math.max(1, Math.round((1 - pair[1] / pair[0]) * 100));
      const sp = getProductSalePrice(p);
      const op = Number(p.origPrice || 0);
      return (op > sp && sp > 0) ? Math.max(1, Math.round((1 - sp / op) * 100)) : 0;
    };

    const v44EnsureBrandLogo = () => {
      const brandEl = document.querySelector(".brand");
      if (brandEl && !brandEl.querySelector(".v44-brand-logo-img")) {
        brandEl.querySelectorAll(".v43-brand-logo-img").forEach((x) => x.remove());
        const oldMark = brandEl.querySelector(".brand-logo, .logo-circle, .brand-avatar, img, svg");
        const img = document.createElement("img");
        img.className = "v44-brand-logo-img";
        img.src = HAVANA_PK_LOGO_URI;
        img.alt = "HAVANA Accessories";
        if (oldMark && oldMark.parentNode === brandEl) {
          oldMark.replaceWith(img);
        } else {
          brandEl.insertBefore(img, brandEl.firstChild);
        }
      }
      let fav = document.querySelector("link[rel='icon']");
      if (!fav) {
        fav = document.createElement("link");
        fav.rel = "icon";
        document.head.appendChild(fav);
      }
      if (fav.href !== HAVANA_PK_LOGO_URI) fav.href = HAVANA_PK_LOGO_URI;
    };

    let v44RenderPromoBanner = () => {
      const toolbarEl = document.querySelector("main .toolbar");
      if (!toolbarEl) return;
      document.getElementById("v43PromoBanner")?.remove();
      document.getElementById("v48ZineHero")?.remove();
      let banner = document.getElementById("v44PromoBanner");
      if (!banner) {
        banner = document.createElement("div");
        banner.id = "v44PromoBanner";
        banner.className = "v44-promo-banner";
        toolbarEl.parentNode.insertBefore(banner, toolbarEl);
      }
      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      const en = currentLang === "EN";

      let liveStatusHtml = "";
      if (st.totalQty > 0) {
        let giftMsg = "";
        let pctFill = 0;
        if (st.mod3 === 1) {
          giftMsg = en
            ? `🛍️ Add <strong>2 more</strong> for +1 Free pair ${st.freeCount > 0 ? `(Gifted ${st.freeCount})` : ""}`
            : `🛍️ Chọn thêm <strong>2 đôi</strong> để tặng thêm 1 đôi 0đ ${st.freeCount > 0 ? `(Đã tặng ${st.freeCount} đôi)` : ""}`;
          pctFill = 38;
        } else if (st.mod3 === 2) {
          giftMsg = en
            ? `🔥 Add <strong>1 more pair</strong> to get <strong>1 pair 0đ FREE</strong>!`
            : `🔥 Chọn thêm <strong>1 đôi nữa</strong> để được <strong>tặng 0đ 1 đôi</strong>!`;
          pctFill = 76;
        } else {
          giftMsg = en
            ? `🎉 Gifted <strong>${st.freeCount} pair(s) 0đ</strong> (-${v44FmtVnd(st.giftDiscount)})`
            : `🎉 Đã tặng <strong>${st.freeCount} đôi 0đ</strong> (-${v44FmtVnd(st.giftDiscount)})`;
          pctFill = 100;
        }
        const shipShort = st.isFreeship
          ? (en ? `✅ Free Shipping` : `✅ Đã Freeship`)
          : (en ? `🚚 +${v44FmtVnd(st.shipNeed)} for Freeship` : `🚚 Thêm ${v44FmtVnd(st.shipNeed)} để Freeship`);

        liveStatusHtml = `
          <div class="v44-progress-slim">
            <div class="v44-prog-slim-row">
              <span>${giftMsg}</span>
              <span style="color:#0F766E;">${shipShort}</span>
            </div>
            <div class="v44-prog-bar-bg"><div class="v44-prog-bar-fill" style="width:${pctFill}%"></div></div>
          </div>
        `;
      }

      banner.innerHTML = `
        <div class="v44-promo-top">
          <div class="v44-promo-pills">
            <span class="v44-badge-main">${en ? "🎁 BUY 2 GET 1 • 4 GET 2 • 6 GET 3" : "🎁 MUA 2 TẶNG 1 • 4 TẶNG 2 • 6 TẶNG 3"}</span>
            <span class="v44-badge-sub">${en ? "✨ Free 0đ lowest-priced pair" : "✨ Tặng 0đ đôi thấp nhất"}</span>
            <span class="v44-badge-ship">${en ? "🚚 Freeship 299K+" : "🚚 Freeship từ 299K"}</span>
            <span class="v44-badge-sub">${en ? "📅 10–13/12 • All Stores" : "📅 10–13/12 • Toàn hệ thống"}</span>
          </div>
        </div>
        ${liveStatusHtml}
      `;
    };

    const v44ApplyBranding = () => {
      v44EnsureBrandLogo();
      ["mainCatalogTabs", "v37CountdownBadge", "v38CountdownBadge", "v39CountdownBadge"].forEach((id) => document.getElementById(id)?.remove());
      const en = currentLang === "EN";
      const mainT = document.getElementById("mainBrandTitle"), subT = document.getElementById("subBrandText");
      const badgeEl = document.querySelector("#billModal .bill-head-badge"), titleEl = document.getElementById("billModalTitle");
      const openBtn = document.getElementById("openBillBtn"), noteInp = document.getElementById("custNoteInput");
      const searchEl = document.getElementById("searchInput");

      if (mainT) mainT.textContent = en ? "👠 HAVANA FOOTWEAR WEEK" : "👠 TUẦN LỄ GIÀY DÉP HAVANA";
      if (subT) subT.textContent = en ? "(10–13/12 • Buy 2 Get 1 • Free Shipping 299K+)" : "(10–13/12 • Toàn hệ thống • Mua 2 Tặng 1)";
      if (badgeEl) badgeEl.textContent = en ? "HAVANA • FOOTWEAR WEEK (10–13/12)" : "HAVANA • TUẦN LỄ GIÀY DÉP (10–13/12 • TOÀN HỆ THỐNG)";
      if (titleEl) titleEl.textContent = en ? "Provisional Order Slip" : "Phiếu Lên Đơn Tạm";
      if (openBtn) openBtn.textContent = en ? "Review Gift & Send Zalo" : "Xem Quà Tặng & Gửi Zalo";
      if (noteInp) noteInp.placeholder = en ? "Shipping address & phone number (or store pickup note)..." : "SĐT + Địa chỉ nhận ship (hoặc ghi chú ghé cửa hàng)...";
      if (searchEl) {
        const compact = window.innerWidth <= 768;
        searchEl.placeholder = en
          ? (compact ? "Search shoe SKU, ballet flats, sandals..." : "Search Footwear SKU (e.g. PK1032, PK1006...) or ballet flats, sandals, loafers...")
          : (compact ? "Tìm mã PK, giày búp bê, dép, sục..." : "Tìm nhanh mã Giày Dép (VD: PK1032, PK1006...) hoặc giày búp bê, dép nơ, sục, sandal...");
      }
      document.title = "HAVANA — Tuần Lễ Giày Dép 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)";
      if (typeof v50ApplyBillFormAndSingleSale === "function") v50ApplyBillFormAndSingleSale();
      v44RenderPromoBanner();
    };

    const _preV44BuildCard = buildCardInnerHtml;
    buildCardInnerHtml = function(p, idxInList) {
      const pair = v44GetVarPricePair(p);
      const pView = (pair && pair[1] > 0)
        ? Object.assign({}, p, {
            origPrice: Math.max(pair[0], pair[1]),
            salePrice: pair[1],
            discountPct: pair[0] > pair[1] ? Math.max(1, Math.round((1 - pair[1] / pair[0]) * 100)) : 0
          })
        : p;
      let html = _preV44BuildCard(pView, idxInList);
      const finalPrice = getProductSalePrice(pView);
      if (!(Number(pView.origPrice) > finalPrice)) {
        html = html.replace(/<span class="discount-badge">[^<]*<\/span>/, "");
        html = html.replace(/<span class="price-orig">[^<]*<\/span>/, "");
        html = html.replace(/<span class="save-tag">[^<]*<\/span>/, `<span class="v44-card-pk-tag">🎁 Mua 2 Tặng 1</span>`);
      }
      return html;
    };

    renderDynamicCategoryBar = function() {
      currentCategory = "ALL";
      const wrap = document.getElementById("catFilters");
      if (wrap) {
        wrap.style.display = "none";
        wrap.innerHTML = "";
      }
    };

    renderDynamicPriceTierBar = function() {
      const wrap = document.getElementById("tierFilters");
      if (wrap) {
        currentPriceTier = "ALL";
        wrap.className = "filter-group v44-tier-hidden";
        wrap.innerHTML = "";
      }
    };

    const _preV44CartBar = updateCartBar;
    updateCartBar = function() {
      _preV44CartBar();
      const st = v44CalcCombo(cart);
      const sumTitle = document.getElementById("cartSummaryTitle");
      const sumSub = document.getElementById("cartSummarySub");
      if (sumTitle && st.totalQty > 0) {
        const shipTag = st.isFreeship ? " • 🚚 FREESHIP" : "";
        sumTitle.textContent = currentLang === "EN"
          ? `Order: ${st.totalQty} items • Pay ${v44FmtVnd(st.payable)}${shipTag}`
          : `Đơn tạm: ${st.totalQty} món • Thanh toán ${v44FmtVnd(st.payable)}${shipTag}`;
      }
      if (sumSub && st.totalQty > 0) {
        if (st.mod3 === 2) {
          sumSub.innerHTML = `🔥 <strong style="color:#fde047;">Chọn thêm 1 món nữa để được TẶNG MIỄN PHÍ 0đ!</strong>`;
        } else if (st.freeCount > 0) {
          sumSub.innerHTML = `🎁 Đã tặng <strong>${st.freeCount} món 0đ</strong> (-${v44FmtVnd(st.giftDiscount)}) ${st.isFreeship ? "• Đã được Freeship" : `• Thêm ${v44FmtVnd(st.shipNeed)} để Freeship`}`;
        } else {
          sumSub.innerHTML = `🛍️ Chọn thêm <strong>${3 - st.mod3} món</strong> để mở khóa <strong>Mua 2 Tặng 1</strong>!`;
        }
      }
      v44ApplyBranding();
    };

    const v49DecorateBillItemRows = (st) => {
      const billMd = document.getElementById("billModal");
      if (!billMd || !Array.isArray(cart)) return;
      const listWrap = document.getElementById("billItemsList")
        || billMd.querySelector(".bill-items-list, .bill-items, #billCartItems");

      // Locate each rendered item card inside billModal in exact cart order
      let rowEls = [];
      if (listWrap && listWrap.children.length === cart.length) {
        rowEls = Array.from(listWrap.children);
      } else {
        const allCards = Array.from(billMd.querySelectorAll("div")).filter((el) => {
          if (el.children.length < 2 || el.children.length > 5) return false;
          const hasImg = Boolean(el.querySelector(":scope > img, :scope > div img"));
          const txt = el.textContent || "";
          return hasImg && /\[PK\d+\]/i.test(txt) && /Xóa|Remove/i.test(txt);
        });
        if (allCards.length === cart.length) rowEls = allCards;
      }

      cart.forEach((c, idx) => {
        const rowEl = rowEls[idx];
        if (!rowEl) return;
        rowEl.querySelectorAll(".v49-gift-item-badge").forEach((b) => b.remove());

        const qty = Math.max(1, Number(c.qty) || 1);
        const unitP = Math.max(0, Number(c.finalPrice || c.salePrice || c.origPrice || 0));
        const origP = Math.max(unitP, Number(c.origPrice || 0));
        const freeQ = (st.freeCountByRow && st.freeCountByRow[idx]) || 0;

        // Clean redundant strikethrough when origPrice === unitP (e.g. "159.000đ 159.000đ")
        if (origP <= unitP) {
          rowEl.querySelectorAll("s, del, strike, .bill-orig-price, .orig-price").forEach((sEl) => {
            if ((sEl.textContent || "").trim() === v44FmtVnd(unitP)) sEl.style.display = "none";
          });
          rowEl.querySelectorAll("span, div").forEach((sp) => {
            if (!sp.children.length && /line-through/i.test(getComputedStyle(sp).textDecorationLine || "")) {
              if ((sp.textContent || "").trim() === v44FmtVnd(unitP)) sp.style.display = "none";
            }
          });
        }

        if (freeQ > 0) {
          rowEl.style.background = "linear-gradient(135deg, #FFF1F2 0%, #FFFBEB 100%)";
          rowEl.style.borderColor = "#FDA4AF";

          // Append clear Gift Badge right under the Size / Unit price info column (exact red-boxed spot!)
          const infoCol = Array.from(rowEl.children).find((ch) => /\[PK\d+\]/i.test(ch.textContent || "")) || rowEl;
          const badge = document.createElement("div");
          badge.className = "v49-gift-item-badge";
          badge.style.cssText = "margin-top:6px;display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap;padding:4px 10px;border-radius:8px;background:#FFE4E6;border:1px solid #FB7185;color:#BE123C;font-size:12px;font-weight:800;line-height:1.35;";
          badge.innerHTML = freeQ >= qty
            ? `🎁 Sản phẩm Quà tặng — Miễn phí 0đ <span style="font-weight:600;color:#9F1239;">(Đôi giá thấp nhất trong đơn)</span>`
            : `🎁 Tặng miễn phí ${freeQ}/${qty} đôi — 0đ <span style="font-weight:600;color:#9F1239;">(Đôi giá thấp nhất trong đơn)</span>`;
          infoCol.appendChild(badge);

          // Update right-hand line total display to show 0đ (or net after freeQ) with strikethrough original!
          const rawLine = unitP * qty;
          const netLine = Math.max(0, unitP * (qty - freeQ));
          const rightCol = rowEl.lastElementChild;
          if (rightCol && rightCol !== infoCol) {
            Array.from(rightCol.querySelectorAll("div, span, strong")).forEach((pNode) => {
              if (!pNode.children.length && (pNode.textContent || "").trim() === v44FmtVnd(rawLine)) {
                pNode.innerHTML = `<span style="text-decoration:line-through;color:#94A3B8;font-size:12px;font-weight:600;margin-right:5px;">${v44FmtVnd(rawLine)}</span><strong style="color:#BE123C;font-weight:900;">${netLine === 0 ? "0đ (Quà tặng)" : v44FmtVnd(netLine)}</strong>`;
              }
            });
          }
        }
      });
    };

    // === v50: LỊCH TRỰC SALE TỰ ĐỘNG THEO NGÀY GIỜ VIỆT NAM (UTC+7) ===
    // Trước & Ngày 10/12: Châu (0563229549) | Ngày 11/12: Thảo (0867451967) | Ngày 12–13/12: Nguyệt (0792437961)
    const V50_SALES_REPS = {
      CHAU:   { key: "CHAU",   name: "Châu",   phoneDigits: "0563229549", phoneFmt: "0563 229 549" },
      THAO:   { key: "THAO",   name: "Thảo",   phoneDigits: "0867451967", phoneFmt: "0867 451 967" },
      NGUYET: { key: "NGUYET", name: "Nguyệt", phoneDigits: "0792437961", phoneFmt: "0792 437 961" }
    };

    const v50GetDutySaleRep = () => {
      try {
        const qSale = new URLSearchParams(location.search).get("sale");
        if (qSale && V50_SALES_REPS[qSale.toUpperCase()]) return V50_SALES_REPS[qSale.toUpperCase()];
      } catch (_) {}
      // Tính chuẩn ngày dương lịch theo múi giờ Việt Nam (Asia/Ho_Chi_Minh, UTC+7)
      const vnDate = new Date(Date.now() + 7 * 3600 * 1000);
      const m = vnDate.getUTCMonth() + 1;
      const d = vnDate.getUTCDate();
      if (m === 12 && d === 11) return V50_SALES_REPS.THAO;
      if (m === 12 && (d === 12 || d === 13)) return V50_SALES_REPS.NGUYET;
      // Mặc định từ hôm nay đến hết ngày 10/12 (và dự phòng các ngày khác): giữ Châu
      return V50_SALES_REPS.CHAU;
    };

    const v50ApplyBillFormAndSingleSale = () => {
      const billMd = document.getElementById("billModal");
      if (!billMd) return;

      // 1. Bỏ hoàn toàn ô Địa chỉ nhận ship (#custNoteInput), chỉ giữ lại Tên + SĐT
      const noteEl = document.getElementById("custNoteInput");
      if (noteEl) {
        noteEl.value = "";
        noteEl.style.setProperty("display", "none", "important");
        if (noteEl.parentElement && noteEl.parentElement.children.length === 1 && noteEl.parentElement !== billMd) {
          noteEl.parentElement.style.setProperty("display", "none", "important");
        }
      }

      // 2. Chỉ hiển thị DUY NHẤT 1 bạn Sale trực đúng ngày (10/12: Châu | 11/12: Thảo | 12-13/12: Nguyệt)
      const activeRep = v50GetDutySaleRep();
      const saleBtns = Array.from(billMd.querySelectorAll("button, a")).filter((el) => {
        const raw = (el.textContent || "").replace(/\s+/g, "");
        return raw.includes("0563229549") || raw.includes("0792437961") || raw.includes("0867451967")
          || /GửiZalo(Châu|Nguyệt|Thảo)|SendZalo(Châu|Chau|Nguyệt|Nguyet|Thảo|Thao)/i.test(raw);
      });

      if (saleBtns.length > 0) {
        let btnContainer = null;
        saleBtns.forEach((btn) => {
          const raw = (btn.textContent || "").replace(/\s+/g, "");
          const isMatch = raw.includes(activeRep.phoneDigits)
            || new RegExp("Zalo\s*" + activeRep.name, "i").test(btn.textContent || "");
          if (isMatch) {
            btn.style.removeProperty("display");
            btn.style.gridColumn = "1 / -1";
            btn.style.width = "100%";
            btnContainer = btn.parentElement;
          } else {
            btn.style.setProperty("display", "none", "important");
          }
        });

        if (btnContainer) {
          btnContainer.style.display = "grid";
          btnContainer.style.gridTemplateColumns = "1fr";
          // Cập nhật dòng hướng dẫn phía trên nút Sale cho khớp 1 bạn Sale trực ngày hôm đó
          const prevEl = btnContainer.previousElementSibling;
          if (prevEl && /Sale|Zalo/i.test(prevEl.textContent || "")) {
            prevEl.textContent = currentLang === "EN"
              ? `Tap below to auto-copy your order & message Zalo ${activeRep.name} (${activeRep.phoneFmt}):`
              : `Bấm nút bên dưới để tự động sao chép Đơn tạm & mở thẳng Zalo Sale ${activeRep.name} hỗ trợ đặt hàng:`;
          }
        }
      }
    };

    const _preV44RenderBill = renderBillModal;
    renderBillModal = function() {
      _preV44RenderBill();
      v44ApplyBranding();
      v50ApplyBillFormAndSingleSale();
      const st = v44CalcCombo(cart);
      v49DecorateBillItemRows(st);
      const sumEl = document.getElementById("billSummaryBox");
      if (sumEl) {
        const freeNames = st.freeItems.map((u) => `${u.sku} (${u.size})`).join(", ");
        let comboHtml = `
          <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
            <span>Tổng giá trị (${st.totalQty} đôi):</span>
            <strong>${v44FmtVnd(st.rawSubtotal)}</strong>
          </div>
        `;
        if (st.freeCount > 0) {
          comboHtml += `
            <div style="display:flex;justify-content:space-between;color:#be123c;margin-bottom:4px;gap:8px;">
              <span>🎁 Quà tặng Mua ${st.freeCount * 2} Tặng ${st.freeCount} — Đôi thấp nhất (${freeNames}):</span>
              <strong style="white-space:nowrap;">-${v44FmtVnd(st.giftDiscount)}</strong>
            </div>
          `;
        } else if (st.totalQty > 0) {
          comboHtml += `
            <div style="color:#b45309;font-weight:700;margin-bottom:4px;">
              💡 Chọn thêm ${3 - st.mod3} đôi nữa để được tặng miễn phí 0đ 1 đôi (sản phẩm giá thấp nhất trong đơn)!
            </div>
          `;
        }
        comboHtml += `
          <div style="display:flex;justify-content:space-between;margin-bottom:6px;color:#0f766e;">
            <span>🚚 Vận chuyển (Freeship đơn từ 299K):</span>
            <strong>${st.isFreeship ? "MIỄN PHÍ SHIP (0đ)" : `Còn thiếu ${v44FmtVnd(st.shipNeed)} để Freeship`}</strong>
          </div>
          <div style="display:flex;justify-content:space-between;padding-top:6px;border-top:1.5px dashed #8AD2D1;font-size:15px;color:#155E59;">
            <strong>💰 TỔNG THANH TOÁN:</strong>
            <strong style="color:#be123c;font-size:16.5px;">${v44FmtVnd(st.payable)}</strong>
          </div>
        `;
        sumEl.innerHTML = `
          <div class="v44-bill-combo-box">${comboHtml}</div>
          <div class="bill-stock-disclaimer" style="margin-top:8px;padding:9px 12px;border-radius:11px;background:#fffbeb;border:1px dashed #f59e0b;color:#92400e;font-size:12.5px;line-height:1.45;font-weight:600;">
            ${currentLang === "EN" ? BILL_NOTE_EN_V44 : BILL_NOTE_VI_V44}
          </div>
        `;
      }
      if (typeof v48SyncModalOverlayState === "function") v48SyncModalOverlayState();
    };

    buildFormattedBillText = function() {
      const st = v44CalcCombo(cart);
      const billMd = document.getElementById("billModal");
      let custName = (document.getElementById("custNameInput")?.value || "").trim();
      let custPhone = (document.getElementById("custPhoneInput")?.value || "").trim();
      if (billMd && (!custName || !custPhone)) {
        const visInputs = Array.from(billMd.querySelectorAll("input")).filter((inp) => inp.id !== "custNoteInput" && inp.type !== "hidden");
        if (!custName && visInputs[0]) custName = (visInputs[0].value || "").trim();
        if (!custPhone && visInputs[1]) custPhone = (visInputs[1].value || "").trim();
      }
      const lines = [
        "🧾 PHIẾU LÊN ĐƠN TẠM — TUẦN LỄ GIÀY DÉP HAVANA (10–13/12)",
        "🎁 Ưu đãi: Mua 2 Tặng 1 • 4 Tặng 2 • 6 Tặng 3 (Tặng 0đ sản phẩm giá thấp nhất) | Freeship từ 299K",
        "--------------------------"
      ];
      if (custName || custPhone) {
        lines.push(`👤 Khách hàng: ${[custName, custPhone].filter(Boolean).join(" — ")}`);
        lines.push("--------------------------");
      }
      (cart || []).forEach((c, idx) => {
        const qty = Math.max(1, Number(c.qty || 1));
        const unitP = Number(c.finalPrice || 0);
        const freeQ = (st.freeCountByRow && st.freeCountByRow[idx]) || 0;
        const netSub = Math.max(0, unitP * (qty - freeQ));
        const giftNote = freeQ >= qty
          ? " 👉 [🎁 Sản phẩm Quà tặng — Miễn phí 0đ]"
          : (freeQ > 0 ? ` 👉 [🎁 Tặng miễn phí ${freeQ} đôi 0đ]` : "");
        lines.push(`${idx + 1}. [${c.sku}] ${c.name || ""} — Phân loại: ${c.size} × ${qty} = ${v44FmtVnd(netSub)}${giftNote}`);
      });
      lines.push("--------------------------");
      lines.push(`• Tổng giá trị gốc (${st.totalQty} đôi): ${v44FmtVnd(st.rawSubtotal)}`);
      if (st.freeCount > 0) {
        const fList = st.freeItems.map((u) => `${u.sku} (${u.size}: -${v44FmtVnd(u.price)})`).join(", ");
        lines.push(`• 🎁 Quà tặng (${st.freeCount} đôi giá thấp nhất — Miễn phí 0đ): -${v44FmtVnd(st.giftDiscount)} [${fList}]`);
      }
      lines.push(`• 🚚 Phí ship: ${st.isFreeship ? "FREESHIP (Đơn ≥ 299K)" : "Theo biểu phí (Chưa đạt 299K)"}`);
      lines.push(`👉 TỔNG THANH TOÁN: ${v44FmtVnd(st.payable)}`);
      lines.push("--------------------------");
      lines.push(currentLang === "EN" ? BILL_NOTE_EN_V44 : BILL_NOTE_VI_V44);
      return lines.join("\n");
    };

    if (typeof CanvasRenderingContext2D !== "undefined" && !CanvasRenderingContext2D.prototype._v44Patched) {
      const _origFillText = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(text, x, y, maxWidth) {
        let s = String(text ?? "");
        if (/black\s*friday|xả\s*ngày\s*cuối|áo\s*thun\s*(mới\s*)?ath/i.test(s)) {
          s = s.replace(/xả\s*ngày\s*cuối|sale\s*black\s*friday|black\s*friday|áo\s*thun\s*(mới\s*)?ath/gi, "TUẦN LỄ GIÀY DÉP HAVANA (10–13/12)");
        }
        const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
        if (st.freeCount > 0 && s.includes(v44FmtVnd(st.rawSubtotal)) && /tổng|thanh toán|total/i.test(s)) {
          s = `${v44FmtVnd(st.payable)} (Đã tặng ${st.freeCount} món -${v44FmtVnd(st.giftDiscount)}${st.isFreeship ? " • Freeship" : ""})`;
        }
        return maxWidth !== undefined ? _origFillText.call(this, s, x, y, maxWidth) : _origFillText.call(this, s, x, y);
      };
      CanvasRenderingContext2D.prototype._v44Patched = true;
    }

    const v44CleanRules = (rm) => {
      if (!rm || typeof rm !== "object") return;
      Object.keys(rm).forEach((k) => {
        if (!/^PK\d{1,5}$/i.test(k) || EXCLUDED_SKUS_V44.has(k.toUpperCase())) {
          delete rm[k];
        } else if (rm[k] && typeof rm[k] === "object") {
          rm[k].section = "PK";
        }
      });
    };

    // Đồng bộ ngầm 100% theo tồn thực tế tại 5 kho: 3 cửa hàng (PCT, Âu Cơ, Lê Duẩn) + Kho tổng (HAVANA) + Kho HAVANA ONLINE
    const v51GetStore3Stock = (stocksObj) => {
      if (!stocksObj || typeof stocksObj !== "object") return 0;
      return VALID_5_WAREHOUSES_V52.reduce((sum, wid) => sum + Math.max(0, Number(stocksObj[wid]) || 0), 0);
    };

    getVariantTotal = function(v) {
      return v && v.stocks ? v51GetStore3Stock(v.stocks) : 0;
    };

    getProductTotal = function(p) {
      if (!p || !Array.isArray(p.variants)) return 0;
      return p.variants.reduce((s, v) => s + getVariantTotal(v), 0);
    };

    getMaxStockForSkuSize = function(sku, size) {
      const mp = (PRODUCTS || []).find((x) => x.sku === sku);
      if (!mp || !Array.isArray(mp.variants)) return 0;
      const mv = mp.variants.find((v) => v.size === size);
      return mv ? getVariantTotal(mv) : 0;
    };

    const v44Vars = (arr) => {
      if (!Array.isArray(arr)) return [];
      const ord = [], mp = {};
      arr.forEach((v) => {
        if (!v) return;
        const sz = String(v.size || "Freesize").trim() || "Freesize";
        if (!mp[sz]) { ord.push(sz); mp[sz] = {}; }
        Object.entries(v.stocks || {}).forEach(([w, q]) => { mp[sz][w] = (mp[sz][w] || 0) + Math.max(0, Number(q) || 0); });
      });
      // Chỉ giữ những Màu/Size còn tồn thực tế >= 1 tại 3 cửa hàng Sapo
      return ord.filter((sz) => v51GetStore3Stock(mp[sz]) >= MIN_VAR_STOCK_V51).map((sz) => ({ size: sz, stocks: mp[sz] }));
    };

    const v44Sanitize = (list) => {
      if (!Array.isArray(list)) return [];
      const out = [];
      list.forEach((p) => {
        if (!p || !v44IsPkItem(p)) return;
        const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
        if (!code || EXCLUDED_SKUS_V44.has(code.toUpperCase())) return;
        p.section = "PK";
        delete p.singlePrice;
        const r = SALE_RULES_MASTER && SALE_RULES_MASTER[code];
        if (r) {
          if (r.varPrices) p.varPrices = r.varPrices;
          const sp = Number(r.salePrice || p.salePrice || 0);
          const op = Math.max(Number(r.origPrice || 0), sp);
          if (sp > 0) p.salePrice = sp;
          if (op > 0) p.origPrice = op;
          if (r.subType) p.subType = r.subType;
        }
        if (!(Number(p.origPrice) > Number(p.salePrice))) p.origPrice = Number(p.salePrice || 0);
        p.discountPct = getProductDiscountPct(p);
        p.category = classifyProduct(p);
        p.variants = v44Vars(p.variants);
        const tot3Stores = p.variants.reduce((s, v) => s + v51GetStore3Stock(v.stocks || {}), 0);
        // Quy tắc bắt buộc: Tổng tồn 3 cửa hàng >= 3 thì giữ lại, < 3 tự động xóa khỏi link!
        if (Number(p.salePrice) > 0 && p.variants.length > 0 && tot3Stores >= MIN_STOCK_V44) out.push(p);
      });
      return out;
    };

    ensureDefaultSelectedSizes = function() {
      if (!Array.isArray(PRODUCTS)) return;
      PRODUCTS.forEach((p) => {
        if (!p.variants || !p.variants.length) { delete selectedVariantBySku[p.sku]; return; }
        const cur = p.variants.find((v) => v.size === selectedVariantBySku[p.sku]);
        if (!cur || getVariantTotal(cur) < MIN_VAR_STOCK_V51) selectedVariantBySku[p.sku] = p.variants[0].size;
      });
    };

    mergeAndApplySaleRules = function(liveList, rulesObj) {
      v44CleanRules(SALE_RULES_MASTER);
      if (rulesObj && typeof rulesObj === "object") {
        v44CleanRules(rulesObj);
        Object.assign(SALE_RULES_MASTER, rulesObj);
      }
      return v44Sanitize(Array.isArray(liveList) ? liveList : []);
    };

    const v44Enforce = () => {
      v44CleanRules(SALE_RULES_MASTER);
      if (Array.isArray(BASELINE_PRODUCTS)) BASELINE_PRODUCTS = v44Sanitize(BASELINE_PRODUCTS);
      if (Array.isArray(PRODUCTS)) PRODUCTS = v44Sanitize(PRODUCTS);
      ensureDefaultSelectedSizes();
      v44ApplyBranding();
      const stTxt = document.getElementById("onlyInStockText");
      if (stTxt) stTxt.textContent = currentLang === "VI" ? "Còn tồn" : "In Stock";
      if (Array.isArray(cart) && cart.length) {
        let adj = false;
        cart = cart.filter((c) => {
          const mp = (PRODUCTS || []).find((x) => x.sku === c.sku);
          if (!mp) { adj = true; return false; }
          const vpPair = v44GetVarPricePair(mp, c.size);
          const expSale = vpPair ? vpPair[1] : getProductSalePrice(mp);
          const expOrig = vpPair ? Math.max(vpPair[0], vpPair[1]) : Math.max(Number(mp.origPrice || 0), expSale);
          const expPct = (expOrig > expSale && expSale > 0) ? Math.max(1, Math.round((1 - expSale / expOrig) * 100)) : 0;
          if (c.origPrice !== expOrig || c.finalPrice !== expSale) {
            c.origPrice = expOrig;
            c.finalPrice = expSale;
            c.discountPct = expPct;
            adj = true;
          }
          const mx = getMaxStockForSkuSize(c.sku, c.size);
          if (mx < MIN_VAR_STOCK_V51) { adj = true; return false; }
          if (c.qty > mx) { c.qty = mx; adj = true; }
          return true;
        });
        if (adj) { persistCart(); _preV44CartBar(); }
      }
    };

    renderCatalog = function() {
      if (typeof purgeExcludedSkusEverywhere === "function") purgeExcludedSkusEverywhere();
      v44Enforce();
      syncMobileGridClass();
      renderDynamicCategoryBar();
      renderDynamicPriceTierBar();
      stripSapoImagesFromProducts(PRODUCTS);
      updateAdminMediaStats();

      const q = (document.getElementById("searchInput")?.value || "").trim().toLowerCase();
      const grid = document.getElementById("productGrid");
      const sentinel = document.getElementById("scrollSentinel");

      filteredProductsCache = PRODUCTS.filter((p) => {
        if (!v44IsPkItem(p)) return false;
        if (document.body.classList.contains("is-admin")) {
          if (adminMediaFilter === "MISSING" && hasCustomProductMedia(p)) return false;
          if (adminMediaFilter === "HAS_MEDIA" && !hasCustomProductMedia(p)) return false;
        }
        if (currentCategory !== "ALL" && classifyProduct(p) !== currentCategory) return false;
        if (q && !p.sku.toLowerCase().includes(q) && !p.name.toLowerCase().includes(q)) return false;
        if (onlyInStock && getProductTotal(p) < MIN_STOCK_V44) return false;
        return true;
      });

      const badgeCnt = document.getElementById("countResultBadge");
      if (badgeCnt) {
        badgeCnt.textContent = currentLang === "EN" ? `${filteredProductsCache.length} items` : `${filteredProductsCache.length} mẫu`;
      }

      if (!filteredProductsCache.length) {
        grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:48px;color:var(--text-muted);">Không tìm thấy mẫu Giày Dép (PK) nào khớp từ khóa tìm kiếm.</div>`;
        if (sentinel) sentinel.textContent = "";
        return;
      }

      grid.innerHTML = "";
      renderedCount = 0;
      appendNextBatch();
      ensureScrollObserver();
    };

    const _preV44Lang = setLang;
    setLang = function(l) { _preV44Lang(l); v44Enforce(); renderCatalog(); if (document.getElementById("billModal")?.classList.contains("open")) renderBillModal(); };

    refreshLiveSapoStock = async function(silent = true) {
      if (v44SyncBusy) return false;
      v44SyncBusy = true;
      const timeEl = document.getElementById("liveSyncTimeText"), badgeEl = document.getElementById("liveSyncBadge");
      const dotEl = badgeEl ? badgeEl.querySelector(".live-sync-dot") : null;
      try {
        let data = null;
        try {
          const sr = await fetch("./sale_rules.json?t=" + Date.now(), { cache: "no-store" });
          if (sr.ok) {
            const rr = await sr.json();
            if (rr && typeof rr === "object") {
              v44CleanRules(rr);
              SALE_RULES_MASTER = rr;
            }
          }
        } catch (_) {}
        try {
          const r = await fetch("./sapo_5_kho.json?t=" + Date.now(), { cache: "no-store" });
          if (r.ok) data = await r.json();
        } catch (_) {}
        if (!data || !Array.isArray(data.products)) {
          try {
            const r = await fetch("./api/stock?t=" + Date.now(), { cache: "no-store" });
            if (r.ok) data = await r.json();
          } catch (_) {}
        }
        if (data && Array.isArray(data.products)) {
          if (Array.isArray(data.warehouses) && data.warehouses.length) WAREHOUSE_CONFIG = data.warehouses;
          const cleanLive = v44Sanitize(data.products);
          stripSapoImagesFromProducts(cleanLive);
          PRODUCTS = mergeAndApplySaleRules(cleanLive, SALE_RULES_MASTER);
          v44Enforce();
          const exp = Boolean(data.sapo_cookie_expired);
          if (timeEl) {
            timeEl.textContent = exp
              ? (currentLang === "VI" ? `⚠️ Cookie Sapo hết hạn (${data.synced_at || "Cũ"})` : `⚠️ Cookie Expired (${data.synced_at || "Stale"})`)
              : ((currentLang === "VI" ? "Cập nhật: " : "Synced: ") + (data.synced_at || "Live"));
          }
          if (badgeEl) { badgeEl.style.background = exp ? "var(--warn-bg)" : ""; badgeEl.style.color = exp ? "var(--warn-amber)" : ""; }
          if (dotEl) dotEl.style.background = exp ? "var(--warn-amber)" : "";
          lastSyncedStamp = data.synced_at || "";
          if (typeof discoverRepoMediaLive === "function") discoverRepoMediaLive(!silent);
          renderCatalog();
          updateCartBar();
          return true;
        }
      } catch (_) {} finally { v44SyncBusy = false; }
      return false;
    };

    window.addEventListener("resize", v44ApplyBranding, { passive: true });
    v44Enforce();
    renderCatalog();
    updateCartBar();
    setTimeout(v44ApplyBranding, 10);

    /* --- V49 ZINE & MINT BASKET MODULE --- */
    const V57_TRYON_REF_URI = "data:image/webp;base64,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";
    const V48_SOCK_BASES = {};
    const V48_SOCK_OPTIONS = [];

    let v48FavSkus = new Set();
    try {
      const savedFavs = JSON.parse(localStorage.getItem("havana_pk_favs_v48") || "[]");
      if (Array.isArray(savedFavs)) savedFavs.forEach((s) => v48FavSkus.add(String(s)));
    } catch (_) {}

    let v48ActiveZineTab = "ALL"; // "ALL" | "FAV"
    let v48BasketCollapsed = false;
    let v48LastCartSnapshotQty = -1;
    let v48LastClickedThumb = { img: "", rect: null };
    let v48TryOnState = { open: false, sku: "", sock: "lace_cream", showDemoSample: false };

    if (!document.getElementById("v48PlayfairFont")) {
      const pf = document.createElement("link");
      pf.id = "v48PlayfairFont";
      pf.rel = "stylesheet";
      pf.href = "https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,600;0,700;0,800;1,600;1,700&display=swap";
      document.head.appendChild(pf);
    }

    if (!document.getElementById("v48ScrapbookZineStyle")) {
      const zs = document.createElement("style");
      zs.id = "v48ScrapbookZineStyle";
      zs.textContent = `
        /* Scrapbook Cream Zine Paper Background with Subtle Stars & Dots */
        body {
          background-color: #FAF7F2 !important;
          background-image:
            radial-gradient(#E5C185 1.15px, transparent 1.15px),
            radial-gradient(#E8A598 1px, transparent 1px) !important;
          background-size: 46px 46px, 64px 64px !important;
          background-position: 0 0, 23px 27px !important;
          padding-bottom: calc(235px + env(safe-area-inset-bottom, 0px)) !important;
          overflow-x: clip !important;
        }

        .v48-zine-hero { display: none !important; }
        .v48-zine-kicker {
          display: inline-flex; align-items: center; gap: 6px;
          font-size: 11.5px; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase;
          color: #155E59; background: #EEF9F8; border: 1.5px solid #8AD2D1;
          padding: 3.5px 12px; border-radius: 999px; margin-bottom: 6px;
        }
        .v48-zine-headline {
          font-family: 'Playfair Display', 'Be Vietnam Pro', serif !important;
          font-size: clamp(26px, 5vw, 40px); font-weight: 700; line-height: 1.12;
          color: #134E4A; margin: 2px 0 6px; letter-spacing: -0.02em;
        }
        .v48-zine-headline em {
          font-family: 'Playfair Display', 'Be Vietnam Pro', serif !important;
          font-style: italic; color: #BE123C; font-weight: 700;
        }
        .v48-zine-sub {
          font-size: 13px; color: #475569; font-weight: 600;
          display: flex; align-items: center; justify-content: center; gap: 8px; flex-wrap: wrap;
        }

        /* Zine Showcase Outer Frame (Rounded Border + Optional Binder Rings on Desktop + Nav Tabs like Video) */
        main {
          position: relative;
          background: rgba(255, 255, 255, 0.92);
          border: 2px solid #8AD2D1;
          border-radius: 26px;
          box-shadow: 0 18px 48px rgba(21, 94, 89, 0.08), 0 0 0 6px rgba(255, 255, 255, 0.65);
          padding-top: 12px !important;
          padding-bottom: 18px !important;
          margin-bottom: 18px;
        }
        @media (min-width: 1024px) {
          main::before {
            content: ""; position: absolute; left: -13px; top: 44px; bottom: 44px; width: 20px;
            background-image: radial-gradient(circle at 14px 14px, #CBD5E1 4px, #94A3B8 5px, transparent 6px),
                              linear-gradient(90deg, #94A3B8 0%, #E2E8F0 50%, #64748B 100%);
            background-size: 20px 38px, 14px 6px;
            background-position: 0 0, 0 11px;
            background-repeat: repeat-y;
            pointer-events: none; opacity: 0.72;
          }
        }

        /* Zine Navigation Bar (Shop all | Try-On Socks | Favourites | Promo Card | Basket) */
        .v48-zine-nav {
          display: flex; align-items: center; justify-content: center; gap: 6px;
          flex-wrap: nowrap; overflow-x: auto; -webkit-overflow-scrolling: touch;
          padding: 8px 12px; margin: 0 0 12px;
          background: #FAF8F5; border-top: 1.5px dashed rgba(138, 210, 209, 0.75);
          border-bottom: 1.5px dashed rgba(138, 210, 209, 0.75);
          scrollbar-width: none;
        }
        .v48-zine-nav::-webkit-scrollbar { display: none; }
        .v48-znav-btn {
          flex: 0 0 auto; white-space: nowrap;
          background: transparent; border: 1.5px solid transparent;
          padding: 6px 13px; border-radius: 999px; cursor: pointer;
          font-size: 13px; font-weight: 700; color: #334155;
          transition: all 0.2s ease; display: inline-flex; align-items: center; gap: 5px;
        }
        .v48-znav-btn:hover { color: #155E59; background: #EEF9F8; }
        .v48-znav-btn.active {
          background: #FFFFFF; color: #155E59; border-color: #8AD2D1;
          box-shadow: 0 3px 10px rgba(21, 94, 89, 0.1); font-weight: 800;
        }
        .v48-znav-btn.tryon-highlight {
          background: linear-gradient(135deg, #FFF1F2 0%, #FFE4E6 100%);
          color: #BE123C; border-color: #FDA4AF; font-weight: 800;
        }
        .v48-znav-cnt {
          background: #8AD2D1; color: #0D3B38; font-size: 11px; font-weight: 900;
          padding: 1px 7px; border-radius: 999px; font-variant-numeric: tabular-nums;
        }

        /* Scrapbook Polaroid / Die-Cut Product Card Enhancements */
        #productGrid > * {
          position: relative !important;
          background: #FDFCFA !important;
          border: 1.5px solid rgba(138, 210, 209, 0.68) !important;
          border-radius: 22px !important;
          box-shadow: 0 10px 24px rgba(21, 94, 89, 0.06) !important;
          transition: transform 0.22s ease, box-shadow 0.22s ease !important;
        }
        #productGrid > *:hover {
          transform: translateY(-3px);
          box-shadow: 0 14px 30px rgba(21, 94, 89, 0.12) !important;
        }
        /* Washi Tape Strip at Top of Card */
        #productGrid > *::before {
          content: ""; position: absolute; top: -7px; left: 50%; transform: translateX(-50%) rotate(-1.8deg);
          width: 58px; height: 15px; z-index: 12; pointer-events: none;
          background: rgba(138, 210, 209, 0.52);
          border-left: 1.5px dashed rgba(255,255,255,0.8);
          border-right: 1.5px dashed rgba(255,255,255,0.8);
          box-shadow: 0 2px 4px rgba(0,0,0,0.05);
        }

        .v48-card-idx-tag {
          position: absolute; top: 10px; left: 10px; z-index: 14;
          background: rgba(255, 253, 248, 0.92); color: #9F1239;
          font-family: 'Playfair Display', 'Be Vietnam Pro', serif !important;
          font-size: 11.5px; font-weight: 700; padding: 2px 8px; border-radius: 999px;
          border: 1px solid rgba(190, 18, 60, 0.22); pointer-events: none;
        }
        .v48-card-fav-btn {
          position: absolute; top: 10px; right: 10px; z-index: 15;
          width: 33px; height: 33px; border-radius: 50%;
          background: rgba(255, 255, 255, 0.92); border: 1.5px solid #FBCFE8;
          color: #DB2777; font-size: 16px; line-height: 1; cursor: pointer;
          display: flex; align-items: center; justify-content: center;
          box-shadow: 0 3px 10px rgba(0,0,0,0.1); transition: transform 0.18s ease, background 0.18s ease;
        }
        .v48-card-fav-btn:hover { transform: scale(1.12); }
        .v48-card-fav-btn.is-fav { background: #FFF1F2; color: #E11D48; border-color: #F43F5E; }

        .v48-card-tryon-chip {
          display: inline-flex; align-items: center; gap: 4px;
          background: #FFF1F2; color: #BE123C; border: 1.2px solid #FDA4AF;
          padding: 3.5px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 800;
          cursor: pointer; white-space: nowrap; transition: all 0.18s ease;
          margin-top: 4px;
        }
        .v48-card-tryon-chip:hover { background: #FFE4E6; transform: translateY(-1px); }

        /* Hide legacy dark bottom cartBar visually while keeping DOM nodes intact */
        #cartBar, .cart-bar, .sticky-cart-bar {
          opacity: 0 !important; pointer-events: none !important;
          position: fixed !important; bottom: -200px !important; height: 0 !important; overflow: hidden !important;
        }

        /* ====== TACTILE VISUAL MINT BASKET DOCK (#8AD2D1 ONLY — AUTO-HIDDEN ON MODALS, ZERO CONTENT OVERLAP) ====== */
        .v48-basket-dock {
          position: fixed; left: 50%; bottom: max(8px, env(safe-area-inset-bottom, 8px));
          transform: translateX(-50%); z-index: 90;
          width: min(95vw, 430px);
          display: flex; flex-direction: column; align-items: center;
          pointer-events: none;
          transition: opacity 0.22s ease, transform 0.26s cubic-bezier(0.22, 1, 0.36, 1);
        }
        .v48-basket-dock.v49-modal-hidden {
          opacity: 0 !important; visibility: hidden !important; pointer-events: none !important;
          transform: translateX(-50%) translateY(30px) !important;
        }
        .v48-basket-dock.is-collapsed .v48-basket-visual-stage {
          display: none !important;
        }
        #v49BottomClearanceSpacer {
          width: 100%; height: 210px; pointer-events: none; flex-shrink: 0;
        }
        body.v49-basket-is-collapsed {
          padding-bottom: calc(92px + env(safe-area-inset-bottom, 0px)) !important;
        }
        body.v49-basket-is-collapsed #v49BottomClearanceSpacer {
          height: 85px !important;
        }

        /* Top Collapse Pill on Mint Basket */
        .v48-basket-top-ctrl {
          pointer-events: auto;
          display: inline-flex; align-items: center; justify-content: center;
          margin-bottom: 2px; z-index: 12;
        }
        .v48-collapse-btn {
          border: 1.5px solid #8AD2D1; background: rgba(255,255,255,0.96); color: #155E59;
          font-size: 11px; font-weight: 800; padding: 3.5px 11px; border-radius: 999px;
          cursor: pointer; box-shadow: 0 4px 12px rgba(21,94,89,0.12); white-space: nowrap;
        }
        .v48-collapse-btn:hover { background: #EEF9F8; }

        /* 3D Mint Woven Basket Stage */
        .v48-basket-visual-stage {
          pointer-events: auto; position: relative;
          width: 286px; height: 114px; cursor: pointer;
          display: flex; align-items: flex-end; justify-content: center;
          transition: transform 0.22s ease;
        }
        .v48-basket-visual-stage.v48-basket-jiggle {
          animation: v48BasketBounce 0.52s cubic-bezier(0.34, 1.56, 0.64, 1);
        }
        @keyframes v48BasketBounce {
          0% { transform: scale(1) translateY(0); }
          35% { transform: scale(1.07, 0.92) translateY(5px); }
          70% { transform: scale(0.97, 1.04) translateY(-4px); }
          100% { transform: scale(1) translateY(0); }
        }

        .v48-bsk-back-svg {
          position: absolute; left: 0; bottom: 8px; width: 100%; height: 115px; z-index: 1;
          pointer-events: none;
        }
        /* Stacked Shoes Inside the Basket! */
        .v48-bsk-items-well {
          position: absolute; left: 32px; right: 32px; bottom: 20px; height: 108px;
          z-index: 2; display: flex; align-items: flex-end; justify-content: center;
          pointer-events: none; overflow: visible;
        }
        .v48-bsk-shoe-card {
          position: relative; width: 64px; height: 68px;
          background: #FFFFFF; border-radius: 12px; padding: 3px;
          border: 2.5px solid #FFFFFF;
          box-shadow: 0 6px 14px rgba(13, 59, 56, 0.24);
          margin: 0 -13px; transform-origin: bottom center;
          animation: v48DropInWell 0.38s cubic-bezier(0.34, 1.56, 0.64, 1);
          flex-shrink: 0;
        }
        @keyframes v48DropInWell {
          0% { opacity: 0; transform: translateY(-38px) scale(0.65) rotate(0deg); }
          100% { opacity: 1; }
        }
        .v48-bsk-shoe-card img {
          width: 100%; height: 100%; object-fit: cover; border-radius: 8px; display: block;
        }
        .v48-bsk-free-tag {
          position: absolute; top: -7px; right: -5px;
          background: #BE123C; color: #FEF08A; font-size: 9.5px; font-weight: 900;
          padding: 1px 5px; border-radius: 999px; border: 1.5px solid #FFFFFF;
          box-shadow: 0 2px 6px rgba(190,18,60,0.3); white-space: nowrap;
        }
        .v48-bsk-empty-hanger {
          font-size: 12px; font-weight: 700; color: #155E59;
          background: rgba(255,255,255,0.88); padding: 5px 12px; border-radius: 999px;
          border: 1px dashed #3B9B96; margin-bottom: 34px; white-space: nowrap;
        }

        .v48-bsk-front-svg {
          position: absolute; left: 0; bottom: 8px; width: 100%; height: 115px; z-index: 3;
          pointer-events: none;
          filter: drop-shadow(0 10px 18px rgba(21, 94, 89, 0.22));
        }
        .v48-bsk-reflection {
          position: absolute; left: 12%; right: 12%; bottom: -4px; height: 14px; z-index: 0;
          border-radius: 50%;
          background: radial-gradient(ellipse at center, rgba(138, 210, 209, 0.45) 0%, transparent 72%);
          pointer-events: none;
        }

        /* Action & Summary Pill Bar at Base of Basket */
        .v48-basket-summary-bar {
          pointer-events: auto; position: relative; z-index: 5;
          width: 100%; background: rgba(255, 255, 255, 0.97);
          border: 2px solid #8AD2D1; border-radius: 18px;
          padding: 8px 11px; margin-top: -6px;
          box-shadow: 0 12px 30px rgba(15, 45, 43, 0.22);
          display: flex; align-items: center; justify-content: space-between; gap: 8px;
        }
        .v48-bsum-left { display: flex; flex-direction: column; min-width: 0; flex: 1; }
        .v48-bsum-title {
          font-size: 13px; font-weight: 900; color: #114B47;
          white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
          font-variant-numeric: tabular-nums;
        }
        .v48-bsum-sub {
          font-size: 11.2px; font-weight: 700; color: #BE123C;
          white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }
        .v48-bsum-cta {
          flex-shrink: 0; border: none; cursor: pointer;
          background: linear-gradient(135deg, #2B8A85 0%, #155E59 100%);
          color: #F5F5E8; font-size: 12.5px; font-weight: 900;
          padding: 9px 14px; border-radius: 13px; white-space: nowrap;
          box-shadow: 0 5px 14px rgba(21, 94, 89, 0.28);
          transition: transform 0.18s ease;
        }
        .v48-bsum-cta:hover { transform: translateY(-1px); }

        /* Flying Polaroid Shoe Sticker Animation */
        .v48-flying-shoe {
          position: fixed; z-index: 2147483600; pointer-events: none;
          width: 78px; height: 78px; border-radius: 16px;
          background: #FFFFFF; padding: 4px; border: 3px solid #FFFFFF;
          box-shadow: 0 14px 28px rgba(21, 94, 89, 0.35);
          transition: left 0.68s cubic-bezier(0.22, 1, 0.36, 1),
                      top 0.68s cubic-bezier(0.52, -0.28, 0.72, 1.05),
                      transform 0.68s ease, opacity 0.68s ease;
        }
        .v48-flying-shoe img { width: 100%; height: 100%; object-fit: cover; border-radius: 11px; display: block; }

        /* ====== INTERACTIVE SOCK & FOOT TRY-ON STUDIO MODAL (CÁCH 1) ====== */
        .v48-tryon-backdrop {
          position: fixed; inset: 0; z-index: 2147483100;
          background: rgba(13, 42, 40, 0.74); backdrop-filter: blur(6px);
          display: none; align-items: center; justify-content: center; padding: 12px;
        }
        .v48-tryon-backdrop.open { display: flex !important; }
        .v48-tryon-dialog {
          position: relative; width: 100%; max-width: 460px; max-height: 92dvh;
          background: #FAF7F2; border-radius: 26px; overflow: hidden;
          border: 3px solid #FFFFFF; outline: 2px solid #8AD2D1;
          box-shadow: 0 26px 65px rgba(0,0,0,0.45);
          display: flex; flex-direction: column;
          animation: v46PopIn 0.36s cubic-bezier(0.34, 1.56, 0.64, 1);
        }
        .v48-tryon-head {
          padding: 12px 16px 10px; background: #FFFFFF;
          border-bottom: 1.5px dashed #8AD2D1;
          display: flex; align-items: center; justify-content: space-between;
        }
        .v48-tryon-title {
          font-family: 'Playfair Display', 'Be Vietnam Pro', serif !important;
          font-size: 18px; font-weight: 700; color: #134E4A;
        }
        .v48-tryon-close {
          width: 32px; height: 32px; border-radius: 50%; border: none;
          background: #EEF9F8; color: #155E59; font-weight: 900; font-size: 16px; cursor: pointer;
        }
        .v48-tryon-body {
          padding: 12px 14px 14px; overflow-y: auto; flex: 1;
          display: flex; flex-direction: column; gap: 11px;
        }

        /* Scrapbook Spotlight Stage inside Try-On Studio */
        .v48-tryon-stage {
          position: relative; width: 100%; aspect-ratio: 4 / 3.75;
          background: #F3EFE6; border-radius: 20px; overflow: hidden;
          border: 3px solid #FFFFFF; box-shadow: 0 8px 22px rgba(21,94,89,0.12);
        }
        .v48-tryon-main-img {
          width: 100%; height: 100%; object-fit: cover; object-position: center 68%;
          display: block; transition: opacity 0.2s ease;
        }
        /* Pinned Scrapbook Shoe Polaroid Overlay when SKU uses live Sapo photo */
        .v48-tryon-pin-card {
          position: absolute; right: 10px; bottom: 10px; width: 43%;
          background: #FFFFFF; padding: 5px 5px 7px; border-radius: 14px;
          box-shadow: 0 10px 24px rgba(0,0,0,0.22);
          transform: rotate(-3.5deg); border: 2px solid #FFFFFF;
          z-index: 5;
        }
        .v48-tryon-pin-card::before {
          content: ""; position: absolute; top: -7px; left: 50%; transform: translateX(-50%) rotate(4deg);
          width: 42px; height: 13px; background: rgba(251, 207, 232, 0.78);
        }
        .v48-tryon-pin-card img {
          width: 100%; aspect-ratio: 1 / 1; object-fit: cover; border-radius: 9px; display: block;
        }
        .v48-tryon-pin-lbl {
          font-size: 10.5px; font-weight: 800; color: #134E4A; text-align: center;
          margin-top: 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }
        .v48-tryon-arrow-svg {
          position: absolute; right: 44%; bottom: 26%; width: 58px; height: 44px;
          z-index: 6; pointer-events: none; filter: drop-shadow(0 2px 3px rgba(255,255,255,0.9));
        }
        .v48-demo-ai-toggle {
          position: absolute; top: 10px; left: 10px; z-index: 7;
          background: rgba(255,255,255,0.92); color: #155E59; border: 1.5px solid #8AD2D1;
          padding: 4px 10px; border-radius: 999px; font-size: 11px; font-weight: 800; cursor: pointer;
          box-shadow: 0 3px 10px rgba(0,0,0,0.1);
        }

        /* 4 Sock Selector Chips */
        .v48-sock-grid {
          display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px;
        }
        .v48-sock-btn {
          background: #FFFFFF; border: 1.5px solid #E2E8F0; border-radius: 13px;
          padding: 6px 4px; cursor: pointer; text-align: center;
          display: flex; flex-direction: column; align-items: center; gap: 3px;
          transition: all 0.18s ease;
        }
        .v48-sock-btn img {
          width: 38px; height: 38px; border-radius: 50%; object-fit: cover; object-position: center 75%;
          border: 1.5px solid #8AD2D1;
        }
        .v48-sock-btn span { font-size: 10.8px; font-weight: 800; color: #334155; line-height: 1.15; }
        .v48-sock-btn.active {
          background: #EEF9F8; border-color: #2B8A85;
          box-shadow: 0 4px 12px rgba(21,94,89,0.14); transform: translateY(-1px);
        }
        .v48-sock-btn.active span { color: #114B47; }

        /* Horizontal Sapo Shoe Strip inside Try-On Studio */
        .v48-shoe-strip {
          display: flex; gap: 8px; overflow-x: auto; padding-bottom: 4px;
          -webkit-overflow-scrolling: touch; scrollbar-width: none;
        }
        .v48-shoe-strip::-webkit-scrollbar { display: none; }
        .v48-shoe-mini {
          flex: 0 0 74px; background: #FFFFFF; border: 1.5px solid #E2E8F0;
          border-radius: 12px; padding: 4px; cursor: pointer; text-align: center;
          transition: all 0.18s ease;
        }
        .v48-shoe-mini.active {
          border-color: #BE123C; background: #FFF1F2;
          box-shadow: 0 4px 10px rgba(190,18,60,0.15);
        }
        .v48-shoe-mini img { width: 100%; height: 54px; object-fit: cover; border-radius: 8px; display: block; }
        .v48-shoe-mini div { font-size: 10px; font-weight: 800; color: #1E293B; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

        .v48-tryon-sizes {
          display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
        }
        .v48-sz-pill {
          border: 1.5px solid #CBD5E1; background: #FFFFFF; color: #1E293B;
          border-radius: 999px; padding: 4px 11px; font-size: 12px; font-weight: 800; cursor: pointer;
        }
        .v48-sz-pill.active {
          background: #155E59; color: #F5F5E8; border-color: #155E59;
        }
        .v48-tryon-add-btn {
          width: 100%; padding: 12px 16px; border: none; border-radius: 15px; cursor: pointer;
          background: linear-gradient(135deg, #3B9B96 0%, #155E59 100%);
          color: #F5F5E8; font-size: 14.5px; font-weight: 900;
          box-shadow: 0 6px 18px rgba(21,94,89,0.28);
        }

        @media (max-width: 768px) {
          main { border-radius: 20px; border-width: 1.5px; }
          .v48-basket-visual-stage { width: 256px; height: 104px; }
          .v48-bsk-shoe-card { width: 56px; height: 60px; margin: 0 -12px; }
        }
      `;
      document.head.appendChild(zs);
    }

    const v48GetPrimaryImg = (p) => {
      if (!p) return HAVANA_PK_LOGO_URI;
      if (p.image && !String(p.image).startsWith("data:image/svg")) return p.image;
      if (Array.isArray(p.images) && p.images.length) return p.images[0];
      if (Array.isArray(p.sapoImages) && p.sapoImages.length) return p.sapoImages[0];
      return HAVANA_PK_LOGO_URI;
    };

    // Track last clicked card thumbnail so ANY add-to-cart button flies from the exact shoe photo!
    document.addEventListener("pointerdown", (ev) => {
      const card = ev.target && ev.target.closest ? ev.target.closest("#productGrid > *") : null;
      if (card) {
        const im = card.querySelector("img");
        if (im) v48LastClickedThumb = { img: im.currentSrc || im.src || "", rect: im.getBoundingClientRect() };
      }
    }, true);

    // Parabolic Fly-Into-Basket Animation
    window.v48FlyShoeToBasket = function(imgUrl, startRect) {
      if (v48BasketCollapsed) {
        v48BasketCollapsed = false;
        document.getElementById("v48BasketDock")?.classList.remove("is-collapsed");
      }
      const targetWell = document.getElementById("v48BasketWell") || document.getElementById("v48BasketDock");
      if (!targetWell) return;
      const tRect = targetWell.getBoundingClientRect();
      const sLeft = startRect ? startRect.left + startRect.width * 0.25 : window.innerWidth * 0.45;
      const sTop = startRect ? startRect.top + startRect.height * 0.2 : window.innerHeight * 0.35;

      const fl = document.createElement("div");
      fl.className = "v48-flying-shoe";
      fl.style.left = Math.round(sLeft) + "px";
      fl.style.top = Math.round(sTop) + "px";
      fl.style.transform = "scale(1) rotate(-8deg)";
      fl.innerHTML = `<img src="${imgUrl || HAVANA_PK_LOGO_URI}" referrerpolicy="no-referrer" alt="">`;
      document.body.appendChild(fl);

      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          fl.style.left = Math.round(tRect.left + tRect.width * 0.5 - 39) + "px";
          fl.style.top = Math.round(tRect.top + 18) + "px";
          fl.style.transform = "scale(0.68) rotate(12deg)";
          fl.style.opacity = "0.92";
        });
      });

      setTimeout(() => {
        fl.remove();
        const stg = document.getElementById("v48BasketStage");
        if (stg) {
          stg.classList.remove("v48-basket-jiggle");
          void stg.offsetWidth;
          stg.classList.add("v48-basket-jiggle");
        }
      }, 690);
    };

    // Toggle Favourite Heart on Shoe Card
    window.v48ToggleFav = function(sku, ev) {
      if (ev) { ev.stopPropagation(); ev.preventDefault(); }
      const k = String(sku || "").trim().toUpperCase();
      if (!k) return;
      if (v48FavSkus.has(k)) v48FavSkus.delete(k);
      else v48FavSkus.add(k);
      try { localStorage.setItem("havana_pk_favs_v48", JSON.stringify([...v48FavSkus])); } catch (_) {}
      v48RenderZineHeaderAndNav();
      if (v48ActiveZineTab === "FAV") {
        renderCatalog();
      } else {
        document.querySelectorAll(`.v48-card-fav-btn[data-sku="${k}"]`).forEach((btn) => {
          const on = v48FavSkus.has(k);
          btn.classList.toggle("is-fav", on);
          btn.textContent = on ? "♥" : "♡";
        });
      }
    };

    window.v48SetZineTab = function(tab) {
      v48ActiveZineTab = tab === "FAV" ? "FAV" : "ALL";
      v48RenderZineHeaderAndNav();
      renderCatalog();
    };

    // Auto-detect any open modal/lightbox so the Mint Basket NEVER covers Bill Modal, Zalo buttons, or Popups!
    const v48IsAnyModalOpen = () => {
      const ids = ["billModal", "v44PosterModal", "v48TryOnModal", "v54QuickShopModal", "zoomModal", "lightboxModal", "adminModal"];
      for (const id of ids) {
        const el = document.getElementById(id);
        if (!el) continue;
        if (el.classList.contains("open") || el.classList.contains("active") || el.classList.contains("show")) return true;
        const disp = window.getComputedStyle(el).display;
        if (disp && disp !== "none" && el.offsetWidth > 0 && el.offsetHeight > 0 && id === "billModal") {
          const op = Number(window.getComputedStyle(el).opacity || 1);
          const vis = window.getComputedStyle(el).visibility;
          if (op > 0.05 && vis !== "hidden") return true;
        }
      }
      return false;
    };

    const v48SyncModalOverlayState = () => {
      const dock = document.getElementById("v48BasketDock");
      if (!dock) return;
      dock.classList.toggle("v49-modal-hidden", v48IsAnyModalOpen());
    };

    if (!window._v49ModalObserverBound) {
      window._v49ModalObserverBound = true;
      const obs = new MutationObserver(() => v48SyncModalOverlayState());
      obs.observe(document.body, { attributes: true, subtree: true, attributeFilter: ["class", "style"] });
      document.addEventListener("click", () => setTimeout(v48SyncModalOverlayState, 30), true);
    }

    window.v48ToggleCollapseBasket = function(ev) {
      if (ev) ev.stopPropagation();
      v48BasketCollapsed = !v48BasketCollapsed;
      document.body.classList.toggle("v49-basket-is-collapsed", Boolean(v48BasketCollapsed));
      v48RenderVisualBasketDock();
    };

    window.v48OpenOrderSlip = function(ev) {
      if (ev) ev.stopPropagation();
      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      if (st.totalQty <= 0) {
        const grid = document.getElementById("productGrid");
        if (grid) grid.scrollIntoView({ behavior: "smooth", block: "start" });
        return;
      }
      if (typeof openBillModal === "function") openBillModal();
      else document.getElementById("openBillBtn")?.click();
      setTimeout(v48SyncModalOverlayState, 15);
    };

    // Render Compact Zine Navigation Tabs (Removed redundant Zine Hero title block)
    let v48RenderZineHeaderAndNav = () => {
      const mainEl = document.querySelector("main");
      if (!mainEl) return;
      document.getElementById("v48ZineHero")?.remove();

      const toolbarEl = mainEl.querySelector(".toolbar");
      if (!toolbarEl) return;
      let znav = document.getElementById("v48ZineNav");
      if (!znav) {
        znav = document.createElement("nav");
        znav.id = "v48ZineNav";
        znav.className = "v48-zine-nav";
        toolbarEl.parentNode.insertBefore(znav, toolbarEl);
      }
      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      const allCnt = (PRODUCTS || []).filter((p) => v44IsPkItem(p) && (!onlyInStock || getProductTotal(p) >= MIN_STOCK_V44)).length;
      znav.innerHTML = `
        <button type="button" class="v48-znav-btn ${v48ActiveZineTab === "ALL" ? "active" : ""}" onclick="v48SetZineTab('ALL')">
          ✨ Tất cả Giày <span class="v48-znav-cnt">${allCnt}</span>
        </button>

        <button type="button" class="v48-znav-btn ${v48ActiveZineTab === "FAV" ? "active" : ""}" onclick="v48SetZineTab('FAV')">
          ${v48FavSkus.size > 0 ? "♥" : "♡"} Yêu thích <span class="v48-znav-cnt">${v48FavSkus.size}</span>
        </button>
        <button type="button" class="v48-znav-btn" onclick="openPkCampaignPoster()">
          🎀 Thiệp Ưu Đãi
        </button>
        <button type="button" class="v48-znav-btn" onclick="v48OpenOrderSlip(event)">
          🧺 Rổ Giày <span class="v48-znav-cnt">${st.totalQty}</span>
        </button>
      `;

      // Ensure bottom clearance spacer exists after <main> so scrolling down never lets the basket cover any product/footer info!
      if (!document.getElementById("v49BottomClearanceSpacer")) {
        const sp = document.createElement("div");
        sp.id = "v49BottomClearanceSpacer";
        mainEl.parentNode.insertBefore(sp, mainEl.nextSibling);
      }
    };

    // Render Tactile Mint Woven Basket (#8AD2D1 ONLY — Kraft Bag Removed)
    let v48RenderVisualBasketDock = () => {
      let dock = document.getElementById("v48BasketDock");
      if (!dock) {
        dock = document.createElement("div");
        dock.id = "v48BasketDock";
        dock.className = "v48-basket-dock";
        document.body.appendChild(dock);
      }
      dock.classList.toggle("is-collapsed", Boolean(v48BasketCollapsed));
      document.body.classList.toggle("v49-basket-is-collapsed", Boolean(v48BasketCollapsed));

      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      const prodMap = {};
      (PRODUCTS || []).forEach((p) => { prodMap[p.sku] = p; });

      const expandedUnits = [];
      (cart || []).forEach((c, rIdx) => {
        const pObj = prodMap[c.sku];
        const imgU = c.image || v48GetPrimaryImg(pObj);
        const qty = Math.max(0, Number(c.qty) || 0);
        const rowFree = (st.freeCountByRow && st.freeCountByRow[rIdx]) || 0;
        const paidInRow = Math.max(0, qty - rowFree);
        for (let i = 0; i < qty; i++) {
          expandedUnits.push({ sku: c.sku, size: c.size, img: imgU, isFree: i >= paidInRow });
        }
      });

      const tilts = [-14, 7, -4, 12, -9, 5, -11];
      const lifts = [2, 8, 4, 9, 3, 7, 5];
      const visibleStack = expandedUnits.slice(-7);
      const stackHtml = visibleStack.length
        ? visibleStack.map((u, idx) => `
            <div class="v48-bsk-shoe-card" style="transform: rotate(${tilts[idx % tilts.length]}deg) translateY(-${lifts[idx % lifts.length]}px); z-index:${10 + idx};" title="${u.sku} (${u.size})">
              <img src="${u.img}" referrerpolicy="no-referrer" alt="${u.sku}">
              ${u.isFree ? `<span class="v48-bsk-free-tag">0đ 🎁</span>` : ""}
            </div>
          `).join("")
        : `<div class="v48-bsk-empty-hanger">✨ Chạm chọn giày thả vào rổ (Mua 2 Tặng 1)</div>`;

      const backSvg = `
        <svg class="v48-bsk-back-svg" viewBox="0 0 320 125" xmlns="http://www.w3.org/2000/svg">
          <g opacity="${visibleStack.length ? "0.42" : "0.9"}" transform="translate(135, 4) rotate(8)">
            <path d="M24,10 C24,3 34,3 32,10 C31,14 26,15 26,19" fill="none" stroke="#CBD5E1" stroke-width="2.5" stroke-linecap="round"/>
            <path d="M2,32 L26,18 L50,32 Z" fill="none" stroke="#E2E8F0" stroke-width="3.2" stroke-linejoin="round"/>
          </g>
          <ellipse cx="160" cy="36" rx="132" ry="18" fill="#6EC2C0" stroke="#BCE8E7" stroke-width="3"/>
          <path d="M28,36 L48,112 C52,120 268,120 272,112 L292,36 Z" fill="rgba(138, 210, 209, 0.28)"/>
        </svg>`;

      let latticeBars = "";
      for (let x = 56; x <= 264; x += 13) {
        const topX = 34 + ((x - 56) / 208) * 252;
        latticeBars += `<line x1="${topX.toFixed(1)}" y1="43" x2="${x}" y2="112" stroke="#8AD2D1" stroke-width="4.2" stroke-linecap="round" opacity="0.88"/>`;
      }

      const frontSvg = `
        <svg class="v48-bsk-front-svg" viewBox="0 0 320 125" xmlns="http://www.w3.org/2000/svg">
          ${latticeBars}
          <path d="M40,78 Q160,90 280,78" fill="none" stroke="#76C7C4" stroke-width="4.5" opacity="0.9"/>
          <path d="M48,111 Q160,121 272,111" fill="none" stroke="#57B4AF" stroke-width="8" stroke-linecap="round"/>
          <path d="M24,36 Q160,54 296,36" fill="none" stroke="#A7E4E3" stroke-width="8.5" stroke-linecap="round"/>
          <path d="M24,36 Q160,54 296,36" fill="none" stroke="#8AD2D1" stroke-width="4.5" stroke-linecap="round"/>
          <path d="M18,34 C14,20 42,18 46,34" fill="none" stroke="#8AD2D1" stroke-width="6" stroke-linecap="round"/>
          <path d="M274,34 C278,18 306,20 302,34" fill="none" stroke="#8AD2D1" stroke-width="6" stroke-linecap="round"/>
        </svg>`;

      let titleTxt = "Rổ giày đang trống (0 đôi)";
      let subTxt = "🎁 Mua 2 Tặng 1: Miễn phí 0đ đôi thấp nhất trong đơn!";
      if (st.totalQty > 0) {
        titleTxt = `Trong rổ: ${st.totalQty} đôi • ${v44FmtVnd(st.payable)}${st.isFreeship ? " • 🚚 Freeship" : ""}`;
        if (st.mod3 === 2) {
          subTxt = "🔥 Thêm 1 đôi nữa — Đôi thấp nhất được TẶNG 0đ!";
        } else if (st.freeCount > 0) {
          subTxt = `🎁 Đã tặng ${st.freeCount} đôi thấp nhất (-${v44FmtVnd(st.giftDiscount)})`;
        } else {
          subTxt = `🛍️ Thêm ${3 - st.mod3} đôi nữa để mở khóa Mua 2 Tặng 1`;
        }
      }

      dock.innerHTML = `
        <div class="v48-basket-top-ctrl">
          <button type="button" class="v48-collapse-btn" onclick="v48ToggleCollapseBasket(event)">
            ${v48BasketCollapsed ? `🧺 Hiện rổ giày (${st.totalQty})` : "▾ Thu gọn rổ"}
          </button>
        </div>

        <div class="v48-basket-visual-stage" id="v48BasketStage" onclick="v48OpenOrderSlip(event)" title="Bấm vào rổ để xem Phiếu Lên Đơn Tạm & gửi Zalo">
          <div class="v48-bsk-reflection"></div>
          ${backSvg}
          <div class="v48-bsk-items-well" id="v48BasketWell">${stackHtml}</div>
          ${frontSvg}
        </div>

        <div class="v48-basket-summary-bar" onclick="v48OpenOrderSlip(event)">
          <div class="v48-bsum-left">
            <div class="v48-bsum-title">${titleTxt}</div>
            <div class="v48-bsum-sub">${subTxt}</div>
          </div>
          <button type="button" class="v48-bsum-cta" onclick="v48OpenOrderSlip(event)">
            ${st.totalQty > 0 ? "Xem Rổ & Chốt Zalo →" : "Chọn Giày ↑"}
          </button>
        </div>
      `;
      v48SyncModalOverlayState();
    };

    document.getElementById('v48TryOnModal')?.remove();

    // === v57: HAVANA LUXURY EDITORIAL BOUTIQUE + AUTO AI TRY-ON ROTATION STAGE (VIDEO-MATCHED FOLDER & COLOR ROTATION) ===
    const V53_ITEMS_PER_PAGE = 12;
    let v51CurrentPage = 1;
    let v51LastFilterSig = "";
    let v54SearchOpen = false;
    let v54QuickShopState = {
      open: false,
      sku: "",
      color: "",
      size: "",
      qty: 1,
      viewMode: "TRYON", // "TRYON" | "ORIG" | "PROMPT" | "SIZE"
      origMediaIdx: 0
    };

    const V57_COLOR_SWATCH_MAP = {
      "ĐEN": "#1C1E21", "DEN": "#1C1E21", "BLACK": "#1C1E21",
      "NÂU": "#5E3C2C", "NAU": "#5E3C2C", "NÂU ĐẬM": "#45291C", "NÂU NHẠT": "#8A624A", "NÂU BÒ": "#9A6238",
      "KEM": "#F3EFE4", "CREAM": "#F3EFE4",
      "TRẮNG": "#FFFFFF", "TRANG": "#FFFFFF", "WHITE": "#FFFFFF",
      "BE": "#E3D4BE", "BEIGE": "#E3D4BE",
      "HỒNG": "#EEC0C8", "HONG": "#EEC0C8",
      "ĐỎ": "#8E1D2C", "DO": "#8E1D2C", "ĐỎ ĐÔ": "#6E1423",
      "BẠC": "#C9CED4", "BAC": "#C9CED4",
      "XÁM": "#8D9499", "XAM": "#8D9499", "GHI": "#9AA0A6",
      "VÀNG": "#E7C97B", "VANG": "#E7C97B",
      "XANH": "#38596E", "RÊU": "#4F624E"
    };

    // IndexedDB Cache for AI Try-On Rendered Images so repeated clicks / color dot rotations switch in 0ms!
    const V57_IDB_NAME = "havana_ai_tryon_vault_v57";
    const V57_IDB_STORE = "renders";
    const v57MemTryOnCache = new Map();
    const v57InFlightJobs = new Map();

    const v57OpenIdb = () => new Promise((resolve) => {
      try {
        const req = indexedDB.open(V57_IDB_NAME, 1);
        req.onupgradeneeded = () => {
          const db = req.result;
          if (!db.objectStoreNames.contains(V57_IDB_STORE)) db.createObjectStore(V57_IDB_STORE);
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
      } catch (_) { resolve(null); }
    });

    const v57GetCachedTryOn = async (cacheKey) => {
      if (v57MemTryOnCache.has(cacheKey)) return v57MemTryOnCache.get(cacheKey);
      const db = await v57OpenIdb();
      if (!db) return "";
      return new Promise((resolve) => {
        try {
          const tx = db.transaction(V57_IDB_STORE, "readonly");
          const rq = tx.objectStore(V57_IDB_STORE).get(cacheKey);
          rq.onsuccess = () => {
            const val = rq.result || "";
            if (val) v57MemTryOnCache.set(cacheKey, val);
            resolve(val);
          };
          rq.onerror = () => resolve("");
        } catch (_) { resolve(""); }
      });
    };

    const v57SaveCachedTryOn = async (cacheKey, dataUri) => {
      if (!cacheKey || !dataUri) return;
      v57MemTryOnCache.set(cacheKey, dataUri);
      const db = await v57OpenIdb();
      if (!db) return;
      try {
        const tx = db.transaction(V57_IDB_STORE, "readwrite");
        tx.objectStore(V57_IDB_STORE).put(dataUri, cacheKey);
      } catch (_) {}
    };

    // Build Strict 1:1 Zero-Distortion Footwear Try-On Prompt for every SKU + Color
    const v57BuildStrictTryOnPrompt = (p, colorLabel) => {
      const code = String((p && p.sku) || "").toUpperCase();
      const rawName = String((p && p.name) || code).trim();
      const colorClause = (colorLabel && colorLabel !== "Mặc định")
        ? ` Focus STRICTLY on the "${colorLabel}" color variant if multiple color pairs appear in Image 2.`
        : "";
      return [
        `[STRICT 1:1 FOOTWEAR VIRTUAL TRY-ON — ZERO PRODUCT DISTORTION]`,
        `• Reference Scene (Image 1): Keep 100% of the young woman's lower legs, ankle pose, cream ribbed socks with tiny white lace bows, speckled confetti bedsheet, textured beige ribbed carpet, and natural soft daylight.`,
        `• Product Footwear (Image 2): [${code}] ${rawName}.${colorClause}`,
        `• Action: Replace ONLY the pink-and-black striped platform sneakers on both feet in Image 1 with the exact footwear from Image 2.`,
        `• 1:1 Product Integrity Lock: Preserve the exact toe shape, vamp cut, straps, bows, buckles, piping/lace trim, sole thickness, heel height, sole color, material texture/sheen, and stitching of Image 2. Do NOT add extra straps, stripes, logos, or alter sole thickness. Ignore any size numbers written on the floor in Image 2 and render realistic contact shadows on the carpet.`
      ].join("\n");
    };

    // Extract distinct colors & sizes from Sapo variants (e.g. "Nâu - 35", "Kem - 36" -> colors ["Nâu", "Kem"])
    const v57ParseProductColors = (p) => {
      const vars = (p && Array.isArray(p.variants)) ? p.variants : [];
      const colorMap = new Map();
      vars.forEach((v) => {
        const rawSz = String((v && v.size) || "Freesize").trim();
        let col = "Mặc định";
        if (rawSz.includes("-")) {
          const parts = rawSz.split("-").map((s) => s.trim()).filter(Boolean);
          if (parts.length >= 2 && !/^\d+$/.test(parts[0])) col = parts[0];
        } else if (!/^(freesize|\d{2})$/i.test(rawSz)) {
          col = rawSz;
        }
        if (!colorMap.has(col)) colorMap.set(col, []);
        colorMap.get(col).push(v);
      });
      if (!colorMap.size) colorMap.set("Mặc định", vars);
      return Array.from(colorMap.entries()).map(([colorName, vList]) => {
        const up = colorName.toUpperCase();
        let hex = V57_COLOR_SWATCH_MAP[up] || "";
        if (!hex) {
          for (const [k, h] of Object.entries(V57_COLOR_SWATCH_MAP)) {
            if (up.includes(k)) { hex = h; break; }
          }
        }
        return { name: colorName, hex: hex || "#D8CFC4", variants: vList };
      });
    };

    // Convert any product image URL (Sapo CDN or local repo image) into clean compressed WebP base64 for AI Try-On API
    const v57ImageUrlToBase64 = async (url) => {
      if (!url) return "";
      if (url.startsWith("data:image/")) return url;
      const resp = await fetch(url, { mode: "cors", credentials: "omit" });
      if (!resp.ok) throw new Error("Không tải được ảnh giày gốc để xử lý Try-On.");
      const blob = await resp.blob();
      return new Promise((resolve, reject) => {
        const img = new Image();
        img.crossOrigin = "anonymous";
        const objUrl = URL.createObjectURL(blob);
        img.onload = () => {
          try {
            const maxDim = 960;
            let w = img.naturalWidth || 800, h = img.naturalHeight || 800;
            if (w > maxDim || h > maxDim) {
              const sc = maxDim / Math.max(w, h);
              w = Math.round(w * sc);
              h = Math.round(h * sc);
            }
            const cv = document.createElement("canvas");
            cv.width = w; cv.height = h;
            const ctx = cv.getContext("2d");
            ctx.fillStyle = "#FFFFFF";
            ctx.fillRect(0, 0, w, h);
            ctx.drawImage(img, 0, 0, w, h);
            URL.revokeObjectURL(objUrl);
            resolve(cv.toDataURL("image/webp", 0.86));
          } catch (e) {
            URL.revokeObjectURL(objUrl);
            reject(e);
          }
        };
        img.onerror = (e) => { URL.revokeObjectURL(objUrl); reject(e); };
        img.src = objUrl;
      });
    };

    const v60TranslateGeminiErr = (status, rawTxt, mName) => {
      const t = String(rawTxt || "");
      if (status === 400 && /API_KEY_INVALID|API key not valid/i.test(t)) {
        return "Mã GEMINI_API_KEY không hợp lệ hoặc bị dư khoảng trắng. Hãy kiểm tra lại mã AIza... trên Google AI Studio.";
      }
      if (status === 403 || /PERMISSION_DENIED/i.test(t)) {
        return "API Key đang bị chặn quyền (403). Kiểm tra giới hạn domain/IP của key trên Google Cloud/AI Studio.";
      }
      if (status === 429 || /RESOURCE_EXHAUSTED|quota/i.test(t)) {
        if (/FreeTier|limit:\s*0\b|billing/i.test(t)) {
          return "API Key hợp lệ & đã kết nối, nhưng Project trên Google AI Studio đang ở gói Free Tier (Google khóa hạn mức tạo ảnh API = 0 với key miễn phí). Vào aistudio.google.com/apikey -> bấm 'Set up Billing' (Tier 1) cho key này là tự ướm ảnh chạy ngay!";
        }
        return `Đang vượt giới hạn tốc độ gọi ảnh tạm thời trên ${mName} (429). Đợi 10 giây rồi bấm Thử lại.`;
      }
      return `${mName} (${status}): ${t.slice(0, 200)}`;
    };

    // Direct client Gemini API call fallback (auto-discovers 2026 image models via ListModels)
    const v57DirectClientGeminiTryOn = async (rawKey, promptTxt, refUri, shoeUri) => {
      const apiKey = String(rawKey || "").trim().replace(/^["']+|["']+$/g, "").trim();
      const strip = (u) => {
        const m = String(u || "").match(/^data:([^;]+);base64,(.+)$/s);
        return m ? { mimeType: m[1], data: m[2] } : { mimeType: "image/webp", data: u };
      };
      const rPart = strip(refUri), sPart = strip(shoeUri);
      const preferred = [
        "gemini-3.1-flash-lite-image",
        "gemini-3.1-flash-image",
        "gemini-3.1-flash-image-preview",
        "gemini-2.5-flash-image",
        "gemini-3-pro-image-preview",
        "gemini-2.5-flash-image-preview"
      ];
      let models = preferred.slice();
      try {
        const lm = await fetch(`https://generativelanguage.googleapis.com/v1beta/models?pageSize=100&key=${encodeURIComponent(apiKey)}`);
        if (!lm.ok) {
          const lt = await lm.text();
          throw new Error(v60TranslateGeminiErr(lm.status, lt, "ListModels"));
        }
        const lj = await lm.json();
        const avail = (lj.models || [])
          .filter((m) => Array.isArray(m.supportedGenerationMethods) && m.supportedGenerationMethods.includes("generateContent"))
          .map((m) => String(m.name || "").replace(/^models\//, ""));
        const imgAvail = avail.filter((id) => /image|banana/i.test(id) && !/2\.0-flash-exp/i.test(id));
        const ordered = [];
        preferred.forEach((p) => { if (avail.includes(p) && !ordered.includes(p)) ordered.push(p); });
        imgAvail.forEach((d) => { if (!ordered.includes(d)) ordered.push(d); });
        if (ordered.length) models = ordered;
      } catch (e) {
        if (e && e.message && /không hợp lệ|chặn quyền/.test(e.message)) throw e;
      }

      let primaryErr = "";
      let err404 = "";
      for (const mName of models) {
        const res = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${mName}:generateContent?key=${encodeURIComponent(apiKey)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            contents: [{
              parts: [
                { text: promptTxt },
                { inlineData: rPart },
                { inlineData: sPart }
              ]
            }],
            generationConfig: { responseModalities: ["TEXT", "IMAGE"] }
          })
        });
        if (!res.ok) {
          const et = await res.text();
          const msg = v60TranslateGeminiErr(res.status, et, mName);
          if (res.status === 404) err404 = msg;
          else if (!primaryErr) primaryErr = msg;
          continue;
        }
        const data = await res.json();
        const parts = (data && data.candidates && data.candidates[0] && data.candidates[0].content && data.candidates[0].content.parts) || [];
        const im = parts.find((pt) => pt.inlineData && pt.inlineData.data);
        if (im) return `data:${im.inlineData.mimeType || "image/png"};base64,${im.inlineData.data}`;
      }
      throw new Error(primaryErr || err404 || "Không nhận được ảnh từ Gemini API.");
    };

    if (!document.getElementById("v55LuxuryHavanaFonts")) {
      const fl = document.createElement("link");
      fl.id = "v55LuxuryHavanaFonts";
      fl.rel = "stylesheet";
      fl.href = "https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,500;0,600;0,700;1,500;1,600&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap";
      document.head.appendChild(fl);
    }

    if (!document.getElementById("v59LuxuryRotationStyle")) {
      ["v51BookFlipStyle", "v52PaperSheetStyle", "v53StandardPagerStyle", "v54PkfuHavanaStyle", "v55LuxuryBoutiqueStyle", "v56LuxuryBoutiqueStyle", "v57LuxuryRotationStyle", "v58LuxuryRotationStyle"].forEach((id) => document.getElementById(id)?.remove());
      const ps = document.createElement("style");
      ps.id = "v59LuxuryRotationStyle";
      ps.textContent = `
        /* ====== 1. LUXURY MUTED EUCALYPTUS / SAGE-MIST CANVAS ====== */
        body:not(.is-admin) {
          background-color: #CAD6D5 !important;
          background-image:
            radial-gradient(1100px 580px at 50% -80px, rgba(244, 248, 247, 0.72) 0%, rgba(202, 214, 213, 0) 72%),
            linear-gradient(180deg, #D3DFDE 0%, #C7D4D3 48%, #CEDAD9 100%) !important;
          background-attachment: fixed !important;
          color: #162625 !important;
          font-family: 'Plus Jakarta Sans', 'Be Vietnam Pro', -apple-system, BlinkMacSystemFont, sans-serif !important;
          padding-bottom: calc(108px + env(safe-area-inset-bottom, 0px)) !important;
        }
        body:not(.is-admin) #v49BottomClearanceSpacer { height: 86px !important; }
        body.v56-chrome-ready:not(.is-admin) > header,
        body.v56-chrome-ready:not(.is-admin) .topbar,
        body.v56-chrome-ready:not(.is-admin) .site-header,
        body.v56-chrome-ready:not(.is-admin) #v44PromoBanner,
        body.v56-chrome-ready:not(.is-admin) #v48ZineNav,
        body:not(.is-admin) #v48ZineHero,
        #v48TryOnModal {
          display: none !important;
        }
        body:not(.is-admin) main {
          max-width: 1180px !important;
          margin: 0 auto !important;
          padding: 4px 28px 24px !important;
          background: transparent !important;
          border: none !important;
          box-shadow: none !important;
          border-radius: 0 !important;
        }
        body:not(.is-admin) main::before { display: none !important; }

        body:not(.is-admin) main .toolbar {
          max-width: 480px !important;
          margin: 0 auto 28px !important;
          padding: 0 !important;
          background: transparent !important;
          border: none !important;
          box-shadow: none !important;
          display: none !important;
        }
        body:not(.is-admin).v54-search-active main .toolbar {
          display: flex !important;
          justify-content: center !important;
        }
        body:not(.is-admin) #searchInput {
          width: 100% !important;
          height: 44px !important;
          border-radius: 999px !important;
          background: rgba(250, 250, 248, 0.92) !important;
          backdrop-filter: blur(16px) !important;
          border: 1px solid rgba(255, 255, 255, 0.9) !important;
          padding: 0 20px !important;
          font-size: 16px !important;
          font-weight: 500 !important;
          color: #162625 !important;
          box-shadow: 0 12px 30px rgba(18, 36, 34, 0.08) !important;
          outline: none !important;
        }
        body:not(.is-admin) #countResultBadge,
        body:not(.is-admin) #liveSyncBadge {
          display: none !important;
        }

        /* ====== 2. FROSTED CAPSULE TOP HEADER (SOCK MENU REMOVED) ====== */
        .v54-pill-header-wrap {
          max-width: 1180px;
          margin: 0 auto;
          padding: 18px 28px 0;
          position: sticky;
          top: 0;
          z-index: 85;
        }
        body.is-admin .v54-pill-header-wrap,
        body.is-admin .v54-editorial-intro,
        body.is-admin .v54-bottom-feature-wrap {
          display: none !important;
        }
        .v54-pill-header {
          display: grid;
          grid-template-columns: 1fr auto 1fr;
          align-items: center;
          gap: 16px;
          background: rgba(247, 248, 246, 0.84);
          backdrop-filter: blur(20px) saturate(140%);
          -webkit-backdrop-filter: blur(20px) saturate(140%);
          border: 1px solid rgba(255, 255, 255, 0.85);
          border-radius: 999px;
          padding: 11px 28px;
          box-shadow: 0 10px 30px rgba(18, 36, 34, 0.07), inset 0 1px 0 rgba(255, 255, 255, 0.9);
        }
        .v54-nav-group {
          display: flex;
          align-items: center;
          gap: 22px;
          flex-wrap: nowrap;
          overflow-x: auto;
          scrollbar-width: none;
        }
        .v54-nav-group::-webkit-scrollbar { display: none; }
        .v54-nav-group.right { justify-content: flex-end; }
        .v54-nav-link {
          background: transparent;
          border: none;
          padding: 4px 0;
          font-family: 'Plus Jakarta Sans', 'Be Vietnam Pro', sans-serif !important;
          font-size: 10.5px;
          font-weight: 600;
          letter-spacing: 0.13em;
          text-transform: uppercase;
          color: #364A48;
          cursor: pointer;
          white-space: nowrap;
          position: relative;
          transition: color 0.2s ease;
          display: inline-flex;
          align-items: center;
          gap: 5px;
        }
        .v54-nav-link:hover { color: #0E1D1C; }
        .v54-nav-link.active { color: #0E1D1C; font-weight: 700; }
        .v54-nav-link.active::after {
          content: "";
          position: absolute;
          left: 0; right: 0; bottom: -2px;
          height: 1.5px; border-radius: 2px; background: #142E2C;
        }
        .v55-nav-count {
          font-size: 10px; color: #647D7B; font-weight: 600; font-variant-numeric: tabular-nums;
        }
        .v54-brand-center {
          display: inline-flex; align-items: center; justify-content: center;
          cursor: pointer; text-decoration: none; padding: 0 12px;
        }
        .v54-brand-wordmark {
          font-family: 'Plus Jakarta Sans', 'Be Vietnam Pro', sans-serif !important;
          font-size: 19px; font-weight: 800; letter-spacing: 0.24em; padding-left: 0.24em;
          color: #112624; line-height: 1;
        }

        /* ====== 3. HIGH-FASHION EDITORIAL HEADING ====== */
        .v54-editorial-intro {
          max-width: 560px; margin: 38px auto 34px; padding: 0 18px; text-align: center;
        }
        .v55-ed-eyebrow {
          font-size: 10px; font-weight: 700; letter-spacing: 0.22em; text-transform: uppercase;
          color: #4A6663; margin-bottom: 8px;
        }
        .v54-ed-title {
          font-family: 'Cormorant Garamond', 'Playfair Display', Georgia, serif !important;
          font-size: clamp(30px, 3.8vw, 40px); font-weight: 600; color: #102422;
          margin: 0 0 10px; letter-spacing: 0.01em; line-height: 1.1;
        }
        .v54-ed-desc {
          font-size: 12px; line-height: 1.72; color: #3D5452; font-weight: 500;
          margin: 0 auto; max-width: 470px; letter-spacing: 0.01em;
        }
        .v54-ed-live-pill {
          display: inline-flex; align-items: center; justify-content: center; gap: 10px;
          flex-wrap: wrap; margin-top: 15px; padding: 6px 16px; border-radius: 999px;
          background: rgba(250, 250, 248, 0.76); backdrop-filter: blur(10px);
          border: 1px solid rgba(255, 255, 255, 0.85);
          font-size: 11.2px; font-weight: 600; color: #163330;
        }
        .v55-live-dot { width: 6px; height: 6px; border-radius: 50%; background: #1B4D48; display: inline-block; }

        /* ====== 4. 4-COLUMN BORDERLESS CAPSULE PRODUCT CARDS ====== */
        body:not(.is-admin) #productGrid {
          display: grid !important;
          grid-template-columns: repeat(4, minmax(0, 1fr)) !important;
          gap: 34px 26px !important;
          align-items: stretch !important;
        }
        @media (max-width: 1023px) {
          body:not(.is-admin) #productGrid {
            grid-template-columns: repeat(3, minmax(0, 1fr)) !important; gap: 24px 18px !important;
          }
        }
        @media (max-width: 640px) {
          .v54-pill-header-wrap { padding: 10px 12px 0; }
          .v54-pill-header { grid-template-columns: 1fr; gap: 8px; border-radius: 22px; padding: 10px 14px; }
          .v54-brand-center { order: -1; }
          .v54-brand-wordmark { font-size: 16px; letter-spacing: 0.22em; }
          .v54-nav-group, .v54-nav-group.right { justify-content: center; gap: 14px; }
          .v54-nav-link { font-size: 9.8px; letter-spacing: 0.1em; }
          .v54-editorial-intro { margin: 22px auto 20px; }
          .v54-ed-desc { font-size: 11.3px; }
          body:not(.is-admin) main { padding: 2px 12px 18px !important; }
          body:not(.is-admin) #productGrid {
            grid-template-columns: repeat(2, minmax(0, 1fr)) !important; gap: 16px 12px !important;
          }
        }

        body:not(.is-admin) #productGrid > .v54-pkfu-card {
          position: relative !important;
          background: #FAF9F6 !important;
          border: none !important;
          border-radius: 24px !important;
          padding: 0 !important;
          box-shadow: 0 20px 38px -12px rgba(15, 34, 32, 0.18), 0 6px 16px -4px rgba(15, 34, 32, 0.08) !important;
          display: flex !important; flex-direction: column !important;
          overflow: hidden !important; cursor: pointer !important;
          transition: transform 0.36s cubic-bezier(0.16, 1, 0.3, 1), box-shadow 0.36s cubic-bezier(0.16, 1, 0.3, 1) !important;
        }
        body:not(.is-admin) #productGrid > .v54-pkfu-card::before { display: none !important; content: none !important; }
        body:not(.is-admin) #productGrid > .v54-pkfu-card:hover {
          transform: translateY(-6px) !important;
          box-shadow: 0 28px 50px -12px rgba(15, 34, 32, 0.24), 0 10px 22px -6px rgba(15, 34, 32, 0.11) !important;
        }
        .v54-pkfu-media {
          position: relative; width: 100%; aspect-ratio: 4 / 4.75;
          background: #EAEAE5; overflow: hidden; flex-shrink: 0;
        }
        .v54-pkfu-media::after {
          content: ""; position: absolute; inset: 0; pointer-events: none;
          background: linear-gradient(180deg, rgba(16,36,34,0.02) 0%, rgba(16,36,34,0) 65%, rgba(16,36,34,0.04) 100%);
        }
        .v54-pkfu-media img {
          width: 100%; height: 100%; object-fit: cover; display: block;
          filter: contrast(1.02) saturate(0.98);
          transition: transform 0.55s cubic-bezier(0.16, 1, 0.3, 1);
        }
        .v54-pkfu-card:hover .v54-pkfu-media img { transform: scale(1.04); }
        .v54-in-cart-pill {
          position: absolute; top: 12px; left: 12px; z-index: 4;
          background: rgba(17, 38, 36, 0.82); color: #F6F6F2;
          font-size: 10px; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase;
          padding: 4px 10px; border-radius: 999px; backdrop-filter: blur(8px); font-variant-numeric: tabular-nums;
        }
        .v54-hover-cta {
          position: absolute; left: 50%; bottom: 12px; transform: translateX(-50%) translateY(8px);
          opacity: 0; z-index: 4; background: rgba(250, 249, 246, 0.94); backdrop-filter: blur(10px);
          color: #112624; padding: 6px 14px; border-radius: 999px;
          font-size: 10px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
          white-space: nowrap; box-shadow: 0 8px 20px rgba(15, 34, 32, 0.16);
          transition: opacity 0.25s ease, transform 0.25s ease; pointer-events: none;
        }
        .v54-pkfu-card:hover .v54-hover-cta { opacity: 1; transform: translateX(-50%) translateY(0); }

        .v54-pkfu-foot {
          position: relative; background: #FAF9F6; padding: 14px 38px 16px 38px;
          display: flex; flex-direction: column; align-items: center; justify-content: center;
          text-align: center; min-height: 66px; border-top: 1px solid rgba(16, 36, 34, 0.04); flex: 1;
        }
        .v54-pkfu-title {
          font-size: 12.8px; font-weight: 600; color: #152625; line-height: 1.35;
          max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }
        .v54-pkfu-price-row {
          margin-top: 3px; display: inline-flex; align-items: baseline; justify-content: center;
          gap: 6px; font-variant-numeric: tabular-nums;
        }
        .v54-pkfu-price { font-size: 11.5px; font-weight: 500; color: #617573; letter-spacing: 0.03em; }
        .v54-pkfu-orig { font-size: 10.5px; color: #9AA8A7; text-decoration: line-through; }
        .v54-pkfu-heart {
          position: absolute; right: 11px; top: 50%; transform: translateY(-50%);
          width: 30px; height: 30px; border: none; background: transparent; color: #4A5E5C;
          cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
          border-radius: 50%; transition: all 0.18s ease;
        }
        .v54-pkfu-heart:hover { background: rgba(20, 46, 44, 0.06); color: #112624; transform: translateY(-50%) scale(1.1); }
        .v54-pkfu-heart.is-fav { color: #B91C47; }
        .v54-pkfu-heart svg { width: 15px; height: 15px; display: block; }

        @media (max-width: 640px) {
          body:not(.is-admin) #productGrid > .v54-pkfu-card { border-radius: 18px !important; }
          .v54-pkfu-foot { padding: 11px 30px 13px 12px; min-height: 56px; align-items: flex-start; text-align: left; }
          .v54-pkfu-title { font-size: 12px; }
          .v54-pkfu-price { font-size: 11px; }
          .v54-pkfu-heart { right: 6px; width: 28px; height: 28px; }
          .v54-hover-cta { display: none; }
        }

        /* ====== 5. PAGINATION & BOTTOM FEATURE CAPSULE ====== */
        .v53-std-pager {
          display: flex; align-items: center; justify-content: center; gap: 8px;
          flex-wrap: wrap; margin: 34px 0 14px; padding: 6px 10px; user-select: none;
        }
        .v53-pg-btn {
          display: inline-flex; align-items: center; justify-content: center; gap: 5px;
          background: rgba(250, 249, 246, 0.85); color: #162625; backdrop-filter: blur(12px);
          border: 1px solid rgba(255, 255, 255, 0.85); border-radius: 999px;
          height: 36px; padding: 0 16px; font-size: 11.5px; font-weight: 600;
          letter-spacing: 0.06em; text-transform: uppercase; cursor: pointer; white-space: nowrap;
          box-shadow: 0 6px 18px rgba(15, 34, 32, 0.07); transition: all 0.2s ease;
        }
        .v53-pg-btn:hover:not(:disabled) { background: #142E2C; color: #F7F7F4; border-color: #142E2C; }
        .v53-pg-btn:disabled { opacity: 0.35; cursor: not-allowed; box-shadow: none; }
        .v53-pg-num {
          min-width: 36px; height: 36px; padding: 0 8px; border-radius: 50%;
          border: 1px solid rgba(255, 255, 255, 0.85); background: rgba(250, 249, 246, 0.85);
          color: #364A48; backdrop-filter: blur(12px); font-size: 12px; font-weight: 600;
          cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
          font-variant-numeric: tabular-nums; box-shadow: 0 6px 18px rgba(15, 34, 32, 0.06); transition: all 0.2s ease;
        }
        .v53-pg-num:hover { background: #FFFFFF; color: #102422; }
        .v53-pg-num.active { background: #142E2C; color: #F7F7F4; border-color: #142E2C; box-shadow: 0 8px 20px rgba(15, 34, 32, 0.2); }
        .v53-pg-dots { color: #526967; font-weight: 600; font-size: 13px; padding: 0 4px; }

        .v54-bottom-feature-wrap {
          max-width: 1180px; margin: 26px auto 12px; padding: 0 18px; display: flex; justify-content: center;
        }
        .v54-bottom-feature-card {
          width: 100%; max-width: 470px; background: #FAF9F6; border-radius: 24px; padding: 12px;
          box-shadow: 0 20px 42px -12px rgba(15, 34, 32, 0.18);
          display: grid; grid-template-columns: 140px 1fr; gap: 18px; align-items: center;
        }
        .v54-bf-img-box {
          width: 100%; aspect-ratio: 3 / 3.8; border-radius: 17px; overflow: hidden; background: #EAEAE5;
        }
        .v54-bf-img-box img { width: 100%; height: 100%; object-fit: cover; display: block; }
        .v54-bf-text { padding-right: 10px; color: #162625; }
        .v54-bf-text h3 {
          font-family: 'Cormorant Garamond', 'Playfair Display', serif !important;
          font-size: 20px; font-weight: 600; margin: 0 0 6px; color: #102422;
        }
        .v54-bf-text p { font-size: 11.5px; line-height: 1.62; color: #4F6664; margin: 0 0 12px; font-weight: 500; }
        .v54-bf-actions { display: flex; gap: 7px; flex-wrap: wrap; }
        .v54-bf-chip {
          background: #F0F3F2; color: #142E2C; border: 1px solid rgba(20, 46, 44, 0.12);
          border-radius: 999px; padding: 5px 12px; font-size: 10.5px; font-weight: 700;
          letter-spacing: 0.06em; text-transform: uppercase; cursor: pointer; transition: all 0.18s ease;
        }
        .v54-bf-chip:hover { background: #142E2C; color: #FAF9F6; }

        /* ====== 6. APPLE-GRADE FROSTED GLASS FLOATING BAG PILL ====== */
        body:not(.is-admin) .v48-basket-dock {
          width: min(94vw, 520px) !important;
          bottom: max(14px, env(safe-area-inset-bottom, 14px)) !important;
          z-index: 90 !important;
        }
        body:not(.is-admin) .v48-basket-dock.is-empty-bag {
          opacity: 0 !important; visibility: hidden !important; pointer-events: none !important;
          transform: translateX(-50%) translateY(20px) !important;
        }
        .v55-glass-bag-bar {
          pointer-events: auto; width: 100%; background: rgba(20, 43, 41, 0.88);
          backdrop-filter: blur(22px) saturate(150%); -webkit-backdrop-filter: blur(22px) saturate(150%);
          border: 1px solid rgba(255, 255, 255, 0.18); border-radius: 999px;
          padding: 8px 10px 8px 14px; box-shadow: 0 20px 44px rgba(10, 26, 24, 0.32);
          display: flex; align-items: center; justify-content: space-between; gap: 12px;
          cursor: pointer; color: #F7F7F4; transition: transform 0.22s ease, box-shadow 0.22s ease;
        }
        .v55-glass-bag-bar:hover { transform: translateY(-2px); box-shadow: 0 24px 50px rgba(10, 26, 24, 0.38); }
        .v55-gb-thumbs { display: flex; align-items: center; flex-shrink: 0; }
        .v55-gb-thumb {
          width: 34px; height: 34px; border-radius: 50%; overflow: hidden;
          border: 1.5px solid rgba(255, 255, 255, 0.88); background: #EAEAE5; margin-left: -10px;
          box-shadow: 0 3px 8px rgba(0,0,0,0.22); position: relative;
        }
        .v55-gb-thumb:first-child { margin-left: 0; }
        .v55-gb-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
        .v55-gb-info { display: flex; flex-direction: column; min-width: 0; flex: 1; }
        .v55-gb-title {
          font-size: 12.5px; font-weight: 700; color: #FAF9F6;
          white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-variant-numeric: tabular-nums;
        }
        .v55-gb-sub { font-size: 10.8px; font-weight: 500; color: #B4D6D3; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .v55-gb-cta {
          flex-shrink: 0; background: #FAF9F6; color: #112624; border: none; border-radius: 999px;
          padding: 9px 16px; font-size: 11.2px; font-weight: 800; letter-spacing: 0.06em;
          text-transform: uppercase; cursor: pointer; white-space: nowrap;
        }

        /* ====== 7. STYLISH FOOTWEAR ROTATION & AUTO AI TRY-ON STUDIO MODAL (EXACT VIDEO ARCHITECTURE!) ====== */
        .v54-qs-backdrop {
          position: fixed; inset: 0; z-index: 2147483200;
          background: rgba(12, 26, 25, 0.62);
          backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
          display: none; align-items: center; justify-content: center; padding: 14px;
        }
        .v54-qs-backdrop.open { display: flex !important; }

        .v57-rot-dialog {
          position: relative; width: 100%; max-width: 970px; max-height: 92dvh;
          background: #EFEFED;
          border: 1px solid rgba(255, 255, 255, 0.92);
          border-radius: 28px;
          box-shadow: 0 34px 80px rgba(8, 20, 19, 0.42);
          overflow: hidden;
          display: grid;
          grid-template-columns: 1.24fr 0.86fr;
          animation: none;
        }
        .v57-rot-dialog.v59-open-once {
          animation: v59DialogOpenOnce 0.22s cubic-bezier(0.16, 1, 0.3, 1);
        }
        @keyframes v59DialogOpenOnce {
          0% { opacity: 0; transform: scale(0.96) translateY(10px); }
          100% { opacity: 1; transform: scale(1) translateY(0); }
        }
        .v54-qs-close {
          position: absolute; top: 14px; right: 14px; z-index: 30;
          width: 34px; height: 34px; border-radius: 50%; border: none;
          background: rgba(20, 46, 44, 0.08); color: #142E2C;
          font-size: 15px; font-weight: 700; cursor: pointer;
          display: flex; align-items: center; justify-content: center;
          transition: background 0.18s ease;
        }
        .v54-qs-close:hover { background: rgba(20, 46, 44, 0.18); }

        /* Left Column: Exact Video Stage (#EFEFED Canvas, Top-Left Editorial Title, Center Model, Lower-Right Color Circles, Bottom Folder Cards) */
        .v57-rot-stage-col {
          position: relative;
          background: #EFEFED;
          display: flex;
          flex-direction: column;
          justify-content: space-between;
          padding: 22px 22px 16px;
          min-height: 540px;
          overflow: hidden;
          user-select: none;
        }
        .v57-rot-top-bar {
          display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; z-index: 10;
        }
        .v57-rot-kicker {
          font-size: 10px; font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase;
          color: #111616; line-height: 1.28;
        }
        .v57-rot-big-title {
          font-family: 'Plus Jakarta Sans', 'Be Vietnam Pro', sans-serif !important;
          font-size: 26px; font-weight: 400; color: #111616; line-height: 1.15;
          margin-top: 8px; max-width: 190px; letter-spacing: -0.025em;
        }
        .v57-mode-tabs {
          display: inline-flex; gap: 3px; background: rgba(255,255,255,0.75);
          padding: 3px; border-radius: 999px; border: 1px solid rgba(20,46,44,0.08);
          backdrop-filter: blur(8px);
        }
        .v57-mode-tab {
          border: none; background: transparent; color: #4A5E5C;
          font-size: 10px; font-weight: 700; letter-spacing: 0.05em; text-transform: uppercase;
          padding: 5px 10px; border-radius: 999px; cursor: pointer; white-space: nowrap;
          transition: all 0.16s ease;
        }
        .v57-mode-tab.active {
          background: #142E2C; color: #FAF9F6;
        }

        /* Center Canvas holding the Locked Reference Photo / AI Try-On Output */
        .v57-center-canvas {
          position: relative;
          flex: 1;
          display: flex;
          align-items: center;
          justify-content: center;
          margin: 6px 0 12px;
          min-height: 320px;
        }
        .v57-photo-frame {
          position: relative;
          width: min(100%, 316px);
          aspect-ratio: 3 / 4;
          border-radius: 20px;
          overflow: hidden;
          background: #E4E2DC;
          box-shadow: 0 20px 44px rgba(15, 34, 32, 0.16);
        }
        .v57-photo-frame img,
        .v57-photo-frame video {
          width: 100%; height: 100%; object-fit: cover; display: block;
          animation: none !important;
          transition: none !important;
        }

        /* Shimmer Scanning Beam while AI Try-On is generating */
        .v57-ai-scan-overlay {
          position: absolute; inset: 0; z-index: 8;
          background: rgba(16, 36, 34, 0.22);
          backdrop-filter: blur(2px);
          display: flex; flex-direction: column; align-items: center; justify-content: flex-end;
          padding: 16px;
        }
        .v57-ai-scan-beam {
          position: absolute; left: 0; right: 0; height: 3px;
          background: linear-gradient(90deg, transparent, #FFFFFF, #8AD2D1, #FFFFFF, transparent);
          box-shadow: 0 0 18px 4px rgba(138, 210, 209, 0.85);
          animation: v57ScanSweep 1.6s ease-in-out infinite;
        }
        @keyframes v57ScanSweep {
          0% { top: 44%; opacity: 0.3; }
          50% { top: 84%; opacity: 1; }
          100% { top: 44%; opacity: 0.3; }
        }
        .v57-ai-scan-pill {
          position: relative; z-index: 9;
          background: rgba(20, 46, 44, 0.92); color: #FAF9F6;
          padding: 7px 14px; border-radius: 999px; font-size: 10.8px; font-weight: 600;
          letter-spacing: 0.02em; display: inline-flex; align-items: center; gap: 8px;
          box-shadow: 0 8px 20px rgba(0,0,0,0.25);
        }
        .v57-spinner {
          width: 12px; height: 12px; border-radius: 50%;
          border: 2px solid rgba(255,255,255,0.3); border-top-color: #FFFFFF;
          animation: v57Spin 0.75s linear infinite;
        }
        @keyframes v57Spin { to { transform: rotate(360deg); } }

        /* Product Reference Mini Inset (Bottom-Left of Photo Frame) + Status Badge */
        .v57-shoe-ref-pip {
          position: absolute; left: 10px; bottom: 10px; z-index: 7;
          width: 62px; height: 62px; border-radius: 13px; overflow: hidden;
          border: 2px solid #FFFFFF; background: #FFFFFF;
          box-shadow: 0 8px 18px rgba(0,0,0,0.22); cursor: pointer;
          transition: transform 0.18s ease;
        }
        .v57-shoe-ref-pip:hover { transform: scale(1.06); }
        .v57-shoe-ref-pip img { width: 100%; height: 100%; object-fit: cover; display: block; }
        .v57-tryon-badge {
          position: absolute; top: 10px; left: 10px; z-index: 7;
          background: rgba(20, 46, 44, 0.82); color: #FAF9F6; backdrop-filter: blur(8px);
          padding: 4px 10px; border-radius: 999px; font-size: 9.8px; font-weight: 700;
          letter-spacing: 0.06em; text-transform: uppercase;
        }
        .v57-regen-btn {
          position: absolute; bottom: 10px; right: 10px; z-index: 7;
          background: rgba(250, 249, 246, 0.92); color: #142E2C;
          border: 1px solid rgba(20,46,44,0.15); border-radius: 999px;
          padding: 5px 11px; font-size: 10px; font-weight: 700; cursor: pointer;
          box-shadow: 0 4px 12px rgba(0,0,0,0.14);
        }
        .v57-regen-btn:hover { background: #142E2C; color: #FAF9F6; }

        /* Lower-Right Vertical Stack of Large Circular Color Swatches (Exact Video Frames 00:01–00:11!) */
        .v57-color-dots-rail {
          position: absolute; right: 14px; bottom: 10px;
          z-index: 11; display: flex; flex-direction: column; gap: 10px;
          align-items: center;
        }
        .v57-color-dot {
          width: 30px; height: 30px; border-radius: 50%;
          border: 1.5px solid rgba(17, 22, 22, 0.26);
          cursor: pointer; padding: 0; position: relative;
          box-shadow: 0 3px 8px rgba(0, 0, 0, 0.08);
          transition: none;
        }
        .v57-color-dot.active {
          border-color: #111616;
          box-shadow: 0 0 0 2.5px #EFEFED, 0 0 0 4.5px #111616;
        }

        /* Bottom Folder-Outline Product Switcher Row (Exact Video Folder Silhouette with Raised Tab Ear!) */
        .v57-folder-dock {
          position: relative; z-index: 10;
          display: flex; align-items: flex-end; gap: 12px;
          overflow-x: auto; padding: 14px 4px 2px;
          scrollbar-width: none; -webkit-overflow-scrolling: touch;
        }
        .v57-folder-dock::-webkit-scrollbar { display: none; }
        .v57-folder-card {
          position: relative; flex: 0 0 96px; height: 68px;
          background: transparent;
          border: 1.25px solid #9FA5A4;
          border-radius: 0 11px 11px 11px;
          padding: 4px; cursor: pointer;
          display: flex; align-items: center; justify-content: center;
          transition: none;
        }
        /* Raised Top-Left Folder Tab Ear matching the video */
        .v57-folder-card::before {
          content: ""; position: absolute; top: -8px; left: -1.25px;
          width: 36px; height: 8px;
          background: #EFEFED;
          border-top: 1.25px solid #9FA5A4;
          border-left: 1.25px solid #9FA5A4;
          border-right: 1.25px solid #9FA5A4;
          border-radius: 6px 6px 0 0;
          transition: all 0.2s ease;
        }
        .v57-folder-card:hover {
          background: rgba(255, 255, 255, 0.55);
          transform: translateY(-2px);
        }
        .v57-folder-card.active {
          background: #FFFFFF;
          border-color: #142E2C;
          border-width: 1.7px;
          box-shadow: 0 10px 22px rgba(15, 34, 32, 0.12);
          transform: translateY(-3px);
        }
        .v57-folder-card.active::before {
          background: #FFFFFF;
          border-color: #142E2C;
          border-width: 1.7px 1.7px 0 1.7px;
          left: -1.7px;
        }
        .v57-folder-card img {
          width: 100%; height: 108%; margin-top: -6%;
          object-fit: cover; border-radius: 7px; display: block;
          box-shadow: 0 4px 10px rgba(0,0,0,0.08);
        }
        .v57-folder-sku {
          position: absolute; bottom: 3px; right: 5px;
          background: rgba(20, 46, 44, 0.82); color: #FAF9F6;
          font-size: 8.5px; font-weight: 700; padding: 1px 4.5px; border-radius: 4px;
        }

        /* Strict Prompt Inspector Panel & Optional API Key Config Box */
        .v57-prompt-box {
          width: 100%; max-width: 345px; background: #FFFFFF;
          border: 1px solid #D0DBD9; border-radius: 18px; padding: 14px;
          box-shadow: 0 12px 28px rgba(15,34,32,0.1);
          display: flex; flex-direction: column; gap: 10px; font-size: 11.5px; color: #162625;
        }
        .v57-prompt-textarea {
          width: 100%; height: 145px; border: 1px solid #CBD5E1; border-radius: 10px;
          padding: 8px 10px; font-size: 11px; line-height: 1.48; color: #1E293B;
          background: #F8FAFC; resize: none; font-family: ui-monospace, SFMono-Regular, Menlo, monospace !important;
        }
        .v57-key-row { display: flex; gap: 6px; align-items: center; }
        .v57-key-inp {
          flex: 1; height: 34px; border: 1px solid #CBD5E1; border-radius: 8px;
          padding: 0 10px; font-size: 16px; background: #FFFFFF; color: #142E2C;
        }

        /* Right Column: Purchase Info, Color & Size Selection, Add to Bag */
        .v54-qs-info-col {
          padding: 26px 24px 22px; background: #FAF9F6; overflow-y: auto;
          display: flex; flex-direction: column; gap: 14px;
          border-left: 1px solid rgba(20, 46, 44, 0.07);
        }
        .v54-qs-sku-row { display: flex; align-items: center; gap: 8px; padding-right: 34px; flex-wrap: wrap; }
        .v54-qs-sku-tag {
          background: #EAEFED; color: #142E2C; font-size: 10.5px; font-weight: 700;
          letter-spacing: 0.08em; text-transform: uppercase; padding: 4px 10px; border-radius: 999px;
        }
        .v54-qs-promo-tag {
          background: #F3ECEE; color: #881337; font-size: 10.5px; font-weight: 700;
          padding: 4px 10px; border-radius: 999px;
        }
        .v54-qs-name {
          font-family: 'Cormorant Garamond', 'Playfair Display', serif !important;
          font-size: 24px; font-weight: 600; color: #102422; line-height: 1.2; margin: 0;
        }
        .v54-qs-price-box { display: flex; align-items: baseline; gap: 10px; font-variant-numeric: tabular-nums; }
        .v54-qs-price-sale { font-size: 19px; font-weight: 700; color: #142E2C; }
        .v54-qs-price-orig { font-size: 13px; color: #94A3B8; text-decoration: line-through; }
        .v54-qs-sec-lbl {
          font-size: 11px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
          color: #4F6664; margin-bottom: 8px; display: flex; align-items: center; justify-content: space-between;
        }
        .v54-qs-sizes { display: flex; flex-wrap: wrap; gap: 7px; }
        .v54-qs-sz-btn {
          border: 1px solid #D0DBD9; background: #FFFFFF; color: #263A38;
          border-radius: 10px; padding: 8px 13px; font-size: 12px; font-weight: 600;
          cursor: pointer; transition: none;
        }
        .v54-qs-sz-btn:hover { border-color: #142E2C; }
        .v54-qs-sz-btn.active { background: #142E2C; color: #FAF9F6; border-color: #142E2C; }
        .v54-qs-qty-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding-top: 2px; }
        .v54-qs-stepper {
          display: inline-flex; align-items: center; border: 1px solid #D0DBD9;
          border-radius: 999px; background: #FFFFFF; overflow: hidden;
        }
        .v54-qs-stepper button {
          width: 34px; height: 34px; border: none; background: transparent;
          color: #142E2C; font-size: 15px; font-weight: 600; cursor: pointer;
        }
        .v54-qs-stepper span {
          min-width: 30px; text-align: center; font-size: 13px; font-weight: 700;
          color: #142E2C; font-variant-numeric: tabular-nums;
        }
        .v54-qs-actions { display: flex; flex-direction: column; gap: 8px; margin-top: auto; padding-top: 8px; }
        .v54-qs-add-btn {
          width: 100%; padding: 13px 18px; border: none; border-radius: 999px;
          background: #142E2C; color: #FAF9F6; font-size: 12px; font-weight: 700;
          letter-spacing: 0.08em; text-transform: uppercase; cursor: pointer;
          box-shadow: 0 10px 24px rgba(16, 36, 34, 0.22); transition: all 0.18s ease;
        }
        .v54-qs-add-btn:hover { background: #1E423F; transform: translateY(-1px); }
        .v54-qs-sub-btns { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
        .v54-qs-sec-btn {
          padding: 9px 12px; border-radius: 999px; border: 1px solid #D0DBD9;
          background: #FFFFFF; color: #142E2C; font-size: 11px; font-weight: 600;
          cursor: pointer; text-align: center; transition: all 0.16s ease;
        }
        .v54-qs-sec-btn:hover { border-color: #142E2C; background: #F2F5F4; }

        @media (max-width: 760px) {
          .v54-qs-backdrop { align-items: flex-end; padding: 0; }
          .v57-rot-dialog {
            grid-template-columns: 1fr; max-height: 92dvh;
            border-radius: 24px 24px 0 0; border-bottom: none; overflow-y: auto;
          }
          .v57-rot-dialog.v59-open-once {
            animation: v59SheetOpenOnce 0.22s cubic-bezier(0.16, 1, 0.3, 1);
          }
          @keyframes v59SheetOpenOnce {
            0% { opacity: 0; transform: translateY(24px); }
            100% { opacity: 1; transform: translateY(0); }
          }
          .v57-rot-stage-col { min-height: 420px; padding: 14px 14px 12px; }
          .v57-rot-big-title { font-size: 19px; max-width: 165px; }
          .v57-photo-frame { width: min(74vw, 248px); }
          .v57-color-dots-rail { right: 8px; bottom: 8px; gap: 8px; }
          .v57-color-dot { width: 25px; height: 25px; }
          .v57-folder-card { flex: 0 0 78px; height: 56px; }
          .v54-qs-info-col { padding: 16px 16px calc(22px + env(safe-area-inset-bottom, 0px)); overflow-y: visible; }
          .v54-qs-name { font-size: 21px; }
        }
      `;
      document.head.appendChild(ps);
    }

    // Sleek Apple-Glass Floating Bag Pill
    v48RenderVisualBasketDock = function() {
      let dock = document.getElementById("v48BasketDock");
      if (!dock) {
        dock = document.createElement("div");
        dock.id = "v48BasketDock";
        dock.className = "v48-basket-dock";
        document.body.appendChild(dock);
      }
      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      if (st.totalQty <= 0) {
        dock.classList.add("is-empty-bag");
        dock.innerHTML = "";
        return;
      }
      dock.classList.remove("is-empty-bag", "is-collapsed");

      const prodMap = {};
      (PRODUCTS || []).forEach((p) => { prodMap[p.sku] = p; });
      const thumbs = (cart || []).slice(-4).map((c) => {
        const imgU = c.image || v48GetPrimaryImg(prodMap[c.sku]);
        return `<div class="v55-gb-thumb"><img src="${imgU}" referrerpolicy="no-referrer" alt=""></div>`;
      }).join("");

      const en = currentLang === "EN";
      const titleTxt = en
        ? `Bag: ${st.totalQty} pair(s) • ${v44FmtVnd(st.payable)}`
        : `Giỏ đồ: ${st.totalQty} đôi • ${v44FmtVnd(st.payable)}`;
      let subTxt = "";
      if (st.mod3 === 2) {
        subTxt = en ? "Add 1 more pair for 1 Free 0đ gift pair" : "Chọn thêm 1 đôi nữa để được tặng 0đ 1 đôi";
      } else if (st.freeCount > 0) {
        subTxt = en
          ? `Gifted ${st.freeCount} pair(s) (-${v44FmtVnd(st.giftDiscount)})${st.isFreeship ? " • Freeship" : ""}`
          : `Đã tặng ${st.freeCount} đôi 0đ (-${v44FmtVnd(st.giftDiscount)})${st.isFreeship ? " • Đã Freeship" : ""}`;
      } else {
        subTxt = en ? `Add ${3 - st.mod3} more pair(s) for Buy 2 Get 1` : `Thêm ${3 - st.mod3} đôi để nhận Mua 2 Tặng 1`;
      }

      dock.innerHTML = `
        <div class="v55-glass-bag-bar" id="v48BasketStage" onclick="v48OpenOrderSlip(event)">
          <div class="v55-gb-thumbs" id="v48BasketWell">${thumbs}</div>
          <div class="v55-gb-info">
            <div class="v55-gb-title">${titleTxt}</div>
            <div class="v55-gb-sub">${subTxt}</div>
          </div>
          <button type="button" class="v55-gb-cta" onclick="v48OpenOrderSlip(event)">
            ${en ? "Checkout →" : "Chốt Đơn →"}
          </button>
        </div>
      `;
      v48SyncModalOverlayState();
    };

    const v54HeartSvg = (filled) => filled
      ? `<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.6"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/></svg>`
      : `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>`;

    const v54EscHtml = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

    const v54FormatCardTitle = (p) => {
      const code = String(p.sku || "").trim().toUpperCase();
      let raw = String(p.name || "").trim();
      raw = raw.replace(new RegExp("\\s*[-–•#]?\\s*\\[?" + code + "\\]?\\s*$", "i"), "").trim();
      if (!raw) return code;
      const lower = raw.toLowerCase();
      const shortTypeMatchers = [
        [/^giày\s+búp\s+bê/i, "Giày búp bê"],
        [/^giày\s+mary\s*jane/i, "Mary Jane"],
        [/^giày\s+cao\s+gót/i, "Giày cao gót"],
        [/^giày\s+sục/i, "Giày sục"],
        [/^giày\s+lười|^loafer/i, "Giày Loafer"],
        [/^giày\s+oxford/i, "Giày Oxford"],
        [/^giày\s+boot|^boot|^bốt/i, "Giày Boot"],
        [/^giày\s+thể\s+thao|^sneaker/i, "Sneaker"],
        [/^giày\s+sandal|^sandal|^xăng\s*đan/i, "Sandal"],
        [/^dép\s+đế\s+cao/i, "Dép đế cao"],
        [/^dép\s+cao\s+gót|^guốc/i, "Guốc cao gót"],
        [/^dép\s+sục|^sục/i, "Sục nữ"],
        [/^dép\s+kẹp|^dép\s+xỏ\s+ngón/i, "Dép xỏ ngón"],
        [/^dép\s+lê|^dép\s+quai/i, "Dép quai"]
      ];
      for (const [rx, label] of shortTypeMatchers) {
        if (rx.test(lower) && raw.length > 18) return `${label} · ${code}`;
      }
      if (raw.length > 19) {
        const words = raw.split(/\s+/).slice(0, 3).join(" ");
        return `${words} · ${code}`;
      }
      return `${raw} · ${code}`;
    };

    const v54GetAllMediaForProduct = (p) => {
      const list = [];
      if (p && p.video && !String(p.video).startsWith("data:image")) {
        list.push({ type: "video", url: p.video, thumb: v48GetPrimaryImg(p) });
      }
      const imgs = [];
      if (p && p.image && !String(p.image).startsWith("data:image/svg")) imgs.push(p.image);
      if (p && Array.isArray(p.images)) p.images.forEach((u) => { if (u && !imgs.includes(u)) imgs.push(u); });
      if (!imgs.length && p && Array.isArray(p.sapoImages)) p.sapoImages.forEach((u) => { if (u && !imgs.includes(u)) imgs.push(u); });
      if (!imgs.length) imgs.push(HAVANA_PK_LOGO_URI);
      imgs.forEach((u) => list.push({ type: "image", url: u, thumb: u }));
      return list;
    };

    window.v54ToggleSearchBar = function() {
      const inp = document.getElementById("searchInput");
      if (inp && inp.value.trim() && v54SearchOpen) {
        inp.value = "";
        v54SearchOpen = false;
        document.body.classList.remove("v54-search-active");
        renderCatalog();
        return;
      }
      v54SearchOpen = !v54SearchOpen;
      document.body.classList.toggle("v54-search-active", v54SearchOpen);
      if (v54SearchOpen && inp) setTimeout(() => inp.focus(), 40);
    };

    // Render Top Frosted Pill Header (ONLY COLLECTION & CAMPAIGN ON LEFT!) + Editorial Intro + Bottom AI Try-On Showcase Card
    const v54RenderPkfuChrome = () => {
      if (document.body.classList.contains("is-admin")) return;
      const mainEl = document.querySelector("main");
      if (!mainEl) return;

      const en = currentLang === "EN";
      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      const availList = (PRODUCTS || []).filter((p) => v44IsPkItem(p) && getProductTotal(p) >= MIN_STOCK_V44);
      const allCnt = availList.length;
      const firstSku = availList[0] ? availList[0].sku : "";
      const qVal = (document.getElementById("searchInput")?.value || "").trim();
      if (qVal && !v54SearchOpen) {
        v54SearchOpen = true;
        document.body.classList.add("v54-search-active");
      }

      let hdrWrap = document.getElementById("v54PillHeaderWrap");
      if (!hdrWrap) {
        hdrWrap = document.createElement("div");
        hdrWrap.id = "v54PillHeaderWrap";
        hdrWrap.className = "v54-pill-header-wrap";
        mainEl.parentNode.insertBefore(hdrWrap, mainEl);
      }
      document.body.classList.add("v56-chrome-ready");
      hdrWrap.innerHTML = `
        <div class="v54-pill-header">
          <div class="v54-nav-group left">
            <button type="button" class="v54-nav-link ${v48ActiveZineTab === "ALL" ? "active" : ""}" onclick="v48SetZineTab('ALL')">
              ${en ? "COLLECTION" : "BỘ SƯU TẬP"} <span class="v55-nav-count">${allCnt}</span>
            </button>
            <button type="button" class="v54-nav-link" onclick="openPkCampaignPoster()">
              ${en ? "CAMPAIGN" : "ƯU ĐÃI"}
            </button>
          </div>

          <div class="v54-brand-center" onclick="v48SetZineTab('ALL')" title="HAVANA">
            <span class="v54-brand-wordmark">HAVANA</span>
          </div>

          <div class="v54-nav-group right">
            <button type="button" class="v54-nav-link ${v54SearchOpen ? "active" : ""}" onclick="v54ToggleSearchBar()">
              ${en ? "SEARCH" : "TÌM KIẾM"}
            </button>
            <button type="button" class="v54-nav-link ${v48ActiveZineTab === "FAV" ? "active" : ""}" onclick="v48SetZineTab('FAV')">
              ${en ? "WISHLIST" : "YÊU THÍCH"} <span class="v55-nav-count">${v48FavSkus.size}</span>
            </button>
            <button type="button" class="v54-nav-link" onclick="v48OpenOrderSlip(event)">
              ${en ? "BAG" : "GIỎ ĐỒ"} <span class="v55-nav-count">${st.totalQty}</span>
            </button>
            <button type="button" class="v54-nav-link" onclick="setLang('${en ? "VI" : "EN"}')">
              ${en ? "VI" : "EN"}
            </button>
          </div>
        </div>
      `;

      let introEl = document.getElementById("v54EditorialIntro");
      if (!introEl) {
        introEl = document.createElement("section");
        introEl.id = "v54EditorialIntro";
        introEl.className = "v54-editorial-intro";
        mainEl.parentNode.insertBefore(introEl, mainEl);
      }

      let livePill = "";
      if (st.totalQty > 0) {
        let gTxt = "";
        if (st.mod3 === 1) {
          gTxt = en ? `Select 2 more pairs to receive 1 complimentary 0đ pair` : `Chọn thêm 2 đôi để nhận đặc quyền tặng 0đ 1 đôi`;
        } else if (st.mod3 === 2) {
          gTxt = en ? `1 pair away — your lowest-priced pair becomes 0đ complimentary` : `Chọn thêm 1 đôi nữa — đôi giá thấp nhất sẽ được tặng 0đ`;
        } else {
          gTxt = en ? `${st.freeCount} complimentary pair(s) applied (-${v44FmtVnd(st.giftDiscount)})` : `Đã áp dụng tặng ${st.freeCount} đôi 0đ (-${v44FmtVnd(st.giftDiscount)})`;
        }
        const sTxt = st.isFreeship
          ? (en ? "Freeship unlocked" : "Đã miễn phí vận chuyển")
          : (en ? `+${v44FmtVnd(st.shipNeed)} for Freeship` : `+${v44FmtVnd(st.shipNeed)} để Freeship`);
        livePill = `<div class="v54-ed-live-pill"><span class="v55-live-dot"></span><span>${gTxt}</span><span style="opacity:0.4;">|</span><span>${sTxt}</span></div>`;
      }

      introEl.innerHTML = `
        <div class="v55-ed-eyebrow">FOOTWEAR WEEK · 10.12 — 13.12</div>
        <h1 class="v54-ed-title">${v48ActiveZineTab === "FAV" ? (en ? "Saved Pieces" : "Danh Mục Yêu Thích") : (en ? "Footwear Collection" : "Giày &amp; Dép Nữ")}</h1>
        <p class="v54-ed-desc">
          ${en
            ? "Complimentary 0đ gift on the lowest-priced pair for every 3 pairs selected (Buy 2 Get 1 · 4 Get 2 · 6 Get 3), with nationwide free shipping from 299.000đ."
            : "Đặc quyền Mua 2 Tặng 1 · 4 Tặng 2 · 6 Tặng 3 (tặng miễn phí 0đ sản phẩm có giá thấp nhất trong đơn) &amp; Miễn phí vận chuyển cho đơn từ 299.000đ."}
        </p>
        ${livePill}
      `;

      // Bottom Feature Capsule showcasing the AI Virtual Try-On onto the Locked Reference Photo
      let bfWrap = document.getElementById("v54BottomFeatureWrap");
      if (!bfWrap) {
        bfWrap = document.createElement("div");
        bfWrap.id = "v54BottomFeatureWrap";
        bfWrap.className = "v54-bottom-feature-wrap";
        const spacer = document.getElementById("v49BottomClearanceSpacer");
        if (spacer && spacer.parentNode) spacer.parentNode.insertBefore(bfWrap, spacer);
        else mainEl.parentNode.appendChild(bfWrap);
      }
      bfWrap.innerHTML = `
        <div class="v54-bottom-feature-card">
          <div class="v54-bf-img-box">
            <img src="${V57_TRYON_REF_URI}" alt="Havana Virtual Try-On Reference">
          </div>
          <div class="v54-bf-text">
            <h3>${en ? "AI Virtual Try-On" : "Ướm Thử Giày Tự Động"}</h3>
            <p>${en
              ? "Click any footwear card above to automatically try the exact shoe design onto our reference lookbook scene with 1:1 product detail preservation."
              : "Chạm vào bất kỳ ảnh sản phẩm nào phía trên để tự động ướm đôi giày đó lên chân mẫu tham chiếu với độ chính xác chi tiết sản phẩm 1:1."}</p>
            <div class="v54-bf-actions">
              ${firstSku ? `<button type="button" class="v54-bf-chip" onclick="v54OpenQuickShop('${firstSku}', event)">✨ ${en ? "Try First Pair" : "Thử Mẫu Đầu Tiên"}</button>` : ""}
              <button type="button" class="v54-bf-chip" onclick="openPkCampaignPoster()">${en ? "Campaign" : "Thiệp Ưu Đãi"}</button>
            </div>
          </div>
        </div>
      `;
    };

    window.v48ToggleFav = function(sku, ev) {
      if (ev) { ev.stopPropagation(); ev.preventDefault(); }
      const k = String(sku || "").trim().toUpperCase();
      if (!k) return;
      if (v48FavSkus.has(k)) v48FavSkus.delete(k);
      else v48FavSkus.add(k);
      try { localStorage.setItem("havana_pk_favs_v48", JSON.stringify([...v48FavSkus])); } catch (_) {}
      v54RenderPkfuChrome();
      if (v48ActiveZineTab === "FAV") {
        renderCatalog();
      } else {
        document.querySelectorAll(`.v54-pkfu-heart[data-sku="${k}"]`).forEach((btn) => {
          const on = v48FavSkus.has(k);
          btn.classList.toggle("is-fav", on);
          btn.innerHTML = v54HeartSvg(on);
        });
      }
      if (v54QuickShopState.open && v54QuickShopState.sku === k) {
        v54RenderQuickShopModal();
      }
    };

    // ====== AUTO AI VIRTUAL TRY-ON ENGINE (TRIGGERED IMMEDIATELY ON PRODUCT CLICK & COLOR/FOLDER ROTATION!) ======
    let v57LastTryOnError = "";

    const v57GetCacheKey = (sku, colorName) => {
      const cNorm = String(colorName || "DEFAULT").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[đĐ]/g, "d").toUpperCase().replace(/[^A-Z0-9]+/g, "_");
      return `v57_${String(sku || "").toUpperCase()}_${cNorm}`;
    };

    const v57FindPreRenderedRepoTryOn = (p, colorName) => {
      if (!p || !p.tryonMap || typeof p.tryonMap !== "object") return "";
      const cNorm = String(colorName || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[đĐ]/g, "d").toUpperCase();
      for (const [k, url] of Object.entries(p.tryonMap)) {
        if (k !== "DEFAULT" && cNorm.includes(k)) return url;
      }
      return p.tryonMap.DEFAULT || "";
    };

    let v60KeyDiagState = { busy: false, ok: null, msg: "" };

    window.v60RunApiKeyDiagnostic = async function() {
      const inp = document.getElementById("v57GeminiKeyInput");
      let typedKey = inp ? (inp.value || "").trim() : "";
      if (typedKey) {
        try { localStorage.setItem("havana_gemini_api_key_v57", typedKey); } catch (_) {}
      } else {
        try { typedKey = (localStorage.getItem("havana_gemini_api_key_v57") || "").trim(); } catch (_) {}
      }
      v60KeyDiagState = { busy: true, ok: null, msg: "Đang kiểm tra kết nối API Key & danh sách model ảnh 2026..." };
      if (v54QuickShopState.open) v54RenderQuickShopModal();

      try {
        const hdrs = {};
        if (typedKey) hdrs["X-Gemini-Api-Key"] = typedKey;
        const res = await fetch("./api/tryon?check=" + Date.now(), { method: "GET", headers: hdrs });
        if (res.ok) {
          const j = await res.json();
          v60KeyDiagState = {
            busy: false,
            ok: Boolean(j && j.ok),
            msg: (j && j.message) || "Đã kiểm tra xong."
          };
          if (v54QuickShopState.open) v54RenderQuickShopModal();
          return;
        }
      } catch (_) {}

      // Fallback direct browser check if `/api/tryon` GET not deployed yet
      if (!typedKey) {
        v60KeyDiagState = {
          busy: false,
          ok: false,
          msg: "Chưa có key lưu trên trình duyệt và endpoint /api/tryon chưa cập nhật bản v60. Hãy dán mã AIza... vào ô trên rồi bấm Kiểm tra lại."
        };
      } else {
        try {
          const lm = await fetch(`https://generativelanguage.googleapis.com/v1beta/models?pageSize=100&key=${encodeURIComponent(typedKey)}`);
          const lt = await lm.text();
          if (!lm.ok) {
            v60KeyDiagState = { busy: false, ok: false, msg: v60TranslateGeminiErr(lm.status, lt, "ListModels") };
          } else {
            const lj = JSON.parse(lt);
            const imgM = (lj.models || []).map((m) => String(m.name || "").replace(/^models\//, "")).filter((id) => /image|banana/i.test(id) && !/2\.0-flash-exp/i.test(id));
            v60KeyDiagState = {
              busy: false,
              ok: true,
              msg: `Key hợp lệ! Tìm thấy ${imgM.length} model ảnh khả dụng: ${imgM.slice(0, 4).join(", ") || "Mặc định"}. Bấm 'Lưu & Thử' để chạy ướm giày.`
            };
          }
        } catch (e) {
          v60KeyDiagState = { busy: false, ok: false, msg: String((e && e.message) || e) };
        }
      }
      if (v54QuickShopState.open) v54RenderQuickShopModal();
    };

    window.v57SaveClientGeminiKey = function() {
      const inp = document.getElementById("v57GeminiKeyInput");
      if (!inp) return;
      const val = (inp.value || "").trim();
      try {
        if (val) localStorage.setItem("havana_gemini_api_key_v57", val);
        else localStorage.removeItem("havana_gemini_api_key_v57");
      } catch (_) {}
      v57LastTryOnError = "";
      v60KeyDiagState = { busy: false, ok: null, msg: "" };
      v54QuickShopState.viewMode = "TRYON";
      v57TriggerAutoTryOn(true);
    };

    window.v57CopyTryOnPrompt = function(btnEl) {
      const p = (PRODUCTS || []).find((x) => x.sku === v54QuickShopState.sku);
      if (!p) return;
      const txt = v57BuildStrictTryOnPrompt(p, v54QuickShopState.color);
      try {
        const ta = document.createElement("textarea");
        ta.value = txt;
        ta.style.position = "fixed"; ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
        if (navigator.clipboard) navigator.clipboard.writeText(txt).catch(() => {});
        if (btnEl) {
          const old = btnEl.textContent;
          btnEl.textContent = "✓ Đã chép Prompt 1:1";
          setTimeout(() => { btnEl.textContent = old; }, 1600);
        }
      } catch (_) {}
    };

    window.v57TriggerAutoTryOn = async function(forceRegen = false) {
      const p = (PRODUCTS || []).find((x) => x.sku === v54QuickShopState.sku);
      if (!p) return;
      const colorName = v54QuickShopState.color || "Mặc định";
      const cacheKey = v57GetCacheKey(p.sku, colorName);

      if (!forceRegen) {
        const preRepo = v57FindPreRenderedRepoTryOn(p, colorName);
        if (preRepo) {
          v57MemTryOnCache.set(cacheKey, preRepo);
          if (v54QuickShopState.open) v54RenderQuickShopModal();
          return;
        }
        const cached = await v57GetCachedTryOn(cacheKey);
        if (cached) {
          if (v54QuickShopState.open) v54RenderQuickShopModal();
          return;
        }
      } else {
        v57MemTryOnCache.delete(cacheKey);
      }

      if (v57InFlightJobs.has(cacheKey)) return;

      v57LastTryOnError = "";
      const jobPromise = (async () => {
        try {
          if (v54QuickShopState.open) v54RenderQuickShopModal();
          const shoeUrl = v48GetPrimaryImg(p);
          const shoeB64 = await v57ImageUrlToBase64(shoeUrl);
          const strictPrompt = v57BuildStrictTryOnPrompt(p, colorName);
          let savedKey = "";
          try { savedKey = (localStorage.getItem("havana_gemini_api_key_v57") || "").trim(); } catch (_) {}

          let generatedUri = "";

          // 1. Try Cloudflare Pages `/api/tryon` serverless endpoint first (uses GEMINI_API_KEY env var or header key)
          try {
            const hdrs = { "Content-Type": "application/json" };
            if (savedKey) hdrs["X-Gemini-Api-Key"] = savedKey;
            const apiRes = await fetch("./api/tryon", {
              method: "POST",
              headers: hdrs,
              body: JSON.stringify({
                sku: p.sku,
                productName: p.name || p.sku,
                colorHint: colorName === "Mặc định" ? "" : colorName,
                prompt: strictPrompt,
                refImageBase64: V57_TRYON_REF_URI,
                shoeImageBase64: shoeB64
              })
            });
            if (apiRes.ok) {
              const j = await apiRes.json();
              if (j && j.ok && j.imageDataUri) {
                generatedUri = j.imageDataUri;
              } else if (j && j.code === "MISSING_API_KEY" && !savedKey) {
                v57LastTryOnError = "MISSING_API_KEY";
              } else if (j && j.error && !savedKey) {
                v57LastTryOnError = j.error;
              }
            }
          } catch (_) {}

          // 2. Direct client key fallback if configured in browser
          if (!generatedUri && savedKey) {
            generatedUri = await v57DirectClientGeminiTryOn(savedKey, strictPrompt, V57_TRYON_REF_URI, shoeB64);
            v57LastTryOnError = "";
          } else if (!generatedUri && !v57LastTryOnError) {
            v57LastTryOnError = "MISSING_API_KEY";
          }

          if (generatedUri) {
            await v57SaveCachedTryOn(cacheKey, generatedUri);
          }
        } catch (err) {
          v57LastTryOnError = String((err && err.message) || "Không thể kết nối AI Try-On.");
        } finally {
          v57InFlightJobs.delete(cacheKey);
          if (v54QuickShopState.open) v54RenderQuickShopModal();
        }
      })();

      v57InFlightJobs.set(cacheKey, jobPromise);
      if (v54QuickShopState.open) v54RenderQuickShopModal();
    };

    // ====== ROTATION & QUICK-SHOP CONTROLLERS ======
    const v57SyncProductSelectionState = (p, preferredColor) => {
      const colors = v57ParseProductColors(p);
      const curDefSz = selectedVariantBySku[p.sku] || (p.variants[0] ? p.variants[0].size : "Freesize");
      let chosenColorObj = colors.find((c) => c.name === preferredColor)
        || colors.find((c) => c.variants.some((v) => v.size === curDefSz))
        || colors[0];
      const chosenVar = chosenColorObj.variants.find((v) => v.size === curDefSz) || chosenColorObj.variants[0] || p.variants[0];
      const finalSz = chosenVar ? chosenVar.size : "Freesize";
      selectedVariantBySku[p.sku] = finalSz;
      return { color: chosenColorObj ? chosenColorObj.name : "Mặc định", size: finalSz };
    };

    window.v54OpenQuickShop = function(sku, ev) {
      if (ev && ev.target && ev.target.closest && ev.target.closest(".v54-pkfu-heart")) return;
      const p = (PRODUCTS || []).find((x) => x.sku === sku);
      if (!p) return;
      const cardEl = ev && ev.currentTarget ? ev.currentTarget : document.querySelector(`.v54-pkfu-card[data-sku="${sku}"]`);
      if (cardEl) {
        const im = cardEl.querySelector("img");
        if (im) v48LastClickedThumb = { img: im.currentSrc || im.src || "", rect: im.getBoundingClientRect() };
      }
      const sel = v57SyncProductSelectionState(p, "");
      v54QuickShopState = {
        open: true,
        sku: p.sku,
        color: sel.color,
        size: sel.size,
        qty: 1,
        viewMode: "TRYON",
        origMediaIdx: 0
      };
      document.body.classList.add("modal-open");
      v54RenderQuickShopModal(true);
      v48SyncModalOverlayState();
      // IMMEDIATELY auto-run AI Virtual Try-On onto the locked reference photo!
      v57TriggerAutoTryOn(false);
    };

    // Switch Shoe SKU directly from Bottom Folder Dock (Exact video instant rotation!)
    window.v57RotateToFolderSku = function(sku) {
      const p = (PRODUCTS || []).find((x) => x.sku === sku);
      if (!p) return;
      const sel = v57SyncProductSelectionState(p, "");
      v54QuickShopState.sku = p.sku;
      v54QuickShopState.color = sel.color;
      v54QuickShopState.size = sel.size;
      v54QuickShopState.qty = 1;
      v54QuickShopState.origMediaIdx = 0;
      if (v54QuickShopState.viewMode === "SIZE") v54QuickShopState.viewMode = "TRYON";
      v54RenderQuickShopModal();
      setTimeout(() => {
        document.querySelector(`.v57-folder-card.active`)?.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
      }, 20);
      v57TriggerAutoTryOn(false);
    };

    // Switch Color Swatch Circle on Lower-Right Rail (Exact video color rotation!)
    window.v57SelectColorDot = function(colorName) {
      const p = (PRODUCTS || []).find((x) => x.sku === v54QuickShopState.sku);
      if (!p) return;
      const sel = v57SyncProductSelectionState(p, colorName);
      v54QuickShopState.color = sel.color;
      v54QuickShopState.size = sel.size;
      v54QuickShopState.qty = 1;
      v54RenderQuickShopModal();
      v57TriggerAutoTryOn(false);
    };

    window.v57SetViewMode = function(mode) {
      v54QuickShopState.viewMode = mode;
      v54RenderQuickShopModal();
      if (mode === "TRYON") v57TriggerAutoTryOn(false);
    };

    window.v54CloseQuickShop = function() {
      v54QuickShopState.open = false;
      document.body.classList.remove("modal-open");
      document.getElementById("v54QuickShopModal")?.classList.remove("open");
      v48SyncModalOverlayState();
    };

    window.v54SelectQsSize = function(sz) {
      const p = (PRODUCTS || []).find((x) => x.sku === v54QuickShopState.sku);
      if (!p) return;
      v54QuickShopState.size = sz;
      selectedVariantBySku[p.sku] = sz;
      const colors = v57ParseProductColors(p);
      const matchedCol = colors.find((c) => c.variants.some((v) => v.size === sz));
      const prevColor = v54QuickShopState.color;
      if (matchedCol) v54QuickShopState.color = matchedCol.name;
      const mx = Math.max(1, getMaxStockForSkuSize(p.sku, sz));
      if (v54QuickShopState.qty > mx) v54QuickShopState.qty = mx;
      v54RenderQuickShopModal();
      if (v54QuickShopState.color !== prevColor && v54QuickShopState.viewMode === "TRYON") {
        v57TriggerAutoTryOn(false);
      }
    };

    window.v54StepQsQty = function(delta) {
      const p = (PRODUCTS || []).find((x) => x.sku === v54QuickShopState.sku);
      if (!p) return;
      const mx = Math.max(1, getMaxStockForSkuSize(p.sku, v54QuickShopState.size));
      const inCart = (cart || []).find((c) => c.sku === p.sku && c.size === v54QuickShopState.size);
      const availToAdd = Math.max(1, mx - (inCart ? Number(inCart.qty || 0) : 0));
      v54QuickShopState.qty = Math.min(availToAdd, Math.max(1, (v54QuickShopState.qty || 1) + delta));
      v54RenderQuickShopModal();
    };

    window.v54SetQsMedia = function(idx) {
      const p = (PRODUCTS || []).find((x) => x.sku === v54QuickShopState.sku);
      if (!p) return;
      const media = v54GetAllMediaForProduct(p);
      v54QuickShopState.viewMode = "ORIG";
      v54QuickShopState.origMediaIdx = ((idx % media.length) + media.length) % media.length;
      v54RenderQuickShopModal();
    };

    window.v54ConfirmAddToCart = function() {
      const p = (PRODUCTS || []).find((x) => x.sku === v54QuickShopState.sku);
      if (!p || !Array.isArray(p.variants) || !p.variants.length) return;
      const sz = v54QuickShopState.size || p.variants[0].size;
      const mx = getMaxStockForSkuSize(p.sku, sz);
      if (mx < 1) return;

      const vpPair = v44GetVarPricePair(p, sz);
      const fPrice = vpPair ? vpPair[1] : getProductSalePrice(p);
      const oPrice = vpPair ? Math.max(vpPair[0], vpPair[1]) : Math.max(Number(p.origPrice || 0), fPrice);
      const dPct = (oPrice > fPrice && fPrice > 0) ? Math.max(1, Math.round((1 - fPrice / oPrice) * 100)) : 0;

      const addQ = Math.max(1, Number(v54QuickShopState.qty) || 1);
      const existing = (cart || []).find((c) => c.sku === p.sku && c.size === sz);
      if (existing) {
        existing.qty = Math.min(mx, Number(existing.qty || 0) + addQ);
        existing.origPrice = oPrice;
        existing.finalPrice = fPrice;
        existing.discountPct = dPct;
      } else {
        cart.push({
          sku: p.sku,
          name: p.name,
          size: sz,
          qty: Math.min(mx, addQ),
          origPrice: oPrice,
          finalPrice: fPrice,
          discountPct: dPct,
          image: v48GetPrimaryImg(p)
        });
      }

      const stageImg = document.querySelector("#v54QuickShopModal .v57-photo-frame img");
      if (stageImg) {
        v48LastClickedThumb = { img: v48GetPrimaryImg(p), rect: stageImg.getBoundingClientRect() };
      }

      if (typeof persistCart === "function") persistCart();
      v54CloseQuickShop();
      updateCartBar();
      v53RenderPageGrid(false);
    };

    const v54RenderQuickShopModal = (isInitialOpen = false) => {
      let md = document.getElementById("v54QuickShopModal");
      if (!md) {
        md = document.createElement("div");
        md.id = "v54QuickShopModal";
        md.className = "v54-qs-backdrop";
        md.addEventListener("click", (e) => { if (e.target === md) window.v54CloseQuickShop(); });
        document.body.appendChild(md);
      }
      if (!v54QuickShopState.open) {
        md.classList.remove("open");
        return;
      }
      const p = (PRODUCTS || []).find((x) => x.sku === v54QuickShopState.sku);
      if (!p) { window.v54CloseQuickShop(); return; }

      const en = currentLang === "EN";
      const code = String(p.sku || "").toUpperCase();
      const isFav = v48FavSkus.has(code);
      const colors = v57ParseProductColors(p);
      const curColor = v54QuickShopState.color || (colors[0] ? colors[0].name : "Mặc định");
      const sz = v54QuickShopState.size || (p.variants[0] && p.variants[0].size) || "Freesize";
      const vpPair = v44GetVarPricePair(p, sz);
      const saleP = vpPair ? vpPair[1] : getProductSalePrice(p);
      const origP = vpPair ? Math.max(vpPair[0], vpPair[1]) : Math.max(Number(p.origPrice || 0), saleP);

      const cacheKey = v57GetCacheKey(code, curColor);
      const cachedTryOnUri = v57MemTryOnCache.get(cacheKey) || v57FindPreRenderedRepoTryOn(p, curColor) || "";
      const isGenerating = v57InFlightJobs.has(cacheKey);
      const strictPrompt = v57BuildStrictTryOnPrompt(p, curColor);
      const primaryProdImg = v48GetPrimaryImg(p);

      let savedClientKey = "";
      try { savedClientKey = (localStorage.getItem("havana_gemini_api_key_v57") || "").trim(); } catch (_) {}

      // Ensure persistent dialog shell exists so `.v57-rot-dialog` NEVER remounts or re-animates on size/color/qty clicks!
      let dlg = md.querySelector("#v59RotDialogBox");
      if (!dlg) {
        md.innerHTML = `
          <div class="v57-rot-dialog" id="v59RotDialogBox" role="dialog" aria-modal="true">
            <button type="button" class="v54-qs-close" onclick="v54CloseQuickShop()" aria-label="Đóng">✕</button>
            <div class="v57-rot-stage-col">
              <div class="v57-rot-top-bar" id="v59StageTopBar"></div>
              <div class="v57-center-canvas">
                <div id="v59CenterSlot" style="width:100%;display:flex;justify-content:center;"></div>
                <div class="v57-color-dots-rail" id="v59ColorDotsRail" title="Đổi màu giày trên chân mẫu"></div>
              </div>
              <div class="v57-folder-dock" id="v59FolderDock" aria-label="Đổi nhanh mẫu giày khác"></div>
            </div>
            <div class="v54-qs-info-col" id="v59InfoCol"></div>
          </div>
        `;
        dlg = md.querySelector("#v59RotDialogBox");
      }

      // Trigger entrance pop animation ONLY ONCE when user clicks a product card to open modal!
      if (isInitialOpen) {
        dlg.scrollTop = 0;
        const ic = dlg.querySelector("#v59InfoCol");
        if (ic) ic.scrollTop = 0;
        dlg.classList.remove("v59-open-once");
        void dlg.offsetWidth;
        dlg.classList.add("v59-open-once");
        setTimeout(() => { dlg.classList.remove("v59-open-once"); }, 250);
      } else {
        dlg.classList.remove("v59-open-once");
      }

      // 1. Update Top Bar inside Left Stage
      const shortTitle = v54FormatCardTitle(p).split("·")[0].trim();
      const topBarEl = dlg.querySelector("#v59StageTopBar");
      if (topBarEl) {
        topBarEl.innerHTML = `
          <div>
            <div class="v57-rot-kicker">STYLISH FOOTWEAR<br>ROTATION</div>
            <div class="v57-rot-big-title">${v54EscHtml(shortTitle)}<br><span style="font-size:14px;color:#526967;">${v54EscHtml(code)}</span></div>
          </div>
          <div class="v57-mode-tabs">
            <button type="button" class="v57-mode-tab ${v54QuickShopState.viewMode === "TRYON" ? "active" : ""}" onclick="v57SetViewMode('TRYON')">✨ AI Try-On</button>
            <button type="button" class="v57-mode-tab ${v54QuickShopState.viewMode === "ORIG" ? "active" : ""}" onclick="v57SetViewMode('ORIG')">${en ? "Product" : "Ảnh gốc"}</button>
            <button type="button" class="v57-mode-tab ${v54QuickShopState.viewMode === "PROMPT" ? "active" : ""}" onclick="v57SetViewMode('PROMPT')">Prompt 1:1</button>
          </div>
        `;
      }

      // 2. Update Center Stage IN-PLACE (keeps `<img>` untouched if URL hasn't changed -> ZERO image flash on iOS/PC!)
      const centerSlot = dlg.querySelector("#v59CenterSlot");
      if (centerSlot) {
        if (v54QuickShopState.viewMode === "PROMPT") {
          const diagBanner = v60KeyDiagState.msg
            ? `<div style="margin-top:7px;padding:7px 9px;border-radius:9px;font-size:10.8px;line-height:1.45;background:${v60KeyDiagState.ok ? "#ECFDF5" : (v60KeyDiagState.busy ? "#F1F5F9" : "#FFF1F2")};border:1px solid ${v60KeyDiagState.ok ? "#A7F3D0" : (v60KeyDiagState.busy ? "#CBD5E1" : "#FECDD3")};color:${v60KeyDiagState.ok ? "#065F46" : (v60KeyDiagState.busy ? "#334155" : "#9F1239")};">
                ${v60KeyDiagState.ok ? "✅ " : (v60KeyDiagState.busy ? "⏳ " : "⚠️ ")}${v54EscHtml(v60KeyDiagState.msg)}
              </div>`
            : "";
          centerSlot.innerHTML = `
            <div class="v57-prompt-box">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                <strong style="font-size:12px;">🔒 Prompt AI Try-On &amp; Kiểm Tra API Key</strong>
                <button type="button" class="v54-bf-chip" onclick="v57CopyTryOnPrompt(this)">Sao chép Prompt</button>
              </div>
              <textarea class="v57-prompt-textarea" style="height:118px;" readonly>${v54EscHtml(strictPrompt)}</textarea>
              <div style="border-top:1px dashed #CBD5E1;padding-top:8px;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:6px;">
                  <span style="font-size:10.5px;font-weight:700;color:#4F6664;">⚙ Khóa Gemini API (Cloudflare hoặc dán trực tiếp):</span>
                  <button type="button" class="v54-bf-chip" style="padding:3px 9px;font-size:9.8px;" onclick="v60RunApiKeyDiagnostic()">🔍 Kiểm tra Key</button>
                </div>
                <div class="v57-key-row">
                  <input type="password" id="v57GeminiKeyInput" class="v57-key-inp" placeholder="Để trống = dùng Key Cloudflare, hoặc dán AIza..." value="${v54EscHtml(savedClientKey)}">
                  <button type="button" class="v54-bf-chip" style="background:#142E2C;color:#FAF9F6;height:34px;" onclick="v57SaveClientGeminiKey()">Lưu &amp; Thử</button>
                </div>
                ${diagBanner}
              </div>
            </div>
          `;
        } else {
          // Photo or Video mode ("TRYON" | "ORIG" | "SIZE") — keep `.v57-photo-frame` persistent!
          let frameEl = centerSlot.querySelector("#v59PersistentPhotoFrame");
          if (!frameEl) {
            centerSlot.innerHTML = `
              <div class="v57-photo-frame" id="v59PersistentPhotoFrame">
                <span class="v57-tryon-badge" id="v59FrameBadge"></span>
                <div id="v59FrameMediaHolder" style="width:100%;height:100%;"></div>
                <div id="v59FrameOverlays"></div>
              </div>
            `;
            frameEl = centerSlot.querySelector("#v59PersistentPhotoFrame");
          }
          const badgeEl = frameEl.querySelector("#v59FrameBadge");
          const mediaHolder = frameEl.querySelector("#v59FrameMediaHolder");
          const overlaysEl = frameEl.querySelector("#v59FrameOverlays");

          let targetType = "image";
          let targetUrl = "";
          let targetThumb = "";
          let badgeTxt = "";
          let overlaysHtml = "";

          if (v54QuickShopState.viewMode === "SIZE" && p.sizeChart) {
            targetUrl = p.sizeChart;
            badgeTxt = en ? "Size Chart" : "Bảng Size";
          } else if (v54QuickShopState.viewMode === "ORIG") {
            const media = v54GetAllMediaForProduct(p);
            const mIdx = Math.min(media.length - 1, Math.max(0, v54QuickShopState.origMediaIdx || 0));
            const curM = media[mIdx];
            targetType = curM.type;
            targetUrl = curM.url;
            targetThumb = curM.thumb || "";
            badgeTxt = en ? "Original Photo" : "Ảnh Gốc Sản Phẩm";
            if (media.length > 1) {
              overlaysHtml = `<button type="button" class="v57-regen-btn" onclick="v54SetQsMedia(${mIdx + 1})">Ảnh tiếp (${mIdx + 1}/${media.length}) →</button>`;
            }
          } else {
            targetUrl = cachedTryOnUri || V57_TRYON_REF_URI;
            badgeTxt = cachedTryOnUri
              ? (en ? `AI Try-On · ${curColor}` : `Đã Ướm Thử · ${curColor}`)
              : (isGenerating ? (en ? "AI Fitting..." : "Đang ướm giày...") : (en ? "Reference Scene" : "Ảnh Mẫu Tham Chiếu"));

            const pipHtml = `
              <div class="v57-shoe-ref-pip" onclick="v57SetViewMode('ORIG')" title="Bấm để xem ảnh giày gốc 1:1">
                <img src="${v54EscHtml(primaryProdImg)}" referrerpolicy="no-referrer" alt="${v54EscHtml(code)}">
              </div>
            `;
            const actionOrScanHtml = isGenerating
              ? `<div class="v57-ai-scan-overlay">
                  <div class="v57-ai-scan-beam"></div>
                  <div class="v57-ai-scan-pill">
                    <span class="v57-spinner"></span>
                    <span>${en ? `Trying on ${code}...` : `Đang ướm ${code} (${curColor}) giữ nguyên 1:1...`}</span>
                  </div>
                </div>`
              : (cachedTryOnUri
                ? `<button type="button" class="v57-regen-btn" onclick="v57TriggerAutoTryOn(true)" title="Tạo lại ảnh Try-On">↻ Thử lại</button>`
                : (v57LastTryOnError === "MISSING_API_KEY"
                  ? `<button type="button" class="v57-regen-btn" onclick="v57SetViewMode('PROMPT')">⚙ Gắn API Key để tự ướm AI</button>`
                  : `<button type="button" class="v57-regen-btn" onclick="v57TriggerAutoTryOn(true)">✨ Ướm thử AI ngay</button>`));
            overlaysHtml = pipHtml + actionOrScanHtml;
          }

          if (badgeEl) badgeEl.textContent = badgeTxt;

          // Only touch `mediaHolder` when media type or URL actually changes!
          if (mediaHolder) {
            if (targetType === "video") {
              const curVid = mediaHolder.querySelector("video");
              if (!curVid || curVid.getAttribute("data-src") !== targetUrl) {
                mediaHolder.innerHTML = `<video data-src="${v54EscHtml(targetUrl)}" src="${v54EscHtml(targetUrl)}" poster="${v54EscHtml(targetThumb)}" autoplay muted loop playsinline controls></video>`;
              }
            } else {
              const curImg = mediaHolder.querySelector("img#v59MainStageImg");
              if (!curImg) {
                mediaHolder.innerHTML = `<img id="v59MainStageImg" data-src="${v54EscHtml(targetUrl)}" src="${v54EscHtml(targetUrl)}" referrerpolicy="no-referrer" alt="${v54EscHtml(p.name || code)}">`;
              } else if (curImg.getAttribute("data-src") !== targetUrl) {
                curImg.setAttribute("data-src", targetUrl);
                curImg.src = targetUrl;
                curImg.alt = p.name || code;
              }
            }
          }

          if (overlaysEl) overlaysEl.innerHTML = overlaysHtml;
        }
      }

      // 3. Update Color Dots Rail
      const dotsRail = dlg.querySelector("#v59ColorDotsRail");
      if (dotsRail) {
        dotsRail.innerHTML = colors.map((c) => {
          const escC = String(c.name).replace(/\\/g, "\\\\").replace(/'/g, "\\'");
          const isAct = c.name === curColor;
          return `<button type="button" class="v57-color-dot ${isAct ? "active" : ""}" style="background:${c.hex};" onclick="v57SelectColorDot('${escC}')" title="${v54EscHtml(c.name)}"></button>`;
        }).join("");
      }

      // 4. Update Bottom Folder Dock (preserving horizontal scroll position!)
      const folderDock = dlg.querySelector("#v59FolderDock");
      if (folderDock) {
        const prevLeft = folderDock.scrollLeft;
        const sourceList = (Array.isArray(filteredProductsCache) && filteredProductsCache.length)
          ? filteredProductsCache
          : (PRODUCTS || []).filter((x) => v44IsPkItem(x) && getProductTotal(x) >= MIN_STOCK_V44);
        const curIdx = Math.max(0, sourceList.findIndex((x) => x.sku === p.sku));
        const sliceStart = Math.max(0, Math.min(curIdx - 2, sourceList.length - 8));
        const dockItems = sourceList.slice(sliceStart, sliceStart + 10);

        folderDock.innerHTML = dockItems.map((item) => {
          const iCode = String(item.sku || "").toUpperCase();
          const isAct = item.sku === p.sku;
          return `
            <div class="v57-folder-card ${isAct ? "active" : ""}" onclick="v57RotateToFolderSku('${v54EscHtml(item.sku)}')" title="${v54EscHtml(item.name || iCode)}">
              <img src="${v54EscHtml(v48GetPrimaryImg(item))}" referrerpolicy="no-referrer" alt="${v54EscHtml(iCode)}">
              <span class="v57-folder-sku">${v54EscHtml(iCode)}</span>
            </div>
          `;
        }).join("");
        folderDock.scrollLeft = prevLeft;
      }

      // 5. Update Right Purchase Info Column (preserving scroll positions!)
      const infoCol = dlg.querySelector("#v59InfoCol");
      if (infoCol) {
        const prevDlgTop = dlg.scrollTop;
        const prevInfoTop = infoCol.scrollTop;
        const sizesHtml = (p.variants || []).map((v) => {
          const escSz = String(v.size).replace(/\\/g, "\\\\").replace(/'/g, "\\'");
          return `<button type="button" class="v54-qs-sz-btn ${v.size === sz ? "active" : ""}" onclick="v54SelectQsSize('${escSz}')">${v54EscHtml(v.size)}</button>`;
        }).join("");

        infoCol.innerHTML = `
          <div class="v54-qs-sku-row">
            <span class="v54-qs-sku-tag">${v54EscHtml(code)}</span>
            <span class="v54-qs-promo-tag">${en ? "Buy 2 Get 1 Free" : "Mua 2 Tặng 1"}</span>
            ${curColor !== "Mặc định" ? `<span class="v54-qs-sku-tag" style="background:#F2F5F4;">Màu: ${v54EscHtml(curColor)}</span>` : ""}
          </div>

          <h2 class="v54-qs-name">${v54EscHtml(p.name || code)}</h2>

          <div class="v54-qs-price-box">
            <span class="v54-qs-price-sale">${v44FmtVnd(saleP)}</span>
            ${origP > saleP ? `<span class="v54-qs-price-orig">${v44FmtVnd(origP)}</span>` : ""}
          </div>

          ${v57LastTryOnError && v57LastTryOnError !== "MISSING_API_KEY" && v54QuickShopState.viewMode === "TRYON" ? `
            <div style="font-size:11.2px;line-height:1.48;color:#9F1239;background:#FFF1F2;border:1px solid #FECDD3;padding:8px 11px;border-radius:12px;display:flex;flex-direction:column;gap:6px;">
              <div>⚠️ ${v54EscHtml(v57LastTryOnError)}</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button type="button" class="v54-bf-chip" style="background:#FFFFFF;border-color:#FDA4AF;color:#9F1239;font-size:9.8px;padding:3.5px 9px;" onclick="v57SetViewMode('PROMPT');v60RunApiKeyDiagnostic();">🔍 Kiểm tra chi tiết API Key</button>
                <button type="button" class="v54-bf-chip" style="background:#FFFFFF;border-color:#CBD5E1;color:#142E2C;font-size:9.8px;padding:3.5px 9px;" onclick="v57TriggerAutoTryOn(true)">↻ Thử lại</button>
              </div>
            </div>
          ` : ""}

          <div>
            <div class="v54-qs-sec-lbl">
              <span>${en ? "Color / Size" : "Phân loại Màu / Size"}</span>
              ${p.sizeChart ? `<button type="button" style="border:none;background:none;color:#142E2C;font-weight:700;font-size:11px;cursor:pointer;text-decoration:underline;" onclick="v57SetViewMode('${v54QuickShopState.viewMode === "SIZE" ? "TRYON" : "SIZE"}')">${v54QuickShopState.viewMode === "SIZE" ? "← Quay lại Try-On" : "Bảng size"}</button>` : ""}
            </div>
            <div class="v54-qs-sizes">${sizesHtml}</div>
          </div>

          <div class="v54-qs-qty-row">
            <span style="font-size:11px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#4F6664;">${en ? "Quantity" : "Số lượng"}</span>
            <div class="v54-qs-stepper">
              <button type="button" onclick="v54StepQsQty(-1)">−</button>
              <span>${v54QuickShopState.qty}</span>
              <button type="button" onclick="v54StepQsQty(1)">+</button>
            </div>
          </div>

          <div class="v54-qs-actions">
            <button type="button" class="v54-qs-add-btn" onclick="v54ConfirmAddToCart()">
              ${en ? `Add to Bag · ${v44FmtVnd(saleP * v54QuickShopState.qty)}` : `Thêm vào Giỏ (${v54EscHtml(sz)}) · ${v44FmtVnd(saleP * v54QuickShopState.qty)}`}
            </button>
            <div class="v54-qs-sub-btns">
              <button type="button" class="v54-qs-sec-btn" onclick="v57SetViewMode('${v54QuickShopState.viewMode === "ORIG" ? "TRYON" : "ORIG"}')">
                ${v54QuickShopState.viewMode === "ORIG" ? "✨ Xem AI Try-On" : "📷 Xem Ảnh Giày Gốc"}
              </button>
              <button type="button" class="v54-qs-sec-btn" onclick="v48ToggleFav('${code}', event)">
                ${isFav ? "♥ Đã Yêu Thích" : "♡ Lưu Yêu Thích"}
              </button>
            </div>
          </div>
        `;
        if (!isInitialOpen) {
          dlg.scrollTop = prevDlgTop;
          infoCol.scrollTop = prevInfoTop;
        }
      }

      md.classList.add("open");
    };

    const v51StripStockFromCardHtml = (rawHtml) => {
      const box = document.createElement("div");
      box.innerHTML = rawHtml;
      Array.from(box.querySelectorAll("div, section, ul")).forEach((el) => {
        if (!el.parentNode) return;
        const txt = (el.textContent || "").trim();
        const isStockHeader = /^(Tồn\s*\d*\s*kho|Stock\s*\(|Chi\s*tiết\s*tồn)/i.test(txt);
        const hasWhList = /Phan\s*Châu\s*Trinh|Hồ\s*Phi\s*Tích|HAVANA\s*ONLINE|Âu\s*Cơ|Lê\s*Duẩn/i.test(txt) && /Còn\s*tồn|Hết/i.test(txt);
        if ((isStockHeader || hasWhList) && !el.querySelector("img") && !el.querySelector("button")) {
          el.remove();
        }
      });
      return box.innerHTML;
    };

    const v51HideToolbarStockToggle = () => {
      const stTxt = document.getElementById("onlyInStockText");
      if (stTxt) {
        const toggleWrap = stTxt.closest("label, button, .stock-toggle, .filter-toggle") || stTxt.parentElement;
        if (toggleWrap && toggleWrap.id !== "toolbar" && !toggleWrap.classList.contains("toolbar")) {
          toggleWrap.style.setProperty("display", "none", "important");
        }
      }
      if (typeof onlyInStock !== "undefined") onlyInStock = true;
    };

    const _preV48BuildCard = buildCardInnerHtml;
    buildCardInnerHtml = function(p, idxInList) {
      return v51StripStockFromCardHtml(_preV48BuildCard(p, idxInList));
    };

    const v53BuildStandardPagerHtml = (curPage, totalPages) => {
      if (totalPages <= 1) return "";
      const pages = [];
      for (let i = 1; i <= totalPages; i++) {
        if (i === 1 || i === totalPages || (i >= curPage - 1 && i <= curPage + 1)) {
          pages.push(i);
        } else if (pages[pages.length - 1] !== "...") {
          pages.push("...");
        }
      }
      const numsHtml = pages.map((x) => x === "..."
        ? `<span class="v53-pg-dots">…</span>`
        : `<button type="button" class="v53-pg-num ${x === curPage ? "active" : ""}" onclick="v51GoToPage(${x})">${x}</button>`
      ).join("");

      return `
        <button type="button" class="v53-pg-btn" ${curPage <= 1 ? "disabled" : ""} onclick="v51GoToPage(${curPage - 1})">
          ← Trước
        </button>
        ${numsHtml}
        <button type="button" class="v53-pg-btn" ${curPage >= totalPages ? "disabled" : ""} onclick="v51GoToPage(${curPage + 1})">
          Sau →
        </button>
      `;
    };

    const v54BuildPkfuCardNode = (p) => {
      const code = String(p.sku || "").trim().toUpperCase();
      const isFav = v48FavSkus.has(code);
      const imgUrl = v48GetPrimaryImg(p);
      const saleP = getProductSalePrice(p);
      const origP = Math.max(Number(p.origPrice || 0), saleP);
      const inCartQty = (cart || []).filter((c) => c.sku === p.sku).reduce((s, c) => s + Math.max(0, Number(c.qty) || 0), 0);
      const en = currentLang === "EN";

      const article = document.createElement("article");
      article.className = "v54-pkfu-card";
      article.setAttribute("data-sku", code);
      article.onclick = (ev) => window.v54OpenQuickShop(p.sku, ev);

      article.innerHTML = `
        <div class="v54-pkfu-media">
          ${inCartQty > 0 ? `<span class="v54-in-cart-pill">${en ? `In Bag · ${inCartQty}` : `Đã chọn · ${inCartQty}`}</span>` : ""}
          <img src="${v54EscHtml(imgUrl)}" loading="lazy" decoding="async" referrerpolicy="no-referrer" alt="${v54EscHtml(p.name || code)}">
          <span class="v54-hover-cta">✨ ${en ? "Try-On & Size" : "Ướm Thử & Chọn Size"}</span>
        </div>
        <div class="v54-pkfu-foot">
          <div class="v54-pkfu-title" title="${v54EscHtml(p.name || code)}">${v54EscHtml(v54FormatCardTitle(p))}</div>
          <div class="v54-pkfu-price-row">
            <span class="v54-pkfu-price">${v44FmtVnd(saleP)}</span>
            ${origP > saleP ? `<span class="v54-pkfu-orig">${v44FmtVnd(origP)}</span>` : ""}
          </div>
          <button type="button" class="v54-pkfu-heart ${isFav ? "is-fav" : ""}" data-sku="${v54EscHtml(code)}" onclick="v48ToggleFav('${v54EscHtml(code)}', event)" aria-label="Yêu thích">
            ${v54HeartSvg(isFav)}
          </button>
        </div>
      `;
      return article;
    };

    const v53RenderPageGrid = (scrollToTop = false) => {
      const grid = document.getElementById("productGrid");
      const sentinel = document.getElementById("scrollSentinel");
      if (sentinel) { sentinel.style.display = "none"; sentinel.textContent = ""; }
      if (!grid) return;

      const totalItems = Array.isArray(filteredProductsCache) ? filteredProductsCache.length : 0;
      const totalPages = Math.max(1, Math.ceil(totalItems / V53_ITEMS_PER_PAGE));
      if (v51CurrentPage > totalPages) v51CurrentPage = totalPages;
      if (v51CurrentPage < 1) v51CurrentPage = 1;

      const badgeCnt = document.getElementById("countResultBadge");
      if (badgeCnt) {
        badgeCnt.textContent = totalPages > 1
          ? `${totalItems} mẫu • Trang ${v51CurrentPage}/${totalPages}`
          : `${totalItems} mẫu`;
      }

      let topPager = document.getElementById("v51BookPagerTop");
      let botPager = document.getElementById("v51BookPagerBottom");
      if (!topPager) {
        topPager = document.createElement("div");
        topPager.id = "v51BookPagerTop";
        grid.parentNode.insertBefore(topPager, grid);
      }
      if (!botPager) {
        botPager = document.createElement("div");
        botPager.id = "v51BookPagerBottom";
        grid.parentNode.insertBefore(botPager, grid.nextSibling);
      }
      topPager.className = "v53-std-pager top-pager";
      botPager.className = "v53-std-pager bottom-pager";

      if (!totalItems) {
        topPager.style.display = "none";
        botPager.style.display = "none";
        return;
      }

      const startIdx = (v51CurrentPage - 1) * V53_ITEMS_PER_PAGE;
      const fullCacheBackup = filteredProductsCache;
      const pageSlice = fullCacheBackup.slice(startIdx, startIdx + V53_ITEMS_PER_PAGE);

      grid.innerHTML = "";
      if (document.body.classList.contains("is-admin")) {
        try {
          filteredProductsCache = pageSlice;
          renderedCount = 0;
          if (typeof appendNextBatch === "function") appendNextBatch();
        } finally {
          filteredProductsCache = fullCacheBackup;
          renderedCount = fullCacheBackup.length;
        }
      } else {
        const frag = document.createDocumentFragment();
        pageSlice.forEach((p) => frag.appendChild(v54BuildPkfuCardNode(p)));
        grid.appendChild(frag);
        renderedCount = fullCacheBackup.length;
      }

      const pagerInner = v53BuildStandardPagerHtml(v51CurrentPage, totalPages);
      topPager.style.display = "none";
      botPager.style.display = totalPages > 1 ? "flex" : "none";
      botPager.innerHTML = pagerInner;

      if (scrollToTop) {
        const anchor = document.getElementById("v54EditorialIntro") || grid;
        const y = anchor.getBoundingClientRect().top + window.scrollY - 76;
        window.scrollTo({ top: Math.max(0, y), behavior: "smooth" });
      }
    };

    window.v51GoToPage = function(targetPage) {
      const totalItems = Array.isArray(filteredProductsCache) ? filteredProductsCache.length : 0;
      const totalPages = Math.max(1, Math.ceil(totalItems / V53_ITEMS_PER_PAGE));
      const nextP = Math.min(totalPages, Math.max(1, Number(targetPage) || 1));
      if (nextP === v51CurrentPage) return;
      v51CurrentPage = nextP;
      v53RenderPageGrid(true);
    };

    ensureScrollObserver = function() {};

    renderCatalog = function() {
      if (typeof purgeExcludedSkusEverywhere === "function") purgeExcludedSkusEverywhere();
      v44Enforce();
      v51HideToolbarStockToggle();
      syncMobileGridClass();
      renderDynamicCategoryBar();
      renderDynamicPriceTierBar();
      stripSapoImagesFromProducts(PRODUCTS);
      updateAdminMediaStats();
      v48RenderZineHeaderAndNav();
      v54RenderPkfuChrome();

      const q = (document.getElementById("searchInput")?.value || "").trim().toLowerCase();
      const grid = document.getElementById("productGrid");
      const sentinel = document.getElementById("scrollSentinel");
      if (sentinel) { sentinel.style.display = "none"; sentinel.textContent = ""; }

      const sig = `${v48ActiveZineTab}|${q}|${document.body.classList.contains("is-admin") ? adminMediaFilter : ""}`;
      if (sig !== v51LastFilterSig) {
        v51CurrentPage = 1;
        v51LastFilterSig = sig;
      }

      filteredProductsCache = PRODUCTS.filter((p) => {
        if (!v44IsPkItem(p)) return false;
        if (getProductTotal(p) < MIN_STOCK_V44) return false;
        if (v48ActiveZineTab === "FAV" && !v48FavSkus.has(String(p.sku || "").toUpperCase())) return false;
        if (document.body.classList.contains("is-admin")) {
          if (adminMediaFilter === "MISSING" && hasCustomProductMedia(p)) return false;
          if (adminMediaFilter === "HAS_MEDIA" && !hasCustomProductMedia(p)) return false;
        }
        if (q && !p.sku.toLowerCase().includes(q) && !p.name.toLowerCase().includes(q)) return false;
        return true;
      });

      if (!filteredProductsCache.length) {
        document.getElementById("v51BookPagerTop")?.style.setProperty("display", "none");
        document.getElementById("v51BookPagerBottom")?.style.setProperty("display", "none");
        if (v48ActiveZineTab === "FAV") {
          grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:48px 22px;background:rgba(250,249,246,0.88);border-radius:24px;color:#142E2C;max-width:460px;margin:0 auto;">
            <div style="font-family:'Cormorant Garamond',serif;font-size:24px;font-weight:600;margin-bottom:8px;">Danh mục yêu thích đang trống</div>
            <div style="font-size:12px;margin-bottom:16px;color:#4F6664;">Chạm biểu tượng <strong>♡</strong> ở góc phải chân thẻ sản phẩm để lưu lại thiết kế bạn ưng ý.</div>
            <button type="button" class="v53-pg-btn" onclick="v48SetZineTab('ALL')">← Xem Bộ Sưu Tập</button>
          </div>`;
        } else {
          grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:48px 22px;background:rgba(250,249,246,0.88);border-radius:24px;color:#142E2C;">Không tìm thấy thiết kế Giày Dép (PK) nào khớp từ khóa tìm kiếm.</div>`;
        }
        v48RenderVisualBasketDock();
        return;
      }

      v53RenderPageGrid(false);
      v48RenderVisualBasketDock();
    };

    // Hook updateCartBar to trigger Fly-Into-Basket Animation & re-render Visual Basket Dock
    const _preV48CartBar = updateCartBar;
    updateCartBar = function() {
      _preV48CartBar();
      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      if (v48LastCartSnapshotQty >= 0 && st.totalQty > v48LastCartSnapshotQty) {
        const lastItem = (cart && cart.length) ? cart[cart.length - 1] : null;
        const pObj = lastItem ? (PRODUCTS || []).find((x) => x.sku === lastItem.sku) : null;
        const flyImg = v48LastClickedThumb.img || (pObj ? v48GetPrimaryImg(pObj) : "");
        window.v48FlyShoeToBasket(flyImg, v48LastClickedThumb.rect);
      }
      v48LastCartSnapshotQty = st.totalQty;
      v48RenderZineHeaderAndNav();
      v54RenderPkfuChrome();
      v48RenderVisualBasketDock();
    };

    // Initialize Snapshot & Render Zine + Mint Basket Immediately
    v48LastCartSnapshotQty = v44CalcCombo(typeof cart !== "undefined" ? cart : []).totalQty;
    v48RenderZineHeaderAndNav();
    renderCatalog();
    v48RenderVisualBasketDock();

    setInterval(() => { if (document.visibilityState === "visible") refreshLiveSapoStock(true); }, 45000);
    window.addEventListener("focus", () => refreshLiveSapoStock(true), { passive: true });
    refreshLiveSapoStock(true);
    })();"""

def vn_now_str():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7))).strftime("%H:%M %d/%m")

def norm_nfc(s):
    return unicodedata.normalize("NFC", str(s or "")).strip()

def strip_accents(s):
    s = str(s or "").replace("đ", "d").replace("Đ", "D")
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode("ascii").upper().strip()

def clean_base_code(val):
    raw = re.sub(r"\s+", "", str(val or "").strip().upper()).rstrip("-")
    m = SKU_REGEX.match(raw)
    return m.group(1).upper() if m else ""

def extract_pk_code_from_sapo(prod, vraw):
    raw_name = norm_nfc(prod.get("name") or "")
    norm_up = re.sub(r"(?i)\bPK[\s_\-]*(\d{1,5})\b", r"PK\1", raw_name.upper())
    name_hits = PK_CODE_RX.findall(norm_up)
    if name_hits:
        return name_hits[-1].upper()
    for v in (vraw or []):
        raw_sku = re.sub(r"(?i)^PK[\s_\-]*(\d{1,5})", r"PK\1", str(v.get("sku") or "").strip().upper())
        bc = clean_base_code(raw_sku.split("-")[0])
        if bc.startswith("PK") and re.match(r"^PK\d{1,5}$", bc):
            return bc
    return ""

def parse_money_col(val):
    if val is None or isinstance(val, bool): return 0
    if isinstance(val, (int, float)):
        v = float(val)
        return 0 if v <= 0 else (int(round(v * 1000)) if v < 1000 else int(round(v)))
    s = str(val).strip().lower()
    if not s or "quà" in s or "#n/a" in s or "#ref" in s or "#value" in s:
        return -1 if "quà" in s else 0
    s = re.sub(r"(vnđ|vnd|đ|\s)", "", s)
    is_k = s.endswith("k")
    if is_k: s = s[:-1]
    s = re.sub(r"\.0+$", "", s)
    s = re.sub(r"[.,](?=\d{3}(\D|$))", "", s).replace(",", ".")
    try: v = float(s)
    except ValueError:
        d = re.sub(r"[^0-9]", "", s)
        v = float(d) if d else 0.0
    return 0 if v <= 0 else (int(round(v * 1000)) if (is_k or v < 1000) else int(round(v)))

def extract_sapo_variant_price(v):
    for k in ("variant_retail_price", "price"):
        pv = parse_money_col(v.get(k))
        if pv > 0: return pv
    v_prices = v.get("variant_prices") or []
    best_any = 0
    for vp in v_prices:
        if not isinstance(vp, dict): continue
        val = parse_money_col(vp.get("value"))
        if val <= 0: continue
        nm = strip_accents(vp.get("name") or "")
        if "BAN LE" in nm or "LE" in nm:
            return val
        if best_any <= 0:
            best_any = val
    return best_any

def eval_simple_excel_formula(fml, row_vals):
    if not isinstance(fml, str) or not fml.startswith("="): return 0
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100.0)", fml[1:].strip().upper())
    def repl_cell(m):
        c_idx = 0
        for ch in m.group(1): c_idx = c_idx * 26 + (ord(ch) - ord("A") + 1)
        c_idx -= 1
        if 0 <= c_idx < len(row_vals):
            rv = row_vals[c_idx]
            if isinstance(rv, (int, float)) and not isinstance(rv, bool): return str(float(rv))
            sv = str(rv or "").strip()
            if sv.endswith("%"):
                try: return str(float(sv[:-1].replace(",", ".").strip()) / 100.0)
                except Exception: return "0"
            v = parse_money_col(rv)
            if v > 0: return str(float(v))
        return "0"
    expr = re.sub(r"\b([A-Z]{1,2})\d+\b", repl_cell, expr).replace("ROUND(", "_r(")
    if re.search(r"[^0-9.+\-*/(),_r\s]", expr): return 0
    try: return parse_money_col(eval(expr, {"__builtins__": {}}, {"_r": lambda x, n=0: round(x, int(n))}))
    except Exception: return 0

def parse_pct(val):
    if val is None: return 0.0
    try:
        v = float(str(val).strip().replace("%", "").replace(",", ".")) if not isinstance(val, (int, float)) else float(val)
        return v * 100.0 if 0 < v <= 1.0 else v
    except ValueError: return 0.0

def classify_pk_item(code, pname, sub_type="", variants=None):
    up = str(code or "").upper()
    known = PK_KNOWN_SUBTYPES.get(up, "")
    hint = f"{known} {norm_nfc(sub_type)} {norm_nfc(pname)}".lower()
    has_shoe_word = bool(re.search(r"(giày|giay|dép|dep|guốc|guoc|sandal|xăng\s*đan|sục|suc|boot|bốt|cao\s*gót|búp\s*bê|bup\s*be|sneaker|loafer|mary\s*jane|oxford|mule|slip[\s\-]*on|slingback|tông|lê\s*nơ|quai\s*ngang|quai\s*hậu|đế\s*bệt|mũi\s*vuông|mũi\s*nhọn)", hint))
    has_bag_hat_word = bool(re.search(r"(túi|\bví\b|balo|ba lô|clutch|tote|đeo chéo|kẹp nách|cầm tay|cardholder|\bmũ\b|\bnón\b|kẹp tóc|băng đô|khăn|thắt lưng|\btất\b|\bvớ\b|kính|vòng|nhẫn|bông tai|dây chuyền|cài áo)", hint))
    sz_join = " ".join(str((v or {}).get("size") or "") for v in (variants or []))
    has_shoe_size = bool(re.search(r"(^|\D)(35|36|37|38|39|40)(\D|$)", sz_join))
    if has_shoe_word or (not has_bag_hat_word and has_shoe_size):
        return "PK_GIAY_DEP", "Giày dép"
    if has_bag_hat_word:
        return "OTHER_PK", "Túi / Phụ kiện khác"
    return "OTHER_PK", "Phụ kiện khác"

def calc_3_stores_qty(stocks_dict):
    if not isinstance(stocks_dict, dict) or not stocks_dict:
        return 0
    return sum(max(0, int(stocks_dict.get(k) or 0)) for k in VALID_5_WAREHOUSES)

def filter_variants_min_stock(variants_list, min_stock=MIN_VARIANT_STOCK):
    order, stocks_map = [], {}
    for v in (variants_list or []):
        if not isinstance(v, dict): continue
        sz = norm_nfc(v.get("size") or "Freesize") or "Freesize"
        if sz not in stocks_map: order.append(sz); stocks_map[sz] = {}
        for wid, qty in (v.get("stocks") or {}).items():
            try: stocks_map[sz][wid] = stocks_map[sz].get(wid, 0) + max(0, int(qty or 0))
            except Exception: pass
    return [{"size": sz, "stocks": stocks_map[sz]} for sz in order if calc_3_stores_qty(stocks_map[sz]) >= min_stock]

def is_sapo_cdn_url(url):
    u = str(url or "").strip()
    if not u or u.startswith(("./", "images/", "videos/", "sizes/", "data:", "blob:")): return False
    if "raw.githubusercontent.com/moonchuyensi-cmd/havana-sale" in u: return False
    return bool(SAPO_IMG_RX.search(u) or u.startswith(("http://", "https://")))

def split_custom_and_sapo_media(prod):
    custom_imgs, sapo_imgs = [], []
    for u in ([prod.get("image")] + list(prod.get("images") or []) + list(prod.get("sapoImages") or [])):
        s = str(u or "").strip()
        if not s or s.startswith("data:image/svg+xml"): continue
        if is_sapo_cdn_url(s):
            if s not in sapo_imgs: sapo_imgs.append(s)
        elif s not in custom_imgs: custom_imgs.append(s)
    vid = "" if is_sapo_cdn_url(prod.get("video")) else str(prod.get("video") or "").strip()
    szc = "" if is_sapo_cdn_url(prod.get("sizeChart")) else str(prod.get("sizeChart") or "").strip()
    return custom_imgs, sapo_imgs, vid, szc

def unpack_any_zip_archives():
    for d in ("images", "videos", "sizes"): os.makedirs(d, exist_ok=True)
    zips = []
    for pat in ("*.zip", "media/*.zip", "media/**/*.zip", "images/*.zip"): zips.extend(glob.glob(pat, recursive=True))
    for zp in sorted(set(zips)):
        low_z = os.path.basename(zp).lower()
        if any(k in low_z for k in ("havana_sale", "deploy", "auto_cloud")): continue
        ext_dir = os.path.join("media", "_unzip_" + os.path.splitext(os.path.basename(zp))[0])
        os.makedirs(ext_dir, exist_ok=True)
        try:
            with zf_mod.ZipFile(zp, "r") as zf: zf.extractall(ext_dir)
            os.remove(zp)
        except Exception: pass
    if os.path.isdir("media"):
        for root, _, files in os.walk("media"):
            folder_hint = os.path.basename(root).replace("_unzip_", "").upper()
            sku_pfx = clean_base_code(folder_hint) if folder_hint.startswith("PK") else ""
            for fn in sorted(files):
                if fn.startswith(".") or fn.lower() == "keep.txt": continue
                src, low = os.path.join(root, fn), fn.lower()
                tname = f"{sku_pfx}_{fn}" if (sku_pfx and sku_pfx not in re.sub(r"[\s_\-]+", "", fn.upper())) else fn
                dest_dir = "videos" if low.endswith(VID_EXTS) else ("sizes" if ("size" in low or "bangsize" in low) else ("images" if low.endswith(IMG_EXTS) else ""))
                if dest_dir:
                    dest_p = os.path.join(dest_dir, tname)
                    if os.path.exists(dest_p) and os.path.getsize(dest_p) != os.path.getsize(src):
                        b, ex = os.path.splitext(tname)
                        dest_p = os.path.join(dest_dir, f"{b}_{abs(hash(root)) % 1000}{ex}")
                    shutil.copy2(src, dest_p); os.remove(src)
        for entry in os.listdir("media"):
            fe = os.path.join("media", entry)
            if os.path.isdir(fe): shutil.rmtree(fe, ignore_errors=True)

def detect_header_row_idx(rows):
    h_idx, best_score = -1, 0
    for ri in range(min(15, len(rows))):
        r_vals = rows[ri] or []
        if any(clean_base_code(str(v or "").split("-")[0]).startswith("PK") for v in r_vals[:4]):
            break
        norm_cells = [strip_accents(c) for c in r_vals if c is not None and str(c).strip() != ""]
        score = sum(1 for nc in norm_cells if any(k in nc for k in ("MA", "SKU", "TEN", "GIA", "DONG GIA", "GIAM", "TON", "SL", "LOAI")))
        if score > best_score: best_score, h_idx = score, ri
    return h_idx

def _col_let(i):
    n, s = i + 1, ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s

def load_optional_pk_excel_discounts():
    """Tu dong doc file Excel giam gia PK (VD: PK.xlsx, Sale PK 10-13.xlsx) neu sau nay ban upload len GitHub.
    Bo qua hoan toan Black Friday.xlsx va ATH ONL*.xlsx cu!"""
    pk_xlsx = []
    for root, dirs, files in os.walk("."):
        dirs[:] = [d for d in sorted(dirs) if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in sorted(files):
            if not fn.lower().endswith(".xlsx") or fn.startswith("~$"): continue
            bn = strip_accents(os.path.splitext(fn)[0])
            if "BLACK FRIDAY" in bn or "ATH" in bn: continue
            if "PK" in bn or "PHU KIEN" in bn:
                pk_xlsx.append(os.path.join(root, fn))

    pk_discount_rules, used_files = {}, []
    if not pk_xlsx:
        return pk_discount_rules, used_files

    try: import openpyxl
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "openpyxl", "-q"])
        import openpyxl

    for xf in sorted(pk_xlsx, reverse=True):
        try:
            wb_val = openpyxl.load_workbook(xf, data_only=True)
            wb_fml = openpyxl.load_workbook(xf, data_only=False)
        except Exception: continue
        vis_sheets = [sn for sn in wb_val.sheetnames if wb_val[sn].sheet_state == "visible"] or wb_val.sheetnames[:1]
        for sname in vis_sheets:
            ws_v, ws_f = wb_val[sname], wb_fml[sname]
            rows_v, rows_f = list(ws_v.iter_rows(values_only=True)), list(ws_f.iter_rows(values_only=True))
            if not rows_v: continue
            h_idx = detect_header_row_idx(rows_v)
            header = [strip_accents(c) for c in (rows_v[h_idx] or [])] if h_idx >= 0 else []
            hidden_cols = {idx for idx in range(len(header)) if bool(ws_v.column_dimensions[_col_let(idx)].hidden)}
            col_order = [i for i in range(len(header)) if i not in hidden_cols] + [i for i in range(len(header)) if i in hidden_cols]
            c_sku = c_orig = c_sale = c_pct = c_type = None
            for idx in col_order:
                h = header[idx]
                if not h or any(k in h for k in ("THANH TIEN", "TONG TIEN", "GIA VON", "GIA NHAP")): continue
                if c_sku is None and (h in ("MA", "MA MOI", "SKU", "MA SKU", "MA SP") or "MA SKU" in h): c_sku = idx
                elif c_pct is None and ("%" in h or "PHAN TRAM" in h or h in ("CK", "CHIET KHAU", "GIAM")): c_pct = idx
                elif c_sale is None and (any(k in h for k in ("GIA SAU GIAM", "GIA DA GIAM", "GIA GIAM", "GIA SALE", "DONG GIA", "GIA KM", "KHUYEN MAI", "SALE PRICE")) or h == "SALE"): c_sale = idx
                elif c_orig is None and (any(k in h for k in ("GIA LE", "GIA GOC", "GIA CU", "NIEM YET", "GIA BAN", "DON GIA", "RETAIL")) or h == "GIA"): c_orig = idx
                elif c_type is None and "LOAI" in h: c_type = idx
            if c_sku is None: c_sku = 0
            for ro, r in enumerate(rows_v[h_idx + 1:], start=h_idx + 1):
                if not r: continue
                rf = rows_f[ro] if ro < len(rows_f) else r
                raw_s = str(r[c_sku] if c_sku < len(r) and r[c_sku] is not None else "")
                bc = clean_base_code(re.sub(r"(?i)^PK[\s_\-]*(\d+)", r"PK\1", raw_s.strip()).split("-")[0])
                if not bc.startswith("PK") or bc in EXCLUDED_SKUS: continue
                op = parse_money_col(r[c_orig]) if (c_orig is not None and c_orig < len(r)) else 0
                if op <= 0 and c_orig is not None and c_orig < len(rf): op = eval_simple_excel_formula(rf[c_orig], r)
                sp = parse_money_col(r[c_sale]) if (c_sale is not None and c_sale < len(r)) else 0
                if sp <= 0 and c_sale is not None and c_sale < len(rf): sp = eval_simple_excel_formula(rf[c_sale], r)
                pct_v = parse_pct(r[c_pct]) if (c_pct is not None and c_pct < len(r)) else 0.0
                if (sp <= 0 or sp >= op) and op > 0 and 0 < pct_v < 100:
                    sp = int(round(op * (100.0 - pct_v) / 100.0))
                if sp > 0 or pct_v > 0:
                    sub_t = norm_nfc(r[c_type]) if (c_type is not None and c_type < len(r) and r[c_type]) else ""
                    pk_discount_rules[bc] = {"origPrice": op, "salePrice": sp, "pct": pct_v, "subType": sub_t}
        if pk_discount_rules:
            used_files.append(os.path.basename(xf))
            break
    return pk_discount_rules, used_files

def scan_repo_media(codes):
    unpack_any_zip_archives()
    out_match = []
    for c in sorted(set(x.upper() for x in codes if x), key=len, reverse=True):
        m = re.match(r"^([A-Z]+)(\d+)$", c)
        rx = re.compile(rf"(^|[^A-Z0-9]){re.escape(m.group(1))}[\s_\-]*{re.escape(m.group(2))}([^0-9]|$)", re.I) if m else re.compile(rf"(^|[^A-Z0-9]){re.escape(c)}([^A-Z0-9]|$)", re.I)
        out_match.append((c, rx))

    media_map, all_files = {}, []
    for root, dirs, files in os.walk("."):
        dirs[:] = [d for d in sorted(dirs) if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in sorted(files):
            if not fn.startswith(".") and fn.lower() not in ("keep.txt", "readme.md") and "poster" not in fn.lower():
                all_files.append(os.path.join(root, fn).replace("\\", "/").lstrip("./"))
    all_files.sort(key=lambda p: (0 if p.startswith(("images/", "videos/", "sizes/")) else 1, p.lower()))
    for rel in all_files:
        low = rel.lower()
        if not low.endswith(IMG_EXTS + VID_EXTS): continue
        norm_rel = re.sub(r"(?i)(^|/)PK[\s_\-/]+(\d+)", r"\1PK\2", rel)
        fn, pd = os.path.basename(norm_rel), os.path.dirname(norm_rel)
        hit = next((c for c, rx in out_match if rx.search(fn)), "") or (next((c for c, rx in out_match if rx.search(pd)), "") if pd else "")
        if not hit: continue
        enc = "./" + "/".join(urllib.parse.quote(x) for x in rel.split("/"))
        ent = media_map.setdefault(hit, {"images": [], "video": "", "sizeChart": "", "tryon": {}})
        fn_low = fn.lower()
        if low.endswith(VID_EXTS):
            if not ent["video"]: ent["video"] = enc
        elif rel.startswith("images/tryon/") or "tryon" in rel.lower():
            for c_key, c_tokens in (
                ("DEN", ("den", "black")),
                ("NAU", ("nau", "brown")),
                ("KEM", ("kem", "cream")),
                ("TRANG", ("trang", "white")),
                ("BE", ("be", "beige")),
                ("HONG", ("hong", "pink")),
                ("DO", ("do", "red")),
                ("BAC", ("bac", "silver")),
            ):
                if any(tk in fn_low for tk in c_tokens):
                    ent["tryon"].setdefault(c_key, enc)
                    break
            ent["tryon"].setdefault("DEFAULT", enc)
        elif rel.startswith("sizes/") or "size" in fn_low or "bangsize" in fn_low:
            if not ent["sizeChart"]: ent["sizeChart"] = enc
        elif enc not in ent["images"]:
            ent["images"].append(enc)
    return media_map

def apply_media_to_products(prods_list, repo_media, preserved):
    for p in prods_list:
        c = clean_base_code(str(p.get("sku") or "").split("-")[0])
        rm, pr = repo_media.get(c, {}), preserved.get(c, {})
        _, cur_sapo, cur_vid, cur_sz = split_custom_and_sapo_media(p)
        c_imgs = rm.get("images") or pr.get("custom") or []
        s_imgs = cur_sapo if cur_sapo else (pr.get("sapo") or [])
        fin = c_imgs if c_imgs else s_imgs
        p["sapoImages"], p["hasCustomMedia"], p["images"], p["image"] = s_imgs, bool(c_imgs or rm.get("video")), fin, (fin[0] if fin else "")
        p["video"] = rm.get("video") or pr.get("vid") or cur_vid or ""
        p["sizeChart"] = rm.get("sizeChart") or pr.get("sz") or cur_sz or ""
        if rm.get("tryon"):
            p["tryonMap"] = rm["tryon"]

def find_custom_poster_in_repo():
    cands = []
    for root, dirs, files in os.walk("."):
        dirs[:] = [d for d in sorted(dirs) if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in sorted(files):
            low = fn.lower()
            if "poster" in low and low.endswith(IMG_EXTS):
                rel = os.path.join(root, fn).replace("\\", "/").lstrip("./")
                cands.append("./" + "/".join(urllib.parse.quote(x) for x in rel.split("/")))
    return cands[0] if cands else ""

def upgrade_repo_files_v42():
    os.makedirs(os.path.join("functions", "api"), exist_ok=True)
    sjs_path = os.path.join("functions", "api", "stock.js")
    old_js = open(sjs_path, "r", encoding="utf-8").read() if os.path.exists(sjs_path) else ""
    if old_js.strip() != CF_STOCK_JS_V42.strip():
        with open(sjs_path, "w", encoding="utf-8") as f: f.write(CF_STOCK_JS_V42)

    tjs_path = os.path.join("functions", "api", "tryon.js")
    old_tjs = open(tjs_path, "r", encoding="utf-8").read() if os.path.exists(tjs_path) else ""
    if old_tjs.strip() != CF_TRYON_JS_V57.strip():
        with open(tjs_path, "w", encoding="utf-8") as f: f.write(CF_TRYON_JS_V57)

    repo_poster = find_custom_poster_in_repo()
    addon_js = V44_INDEX_JS_ADDON.replace("__REPO_POSTER_REL__", repo_poster)

    if os.path.exists("index.html"):
        with open("index.html", "r", encoding="utf-8") as f: orig = f.read()
        html = unicodedata.normalize("NFC", orig)
        vi_font_tag = '<link id="havanaViFontHead" rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:ital,wght@0,500;0,600;0,700;0,800;0,900;1,700&family=Playfair+Display:ital,wght@0,600;0,700;0,800;1,600;1,700&display=swap">'
        if "Playfair+Display" not in html and "</head>" in html:
            html = html.replace("</head>", f"  {vi_font_tag}\n</head>", 1)
        html = re.sub(r'(<title>)[^<]*(</title>)', r'\1HAVANA — Tuần Lễ Giày Dép 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)\2', html, count=1)
        html = re.sub(r'(<meta\s+[^>]*content=")[^"]*(?:Black\s*Friday|Áo\s*Thun\s*Nữ\s*ATH)[^"]*(")', r'\1HAVANA — Tuần Lễ Giày Dép 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)\2', html, flags=re.I)
        html = re.sub(r'(<div class="brand-title" id="mainBrandTitle">)[^<]*(</div>)', r'\1👠 TUẦN LỄ GIÀY DÉP HAVANA\2', html, count=1)
        html = re.sub(r'(<span id="subBrandText">)[^<]*(</span>)', r'\1(10–13/12 • Toàn hệ thống • Mua 2 Tặng 1)\2', html, count=1)
        html = re.sub(r'(<span class="bill-head-badge">)[^<]*(</span>)', r'\1HAVANA • TUẦN LỄ GIÀY DÉP (10–13/12 • TOÀN HỆ THỐNG)\2', html, count=1)
        html = re.sub(r'(<h2 id="billModalTitle"[^>]*>)[^<]*(</h2>)', r'\1Phiếu Lên Đơn Tạm\2', html, count=1)
        html = re.sub(r'(<input type="text" class="bill-input" id="custNoteInput" placeholder=")[^"]*(")', r'\1Địa chỉ nhận ship &amp; Ghi chú đơn hàng...\2', html, count=1)
        html = html.replace('📋 Sao chép nội dung Bill', '📋 Sao chép Đơn tạm').replace('🖼️ Tải ảnh Bill gửi Zalo', '🖼️ Tải ảnh Đơn tạm gửi Zalo')
        end_m = html.rfind("/* [BLOCK:APP_LOGIC_END] */")
        if end_m != -1:
            markers = tuple(f"/* === v{i}:" for i in range(22, 99))
            valid = [p for p in (html.find(k, 0, end_m) for k in markers) if p != -1]
            cut_at = min(valid) if valid else end_m
            html = html[:cut_at].rstrip() + "\n\n    " + addon_js.strip() + "\n    /* [BLOCK:APP_LOGIC_END] */" + html[end_m + len("/* [BLOCK:APP_LOGIC_END] */"):]
        html = re.sub(r'(<span id="onlyInStockText">)(?:Còn tồn|In Stock|Tồn ≥ 3|Stock ≥ 3)(</span>)', r'\1Còn tồn\2', html, count=1)
        if html != orig:
            with open("index.html", "w", encoding="utf-8") as f: f.write(html)

def extract_smart_secret(raw_val):
    raw = str(raw_val or "").strip()
    if not raw: return ""
    mb = re.search(r"(?:-b|--cookie)\s+(['\"])(.+?)\1", raw, flags=re.S)
    mh = re.search(r"(?:-H|--header)\s+(['\"])cookie\s*:\s*(.+?)\1", raw, flags=re.I | re.S)
    ml = re.search(r"(?:^|[\r\n])cookie\s*:\s*([^\r\n]+)", raw, flags=re.I)
    raw = mb.group(2) if mb else (mh.group(2) if mh else (ml.group(1) if ml else raw))
    if "^" in raw and ("sapo-admin" in raw or "AspNetCore" in raw): raw = re.sub(r"\^([\"%&|<>^])", r"\1", raw)
    s = re.sub(r"[\r\n]+", " ", raw.strip().strip('"').strip("'")).strip()
    for pfx in ("cookie:", "x-sapo-access-token:"):
        if s.lower().startswith(pfx): s = s[len(pfx):].strip()
    return "".join(ch for ch in s if 32 <= ord(ch) <= 126)

def fetch_json(path, headers):
    req = urllib.request.Request(f"https://{DOMAIN}{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        if raw.lstrip().startswith("<"): raise RuntimeError("Sapo Cookie het han!")
        return json.loads(raw)

def map_branch(raw_name, loc_id, idx=9):
    n = strip_accents(raw_name)
    if n == "HAVANA" or "HO PHI TICH" in n or "93-95" in n: return ("wh_havana", "HAVANA (93-95 Hồ Phi Tích)", 1)
    if "ONLINE" in n: return ("wh_online", "HAVANA ONLINE", 2)
    if "261" in n or "PHAN CHU TRINH" in n or "PHAN CHAU TRINH" in n: return ("wh_pct", "261 - 263 Phan Châu Trinh", 3)
    if "101" in n or "AU CO" in n: return ("wh_auco", "101 Âu Cơ", 4)
    if "240" in n or "LE DUAN" in n: return ("wh_leduan", "240 Lê Duẩn", 5)
    return (f"wh_{loc_id}", norm_nfc(raw_name) or f"Chi nhánh {loc_id}", idx)

def publish_live_release(wh_list, prods, synced_at, epoch, expired):
    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "moonchuyensi-cmd/havana-sale").strip()
    if not gh_token or not repo: return False
    wh_ids = [w.get("id") for w in wh_list]
    items = {}
    for p in prods:
        c = str(p.get("sku") or "").upper()
        if not c.startswith("PK"): continue
        vv = filter_variants_min_stock(p.get("variants"), MIN_VARIANT_STOCK)
        if not vv: continue
        ent = {
            "v": [[v.get("size") or "Freesize", [int((v.get("stocks") or {}).get(w) or 0) for w in wh_ids]] for v in vv],
            "p": int(p.get("salePrice") or 0),
        }
        if int(p.get("origPrice") or 0) > ent["p"]: ent["op"] = int(p["origPrice"])
        if p.get("name"): ent["n"] = p["name"]
        if p.get("sapoImages"): ent["si"] = list(p["sapoImages"])[:2]
        items[c] = ent
    payload_obj = {"v": 42, "only_pk": 1, "cookie_expired": bool(expired), "synced_at": synced_at, "synced_epoch": int(epoch or 0), "warehouses": wh_list, "items": items}
    body = json.dumps(payload_obj, ensure_ascii=False, separators=(",", ":"))
    if len(body) > 118000:
        for v in payload_obj["items"].values(): v.pop("si", None)
        body = json.dumps(payload_obj, ensure_ascii=False, separators=(",", ":"))
    if len(body) > 118000:
        for v in payload_obj["items"].values(): v.pop("n", None)
        body = json.dumps(payload_obj, ensure_ascii=False, separators=(",", ":"))
    hdrs = {"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "havana-v42"}
    rel_id = None
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/tags/live-stock", headers=hdrs), timeout=15) as r:
            rel_id = json.loads(r.read().decode("utf-8")).get("id")
    except Exception: pass
    data = json.dumps({"tag_name": "live-stock", "name": f"Live Sapo PK ({synced_at})", "body": body, "draft": False, "prerelease": True}).encode("utf-8")
    try:
        url = f"https://api.github.com/repos/{repo}/releases/{rel_id}" if rel_id else f"https://api.github.com/repos/{repo}/releases"
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdrs, method="PATCH" if rel_id else "POST"), timeout=20) as r: r.read()
        return True
    except Exception: return False

def pk_sort_key(prod):
    c = str(prod.get("sku") or "")
    m = re.search(r"(\d+)", c)
    return (-int(m.group(1)) if m else 0, c)

def write_outputs(wh_list, prods, synced_at, rules, epoch, expired):
    filtered = []
    for p in prods:
        c = clean_base_code(str(p.get("sku") or "").split("-")[0])
        if not c.startswith("PK") or c in EXCLUDED_SKUS or p.get("category") != "PK_GIAY_DEP": continue
        cv = filter_variants_min_stock(p.get("variants"), MIN_VARIANT_STOCK)
        tot_3ch = sum(calc_3_stores_qty(v["stocks"]) for v in cv)
        if cv and tot_3ch >= MIN_TOTAL_STOCK and int(p.get("salePrice") or 0) > 0:
            p_clean = dict(p, section="PK", variants=cv)
            p_clean.pop("singlePrice", None)
            filtered.append(p_clean)
    filtered.sort(key=pk_sort_key)
    scoped_rules = {p["sku"]: rules[p["sku"]] for p in filtered if p["sku"] in (rules or {})}
    with open("sale_rules.json", "w", encoding="utf-8") as f:
        json.dump(scoped_rules, f, ensure_ascii=False, indent=2)
    with open("sapo_5_kho.json", "w", encoding="utf-8") as f:
        json.dump({"min_stock_rule": MIN_TOTAL_STOCK, "min_variant_stock_rule": MIN_VARIANT_STOCK, "only_pk": True, "synced_at": synced_at, "synced_epoch": int(epoch or 0), "sapo_cookie_expired": bool(expired), "warehouses": wh_list, "products": filtered}, f, ensure_ascii=False, indent=2)
    if os.path.exists("index.html"):
        with open("index.html", "r", encoding="utf-8") as f: h = f.read()
        s_i, e_i = h.find("/* [BLOCK:DATA_PAYLOAD_START] */"), h.find("/* [BLOCK:DATA_PAYLOAD_END] */")
        if s_i != -1 and e_i > s_i:
            e_i += len("/* [BLOCK:DATA_PAYLOAD_END] */")
            blk = f"/* [BLOCK:DATA_PAYLOAD_START] */\n    let WAREHOUSE_CONFIG = {json.dumps(wh_list, ensure_ascii=False)};\n    let SALE_RULES_MASTER = {json.dumps(scoped_rules, ensure_ascii=False)};\n    let BASELINE_PRODUCTS = {json.dumps(filtered, ensure_ascii=False)};\n    let PRODUCTS = BASELINE_PRODUCTS.map((p) => Object.assign({{}}, p));\n    /* [BLOCK:DATA_PAYLOAD_END] */"
            with open("index.html", "w", encoding="utf-8") as f: f.write(h[:s_i] + blk + h[e_i:])
    return filtered

def write_pk_audit_summary(kept_list, used_xlsx, now_st):
    src_note = f"File giảm giá: `{', '.join(used_xlsx)}`" if used_xlsx else (f"Giảm chung `{COMMON_PK_DISCOUNT_PCT}%` trên giá Sapo" if COMMON_PK_DISCOUNT_PCT > 0 else "Giá niêm yết trực tiếp từ Sapo • Ưu đãi Mua 2 Tặng 1")
    lines = [
        f"### ✅ Đồng bộ v60 — Chuyên trang Giày Dép PK 10–13/12 ({now_st})",
        f"- **👠 Tổng mẫu Giày Dép PK đủ tổng tồn 5 kho `> 3` (`≥ {MIN_TOTAL_STOCK}`):** `{len(kept_list)}` mẫu *(Đồng bộ ngầm 3 cửa hàng + Kho tổng Havana + Kho Havana Online, tự động xóa mẫu ≤ 3)*",
        f"- **Chính sách:** {src_note} • Freeship từ 299K",
        "",
        "| Mã PK | Phân loại | Tên Giày Dép trên Sapo | Giá gốc | Giá hiển thị | Tổng tồn |",
        "| :--- | :--- | :--- | ---: | ---: | :---: |",
    ]
    for it in kept_list:
        tot_q = sum(calc_3_stores_qty(v["stocks"]) for v in (it.get("variants") or []))
        lines.append(f"| `{it.get('sku')}` | Giày dép | {it.get('name')} | {int(it.get('origPrice') or 0):,}đ | **{int(it.get('salePrice') or 0):,}đ** | {tot_q} |")
    print(f"[+] Hoan tat v60 (ONLY PK GIAY DEP): {len(kept_list)} ma Giay Dep!")
    sp_sum = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if sp_sum:
        with open(sp_sum, "a", encoding="utf-8") as sf: sf.write("\n".join(lines) + "\n")

def main():
    upgrade_repo_files_v42()
    excel_pk_discounts, used_xlsx = load_optional_pk_excel_discounts()

    old_wh, old_prods, old_stamp, old_epoch = [], [], "09:30 05/12", 0
    if os.path.exists("sapo_5_kho.json"):
        try:
            with open("sapo_5_kho.json", "r", encoding="utf-8") as f: od = json.load(f)
            old_wh, old_prods = od.get("warehouses") or [], od.get("products") or []
            old_stamp, old_epoch = str(od.get("synced_at") or old_stamp), int(od.get("synced_epoch") or 0)
        except Exception: pass

    preserved = {}
    for op in old_prods:
        c = clean_base_code(str(op.get("sku") or "").split("-")[0])
        if c.startswith("PK") and c not in EXCLUDED_SKUS:
            ci, si, vd, sz = split_custom_and_sapo_media(op)
            preserved[c] = {"custom": ci, "sapo": si, "vid": vd, "sz": sz}

    base_h = {"accept": "application/json, text/plain, */*", "accept-language": "vi", "user-agent": "Mozilla/5.0 Chrome/131.0.0.0"}
    ck, tk = extract_smart_secret(os.environ.get("SAPO_COOKIE", "")), extract_smart_secret(os.environ.get("SAPO_ACCESS_TOKEN", ""))
    cands = []
    if ck: cands.append({**base_h, "cookie": ck, "referer": f"https://{DOMAIN}/admin/products", "x-sapo-client": "sapo-frontend-v3", "x-sapo-serviceid": "sapo-frontend-v3"})
    if tk: cands.append({**base_h, "cookie": tk, "referer": f"https://{DOMAIN}/admin/products", "x-sapo-client": "sapo-frontend-v3", "x-sapo-serviceid": "sapo-frontend-v3"} if ("sapo-admin=" in tk or ";" in tk) else {**base_h, "X-Sapo-Access-Token": tk})

    all_sapo, loc_meta = [], {}
    for hdrs in cands:
        try:
            p1 = fetch_json("/admin/products.json?page=1&limit=250", hdrs)
            b1 = p1.get("products") or []
            all_sapo.extend(b1)
            try:
                for idx, loc in enumerate((fetch_json("/admin/locations.json", hdrs).get("locations")) or []):
                    rid, rn = str(loc["id"]), loc.get("label") or loc.get("name") or ""
                    wid, wlbl, word = map_branch(rn, rid, 10 + idx)
                    loc_meta[rid] = {"id": wid, "sapo_name": rn, "name": wlbl, "order": word}
            except Exception: pass
            if len(b1) == 250:
                tot = int((p1.get("metadata") or {}).get("total") or 0)
                max_p = min(80, (tot + 249) // 250) if tot > 250 else 25
                with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                    for br in pool.map(lambda pg: fetch_json(f"/admin/products.json?page={pg}&limit=250", hdrs), range(2, max_p + 1)):
                        all_sapo.extend(br.get("products") or [])
            break
        except Exception: pass

    if not all_sapo:
        fallback_pk, fallback_rules = [], {}
        for ep in old_prods:
            c = clean_base_code(str(ep.get("sku") or "").split("-")[0])
            if not c.startswith("PK") or c in EXCLUDED_SKUS: continue
            sp = int(ep.get("salePrice") or ep.get("origPrice") or 0)
            if sp <= 0: continue
            op = int(ep.get("origPrice") or sp)
            if c in excel_pk_discounts:
                ex = excel_pk_discounts[c]
                if ex.get("origPrice", 0) > 0: op = ex["origPrice"]
                if ex.get("salePrice", 0) > 0: sp = ex["salePrice"]
                elif ex.get("pct", 0) > 0: sp = int(round(op * (100.0 - ex["pct"]) / 100.0))
            elif COMMON_PK_DISCOUNT_PCT > 0:
                op = max(op, sp)
                sp = int(round(op * (100.0 - COMMON_PK_DISCOUNT_PCT) / 100.0))
            else:
                # Khong co file giam gia -> hien thi dung gia Sapo khong gach ngang gia cu BF
                sp = op if op > 0 else sp
            op = max(op, sp)
            dp = max(1, round((1 - sp / op) * 100)) if op > sp > 0 else 0
            cat_id, sub_lbl = classify_pk_item(c, ep.get("name") or "", ep.get("subType") or "", ep.get("variants"))
            if cat_id != "PK_GIAY_DEP":
                continue
            ep.update({"section": "PK", "category": "PK_GIAY_DEP", "subType": "Giày dép", "origPrice": op, "salePrice": sp, "discountPct": dp})
            fallback_rules[c] = {"origPrice": op, "salePrice": sp, "discountPct": dp, "subType": sub_lbl, "section": "PK"}
            fallback_pk.append(ep)
        repo_media = scan_repo_media([x["sku"] for x in fallback_pk])
        apply_media_to_products(fallback_pk, repo_media, preserved)
        wh_out = old_wh or [{"id": "wh_havana", "name": "HAVANA (93-95 Hồ Phi Tích)"}, {"id": "wh_online", "name": "HAVANA ONLINE"}, {"id": "wh_pct", "name": "261 - 263 Phan Châu Trinh"}, {"id": "wh_auco", "name": "101 Âu Cơ"}, {"id": "wh_leduan", "name": "240 Lê Duẩn"}]
        publish_live_release(wh_out, fallback_pk, old_stamp, old_epoch, expired=True)
        if os.path.exists(".skip_git_commit"): os.remove(".skip_git_commit")
        kept = write_outputs(wh_out, fallback_pk, old_stamp, fallback_rules, old_epoch, expired=True)
        write_pk_audit_summary(kept, used_xlsx, old_stamp)
        return

    grouped, sale_rules, var_price_rows = {}, {}, {}
    for p in all_sapo:
        if str(p.get("status") or "active").lower() in ("deleted", "inactive", "archived"):
            continue
        vraw = p.get("variants") or []
        if not vraw: continue
        base = extract_pk_code_from_sapo(p, vraw)
        if not base or base in EXCLUDED_SKUS: continue

        s_imgs = []
        im0 = p.get("image")
        for im in ([im0] if im0 else []) + list(p.get("images") or []):
            u = str(im.get("full_path") or im.get("src") or "" if isinstance(im, dict) else im).strip()
            if u.startswith("//"): u = "https:" + u
            if u.startswith("http") and u not in s_imgs: s_imgs.append(u)

        v_list, retail_candidates = [], []
        for v in vraw:
            if str(v.get("status") or "active").lower() in ("deleted", "inactive"):
                continue
            for vim in (v.get("images") or []):
                vu = str(vim.get("full_path") or vim.get("src") or "" if isinstance(vim, dict) else vim).strip()
                if vu.startswith("//"): vu = "https:" + vu
                if vu.startswith("http") and vu not in s_imgs: s_imgs.append(vu)

            opts = [norm_nfc(v.get(k)) for k in ("opt1", "opt2", "opt3") if v.get(k) and norm_nfc(v.get(k)).lower() != "default title"]
            sz = " - ".join(opts) if opts else norm_nfc(v.get("title") or "")
            if not sz or sz.lower() == "default title":
                raw_vsku = str(v.get("sku") or "").strip()
                if "-" in raw_vsku:
                    sfx = raw_vsku.split("-", 1)[1].strip()
                    sz = SUFFIX_COLOR_MAP.get(sfx.upper(), sfx)
                else:
                    sz = "Freesize"

            st = {}
            for inv in (v.get("inventories") or []):
                rid = str(inv.get("location_id"))
                if rid not in loc_meta:
                    wid, wlbl, word = map_branch(inv.get("location_label") or "", rid, 20 + len(loc_meta))
                    loc_meta[rid] = {"id": wid, "sapo_name": wlbl, "name": wlbl, "order": word}
                av = inv.get("available") if inv.get("available") is not None else inv.get("on_hand", 0)
                st[loc_meta[rid]["id"]] = st.get(loc_meta[rid]["id"], 0) + max(0, int(av or 0))

            vp_val = extract_sapo_variant_price(v)
            if vp_val > 0:
                retail_candidates.append(vp_val)
                if calc_3_stores_qty(st) >= MIN_VARIANT_STOCK:
                    vk = re.sub(r"[^A-Z0-9]+", " ", strip_accents(sz)).strip()
                    if vk and vk != "FREESIZE":
                        var_price_rows.setdefault(base, []).append((vk, vp_val))
            v_list.append({"size": sz, "stocks": st})

        sapo_retail = max(set(retail_candidates), key=retail_candidates.count) if retail_candidates else 0
        pname = norm_nfc(p.get("name") or base)
        sapo_cat_hint = norm_nfc(p.get("category") or p.get("product_type") or "")

        ex_rule = excel_pk_discounts.get(base)
        if ex_rule:
            op = ex_rule["origPrice"] if ex_rule.get("origPrice", 0) > 0 else sapo_retail
            sp = ex_rule["salePrice"] if ex_rule.get("salePrice", 0) > 0 else (int(round(op * (100.0 - ex_rule["pct"]) / 100.0)) if ex_rule.get("pct", 0) > 0 else op)
            sub_hint = ex_rule.get("subType") or sapo_cat_hint
        elif COMMON_PK_DISCOUNT_PCT > 0 and sapo_retail > 0:
            op = sapo_retail
            sp = int(round(op * (100.0 - COMMON_PK_DISCOUNT_PCT) / 100.0))
            sub_hint = sapo_cat_hint
        else:
            op = sapo_retail
            sp = sapo_retail
            sub_hint = sapo_cat_hint

        if sp <= 0:
            continue
        op = max(op, sp)
        dp = max(1, round((1 - sp / op) * 100)) if op > sp > 0 else 0
        cat_id, sub_lbl = classify_pk_item(base, pname, sub_hint, v_list)
        if cat_id != "PK_GIAY_DEP":
            continue

        if base in grouped:
            grouped[base]["variants"].extend(v_list)
            for u in s_imgs:
                if u not in grouped[base]["sapoImages"]: grouped[base]["sapoImages"].append(u)
        else:
            grouped[base] = {
                "sku": base, "name": pname, "subType": sub_lbl, "category": cat_id, "section": "PK",
                "origPrice": op, "salePrice": sp, "discountPct": dp,
                "image": "", "images": [], "sapoImages": s_imgs, "video": "", "sizeChart": "", "variants": v_list,
            }
            sale_rules[base] = {"origPrice": op, "salePrice": sp, "discountPct": dp, "subType": sub_lbl, "section": "PK"}

    # Neu 1 ma PK tren Sapo co nhieu bien the khac gia ban le (va chua co gia sale co dinh), luu varPrices theo bien the
    for base, vpairs in var_price_rows.items():
        if base not in grouped or base in excel_pk_discounts: continue
        distinct_p = {pr for _, pr in vpairs}
        if len(distinct_p) > 1:
            vp_map = {}
            for vk, pr in vpairs:
                sp_v = int(round(pr * (100.0 - COMMON_PK_DISCOUNT_PCT) / 100.0)) if COMMON_PK_DISCOUNT_PCT > 0 else pr
                vp_map[vk] = [pr, sp_v]
            grouped[base]["varPrices"] = vp_map
            sale_rules[base]["varPrices"] = vp_map

    prods_all = list(grouped.values())
    repo_media = scan_repo_media(list(grouped.keys()))
    apply_media_to_products(prods_all, repo_media, preserved)
    wh_sorted = [{k: v for k, v in it.items() if k != "order"} for it in sorted(loc_meta.values(), key=lambda x: x["order"])]
    if not wh_sorted:
        wh_sorted = [{"id": "wh_havana", "name": "HAVANA (93-95 Hồ Phi Tích)"}, {"id": "wh_online", "name": "HAVANA ONLINE"}, {"id": "wh_pct", "name": "261 - 263 Phan Châu Trinh"}, {"id": "wh_auco", "name": "101 Âu Cơ"}, {"id": "wh_leduan", "name": "240 Lê Duẩn"}]
    now_st, now_ep = vn_now_str(), int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    publish_live_release(wh_sorted, prods_all, now_st, now_ep, expired=False)
    if os.path.exists(".skip_git_commit"): os.remove(".skip_git_commit")
    kept = write_outputs(wh_sorted, prods_all, now_st, sale_rules, now_ep, expired=False)
    write_pk_audit_summary(kept, used_xlsx, now_st)


if __name__ == "__main__":
    main()
    sys.exit(0)
# === HET FILE V60 ===
