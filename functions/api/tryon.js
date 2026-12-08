// Cloudflare Pages Function: /api/tryon (v60 AI Footwear Virtual Try-On + Auto ListModels + API Key Diagnostic)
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
