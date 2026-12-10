// Cloudflare Pages Function: /api/stock (v42 ONLY PK Accessories 10-13/12)
const MIN_TOTAL_STOCK = 6; // Tong 5 kho > 5 (>= 6)
const MIN_VARIANT_STOCK = 1;
const VALID_5_WAREHOUSES = new Set(["wh_havana", "wh_online", "wh_pct", "wh_auco", "wh_leduan"]);
const EXCLUDED_SKUS = new Set(["LEN374", "QJ358"]);
const GITHUB_REPO_SLUG = "moonchuyensi-cmd/havana-sale";

function isPkSku(code) {
  return /^PK\d{1,5}$/i.test(String(code || "").trim());
}

function classifyPkSub(name, sub, variants) {
  const szJoin = Array.isArray(variants) ? variants.map((v) => String((v && v.size) || "")).join(" ") : "";
  const nm = String(name || "").toLowerCase();
  const h = (String(sub || "") + " " + nm).toLowerCase();
  const hasBagHatWord = /(túi\b|tui\s*xach|tui\s*da|tui\s*deo|\bví\b|balo|ba\s*lô|clutch|tote|đeo\s*chéo|đeo\s*vai|kẹp\s*nách|cầm\s*tay|xách\s*tay|cardholder|\bmũ\b|\bnón\b|kẹp\s*tóc|cột\s*tóc|băng\s*đô|khăn|thắt\s*lưng|dây\s*nịt|\btất\b|\bvớ\b|mắt\s*kính|\bkính\b|vòng\s*tay|lắc\s*tay|\bnhẫn\b|bông\s*tai|khuyên\s*tai|dây\s*chuyền|cài\s*áo|móc\s*khóa|móc\s*treo|\bcharm\b)/i.test(nm)
    || /(túi\s*xách|balo|\bví\b|\bmũ\b|\bnón\b|kẹp\s*tóc|trang\s*sức|thắt\s*lưng|mắt\s*kính)/i.test(String(sub || "").toLowerCase());
  const startsWithExplicitShoe = /^\s*(giày|giay|dép|dep|guốc|guoc|sandal|xăng\s*đan|sục\b|boot|bốt|sneaker|loafer|mary\s*jane|oxford)\b/i.test(nm);
  if (hasBagHatWord && !startsWithExplicitShoe) return ["OTHER_PK", "Khác"];
  const hasShoeWord = /(giày|giay|dép|dep|guốc|guoc|sandal|xăng\s*đan|sục\b|giày\s*sục|dép\s*sục|boot|bốt|cao\s*gót|giày\s*búp\s*bê|giay\s*bup\s*be|sneaker|loafer|mary\s*jane|oxford|mule|slip[\s\-]*on|slingback|dép\s*tông|xỏ\s*ngón|lê\s*nơ|dép\s*quai|quai\s*hậu|đế\s*bệt|đế\s*xuồng|đế\s*cao|mũi\s*vuông|mũi\s*nhọn)/i.test(h);
  const hasShoeSize = /(^|\D)(35|36|37|38|39|40)(\D|$)/.test(szJoin);
  if (hasShoeWord || hasShoeSize) return ["PK_GIAY_DEP", "Giày dép"];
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
      if (Array.isArray(p.customImages) && p.customImages.length > 0) {
        p.images = p.customImages;
        p.image = p.customImages[0];
        p.hasCustomMedia = true;
      } else if (Array.isArray(p.sapoImages) && p.sapoImages.length > 0) {
        p.customImages = [];
        p.images = p.sapoImages;
        p.image = p.sapoImages[0];
        p.hasCustomMedia = false;
      }
      p.variants = filterVars(p.variants);
      return p.salePrice > 0 && p.variants.length > 0 && calcTot(p) >= MIN_TOTAL_STOCK;
    });
  }
  payload.sync_source = "v45_only_pk_footwear";
  return new Response(JSON.stringify(payload), {
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store, max-age=0" }
  });
}
