import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { getProduct } from '../api'
import { useApp } from '../context/AppContext'

export default function ProductDetail() {
  const { id } = useParams()
  const { user, addToCart } = useApp()
  const navigate = useNavigate()
  const [product, setProduct] = useState(null)
  const [qty, setQty] = useState(1)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    getProduct(id).then(setProduct).catch((e) => setError(e.message))
  }, [id])

  const onAdd = async () => {
    if (!user) return navigate('/login')
    setError('')
    try {
      await addToCart(product.product_id, qty)
      setMessage(`Added ${qty} to cart`)
    } catch (e) {
      setError(e.message)
    }
  }

  if (error && !product) return <p className="error">{error}</p>
  if (!product) return <p className="muted">Loading...</p>

  const discount = Math.round((1 - product.price / product.mrp) * 100)

  const onBuyNow = async () => {
    if (!user) return navigate('/login')
    try {
      await addToCart(product.product_id, qty)
      navigate('/checkout')
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <div className="detail">
      <div className={`detail-image cat-${product.category}`}>{product.image}</div>
      <div>
        <h2>{product.title}</h2>
        <div className="rating-row">
          <span className="rating-pill">{product.rating} ★</span>
          <span className="muted small">{product.reviews.toLocaleString()} ratings</span>
        </div>
        <hr />
        <div className="price-row">
          <span className="off">-{discount}%</span>
          <span className="price">${product.price}</span>
          <span className="mrp">M.R.P. ${product.mrp}</span>
        </div>
        <p>{product.description}</p>
        <table>
          <tbody>
            {Object.entries(product.specifications).map(([k, v]) => (
              <tr key={k}><th>{k}</th><td>{v}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      <aside className="buybox">
        <div className="price">${product.price}</div>
        <p className="success small">FREE delivery</p>
        <p className={product.qty > 0 ? 'success' : 'error'}>
          {product.qty === 0 ? 'Out of stock' : product.qty <= 5 ? `Only ${product.qty} left in stock` : `In stock: ${product.qty} available`}
        </p>
        {product.qty > 0 && (
          <>
            <label className="small">Quantity: <input type="number" min="1" max={product.qty} value={qty} onChange={(e) => setQty(Math.max(1, Number(e.target.value)))} /></label>
            <button className="btn-block" onClick={onAdd}>Add to Cart</button>
            <button className="btn-block btn-orange" onClick={onBuyNow}>Buy Now</button>
          </>
        )}
        {message && <p className="success">{message}</p>}
        {error && <p className="error">{error}</p>}
      </aside>
    </div>
  )
}
