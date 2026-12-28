const WebSocket = require('ws');

const targets = await (await fetch("http://127.0.0.1:9222/json/list")).json()
const metaTab = targets.find(t => t.url && t.url.includes("meta.ai")) || targets[0]
if (!metaTab) throw new Error("No Meta AI tab open in Default profile")
const CDP_URL = metaTab.webSocketDebuggerUrl

const ws = new WebSocket(CDP_URL);
let messageId = 0;

function cdpSend(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++messageId;
    ws.send(JSON.stringify({ id, method, params }));
    pending.set(id, { resolve, reject });
    setTimeout(() => {
      if (pending.has(id)) {
        pending.delete(id);
        reject(new Error('Timeout for ' + method));
      }
    }, 5000);
  });
}

const pending = new Map();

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
    
    try {
      await cdpSend('Runtime.enable', {});
      console.log('Runtime enabled');
      
      const title = await cdpEval('document.title');
      console.log('TITLE:', title);
    } catch(e) {
      console.error('Eval error:', e.message);
    }
    
    ws.close();
    process.exit(0);
  };
  
  ws.onerror = (e) => { console.error('WS Error:', e.message); ws.close(); process.exit(1); };
  ws.onclose = () => console.log('WS closed');
  
  setTimeout(() => { console.error('TIMEOUT'); ws.close(); process.exit(1); }, 15000);
}

main().catch(e => console.error('Main error:', e));
