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
    setTimeout(() => {
      if (pending.has(id)) {
        pending.delete(id);
        reject(new Error('Timeout for ' + method));
      }
    }, 10000);
  });
}

async function main() {
  ws.onopen = async () => {
    console.log('Connected');
    
    // Try Page.enable first
    try {
      await cdpSend('Page.enable', {});
      console.log('Page enabled');
    } catch(e) {
      console.error('Page.enable error:', e.message);
    }
    
    // Then try Runtime.enable
    try {
      await cdpSend('Runtime.enable', {});
      console.log('Runtime enabled');
    } catch(e) {
      console.error('Runtime.enable error:', e.message);
    }
    
    await new Promise(r => setTimeout(r, 1000));
    
    // Try to get document title
    try {
      const result = await cdpSend('Runtime.evaluate', {
        expression: 'document.title',
        returnByValue: true
      });
      console.log('Title:', result.result.result.value);
    } catch(e) {
      console.error('Eval error:', e.message);
    }
    
    ws.close();
    process.exit(0);
  };
  
  ws.onerror = (e) => { console.error('WS Error:', e.message); ws.close(); process.exit(1); };
  ws.onclose = () => console.log('WS closed');
  
  setTimeout(() => { console.error('TIMEOUT'); ws.close(); process.exit(1); }, 20000);
}

main().catch(e => console.error('Main error:', e));
