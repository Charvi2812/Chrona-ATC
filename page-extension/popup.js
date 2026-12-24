async function pair(stop) {
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  const key=document.getElementById('key');
  document.getElementById('status').textContent=await chrome.runtime.sendMessage({id:tab.id,key:key.value.trim(),stop});
  key.value='';
}
document.getElementById('pair').onclick=()=>pair(false);
document.getElementById('stop').onclick=()=>pair(true);