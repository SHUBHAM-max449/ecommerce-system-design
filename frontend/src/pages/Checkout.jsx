import { useEffect, useRef, useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { checkout } from '../api'
import { useApp } from '../context/AppContext'

export default function Checkout() {
  const { user, cart, refreshCart } = useApp()
  const navigate = useNavigate()
  const [address, setAddress] = useState({ street: '', city: '', zip: '' })
  const [card, setCard] = useState({ number: '4242 4242 4242 4242' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  // One key per purchase attempt: a double click reuses it, a new attempt after an error gets a new one.
  const attemptKey = useRef(crypto.randomUUID())

  // Reload so the total shown matches the current prices the server will charge.
  useEffect(() => {
    refreshCart()
  }, [refreshCart])

  if (!user) return <Navigate to="/login" />
  if (cart.length === 0) return <p className="muted">Nothing to check out. <Link to="/">Browse products</Link></p>

  const total = cart.reduce((sum, i) => sum + i.price * i.qty, 0)

  const onSubmit = async (e) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const order = await checkout({ address, card, idempotencyKey: attemptKey.current })
      await refreshCart()
      navigate(`/orders/${order.order_id}`)
    } catch (err) {
      attemptKey.current = crypto.randomUUID()
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={onSubmit} className="two-col">
      <section className="panel">
        <h2>Checkout</h2>
        <h3>1. Shipping address</h3>
        <div className="form">
          <input required placeholder="Street" value={address.street} onChange={(e) => setAddress({ ...address, street: e.target.value })} />
          <input required placeholder="City" value={address.city} onChange={(e) => setAddress({ ...address, city: e.target.value })} />
          <input required placeholder="ZIP" value={address.zip} onChange={(e) => setAddress({ ...address, zip: e.target.value })} />
        </div>
        <h3>2. Payment method (mock)</h3>
        <div className="form">
          <input required placeholder="Card number" value={card.number} onChange={(e) => setCard({ number: e.target.value })} />
          <p className="muted small">Any card works. A number ending in 0000 is declined.</p>
        </div>
        <h3>3. Review items</h3>
        {cart.map((i) => <p key={i.product_id}>{i.image} {i.title} × {i.qty} — <strong>${i.price * i.qty}</strong></p>)}
      </section>
      <aside className="panel">
        <h3>Order summary</h3>
        <div className="summary-row"><span>Items</span><span>${total}</span></div>
        <div className="summary-row"><span>Delivery</span><span className="success">FREE</span></div>
        <div className="summary-row summary-total"><span>Order total</span><span>${total}</span></div>
        {error && <p className="error">{error}</p>}
        <button type="submit" className="btn-orange btn-block" disabled={busy}>{busy ? 'Placing order...' : 'Place your order'}</button>
      </aside>
    </form>
  )
}
