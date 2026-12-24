// The toolbar grants one tab per connection. No automatic tab switching.
let socket, tabId, url, busy = false;
function close() { socket?.close(); socket = null; if (tabId) chrome.action.setBadgeText({text:'',tabId}).catch(()=>{}); }
chrome.tabs.onRemoved.addListener(id => { if (id===tabId) close(); });
chrome.tabs.onUpdated.addListener((id,change) => {
  if (id===tabId && (change.status==='loading' || change.url)) close();
});
chrome.runtime.onMessage.addListener(({key,id,stop},sender,send) => {
  if (sender.url !== chrome.runtime.getURL('popup.html')) return;
  close();
  if (stop) { send('Disconnected'); return; }
  connect(key,id,send).catch(() => send('Unable to pair'));
  return true;
});
async function connect(key,id,send) {
  const tab = await chrome.tabs.get(id);
  if (!tab.active || tab.incognito || !/^https?:\/\//.test(tab.url) || !/^[0-9a-f]{32}$/.test(key)) {
    send('Use a regular webpage and the current pairing code.'); return;
  }
  tabId=id; url=tab.url;
  const ws = socket = new WebSocket('ws://127.0.0.1:17647');
  ws.onclose = () => { if (socket===ws) { close(); send('Check the pairing code and tray setting.'); } };
  ws.onmessage = async ({data}) => {
    if (socket!==ws || data==='keepalive') return;
    if (/^[0-9a-f]{48}$/.test(data)) {
      const enc = new TextEncoder();
      const secret = await crypto.subtle.importKey('raw',enc.encode(key),{name:'HMAC',hash:'SHA-256'},false,['sign']);
      const sig = await crypto.subtle.sign('HMAC',secret,enc.encode(data));
      ws.send(Array.from(new Uint8Array(sig),n=>n.toString(16).padStart(2,'0')).join(''));
    } else if (data==='ready') {
      chrome.action.setBadgeText({text:'ON',tabId:id});
      send('Paired for this page. Navigation revokes access.');
    } else if (!busy) {
      busy=true;
      let result=null;
      try { result=await capture(ws,id,JSON.parse(data).title); }
      catch (e) { if (e.message==='sensitive') result='sensitive'; }
      finally { busy=false; }
      if (socket===ws && ws.readyState===1) ws.send(JSON.stringify(result));
    }
  };
}
async function capture(ws,id,title) {
  const target={tabId:id};
  const call=(method,args={})=>chrome.debugger.sendCommand(target,method,args);
  const verify=async () => {
    const tab=await chrome.tabs.get(id);
    if (ws!==socket || !tab.active || tab.url!==url || !tab.title || !title.startsWith(tab.title) ||
        !(await chrome.windows.get(tab.windowId)).focused || tab.incognito) throw Error('changed');
  };
  await verify();
  await chrome.debugger.attach(target,'1.3');
  try {
    await verify();
    // Fixed inspection only. No page scripts, HTML or cookies sent to the companion.
    const {root}=await call('DOM.getDocument',{depth:0});
    const {nodeId}=await call('DOM.querySelector',{nodeId:root.nodeId,
      selector:'input[type=password],input[autocomplete^=cc-],input[autocomplete=one-time-code],embed[type="application/pdf"]'});
    if (nodeId) throw Error('sensitive');
    const size=async()=> (await call('Page.getLayoutMetrics')).cssContentSize;
    // The debugger notice can resize the page asynchronously. Wait for stable
    // dimensions and give already requested fonts and lazy content time to settle.
    let previous=await size(), stable=0;
    for (let n=0;n<10 && stable<3;n++) {
      await new Promise(resolve=>setTimeout(resolve,180));
      await verify();
      const next=await size();
      stable=previous.width===next.width && previous.height===next.height ? stable+1 : 0;
      previous=next;
    }
    if (stable<3) return null;
    const {width,height}=previous;
    if (width>3000 || height>16000 || width*height>30000000) return null;
    // No scrolling or viewport resizing. Sticky elements are painted once.
    const frames=[];
    let bytes=0;
    for (let y=0;y<height;) {
      await verify();
      const h=height-y>2100 ? 2000 : height-y;
      const {data}=await call('Page.captureScreenshot',{format:'jpeg',quality:95,
        captureBeyondViewport:true,fromSurface:true,clip:{x:0,y,width,height:h,scale:1}});
      bytes+=data.length;
      if (bytes>10500000) return null;
      frames.push(data);
      y+=h;
    }
    await verify();
    const end=await size();
    // Chromium may exclude a classic scrollbar only for the first metrics read.
    // A changed document height is always a reflow and invalidates the tile set.
    return Math.abs(end.width-width)<=24 && end.height===height ? frames : null;
  } finally { await chrome.debugger.detach(target).catch(()=>{}); }
}
