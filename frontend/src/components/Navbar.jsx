import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { CATEGORIES } from '../api'
import { useApp } from '../context/AppContext'

export default function Navbar() {
  const { user, cartCount, logout } = useApp()
  const [term, setTerm] = useState('')
  const navigate = useNavigate()

  const onSearch = (e) => {
    e.preventDefault()
    navigate(term ? `/?q=${encodeURIComponent(term)}` : '/')
  }

  const onLogout = () => {
    logout()
    navigate('/login')
  }

  return (
    <>
      <header className="navbar">
        <Link to="/" className="brand">Shop<span>Learn</span></Link>
        <form onSubmit={onSearch} className="search">
          <input value={term} onChange={(e) => setTerm(e.target.value)} placeholder="Search for products, brands and more" />
          <button type="submit">🔍</button>
        </form>
        <nav className="nav-links">
          {user ? (
            <>
              <div>
                <span className="small">Hello, {user.name}</span>
                <button className="link" onClick={onLogout}>Logout</button>
              </div>
              <Link to="/orders"><span className="small">Returns &amp;</span><strong>Orders</strong></Link>
            </>
          ) : (
            <>
              <Link to="/login"><span className="small">Hello, sign in</span><strong>Login</strong></Link>
              <Link to="/register"><span className="small">New here?</span><strong>Register</strong></Link>
            </>
          )}
          <Link to="/cart" className="cart-link">🛒 Cart <span className="cart-badge">{cartCount}</span></Link>
        </nav>
      </header>
      <div className="subnav">
        <Link to="/">All</Link>
        {CATEGORIES.map((c) => <Link key={c} to={`/?category=${c}`}>{c}</Link>)}
      </div>
    </>
  )
}
