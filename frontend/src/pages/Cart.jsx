import { useEffect, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { useApp } from '../context/AppContext'

export default function Cart() {
  const { user, cart, updateCartItem, removeCartItem, refreshCart } = useApp()
  const [error, setError] = useState('')

  // Reload so prices changed since the last visit are shown.
  useEffect(() => {
    refreshCart()
  }, [refreshCart])

  if (!user) return <Navigate to="/login" />

  const run = async (action) => {
    setError('')
    try {
      await action()
    } catch (e) {
      setError(e.message)
    }
  }

  const total = cart.reduce((sum, i) => sum + i.price * i.qty, 0)
  const mrpTotal = cart.reduce((sum, i) => sum + (i.mrp ?? i.price) * i.qty, 0)
  const count = cart.reduce((sum, i) => sum + i.qty, 0)

  if (cart.length === 0) {
    return (
      <div className="panel">
        <h2>Your cart is empty</h2>
        <p className="muted">Add items to see them here. <Link to="/">Continue shopping</Link></p>
      </div>
    )
  }

  return (
    <div className="two-col">
      <section className="panel">
        <h2>Shopping Cart</h2>
        {error && <p className="error">{error}</p>}
        {cart.map((i) => (
          <div className="cart-item" key={i.product_id}>
            <div className="thumb cat-electronics">{i.image}</div>
            <div>
              <Link to={`/product/${i.product_id}`}><strong>{i.title}</strong></Link>
              <div className="price-row">
                <span className="price">${i.price}</span>
                {i.mrp && <span className="mrp">${i.mrp}</span>}
              </div>
              <label className="small">Qty: <input type="number" min="1" max="10" value={i.qty} onChange={(e) => run(() => updateCartItem(i.product_id, Math.min(10, Math.max(1, Number(e.target.value)))))} /></label>
              {' '}<button className="link" onClick={() => run(() => removeCartItem(i.product_id))}>Remove</button>
            </div>
            <strong>${i.price * i.qty}</strong>
          </div>
        ))}
      </section>
      <aside className="panel">
        <h3>Price details</h3>
        <div className="summary-row"><span>Price ({count} items)</span><span>${mrpTotal}</span></div>
        <div className="summary-row success"><span>Discount</span><span>-${mrpTotal - total}</span></div>
        <div className="summary-row"><span>Delivery</span><span className="success">FREE</span></div>
        <div className="summary-row summary-total"><span>Total</span><span>${total}</span></div>
        <p className="success small">You will save ${mrpTotal - total} on this order</p>
        <Link to="/checkout" className="button btn-orange btn-block">Proceed to Buy</Link>
      </aside>
    </div>
  )
}
