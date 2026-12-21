'use client';

import { createContext, useContext, useEffect, useRef, useState } from 'react';

const Amazon = createContext(null);
const currency = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 });
const money = value => value == null ? null : currency.format(value / 100);
const missing = 'Not available';

function localSignIn() {
  return location.protocol === 'http:' && ['localhost', '127.0.0.1'].includes(location.hostname);
}

function loadAmazonLogin() {
  if (window.amazon?.Login) return Promise.resolve(window.amazon.Login);
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    const timer = setTimeout(failed, 15000);
    function failed() {
      clearTimeout(timer);
      delete window.onAmazonLoginReady;
      script.remove();
      reject(new Error());
    }
    window.onAmazonLoginReady = () => {
      clearTimeout(timer);
      delete window.onAmazonLoginReady;
      resolve(window.amazon.Login);
    };
    script.onerror = failed;
    script.src = 'https://assets.loginwithamazon.com/sdk/na/login1.js';
    script.referrerPolicy = 'origin';
    document.getElementById('amazon-root').appendChild(script);
  });
}

export function AmazonProvider({ api, dialog, submit, chatId, busy, children }) {
  const [account, setAccount] = useState(null);
  const [pending, setPending] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState('');
  const [selection, setSelection] = useState([]);
  const popup = useRef(null);
  const version = useRef(0);
  const loading = useRef(false);

  async function request(path, body, method = 'POST') {
    const response = await api('/api/amazon/' + path, { method, cache: 'no-store',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!response.ok) throw new Error(String(response.status));
    return response.json();
  }

  async function update(path, body, method) {
    if (!path && (loading.current || popup.current)) return;
    loading.current = true;
    const id = ++version.current;
    if (path) setPending(true);
    setError('');
    try {
      if (path) await request(path, body, method);
      const status = await request('status', undefined, 'GET');
      if (id === version.current) {
        setAccount(status);
        if (!status.enabled) setSelection([]);
      }
      return status;
    } catch {
      setError('Connection Failed. Please try again.');
      if (path) {
        try { setAccount(await request('status', undefined, 'GET')); } catch {}
      }
      return null;
    } finally {
      if (id === version.current) {
        loading.current = false;
        if (!popup.current) setPending(false);
      }
    }
  }

  function cancel(message = 'Amazon sign-in cancelled.') {
    popup.current?.win?.close();
    popup.current = null;
    setWaiting(false);
    setPending(false);
    setError(message);
  }

  function finish(auth, result) {
    if (auth !== popup.current) return;
    if (result?.error === 'access_denied') return cancel();
    if (!result?.code || result.error || result.state !== auth.state) {
      return cancel('Amazon sign-in did not finish. Please try again.');
    }
    popup.current = null;
    setWaiting(false);
    update('complete', { state: auth.state, code: result.code });
  }

  function openLogin() {
    const auth = popup.current;
    if (!auth?.options) return;
    try {
      setWaiting(true);
      window.amazon.Login.authorize(auth.options, result => finish(auth, result));
    } catch {
      cancel('Allow the Amazon sign-in window and try again.');
    }
  }

  async function connect() {
    if (popup.current || pending) return;
    const local = localSignIn();
    const win = local ? null : window.open('about:blank', '_blank', 'popup,width=520,height=700');
    if (!local && !win) return setError('Allow the Amazon sign-in window and try again.');
    const auth = { win, expires: Date.now() + 600000 };
    popup.current = auth;
    setPending(true);
    setError('');
    try {
      const data = await request('connect');
      if (popup.current !== auth) return;
      if (local && data.options?.state && data.clientId) {
        const login = await loadAmazonLogin();
        if (popup.current !== auth) return;
        auth.state = data.options.state;
        auth.options = { ...data.options, popup: true, interactive: 'always', pkce: true };
        login.setClientId(data.clientId);
        // A slow SDK download can outlast the browser's popup activation window.
        if (navigator.userActivation?.isActive === false) setWaiting(true);
        else openLogin();
        return;
      }
      if (local) return cancel('Restart the Chrona backend to use local Amazon sign-in.');
      const url = new URL(data.url);
      if (url.origin !== 'https://www.amazon.com' ||
          url.searchParams.get('redirect_uri') !== location.origin + '/amazon/callback') {
        return cancel('Open Chrona at the configured Amazon sign-in address.');
      }
      auth.state = url.searchParams.get('state');
      win.location.replace(url.href);
    } catch (e) {
      if (popup.current !== auth) return;
      if (e.message === '429') return cancel('Please wait a minute before trying Amazon again.');
      if (e.message === '400') return cancel('Check the Chrona address and port in AMAZON_SETUP.md.');
      cancel('Could not open Amazon sign-in. Check your connection and allow pop-ups, then try again.');
    }
  }

  useEffect(() => { setSelection([]); }, [chatId]);
  useEffect(() => {
    const receive = event => {
      const auth = popup.current;
      if (!auth?.win || event.source !== auth.win || event.origin !== location.origin ||
          event.data?.type !== 'amazon-oauth' || auth.state !== event.data.state) return;
      finish(auth, event.data);
    };
    const interval = setInterval(() => {
      if (popup.current?.win?.closed) {
        cancel('Amazon sign-in window closed.');
      } else if (popup.current && Date.now() >= popup.current.expires) {
        cancel('Amazon sign-in timed out. Please try again.');
      }
    }, 1300);
    const observer = new MutationObserver(() => { if (dialog.current?.open && !popup.current) update(); });
    observer.observe(dialog.current, { attributes: true, attributeFilter: ['open'] });
    window.addEventListener('message', receive);
    return () => {
      observer.disconnect();
      clearInterval(interval);
      window.removeEventListener('message', receive);
      popup.current?.win?.close();
      popup.current = null;
    };
  }, [dialog]);

  return <Amazon.Provider value={{ account, pending, error, connect, update, selection, setSelection,
    waiting, openLogin, cancel, busy, submit, dialog }}><div id="amazon-root" />{children}</Amazon.Provider>;
}

function SignInHelp() {
  const { account, waiting, openLogin, cancel } = useContext(Amazon);
  if (!account?.configured || (account.connected && !account.expired) || !localSignIn()) return null;
  return <>
    <small>For local sign-in, add <strong>{location.origin}</strong> to Allowed JavaScript Origins in Amazon Web Settings.</small>
    {waiting && <div className="amazon-row">
      <button onClick={openLogin}>Open sign-in window</button>
      <button onClick={() => cancel()}>Cancel sign-in</button>
    </div>}
  </>;
}

export function AmazonSettings() {
  const { account: a, pending, error, connect, update } = useContext(Amazon);
  const state = pending ? 'Connecting…' : !a ? 'Checking connection…' : !a.configured ? 'Configuration Required'
    : a.expired ? 'Authentication Expired' : !a.connected ? 'Not Connected'
    : a.enabled ? 'Connected · Enabled' : 'Connected · Disabled';
  return <section className="amazon-settings" aria-label="Amazon Shopping">
    <div className="amazon-row"><h3>Amazon Shopping</h3>
      {a?.connected && <button disabled={pending} onClick={() => update('disconnect', undefined, 'DELETE')}>Disconnect Amazon</button>}
    </div>
    <p>{a && !a.catalog ? 'Search Amazon India by budget, colour or size and compare specs you share in chat.'
      : 'Discover products, find the best options within your budget and compare products directly through Chrona.'}</p>
    <strong role="status">{state}{a?.account && ' · …' + a.account}</strong>
    {a?.configured && (!a.connected || a.expired ? <button className="spotify-primary" disabled={pending} onClick={connect}>
      {a.expired ? 'Reconnect Amazon' : 'Connect Amazon'}</button> :
      <label className="spotify-enable"><input type="checkbox" checked={a.enabled} disabled={pending}
        onChange={e => update('enable', { enabled: e.target.checked })} /> Enable Amazon Shopping</label>)}
    <SignInHelp />
    {a && <small>{!a.configured ? 'Configure Login with Amazon on the backend. See AMAZON_SETUP.md.'
      : !a.catalog ? 'Limited Access · Check live prices and ratings on Amazon.'
      : 'Amazon India · Live catalog configured. Availability depends on Amazon approval.'}</small>}
    {error && <p role="alert">{error} <button onClick={() => update()}>Refresh status</button></p>}
  </section>;
}

function External({ href, children }) {
  return <a href={href} target="_blank" rel="sponsored noopener noreferrer">{children}</a>;
}

function Picture({ item }) {
  const [failed, setFailed] = useState(false);
  return item.image && !failed ? <img src={item.image} loading="lazy" referrerPolicy="no-referrer"
    onError={() => setFailed(true)} alt={item.name} /> : <span className="amazon-placeholder">Image unavailable</span>;
}

function Rating({ item }) {
  return item.rating != null ? <span>★ {item.rating}{item.ratings != null && ' (' + item.ratings + ')'}</span> : missing;
}

function Product({ item, index, filters }) {
  const { selection, setSelection, busy } = useContext(Amazon);
  const selected = selection.includes(item.asin);
  return <article>
    <External href={item.url}><Picture item={item} /></External>
    <small>{index + 1} · {item.brand || 'Amazon India'}</small>
    <h4>{item.name}</h4>
    <div className="amazon-row"><strong>{money(item.price) || missing}</strong>
      {item.original > item.price && <del>{money(item.original)}</del>}
      {!!item.discount && <span>{item.discount}% off</span>}</div>
    {filters?.max_price > 0 && item.price && item.price * filters.quantity <= filters.max_price && <small>Within Budget</small>}
    {item.labels?.map(label => <small key={label}>{label}</small>)}
    {item.rating != null && <Rating item={item} />}
    <p>{item.availability || missing}</p>
    {(item.features.length > 0 || Object.keys(item.specs).length > 0) && <details><summary>Specifications</summary>
      {Object.entries(item.specs).map(([key,v]) => <p key={key}>{key} · {v}</p>)}
      {item.features.map((f,i) => <p key={i}>{f}</p>)}</details>}
    <External href={item.url}>View on Amazon</External>
    <button disabled={busy || (!selected && selection.length === 2)} aria-pressed={selected}
      onClick={() => setSelection(selected ? selection.filter(id => id !== item.asin) : [...selection, item.asin])}>
      {selected ? 'Remove from Compare' : 'Add to Compare'}</button>
  </article>;
}

const rows = {
  Apparel: ['Fabric', 'Fit', 'Color', 'Size', 'Material'],
  Shoes: ['Upper material', 'Sole material', 'Size', 'Closure type'],
  Computers: ['Processor', 'Graphics', 'RAM', 'Storage', 'Display', 'Battery', 'Weight'],
  Electronics: ['Battery', 'Processor', 'Connectivity', 'Performance', 'Display', 'Storage']
};

function Comparison({ task }) {
  const products = task.products;
  const type = products.map(p => p.name).join(' ');
  const category = /laptop|macbook/i.test(type) ? 'Computers' : /hoodie|shirt|dress/i.test(type) ? 'Apparel'
    : /shoe|sneaker/i.test(type) ? 'Shoes' : task.category;
  const fields = task.manual ? ['Features'] :
    ['Brand', 'Price', 'Rating', ...rows[category] || rows.Electronics, 'Warranty', 'Features', 'Availability'];
  function value(p, key) {
    if (key === 'Price') return money(p.price) || missing;
    if (key === 'Rating') return <Rating item={p} />;
    if (key === 'Features') return p.features.join(' · ') || missing;
    const k = key.toLowerCase().replaceAll(' ', '');
    return p[k] || Object.entries(p.specs).find(([name]) => name.toLowerCase().includes(k))?.[1] ||
      p.features.find(f => f.toLowerCase().includes(key.toLowerCase())) || missing;
  }
  return <div className="amazon-table" tabIndex={0}><table><caption>Product comparison</caption>
    <thead><tr><th scope="col">Product</th>{products.map((p,i) => <th key={i} scope="col">
      {p.url && <External href={p.url}><Picture item={p} /></External>}{p.name}</th>)}</tr></thead>
    <tbody>{fields.map(k => <tr key={k}><th scope="row">{k}</th>
      {products.map((p,i) => <td key={i}>{value(p,k)}</td>)}</tr>)}
      {!task.manual && <tr><th>Listing</th>{products.map(p => <td key={p.asin}><External href={p.url}>View on Amazon</External></td>)}</tr>}
    </tbody></table></div>;
}

function WebComparison({ text }) {
  if (!text) return null;
  const clean = value => String(value || missing).replace(/<br\s*\/?\s*>/gi, ' · ').replace(/\s+/g, ' ').trim();
  const products = text.products || [];
  const rows = [
    ['Ratings and review count', p => clean(p.rating)],
    ['Review consensus', p => clean(p.reviewSummary)],
    ['Strengths', p => (p.strengths || []).map(clean).join(' · ') || missing],
    ['Weaknesses', p => (p.weaknesses || []).map(clean).join(' · ') || missing],
    ['Sources', p => (p.sources || []).filter(s => /^https:\/\//.test(s.url)).map(s => s)]
  ];
  return <section className="amazon-web-comparison" aria-label="Web review comparison">
    <h4>Web reviews and ratings</h4>
    <div className="amazon-table amazon-review-table" tabIndex={0}><table>
      <thead><tr><th scope="col">What reviewers say</th>{products.map((p, i) => <th key={i} scope="col">{clean(p.name)}</th>)}</tr></thead>
      <tbody>{rows.map(([label, value]) => <tr key={label}><th scope="row">{label}</th>{products.map((p, i) => <td key={i}>
        {label === 'Sources' ? (value(p).length ? <ul>{value(p).map((source, j) => <li key={j}>
          <a href={source.url} target="_blank" rel="noopener noreferrer">{clean(source.title)}</a>
        </li>)}</ul> : missing) : value(p)}
      </td>)}</tr>)}</tbody>
    </table></div>
    {text.verdict && <p className="amazon-web-verdict"><strong>Verdict:</strong> {clean(text.verdict)}</p>}
  </section>;
}

function Gate({ task, retry }) {
  const { account, pending, error, update, connect, busy, dialog } = useContext(Amazon);
  useEffect(() => { update(); }, []);
  if (task.action === 'setup' && !account?.configured) return <button onClick={() => dialog.current.showModal()}>Check Add-ons</button>;
  const linked = account?.connected && !account.expired;
  return <>
    <button disabled={pending || busy} onClick={async () => {
      if (!linked) return connect();
      if (account.enabled || (await update('enable', { enabled: true }))?.enabled) retry();
    }}>{pending ? 'Connecting…' : !linked ? 'Connect Amazon' : account.enabled ? 'Resume shopping request' : 'Enable Amazon Shopping'}</button>
    <SignInHelp />
    {error && <p role="alert">{error}</p>}
  </>;
}

export function AmazonMessage({ message, previous }) {
  const { selection, setSelection, submit, busy } = useContext(Amazon);
  const task = message.taskResult;
  const products = task.products || [];
  const [stale, setStale] = useState(false);
  useEffect(() => {
    if (!task.asOf) return;
    const timer = setTimeout(() => setStale(true), Math.max(0, Date.parse(task.asOf) + 3600000 - Date.now()));
    return () => clearTimeout(timer);
  }, [task.asOf]);
  const catalog = !task.manual && products.length > 0;
  return <section className="amazon-chat">
    <small>AMAZON SHOPPING · INDIA</small>
    <p>{message.text}</p>
    {task.action && <Gate task={task} retry={() => submit(previous?.text)} />}
    {task.filters && <small>{[task.filters.quantity > 1 && task.filters.quantity + ' units',
      task.filters.min_price > 0 && 'From ' + money(task.filters.min_price),
      task.filters.max_price > 0 && (task.filters.approximate ? 'Around ' : 'Up to ') + money(task.filters.max_price),
      task.filters.min_rating > 0 && task.filters.min_rating + '+ stars', task.filters.sort.replaceAll('_', ' ')].filter(Boolean).join(' · ')}</small>}
    {catalog && !stale && <small>As an Amazon Associate I earn from qualifying purchases. Checked {new Date(task.asOf).toLocaleString()}.</small>}
    {!stale && (task.type === 'amazon_comparison' ? <Comparison task={task} /> : products.length > 0 &&
      <div className="amazon-grid">{products.map((p,i) => <Product key={p.asin} item={p} filters={task.filters} index={i} />)}</div>)}
    {!stale && task.webComparison && <WebComparison text={task.webComparison} />}
    {catalog && !stale && <>
      {selection.length === 2 && <button disabled={busy} onClick={() => {
        submit('Compare ' + selection.join(' and ')); setSelection([]);
      }}>Compare selected</button>}
      <small>Product prices and availability are accurate as of the date/time indicated and are subject to change. Any price and availability information displayed on Amazon.in at the time of purchase will apply to the purchase of this product.</small>
      <small>CERTAIN CONTENT THAT APPEARS IN THIS APPLICATION COMES FROM AMAZON SELLER SERVICES PRIVATE LIMITED. THIS CONTENT IS PROVIDED ‘AS IS’ AND IS SUBJECT TO CHANGE OR REMOVAL AT ANY TIME.</small>
    </>}
    {task.url && <External href={task.url}>{catalog && !stale ? 'View More on Amazon' : 'Search on Amazon'}</External>}
    {task.links?.map((url,i) => <External key={i} href={url}>Open on Amazon · {i+1}</External>)}
    {(stale || task.type === 'amazon_history') && previous?.text && <button disabled={busy}
      onClick={() => submit(task.ids?.length === 2 && !task.url ? 'Compare ' + task.ids.join(' and ') : previous.text)}>Refresh Amazon results</button>}
  </section>;
}

export function ShoppingProgress({ text }) {
  if (!/amazon|shop|buy|₹|under |compare|dikha|budget|colour|hoodie|earbuds|दिखा|तुलना/i.test(text)) return <div className="message assistant" role="status">Thinking...</div>;
  return <div role="status" className="amazon-progress">
    {/compare|तुलना/i.test(text) ? 'Preparing the comparison…' : 'Checking shopping options…'}<div /><div /></div>;
}
