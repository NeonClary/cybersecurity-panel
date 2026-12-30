import React, { useEffect, useState } from 'react';

const FALLBACK = 'vunknown · unknown · built unknown';

let cachedLabel = '';
let pending = null;

function loadBuildStamp() {
  if (cachedLabel) return Promise.resolve(cachedLabel);
  if (!pending) {
    const apiUrl = process.env.REACT_APP_API_URL || '';
    pending = fetch(`${apiUrl}/version`)
      .then((resp) => (resp.ok ? resp.json() : null))
      .then((data) => {
        cachedLabel = (data && data.label) || FALLBACK;
        return cachedLabel;
      })
      .catch(() => {
        cachedLabel = FALLBACK;
        return cachedLabel;
      });
  }
  return pending;
}

const BuildStamp = ({ className = '' }) => {
  const [label, setLabel] = useState(cachedLabel);

  useEffect(() => {
    let cancelled = false;
    loadBuildStamp().then((text) => {
      if (!cancelled) setLabel(text);
    });
    return () => { cancelled = true; };
  }, []);

  if (!label) return null;
  return <p className={`build-stamp ${className}`.trim()}>{label}</p>;
};

export default BuildStamp;
