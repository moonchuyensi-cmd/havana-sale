import os, re, sys, glob, json, shutil, datetime, concurrent.futures, subprocess, unicodedata
import urllib.error, urllib.parse, urllib.request
import zipfile as zf_mod

# ==============================================================================
# AUTO_SYNC_SAPO.PY (v47 - FIX 100% FONT TIENG VIET BE VIETNAM PRO + POPUP DONG GIAY DEP PK)
# Chi loc & hien thi duy nhat ma PK Giay Dep tren Sapo • An thanh danh muc thua
# ==============================================================================

MIN_TOTAL_STOCK = 1
MIN_VARIANT_STOCK = 1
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
const MIN_TOTAL_STOCK = 1;
const MIN_VARIANT_STOCK = 1;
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
  return ord.filter((sz) => Object.values(mp[sz]).reduce((a, b) => a + b, 0) >= MIN_VARIANT_STOCK)
            .map((sz) => ({ size: sz, stocks: mp[sz] }));
}

function calcTot(p) {
  return (p && Array.isArray(p.variants))
    ? p.variants.reduce((s, v) => s + Object.values(v.stocks || {}).reduce((a, b) => a + Math.max(0, Number(b) || 0), 0), 0)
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

V44_INDEX_JS_ADDON = r"""/* === v47: HAVANA PK FOOTWEAR ONLY + 100% VIETNAMESE FONT FIX (BE VIETNAM PRO) + CUTE GIF POPUP === */
    const MIN_STOCK_V44 = 1;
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
    const BILL_NOTE_VI_V44 = "📌 Lưu ý: Chương trình Tuần Lễ Phụ Kiện (Mua 2 Tặng 1 • 4 Tặng 2 • 6 Tặng 3 & Freeship đơn từ 299K) áp dụng Toàn Hệ Thống từ 10–13/12. Số lượng mỗi mẫu có hạn nên có thể lệch nhẹ so với tồn thực tế, mong quý khách thông cảm ạ!";
    const BILL_NOTE_EN_V44 = "📌 Note: Accessories Week (Buy 2 Get 1 • 4 Get 2 • 6 Get 3 & Free Shipping from 299K) applies system-wide Dec 10–13. Limited stock may slightly vary.";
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
          margin: 12px 0 12px; padding: 14px 16px; border-radius: 20px;
          background: linear-gradient(135deg, #E6F7F6 0%, #F5F5E8 58%, #E2F5F4 100%);
          border: 1.5px solid #8AD2D1;
          box-shadow: 0 10px 26px rgba(21, 94, 89, 0.08);
          display: flex; flex-direction: column; gap: 10px;
        }
        .v44-promo-top {
          display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
        }
        .v44-promo-pills {
          display: flex; align-items: center; gap: 7px; flex-wrap: wrap;
        }
        .v44-badge-main {
          background: linear-gradient(135deg, #2B8A85 0%, #155E59 100%);
          color: #F5F5E8; font-weight: 900; font-size: 12.5px; padding: 5px 12px;
          border-radius: 999px; letter-spacing: 0.02em; box-shadow: 0 4px 10px rgba(21,94,89,0.22);
        }
        .v44-badge-sub {
          background: #FFFFFF; color: #155E59; border: 1.5px solid #8AD2D1;
          font-weight: 800; font-size: 12px; padding: 4px 11px; border-radius: 999px;
        }
        .v44-badge-ship {
          background: #FEF3C7; color: #92400E; border: 1px solid #FCD34D;
          font-weight: 800; font-size: 12px; padding: 4px 11px; border-radius: 999px;
        }
        .v44-poster-trigger-btn {
          background: #FFFFFF; color: #155E59; border: 1.5px solid #3B9B96;
          border-radius: 999px; padding: 5px 12px; font-size: 12px; font-weight: 800;
          cursor: pointer; display: inline-flex; align-items: center; gap: 5px;
          transition: all 0.2s ease; box-shadow: 0 2px 8px rgba(21,94,89,0.08);
        }
        .v44-poster-trigger-btn:hover { background: #8AD2D1; color: #0D3B38; transform: translateY(-1px); }

        .v44-progress-wrap {
          background: rgba(255,255,255,0.88); border-radius: 14px; padding: 10px 13px;
          border: 1px solid rgba(138, 210, 209, 0.7);
          display: flex; flex-direction: column; gap: 7px;
        }
        .v44-prog-row {
          display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
          font-size: 13px; font-weight: 700; color: #155E59;
        }
        .v44-prog-bar-bg {
          width: 100%; height: 8px; border-radius: 999px; background: #E2E8F0; overflow: hidden;
        }
        .v44-prog-bar-fill {
          height: 100%; border-radius: 999px;
          background: linear-gradient(90deg, #8AD2D1 0%, #2B8A85 60%, #155E59 100%);
          transition: width 0.35s cubic-bezier(0.22, 1, 0.36, 1);
        }
        .v44-ship-hint {
          font-size: 12px; font-weight: 700; color: #0F766E; display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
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

              <div class="v46-script-tag">Chọn 3 tính tiền 2 ✨</div>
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
      const units = [];
      (cartArr || []).forEach((c) => {
        const qty = Math.max(0, Number(c.qty) || 0);
        const unitP = Math.max(0, Number(c.finalPrice || c.salePrice || c.origPrice || 0));
        for (let i = 0; i < qty; i++) {
          units.push({ sku: c.sku, size: c.size, name: c.name || c.sku, price: unitP });
        }
      });
      const totalQty = units.length;
      const rawSubtotal = units.reduce((s, u) => s + u.price, 0);
      const freeCount = Math.floor(totalQty / 3);
      const sortedAsc = units.slice().sort((a, b) => a.price - b.price);
      const freeItems = sortedAsc.slice(0, freeCount);
      const giftDiscount = freeItems.reduce((s, u) => s + u.price, 0);
      const payable = Math.max(0, rawSubtotal - giftDiscount);
      const isFreeship = payable >= FREESHIP_THRESHOLD_V44 && totalQty > 0;
      const shipNeed = Math.max(0, FREESHIP_THRESHOLD_V44 - payable);
      const mod3 = totalQty % 3;
      return { totalQty, rawSubtotal, freeCount, freeItems, giftDiscount, payable, isFreeship, shipNeed, mod3 };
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

    const v44RenderPromoBanner = () => {
      const toolbarEl = document.querySelector("main .toolbar");
      if (!toolbarEl) return;
      document.getElementById("v43PromoBanner")?.remove();
      let banner = document.getElementById("v44PromoBanner");
      if (!banner) {
        banner = document.createElement("div");
        banner.id = "v44PromoBanner";
        banner.className = "v44-promo-banner";
        toolbarEl.parentNode.insertBefore(banner, toolbarEl);
      }
      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      const en = currentLang === "EN";
      let msgHtml = "";
      let pctFill = 0;
      if (st.totalQty === 0) {
        msgHtml = en
          ? `🎁 Pick any <strong>3 Accessories</strong> — the lowest-priced item is <strong>100% FREE (0đ)</strong>!`
          : `🎁 Chọn bất kỳ <strong>3 đôi Giày Dép</strong> — hệ thống tự động <strong>TẶNG MIỄN PHÍ 0đ</strong> 1 món!`;
        pctFill = 8;
      } else if (st.mod3 === 1) {
        const targetTier = (st.freeCount + 1) * 2 + " Tặng " + (st.freeCount + 1);
        msgHtml = en
          ? `🛍️ Selected <strong>${st.totalQty}</strong> item(s) • Add <strong>2 more</strong> to get <strong>1 FREE item</strong>!`
          : `🛍️ Đã chọn <strong>${st.totalQty} món</strong> ${st.freeCount > 0 ? `(Đã được tặng ${st.freeCount} món -${v44FmtVnd(st.giftDiscount)})` : ""} • Chọn thêm <strong>2 món</strong> để nhận mốc <strong>Mua ${targetTier}</strong>!`;
        pctFill = 38;
      } else if (st.mod3 === 2) {
        msgHtml = en
          ? `🔥 Almost there! Add just <strong>1 MORE item</strong> right now — get <strong>1 item 0đ FREE</strong>!`
          : `🔥 Sắp đủ mốc rồi! Chỉ cần chọn thêm <strong>1 MÓN NỮA</strong> là được <strong>TẶNG MIỄN PHÍ 0đ</strong> ngay!`;
        pctFill = 78;
      } else {
        const nextBuy = (st.freeCount + 1) * 2;
        const nextFree = st.freeCount + 1;
        msgHtml = en
          ? `🎉 Unlocked <strong>${st.freeCount} FREE item(s)</strong> (Saved <strong>${v44FmtVnd(st.giftDiscount)}</strong>)! Add 3 more for Buy ${nextBuy} Get ${nextFree}.`
          : `🎉 Tuyệt vời! Đơn đã được <strong>TẶNG ${st.freeCount} MÓN MIỄN PHÍ</strong> (Giảm ngay <strong>-${v44FmtVnd(st.giftDiscount)}</strong>)! Chọn thêm để nhận mốc Mua ${nextBuy} Tặng ${nextFree}.`;
        pctFill = 100;
      }

      const shipHtml = st.totalQty === 0
        ? (en ? `🚚 Free Shipping nationwide on orders from 299.000đ` : `🚚 <strong>FREESHIP</strong> cho mọi đơn hàng thanh toán từ <strong>299.000đ</strong>`)
        : (st.isFreeship
            ? (en ? `✅ Unlocked <strong>FREE SHIPPING</strong> (Order ≥ 299K)!` : `✅ Đơn hàng đã đủ điều kiện <strong>FREESHIP</strong> (từ 299K)!`)
            : (en ? `🚚 Add <strong>${v44FmtVnd(st.shipNeed)}</strong> more for <strong>FREE SHIPPING</strong>` : `🚚 Mua thêm <strong>${v44FmtVnd(st.shipNeed)}</strong> nữa để được <strong>FREESHIP</strong> (đơn từ 299K)`));

      banner.innerHTML = `
        <div class="v44-promo-top">
          <div class="v44-promo-pills">
            <span class="v44-badge-main">🎁 MUA 2 TẶNG 1 • 4 TẶNG 2 • 6 TẶNG 3</span>
            <span class="v44-badge-sub">📅 10.12 – 13.12 • Toàn hệ thống</span>
            <span class="v44-badge-ship">🚚 Freeship từ 299K</span>
          </div>
          <button type="button" class="v44-poster-trigger-btn" onclick="openPkCampaignPoster()">🎀 Xem Thiệp Ưu Đãi</button>
        </div>
        <div class="v44-progress-wrap">
          <div class="v44-prog-row"><span>${msgHtml}</span></div>
          <div class="v44-prog-bar-bg"><div class="v44-prog-bar-fill" style="width:${pctFill}%"></div></div>
          <div class="v44-ship-hint"><span>${shipHtml}</span><span>Tạm tính sau ưu đãi: <strong>${v44FmtVnd(st.payable)}</strong></span></div>
        </div>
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
      if (badgeEl) badgeEl.textContent = en ? "HAVANA • ACCESSORIES WEEK (10–13/12)" : "HAVANA • TUẦN LỄ PHỤ KIỆN (10–13/12 • TOÀN HỆ THỐNG)";
      if (titleEl) titleEl.textContent = en ? "Provisional Order Slip" : "Phiếu Lên Đơn Tạm";
      if (openBtn) openBtn.textContent = en ? "Review Gift & Send Zalo" : "Xem Quà Tặng & Gửi Zalo";
      if (noteInp) noteInp.placeholder = en ? "Shipping address & phone number (or store pickup note)..." : "SĐT + Địa chỉ nhận ship (hoặc ghi chú ghé cửa hàng)...";
      if (searchEl) {
        const compact = window.innerWidth <= 768;
        searchEl.placeholder = en
          ? (compact ? "Search shoe SKU, ballet flats, sandals..." : "Search Footwear SKU (e.g. PK1032, PK1006...) or ballet flats, sandals, loafers...")
          : (compact ? "Tìm mã PK, giày búp bê, dép, sục..." : "Tìm nhanh mã Giày Dép (VD: PK1032, PK1006...) hoặc giày búp bê, dép nơ, sục, sandal...");
      }
      document.title = "HAVANA — Tuần Lễ Phụ Kiện 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)";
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

    const _preV44RenderBill = renderBillModal;
    renderBillModal = function() {
      _preV44RenderBill();
      v44ApplyBranding();
      const st = v44CalcCombo(cart);
      const sumEl = document.getElementById("billSummaryBox");
      if (sumEl) {
        const freeNames = st.freeItems.map((u) => `${u.sku} (${u.size})`).join(", ");
        let comboHtml = `
          <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
            <span>Tổng giá trị (${st.totalQty} sản phẩm):</span>
            <strong>${v44FmtVnd(st.rawSubtotal)}</strong>
          </div>
        `;
        if (st.freeCount > 0) {
          comboHtml += `
            <div style="display:flex;justify-content:space-between;color:#be123c;margin-bottom:4px;">
              <span>🎁 Ưu đãi Mua ${st.freeCount * 2} Tặng ${st.freeCount} (${freeNames}):</span>
              <strong>-${v44FmtVnd(st.giftDiscount)}</strong>
            </div>
          `;
        } else if (st.totalQty > 0) {
          comboHtml += `
            <div style="color:#b45309;font-weight:700;margin-bottom:4px;">
              💡 Chọn thêm ${3 - st.mod3} sản phẩm nữa để được miễn phí 0đ 1 món!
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
    };

    buildFormattedBillText = function() {
      const st = v44CalcCombo(cart);
      const noteVal = (document.getElementById("custNoteInput")?.value || "").trim();
      const lines = [
        "🧾 PHIẾU LÊN ĐƠN TẠM — TUẦN LỄ PHỤ KIỆN HAVANA (10–13/12)",
        "🎁 Ưu đãi: Mua 2 Tặng 1 • 4 Tặng 2 • 6 Tặng 3 | Freeship từ 299K",
        "--------------------------"
      ];
      (cart || []).forEach((c, idx) => {
        const lineSub = Number(c.finalPrice || 0) * Number(c.qty || 1);
        lines.push(`${idx + 1}. [${c.sku}] ${c.name || ""} — Phân loại: ${c.size} × ${c.qty} = ${v44FmtVnd(lineSub)}`);
      });
      lines.push("--------------------------");
      lines.push(`• Tổng cộng (${st.totalQty} món): ${v44FmtVnd(st.rawSubtotal)}`);
      if (st.freeCount > 0) {
        const fList = st.freeItems.map((u) => `${u.sku} (${u.size}: -${v44FmtVnd(u.price)})`).join(", ");
        lines.push(`• 🎁 Quà tặng Combo (${st.freeCount} món 0đ): -${v44FmtVnd(st.giftDiscount)} [${fList}]`);
      }
      lines.push(`• 🚚 Phí ship: ${st.isFreeship ? "FREESHIP (Đơn ≥ 299K)" : "Theo biểu phí (Chưa đạt 299K)"}`);
      lines.push(`👉 TỔNG THANH TOÁN: ${v44FmtVnd(st.payable)}`);
      if (noteVal) lines.push(`📍 Thông tin nhận hàng: ${noteVal}`);
      lines.push("--------------------------");
      lines.push(currentLang === "EN" ? BILL_NOTE_EN_V44 : BILL_NOTE_VI_V44);
      return lines.join("\n");
    };

    if (typeof CanvasRenderingContext2D !== "undefined" && !CanvasRenderingContext2D.prototype._v44Patched) {
      const _origFillText = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(text, x, y, maxWidth) {
        let s = String(text ?? "");
        if (/black\s*friday|xả\s*ngày\s*cuối|áo\s*thun\s*(mới\s*)?ath/i.test(s)) {
          s = s.replace(/xả\s*ngày\s*cuối|sale\s*black\s*friday|black\s*friday|áo\s*thun\s*(mới\s*)?ath/gi, "TUẦN LỄ PHỤ KIỆN HAVANA (10–13/12)");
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

    const v44Vars = (arr) => {
      if (!Array.isArray(arr)) return [];
      const ord = [], mp = {};
      arr.forEach((v) => {
        if (!v) return;
        const sz = String(v.size || "Freesize").trim() || "Freesize";
        if (!mp[sz]) { ord.push(sz); mp[sz] = {}; }
        Object.entries(v.stocks || {}).forEach(([w, q]) => { mp[sz][w] = (mp[sz][w] || 0) + Math.max(0, Number(q) || 0); });
      });
      return ord.filter((sz) => Object.values(mp[sz]).reduce((a, b) => a + b, 0) >= MIN_STOCK_V44).map((sz) => ({ size: sz, stocks: mp[sz] }));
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
        const tot = p.variants.reduce((s, v) => s + Object.values(v.stocks || {}).reduce((a, b) => a + b, 0), 0);
        if (Number(p.salePrice) > 0 && p.variants.length > 0 && tot >= MIN_STOCK_V44) out.push(p);
      });
      return out;
    };

    ensureDefaultSelectedSizes = function() {
      if (!Array.isArray(PRODUCTS)) return;
      PRODUCTS.forEach((p) => {
        if (!p.variants || !p.variants.length) { delete selectedVariantBySku[p.sku]; return; }
        const cur = p.variants.find((v) => v.size === selectedVariantBySku[p.sku]);
        if (!cur || getVariantTotal(cur) < MIN_STOCK_V44) selectedVariantBySku[p.sku] = p.variants[0].size;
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
          if (mx < MIN_STOCK_V44) { adj = true; return false; }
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
    setInterval(() => { if (document.visibilityState === "visible") refreshLiveSapoStock(true); }, 45000);
    window.addEventListener("focus", () => refreshLiveSapoStock(true), { passive: true });
    refreshLiveSapoStock(true);"""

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

def filter_variants_min_stock(variants_list, min_stock=MIN_VARIANT_STOCK):
    order, stocks_map = [], {}
    for v in (variants_list or []):
        if not isinstance(v, dict): continue
        sz = norm_nfc(v.get("size") or "Freesize") or "Freesize"
        if sz not in stocks_map: order.append(sz); stocks_map[sz] = {}
        for wid, qty in (v.get("stocks") or {}).items():
            try: stocks_map[sz][wid] = stocks_map[sz].get(wid, 0) + max(0, int(qty or 0))
            except Exception: pass
    return [{"size": sz, "stocks": stocks_map[sz]} for sz in order if sum(stocks_map[sz].values()) >= min_stock]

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
        ent = media_map.setdefault(hit, {"images": [], "video": "", "sizeChart": ""})
        if low.endswith(VID_EXTS):
            if not ent["video"]: ent["video"] = enc
        elif rel.startswith("sizes/") or "size" in fn.lower() or "bangsize" in fn.lower():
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

    repo_poster = find_custom_poster_in_repo()
    addon_js = V44_INDEX_JS_ADDON.replace("__REPO_POSTER_REL__", repo_poster)

    if os.path.exists("index.html"):
        with open("index.html", "r", encoding="utf-8") as f: orig = f.read()
        html = unicodedata.normalize("NFC", orig)
        vi_font_tag = '<link id="havanaViFontHead" rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:ital,wght@0,500;0,600;0,700;0,800;0,900;1,700&display=swap">'
        if "Be+Vietnam+Pro" not in html and "</head>" in html:
            html = html.replace("</head>", f"  {vi_font_tag}\n</head>", 1)
        html = re.sub(r'(<title>)[^<]*(</title>)', r'\1HAVANA — Tuần Lễ Phụ Kiện 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)\2', html, count=1)
        html = re.sub(r'(<meta\s+[^>]*content=")[^"]*(?:Black\s*Friday|Áo\s*Thun\s*Nữ\s*ATH)[^"]*(")', r'\1HAVANA — Tuần Lễ Phụ Kiện 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)\2', html, flags=re.I)
        html = re.sub(r'(<div class="brand-title" id="mainBrandTitle">)[^<]*(</div>)', r'\1👠 TUẦN LỄ GIÀY DÉP HAVANA\2', html, count=1)
        html = re.sub(r'(<span id="subBrandText">)[^<]*(</span>)', r'\1(10–13/12 • Toàn hệ thống • Mua 2 Tặng 1)\2', html, count=1)
        html = re.sub(r'(<span class="bill-head-badge">)[^<]*(</span>)', r'\1HAVANA • CHƯƠNG TRÌNH PHỤ KIỆN (10–13/12)\2', html, count=1)
        html = re.sub(r'(<h2 id="billModalTitle"[^>]*>)[^<]*(</h2>)', r'\1Phiếu Lên Đơn Tạm\2', html, count=1)
        html = re.sub(r'(<input type="text" class="bill-input" id="custNoteInput" placeholder=")[^"]*(")', r'\1Địa chỉ nhận ship &amp; Ghi chú đơn hàng...\2', html, count=1)
        html = html.replace('📋 Sao chép nội dung Bill', '📋 Sao chép Đơn tạm').replace('🖼️ Tải ảnh Bill gửi Zalo', '🖼️ Tải ảnh Đơn tạm gửi Zalo')
        end_m = html.rfind("/* [BLOCK:APP_LOGIC_END] */")
        if end_m != -1:
            markers = tuple(f"/* === v{i}:" for i in range(22, 60))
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
        if cv and sum(sum(v["stocks"].values()) for v in cv) >= MIN_TOTAL_STOCK and int(p.get("salePrice") or 0) > 0:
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
        f"### ✅ Đồng bộ v47 — Chuyên trang Giày Dép PK 10–13/12 ({now_st})",
        f"- **👠 Tổng mẫu Giày Dép PK đang còn tồn (`≥ {MIN_TOTAL_STOCK}`):** `{len(kept_list)}` mẫu *(Đã loại bỏ toàn bộ Túi xách, Mũ & Phụ kiện khác)*",
        f"- **Chính sách:** {src_note} • Freeship từ 299K",
        "",
        "| Mã PK | Phân loại | Tên Giày Dép trên Sapo | Giá gốc | Giá hiển thị | Tổng tồn |",
        "| :--- | :--- | :--- | ---: | ---: | :---: |",
    ]
    for it in kept_list:
        tot_q = sum(sum(v["stocks"].values()) for v in (it.get("variants") or []))
        lines.append(f"| `{it.get('sku')}` | Giày dép | {it.get('name')} | {int(it.get('origPrice') or 0):,}đ | **{int(it.get('salePrice') or 0):,}đ** | {tot_q} |")
    print(f"[+] Hoan tat v47 (ONLY PK GIAY DEP): {len(kept_list)} ma Giay Dep!")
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
                if sum(st.values()) >= MIN_VARIANT_STOCK:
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
# === HET FILE V47 ===
