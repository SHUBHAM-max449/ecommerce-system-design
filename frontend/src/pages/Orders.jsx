import { useEffect, useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { listOrders } from '../api'
import { useApp } from '../context/AppContext'

export default function Orders() {
  const { user } = useApp()
  const [orders, setOrders] = useState(null)

  useEffect(() => {
    if (user) listOrders().then(setOrders)
  }, [user])

  if (!user) return <Navigate to="/login" />
  if (orders === null) return <p className="muted">Loading...</p>

  return (
    <div>
      <h2>Your orders</h2>
      {orders.length === 0 && <p className="muted">No orders yet.</p>}
      <ul>
        {orders.map((o) => (
          <li key={o.order_id}>
            <Link to={`/orders/${o.order_id}`}>{o.order_id}</Link> — {o.status} — ${o.total}
          </li>
        ))}
      </ul>
    </div>
  )
}
