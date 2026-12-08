import os, re, sys, glob, json, shutil, datetime, concurrent.futures, subprocess, unicodedata
import urllib.error, urllib.parse, urllib.request
import zipfile as zf_mod

# ==============================================================================
# AUTO_SYNC_SAPO.PY (v56 - HOTFIX CONST REASSIGNMENT CRASH • KHOI PHUC THANH HEADER CAPSULE & GIAO DIEN LUXURY BOUTIQUE)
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

V44_INDEX_JS_ADDON = r"""/* === v56: HAVANA LUXURY EDITORIAL BOUTIQUE (FIXED HEADER RENDER) + MUTED SAGE-MIST + GLASS BAG DOCK + SILENT 5-WH STOCK > 3 === */
    const MIN_STOCK_V44 = 4; // Tong ton thuc te tai 5 kho (3 cua hang + Kho tong Havana + Kho Havana Online) > 3 (tuc >= 4)
    const MIN_VAR_STOCK_V51 = 1; // Moi mau/size hien thi cho khach chon phai con ton thuc te >= 1 tai 5 kho
    const VALID_5_WAREHOUSES_V52 = ["wh_havana", "wh_online", "wh_pct", "wh_auco", "wh_leduan"];
    const FREESHIP_THRESHOLD_V44 = 299000;
    const EXCLUDED_SKUS_V44 = new Set(["LEN374", "QJ358"]);
    const HAVANA_PK_LOGO_URI = "data:image/webp;base64,UklGRjgXAABXRUJQVlA4WAoAAAAQAAAAnwAAnwAAQUxQSAMHAAAB8K39n+u0/f89X/NaQ64YofgtwO+TcdmhvE3JsfSeIKXBu6YcSohct4iPpiFcAMfMes3ruUGxkNaarfdGREwApltEY8S5ne5FcW6MUQRtLRpx5tW55a1vtn58fDA6OHv/4M5Wf+vz+bkOTleVtJDECgC6K99vPTh8wTEfvdrfHny10AGAqNImogDQud2/95Jnp5SSX9hSSjXPPHy2/eUCAFTSFloBWPxy+xlPp2TuHLO7p1ST5OHd/u0OIFGaT1SA7sr9lySZzJ2X755qknzWXwBQSbNJBWB1+wnJOjkn2C2RPLz/5QIg2lxSAd3V+yRpzsn3muSovwCINpNUQG/wjPTaOaVuNfny3iogoYEU6PVHpBun2muS91aBKA0jAh3sk7Vz6t2cvL8MaJNIBFYekLWzGS3T+vMQbQwF5nfJ5GxOI/c3gdgQFXSwTzc2qify/jKCNEHA8kPS2LjutH4FnToN2DAmZxNb5rCHOGUVdJfZ2NSJo3UEmaaApYfMbHBj3a+gUyMBG8aaje6Zwx50SkKodpmNTZ84WkOcihB0SGMLGm0dcQpC0CETWzFnW0OcuBB0yMSWzNnWECcsBB0ysTVztjXEiQpBh0xs0ZxtDXGCQtAhE1s1Z1tDnJgQdMjEls3Z1hAnRIIOmdi6Odsa4kRIVQ2Z2MI52zp0EirsMrGVc7brqC5PscnElq75qKrksipcr2tvKxp3UV2SVNUj1mzvmpvQy6mwS2OLe11fR3UZik3WbPWaj6pKxqe4XtfebjTuQscmOvuINdu+5vvQcUUZMLH1cz7uBRlPkCsj8/Zj8i3E8Sh+p7EA3Q5vBB1HhZs0FmHNPYxDdPZRLgQa34e+XcSAiYWY/bgn8jYivVH2UmDyPuLbRPSZWIzuo57IxQS9kXs5MLGPeLGoAyYWpHO0KHIRkZln9JJg4gcSL6Jy88RYlMYH0Athj4VB403oeYoVGkvD/4wXiPqzp9JwnvwdcpZg5jG9NJjsA4lnKW4kY3EaH0DPiX+yQGhcgZ4SXDtxL5DkP0s8FfG5JRao80kHckp3WCiH104Jqif0EmHyDxABxe2UWaTGh++qYAZ9npSJ82QGIuHdu7RCya9vQwUzJ/Qy4QkHmFGsvrZSMd6bCRH/YWKhOu0qIj4tmecVwswDWrHYm2XgqtFLhYn/AqrnRfMxsPzGysV49x3sMLFYnX+9h2/KZr9bOgcd+bFsni/MPaaXC2v/rvuibPiv7kHh7PwfjP3C+em9vwrnt3fu0srF8+s1fMpUMBxVGJTNwdXSedHFF140j+cw/4peLIk/CmaPimYLmNsvGf8CUbaZSsX5ah4Rg5I5mkXEV14w+3MQLBzSCyXxnxIFnafl4l8gIsoOU5k4DxchiPjciuVJBwLBtZpeJIk/SwQQ4l1aibi9XoICmEGfJ0XCkxkIAMXtk1wixofv6ilB9YxeIIkfIOJ0pX2ry8P5dBFyhmC+phdH4s+IOFtnHtCKw06WoedEfMBUGs5nFeQckcURvTBqDjTi/Ap9S2Xh/rQHuYBg4cS9KJL/jIiL6syfbkVhXIFeDDdZFOZ7UFxcsedWErw1hlssiNr3oHhbxR7rYjDekjHIjUPzQjD+DsXbR2x5KgO30RUJY5DQO/ZcBIkDiRin4n1aCVh+NKsyFij2WJcAb6LCmMKNw+StZ/47FOOO6DO1XebxlRDGJtXsH27t5uloQxTjD7hyzNxqiX1EXKaGjaPkLWb+x2yUS0FEn6m9Mo+vIOByJc7+4dZWno42guKyA64cM7fUG/YRcfka1i3nVkoczkaZACjWLecWShwqBBMZsWY5t07iUEPAhEasWc4tkzjUEDCxEWuWc6skDjUETHDEmuXcIolDDQETHbFmObdG4lBDwIRHrFnOLZE41BAw8RFrlutWeMOhhoApjFjLrJvPM4caAqYyYukhc9MZ60GFgClV6C6zNVriaB1BMLUasGGsm8szhz1ETHXA0kNmb6iadb+CYsor6C6ZvIHMOVpHEEy9Bmzuk9Y0nsjdeUQ0omC+b3RvFCMfrACKhlRg+T6ZvDHMud9XiKAxJQKb+2TtjWBO7s4DikZVQW8wImubNq+dvLcKREHTKtAbjEg3nyKvSd5bBUTQwFIBC1/dJ1nbdHhy8tlPq4AoGloqAKv3X5Jeu0+Wu9Uknw16gCgaXCoBrn15nyRrc58Q90SST7dXO0ClaHoFgJWfnhySZDL3y3H3VJPkywdfLgKoBG0olQCda18+eMkzUzJ397dwd0+p5unDJ9srXQCVClpTKwDo/mNw7/AFz7X6ojz36NX+9lcLHQCIgnYVqXD66tzy4Os7B/sHL3jxg4ODxz9sfTE/1wGASkXQwiIacXa3210c7GzvnP3jzlr3b90OzoxRBNMMAFZQOCAOEAAAsDwAnQEqoACgAD49HItEIiGhErj2QCADxLEEOAGP/5QF+zWJ22MVhVX2fm5Wz/c/1/zK9hvV/mk9BefH+5eojzA/1z6Rn7heoP9pP2A95L0V/2T1AP5//p+sj9BL9yvTX/dP4TP69/0/3c9rr////PPWf7B2vf4HpfPfsljv3wI/3/lh3w8AJ1XaEYMeA32Q9gDgb/QvYF/T3oefV3oA+q/YO/mv999Lv2hfuV7Jf7YtguWBJH/5XcL/1lOtzkaZU7fyAq5ZKLQw5+S/C2rOASC0NznHtaW/sx7+7tc2qKPGt7tQS/EfJ4APneTXZ5JrJklcVQgfvsBfTHe1A8ahrKUDgHYW4o0RbkOhWtxBUd17/5GmExdTWqaaXY3nowCchET41tqJEbMtJDAR6Muv1z2UOTD82vgstcaskoN7Co/j3qrMBD6sNG8zAN+VYjzXMADW2bmEeaspHkpx8Q923aaf8n1PtkYI/rsjonm6yiyUMO4BtjUMxoVfMElLN6wIoAMv5hPZQjfJKI0zhav5QHwbfGKWqBwxZ7JZviwuj20mkVVYMqn9OTEzSn26/Rv0wgqSYHznNv5Wi3Yb2i3SCkTkB6p9mbuL6an3kQEtgjpcZPBptip9+0qaxIGwOxeGqab1GIUhZl1t5XxLHQAA/vCXtVwvQNK2iEkhQwo+77PSBZ+LzcG9j91/jB21//ITaSkG3UcZ7qaZLjRSZ09l0sPLJZNxPbwvY6tPWZ1Zvr7oLFrzRYOuQ6z7TLYvAUTqvG938fJIcPoSMPs5b+CxMOZ63PyrM/EBenp2JxmVeCOty3nLb/el8niRuFz/nbyncpWfbCcIIgPhELxw9dFSNyw8Cfzap2Y40qtnDGvgvwqHbQqi52p8W8ITAW3HcomYKaNtTdc4FjSX2qp0r8Fni4j1GlKnHezHiUKc78uI4mqorhjSdPS5Fnt8+raGXrHu65MmbUAaynlC7x0npIB7X+LHY4ochgqqs61HS77kN/GeyGds/H7/hmOwm5buQNPv3/1sf/f/1pzyW99Nzgz8YFZ1FR6dNMI1hkfIlIk7F26ZFDe08CN/gW75lFnELgr6JsZL+ebdqJ4EYKXFj+sa5Vve95+0/8YdMQNydH/hpOA3/ezyvjkJqMBi8wAAdgMsQmWb/eXGqmBktI8DF5cvy6NF3DXxpDkYdns2ek4H/ya4lco3B3y8Zb9uAMb3yOkybuaLGbiMR0YOcP2GIewYJJE/kZLvW/SjW+7txhq6JUX977OGGgZPPHxblOkstpmuQfMTJPLul+zXKkkECYGKxisb2Zsq+Pf5649mCNpk1r7UCXAAMAnTPDlf+ul67bIHUbS1lj5+5VMnX8QV55ZpPr282AXqk4Jsih8wdO/NF98tLi01YmbH7nR+0331dsvzZcgGJYwkEC8iYt/K7heXQyj240pDeoSAruXJGK9gQEvhMwUKvm91XDoFVPdZnnn0l8meHSLxDd/1OInBsN7OUdECK/UT/sYivoIjKP7nzTpjigYXAoo9WE9IloHogH2L9yEWqya0fUEViCPEHgb3/ARn/fgUBU16Md87b6KiXQa/6DKLvXq2plcy6VsBTTu7e/P0VamyVkb7BX96mx5l6bcDdIAXq86ostEKuYPUgiF2AVASNBOSuiNdt98QUPeRLgMOYPUkENpjBDe34nirCLYx3WgFatupJRuJgL1LCsB9GKJ+pdF2RmtzpzOm1oVqMVZtZv7EcbPp5gywNuCVbjHKTVhIOifpD9lJD6zF/NDrj+hVVx+b1QWT5+g04BmXo9fRRg0ouersh8NVhMhdd1msLE5e3Eq/lB+LJ6BBop//hWV/1ctfyK89Or28V0Kc1sQfZKTIFfj5XbdLPFAYstzm2PEyaNvYKJVCbi+5Aj0fXbfafZtSaPPSA70jVxivkmHi+IMaY3Kt3QZNCNXK+vxnEF4InXMajFgdGiU/5srWjwSoMdF519heoseI3xVkBjf6kXQWQD/c28Cm5YfMtSFN+mmow2gcx7kMfF52IH4lgFKjsAMjrjEOl1RsGpzLmxQ5lJHKmKej7ZgKjcY+lCaWeRJBsWONDQ6gqW7oJBy4hbZmPZ/9GykoWANBqxHRadyiEhLDptTY2Wb7b4Hk2LYcmRrEAT3K2WIEefVGV5yQUJSGLmsanQFBjPAjrF2il+U2ufv77p/ZqfO7SZY8/xj7rZwYcFAwtJhHPcJBjhFEaeK+9lFV8YqgTZ/ME2Xox6YUPzDm5+jqYfJmgQ1bPRQGR3JUcfJPm1yqSkTxAgz9PaJ0b2QX6HKUKYiuQ1NV4cQXiBoLcaLgNSp54noaFgClb7MX4ExsVlnmtC4vG6NMS2gvJy8cBo7maSgRQ97qjAiRObKeIv9nhPVixvTCGfxvxXKeADNVkOncJAiCjJSZp7/NB23zMjWl3tKYj114gV4HYJ3LeZ6JvhTKOiThf5FF9zLZ+n4l5nga7rQQ3z8/SeJPmLekhLOE/BTUStv3XUwtIC7sTw96wrtFW03aa8/dssQietKGrug53ZCdo1FlbwMvBHk5/4GZQpMVC1gGSVkJL/OCYC7l4lxTOpLOY5ae1Grhe2bonouiZqMhV+Ug9ExMhTQP+EJqNPVKnvsqQpn1Kw8dX7JTH87UursrGc/z/Uk+HqTr31PxqJHtpGH1M3p5TEKxsyyi3wvjlxDqajwOgpp8bSmgfZWcKuLzk4ypLhktTBR5OgXx+RLVY33K7ROTvCW7tcZwOJ4YBv6hlroke+VrYvyVitTE4Fnw8lA69hcGo/CmuFADmM7EOeYIWQ+xCeO3yCaLSb8OAICH/1A+bCz4FqGreusJhkXRu99nznGmtWtCQ99J2uWb+gJySb1EixlwNUzFkgww15d3iTu+8yPmw7RId0ZEcfTlGHD747eWwOdecmicrz+AzguRhb9HplYKPNDM7LPl7BJgX2pzDYu6iT1t5qBTEHDZrcSYIdKMjQzctMVMBUs9qQgzmzfVR4vLtj2gg+0F5BsBqEwxy/2Kia2cVlmU5Z5CxQKVcfK/ZQTvwWNl4zJqC2JstW5ijhJ+I5HOLjUcSv4jhGC7qvS+f10bRHASu4M3QNAwRr2nDODyWfGT72CEHYJcbyrktTqQHN+UEE0Kb2t0qmvXWrBm9LaM9fibIaVzOULppelTkfvzScNVyXoj+AK/uqGD4i2XctsPsY+hO/3Q5LJlO8FO/VWD85Wys27AAEFjcA2Y5XeX1AGA+NxQRVzV6/HG6E6bqihldgwGd0B3TrSk4kIZvR/9iidbu4DzGCjPKtemRfyB24FnzEnKIoc/r8n3lHRDwh+k2H4TKmt8eu3JqCTNANDZwm3DdohqsK1m/VRzHu+xntlAFCOY62Yl3nUq9AhGIOudf7qiKgthZKr02RflHNkTRic4BlEUhwm5Mi/UcFBbf/r98QfvJN6AwGNSSP4juPvy3uFu4snZedHgPnohV771agAxtP8IGqgAb8AptuaqquTEbl/OKttbaZJhXR8aisbHTqR9OH1m14amXtl0t3u00YEk4jp4j/ppkMlVIh1TIHps7seDQqhZ8lp5DkDNFkNLLjuwZkfTd3L49/zhlvf8C+krOPaByel5Yveb2rQLzN8KuhiSt3qbqj5dGwhB0xgmAe5stylFSXFWcPjlBanzzVE9sr7cS/8N8W6KExRkyV1OUqNVMlYRxGMNMVrLrVA3X0kjCSsGJ5tDX3N/7o6EX5ZoB0wgIdJcjticYUaFIneH+2rvn35uaflytZnBxmAz93pTk91U2c0KOmsTp5PP0nTyC+VAMIyKpcjlcdvHbTduPDs710tEiBWPwvGfHvul8HPKLZXoBf3PFAR13SbfG9SYFWnzQ2MBC8ikc+ypoxTFgOTgetIAw7lTvGIs7yTTEFBe+MdO+yqL4Z+g0QMBorRlxfVs+QBIRpmZVS8wy26qYx6GS3JH9fmd37cvnWfx/yMd/P2qYWBznttll6hWYVoduZ7j7wgRAUcZSu+vc56UFd/dmGsRrA8p8tjtSHSARaehj265Rjd6UiNzHD+NJwUpIN4VkJ6a3rG3ja63xMUCYqzc94q+0k+M/oiPW1Gf0YTzRDcPBcdXdQH5HqFp2hDwwrbkEQqiFgSug0aFf0IVWauczCwjqqD08ylqCWonICYS+5eAChtgHDXVzD/p9oxdyQRbM3P2KgENf7ViZy0UzVq3ZZWIhnyevZxuvQeiI+lCk5uCJjC/pyIDgQkGFYmE5dZqDQQnz1rQEZ0IWxGURQBBZB1nBcqjABotHQIj1OROSuuDesrAMArI1e+kLnKodbd3IisoiGYpqe1AWB/L30I1ENnBiWA+fnkLM3HOTDngpsromaHnPZlo7BZZgeFYuQERunfhpllYoFaQSYtAGibABkyfhIGhrtdh516UASnALSCNQRwQjeKkvDquiOWe231b5TSbrbyiMJ71k8QcoPuOFaFo2n+GUZJOU/htxIEkr5UfictqolD0QpdLzh6zZOtdG1O4HqW+PtSNG0zbz4NeYproSdEmj0PlivZuZw6QCF2v7gaWNFMxfWHFN9aPRMkdrTi+zrly835Ftpan+DYegJ6kklfyblTilGXUULHWkH8YL75az+O3y2Q3ucKH0W8FPTtyX5hiJEs3pORWGZ1YlqUXepWW34+6awHf/E8szSgOZe7sFLcW0Mowr6V0MPbTsv58r+KJHuvbvhPPXgFaDjKqJtUqDmxE7TPIUKVpmxkL45x3Nn+/dmrQETDrUKL/P6yQes1mIi+Q3mRPnMDGJ+waHd/vn5gKkKoqR/bMY+tub2KQ2TVcvVlsMUdABkNwGqPtgll0dxwNJERRREzeY3mKpa3tT0bi3rHmkfrngIPUTDPUOo6JPHnbowpsF9nJ7oeZBYIMwGNolQxmeAAANkbA6OH85XbYjBtUXQ/VcLl5mg7hX1q07SbO4NZrmJMSja14LVDRFkDPm/0QRK9YDMMWWt2rqWcGkrCkqjUMKITDnuUcGBOlPy4wR3++8mkmWVOuXv9WegoD9NNAACeWzgBL9n+eIPMFlyXTCPRczZCcYuomZLw75cRRFTMHmMrCuz0J+cxwGaDrc/FANpNLCga8zp4i9EJcoMN+0wvdf9Pc1O2mqVwDG3jNIbCjDZAYGFP4oso6YLZPbpqeogkae13U2uS3mqEyOGnSmvOO0lpI9QGKAaPwqD9HSbo6weJI/8LfKwCrBXSmpkLRZLFTX2DHhftIm6QT5WZb32ZCnM6EepDVcrXK1Isx97ByIb/I9K6+qYOtTfVCAZWL7zzosSg3NSDn8GL+xdy60yPzo89H600gyHUbs9xiaTx15iS+j2Y4aBsEzcDppd5kz3An0S4bj3/tlfPLfVa+ofSf6nF0W1fk2U90uSgSxDV774hxWSfHzvo50z8i/ejCPolInoKuPPWr6AFnIk73J/IHFlCYBD78CTmmCFEXthVtZb7b24baLVnPUiloL1cYAAAA";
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
    const V48_SOCK_BASES = {"bare": "data:image/webp;base64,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", "white_rib": "data:image/webp;base64,UklGRsQYAABXRUJQVlA4ILgYAACwzACdASp8AfwBPolCnEslI6YqJDJ5kUARCWdui5w6OG5BAbvbc759rtr1kFkmC2AjUbKO2rOaUP39Kc4fK26u5HrAP8lBx3v/9sjfPj4X/uPHo2aMlm2NnmxUaC+KpI7NUVgGDDScL7PkSxeMRQjCFTmwNumYSrNtjH42pNW1+3DDgrZJrLwjDGExSR43j+sKvaz8mJ1q7nfbiI4puEP+UmLaR9me6OHoYG5sty7bW7l89701hV6wRtqtKZV/8FjkNv3Y76GnWfT+UsWuh4yTkeFkSlNnQD5drRKHopI0/YUeCe6rqPTqDv2/Vn+bgPPgE7HVpefGLx0dJh4rRcy4zMRIjsT1rdsTJNyzA6D4f53/708DHbnclD8Va/f1OK+9xdwO8hJdx0h/4agitaRW/mo6yZ8iI/PhY4s273HYJlQGJOVIWYEvoKPZu3A+PLGOiEgfw38J9j0+Siczfydq3OCx0LTgQwi1RVSugrraRSuAlmpcZ+37ixcAHOknYLe33ADQ5oVg31lhqbEDZapJsdl4TuNkLVeQO4TsiFFjpnSZMLi4hZeDq8H61w3S7skiEj39BBEAoERrgbV4hcS6klVczI1MQK4epPHAGZRCmff1Ji3YHpvMW/3LVEX0i/nDK0u9fH1MHKUo+sWmRsh6/LldniGJnLU4R8VE7q7O4eROAdH0VV5NJyF7x2jEA1Puic0QhflYpewf/HgjAcoY/KgHAIOqLQf1ydptPmkgBTsBFdYH/x10psuxpTWeaE6tcoBJHuzBWU1l6cLLUv8LirwU6ky51P8cBqHLAROul2tOOxGnma0KUTehhmTVYrYiaFffuNF24XB8c+tN8qriNWs2QayYNX8+fthwiyZn7fJigZceKiyvivjG2ofQrhfnEGmirxd11jpIXY3D5vpg7h4U9zekqn96hhwK6Hv/Oi0hM9QfIimFrbS3in6N51KHG0X8FLdapeTvj9rTifBelYjGq4twvn0N/aPya/oRB5tc0XsgMZziD/fCH3EmK9/QtPkqd4+qq+s4XqRYldt7Ww9RhO/8UQ8Voo8GUxJJHFCAmu+AFFLjlO3OqboasFgQSlt0ALBQM0qQGYDBwvYM8ghpZEvg+1mqhYwLF9eHLOCqShTeB/vDy7brD77i5keYs2wQZrp4UQXqI0RWubfj0gw8dXCzwcH9x+T+MMHPWV/HFGMp/IT1JZM1iIYqwJdq4f7e8Zi4Jbnrow9M0gHkVhIci//EkWVyn3o0eZ6g72Rbaoz8r/Ym2/daqriHVyyPXMvteFfpm/NT0QNRT/oEWTPP+PC5hubDNpvT3l2OyU5q6SSW91YcHIemPxWGnnavvbPhYu8IC4SWF2Oct1wBkNjEOc7XwFVsMqiU45hCuXhwABXU7TTIWfLZE6Mw7wv20pWBffeC7ZE9wYpMsvZCe9Dr8oNS8g6+Dzbk/lxRMpgJEzTC+DrwpIdr9KOPQjiRvsS+VSuwLkQEMIUUYWBJp4TNXShKKH9AjxqxFUd6Je2V2SGTWSeaOQiQSsr7Qz8qNcUvpj2GpalmPWEHiXCDV8GeG4G40EBz9uC6Xuc86TOu9iu5G6S+OaXASdH10C8ujjqECfcKzzD4rnbDRI+/tpB2cXpmmXphlWMHU0qd/ec0pKd0qWLYP9WhaMDf1gS6zQsXNsgfjQ/qfhC0P/k8+FWVl86nAk6m+u1vMzJSKX6HbL5KsItDN6ON1BRi2CUaAneVtzKdWL/qVcs2Wz7G+Z3r3ufruxFpzCp/0nIQGFOnRr0gIg3NglSj8+qFMfSHDDiIAhOyJgf7K6YN8mzLL6R+aaDaRLN2SAdHEa5PHaSCIzyJqlsEYgPuLRm+U1x/Wm1rgbeNBMcEID6U/RNj4/UZytaJkQSggtmajfv+4OlNJQUwpV0Z7hzSmC9j4fH/ZiT0MU05f2PQWsJgi17MFmEm0rIMpueC55sbDs/zskT4H8rJVV3NmrMZvnl9mU+Zjvsr3AcHZ3MFE28MO9byEkh61w6raM5/W0rFUCs1i0KcbtDmRncGrIK7NJosSXkbLsCl40QGfmxdIBz2cspWxSN+zbO1X+yyw+pvsFQYGtjdPGH5x11R7I04pN1QygKllSEVTyHnUXXbF9Sv1ik73/2pK3IJrc7/kxV+QIhjkA5hPg37wFbrLbtxHOInn8oK1ak3Nxhha5SYWcLlAAD++V+SA4L9vNodjtvIy859IrizeB7wGWvldObgyjBvIFxXErg4anFRGuYpZj/CXWyQL5lZBDa0IpgQ2+QU1R6va/NmQHeKqaj1WTTpSoZN5wOr1yzeaBNFjhj8qRCsCgiInXhiYX8Sy4Z6O2S8rn7C/ZQPe+M636f3jpfhwuUpoIX/CsqAC9aBExKMNAVI0SE0ggKiCM0y7qkYHFM+4B4C4hdksZaLrmsKGH/GK+lpjexLJx9Hhf98lGb773TKV3YwM+nTK+eJmweWsbm3xALtNdODOCC3JoJyHktbufXZwbdIUdQodNicERyM+kYHs+aGOFNzQdZ4MekER2pv9+Vy6yPIYDpZOiQtPxf38bsETcXqBj5WdcLHuyZ7uXXv9iO9oaYj/WOKy5lTNzcJS9tAC8ukGvItsB6wOqSLngw+BqImuDIX7H8kLJu+yb18gwSDKdt0kJVXnZODMkXCxOu4PUYfQz9REzDhWszvxZPAWrP3bnakjHDT3Th/ovOnj+SewIhjRpGEJ49548DslYV3P4dvwtWtGn9uPTznrer8DoTonhhszfL2dW2fHKdZrQwEDoOpSW70KzJPBlSzDyODU3CgMR8WNko0mUeTCBqmirFtOYwqgy7LuRs9fsXwNZ4fMrWXE1jrER0IT0zKTpJwufvgSyZknDKKZy999I3sKPvvjcMRDeBPy13bQr6KRZb5A33QZB6P/I6hCeUVFtS8wBti12hubxYYQ0618vsKS1URI++VQKgMHqp5+t7S27titwoFT+23/j+sk6JHAbPZwlQuY9ZDJp0sc0NI8XiIlhel81A7meghikDNlTDiTtej4rbn0Y8nv8x1vnTyrywqOftsQ0k72Ypcyo+u7Y1hKeoLJw53Cin3PpUgtyV/MgrwDWGSv60vor9Rnxm/TjcRMxY+DwJU0U7ycu2k9xdyrSk9YUXZww9/VD9LhkY9DnumGJM/qnN9tfKSd0T1elnDloudoMUdgLmu1U8YTrkwAJbUy4rAlCWqA6y3f6EENhfSR6fQ3OyeBXcVr9kM0WzLp9AnBsE78NeecNhAt/kRh6QirsVZ5N9R1NY/ZTcMSvI0u2q2XvIDc0dYmnyhLObSUgbKDb+ptYdvI/qINZBVTIvLtWQpYLCnY+UshSe6MZ1duklJiX4Ca7TSlkHk5W1EcFTWVi9/GC4rlzFMBxRJsWDpCX/HfBT9zGeHsY7o5I4U4R5s8iqGT1ASNdaaXZuhOVXwVdYtQu6N0fW7TtYjNPIMoz7j6AMueWxpJWNPnZLrOd2mxIQtVCQ3MLd1uS2tHeEZD51Npum8urtWzr6EijJZzJlN2IxEainGGNA8ZUQ7SehoOZKxRf6tYMBXhqvBCPoQTO40wkdYsl8mmBJx1RCn9sYxVHOrdSiVITmfbohjjFo1fjHtm9eLe2434Yb+O8ECvl3GSd8WIqZZLPmjVWKVDSEnU5ORLrsLedmLH/evIeqFcfsxuaq83MEZRejuL4ucO5HA3DmKh1gaxCdCkzaZo1ZwohtAepP1XnwyQvpFui0tleEkK6eSbVHRcwIoDk4AYhD/cvS8ZLkM8bhVK+AkaYn92rVtWUapPtvGNw8ISGcumnxOlNGk4tvKZHWV6TM7JOioFj8fIz/Ue3+xtEm3nixpF7HK/gWjd0J9xwM+LbeD5OBlJ4jSEMm/ZBgdG45MmSbMXBCUUbYuZw5LP0UlweNW8Am0d1x81Dt1NIHtI+koy99/IAT5MGlu8nHZuXucJIbuqSDx5P8PWowJTlCt7TSTb7Iw7PUaqsBeVu6sV7TCfZouwLzcyZdEnz5EkhN01rn9Z7qFVhLVeHKwe5UpmOrohrV3djiad4eUMrQZgnKssNwOoNzsaoxSkh8OMukOj+mrXBCQ5A+AHuOoM/sJFspqQ8YXD9fXXPPrwHBxlhkBMT51NHD6+Z9YYKb8pe4KaryCu/YLZa9/Dl2Exxm4jpMvshspP9Ap5mLc6yAy9exZ8l/NODodQZcudk9aD+6pg9gqagw7o4xGbKAHp1kfQ/nCaBbOL6h4RuwNwbz4DzZ1ftbm1kRqf+R9afYY+pea/WKZ6rvlyC9hQamr7o6D9+u/heJiGa+XySN6IeTg3B4jyxXjTuLeG4iVPYjadMHilbWNb6g83wZNglhxzeRFMwpFnyrkJi+2gLn8cdmWJu0eN27IQq+pkhr1um27LMysz4MaLGjxSyS0derd6eaY7n36Yvsg9su04HEurXtLo28Xf32pRbcoy+B3+WFQ5gLWZauogJqLnWc+CtJxFg/o5/Qn/jtsqts6YRw1+h4um7Nnww503vbOqkMeiJTro+y0wZzMGr5sWX1CReDHdUa0NcRLEvy7F0Ntgzk3fwZc9oZx9/Orz3eJtW6ekU30ivZFjk92fbpKIFo0fVNNvCHLEugvBmzujuE4Z15H1zzhdXCEmblxPWEgDe6gKx+wOC37/2t9tx0+i+ZreJyiG7hNe5NR3HdgCmUGt2BhGME5/ZsUK1D7ERNJgNF5YaHYMD4sqOx6/1xiGeIRICb3lTWX6FTRVNLiwiHXSKJqC2kUv5/dnPmAwSKAlEgncoq2DXhyzcc0WvHDQ7qv1HHn2Rn/xoQrE2ezYoLqGnqblGtLh/1etTF7E/VK2zm6Yn9vxfbiBrmHpAp4AFf/olfJf8RZ5KuFqW+5hZ1fP8arzTrWkprOBWVr1+Wi3U46cuwPF4eqkwNM7E0J0RmDJq93c3p97ahRMWnO2qDn2dRQRZsrTZIlwY7aKZlvpK/YdywhtwXtfoZ2OHC3c0RE5593ou2vy+a8JpTjTKC6NHsAzZJxmE8fV8FljI5zbbNvwt2+Gzp/VYn7mHEvNAAfQPQwjX9AYzFuJtYGpwZC7XwofFzGKJBIcDAJQCiT062QiI873gf96ayruOoPDoLK510KH2f5ctyVupZLz16Q1Zlian7auGFYzxWexgG35udC1roFSkHG+kfefAIZLU8+JRlvqhGt3qi9gg0Sl5qSUQ5f5j6r4tf5jpYq0IEgkm8Bth+wx13C2xOI4kDuUprQ+J1Zz0xt+xwKmcdz0LIwu7+hGHoc6cL4yEdLJ5dE26GeTdWBiuC7iuc+xcScUWDJdBP9tC6hQSV8SaUNHwclROCzIs7EFG/jS22FuANm32/Y4lNYd4A7xAhHuGPyLYb64IpBnFY6SbuLje3gJBIFJCmLs3SjLr4yT7NC8958uAJOD665vQMoDIMMly3AVvqdDYh9YLwpV+yEmxupYgHR+npDj497xx/4TWtjHDf2IP3QSnGEWG734mPB5hmXR11rXnnl0OjKGNxouR/RFGdbRHjtpXMq7rp4dwVLTAJczb1ZSLwXdA+GWnTirZSvnIINZD2XsMr3MY6lPJgejpKp1ZMaOzIMbuS3ALNaVRVcTveNjJ1E3vzoDlA1Zvq3e0vEMPVyWVO5HayOzve8k7jzOy/gn+yJ2KKAfObt6J+b4OYIoww9GygYmVxHpchvD0Zgkq0QhylNzGQnzbzFL/XbHX1NmapCcyT8isVhYfsSDhUVzw6XxpIwaIrNI61MXtoe+vv8ahu6197HuXC7D0YC4FDb9jEPx6pu81BTJaXcvUzJ4P63c3T+PGtDAT+YFB46dv5PhdwxuRk4GylwKysG06RaQeOCFJ+MQ2JYVH16jgd4gOg7pB3mV1xPF0HTH/WpiOd7DrwTXaYWSBiqtf22xFppFP/lzncb8DEUX9LkDOpzQRDtEDSwlhugD9fngyIcqXIGcyFkk36U/iezrmNk6qNqp9bknAt93gzBHvBoUswN6KQzQTit4jQTIXJHcSBXSyJzyvSE/LbA2ziGcP4lIfHgC3kE/mZSefR/IKFRy51QQOvwPFw0JaJJjvTEAGO5kuwx+GSdmS0XlrUq/Vqfjv6gF3Zu8JDrc9W9naWswYlbpCSEvryCBIJjgoVxDI+3YZ5w3wHyTTYt4vcf2Q8LruGwuPmyO28oM3v88TqjKqlRRMvQbHJBGfjTf4xEAfa7Z6Uok6IaTH2EdmIEmJqlqsuSoco4n68Lb7QWCYQr4SSdzbw4vpKkJyzY0zGJ4hfGzbL+IADhx6iCsOly2GXEg755jZtTe8eeJ0tmrI5B1Li8dmi9dOCmc/m/KI3DmcjVqlpAsC2xElioh3LI8waPaDz3nI3YO7yomIW5DVuKycjCncXoO4pVcJWvSVVkumMHnUj2CEsCGNMcXodmflxHOemARm4YuSe2l+xjoJD1U196K9DAFy4hp88FLIbykM1rAtOFFW3DL/+2m/FEI858VvSsWeSCwq4ddOH7maN8bx64oRoJhCeNPas7GT+Cx7kkHEED7K3N/3xG3zHHRkEMUOolFg3E/e0NCxcSdgHVi8/Z15H3JGAcMoTmy8s8Af2feZRo9pc5sr5uxpcS5KFSXGCiWY58EgSi4UP/Ab1nfD3WxikWACYzaqedZpZPSkj+7Zcjz8JXifIRJWddf4UBe0Rj/2SC6q0A5jrCuiAICNQu1azLws//QdROedCBKKKgsuVvzJJr2AHEBZmZjzG8XPipzM8IlH9RhjDFgZbE3MD68u7tKzoRe+9Xf9U2cjaCuhsdc6dT8ZJ3ViLPFpg6pVw8TMZ9+E0jitY6YrfRxrwLTd11HyztexEVNJaoHfOGUUCX4B64JuPWsyjnWxAiTydkVKm5MyaVKOk7n6ri/Lmkm1pN/UbhKY8Nzp1GBovYWJSaGlrlacW0p5/wwpoyNxddl6C1uHNnUPHU7gUi3LHBlgL1XCWs0yVXaad+afmTf5XQZqY0qxToIslRXKa66MvElsl7oDPQCNycyVx9ZZifueTtGbbOBv/dQ6rA5xFc5KJ8UVAE+wLnE2McqDuxKXAnc9Tahs+FgyV2pvmTqepZglccnfSg94/CwlqNjDIIs6pRiJgxlsb35hEOXOq9bsbBZKK0p7JXVqLgBD7kZBKLCDqnXsRhcT2oGEOR5JJApmuHavVW1jtfdZyTFJcYVtxOMpl4P/1hxQ+dVLmwU5tYNnLlCAl8Z/6CAtabIC57tbEjt+srSRbOsv0IQWkn6J8ahPce/t/w5gSTPW260vymNblIL02vkAdQfpjqbTpVvz9p/vW407ip+MDrRn5LIC6iFLkcv8TUuARk9+wqfZxfWANQNYHlDHiT1VK+H+DDO5lbJoEMISZw2WPubn34e3VN/GvSY/F1IQ6MTr5/D/HNHkz9ucoOABwB0UuRfK+HKAXkBeQFPvgnxKZOP8IBF2erLwo2YXh1+tx29mWzpk2lauclHhDq5SH8jhmHk8CPNTuiMZzDw335VSuZhnuPl4VU9S5EQg59oIjWr6IzPDFYmVfU2XUVUu4Wox2Zr8d4a9aPAyuB59pM6JI3cKZ6ooU/KV0UXGIecXdoZp3rI7KrS6omJnBmlwc7xWM5j6ugjyPYwY0wdNQVi4NKyKf3vOVgP+h88dcBtVv3WnhZTtTIBy7LttioOtxL21109TiMUCtX179T8dNktGAt0IP3lZCSxwm8iUCTxX9EfIOObsxN7FW+S4Ee7jeCimjq/Nsnlus6IViaikyddkHzPEvLKrfvpeahEHiqM2g6MpzpA4aSWeETU/s6vl9ZYgLHa4iYN/1NODSMV0d2kF3ilBYhOiDq1H5QomIYEpLpgpCe2/py2GTTU8Pj+WHAyKJXlWauqx7nug4Nxb8QyDhjJS1pI5b93tPTTsRs9VHWnX6sDryLNkNAIEpN3thiT/xD8DEUUAx9jHRAwINznv/AmWnCw0lMHMilfLQUvzX/I82LSSUhD++lXmnwzWcKUnuLu/YbsNSBuLxYLGVdagBvKC27SnPhP0ze3TS+Bo/aCabccs3708vgAMqIt9Z87oSQ3L72W9ySoE3OaDlU1iPdwDddk3PZ/RqlMobH09yHS4EAQ1/gPLY0GCHRADyL/QFLnzW2Vfh+wNvCz16Qvc9dCiJx9DtdTaf+P6i5rqKja9NWAqwEsIzwdHHg7+0T0kqYHrvSZEgHAn66+3vQtwRhQ8yUuNy+kIGYWd6c/913QZ9woa7Z5GqlNv9xhrpRLWoDwImpBzeGBtIi6KXZy07DiB6KlCTc0fPD1onIxHDRk15u5PNyrpddYnAstcjDCQVliBzbJXsLboqNcKggCZow35g0Fu6kIU+g1iK8nAkdUjGk6PlwOQsYJoiVZKw7uNSvloMzzqp6IBrNWPkBxdOzJseJ6+6bFdh8JRjSvaO73LD/94wAPy8IsLKrqqbSd3AA", "lace_cream": "data:image/webp;base64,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", "black_sheer": "data:image/webp;base64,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", "demo_mj": "data:image/webp;base64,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"};
    const V48_SOCK_OPTIONS = [
      { id: "bare", label: "🦶 Chân trần", desc: "Tự nhiên, thoáng chân" },
      { id: "white_rib", label: "🧦 Tất trắng nhún", desc: "Hàn Quốc năng động" },
      { id: "lace_cream", label: "🎀 Tất ren kem", desc: "Tiểu thư coquette" },
      { id: "black_sheer", label: "🖤 Tất đen mỏng", desc: "Sang chân, tôn da" }
    ];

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
        <button type="button" class="v48-znav-btn tryon-highlight" onclick="v48OpenTryOn('', event)">
          🧦 Phối Tất &amp; Thử Chân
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

    // ====== INTERACTIVE SOCK & FOOT TRY-ON STUDIO (CÁCH 1) ======
    window.v48OpenTryOn = function(sku, ev) {
      if (ev) { ev.stopPropagation(); ev.preventDefault(); }
      const availProds = (PRODUCTS || []).filter((p) => v44IsPkItem(p) && (!onlyInStock || getProductTotal(p) >= MIN_STOCK_V44));
      const targetP = availProds.find((p) => p.sku === sku) || availProds[0] || null;
      v48TryOnState.open = true;
      v48TryOnState.sku = targetP ? targetP.sku : "";
      v48TryOnState.showDemoSample = !targetP;
      document.body.classList.add("modal-open");
      v48RenderTryOnModal();
    };

    window.v48CloseTryOn = function() {
      v48TryOnState.open = false;
      document.body.classList.remove("modal-open");
      document.getElementById("v48TryOnModal")?.classList.remove("open");
    };

    window.v48SelectSock = function(sockId) {
      v48TryOnState.sock = sockId;
      v48RenderTryOnModal();
    };

    window.v48SelectTryOnShoe = function(sku) {
      v48TryOnState.sku = sku;
      v48TryOnState.showDemoSample = false;
      v48RenderTryOnModal();
    };

    window.v48SelectTryOnSize = function(sku, sz) {
      selectedVariantBySku[sku] = sz;
      v48RenderTryOnModal();
    };

    window.v48ToggleDemoSample = function() {
      v48TryOnState.showDemoSample = !v48TryOnState.showDemoSample;
      if (v48TryOnState.showDemoSample) v48TryOnState.sock = "lace_cream";
      v48RenderTryOnModal();
    };

    window.v48AddCurrentTryOnShoe = function(ev) {
      const availProds = (PRODUCTS || []).filter((p) => v44IsPkItem(p));
      const p = availProds.find((x) => x.sku === v48TryOnState.sku);
      if (!p || !Array.isArray(p.variants) || !p.variants.length) return;
      const sz = selectedVariantBySku[p.sku] || p.variants[0].size;
      const mx = getMaxStockForSkuSize(p.sku, sz);
      if (mx < 1) return;

      const vpPair = v44GetVarPricePair(p, sz);
      const fPrice = vpPair ? vpPair[1] : getProductSalePrice(p);
      const oPrice = vpPair ? Math.max(vpPair[0], vpPair[1]) : Math.max(Number(p.origPrice || 0), fPrice);
      const dPct = (oPrice > fPrice && fPrice > 0) ? Math.max(1, Math.round((1 - fPrice / oPrice) * 100)) : 0;

      const existing = (cart || []).find((c) => c.sku === p.sku && c.size === sz);
      if (existing) {
        if (existing.qty < mx) existing.qty += 1;
      } else {
        cart.push({
          sku: p.sku, name: p.name, size: sz, qty: 1,
          origPrice: oPrice, finalPrice: fPrice, discountPct: dPct,
          image: v48GetPrimaryImg(p)
        });
      }
      const stgEl = document.getElementById("v48TryOnStageBox");
      v48LastClickedThumb = {
        img: v48GetPrimaryImg(p),
        rect: stgEl ? stgEl.getBoundingClientRect() : null
      };
      if (typeof persistCart === "function") persistCart();
      updateCartBar();
      v48CloseTryOn();
    };

    const v48RenderTryOnModal = () => {
      let md = document.getElementById("v48TryOnModal");
      if (!md) {
        md = document.createElement("div");
        md.id = "v48TryOnModal";
        md.className = "v48-tryon-backdrop";
        md.addEventListener("click", (e) => { if (e.target === md) v48CloseTryOn(); });
        document.body.appendChild(md);
      }
      if (!v48TryOnState.open) {
        md.classList.remove("open");
        return;
      }

      const availProds = (PRODUCTS || []).filter((p) => v44IsPkItem(p) && (!onlyInStock || getProductTotal(p) >= MIN_STOCK_V44));
      const curP = availProds.find((p) => p.sku === v48TryOnState.sku) || availProds[0] || null;
      if (curP && !v48TryOnState.sku) v48TryOnState.sku = curP.sku;

      const sockId = v48TryOnState.sock || "lace_cream";
      const customFittedUrl = curP && curP.tryonMap && curP.tryonMap[sockId] ? curP.tryonMap[sockId] : "";
      const mainImgUrl = v48TryOnState.showDemoSample
        ? V48_SOCK_BASES.demo_mj
        : (customFittedUrl || V48_SOCK_BASES[sockId] || V48_SOCK_BASES.bare);

      const showPolaroidOverlay = Boolean(curP && !customFittedUrl && !v48TryOnState.showDemoSample);
      const curSz = curP && curP.variants && curP.variants.length
        ? (selectedVariantBySku[curP.sku] || curP.variants[0].size)
        : "";

      const sockBtnsHtml = V48_SOCK_OPTIONS.map((so) => `
        <button type="button" class="v48-sock-btn ${sockId === so.id ? "active" : ""}" onclick="v48SelectSock('${so.id}')">
          <img src="${V48_SOCK_BASES[so.id]}" alt="${so.label}">
          <span>${so.label}</span>
        </button>
      `).join("");

      const shoesStripHtml = availProds.length
        ? availProds.slice(0, 40).map((p) => `
            <div class="v48-shoe-mini ${curP && curP.sku === p.sku && !v48TryOnState.showDemoSample ? "active" : ""}" onclick="v48SelectTryOnShoe('${p.sku}')">
              <img src="${v48GetPrimaryImg(p)}" referrerpolicy="no-referrer" alt="${p.sku}">
              <div>${p.sku}</div>
            </div>
          `).join("")
        : `<div style="font-size:12px;color:#64748B;padding:6px;">Đang đồng bộ danh sách Giày Dép PK từ Sapo...</div>`;

      const sizeBtnsHtml = (curP && Array.isArray(curP.variants))
        ? curP.variants.map((v) => `
            <button type="button" class="v48-sz-pill ${v.size === curSz ? "active" : ""}" onclick="v48SelectTryOnSize('${curP.sku}', '${String(v.size).replace(/'/g, "\\'")}')">
              ${v.size}
            </button>
          `).join("")
        : "";

      md.innerHTML = `
        <div class="v48-tryon-dialog" role="dialog" aria-modal="true">
          <div class="v48-tryon-head">
            <div class="v48-tryon-title">🧦 Phòng Phối Tất &amp; Ướm Giày</div>
            <button type="button" class="v48-tryon-close" onclick="v48CloseTryOn()">✕</button>
          </div>
          <div class="v48-tryon-body">
            <div class="v48-tryon-stage" id="v48TryOnStageBox">
              <button type="button" class="v48-demo-ai-toggle" onclick="v48ToggleDemoSample()">
                ${v48TryOnState.showDemoSample ? "← Quay lại đôi đang chọn" : "✨ Xem mẫu xỏ AI (Mary Jane + Tất ren)"}
              </button>
              <img class="v48-tryon-main-img" src="${mainImgUrl}" alt="Phối tất & giày Havana">
              ${showPolaroidOverlay ? `
                <svg class="v48-tryon-arrow-svg" viewBox="0 0 80 60" xmlns="http://www.w3.org/2000/svg">
                  <path d="M72,38 C46,48 26,34 12,14" fill="none" stroke="#134E4A" stroke-width="2.6" stroke-linecap="round"/>
                  <path d="M10,24 L11,12 L23,16" fill="none" stroke="#134E4A" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
                <div class="v48-tryon-pin-card">
                  <img src="${v48GetPrimaryImg(curP)}" referrerpolicy="no-referrer" alt="${curP.sku}">
                  <div class="v48-tryon-pin-lbl">${curP.sku} • ${v44FmtVnd(getProductSalePrice(curP))}</div>
                </div>
              ` : ""}
            </div>

            <div style="font-size:12px;font-weight:800;color:#155E59;">1. Chọn kiểu Tất phối cùng bàn chân mẫu:</div>
            <div class="v48-sock-grid">${sockBtnsHtml}</div>

            <div style="font-size:12px;font-weight:800;color:#155E59;">2. Chọn mẫu Giày Dép đang còn tồn trên Sapo:</div>
            <div class="v48-shoe-strip">${shoesStripHtml}</div>

            ${curP ? `
              <div style="font-size:12px;font-weight:800;color:#155E59;">3. Chọn Phân loại / Size (${curP.sku} — ${curP.name}):</div>
              <div class="v48-tryon-sizes">${sizeBtnsHtml}</div>
              <button type="button" class="v48-tryon-add-btn" onclick="v48AddCurrentTryOnShoe(event)">
                🧺 Thả đôi ${curP.sku} (${curSz}) vào Rổ • ${v44FmtVnd(getProductSalePrice(curP))}
              </button>
            ` : ""}
          </div>
        </div>
      `;
      md.classList.add("open");
    };

    // === v55: HAVANA LUXURY EDITORIAL BOUTIQUE (MUTED SAGE-MIST CANVAS + BORDERLESS CAPSULES + APPLE GLASS BAG DOCK) ===
    const V53_ITEMS_PER_PAGE = 12; // 3 hang x 4 cot tren PC, 6 hang x 2 cot tren Mobile
    let v51CurrentPage = 1;
    let v51LastFilterSig = "";
    let v54SearchOpen = false;
    let v54QuickShopState = { open: false, sku: "", size: "", qty: 1, mediaIdx: 0, showSizeChart: false };

    if (!document.getElementById("v55LuxuryHavanaFonts")) {
      const fl = document.createElement("link");
      fl.id = "v55LuxuryHavanaFonts";
      fl.rel = "stylesheet";
      fl.href = "https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,500;0,600;0,700;1,500;1,600&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap";
      document.head.appendChild(fl);
    }

    if (!document.getElementById("v56LuxuryBoutiqueStyle")) {
      ["v51BookFlipStyle", "v52PaperSheetStyle", "v53StandardPagerStyle", "v54PkfuHavanaStyle", "v55LuxuryBoutiqueStyle"].forEach((id) => document.getElementById(id)?.remove());
      const ps = document.createElement("style");
      ps.id = "v56LuxuryBoutiqueStyle";
      ps.textContent = `
        /* ====== 1. LUXURY MUTED EUCALYPTUS / SAGE-MIST CANVAS (LOW-SATURATION HIGH-FASHION TONE) ====== */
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
        body:not(.is-admin) #v49BottomClearanceSpacer {
          height: 86px !important;
        }
        body.v56-chrome-ready:not(.is-admin) > header,
        body.v56-chrome-ready:not(.is-admin) .topbar,
        body.v56-chrome-ready:not(.is-admin) .site-header,
        body.v56-chrome-ready:not(.is-admin) #v44PromoBanner,
        body.v56-chrome-ready:not(.is-admin) #v48ZineNav,
        body:not(.is-admin) #v48ZineHero {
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

        /* Minimalist Floating Glass Search Bar */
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

        /* ====== 2. ULTRA-REFINED FROSTED CAPSULE TOP HEADER (PKFU ARCHITECTURE, LUXURY SPACING) ====== */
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
          transition: color 0.2s ease, opacity 0.2s ease;
          display: inline-flex;
          align-items: center;
          gap: 5px;
        }
        .v54-nav-link:hover { color: #0E1D1C; }
        .v54-nav-link.active {
          color: #0E1D1C;
          font-weight: 700;
        }
        .v54-nav-link.active::after {
          content: "";
          position: absolute;
          left: 0; right: 0; bottom: -2px;
          height: 1.5px;
          border-radius: 2px;
          background: #142E2C;
        }
        .v55-nav-count {
          font-size: 10px;
          color: #647D7B;
          font-weight: 600;
          letter-spacing: 0.02em;
          font-variant-numeric: tabular-nums;
        }
        .v54-brand-center {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          cursor: pointer;
          text-decoration: none;
          padding: 0 12px;
        }
        .v54-brand-wordmark {
          font-family: 'Plus Jakarta Sans', 'Be Vietnam Pro', sans-serif !important;
          font-size: 19px;
          font-weight: 800;
          letter-spacing: 0.24em;
          padding-left: 0.24em;
          color: #112624;
          line-height: 1;
        }

        /* ====== 3. HIGH-FASHION EDITORIAL HEADING (BREATHING SPACE + REFINED TYPOGRAPHY) ====== */
        .v54-editorial-intro {
          max-width: 560px;
          margin: 38px auto 34px;
          padding: 0 18px;
          text-align: center;
        }
        .v55-ed-eyebrow {
          font-size: 10px;
          font-weight: 700;
          letter-spacing: 0.22em;
          text-transform: uppercase;
          color: #4A6663;
          margin-bottom: 8px;
        }
        .v54-ed-title {
          font-family: 'Cormorant Garamond', 'Playfair Display', Georgia, serif !important;
          font-size: clamp(30px, 3.8vw, 40px);
          font-weight: 600;
          color: #102422;
          margin: 0 0 10px;
          letter-spacing: 0.01em;
          line-height: 1.1;
        }
        .v54-ed-desc {
          font-size: 12px;
          line-height: 1.72;
          color: #3D5452;
          font-weight: 500;
          margin: 0 auto;
          max-width: 470px;
          letter-spacing: 0.01em;
        }
        /* Monochrome Minimalist Combo Status Pill (No loud emojis or neon colors) */
        .v54-ed-live-pill {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 10px;
          flex-wrap: wrap;
          margin-top: 15px;
          padding: 6px 16px;
          border-radius: 999px;
          background: rgba(250, 250, 248, 0.76);
          backdrop-filter: blur(10px);
          border: 1px solid rgba(255, 255, 255, 0.85);
          font-size: 11.2px;
          font-weight: 600;
          letter-spacing: 0.02em;
          color: #163330;
        }
        .v55-live-dot {
          width: 6px;
          height: 6px;
          border-radius: 50%;
          background: #1B4D48;
          display: inline-block;
        }

        /* ====== 4. BORDERLESS SEAMLESS CAPSULE CARDS (GALLERY SHADOW + CLEAN EDITORIAL FOOT) ====== */
        body:not(.is-admin) #productGrid {
          display: grid !important;
          grid-template-columns: repeat(4, minmax(0, 1fr)) !important;
          gap: 34px 26px !important;
          align-items: stretch !important;
        }
        @media (max-width: 1023px) {
          body:not(.is-admin) #productGrid {
            grid-template-columns: repeat(3, minmax(0, 1fr)) !important;
            gap: 24px 18px !important;
          }
        }
        @media (max-width: 640px) {
          .v54-pill-header-wrap { padding: 10px 12px 0; }
          .v54-pill-header {
            grid-template-columns: 1fr;
            gap: 8px;
            border-radius: 22px;
            padding: 10px 14px;
          }
          .v54-brand-center { order: -1; }
          .v54-brand-wordmark { font-size: 16px; letter-spacing: 0.22em; }
          .v54-nav-group, .v54-nav-group.right {
            justify-content: center;
            gap: 14px;
          }
          .v54-nav-link { font-size: 9.8px; letter-spacing: 0.1em; }
          .v54-editorial-intro { margin: 22px auto 20px; }
          .v54-ed-desc { font-size: 11.3px; }
          body:not(.is-admin) main { padding: 2px 12px 18px !important; }
          body:not(.is-admin) #productGrid {
            grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
            gap: 16px 12px !important;
          }
        }

        /* Borderless Full-Bleed Capsule Card — Exact PKFU Silhouette */
        body:not(.is-admin) #productGrid > .v54-pkfu-card {
          position: relative !important;
          background: #FAF9F6 !important;
          border: none !important;
          border-radius: 24px !important;
          padding: 0 !important;
          box-shadow:
            0 20px 38px -12px rgba(15, 34, 32, 0.18),
            0 6px 16px -4px rgba(15, 34, 32, 0.08) !important;
          display: flex !important;
          flex-direction: column !important;
          overflow: hidden !important;
          cursor: pointer !important;
          transition: transform 0.36s cubic-bezier(0.16, 1, 0.3, 1), box-shadow 0.36s cubic-bezier(0.16, 1, 0.3, 1) !important;
        }
        body:not(.is-admin) #productGrid > .v54-pkfu-card::before {
          display: none !important;
          content: none !important;
        }
        body:not(.is-admin) #productGrid > .v54-pkfu-card:hover {
          transform: translateY(-6px) !important;
          box-shadow:
            0 28px 50px -12px rgba(15, 34, 32, 0.24),
            0 10px 22px -6px rgba(15, 34, 32, 0.11) !important;
        }

        .v54-pkfu-media {
          position: relative;
          width: 100%;
          aspect-ratio: 4 / 4.75;
          background: #EAEAE5;
          overflow: hidden;
          flex-shrink: 0;
        }
        /* Subtle editorial vignette softens raw warehouse floor photos & makes them look cohesive */
        .v54-pkfu-media::after {
          content: "";
          position: absolute;
          inset: 0;
          pointer-events: none;
          background: linear-gradient(180deg, rgba(16,36,34,0.02) 0%, rgba(16,36,34,0) 65%, rgba(16,36,34,0.04) 100%);
        }
        .v54-pkfu-media img {
          width: 100%;
          height: 100%;
          object-fit: cover;
          display: block;
          filter: contrast(1.02) saturate(0.98);
          transition: transform 0.55s cubic-bezier(0.16, 1, 0.3, 1);
        }
        .v54-pkfu-card:hover .v54-pkfu-media img {
          transform: scale(1.04);
        }
        .v54-in-cart-pill {
          position: absolute;
          top: 12px;
          left: 12px;
          z-index: 4;
          background: rgba(17, 38, 36, 0.82);
          color: #F6F6F2;
          font-size: 10px;
          font-weight: 600;
          letter-spacing: 0.06em;
          text-transform: uppercase;
          padding: 4px 10px;
          border-radius: 999px;
          backdrop-filter: blur(8px);
          font-variant-numeric: tabular-nums;
        }
        .v54-video-dot {
          position: absolute;
          top: 12px;
          right: 12px;
          z-index: 4;
          width: 26px;
          height: 26px;
          border-radius: 50%;
          background: rgba(255, 255, 255, 0.82);
          backdrop-filter: blur(6px);
          color: #162625;
          font-size: 9px;
          display: flex;
          align-items: center;
          justify-content: center;
        }
        .v54-hover-cta {
          position: absolute;
          left: 50%;
          bottom: 12px;
          transform: translateX(-50%) translateY(8px);
          opacity: 0;
          z-index: 4;
          background: rgba(250, 249, 246, 0.92);
          backdrop-filter: blur(10px);
          color: #112624;
          padding: 6px 15px;
          border-radius: 999px;
          font-size: 10.5px;
          font-weight: 700;
          letter-spacing: 0.08em;
          text-transform: uppercase;
          white-space: nowrap;
          box-shadow: 0 8px 20px rgba(15, 34, 32, 0.16);
          transition: opacity 0.25s ease, transform 0.25s ease;
          pointer-events: none;
        }
        .v54-pkfu-card:hover .v54-hover-cta {
          opacity: 1;
          transform: translateX(-50%) translateY(0);
        }

        /* Minimalist Alabaster White Label Strip (Short Clean Name + Tabular Price + Delicate Heart) */
        .v54-pkfu-foot {
          position: relative;
          background: #FAF9F6;
          padding: 14px 38px 16px 38px;
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          text-align: center;
          min-height: 66px;
          border-top: 1px solid rgba(16, 36, 34, 0.04);
          flex: 1;
        }
        .v54-pkfu-title {
          font-family: 'Plus Jakarta Sans', 'Be Vietnam Pro', sans-serif !important;
          font-size: 12.8px;
          font-weight: 600;
          color: #152625;
          letter-spacing: 0.01em;
          line-height: 1.35;
          max-width: 100%;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .v54-pkfu-price-row {
          margin-top: 3px;
          display: inline-flex;
          align-items: baseline;
          justify-content: center;
          gap: 6px;
          font-variant-numeric: tabular-nums;
        }
        .v54-pkfu-price {
          font-size: 11.5px;
          font-weight: 500;
          color: #617573;
          letter-spacing: 0.03em;
        }
        .v54-pkfu-orig {
          font-size: 10.5px;
          color: #9AA8A7;
          text-decoration: line-through;
        }
        .v54-pkfu-heart {
          position: absolute;
          right: 11px;
          top: 50%;
          transform: translateY(-50%);
          width: 30px;
          height: 30px;
          border: none;
          background: transparent;
          color: #4A5E5C;
          cursor: pointer;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          border-radius: 50%;
          transition: color 0.18s ease, background 0.18s ease, transform 0.18s ease;
        }
        .v54-pkfu-heart:hover {
          background: rgba(20, 46, 44, 0.06);
          color: #112624;
          transform: translateY(-50%) scale(1.1);
        }
        .v54-pkfu-heart.is-fav {
          color: #B91C47;
        }
        .v54-pkfu-heart svg {
          width: 15px;
          height: 15px;
          display: block;
        }

        @media (max-width: 640px) {
          body:not(.is-admin) #productGrid > .v54-pkfu-card {
            border-radius: 18px !important;
          }
          .v54-pkfu-foot { padding: 11px 30px 13px 12px; min-height: 56px; align-items: flex-start; text-align: left; }
          .v54-pkfu-title { font-size: 12px; }
          .v54-pkfu-price { font-size: 11px; }
          .v54-pkfu-heart { right: 6px; width: 28px; height: 28px; }
          .v54-pkfu-heart svg { width: 14px; height: 14px; }
          .v54-hover-cta { display: none; }
        }

        /* ====== 5. REFINED BOUTIQUE PAGINATION ====== */
        .v53-std-pager {
          display: flex; align-items: center; justify-content: center; gap: 8px;
          flex-wrap: wrap;
          margin: 34px 0 14px; padding: 6px 10px;
          user-select: none;
        }
        .v53-pg-btn {
          display: inline-flex; align-items: center; justify-content: center; gap: 5px;
          background: rgba(250, 249, 246, 0.85); color: #162625;
          backdrop-filter: blur(12px);
          border: 1px solid rgba(255, 255, 255, 0.85); border-radius: 999px;
          height: 36px; padding: 0 16px; font-size: 11.5px; font-weight: 600;
          letter-spacing: 0.06em; text-transform: uppercase;
          cursor: pointer; white-space: nowrap;
          box-shadow: 0 6px 18px rgba(15, 34, 32, 0.07);
          transition: all 0.2s ease;
        }
        .v53-pg-btn:hover:not(:disabled) {
          background: #142E2C; color: #F7F7F4; border-color: #142E2C;
        }
        .v53-pg-btn:disabled { opacity: 0.35; cursor: not-allowed; box-shadow: none; }
        .v53-pg-num {
          min-width: 36px; height: 36px; padding: 0 8px;
          border-radius: 50%; border: 1px solid rgba(255, 255, 255, 0.85);
          background: rgba(250, 249, 246, 0.85); color: #364A48;
          backdrop-filter: blur(12px);
          font-size: 12px; font-weight: 600; cursor: pointer;
          display: inline-flex; align-items: center; justify-content: center;
          font-variant-numeric: tabular-nums;
          box-shadow: 0 6px 18px rgba(15, 34, 32, 0.06);
          transition: all 0.2s ease;
        }
        .v53-pg-num:hover { background: #FFFFFF; color: #102422; }
        .v53-pg-num.active {
          background: #142E2C; color: #F7F7F4; border-color: #142E2C;
          box-shadow: 0 8px 20px rgba(15, 34, 32, 0.2);
        }
        .v53-pg-dots { color: #526967; font-weight: 600; font-size: 13px; padding: 0 4px; }

        /* ====== 6. EDITORIAL ATELIER FEATURE CAPSULE AT BOTTOM (PKFU "Наша Упаковка" EQUIVALENT) ====== */
        .v54-bottom-feature-wrap {
          max-width: 1180px;
          margin: 26px auto 12px;
          padding: 0 18px;
          display: flex;
          justify-content: center;
        }
        .v54-bottom-feature-card {
          width: 100%;
          max-width: 460px;
          background: #FAF9F6;
          border-radius: 24px;
          padding: 12px;
          box-shadow: 0 20px 42px -12px rgba(15, 34, 32, 0.18);
          display: grid;
          grid-template-columns: 152px 1fr;
          gap: 18px;
          align-items: center;
        }
        .v54-bf-img-box {
          width: 100%;
          aspect-ratio: 3 / 3.5;
          border-radius: 17px;
          background: linear-gradient(150deg, #E2ECEB 0%, #F1F5F4 100%);
          overflow: hidden;
          display: flex;
          align-items: center;
          justify-content: center;
          padding: 10px;
        }
        .v54-bf-img-box img {
          width: 100%;
          height: 100%;
          object-fit: contain;
          filter: drop-shadow(0 10px 16px rgba(15, 34, 32, 0.16));
        }
        .v54-bf-text {
          padding-right: 10px;
          color: #162625;
        }
        .v54-bf-text h3 {
          font-family: 'Cormorant Garamond', 'Playfair Display', serif !important;
          font-size: 20px;
          font-weight: 600;
          margin: 0 0 6px;
          color: #102422;
        }
        .v54-bf-text p {
          font-size: 11.5px;
          line-height: 1.62;
          color: #4F6664;
          margin: 0 0 12px;
          font-weight: 500;
        }
        .v54-bf-actions {
          display: flex;
          gap: 7px;
          flex-wrap: wrap;
        }
        .v54-bf-chip {
          background: #F0F3F2;
          color: #142E2C;
          border: 1px solid rgba(20, 46, 44, 0.12);
          border-radius: 999px;
          padding: 5px 12px;
          font-size: 10.5px;
          font-weight: 700;
          letter-spacing: 0.06em;
          text-transform: uppercase;
          cursor: pointer;
          transition: all 0.18s ease;
        }
        .v54-bf-chip:hover { background: #142E2C; color: #FAF9F6; }
        @media (max-width: 500px) {
          .v54-bottom-feature-card {
            grid-template-columns: 114px 1fr;
            gap: 14px;
            border-radius: 20px;
          }
        }

        /* ====== 7. APPLE-GRADE FROSTED GLASS FLOATING BAG PILL (REPLACES CARTOON WIRE BASKET!) ====== */
        body:not(.is-admin) .v48-basket-dock {
          width: min(94vw, 520px) !important;
          bottom: max(14px, env(safe-area-inset-bottom, 14px)) !important;
          z-index: 90 !important;
        }
        body:not(.is-admin) .v48-basket-dock.is-empty-bag {
          opacity: 0 !important;
          visibility: hidden !important;
          pointer-events: none !important;
          transform: translateX(-50%) translateY(20px) !important;
        }
        .v55-glass-bag-bar {
          pointer-events: auto;
          width: 100%;
          background: rgba(20, 43, 41, 0.88);
          backdrop-filter: blur(22px) saturate(150%);
          -webkit-backdrop-filter: blur(22px) saturate(150%);
          border: 1px solid rgba(255, 255, 255, 0.18);
          border-radius: 999px;
          padding: 8px 10px 8px 14px;
          box-shadow: 0 20px 44px rgba(10, 26, 24, 0.32);
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 12px;
          cursor: pointer;
          color: #F7F7F4;
          transition: transform 0.22s ease, box-shadow 0.22s ease;
        }
        .v55-glass-bag-bar:hover {
          transform: translateY(-2px);
          box-shadow: 0 24px 50px rgba(10, 26, 24, 0.38);
        }
        .v55-glass-bag-bar.v48-basket-jiggle {
          animation: v55PillPulse 0.42s cubic-bezier(0.22, 1, 0.36, 1);
        }
        @keyframes v55PillPulse {
          0% { transform: scale(1); }
          45% { transform: scale(1.035); }
          100% { transform: scale(1); }
        }
        .v55-gb-thumbs {
          display: flex;
          align-items: center;
          flex-shrink: 0;
        }
        .v55-gb-thumb {
          width: 34px;
          height: 34px;
          border-radius: 50%;
          overflow: hidden;
          border: 1.5px solid rgba(255, 255, 255, 0.88);
          background: #EAEAE5;
          margin-left: -10px;
          box-shadow: 0 3px 8px rgba(0,0,0,0.22);
          position: relative;
        }
        .v55-gb-thumb:first-child { margin-left: 0; }
        .v55-gb-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
        .v55-gb-info {
          display: flex;
          flex-direction: column;
          min-width: 0;
          flex: 1;
        }
        .v55-gb-title {
          font-size: 12.5px;
          font-weight: 700;
          color: #FAF9F6;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
          font-variant-numeric: tabular-nums;
          letter-spacing: 0.01em;
        }
        .v55-gb-sub {
          font-size: 10.8px;
          font-weight: 500;
          color: #B4D6D3;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .v55-gb-cta {
          flex-shrink: 0;
          background: #FAF9F6;
          color: #112624;
          border: none;
          border-radius: 999px;
          padding: 9px 16px;
          font-size: 11.2px;
          font-weight: 800;
          letter-spacing: 0.06em;
          text-transform: uppercase;
          cursor: pointer;
          white-space: nowrap;
          transition: background 0.18s ease;
        }
        .v55-gb-cta:hover { background: #E3ECEB; }

        /* ====== 8. LUXURY BOUTIQUE QUICK-SHOP MODAL ====== */
        .v54-qs-backdrop {
          position: fixed;
          inset: 0;
          z-index: 2147483200;
          background: rgba(12, 26, 25, 0.56);
          backdrop-filter: blur(10px);
          -webkit-backdrop-filter: blur(10px);
          display: none;
          align-items: center;
          justify-content: center;
          padding: 16px;
        }
        .v54-qs-backdrop.open { display: flex !important; }
        .v54-qs-dialog {
          position: relative;
          width: 100%;
          max-width: 780px;
          max-height: 90dvh;
          background: #FAF9F6;
          border: 1px solid rgba(255, 255, 255, 0.85);
          border-radius: 26px;
          box-shadow: 0 32px 70px rgba(8, 20, 19, 0.36);
          overflow: hidden;
          display: grid;
          grid-template-columns: 1.05fr 0.95fr;
          animation: v46PopIn 0.26s cubic-bezier(0.16, 1, 0.3, 1);
        }
        .v54-qs-close {
          position: absolute;
          top: 14px;
          right: 14px;
          z-index: 20;
          width: 34px;
          height: 34px;
          border-radius: 50%;
          border: none;
          background: rgba(20, 46, 44, 0.08);
          color: #142E2C;
          font-size: 15px;
          font-weight: 700;
          cursor: pointer;
          display: flex;
          align-items: center;
          justify-content: center;
          transition: background 0.18s ease;
        }
        .v54-qs-close:hover { background: rgba(20, 46, 44, 0.16); }
        .v54-qs-media-col {
          background: #EAEAE5;
          position: relative;
          display: flex;
          flex-direction: column;
          justify-content: space-between;
          min-height: 360px;
          overflow: hidden;
        }
        .v54-qs-main-stage {
          position: relative;
          width: 100%;
          flex: 1;
          min-height: 300px;
          display: flex;
          align-items: center;
          justify-content: center;
          overflow: hidden;
        }
        .v54-qs-main-stage img,
        .v54-qs-main-stage video {
          width: 100%;
          height: 100%;
          max-height: 490px;
          object-fit: cover;
          display: block;
        }
        .v54-qs-nav-arr {
          position: absolute;
          top: 50%;
          transform: translateY(-50%);
          width: 34px;
          height: 34px;
          border-radius: 50%;
          border: none;
          background: rgba(250, 249, 246, 0.88);
          color: #142E2C;
          font-size: 16px;
          font-weight: 700;
          cursor: pointer;
          box-shadow: 0 4px 14px rgba(0,0,0,0.12);
          z-index: 6;
        }
        .v54-qs-nav-arr.prev { left: 12px; }
        .v54-qs-nav-arr.next { right: 12px; }
        .v54-qs-thumbs {
          display: flex;
          gap: 8px;
          padding: 10px 14px;
          background: rgba(250, 249, 246, 0.86);
          overflow-x: auto;
          scrollbar-width: none;
        }
        .v54-qs-thumbs::-webkit-scrollbar { display: none; }
        .v54-qs-thumb {
          width: 46px;
          height: 46px;
          border-radius: 10px;
          overflow: hidden;
          border: 1.5px solid transparent;
          cursor: pointer;
          flex-shrink: 0;
          background: #FFFFFF;
          padding: 0;
          opacity: 0.68;
          transition: opacity 0.16s ease, border-color 0.16s ease;
        }
        .v54-qs-thumb.active { border-color: #142E2C; opacity: 1; }
        .v54-qs-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }

        .v54-qs-info-col {
          padding: 26px 26px 22px;
          background: #FAF9F6;
          overflow-y: auto;
          display: flex;
          flex-direction: column;
          gap: 14px;
        }
        .v54-qs-sku-row {
          display: flex;
          align-items: center;
          gap: 8px;
          padding-right: 34px;
        }
        .v54-qs-sku-tag {
          background: #EAEFED;
          color: #142E2C;
          font-size: 10.5px;
          font-weight: 700;
          letter-spacing: 0.08em;
          text-transform: uppercase;
          padding: 4px 10px;
          border-radius: 999px;
        }
        .v54-qs-promo-tag {
          background: #F3ECEE;
          color: #881337;
          font-size: 10.5px;
          font-weight: 700;
          letter-spacing: 0.04em;
          padding: 4px 10px;
          border-radius: 999px;
        }
        .v54-qs-name {
          font-family: 'Cormorant Garamond', 'Playfair Display', serif !important;
          font-size: 24px;
          font-weight: 600;
          color: #102422;
          line-height: 1.2;
          margin: 0;
        }
        .v54-qs-price-box {
          display: flex;
          align-items: baseline;
          gap: 10px;
          font-variant-numeric: tabular-nums;
        }
        .v54-qs-price-sale {
          font-size: 19px;
          font-weight: 700;
          color: #142E2C;
        }
        .v54-qs-price-orig {
          font-size: 13px;
          color: #94A3B8;
          text-decoration: line-through;
        }
        .v54-qs-sec-lbl {
          font-size: 11px;
          font-weight: 700;
          letter-spacing: 0.08em;
          text-transform: uppercase;
          color: #4F6664;
          margin-bottom: 8px;
          display: flex;
          align-items: center;
          justify-content: space-between;
        }
        .v54-qs-sizes {
          display: flex;
          flex-wrap: wrap;
          gap: 7px;
        }
        .v54-qs-sz-btn {
          border: 1px solid #D0DBD9;
          background: #FFFFFF;
          color: #263A38;
          border-radius: 10px;
          padding: 8px 14px;
          font-size: 12px;
          font-weight: 600;
          cursor: pointer;
          transition: all 0.16s ease;
        }
        .v54-qs-sz-btn:hover {
          border-color: #142E2C;
        }
        .v54-qs-sz-btn.active {
          background: #142E2C;
          color: #FAF9F6;
          border-color: #142E2C;
        }
        .v54-qs-qty-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          padding-top: 4px;
        }
        .v54-qs-stepper {
          display: inline-flex;
          align-items: center;
          border: 1px solid #D0DBD9;
          border-radius: 999px;
          background: #FFFFFF;
          overflow: hidden;
        }
        .v54-qs-stepper button {
          width: 34px;
          height: 34px;
          border: none;
          background: transparent;
          color: #142E2C;
          font-size: 15px;
          font-weight: 600;
          cursor: pointer;
        }
        .v54-qs-stepper span {
          min-width: 30px;
          text-align: center;
          font-size: 13px;
          font-weight: 700;
          color: #142E2C;
          font-variant-numeric: tabular-nums;
        }
        .v54-qs-actions {
          display: flex;
          flex-direction: column;
          gap: 8px;
          margin-top: auto;
          padding-top: 8px;
        }
        .v54-qs-add-btn {
          width: 100%;
          padding: 13px 18px;
          border: none;
          border-radius: 999px;
          background: #142E2C;
          color: #FAF9F6;
          font-size: 12px;
          font-weight: 700;
          letter-spacing: 0.08em;
          text-transform: uppercase;
          cursor: pointer;
          box-shadow: 0 10px 24px rgba(16, 36, 34, 0.22);
          transition: background 0.18s ease, transform 0.18s ease;
        }
        .v54-qs-add-btn:hover { background: #1E423F; transform: translateY(-1px); }
        .v54-qs-sub-btns {
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 8px;
        }
        .v54-qs-sec-btn {
          padding: 9px 12px;
          border-radius: 999px;
          border: 1px solid #D0DBD9;
          background: #FFFFFF;
          color: #142E2C;
          font-size: 11px;
          font-weight: 600;
          cursor: pointer;
          text-align: center;
          transition: border-color 0.16s ease, background 0.16s ease;
        }
        .v54-qs-sec-btn:hover { border-color: #142E2C; background: #F2F5F4; }

        @media (max-width: 720px) {
          .v54-qs-backdrop { align-items: flex-end; padding: 0; }
          .v54-qs-dialog {
            grid-template-columns: 1fr;
            max-height: 90dvh;
            border-radius: 24px 24px 0 0;
            border-bottom: none;
            overflow-y: auto;
          }
          .v54-qs-media-col { min-height: 240px; max-height: 300px; }
          .v54-qs-main-stage { min-height: 200px; }
          .v54-qs-main-stage img, .v54-qs-main-stage video { max-height: 255px; object-fit: contain; }
          .v54-qs-info-col { padding: 18px 18px calc(22px + env(safe-area-inset-bottom, 0px)); overflow-y: visible; }
          .v54-qs-name { font-size: 21px; }
        }
      `;
      document.head.appendChild(ps);
    }

    // Override `v48RenderVisualBasketDock` with Sleek Apple-Glass Floating Bag Pill (Zero cartoon wire clutter!)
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
        subTxt = en
          ? "Add 1 more pair for 1 Free 0đ gift pair"
          : "Chọn thêm 1 đôi nữa để được tặng 0đ 1 đôi";
      } else if (st.freeCount > 0) {
        subTxt = en
          ? `Gifted ${st.freeCount} pair(s) (-${v44FmtVnd(st.giftDiscount)})${st.isFreeship ? " • Freeship" : ""}`
          : `Đã tặng ${st.freeCount} đôi 0đ (-${v44FmtVnd(st.giftDiscount)})${st.isFreeship ? " • Đã Freeship" : ""}`;
      } else {
        subTxt = en
          ? `Add ${3 - st.mod3} more pair(s) for Buy 2 Get 1`
          : `Thêm ${3 - st.mod3} đôi để nhận Mua 2 Tặng 1`;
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

    // Short, Chic Editorial Title on Card (e.g., "Giày Búp Bê · PK1186", "Dép Đế Cao · PK1187" — NEVER ugly "..." truncation!)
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
        if (rx.test(lower) && raw.length > 18) {
          return `${label} · ${code}`;
        }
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
      if (v54SearchOpen && inp) {
        setTimeout(() => inp.focus(), 40);
      }
    };

    // Render Luxury Frosted Pill Header + Editorial Serif Intro + Bottom Atelier Capsule
    const v54RenderPkfuChrome = () => {
      if (document.body.classList.contains("is-admin")) return;
      const mainEl = document.querySelector("main");
      if (!mainEl) return;

      const en = currentLang === "EN";
      const st = v44CalcCombo(typeof cart !== "undefined" ? cart : []);
      const allCnt = (PRODUCTS || []).filter((p) => v44IsPkItem(p) && getProductTotal(p) >= MIN_STOCK_V44).length;
      const qVal = (document.getElementById("searchInput")?.value || "").trim();
      if (qVal && !v54SearchOpen) {
        v54SearchOpen = true;
        document.body.classList.add("v54-search-active");
      }

      // 1. Top Frosted Capsule Header (Clean Wordmark without loud circle sticker)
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
            <button type="button" class="v54-nav-link" onclick="v48OpenTryOn('', event)">
              ${en ? "TRY-ON" : "PHỐI TẤT"}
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

      // 2. Centered High-Fashion Editorial Intro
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
          gTxt = en
            ? `Select 2 more pairs to receive 1 complimentary 0đ pair`
            : `Chọn thêm 2 đôi để nhận đặc quyền tặng 0đ 1 đôi`;
        } else if (st.mod3 === 2) {
          gTxt = en
            ? `1 pair away — your lowest-priced pair becomes 0đ complimentary`
            : `Chọn thêm 1 đôi nữa — đôi giá thấp nhất sẽ được tặng 0đ`;
        } else {
          gTxt = en
            ? `${st.freeCount} complimentary pair(s) applied (-${v44FmtVnd(st.giftDiscount)})`
            : `Đã áp dụng tặng ${st.freeCount} đôi 0đ (-${v44FmtVnd(st.giftDiscount)})`;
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

      // 3. Bottom Editorial Atelier Feature Card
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
            <img src="${HAVANA_STICKER_BAG_URI}" alt="Havana Footwear Collection">
          </div>
          <div class="v54-bf-text">
            <h3>${en ? "Havana Styling Studio" : "Trải Nghiệm Phối Đồ"}</h3>
            <p>${en
              ? "Select any silhouette to choose your exact color & size, or preview sock pairings in our interactive fitting room."
              : "Chạm vào từng thiết kế để chọn phân loại Màu / Size thực tế tại cửa hàng hoặc ướm thử trong Phòng Phối Tất."}</p>
            <div class="v54-bf-actions">
              <button type="button" class="v54-bf-chip" onclick="v48OpenTryOn('', event)">${en ? "Try-On Studio" : "Phối Tất"}</button>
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

    // ====== QUICK-SHOP & GALLERY CAPSULE MODAL CONTROLLERS ======
    window.v54OpenQuickShop = function(sku, ev) {
      if (ev && ev.target && ev.target.closest && ev.target.closest(".v54-pkfu-heart")) return;
      const p = (PRODUCTS || []).find((x) => x.sku === sku);
      if (!p) return;
      const cardEl = ev && ev.currentTarget ? ev.currentTarget : document.querySelector(`.v54-pkfu-card[data-sku="${sku}"]`);
      if (cardEl) {
        const im = cardEl.querySelector("img");
        if (im) v48LastClickedThumb = { img: im.currentSrc || im.src || "", rect: im.getBoundingClientRect() };
      }
      const defSz = (selectedVariantBySku[p.sku] && p.variants.some((v) => v.size === selectedVariantBySku[p.sku]))
        ? selectedVariantBySku[p.sku]
        : (p.variants[0] ? p.variants[0].size : "Freesize");
      selectedVariantBySku[p.sku] = defSz;
      v54QuickShopState = { open: true, sku: p.sku, size: defSz, qty: 1, mediaIdx: 0, showSizeChart: false };
      document.body.classList.add("modal-open");
      v54RenderQuickShopModal();
      v48SyncModalOverlayState();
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
      const mx = Math.max(1, getMaxStockForSkuSize(p.sku, sz));
      if (v54QuickShopState.qty > mx) v54QuickShopState.qty = mx;
      v54RenderQuickShopModal();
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
      v54QuickShopState.showSizeChart = false;
      v54QuickShopState.mediaIdx = ((idx % media.length) + media.length) % media.length;
      v54RenderQuickShopModal();
    };

    window.v54ToggleQsSizeChart = function() {
      v54QuickShopState.showSizeChart = !v54QuickShopState.showSizeChart;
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

      const stageImg = document.querySelector("#v54QuickShopModal .v54-qs-main-stage img");
      if (stageImg) {
        v48LastClickedThumb = { img: v48GetPrimaryImg(p), rect: stageImg.getBoundingClientRect() };
      }

      if (typeof persistCart === "function") persistCart();
      v54CloseQuickShop();
      updateCartBar();
      v53RenderPageGrid(false);
    };

    const v54RenderQuickShopModal = () => {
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
      const sz = v54QuickShopState.size || (p.variants[0] && p.variants[0].size) || "Freesize";
      const vpPair = v44GetVarPricePair(p, sz);
      const saleP = vpPair ? vpPair[1] : getProductSalePrice(p);
      const origP = vpPair ? Math.max(vpPair[0], vpPair[1]) : Math.max(Number(p.origPrice || 0), saleP);

      const media = v54GetAllMediaForProduct(p);
      const mIdx = Math.min(media.length - 1, Math.max(0, v54QuickShopState.mediaIdx || 0));
      const curM = v54QuickShopState.showSizeChart && p.sizeChart
        ? { type: "image", url: p.sizeChart }
        : media[mIdx];

      const stageMediaHtml = curM.type === "video"
        ? `<video src="${v54EscHtml(curM.url)}" poster="${v54EscHtml(curM.thumb)}" autoplay muted loop playsinline controls></video>`
        : `<img src="${v54EscHtml(curM.url)}" referrerpolicy="no-referrer" alt="${v54EscHtml(p.name)}">`;

      const thumbsHtml = media.length > 1
        ? `<div class="v54-qs-thumbs">
            ${media.map((m, i) => `
              <button type="button" class="v54-qs-thumb ${!v54QuickShopState.showSizeChart && i === mIdx ? "active" : ""}" onclick="v54SetQsMedia(${i})">
                <img src="${v54EscHtml(m.thumb)}" referrerpolicy="no-referrer" alt="">
              </button>
            `).join("")}
          </div>`
        : "";

      const sizesHtml = (p.variants || []).map((v) => {
        const escSz = String(v.size).replace(/\\/g, "\\\\").replace(/'/g, "\\'");
        return `<button type="button" class="v54-qs-sz-btn ${v.size === sz ? "active" : ""}" onclick="v54SelectQsSize('${escSz}')">${v54EscHtml(v.size)}</button>`;
      }).join("");

      md.innerHTML = `
        <div class="v54-qs-dialog" role="dialog" aria-modal="true">
          <button type="button" class="v54-qs-close" onclick="v54CloseQuickShop()" aria-label="Đóng">✕</button>

          <div class="v54-qs-media-col">
            <div class="v54-qs-main-stage">
              ${media.length > 1 && !v54QuickShopState.showSizeChart ? `
                <button type="button" class="v54-qs-nav-arr prev" onclick="v54SetQsMedia(${mIdx - 1})">‹</button>
                <button type="button" class="v54-qs-nav-arr next" onclick="v54SetQsMedia(${mIdx + 1})">›</button>
              ` : ""}
              ${stageMediaHtml}
            </div>
            ${thumbsHtml}
          </div>

          <div class="v54-qs-info-col">
            <div class="v54-qs-sku-row">
              <span class="v54-qs-sku-tag">${v54EscHtml(code)}</span>
              <span class="v54-qs-promo-tag">${en ? "Buy 2 Get 1 Free" : "Mua 2 Tặng 1"}</span>
            </div>

            <h2 class="v54-qs-name">${v54EscHtml(p.name || code)}</h2>

            <div class="v54-qs-price-box">
              <span class="v54-qs-price-sale">${v44FmtVnd(saleP)}</span>
              ${origP > saleP ? `<span class="v54-qs-price-orig">${v44FmtVnd(origP)}</span>` : ""}
            </div>

            <div>
              <div class="v54-qs-sec-lbl">
                <span>${en ? "Color / Size" : "Phân loại Màu / Size"}</span>
                ${p.sizeChart ? `<button type="button" style="border:none;background:none;color:#142E2C;font-weight:700;font-size:11px;cursor:pointer;text-decoration:underline;" onclick="v54ToggleQsSizeChart()">${v54QuickShopState.showSizeChart ? "← Ảnh sản phẩm" : "Bảng size"}</button>` : ""}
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
                <button type="button" class="v54-qs-sec-btn" onclick="v54CloseQuickShop(); v48OpenTryOn('${code}', event)">
                  ${en ? "Try-On Studio" : "Phối Tất & Thử Chân"}
                </button>
                <button type="button" class="v54-qs-sec-btn" onclick="v48ToggleFav('${code}', event)">
                  ${isFav ? "♥ Đã Yêu Thích" : "♡ Lưu Yêu Thích"}
                </button>
              </div>
            </div>
          </div>
        </div>
      `;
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

    // Build Borderless Luxury Capsule Card DOM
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
          ${p.video ? `<span class="v54-video-dot" title="Video">▶</span>` : ""}
          <img src="${v54EscHtml(imgUrl)}" loading="lazy" decoding="async" referrerpolicy="no-referrer" alt="${v54EscHtml(p.name || code)}">
          <span class="v54-hover-cta">${en ? "Select Size" : "Chọn Size"}</span>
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
            for sk_id, sk_keys in (
                ("bare", ("bare", "chantran", "chan_tran")),
                ("white_rib", ("white_rib", "tattrang", "tat_trang", "white")),
                ("lace_cream", ("lace_cream", "tatren", "tat_ren", "lace")),
                ("black_sheer", ("black_sheer", "tatden", "tat_den", "black")),
            ):
                if any(k in fn_low for k in sk_keys):
                    ent["tryon"].setdefault(sk_id, enc)
                    break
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
        f"### ✅ Đồng bộ v56 — Chuyên trang Giày Dép PK 10–13/12 ({now_st})",
        f"- **👠 Tổng mẫu Giày Dép PK đủ tổng tồn 5 kho `> 3` (`≥ {MIN_TOTAL_STOCK}`):** `{len(kept_list)}` mẫu *(Đồng bộ ngầm 3 cửa hàng + Kho tổng Havana + Kho Havana Online, tự động xóa mẫu ≤ 3)*",
        f"- **Chính sách:** {src_note} • Freeship từ 299K",
        "",
        "| Mã PK | Phân loại | Tên Giày Dép trên Sapo | Giá gốc | Giá hiển thị | Tổng tồn |",
        "| :--- | :--- | :--- | ---: | ---: | :---: |",
    ]
    for it in kept_list:
        tot_q = sum(calc_3_stores_qty(v["stocks"]) for v in (it.get("variants") or []))
        lines.append(f"| `{it.get('sku')}` | Giày dép | {it.get('name')} | {int(it.get('origPrice') or 0):,}đ | **{int(it.get('salePrice') or 0):,}đ** | {tot_q} |")
    print(f"[+] Hoan tat v56 (ONLY PK GIAY DEP): {len(kept_list)} ma Giay Dep!")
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
# === HET FILE V56 ===
