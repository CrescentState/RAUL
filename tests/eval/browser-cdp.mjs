import fs from 'node:fs';
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const socket = new WebSocket(input.ws);
await new Promise((resolve, reject) => {socket.onopen = resolve; socket.onerror = reject;});
const reply = new Promise((resolve, reject) => {
  socket.onmessage = event => {
    const data = JSON.parse(event.data);
    if (data.id !== 1) return;
    if (data.error || data.result?.exceptionDetails) reject(new Error(JSON.stringify(data)));
    else resolve(data.result);
  };
});
socket.send(JSON.stringify({id: 1, method: input.method || 'Runtime.evaluate', params: input.params || {
  expression: input.expression, awaitPromise: input.awaitPromise || false, returnByValue: true
}}));
console.log(JSON.stringify(await reply));
socket.close();
