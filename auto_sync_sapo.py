import os, re, sys, glob, json, shutil, datetime, concurrent.futures, subprocess, unicodedata
import urllib.error, urllib.parse, urllib.request
import zipfile as zf_mod

# ==============================================================================
# AUTO_SYNC_SAPO.PY (v45 - CHI LAY DUY NHAT PHU KIEN GIAY DEP + POPUP POSTER + MUA 2 TANG 1)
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

V44_INDEX_JS_ADDON = r"""/* === v45: HAVANA PK FOOTWEAR ONLY (GIAY DEP DUY NHAT) + POPUP POSTER + BUY 2 GET 1 + FREESHIP 299K === */
    const MIN_STOCK_V44 = 1;
    const FREESHIP_THRESHOLD_V44 = 299000;
    const EXCLUDED_SKUS_V44 = new Set(["LEN374", "QJ358"]);
    const HAVANA_PK_LOGO_URI = "data:image/webp;base64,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";
    const HAVANA_PK_DEFAULT_POSTER_URI = "data:image/webp;base64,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";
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

    // Welcome Poster Popup Modal — Guaranteed Instant Render using Embedded WebP + Optional Repo Override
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
      const imgSrc = v44ResolvedPosterUrl || HAVANA_PK_DEFAULT_POSTER_URI;
      bd.innerHTML = `
        <div class="v44-poster-dialog" role="dialog" aria-modal="true">
          <button type="button" class="v44-poster-close" onclick="closePkCampaignPoster()" aria-label="Đóng">✕</button>
          <div class="v44-poster-body">
            <img class="v44-poster-img" id="v44PosterImgEl" src="${imgSrc}" alt="Tuần Lễ Phụ Kiện Havana 10-13/12">
          </div>
          <div class="v44-poster-cta-bar">
            <button type="button" class="v44-poster-cta-btn" onclick="closePkCampaignPoster()">✨ Khám phá & Chọn Giày Dép ngay</button>
          </div>
        </div>
      `;
      const imgEl = document.getElementById("v44PosterImgEl");
      if (imgEl && imgSrc !== HAVANA_PK_DEFAULT_POSTER_URI) {
        imgEl.onerror = () => {
          v44ResolvedPosterUrl = HAVANA_PK_DEFAULT_POSTER_URI;
          imgEl.src = HAVANA_PK_DEFAULT_POSTER_URI;
        };
      }
      bd.classList.add("open");
    };

    window.closePkCampaignPoster = function() {
      const bd = document.getElementById("v44PosterModal");
      if (bd) bd.classList.remove("open");
      try { sessionStorage.setItem("havana_pk_poster_seen_v44", "1"); } catch (_) {}
    };

    const v44InitAndShowPoster = () => {
      try {
        sessionStorage.removeItem("havana_pk_poster_seen_v43");
        if (!sessionStorage.getItem("havana_pk_poster_seen_v44")) {
          window.openPkCampaignPoster();
        }
      } catch (_) {
        window.openPkCampaignPoster();
      }
      // Also probe if user uploaded a custom poster file on GitHub to hot-swap if present
      let idx = 0;
      const tryCustom = () => {
        if (idx >= PK_POSTER_CANDIDATES_V44.length) return;
        const cand = PK_POSTER_CANDIDATES_V44[idx++];
        const im = new Image();
        im.onload = () => {
          v44ResolvedPosterUrl = cand;
          const el = document.getElementById("v44PosterImgEl");
          if (el) el.src = cand;
        };
        im.onerror = tryCustom;
        im.src = cand + (cand.includes("?") ? "&" : "?") + "v=44";
      };
      tryCustom();
    };

    // Show Poster IMMEDIATELY before anything else so no legacy code can block it!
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
          <button type="button" class="v44-poster-trigger-btn" onclick="openPkCampaignPoster()">🖼️ Xem Poster Ưu Đãi</button>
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
        html = orig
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
        f"### ✅ Đồng bộ v45 — Chuyên trang Giày Dép PK 10–13/12 ({now_st})",
        f"- **👠 Tổng mẫu Giày Dép PK đang còn tồn (`≥ {MIN_TOTAL_STOCK}`):** `{len(kept_list)}` mẫu *(Đã loại bỏ toàn bộ Túi xách, Mũ & Phụ kiện khác)*",
        f"- **Chính sách:** {src_note} • Freeship từ 299K",
        "",
        "| Mã PK | Phân loại | Tên Giày Dép trên Sapo | Giá gốc | Giá hiển thị | Tổng tồn |",
        "| :--- | :--- | :--- | ---: | ---: | :---: |",
    ]
    for it in kept_list:
        tot_q = sum(sum(v["stocks"].values()) for v in (it.get("variants") or []))
        lines.append(f"| `{it.get('sku')}` | Giày dép | {it.get('name')} | {int(it.get('origPrice') or 0):,}đ | **{int(it.get('salePrice') or 0):,}đ** | {tot_q} |")
    print(f"[+] Hoan tat v45 (ONLY PK GIAY DEP): {len(kept_list)} ma Giay Dep!")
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
# === HET FILE V45 ===
