// Cloudflare Pages Function: /api/tryon (v57 AI Footwear Virtual Try-On onto Locked Reference Photo)
// Uses GEMINI_API_KEY configured in Cloudflare Pages Environment Variables (or optional client-supplied key)
// Preserves 100% of product shoe details (silhouette, straps, bows, stitching, sole height, color, texture) without distortion.

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, X-Gemini-Api-Key"
};

export async function onRequestOptions() {
  return new Response(null, { status: 204, headers: CORS_HEADERS });
}

function stripDataUri(dataUri) {
  const s = String(dataUri || "").trim();
  const m = s.match(/^data:([^;]+);base64,(.+)$/s);
  if (m) return { mimeType: m[1], data: m[2] };
  return { mimeType: "image/webp", data: s };
}

export async function onRequestPost(context) {
  const { request, env } = context;
  try {
    const body = await request.json();
    const headerKey = (request.headers.get("X-Gemini-Api-Key") || "").trim();
    const apiKey = headerKey || String((env && (env.GEMINI_API_KEY || env.GOOGLE_API_KEY)) || "").trim();

    if (!apiKey) {
      return new Response(JSON.stringify({
        ok: false,
        code: "MISSING_API_KEY",
        error: "Chưa cấu hình GEMINI_API_KEY trên Cloudflare Pages (Settings -> Environment variables) hoặc trong nút ⚙ API Key."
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

    const candidateModels = [
      "gemini-2.5-flash-image",
      "gemini-2.5-flash-image-preview",
      "gemini-3-pro-image-preview",
      "gemini-2.0-flash-exp-image-generation"
    ];

    let lastErr = "";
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
        lastErr = `${modelName} (${res.status}): ${errTxt.slice(0, 260)}`;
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
      lastErr = `${modelName}: Model không trả về dữ liệu ảnh.`;
    }

    return new Response(JSON.stringify({
      ok: false,
      code: "GENERATION_FAILED",
      error: lastErr || "Không tạo được ảnh Try-On."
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
