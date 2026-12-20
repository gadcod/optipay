import React, { useEffect, useState } from 'react';
import { OptiPayAPI } from './api';

export default function App() {
  const [merchants, setMerchants] = useState([]);
  const [merchantId, setMerchantId] = useState('terminal_x');
  const [amount, setAmount] = useState(340);
  const [channel, setChannel] = useState('online');
  const [result, setResult] = useState(null);
  const [wallet, setWallet] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    OptiPayAPI.searchMerchants('').then((d) => setMerchants(d.items || []));
    OptiPayAPI.getWallet().then(setWallet);
  }, []);

  async function handleOptimize(e) {
    e.preventDefault();
    setLoading(true);
    try {
      const res = await OptiPayAPI.optimize({
        merchant_id: merchantId,
        amount: Number(amount),
        channel,
        include_arbitrage: true,
      });
      setResult(res);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div style={{ maxWidth: 960, margin: '24px auto', fontFamily: 'sans-serif', padding: 16 }}>
      <h1>OptiPay — React Client</h1>
      <form onSubmit={handleOptimize} style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 20 }}>
        <select value={merchantId} onChange={(e) => setMerchantId(e.target.value)}>
          {merchants.map((m) => (
            <option key={m.id} value={m.id}>{m.name_he} ({m.name_en})</option>
          ))}
        </select>
        <input type="number" value={amount} onChange={(e) => setAmount(e.target.value)} min={1} />
        <select value={channel} onChange={(e) => setChannel(e.target.value)}>
          <option value="physical">סניף פיזי</option>
          <option value="online">אונליין</option>
        </select>
        <button type="submit" disabled={loading}>{loading ? 'מחשב...' : 'חשב תשלום אופטימלי'}</button>
      </form>

      {result && (
        <div style={{ border: '1px solid #cbd5e1', borderRadius: 12, padding: 16, marginBottom: 20 }}>
          <h3>המלצה עבור {result.merchant_name_he} ({result.original_amount} ₪)</h3>
          {result.cart_padding_alert?.triggered && (
            <p style={{ background: '#fffbeb', padding: 10, borderRadius: 8 }}>
              💡 {result.cart_padding_alert.message_he}
            </p>
          )}
          {result.explanation && (
            <p style={{ background: '#eff6ff', padding: 10, borderRadius: 8 }}>
              🧠 {result.explanation}
            </p>
          )}
          <ol>
            {result.steps.map((s) => (
              <li key={s.step_order} style={{ marginBottom: 6 }}>{s.action_instruction}</li>
            ))}
          </ol>
        </div>
      )}

      <h2>הארנק שלי ({wallet.length} נכסים פעילים)</h2>
      <ul>
        {wallet.map((a) => (
          <li key={a.id}>{a.custom_name} — {a.asset_type === 'credit_card' ? `ניצול החודש: ${a.monthly_spent} ₪` : `${a.balance} ₪`}</li>
        ))}
      </ul>
    </div>
  );
}
