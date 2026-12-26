import { Link } from 'react-router-dom'

export default function ProductCard({ product }) {
  const discount = Math.round((1 - product.price / product.mrp) * 100)
  return (
    <Link to={`/product/${product.product_id}`} className="card">
      <div className={`card-image cat-${product.category}`}>
        <span className="badge-discount">-{discount}%</span>
        <span className="emoji-xl">{product.image}</span>
      </div>
      <h3 title={product.title}>{product.title}</h3>
      <div className="rating-row">
        <span className="rating-pill">{product.rating} ★</span>
        <span className="muted small">({product.reviews.toLocaleString()})</span>
      </div>
      <div className="price-row">
        <span className="price">${product.price}</span>
        <span className="mrp">${product.mrp}</span>
        <span className="off">{discount}% off</span>
      </div>
      {product.qty === 0 && <p className="error small">Out of stock</p>}
      {product.qty > 0 && product.qty <= 5 && <p className="error small">Only {product.qty} left!</p>}
      {product.qty > 5 && <p className="success small">In stock: {product.qty} available</p>}
    </Link>
  )
}
