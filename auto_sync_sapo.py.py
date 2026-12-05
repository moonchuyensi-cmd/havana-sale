import os, re, sys, glob, json, shutil, datetime, concurrent.futures, subprocess, unicodedata
import urllib.error, urllib.parse, urllib.request
import zipfile as zf_mod

# ==============================================================================
# AUTO_SYNC_SAPO.PY (v43 - TUAN LE PHU KIEN PK 10-13/12: POPUP + MUA 2 TANG 1 + FREESHIP 299K)
# Go sach ma cu (BF + ATH) • Lay toan bo PK tren Sapo voi gia Sapo + Thanh loc PK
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

function classifyPkSub(name, sub) {
  const h = (String(sub || "") + " " + String(name || "")).toLowerCase();
  if (/(giày|dép|guốc|sandal|sục|boot|bốt|cao gót|búp bê|sneaker|loafer|mary jane|oxford)/i.test(h)) return ["PK_GIAY_DEP", "Giày dép"];
  if (/(túi|\bví\b|balo|ba lô|clutch|tote|đeo chéo|kẹp nách|cầm tay|cardholder)/i.test(h)) return ["PK_TUI_XACH", "Túi xách"];
  return ["PK_PHU_KIEN", "Mũ & Phụ kiện"];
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
              const [catId, subLbl] = classifyPkSub(nm, r.subType || "");
              const built = fe.v.map(([sz, qa]) => {
                const st = {};
                whIds.forEach((w, i) => { st[w] = Number((qa && qa[i]) || 0); });
                return { size: sz || "Freesize", stocks: st };
              });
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
      const [catId, subLbl] = classifyPkSub(p.name, p.subType);
      p.category = catId;
      if (!p.subType) p.subType = subLbl;
      p.variants = filterVars(p.variants);
      return p.salePrice > 0 && p.variants.length > 0 && calcTot(p) >= MIN_TOTAL_STOCK;
    });
  }
  payload.sync_source = "v42_only_pk_sapo";
  return new Response(JSON.stringify(payload), {
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store, max-age=0" }
  });
}
"""

V43_INDEX_JS_ADDON = r"""/* === v43: HAVANA PK LAUNCH UX/UI — MINT PALETTE + POPUP POSTER + BUY 2 GET 1 ENGINE + FREESHIP 299K === */
    const MIN_STOCK_V43 = 1;
    const FREESHIP_THRESHOLD_V43 = 299000;
    const HAVANA_PK_LOGO_URI = "data:image/webp;base64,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";
    const PK_POSTER_CANDIDATES_V43 = [
      "./images/poster_pk.jpg",
      "./images/poster_pk.png",
      "./images/poster_pk.webp",
      "./poster_pk.jpg",
      "./poster_pk.png"
    ];
    const PK_CATEGORY_DEFS_V43 = [
      { id: "PK_TUI_XACH", vi: "👜 Túi xách", en: "👜 Bags" },
      { id: "PK_GIAY_DEP", vi: "👠 Giày dép", en: "👠 Footwear" },
      { id: "PK_PHU_KIEN", vi: "🧢 Mũ & Phụ kiện", en: "🧢 Hats & Accessories" }
    ];
    const BILL_NOTE_VI_V43 = "📌 Lưu ý: Chương trình Tuần Lễ Phụ Kiện (Mua 2 Tặng 1 • 4 Tặng 2 • 6 Tặng 3 & Freeship đơn từ 299K) áp dụng Toàn Hệ Thống từ 10–13/12. Số lượng mỗi mẫu có hạn nên có thể lệch nhẹ so với tồn thực tế, mong quý khách thông cảm ạ!";
    const BILL_NOTE_EN_V43 = "📌 Note: Accessories Week (Buy 2 Get 1 • 4 Get 2 • 6 Get 3 & Free Shipping from 299K) applies system-wide Dec 10–13. Limited stock may slightly vary.";
    let v43SyncBusy = false;
    let v43ResolvedPosterUrl = "";

    if (location.hash || location.search.toLowerCase().includes("tab=")) {
      try { history.replaceState(null, "", location.pathname); } catch (_) {}
    }

    if (!document.getElementById("v43PkLaunchStyle")) {
      ["v37CleanUiStyle", "v38CleanUiStyle", "v39CleanUiStyle", "v41AthOnlyStyle", "v42PkOnlyStyle"].forEach((id) => document.getElementById(id)?.remove());
      const st = document.createElement("style");
      st.id = "v43PkLaunchStyle";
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
        #mainCatalogTabs, #v37CountdownBadge, #v38CountdownBadge, #v39CountdownBadge { display: none !important; }

        .v43-brand-logo-img {
          width: 46px; height: 46px; border-radius: 50%; object-fit: cover;
          box-shadow: 0 4px 12px rgba(59, 155, 150, 0.28);
          border: 2px solid #F5F5E8; flex-shrink: 0; background: #8AD2D1;
        }

        /* Hero Promo Strip & Interactive Progress Tracker */
        .v43-promo-banner {
          margin: 12px 0 12px; padding: 14px 16px; border-radius: 20px;
          background: linear-gradient(135deg, #E6F7F6 0%, #F5F5E8 58%, #E2F5F4 100%);
          border: 1.5px solid #8AD2D1;
          box-shadow: 0 10px 26px rgba(21, 94, 89, 0.08);
          display: flex; flex-direction: column; gap: 10px;
        }
        .v43-promo-top {
          display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
        }
        .v43-promo-pills {
          display: flex; align-items: center; gap: 7px; flex-wrap: wrap;
        }
        .v43-badge-main {
          background: linear-gradient(135deg, #2B8A85 0%, #155E59 100%);
          color: #F5F5E8; font-weight: 900; font-size: 12.5px; padding: 5px 12px;
          border-radius: 999px; letter-spacing: 0.02em; box-shadow: 0 4px 10px rgba(21,94,89,0.22);
        }
        .v43-badge-sub {
          background: #FFFFFF; color: #155E59; border: 1.5px solid #8AD2D1;
          font-weight: 800; font-size: 12px; padding: 4px 11px; border-radius: 999px;
        }
        .v43-badge-ship {
          background: #FEF3C7; color: #92400E; border: 1px solid #FCD34D;
          font-weight: 800; font-size: 12px; padding: 4px 11px; border-radius: 999px;
        }
        .v43-poster-trigger-btn {
          background: #FFFFFF; color: #155E59; border: 1.5px solid #3B9B96;
          border-radius: 999px; padding: 5px 12px; font-size: 12px; font-weight: 800;
          cursor: pointer; display: inline-flex; align-items: center; gap: 5px;
          transition: all 0.2s ease; box-shadow: 0 2px 8px rgba(21,94,89,0.08);
        }
        .v43-poster-trigger-btn:hover { background: #8AD2D1; color: #0D3B38; transform: translateY(-1px); }

        .v43-progress-wrap {
          background: rgba(255,255,255,0.88); border-radius: 14px; padding: 10px 13px;
          border: 1px solid rgba(138, 210, 209, 0.7);
          display: flex; flex-direction: column; gap: 7px;
        }
        .v43-prog-row {
          display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
          font-size: 13px; font-weight: 700; color: #155E59;
        }
        .v43-prog-bar-bg {
          width: 100%; height: 8px; border-radius: 999px; background: #E2E8F0; overflow: hidden;
        }
        .v43-prog-bar-fill {
          height: 100%; border-radius: 999px;
          background: linear-gradient(90deg, #8AD2D1 0%, #2B8A85 60%, #155E59 100%);
          transition: width 0.35s cubic-bezier(0.22, 1, 0.36, 1);
        }
        .v43-ship-hint {
          font-size: 12px; font-weight: 700; color: #0F766E; display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
        }

        /* Category Pills Mint Styling */
        #catFilters { display: flex !important; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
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
        #tierFilters.v43-tier-hidden { display: none !important; }

        /* Product Card Subtle PK Gift Ribbon */
        .v43-card-pk-tag {
          display: inline-flex; align-items: center; gap: 4px;
          margin-top: 4px; padding: 2px 8px; border-radius: 6px;
          background: #EEF9F8; border: 1px solid #8AD2D1;
          color: #155E59; font-size: 11px; font-weight: 800;
        }

        /* Welcome Campaign Poster Popup Modal */
        .v43-poster-backdrop {
          position: fixed; inset: 0; z-index: 99990;
          background: rgba(13, 42, 40, 0.72); backdrop-filter: blur(6px);
          display: none; align-items: center; justify-content: center; padding: 16px;
          animation: v43FadeIn 0.24s ease;
        }
        .v43-poster-backdrop.open { display: flex; }
        @keyframes v43FadeIn { from { opacity: 0; } to { opacity: 1; } }
        .v43-poster-dialog {
          position: relative; width: 100%; max-width: 430px;
          background: #F5F5E8; border-radius: 24px; overflow: hidden;
          border: 2.5px solid #8AD2D1;
          box-shadow: 0 24px 60px rgba(0, 0, 0, 0.42);
          display: flex; flex-direction: column;
          max-height: 92vh;
        }
        .v43-poster-close {
          position: absolute; top: 10px; right: 10px; z-index: 5;
          width: 34px; height: 34px; border-radius: 50%; border: none;
          background: rgba(21, 94, 89, 0.86); color: #fff; font-size: 18px; font-weight: 900;
          cursor: pointer; display: flex; align-items: center; justify-content: center;
          box-shadow: 0 4px 12px rgba(0,0,0,0.25);
        }
        .v43-poster-body {
          overflow-y: auto; flex: 1; background: #fff;
        }
        .v43-poster-img {
          width: 100%; height: auto; display: block; object-fit: contain;
        }
        .v43-poster-fallback {
          padding: 24px 20px 20px; text-align: center;
          background:
            linear-gradient(165deg, rgba(255,255,255,0.96) 0%, rgba(255,255,255,0.92) 48%, #8AD2D1 48.2%, #4BA39E 100%),
            repeating-linear-gradient(0deg, #E2E8F0 0, #E2E8F0 1px, transparent 1px, transparent 28px),
            repeating-linear-gradient(90deg, #E2E8F0 0, #E2E8F0 1px, transparent 1px, transparent 28px);
        }
        .v43-poster-cta-bar {
          padding: 12px 16px; background: #FFFFFF; border-top: 1px solid rgba(138,210,209,0.6);
          display: flex; align-items: center; justify-content: space-between; gap: 10px;
        }
        .v43-poster-cta-btn {
          width: 100%; padding: 12px 18px; border-radius: 14px; border: none;
          background: linear-gradient(135deg, #3B9B96 0%, #155E59 100%);
          color: #F5F5E8; font-size: 15px; font-weight: 900; cursor: pointer;
          box-shadow: 0 6px 18px rgba(21, 94, 89, 0.3);
        }

        /* Bill Modal Combo Summary Box */
        .v43-bill-combo-box {
          margin-top: 8px; padding: 11px 13px; border-radius: 12px;
          background: linear-gradient(135deg, #EEF9F8 0%, #F5F5E8 100%);
          border: 1.5px solid #8AD2D1; color: #155E59; font-size: 13px; line-height: 1.5;
        }

        @media (max-width: 768px) {
          .brand > div > div:last-child { flex-wrap: wrap !important; row-gap: 3px !important; }
          .brand-title { font-size: 15px !important; }
          .v43-brand-logo-img { width: 40px; height: 40px; }
          .v43-promo-banner { padding: 11px 12px; border-radius: 16px; margin: 8px 0 10px; }
          .v43-badge-main { font-size: 11.5px; padding: 4px 10px; }
          .v43-badge-sub, .v43-badge-ship { font-size: 11px; padding: 3px 9px; }
          #catFilters { flex-wrap: nowrap !important; overflow-x: auto !important; padding-bottom: 4px; -webkit-overflow-scrolling: touch; }
          #catFilters .pill-btn { flex: 0 0 auto; white-space: nowrap; }
        }
      `;
      document.head.appendChild(st);
    }

    // Format VND helper
    const v43FmtVnd = (n) => Math.max(0, Math.round(Number(n) || 0)).toLocaleString("vi-VN") + "đ";

    // Calculate Buy 2 Get 1 / 4 Get 2 / 6 Get 3 (every 3 items in cart -> 1 lowest-priced item FREE 0d!)
    const v43CalcCombo = (cartArr) => {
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
      const isFreeship = payable >= FREESHIP_THRESHOLD_V43 && totalQty > 0;
      const shipNeed = Math.max(0, FREESHIP_THRESHOLD_V43 - payable);
      const mod3 = totalQty % 3;
      const needForNextFree = mod3 === 0 ? (totalQty === 0 ? 3 : 3) : (3 - mod3);
      return {
        totalQty, rawSubtotal, freeCount, freeItems, giftDiscount,
        payable, isFreeship, shipNeed, mod3, needForNextFree
      };
    };

    try { ["havana_gh_tree_v13","havana_live_rel_v37","havana_live_rel_v38","havana_live_rel_v39","havana_live_rel_v41","havana_live_rel_v42"].forEach((k) => sessionStorage.removeItem(k)); } catch (_) {}
    if (typeof MEDIA_CACHE_VERSION !== "undefined" && MEDIA_CACHE_VERSION < 43) MEDIA_CACHE_VERSION = 43;

    const v43IsPkItem = (p) => {
      if (!p) return false;
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      return /^PK\d{1,5}$/i.test(code);
    };

    classifyProduct = function(p) {
      if (!p) return "PK_PHU_KIEN";
      const hint = (String(p.subType || "") + " " + String(p.name || "")).toLowerCase();
      if (/(giày|dép|guốc|sandal|sục|boot|bốt|cao gót|búp bê|sneaker|loafer|mary jane|oxford)/i.test(hint)) return "PK_GIAY_DEP";
      if (/(túi|\bví\b|balo|ba lô|clutch|tote|đeo chéo|kẹp nách|cầm tay|cardholder)/i.test(hint)) return "PK_TUI_XACH";
      if (p.category && ["PK_TUI_XACH", "PK_GIAY_DEP", "PK_PHU_KIEN"].includes(p.category)) return p.category;
      return "PK_PHU_KIEN";
    };

    const v43NormVarKey = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[đĐ]/g, "d").toUpperCase().replace(/[^A-Z0-9]+/g, " ").trim();
    const v43GetVarPricePair = (p, rawSize) => {
      if (!p) return null;
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      const r = SALE_RULES_MASTER && SALE_RULES_MASTER[code];
      const vp = (r && r.varPrices) || p.varPrices;
      if (!vp) return null;
      const szKey = v43NormVarKey(rawSize !== undefined ? rawSize : selectedVariantBySku[p.sku]);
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
      const pair = v43GetVarPricePair(p);
      if (pair && pair[1] > 0) return Number(pair[1]);
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      const r = SALE_RULES_MASTER && SALE_RULES_MASTER[code];
      const sp = Number((r && r.salePrice) || p.salePrice || p.origPrice || 0);
      return sp > 0 ? sp : 0;
    };

    getProductDiscountPct = function(p) {
      if (!p) return 0;
      const pair = v43GetVarPricePair(p);
      if (pair && pair[0] > pair[1] && pair[1] > 0) return Math.max(1, Math.round((1 - pair[1] / pair[0]) * 100));
      const sp = getProductSalePrice(p);
      const op = Number(p.origPrice || 0);
      return (op > sp && sp > 0) ? Math.max(1, Math.round((1 - sp / op) * 100)) : 0;
    };

    // Inject Circular Havana Accessories Logo into Header & Favicon
    const v43EnsureBrandLogo = () => {
      const brandEl = document.querySelector(".brand");
      if (brandEl && !brandEl.querySelector(".v43-brand-logo-img")) {
        const oldMark = brandEl.querySelector(".brand-logo, .logo-circle, .brand-avatar, img, svg");
        const img = document.createElement("img");
        img.className = "v43-brand-logo-img";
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

    // Welcome Poster Popup Modal
    window.openPkCampaignPoster = function() {
      let bd = document.getElementById("v43PosterModal");
      if (!bd) {
        bd = document.createElement("div");
        bd.id = "v43PosterModal";
        bd.className = "v43-poster-backdrop";
        bd.addEventListener("click", (e) => { if (e.target === bd) window.closePkCampaignPoster(); });
        document.body.appendChild(bd);
      }
      const fallbackHtml = `
        <div class="v43-poster-fallback">
          <img src="${HAVANA_PK_LOGO_URI}" alt="HAVANA" style="width:78px;height:78px;border-radius:50%;box-shadow:0 6px 18px rgba(21,94,89,.24);margin-bottom:10px;border:3px solid #fff;">
          <div style="display:inline-block;background:#2B8A85;color:#fff;font-weight:900;font-size:13px;padding:4px 14px;border-radius:6px;letter-spacing:.04em;">TUẦN LỄ PHỤ KIỆN</div>
          <div style="font-size:26px;font-weight:900;color:#155E59;margin:6px 0 6px;letter-spacing:-.01em;">TIỆC SALE ƯU ĐÃI</div>
          <div style="display:inline-block;background:#155E59;color:#F5F5E8;font-weight:800;font-size:12px;padding:4px 14px;border-radius:999px;margin-bottom:14px;">10.12 – 13.12 • ÁP DỤNG TOÀN HỆ THỐNG</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:14px;">
            <div style="background:#fff;border:2px solid #2B8A85;border-radius:16px;padding:10px 8px;box-shadow:0 6px 14px rgba(21,94,89,.1);">
              <div style="font-size:15px;font-weight:900;color:#155E59;">MUA 2 TẶNG 1</div>
              <div style="font-size:12px;font-weight:800;color:#0F766E;margin-top:2px;">4 TẶNG 2 • 6 TẶNG 3</div>
            </div>
            <div style="background:#fff;border:2px solid #2B8A85;border-radius:16px;padding:10px 8px;box-shadow:0 6px 14px rgba(21,94,89,.1);">
              <div style="font-size:15px;font-weight:900;color:#92400E;">FREESHIP</div>
              <div style="font-size:12px;font-weight:800;color:#B45309;margin-top:2px;">TỪ ĐƠN 299K</div>
            </div>
          </div>
          <div style="background:rgba(255,255,255,.92);border-radius:14px;padding:10px 12px;font-size:12.5px;font-weight:700;color:#155E59;">
            👜 Túi xách • 👠 Giày dép • 🧢 Mũ & Phụ kiện<br>
            <span style="font-weight:600;color:#0F766E;">Hệ thống tự động miễn phí 0đ món giá thấp nhất mỗi cụm 3 sản phẩm trong giỏ!</span>
          </div>
        </div>
      `;
      bd.innerHTML = `
        <div class="v43-poster-dialog" role="dialog" aria-modal="true">
          <button type="button" class="v43-poster-close" onclick="closePkCampaignPoster()" aria-label="Đóng">✕</button>
          <div class="v43-poster-body" id="v43PosterBody">
            ${v43ResolvedPosterUrl ? `<img class="v43-poster-img" src="${v43ResolvedPosterUrl}" alt="Tuần Lễ Phụ Kiện Havana 10-13/12">` : fallbackHtml}
          </div>
          <div class="v43-poster-cta-bar">
            <button type="button" class="v43-poster-cta-btn" onclick="closePkCampaignPoster()">✨ Khám phá & Chọn Phụ Kiện ngay</button>
          </div>
        </div>
      `;
      bd.classList.add("open");
    };

    window.closePkCampaignPoster = function() {
      const bd = document.getElementById("v43PosterModal");
      if (bd) bd.classList.remove("open");
      try { sessionStorage.setItem("havana_pk_poster_seen_v43", "1"); } catch (_) {}
    };

    const v43ProbeAndShowPoster = () => {
      let idx = 0;
      const tryNext = () => {
        if (idx >= PK_POSTER_CANDIDATES_V43.length) {
          try {
            if (!sessionStorage.getItem("havana_pk_poster_seen_v43")) window.openPkCampaignPoster();
          } catch (_) { window.openPkCampaignPoster(); }
          return;
        }
        const url = PK_POSTER_CANDIDATES_V43[idx++];
        const testImg = new Image();
        testImg.onload = () => {
          v43ResolvedPosterUrl = url;
          const bodyEl = document.getElementById("v43PosterBody");
          if (bodyEl) bodyEl.innerHTML = `<img class="v43-poster-img" src="${url}" alt="Tuần Lễ Phụ Kiện Havana 10-13/12">`;
          try {
            if (!sessionStorage.getItem("havana_pk_poster_seen_v43")) window.openPkCampaignPoster();
          } catch (_) { window.openPkCampaignPoster(); }
        };
        testImg.onerror = tryNext;
        testImg.src = url + "?v=43";
      };
      tryNext();
    };

    // Interactive Promo Banner + Buy 2 Get 1 Progress Bar
    const v43RenderPromoBanner = () => {
      const toolbarEl = document.querySelector("main .toolbar");
      if (!toolbarEl) return;
      let banner = document.getElementById("v43PromoBanner");
      if (!banner) {
        banner = document.createElement("div");
        banner.id = "v43PromoBanner";
        banner.className = "v43-promo-banner";
        toolbarEl.parentNode.insertBefore(banner, toolbarEl);
      }
      const st = v43CalcCombo(typeof cart !== "undefined" ? cart : []);
      const en = currentLang === "EN";
      let msgHtml = "";
      let pctFill = 0;
      if (st.totalQty === 0) {
        msgHtml = en
          ? `🎁 Pick any <strong>3 Accessories</strong> — the lowest-priced item is <strong>100% FREE (0đ)</strong>!`
          : `🎁 Chọn bất kỳ <strong>3 món Phụ Kiện</strong> — hệ thống tự động <strong>TẶNG MIỄN PHÍ 0đ</strong> 1 món!`;
        pctFill = 8;
      } else if (st.mod3 === 1) {
        const targetTier = (st.freeCount + 1) * 2 + " Tặng " + (st.freeCount + 1);
        msgHtml = en
          ? `🛍️ Selected <strong>${st.totalQty}</strong> item(s) • Add <strong>2 more</strong> to get <strong>1 FREE item</strong>!`
          : `🛍️ Đã chọn <strong>${st.totalQty} món</strong> ${st.freeCount > 0 ? `(Đã được tặng ${st.freeCount} món -${v43FmtVnd(st.giftDiscount)})` : ""} • Chọn thêm <strong>2 món</strong> để nhận mốc <strong>Mua ${targetTier}</strong>!`;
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
          ? `🎉 Unlocked <strong>${st.freeCount} FREE item(s)</strong> (Saved <strong>${v43FmtVnd(st.giftDiscount)}</strong>)! Add 3 more for Buy ${nextBuy} Get ${nextFree}.`
          : `🎉 Tuyệt vời! Đơn đã được <strong>TẶNG ${st.freeCount} MÓN MIỄN PHÍ</strong> (Giảm ngay <strong>-${v43FmtVnd(st.giftDiscount)}</strong>)! Chọn thêm để nhận mốc Mua ${nextBuy} Tặng ${nextFree}.`;
        pctFill = 100;
      }

      const shipHtml = st.totalQty === 0
        ? (en ? `🚚 Free Shipping nationwide on orders from 299.000đ` : `🚚 <strong>FREESHIP</strong> cho mọi đơn hàng thanh toán từ <strong>299.000đ</strong>`)
        : (st.isFreeship
            ? (en ? `✅ Unlocked <strong>FREE SHIPPING</strong> (Order ≥ 299K)!` : `✅ Đơn hàng đã đủ điều kiện <strong>FREESHIP</strong> (từ 299K)!`)
            : (en ? `🚚 Add <strong>${v43FmtVnd(st.shipNeed)}</strong> more for <strong>FREE SHIPPING</strong>` : `🚚 Mua thêm <strong>${v43FmtVnd(st.shipNeed)}</strong> nữa để được <strong>FREESHIP</strong> (đơn từ 299K)`));

      banner.innerHTML = `
        <div class="v43-promo-top">
          <div class="v43-promo-pills">
            <span class="v43-badge-main">🎁 MUA 2 TẶNG 1 • 4 TẶNG 2 • 6 TẶNG 3</span>
            <span class="v43-badge-sub">📅 10.12 – 13.12 • Toàn hệ thống</span>
            <span class="v43-badge-ship">🚚 Freeship từ 299K</span>
          </div>
          <button type="button" class="v43-poster-trigger-btn" onclick="openPkCampaignPoster()">🖼️ Xem Poster Ưu Đãi</button>
        </div>
        <div class="v43-progress-wrap">
          <div class="v43-prog-row"><span>${msgHtml}</span></div>
          <div class="v43-prog-bar-bg"><div class="v43-prog-bar-fill" style="width:${pctFill}%"></div></div>
          <div class="v43-ship-hint"><span>${shipHtml}</span><span>Tạm tính sau ưu đãi: <strong>${v43FmtVnd(st.payable)}</strong></span></div>
        </div>
      `;
    };

    const v43ApplyBranding = () => {
      v43EnsureBrandLogo();
      ["mainCatalogTabs", "v37CountdownBadge", "v38CountdownBadge", "v39CountdownBadge"].forEach((id) => document.getElementById(id)?.remove());
      const en = currentLang === "EN";
      const mainT = document.getElementById("mainBrandTitle"), subT = document.getElementById("subBrandText");
      const badgeEl = document.querySelector("#billModal .bill-head-badge"), titleEl = document.getElementById("billModalTitle");
      const openBtn = document.getElementById("openBillBtn"), noteInp = document.getElementById("custNoteInput");
      const searchEl = document.getElementById("searchInput");

      if (mainT) mainT.textContent = en ? "👜 HAVANA ACCESSORIES WEEK" : "👜 TUẦN LỄ PHỤ KIỆN HAVANA";
      if (subT) subT.textContent = en ? "(10–13/12 • Buy 2 Get 1 • Free Shipping 299K+)" : "(10–13/12 • Toàn hệ thống • Mua 2 Tặng 1)";
      if (badgeEl) badgeEl.textContent = en ? "HAVANA • ACCESSORIES WEEK (10–13/12)" : "HAVANA • TUẦN LỄ PHỤ KIỆN (10–13/12 • TOÀN HỆ THỐNG)";
      if (titleEl) titleEl.textContent = en ? "Provisional Order Slip" : "Phiếu Lên Đơn Tạm";
      if (openBtn) openBtn.textContent = en ? "Review Gift & Send Zalo" : "Xem Quà Tặng & Gửi Zalo";
      if (noteInp) noteInp.placeholder = en ? "Shipping address & phone number (or store pickup note)..." : " SĐT + Địa chỉ nhận ship (hoặc ghi chú ghé cửa hàng)...";
      if (searchEl) {
        const compact = window.innerWidth <= 768;
        searchEl.placeholder = en
          ? (compact ? "Search PK SKU, bag, shoes..." : "Search PK SKU (e.g. PK1032, PK999) or bag, ballet flats, sandals, hat...")
          : (compact ? "Tìm mã PK, giày búp bê, túi, mũ..." : "Tìm nhanh mã Phụ Kiện (VD: PK1032, PK999, PK893...) hoặc giày, dép, túi xách, mũ...");
      }
      document.title = "HAVANA — Tuần Lễ Phụ Kiện 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)";
      v43RenderPromoBanner();
    };

    const _preV43BuildCard = buildCardInnerHtml;
    buildCardInnerHtml = function(p, idxInList) {
      const pair = v43GetVarPricePair(p);
      const pView = (pair && pair[1] > 0)
        ? Object.assign({}, p, {
            origPrice: Math.max(pair[0], pair[1]),
            salePrice: pair[1],
            discountPct: pair[0] > pair[1] ? Math.max(1, Math.round((1 - pair[1] / pair[0]) * 100)) : 0
          })
        : p;
      let html = _preV43BuildCard(pView, idxInList);
      const finalPrice = getProductSalePrice(pView);
      if (!(Number(pView.origPrice) > finalPrice)) {
        html = html.replace(/<span class="discount-badge">[^<]*<\/span>/, "");
        html = html.replace(/<span class="price-orig">[^<]*<\/span>/, "");
        html = html.replace(/<span class="save-tag">[^<]*<\/span>/, `<span class="v43-card-pk-tag">🎁 Mua 2 Tặng 1</span>`);
      }
      return html;
    };

    renderDynamicCategoryBar = function() {
      const wrap = document.getElementById("catFilters");
      if (!wrap) return;
      wrap.style.display = "flex";
      const basePool = (PRODUCTS || []).filter((p) => v43IsPkItem(p) && (!onlyInStock || getProductTotal(p) >= MIN_STOCK_V43));
      const counts = { PK_TUI_XACH: 0, PK_GIAY_DEP: 0, PK_PHU_KIEN: 0 };
      basePool.forEach((p) => {
        const cid = classifyProduct(p);
        counts[cid] = (counts[cid] || 0) + 1;
      });
      if (currentCategory !== "ALL" && !["PK_TUI_XACH", "PK_GIAY_DEP", "PK_PHU_KIEN"].includes(currentCategory)) {
        currentCategory = "ALL";
      }
      const allLabel = currentLang === "EN" ? "✨ All PK" : "✨ Tất cả Phụ kiện";
      let html = `<button type="button" class="pill-btn ${currentCategory === "ALL" ? "active" : ""}" onclick="setCategory('ALL')">${allLabel}<span class="cat-count-chip">${basePool.length}</span></button>`;
      html += PK_CATEGORY_DEFS_V43.map((d) => {
        const lbl = currentLang === "EN" ? d.en : d.vi;
        const cnt = counts[d.id] || 0;
        return `<button type="button" class="pill-btn ${currentCategory === d.id ? "active" : ""}" onclick="setCategory('${d.id}')">${lbl}<span class="cat-count-chip">${cnt}</span></button>`;
      }).join("");
      wrap.innerHTML = html;
    };

    renderDynamicPriceTierBar = function() {
      const wrap = document.getElementById("tierFilters");
      if (wrap) {
        currentPriceTier = "ALL";
        wrap.className = "filter-group v43-tier-hidden";
        wrap.innerHTML = "";
      }
    };

    // Override Sticky Cart Bar with Live Buy 2 Get 1 + Freeship 299K calculation!
    const _preV43CartBar = updateCartBar;
    updateCartBar = function() {
      _preV43CartBar();
      const st = v43CalcCombo(cart);
      const sumTitle = document.getElementById("cartSummaryTitle");
      const sumSub = document.getElementById("cartSummarySub");
      if (sumTitle && st.totalQty > 0) {
        const shipTag = st.isFreeship ? " • 🚚 FREESHIP" : "";
        sumTitle.textContent = currentLang === "EN"
          ? `Order: ${st.totalQty} items • Pay ${v43FmtVnd(st.payable)}${shipTag}`
          : `Đơn tạm: ${st.totalQty} món • Thanh toán ${v43FmtVnd(st.payable)}${shipTag}`;
      }
      if (sumSub && st.totalQty > 0) {
        if (st.mod3 === 2) {
          sumSub.innerHTML = `🔥 <strong style="color:#fde047;">Chọn thêm 1 món nữa để được TẶNG MIỄN PHÍ 0đ!</strong>`;
        } else if (st.freeCount > 0) {
          sumSub.innerHTML = `🎁 Đã tặng <strong>${st.freeCount} món 0đ</strong> (-${v43FmtVnd(st.giftDiscount)}) ${st.isFreeship ? "• Đã được Freeship" : `• Thêm ${v43FmtVnd(st.shipNeed)} để Freeship`}`;
        } else {
          sumSub.innerHTML = `🛍️ Chọn thêm <strong>${3 - st.mod3} món</strong> để mở khóa <strong>Mua 2 Tặng 1</strong>!`;
        }
      }
      v43ApplyBranding();
    };

    // Override Bill Modal with full Combo Breakdown
    const _preV43RenderBill = renderBillModal;
    renderBillModal = function() {
      _preV43RenderBill();
      v43ApplyBranding();
      const st = v43CalcCombo(cart);
      const sumEl = document.getElementById("billSummaryBox");
      if (sumEl) {
        const freeNames = st.freeItems.map((u) => `${u.sku} (${u.size})`).join(", ");
        let comboHtml = `
          <div style="display:flex;justify-content:space-between;margin-bottom:4px;">
            <span>Tổng giá trị (${st.totalQty} sản phẩm):</span>
            <strong>${v43FmtVnd(st.rawSubtotal)}</strong>
          </div>
        `;
        if (st.freeCount > 0) {
          comboHtml += `
            <div style="display:flex;justify-content:space-between;color:#be123c;margin-bottom:4px;">
              <span>🎁 Ưu đãi Mua ${st.freeCount * 2} Tặng ${st.freeCount} (${freeNames}):</span>
              <strong>-${v43FmtVnd(st.giftDiscount)}</strong>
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
            <strong>${st.isFreeship ? "MIỄN PHÍ SHIP (0đ)" : `Còn thiếu ${v43FmtVnd(st.shipNeed)} để Freeship`}</strong>
          </div>
          <div style="display:flex;justify-content:space-between;padding-top:6px;border-top:1.5px dashed #8AD2D1;font-size:15px;color:#155E59;">
            <strong>💰 TỔNG THANH TOÁN:</strong>
            <strong style="color:#be123c;font-size:16.5px;">${v43FmtVnd(st.payable)}</strong>
          </div>
        `;
        sumEl.innerHTML = `
          <div class="v43-bill-combo-box">${comboHtml}</div>
          <div class="bill-stock-disclaimer" style="margin-top:8px;padding:9px 12px;border-radius:11px;background:#fffbeb;border:1px dashed #f59e0b;color:#92400e;font-size:12.5px;line-height:1.45;font-weight:600;">
            ${currentLang === "EN" ? BILL_NOTE_EN_V43 : BILL_NOTE_VI_V43}
          </div>
        `;
      }
    };

    // Clean, accurate Zalo Copy Order Text with Combo & Freeship calculation
    buildFormattedBillText = function() {
      const st = v43CalcCombo(cart);
      const noteVal = (document.getElementById("custNoteInput")?.value || "").trim();
      const lines = [
        "🧾 PHIẾU LÊN ĐƠN TẠM — TUẦN LỄ PHỤ KIỆN HAVANA (10–13/12)",
        "🎁 Ưu đãi: Mua 2 Tặng 1 • 4 Tặng 2 • 6 Tặng 3 | Freeship từ 299K",
        "--------------------------"
      ];
      (cart || []).forEach((c, idx) => {
        const lineSub = Number(c.finalPrice || 0) * Number(c.qty || 1);
        lines.push(`${idx + 1}. [${c.sku}] ${c.name || ""} — Phân loại: ${c.size} × ${c.qty} = ${v43FmtVnd(lineSub)}`);
      });
      lines.push("--------------------------");
      lines.push(`• Tổng cộng (${st.totalQty} món): ${v43FmtVnd(st.rawSubtotal)}`);
      if (st.freeCount > 0) {
        const fList = st.freeItems.map((u) => `${u.sku} (${u.size}: -${v43FmtVnd(u.price)})`).join(", ");
        lines.push(`• 🎁 Quà tặng Combo (${st.freeCount} món 0đ): -${v43FmtVnd(st.giftDiscount)} [${fList}]`);
      }
      lines.push(`• 🚚 Phí ship: ${st.isFreeship ? "FREESHIP (Đơn ≥ 299K)" : "Theo biểu phí (Chưa đạt 299K)"}`);
      lines.push(`👉 TỔNG THANH TOÁN: ${v43FmtVnd(st.payable)}`);
      if (noteVal) lines.push(`📍 Thông tin nhận hàng: ${noteVal}`);
      lines.push("--------------------------");
      lines.push(currentLang === "EN" ? BILL_NOTE_EN_V43 : BILL_NOTE_VI_V43);
      return lines.join("\n");
    };

    // Canvas PNG Bill Export Patch: Ensure exported PNG reflects Combo payable total & Havana PK title
    if (typeof CanvasRenderingContext2D !== "undefined" && !CanvasRenderingContext2D.prototype._v43Patched) {
      const _origFillText = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(text, x, y, maxWidth) {
        let s = String(text ?? "");
        if (/black\s*friday|xả\s*ngày\s*cuối|áo\s*thun\s*(mới\s*)?ath/i.test(s)) {
          s = s.replace(/xả\s*ngày\s*cuối|sale\s*black\s*friday|black\s*friday|áo\s*thun\s*(mới\s*)?ath/gi, "TUẦN LỄ PHỤ KIỆN HAVANA (10–13/12)");
        }
        const st = v43CalcCombo(typeof cart !== "undefined" ? cart : []);
        if (st.freeCount > 0 && s.includes(v43FmtVnd(st.rawSubtotal)) && /tổng|thanh toán|total/i.test(s)) {
          s = `${v43FmtVnd(st.payable)} (Đã tặng ${st.freeCount} món -${v43FmtVnd(st.giftDiscount)}${st.isFreeship ? " • Freeship" : ""})`;
        }
        return maxWidth !== undefined ? _origFillText.call(this, s, x, y, maxWidth) : _origFillText.call(this, s, x, y);
      };
      CanvasRenderingContext2D.prototype._v43Patched = true;
    }

    const v43CleanRules = (rm) => {
      if (!rm || typeof rm !== "object") return;
      Object.keys(rm).forEach((k) => {
        if (!/^PK\d{1,5}$/i.test(k) || EXCLUDED_SKUS.has(k.toUpperCase())) {
          delete rm[k];
        } else if (rm[k] && typeof rm[k] === "object") {
          rm[k].section = "PK";
        }
      });
    };

    const v43Vars = (arr) => {
      if (!Array.isArray(arr)) return [];
      const ord = [], mp = {};
      arr.forEach((v) => {
        if (!v) return;
        const sz = String(v.size || "Freesize").trim() || "Freesize";
        if (!mp[sz]) { ord.push(sz); mp[sz] = {}; }
        Object.entries(v.stocks || {}).forEach(([w, q]) => { mp[sz][w] = (mp[sz][w] || 0) + Math.max(0, Number(q) || 0); });
      });
      return ord.filter((sz) => Object.values(mp[sz]).reduce((a, b) => a + b, 0) >= MIN_STOCK_V43).map((sz) => ({ size: sz, stocks: mp[sz] }));
    };

    const v43Sanitize = (list) => {
      if (!Array.isArray(list)) return [];
      const out = [];
      list.forEach((p) => {
        if (!p || !v43IsPkItem(p)) return;
        const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
        if (!code || (typeof EXCLUDED_SKUS !== "undefined" && EXCLUDED_SKUS.has && EXCLUDED_SKUS.has(code))) return;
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
        p.variants = v43Vars(p.variants);
        const tot = p.variants.reduce((s, v) => s + Object.values(v.stocks || {}).reduce((a, b) => a + b, 0), 0);
        if (Number(p.salePrice) > 0 && p.variants.length > 0 && tot >= MIN_STOCK_V43) out.push(p);
      });
      return out;
    };

    ensureDefaultSelectedSizes = function() {
      if (!Array.isArray(PRODUCTS)) return;
      PRODUCTS.forEach((p) => {
        if (!p.variants || !p.variants.length) { delete selectedVariantBySku[p.sku]; return; }
        const cur = p.variants.find((v) => v.size === selectedVariantBySku[p.sku]);
        if (!cur || getVariantTotal(cur) < MIN_STOCK_V43) selectedVariantBySku[p.sku] = p.variants[0].size;
      });
    };

    mergeAndApplySaleRules = function(liveList, rulesObj) {
      v43CleanRules(SALE_RULES_MASTER);
      if (rulesObj && typeof rulesObj === "object") {
        v43CleanRules(rulesObj);
        Object.assign(SALE_RULES_MASTER, rulesObj);
      }
      return v43Sanitize(Array.isArray(liveList) ? liveList : []);
    };

    const v43Enforce = () => {
      v43CleanRules(SALE_RULES_MASTER);
      if (Array.isArray(BASELINE_PRODUCTS)) BASELINE_PRODUCTS = v43Sanitize(BASELINE_PRODUCTS);
      if (Array.isArray(PRODUCTS)) PRODUCTS = v43Sanitize(PRODUCTS);
      ensureDefaultSelectedSizes();
      v43ApplyBranding();
      const stTxt = document.getElementById("onlyInStockText");
      if (stTxt) stTxt.textContent = currentLang === "VI" ? "Còn tồn" : "In Stock";
      if (Array.isArray(cart) && cart.length) {
        let adj = false;
        cart = cart.filter((c) => {
          const mp = (PRODUCTS || []).find((x) => x.sku === c.sku);
          if (!mp) { adj = true; return false; }
          const vpPair = v43GetVarPricePair(mp, c.size);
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
          if (mx < MIN_STOCK_V43) { adj = true; return false; }
          if (c.qty > mx) { c.qty = mx; adj = true; }
          return true;
        });
        if (adj) { persistCart(); _preV43CartBar(); }
      }
    };

    renderCatalog = function() {
      if (typeof purgeExcludedSkusEverywhere === "function") purgeExcludedSkusEverywhere();
      v43Enforce();
      syncMobileGridClass();
      renderDynamicCategoryBar();
      renderDynamicPriceTierBar();
      stripSapoImagesFromProducts(PRODUCTS);
      updateAdminMediaStats();

      const q = (document.getElementById("searchInput")?.value || "").trim().toLowerCase();
      const grid = document.getElementById("productGrid");
      const sentinel = document.getElementById("scrollSentinel");

      filteredProductsCache = PRODUCTS.filter((p) => {
        if (!v43IsPkItem(p)) return false;
        if (document.body.classList.contains("is-admin")) {
          if (adminMediaFilter === "MISSING" && hasCustomProductMedia(p)) return false;
          if (adminMediaFilter === "HAS_MEDIA" && !hasCustomProductMedia(p)) return false;
        }
        if (currentCategory !== "ALL" && classifyProduct(p) !== currentCategory) return false;
        if (q && !p.sku.toLowerCase().includes(q) && !p.name.toLowerCase().includes(q)) return false;
        if (onlyInStock && getProductTotal(p) < MIN_STOCK_V43) return false;
        return true;
      });

      const badgeCnt = document.getElementById("countResultBadge");
      if (badgeCnt) {
        badgeCnt.textContent = currentLang === "EN" ? `${filteredProductsCache.length} items` : `${filteredProductsCache.length} mẫu`;
      }

      if (!filteredProductsCache.length) {
        grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:48px;color:var(--text-muted);">Không tìm thấy mẫu Phụ Kiện (PK) nào khớp bộ lọc hiện tại.</div>`;
        if (sentinel) sentinel.textContent = "";
        return;
      }

      grid.innerHTML = "";
      renderedCount = 0;
      appendNextBatch();
      ensureScrollObserver();
    };

    const _preV43Lang = setLang;
    setLang = function(l) { _preV43Lang(l); v43Enforce(); renderCatalog(); if (document.getElementById("billModal")?.classList.contains("open")) renderBillModal(); };

    refreshLiveSapoStock = async function(silent = true) {
      if (v43SyncBusy) return false;
      v43SyncBusy = true;
      const timeEl = document.getElementById("liveSyncTimeText"), badgeEl = document.getElementById("liveSyncBadge");
      const dotEl = badgeEl ? badgeEl.querySelector(".live-sync-dot") : null;
      try {
        let data = null;
        try {
          const sr = await fetch("./sale_rules.json?t=" + Date.now(), { cache: "no-store" });
          if (sr.ok) {
            const rr = await sr.json();
            if (rr && typeof rr === "object") {
              v43CleanRules(rr);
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
          const cleanLive = v43Sanitize(data.products);
          stripSapoImagesFromProducts(cleanLive);
          PRODUCTS = mergeAndApplySaleRules(cleanLive, SALE_RULES_MASTER);
          v43Enforce();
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
      } catch (_) {} finally { v43SyncBusy = false; }
      return false;
    };

    window.addEventListener("resize", v43ApplyBranding, { passive: true });
    v43Enforce();
    renderCatalog();
    updateCartBar();
    setTimeout(v43ApplyBranding, 10);
    setTimeout(v43ProbeAndShowPoster, 180);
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

def classify_pk_item(code, pname, sub_type=""):
    up = str(code or "").upper()
    known = PK_KNOWN_SUBTYPES.get(up, "")
    hint = f"{known} {norm_nfc(sub_type)} {norm_nfc(pname)}".lower()
    if re.search(r"(giày|dép|guốc|sandal|sục|boot|bốt|cao gót|búp bê|sneaker|loafer|mary jane|oxford)", hint):
        return "PK_GIAY_DEP", "Giày dép"
    if re.search(r"(túi|\bví\b|balo|ba lô|clutch|tote|đeo chéo|kẹp nách|cầm tay|cardholder)", hint):
        return "PK_TUI_XACH", "Túi xách"
    return "PK_PHU_KIEN", "Mũ & Phụ kiện"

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
            if not fn.startswith(".") and fn.lower() not in ("keep.txt", "readme.md") and "poster_pk" not in fn.lower():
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

def upgrade_repo_files_v42():
    os.makedirs(os.path.join("functions", "api"), exist_ok=True)
    sjs_path = os.path.join("functions", "api", "stock.js")
    old_js = open(sjs_path, "r", encoding="utf-8").read() if os.path.exists(sjs_path) else ""
    if old_js.strip() != CF_STOCK_JS_V42.strip():
        with open(sjs_path, "w", encoding="utf-8") as f: f.write(CF_STOCK_JS_V42)

    if os.path.exists("index.html"):
        with open("index.html", "r", encoding="utf-8") as f: orig = f.read()
        html = orig
        html = re.sub(r'(<title>)[^<]*(</title>)', r'\1HAVANA — Tuần Lễ Phụ Kiện 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)\2', html, count=1)
        html = re.sub(r'(<meta\s+[^>]*content=")[^"]*(?:Black\s*Friday|Áo\s*Thun\s*Nữ\s*ATH)[^"]*(")', r'\1HAVANA — Tuần Lễ Phụ Kiện 10–13/12 (Mua 2 Tặng 1 • Freeship 299K)\2', html, flags=re.I)
        html = re.sub(r'(<div class="brand-title" id="mainBrandTitle">)[^<]*(</div>)', r'\1👜 TUẦN LỄ PHỤ KIỆN HAVANA\2', html, count=1)
        html = re.sub(r'(<span id="subBrandText">)[^<]*(</span>)', r'\1(10–13/12 • Toàn hệ thống • Mua 2 Tặng 1)\2', html, count=1)
        html = re.sub(r'(<span class="bill-head-badge">)[^<]*(</span>)', r'\1HAVANA • CHƯƠNG TRÌNH PHỤ KIỆN (10–13/12)\2', html, count=1)
        html = re.sub(r'(<h2 id="billModalTitle"[^>]*>)[^<]*(</h2>)', r'\1Phiếu Lên Đơn Tạm\2', html, count=1)
        html = re.sub(r'(<input type="text" class="bill-input" id="custNoteInput" placeholder=")[^"]*(")', r'\1Địa chỉ nhận ship &amp; Ghi chú đơn hàng...\2', html, count=1)
        html = html.replace('📋 Sao chép nội dung Bill', '📋 Sao chép Đơn tạm').replace('🖼️ Tải ảnh Bill gửi Zalo', '🖼️ Tải ảnh Đơn tạm gửi Zalo')
        end_m = html.rfind("/* [BLOCK:APP_LOGIC_END] */")
        if end_m != -1:
            markers = tuple(f"/* === v{i}:" for i in range(22, 46))
            valid = [p for p in (html.find(k, 0, end_m) for k in markers) if p != -1]
            cut_at = min(valid) if valid else end_m
            html = html[:cut_at].rstrip() + "\n\n    " + V43_INDEX_JS_ADDON.strip() + "\n    /* [BLOCK:APP_LOGIC_END] */" + html[end_m + len("/* [BLOCK:APP_LOGIC_END] */"):]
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
        if not c.startswith("PK") or c in EXCLUDED_SKUS: continue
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
    cat_cnt = {"PK_TUI_XACH": 0, "PK_GIAY_DEP": 0, "PK_PHU_KIEN": 0}
    for it in kept_list:
        cid = it.get("category") or "PK_PHU_KIEN"
        cat_cnt[cid] = cat_cnt.get(cid, 0) + 1
    src_note = f"File giảm giá: `{', '.join(used_xlsx)}`" if used_xlsx else (f"Giảm chung `{COMMON_PK_DISCOUNT_PCT}%` trên giá Sapo" if COMMON_PK_DISCOUNT_PCT > 0 else "Giá niêm yết trực tiếp từ Sapo (chưa áp file giảm giá)")
    lines = [
        f"### ✅ Đồng bộ v42 — Chuyên trang Phụ Kiện PK 10–13/12 ({now_st})",
        f"- **👜 Tổng mẫu PK đang còn tồn (`≥ {MIN_TOTAL_STOCK}`):** `{len(kept_list)}` mẫu *(Đã gỡ sạch toàn bộ mã cũ)*",
        f"- **Phân loại tự động:** 👜 Túi xách: `{cat_cnt['PK_TUI_XACH']}` • 👠 Giày dép: `{cat_cnt['PK_GIAY_DEP']}` • 🧢 Mũ & Phụ kiện: `{cat_cnt['PK_PHU_KIEN']}`",
        f"- **Nguồn giá:** {src_note}",
        "",
        "| Mã PK | Phân loại | Tên sản phẩm trên Sapo | Giá gốc | Giá hiển thị | Tổng tồn |",
        "| :--- | :--- | :--- | ---: | ---: | :---: |",
    ]
    for it in kept_list:
        tot_q = sum(sum(v["stocks"].values()) for v in (it.get("variants") or []))
        lines.append(f"| `{it.get('sku')}` | {it.get('subType')} | {it.get('name')} | {int(it.get('origPrice') or 0):,}đ | **{int(it.get('salePrice') or 0):,}đ** | {tot_q} |")
    print(f"[+] Hoan tat v42 (ONLY PK SAPO): {len(kept_list)} ma PK (Tui={cat_cnt['PK_TUI_XACH']}, Giay={cat_cnt['PK_GIAY_DEP']}, Mu&PK={cat_cnt['PK_PHU_KIEN']})!")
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
            cat_id, sub_lbl = classify_pk_item(c, ep.get("name") or "", ep.get("subType") or "")
            ep.update({"section": "PK", "category": cat_id, "subType": sub_lbl, "origPrice": op, "salePrice": sp, "discountPct": dp})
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
        cat_id, sub_lbl = classify_pk_item(base, pname, sub_hint)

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
# === HET FILE V43 ===
