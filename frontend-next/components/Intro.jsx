'use client';

import { useEffect, useRef, useState } from 'react';

export default function Intro() {
  const [visible, setVisible] = useState(true);
  const video = useRef(null);
  useEffect(() => { if (/^#(pair|google)\//.test(location.hash)) {setVisible(false);return;} video.current?.play().catch(() => {}); const fallback = setTimeout(() => setVisible(false), 12000); return () => clearTimeout(fallback); }, []);
  if (!visible) return null;
  return <section className="intro" aria-label="Chrona ATC introduction">
    <video ref={video} className="intro-video" src="/chrona-intro-web.mp4" autoPlay muted playsInline preload="auto" onEnded={() => setVisible(false)} />
    <button className="skip" type="button" onClick={() => setVisible(false)}>Skip intro <span>↗</span></button>
  </section>;
}
