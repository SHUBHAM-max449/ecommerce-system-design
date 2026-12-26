import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { getOrderStatus } from '../api'

const STEPS = ['PENDING_PAYMENT', 'PAYMENT_CONFIRMED', 'PROCESSING', 'SHIPPED', 'OUT_FOR_DELIVERY', 'DELIVERED']

export default function OrderStatus() {
  const { id } = useParams()
  const [order, setOrder] = useState(null)
  const [error, setError] = useState('')

  // Polling every 3s; the real order-status-service can push updates later.
  useEffect(() => {
    const load = () => getOrderStatus(id).then(setOrder).catch((e) => setError(e.message))
    load()
    const timer = setInterval(load, 3000)
    return () => clearInterval(timer)
  }, [id])

  if (error) return <p className="error">{error}</p>
  if (!order) return <p className="muted">Loading...</p>

  const failed = order.status === 'PAYMENT_FAILED' || order.status === 'CANCELLED'
  const reached = STEPS.indexOf(order.status)

  return (
    <div className="panel">
      <h2>Order {order.order_id}</h2>
      <p>Status: <strong className={failed ? 'error' : 'success'}>{order.status}</strong></p>
      {failed ? (
        <p className="error">
          {order.status === 'CANCELLED' ? 'The order was cancelled because an item ran out of stock.' : 'Payment was declined. Stock has been released.'}{' '}
          <Link to="/cart">Back to cart</Link>
        </p>
      ) : (
        <div className="stepper">
          {STEPS.map((s, i) => (
            <div key={s} className={`step ${i <= reached ? 'done' : ''}`}>
              <div className="dot">{i <= reached ? '✓' : i + 1}</div>
              {s.replaceAll('_', ' ')}
            </div>
          ))}
        </div>
      )}
      <h3>Items</h3>
      {order.items.map((i) => <p key={i.product_id}>{i.image} {i.title} × {i.qty} — ${i.price * i.qty}</p>)}
      <p className="total">Total: ${order.total}</p>
      <p className="muted">Ship to: {order.shipping_address.street}, {order.shipping_address.city} {order.shipping_address.zip}</p>
    </div>
  )
}
