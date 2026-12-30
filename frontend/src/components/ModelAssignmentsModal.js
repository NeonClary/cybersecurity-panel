import React, { useCallback, useEffect, useState } from 'react';
import ReactDOM from 'react-dom';
import { Cpu, X } from 'lucide-react';

const overlay = {
  position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.5)',
  display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1200,
};

const modal = {
  background: 'var(--bg-primary, #fff)', borderRadius: 16, width: 560,
  maxWidth: '95vw', maxHeight: '85vh', overflow: 'hidden',
  boxShadow: 'var(--shadow-xl, 0 20px 40px rgba(0,0,0,0.2))',
  display: 'flex', flexDirection: 'column',
};

/**
 * Which model powers the orchestrator and each expert advisor.
 */
const ModelAssignmentsModal = ({ authToken, onClose }) => {
  const [payload, setPayload] = useState(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      const resp = await fetch(`${process.env.REACT_APP_API_URL || ''}/models/assignments`, {
        headers: authToken ? { Authorization: `Bearer ${authToken}` } : {},
      });
      if (!resp.ok) throw new Error(`Could not load models (${resp.status})`);
      setPayload(await resp.json());
    } catch (err) {
      setError(err.message || 'Could not load models');
    }
  }, [authToken]);

  useEffect(() => { load(); }, [load]);

  const assign = async (target, provider) => {
    setSaving(target);
    setError('');
    try {
      const resp = await fetch(`${process.env.REACT_APP_API_URL || ''}/models/assignments`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(authToken ? { Authorization: `Bearer ${authToken}` } : {}),
        },
        body: JSON.stringify({ target, provider }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(data.detail || `Could not switch (${resp.status})`);
      setPayload(data);
    } catch (err) {
      setError(typeof err.message === 'string' ? err.message : 'Could not switch');
    } finally {
      setSaving('');
    }
  };

  const options = payload?.options || [];
  const rows = [
    payload?.orchestrator
      ? { id: 'orchestrator', name: 'Orchestrator', provider: payload.orchestrator.provider, model: payload.orchestrator.model }
      : null,
    ...(payload?.advisors || []).map((advisor) => ({
      id: advisor.id,
      name: advisor.name,
      provider: advisor.provider,
      model: advisor.model,
    })),
  ].filter(Boolean);

  return ReactDOM.createPortal(
    <div style={overlay} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }} role="dialog" aria-modal="true" aria-label="Advisor models">
      <div style={modal}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '16px 20px', borderBottom: '1px solid var(--border-primary, #e2e8f0)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Cpu size={18} />
            <strong>Models</strong>
          </div>
          <button type="button" onClick={onClose} aria-label="Close" style={{ border: 'none', background: 'transparent', cursor: 'pointer', minHeight: 44, minWidth: 44 }}>
            <X size={18} />
          </button>
        </div>
        <div style={{ padding: 20, overflowY: 'auto' }}>
          <p style={{ marginTop: 0, color: 'var(--text-secondary, #64748b)', fontSize: 13 }}>
            The orchestrator writes starter questions and routes the panel. Each expert advisor can use a different model.
          </p>
          {error ? <p style={{ color: '#dc2626' }}>{error}</p> : null}
          {!payload && !error ? <p>Loading models…</p> : null}
          {rows.map((row) => (
            <label key={row.id} style={{ display: 'grid', gridTemplateColumns: '1fr 1.2fr', gap: 12, alignItems: 'center', marginBottom: 12 }}>
              <span>
                <strong style={{ display: 'block', fontSize: 14 }}>{row.id === 'orchestrator' ? 'Orchestrator' : row.name}</strong>
                <span style={{ fontSize: 12, color: 'var(--text-secondary, #64748b)' }}>{row.model}</span>
              </span>
              <select
                value={row.provider}
                disabled={saving === row.id || options.length === 0}
                onChange={(e) => assign(row.id, e.target.value)}
                aria-label={`Model for ${row.name}`}
                style={{ minHeight: 40, borderRadius: 8, border: '1px solid var(--border-primary, #e2e8f0)', background: 'var(--bg-secondary, #fff)', color: 'inherit', padding: '0 8px' }}
              >
                {options.map((option) => (
                  <option key={option.provider} value={option.provider}>{option.label}</option>
                ))}
              </select>
            </label>
          ))}
        </div>
      </div>
    </div>,
    document.body,
  );
};

export default ModelAssignmentsModal;
