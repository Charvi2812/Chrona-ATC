'use client';

import { useEffect, useState } from 'react';

export default function Intro() {
  const [visible, setVisible] = useState(true);
  useEffect(() => { const fallback = setTimeout(() => setVisible(false), 12000); return () => clearTimeout(fallback); }, []);
  if (!visible) return null;
  return <section className="intro" aria-label="Chrona ATC introduction">
    <video className="intro-video" src="/chrona-intro.mp4" autoPlay playsInline preload="auto" onEnded={() => setVisible(false)} />
    <button className="skip" type="button" onClick={() => setVisible(false)}>Skip intro <span>↗</span></button>
  </section>;
}
