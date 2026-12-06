const WebSocket = require('ws');

const CDP_URL = 'ws://127.0.0.1:9222/devtools/page/4E38A96406702514ACEF98EA17C26EE4';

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
    }, 30000);
  });
}

async function main() {
  ws.onopen = async () => {
    console.log('Connected to Meta AI page');
    
    // Just try a simple eval with long timeout
    try {
      const result = await cdpSend('Runtime.evaluate', {
        expression: 'document.title',
        returnByValue: true,
        awaitPromise: true
      });
      console.log('TITLE:', result.result.result.value);
    } catch(e) {
      console.error('Eval error:', e.message);
    }
    
    ws.close();
    process.exit(0);
  };
  
  ws.onerror = (e) => { console.error('WS Error:', e.message); ws.close(); process.exit(1); };
  ws.onclose = () => console.log('WS closed');
  
  setTimeout(() => { console.error('TIMEOUT'); ws.close(); process.exit(1); }, 45000);
}

main().catch(e => console.error('Main error:', e));
