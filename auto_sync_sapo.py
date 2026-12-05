import os, re, sys, glob, json, shutil, datetime, concurrent.futures, subprocess, unicodedata
import urllib.error, urllib.parse, urllib.request
import zipfile as zf_mod

# ==============================================================================
# AUTO_SYNC_SAPO.PY (v42 - CHUYEN DOI TOAN BO LINK SANG PHU KIEN PK 10-13/12)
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

V42_INDEX_JS_ADDON = r"""/* === v42: ONLY PK ACCESSORIES (10-13/12) + PK SUB-CATEGORY FILTER BAR === */
    const MIN_STOCK_V42 = 1;
    const PK_CATEGORY_DEFS_V42 = [
      { id: "PK_TUI_XACH", vi: "👜 Túi xách", en: "👜 Bags" },
      { id: "PK_GIAY_DEP", vi: "👠 Giày dép", en: "👠 Footwear" },
      { id: "PK_PHU_KIEN", vi: "🧢 Mũ & Phụ kiện", en: "🧢 Hats & Accessories" }
    ];
    const BILL_NOTE_VI_V42 = "📌 Lưu ý: Chương trình Phụ Kiện (PK) diễn ra từ 10–13/12. Số lượng mỗi mẫu có hạn nên có thể lệch nhẹ so với tồn thực tế, mong quý khách hàng thông cảm ạ!";
    const BILL_NOTE_EN_V42 = "📌 Note: Accessories (PK) campaign runs Dec 10–13. Limited stock per item may slightly differ from actual inventory.";
    let v42SyncBusy = false;

    if (location.hash || location.search.toLowerCase().includes("tab=")) {
      try { history.replaceState(null, "", location.pathname); } catch (_) {}
    }

    if (!document.getElementById("v42PkOnlyStyle")) {
      ["v37CleanUiStyle", "v38CleanUiStyle", "v39CleanUiStyle", "v41AthOnlyStyle"].forEach((id) => document.getElementById(id)?.remove());
      const st = document.createElement("style");
      st.id = "v42PkOnlyStyle";
      st.textContent = `
        #mainBrandTitle{color:var(--havana-teal-dark,#165954)!important;font-weight:800!important}
        #subBrandText{color:#be123c!important;font-weight:700!important}
        #mainCatalogTabs,#v37CountdownBadge,#v38CountdownBadge,#v39CountdownBadge{display:none!important}
        #catFilters{display:flex!important;flex-wrap:wrap;gap:8px;margin-top:8px}
        #tierFilters.v42-tier-hidden{display:none!important}
        #tierFilters.v42-tier-compact{display:inline-flex!important;flex:0 0 auto!important;width:auto!important;order:2!important;padding:0!important}
        .v42-price-select{appearance:none;-webkit-appearance:none;height:39px;padding:0 32px 0 12px;border-radius:12px;border:1.5px solid rgba(36,124,118,.28);background:#fff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%23165954' stroke-width='2.6' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpolyline points='6 9 12 15 18 9'/%3E%3C/svg%3E") no-repeat right 10px center;color:var(--havana-teal-dark);font-size:13px;font-weight:800;cursor:pointer;outline:none;font-variant-numeric:tabular-nums}
        @media(max-width:768px){
          .brand>div>div:last-child{flex-wrap:wrap!important;row-gap:3px!important}
          .brand-title{font-size:15px!important}
          #catFilters{flex-wrap:nowrap!important;overflow-x:auto!important;padding-bottom:4px;-webkit-overflow-scrolling:touch}
          #catFilters .pill-btn{flex:0 0 auto;white-space:nowrap}
        }
      `;
      document.head.appendChild(st);
    }

    if (typeof CanvasRenderingContext2D !== "undefined" && !CanvasRenderingContext2D.prototype._v42Patched) {
      const _origFillText = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(text, x, y, maxWidth) {
        let s = String(text ?? "");
        if (/black\s*friday|xả\s*ngày\s*cuối|áo\s*thun\s*(mới\s*)?ath/i.test(s)) {
          s = s.replace(/xả\s*ngày\s*cuối/gi, "PHỤ KIỆN HAVANA (10–13/12)")
               .replace(/sale\s*black\s*friday/gi, "PHỤ KIỆN HAVANA (10–13/12)")
               .replace(/black\s*friday/gi, "PHỤ KIỆN PK")
               .replace(/áo\s*thun\s*(mới\s*)?ath/gi, "PHỤ KIỆN PK");
        }
        return maxWidth !== undefined ? _origFillText.call(this, s, x, y, maxWidth) : _origFillText.call(this, s, x, y);
      };
      CanvasRenderingContext2D.prototype._v42Patched = true;
    }

    try { ["havana_gh_tree_v13","havana_live_rel_v37","havana_live_rel_v38","havana_live_rel_v39","havana_live_rel_v41"].forEach((k) => sessionStorage.removeItem(k)); } catch (_) {}
    if (typeof MEDIA_CACHE_VERSION !== "undefined" && MEDIA_CACHE_VERSION < 42) MEDIA_CACHE_VERSION = 42;

    const v42IsPkItem = (p) => {
      if (!p) return false;
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      return /^PK\d{1,5}$/i.test(code);
    };

    classifyProduct = function(p) {
      if (!p) return "PK_PHU_KIEN";
      if (p.category && ["PK_TUI_XACH", "PK_GIAY_DEP", "PK_PHU_KIEN"].includes(p.category)) {
        const hCheck = (String(p.subType || "") + " " + String(p.name || "")).toLowerCase();
        if (/(giày|dép|guốc|sandal|sục|boot|bốt|cao gót|búp bê|sneaker|loafer|mary jane|oxford)/i.test(hCheck)) return "PK_GIAY_DEP";
        if (/(túi|\bví\b|balo|ba lô|clutch|tote|đeo chéo|kẹp nách|cầm tay|cardholder)/i.test(hCheck)) return "PK_TUI_XACH";
        return p.category;
      }
      const hint = (String(p.subType || "") + " " + String(p.name || "")).toLowerCase();
      if (/(giày|dép|guốc|sandal|sục|boot|bốt|cao gót|búp bê|sneaker|loafer|mary jane|oxford)/i.test(hint)) return "PK_GIAY_DEP";
      if (/(túi|\bví\b|balo|ba lô|clutch|tote|đeo chéo|kẹp nách|cầm tay|cardholder)/i.test(hint)) return "PK_TUI_XACH";
      return "PK_PHU_KIEN";
    };

    const v42NormVarKey = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[đĐ]/g, "d").toUpperCase().replace(/[^A-Z0-9]+/g, " ").trim();
    const v42GetVarPricePair = (p, rawSize) => {
      if (!p) return null;
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      const r = SALE_RULES_MASTER && SALE_RULES_MASTER[code];
      const vp = (r && r.varPrices) || p.varPrices;
      if (!vp) return null;
      const szKey = v42NormVarKey(rawSize !== undefined ? rawSize : selectedVariantBySku[p.sku]);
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
      const pair = v42GetVarPricePair(p);
      if (pair && pair[1] > 0) return Number(pair[1]);
      const code = normalizeBaseCode(String(p.sku || "").split("-")[0]);
      const r = SALE_RULES_MASTER && SALE_RULES_MASTER[code];
      const sp = Number((r && r.salePrice) || p.salePrice || p.origPrice || 0);
      return sp > 0 ? sp : 0;
    };

    getProductDiscountPct = function(p) {
      if (!p) return 0;
      const pair = v42GetVarPricePair(p);
      if (pair && pair[0] > pair[1] && pair[1] > 0) return Math.max(1, Math.round((1 - pair[1] / pair[0]) * 100));
      const sp = getProductSalePrice(p);
      const op = Number(p.origPrice || 0);
      return (op > sp && sp > 0) ? Math.max(1, Math.round((1 - sp / op) * 100)) : 0;
    };

    const v42ApplyBranding = () => {
      ["mainCatalogTabs", "v37CountdownBadge", "v38CountdownBadge", "v39CountdownBadge"].forEach((id) => document.getElementById(id)?.remove());
      const en = currentLang === "EN";
      const mainT = document.getElementById("mainBrandTitle"), subT = document.getElementById("subBrandText");
      const badgeEl = document.querySelector("#billModal .bill-head-badge"), titleEl = document.getElementById("billModalTitle");
      const openBtn = document.getElementById("openBillBtn"), noteInp = document.getElementById("custNoteInput");
      const searchEl = document.getElementById("searchInput");

      if (mainT) mainT.textContent = en ? "👜 HAVANA ACCESSORIES (DEC 10–13)" : "👜 SALE PHỤ KIỆN PK (10–13/12)";
      if (subT) subT.textContent = en ? "(Bags • Footwear • Hats & Accessories)" : "(Túi xách • Giày dép • Mũ & Phụ kiện)";
      if (badgeEl) badgeEl.textContent = en ? "HAVANA • ACCESSORIES (DEC 10–13)" : "HAVANA • CHƯƠNG TRÌNH PHỤ KIỆN (10–13/12)";
      if (titleEl) titleEl.textContent = en ? "Provisional Order Slip" : "Phiếu Lên Đơn Tạm";
      if (openBtn) openBtn.textContent = en ? "Draft Order & Send" : "Xem Đơn Tạm & Gửi Zalo";
      if (noteInp) noteInp.placeholder = en ? "Shipping address & order note..." : "Địa chỉ nhận ship & Ghi chú đơn hàng...";
      if (searchEl) {
        const compact = window.innerWidth <= 768;
        searchEl.placeholder = en
          ? (compact ? "Search PK SKU, bag, shoes..." : "Search PK SKU (e.g. PK1032, PK999, PK893) or bag, footwear, hat...")
          : (compact ? "Tìm mã PK, túi, giày, mũ..." : "Tìm nhanh mã Phụ Kiện (VD: PK1032, PK999, PK893...) hoặc tên túi, giày, mũ...");
      }
      document.title = "HAVANA — Sale Phụ Kiện PK (10–13/12)";
    };

    const _preV42BuildCard = buildCardInnerHtml;
    buildCardInnerHtml = function(p, idxInList) {
      const pair = v42GetVarPricePair(p);
      const pView = (pair && pair[1] > 0)
        ? Object.assign({}, p, {
            origPrice: Math.max(pair[0], pair[1]),
            salePrice: pair[1],
            discountPct: pair[0] > pair[1] ? Math.max(1, Math.round((1 - pair[1] / pair[0]) * 100)) : 0
          })
        : p;
      let html = _preV42BuildCard(pView, idxInList);
      const finalPrice = getProductSalePrice(pView);
      if (!(Number(pView.origPrice) > finalPrice)) {
        html = html.replace(/<span class="discount-badge">[^<]*<\/span>/, "");
        html = html.replace(/<span class="price-orig">[^<]*<\/span>/, "");
        html = html.replace(/<span class="save-tag">[^<]*<\/span>/, "");
      }
      return html;
    };

    document.addEventListener("click", (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest("#productGrid button") : null;
      if (!btn) return;
      const card = btn.closest("[data-sku]") || btn.closest(".product-card") || btn.closest(".card");
      setTimeout(() => {
        if (!card) return;
        const dSku = card.getAttribute && card.getAttribute("data-sku");
        const sortedProds = (PRODUCTS || []).slice().sort((a, b) => String(b.sku || "").length - String(a.sku || "").length);
        const mp = dSku
          ? (PRODUCTS || []).find((x) => x.sku === dSku)
          : sortedProds.find((x) => new RegExp("(^|[^A-Z0-9])" + String(x.sku || "").replace(/[^A-Z0-9]/gi, "") + "([^A-Z0-9]|$)", "i").test(card.textContent || ""));
        if (!mp || !v42GetVarPricePair(mp)) return;
        const tmp = document.createElement("div");
        tmp.innerHTML = buildCardInnerHtml(mp, 0);
        const newMain = tmp.querySelector(".price-sale") || tmp.querySelector(".price-orig");
        const newBox = newMain && newMain.parentElement;
        if (!newBox) return;
        const boxCls = (newBox.className || "").trim();
        const sel = boxCls ? ("." + boxCls.split(/\s+/).join(".")) : "";
        const curBox = (sel ? card.querySelector(sel) : null);
        if (curBox) curBox.innerHTML = newBox.innerHTML;
      }, 0);
    }, true);

    renderDynamicCategoryBar = function() {
      const wrap = document.getElementById("catFilters");
      if (!wrap) return;
      wrap.style.display = "flex";
      const basePool = (PRODUCTS || []).filter((p) => v42IsPkItem(p) && (!onlyInStock || getProductTotal(p) >= MIN_STOCK_V42));
      const counts = { PK_TUI_XACH: 0, PK_GIAY_DEP: 0, PK_PHU_KIEN: 0 };
      basePool.forEach((p) => {
        const cid = classifyProduct(p);
        counts[cid] = (counts[cid] || 0) + 1;
      });
      if (currentCategory !== "ALL" && !["PK_TUI_XACH", "PK_GIAY_DEP", "PK_PHU_KIEN"].includes(currentCategory)) {
        currentCategory = "ALL";
      }
      const allLabel = currentLang === "EN" ? "✨ All PK" : "✨ Tất cả";
      let html = `<button type="button" class="pill-btn ${currentCategory === "ALL" ? "active" : ""}" onclick="setCategory('ALL')">${allLabel}<span class="cat-count-chip">${basePool.length}</span></button>`;
      html += PK_CATEGORY_DEFS_V42.map((d) => {
        const lbl = currentLang === "EN" ? d.en : d.vi;
        const cnt = counts[d.id] || 0;
        return `<button type="button" class="pill-btn ${currentCategory === d.id ? "active" : ""}" onclick="setCategory('${d.id}')">${lbl}<span class="cat-count-chip">${cnt}</span></button>`;
      }).join("");
      wrap.innerHTML = html;
    };

    renderDynamicPriceTierBar = function() {
      const wrap = document.getElementById("tierFilters");
      if (!wrap) return;
      const pool = (PRODUCTS || []).filter((p) => v42IsPkItem(p) && (!onlyInStock || getProductTotal(p) >= MIN_STOCK_V42));
      const hasDiscountCampaign = pool.some((p) => Number(p.origPrice) > getProductSalePrice(p));
      if (!hasDiscountCampaign) {
        currentPriceTier = "ALL";
        wrap.className = "filter-group v42-tier-hidden";
        wrap.innerHTML = "";
        return;
      }
      const catPool = pool.filter((p) => currentCategory === "ALL" || classifyProduct(p) === currentCategory);
      const tierCounts = {};
      catPool.forEach((p) => {
        const sp = getProductSalePrice(p);
        if (sp > 0) tierCounts[sp] = (tierCounts[sp] || 0) + 1;
      });
      const sortedPrices = Object.keys(tierCounts).map(Number).sort((a, b) => a - b);
      if (sortedPrices.length <= 1 || sortedPrices.length > 10) {
        currentPriceTier = "ALL";
        wrap.className = "filter-group v42-tier-hidden";
        wrap.innerHTML = "";
        return;
      }
      wrap.className = "filter-group v42-tier-compact";
      const allTxt = currentLang === "EN" ? `💰 All prices (${catPool.length})` : `💰 Mọi mức giá (${catPool.length})`;
      let opts = `<option value="ALL" ${currentPriceTier === "ALL" ? "selected" : ""}>${allTxt}</option>`;
      sortedPrices.forEach((pv) => {
        const kLbl = Math.round(pv / 1000) + "K";
        const tk = "EXACT_" + pv;
        opts += `<option value="${tk}" ${currentPriceTier === tk ? "selected" : ""}>💰 ${kLbl} (${tierCounts[pv]} mẫu)</option>`;
      });
      wrap.innerHTML = `<select class="v42-price-select" onchange="setPriceTier(this.value)">${opts}</select>`;
    };

    const _preV42CartBar = updateCartBar;
    updateCartBar = function() {
      _preV42CartBar();
      const sumTitle = document.getElementById("cartSummaryTitle");
      if (sumTitle && currentLang === "VI" && sumTitle.textContent.startsWith("Phiếu Bill:")) {
        sumTitle.textContent = sumTitle.textContent.replace("Phiếu Bill:", "Đơn tạm:");
      }
      const sumSub = document.getElementById("cartSummarySub");
      if (sumSub && /(^|\s)0\s*đ(\s|$)/i.test(sumSub.textContent || "")) {
        sumSub.textContent = currentLang === "EN"
          ? "Tap Draft Order to review & send via Zalo"
          : "Bấm Xem Đơn Tạm để kiểm tra & gửi Zalo chốt đơn";
      }
      v42ApplyBranding();
    };

    const _preV42RenderBill = renderBillModal;
    renderBillModal = function() {
      _preV42RenderBill();
      v42ApplyBranding();
      const sumEl = document.getElementById("billSummaryBox");
      if (sumEl) {
        sumEl.querySelectorAll("div,span,p").forEach((el) => {
          if (!el.children.length && /tiết kiệm|saved/i.test(el.textContent || "") && /(^|\D)0\s*đ/i.test(el.textContent || "")) {
            el.style.display = "none";
          }
        });
        let nd = sumEl.querySelector(".bill-stock-disclaimer");
        if (!nd) {
          nd = document.createElement("div");
          nd.className = "bill-stock-disclaimer";
          nd.style.cssText = "margin-top:8px;padding:9px 12px;border-radius:11px;background:#fffbeb;border:1px dashed #f59e0b;color:#92400e;font-size:12.5px;line-height:1.45;font-weight:600;";
          sumEl.appendChild(nd);
        }
        nd.textContent = currentLang === "EN" ? BILL_NOTE_EN_V42 : BILL_NOTE_VI_V42;
      }
    };

    const _preV42BillTxt = buildFormattedBillText;
    buildFormattedBillText = function() {
      let txt = _preV42BillTxt()
        .replace(/🧾 PHIẾU [^\n]+/, "🧾 PHIẾU LÊN ĐƠN TẠM — PHỤ KIỆN HAVANA (10–13/12)")
        .replace(/Black\s*Friday/gi, "Phụ Kiện PK")
        .replace(/\n[^\n]*(?:Tiết kiệm|Saved)[^\n]*:\s*0\s*đ[^\n]*/gi, "");
      txt = txt.replace(/\n--------------------------\n📌 [^\n]+$/, "");
      return txt + "\n--------------------------\n" + (currentLang === "EN" ? BILL_NOTE_EN_V42 : BILL_NOTE_VI_V42);
    };

    const v42CleanRules = (rm) => {
      if (!rm || typeof rm !== "object") return;
      Object.keys(rm).forEach((k) => {
        if (!/^PK\d{1,5}$/i.test(k) || EXCLUDED_SKUS.has(k.toUpperCase())) {
          delete rm[k];
        } else if (rm[k] && typeof rm[k] === "object") {
          rm[k].section = "PK";
        }
      });
    };

    const v42Vars = (arr) => {
      if (!Array.isArray(arr)) return [];
      const ord = [], mp = {};
      arr.forEach((v) => {
        if (!v) return;
        const sz = String(v.size || "Freesize").trim() || "Freesize";
        if (!mp[sz]) { ord.push(sz); mp[sz] = {}; }
        Object.entries(v.stocks || {}).forEach(([w, q]) => { mp[sz][w] = (mp[sz][w] || 0) + Math.max(0, Number(q) || 0); });
      });
      return ord.filter((sz) => Object.values(mp[sz]).reduce((a, b) => a + b, 0) >= MIN_STOCK_V42).map((sz) => ({ size: sz, stocks: mp[sz] }));
    };

    const v42Sanitize = (list) => {
      if (!Array.isArray(list)) return [];
      const out = [];
      list.forEach((p) => {
        if (!p || !v42IsPkItem(p)) return;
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
        p.variants = v42Vars(p.variants);
        const tot = p.variants.reduce((s, v) => s + Object.values(v.stocks || {}).reduce((a, b) => a + b, 0), 0);
        if (Number(p.salePrice) > 0 && p.variants.length > 0 && tot >= MIN_STOCK_V42) out.push(p);
      });
      return out;
    };

    ensureDefaultSelectedSizes = function() {
      if (!Array.isArray(PRODUCTS)) return;
      PRODUCTS.forEach((p) => {
        if (!p.variants || !p.variants.length) { delete selectedVariantBySku[p.sku]; return; }
        const cur = p.variants.find((v) => v.size === selectedVariantBySku[p.sku]);
        if (!cur || getVariantTotal(cur) < MIN_STOCK_V42) selectedVariantBySku[p.sku] = p.variants[0].size;
      });
    };

    mergeAndApplySaleRules = function(liveList, rulesObj) {
      v42CleanRules(SALE_RULES_MASTER);
      if (rulesObj && typeof rulesObj === "object") {
        v42CleanRules(rulesObj);
        Object.assign(SALE_RULES_MASTER, rulesObj);
      }
      return v42Sanitize(Array.isArray(liveList) ? liveList : []);
    };

    const v42Enforce = () => {
      v42CleanRules(SALE_RULES_MASTER);
      if (Array.isArray(BASELINE_PRODUCTS)) BASELINE_PRODUCTS = v42Sanitize(BASELINE_PRODUCTS);
      if (Array.isArray(PRODUCTS)) PRODUCTS = v42Sanitize(PRODUCTS);
      ensureDefaultSelectedSizes();
      v42ApplyBranding();
      const stTxt = document.getElementById("onlyInStockText");
      if (stTxt) stTxt.textContent = currentLang === "VI" ? "Còn tồn" : "In Stock";
      if (Array.isArray(cart) && cart.length) {
        let adj = false;
        cart = cart.filter((c) => {
          const mp = (PRODUCTS || []).find((x) => x.sku === c.sku);
          if (!mp) { adj = true; return false; }
          const vpPair = v42GetVarPricePair(mp, c.size);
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
          if (mx < MIN_STOCK_V42) { adj = true; return false; }
          if (c.qty > mx) { c.qty = mx; adj = true; }
          return true;
        });
        if (adj) { persistCart(); _preV42CartBar(); }
      }
    };

    renderCatalog = function() {
      if (typeof purgeExcludedSkusEverywhere === "function") purgeExcludedSkusEverywhere();
      v42Enforce();
      syncMobileGridClass();
      renderDynamicCategoryBar();
      renderDynamicPriceTierBar();
      stripSapoImagesFromProducts(PRODUCTS);
      updateAdminMediaStats();

      const q = (document.getElementById("searchInput")?.value || "").trim().toLowerCase();
      const grid = document.getElementById("productGrid");
      const sentinel = document.getElementById("scrollSentinel");

      filteredProductsCache = PRODUCTS.filter((p) => {
        if (!v42IsPkItem(p)) return false;
        if (document.body.classList.contains("is-admin")) {
          if (adminMediaFilter === "MISSING" && hasCustomProductMedia(p)) return false;
          if (adminMediaFilter === "HAS_MEDIA" && !hasCustomProductMedia(p)) return false;
        }
        if (currentCategory !== "ALL" && classifyProduct(p) !== currentCategory) return false;
        const sPrice = getProductSalePrice(p);
        if (currentPriceTier !== "ALL" && String(currentPriceTier).startsWith("EXACT_")) {
          if (sPrice !== Number(String(currentPriceTier).slice(6))) return false;
        }
        if (q && !p.sku.toLowerCase().includes(q) && !p.name.toLowerCase().includes(q)) return false;
        if (onlyInStock && getProductTotal(p) < MIN_STOCK_V42) return false;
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

    const _preV42Lang = setLang;
    setLang = function(l) { _preV42Lang(l); v42Enforce(); renderCatalog(); if (document.getElementById("billModal")?.classList.contains("open")) renderBillModal(); };

    refreshLiveSapoStock = async function(silent = true) {
      if (v42SyncBusy) return false;
      v42SyncBusy = true;
      const timeEl = document.getElementById("liveSyncTimeText"), badgeEl = document.getElementById("liveSyncBadge");
      const dotEl = badgeEl ? badgeEl.querySelector(".live-sync-dot") : null;
      try {
        let data = null;
        try {
          const sr = await fetch("./sale_rules.json?t=" + Date.now(), { cache: "no-store" });
          if (sr.ok) {
            const rr = await sr.json();
            if (rr && typeof rr === "object") {
              v42CleanRules(rr);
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
          const cleanLive = v42Sanitize(data.products);
          stripSapoImagesFromProducts(cleanLive);
          PRODUCTS = mergeAndApplySaleRules(cleanLive, SALE_RULES_MASTER);
          v42Enforce();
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
      } catch (_) {} finally { v42SyncBusy = false; }
      return false;
    };

    window.addEventListener("resize", v42ApplyBranding, { passive: true });
    v42Enforce();
    renderCatalog();
    updateCartBar();
    setTimeout(v42ApplyBranding, 10);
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
            if not fn.startswith(".") and fn.lower() not in ("keep.txt", "readme.md"):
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
        html = re.sub(r'(<title>)[^<]*(</title>)', r'\1HAVANA — Sale Phụ Kiện PK (10–13/12)\2', html, count=1)
        html = re.sub(r'(<meta\s+[^>]*content=")[^"]*(?:Black\s*Friday|Áo\s*Thun\s*Nữ\s*ATH)[^"]*(")', r'\1HAVANA — Sale Phụ Kiện PK (10–13/12)\2', html, flags=re.I)
        html = re.sub(r'(<div class="brand-title" id="mainBrandTitle">)[^<]*(</div>)', r'\1👜 SALE PHỤ KIỆN PK (10–13/12)\2', html, count=1)
        html = re.sub(r'(<span id="subBrandText">)[^<]*(</span>)', r'\1(Túi xách • Giày dép • Mũ &amp; Phụ kiện)\2', html, count=1)
        html = re.sub(r'(<span class="bill-head-badge">)[^<]*(</span>)', r'\1HAVANA • CHƯƠNG TRÌNH PHỤ KIỆN (10–13/12)\2', html, count=1)
        html = re.sub(r'(<h2 id="billModalTitle"[^>]*>)[^<]*(</h2>)', r'\1Phiếu Lên Đơn Tạm\2', html, count=1)
        html = re.sub(r'(<input type="text" class="bill-input" id="custNoteInput" placeholder=")[^"]*(")', r'\1Địa chỉ nhận ship &amp; Ghi chú đơn hàng...\2', html, count=1)
        html = html.replace('📋 Sao chép nội dung Bill', '📋 Sao chép Đơn tạm').replace('🖼️ Tải ảnh Bill gửi Zalo', '🖼️ Tải ảnh Đơn tạm gửi Zalo')
        end_m = html.rfind("/* [BLOCK:APP_LOGIC_END] */")
        if end_m != -1:
            markers = tuple(f"/* === v{i}:" for i in range(22, 46))
            valid = [p for p in (html.find(k, 0, end_m) for k in markers) if p != -1]
            cut_at = min(valid) if valid else end_m
            html = html[:cut_at].rstrip() + "\n\n    " + V42_INDEX_JS_ADDON.strip() + "\n    /* [BLOCK:APP_LOGIC_END] */" + html[end_m + len("/* [BLOCK:APP_LOGIC_END] */"):]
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
# === HET FILE V42 ===
