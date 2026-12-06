const WebSocket = require('ws');

const targets = await (await fetch("http://127.0.0.1:9222/json/list")).json()
const metaTab = targets.find(t => t.url && t.url.includes("meta.ai")) || targets[0]
if (!metaTab) throw new Error("No Meta AI tab open in Default profile")
const CDP_URL = metaTab.webSocketDebuggerUrl

const ws = new WebSocket(CDP_URL);
let messageId = 0;
const pending = new Map();

function cdpSend(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++messageId;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

function cdpEval(expr) {
  return cdpSend('Runtime.evaluate', {
    expression: expr,
    returnByValue: true,
    awaitPromise: true
  }).then(r => r.result.result.value);
}

async function main() {
  ws.onopen = async () => {
    console.log('Connected to CDP');
    
    await cdpSend('Runtime.enable', {});
    
    await new Promise(r => setTimeout(r, 2000));
    
    const info = await cdpEval('document.title + " | " + document.location.href');
    console.log('Page:', info);
    
    const bodyText = await cdpEval('document.body.innerText.slice(0, 3000)');
    console.log('Body text preview:', bodyText);
    
    const inputInfo = await cdpEval(
      "(() => { const ta = document.querySelector('textarea'); if (!ta) return null; return { tagName: ta.tagName, placeholder: ta.placeholder, className: ta.className, id: ta.id, offsetParent: !!ta.offsetParent, valueLength: ta.value ? ta.value.length : 0 }; })()"
    );
    console.log('Input info:', JSON.stringify(inputInfo));
    
    const msg = "I'm building BusinessNewsApp, an InShorts-style news aggregator for entrepreneurs.\n\nSYMPTOMS I need help with:\n1. Search input not visible under \"Today \\u2022 50 stories\" header\n2. Filter pills not visible (should show: All, Economic Conditions, Business Operations & Costs, Technology & Innovation Landscape, More, Clear All)\n3. Stored \\u00a3 symbol showing as \\u00c2\u00a3 in some summaries (backend/DB encoding issue)\n\nTECH STACK:\n- FastAPI backend on http://127.0.0.1:8000\n- Single-file HTML/JS frontend at frontend/index.html\n- SQLite database at data/businessnews.db (~524 stories)\n- 7 category tabs: Markets & Investing, Policy & Regulation, Industry & Infrastructure, Leadership & People, Technology & Innovation, Global Economy, Entrepreneurship\n- 18 industry filters\n- 10 impact dimensions\n\nBACKEND ENDPOINTS:\n- GET /stories?q= — search (verified working)\n- GET /categories — 7 categories with story counts\n- GET /industries — 18 industries  \n- GET /impact-dimensions — 10 impact dims\n- GET /stories — returns 50 stories per page\n\nCURRENT FRONTEND STATE (index.html):\n- body: display:flex, flex-direction:column\n- .topnav: position:fixed, top:0, height:44px\n- .header-strip: margin-top:44px, max-width:720px, centered\n- .feed: flex:1, max-width:720px, centered\n- .card: bordered, rounded\n- .summary: white-space:nowrap, text-overflow:ellipsis, overflow:hidden\n- .headline: -webkit-line-clamp:2\n\nJS STATE:\n- state.impact, state.category, state.search, state.offset\n- state.bookmarkMode, state.bookmarks\n- loadMore() fetches /stories?limit=50&offset=0 with optional &impact=, &category=, &q= params\n- resetFeed() clears and reloads\n- renderPills() builds filter pills from impactDims\n\nThe /stories API returns items with: id, headline, summary_60, source_url, source_name, impact_tags, impact_dims, category_name, industry_name\n\nPROBLEM: The header-strip and feed are not both visible. The feed may be overlapping the header-strip. Need help debugging why search input and filter pills aren't visible despite being in the DOM.\n\nCurrent cardHTML renders each story with:\n- article.slot > div.card > div.card-body\n- source line, h2.headline > a, p.summary (1-line nowrap), div.meta (impact tags)\n\nPlease help me debug why search input and filter pills aren't visible despite being in the DOM, and how to fix the \\u00a3 → \\u00c2\u00a3 encoding issue in stored summaries (backend DB has Â£ in 7 stories, frontend now has cleanText() guard).";
    
    console.log('Typing message...');
    
    await cdpEval(
      "(() => { const ta = document.querySelector('textarea'); if (ta) { ta.focus(); return true; } return false; })()"
    );
    
    await cdpEval(
      "(() => { const ta = document.querySelector('textarea'); ta.value = arguments[0]; ta.dispatchEvent(new Event('input', { bubbles: true })); return ta.value.length; })(" + JSON.stringify(msg) + ")"
    ).then(len => console.log('Typed', len, 'chars'));
    
    await new Promise(r => setTimeout(r, 1000));
    
    const sendResult = await cdpEval(
      "(() => { const btns = Array.from(document.querySelectorAll('button')); const send = btns.find(b => { const lab = (b.getAttribute('aria-label') || b.textContent || '').trim(); return lab === 'Send'; }); if (!send) return 'NO SEND BTN'; if (send.disabled) return 'SEND DISABLED'; send.click(); return 'CLICKED SEND'; })()"
    );
    console.log('Send result:', sendResult);
    
    await new Promise(r => setTimeout(r, 3000));
    
    const afterText = await cdpEval('document.body.innerText.slice(-2000)');
    console.log('Page after send:', afterText);
  };
  
  ws.onerror = (e) => console.error('WS Error:', e);
  ws.onclose = () => console.log('WS closed');
}

main().catch(e => console.error('Main error:', e));
