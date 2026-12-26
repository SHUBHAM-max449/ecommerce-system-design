import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CATEGORIES, CATEGORY_ICONS, searchProducts } from '../api'
import ProductCard from '../components/ProductCard'

const PAGE_SIZE = 12

export default function ProductList() {
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  const category = params.get('category') ?? ''
  const [priceMax, setPriceMax] = useState('')
  const [minRating, setMinRating] = useState('')
  const [sortBy, setSortBy] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [pageState, setPageState] = useState({ key: '', page: 1 })

  // The page resets to 1 whenever a filter changes.
  const filterKey = [q, category, priceMax, minRating, sortBy].join('|')
  const page = pageState.key === filterKey ? pageState.page : 1
  const goToPage = (p) => {
    setPageState({ key: filterKey, page: p })
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  useEffect(() => {
    let stale = false // ignore a slow earlier response that arrives after a newer one
    searchProducts({ q, category, priceMax, minRating, sortBy, skip: (page - 1) * PAGE_SIZE, limit: PAGE_SIZE })
      .then((r) => { if (!stale) { setResult(r); setError('') } })
      .catch((e) => { if (!stale) setError(e.message) })
    return () => { stale = true }
  }, [q, category, priceMax, minRating, sortBy, page])

  const setCategory = (value) => {
    const next = new URLSearchParams(params)
    if (value) next.set('category', value)
    else next.delete('category')
    setParams(next)
  }

  const showHero = !q && !category
  const total = result?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const visible = result?.items

  return (
    <div>
      {showHero && (
        <>
          <section className="hero">
            <div>
              <h1>Big savings on everything you need</h1>
              <p>Electronics, books, fashion and home. Up to 38% off today.</p>
              <Link to="/?category=electronics" className="button">Shop electronics</Link>
            </div>
            <div className="art">🛍️🎧💻</div>
          </section>
          <div className="category-tiles">
            {CATEGORIES.map((c) => (
              <Link key={c} to={`/?category=${c}`} className="tile">
                <span className="emoji-lg">{CATEGORY_ICONS[c]}</span>
                {c}
              </Link>
            ))}
          </div>
        </>
      )}

      <div className="layout">
        <aside className="panel">
          <h4>Category</h4>
          <label><input type="radio" checked={category === ''} onChange={() => setCategory('')} /> All</label>
          {CATEGORIES.map((c) => (
            <label key={c}><input type="radio" checked={category === c} onChange={() => setCategory(c)} /> {c}</label>
          ))}
          <h4>Max price ($)</h4>
          <input type="number" min="0" placeholder="Any" value={priceMax} onChange={(e) => setPriceMax(e.target.value)} />
          <h4>Customer rating</h4>
          <label><input type="radio" checked={minRating === ''} onChange={() => setMinRating('')} /> Any</label>
          <label><input type="radio" checked={minRating === '4'} onChange={() => setMinRating('4')} /> 4★ &amp; up</label>
          <label><input type="radio" checked={minRating === '4.5'} onChange={() => setMinRating('4.5')} /> 4.5★ &amp; up</label>
        </aside>

        <section>
          <div className="toolbar">
            <h2>{q ? `Results for "${q}"` : category ? category : 'Popular products'}</h2>
            <span className="muted small">
              {total > 0 ? `${(page - 1) * PAGE_SIZE + 1}–${Math.min(page * PAGE_SIZE, total)} of ${total} results` : ''}
            </span>
            <select value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
              <option value="">Sort: Featured</option>
              <option value="rating">Avg. customer rating</option>
              <option value="price_asc">Price: low to high</option>
              <option value="price_desc">Price: high to low</option>
            </select>
          </div>
          {error && <p className="error">{error}</p>}
          {result === null && !error && <p className="muted">Loading...</p>}
          {result?.total === 0 && <p className="muted">No products found.</p>}
          <div className="grid">
            {visible?.map((p) => <ProductCard key={p.product_id} product={p} />)}
          </div>
          {totalPages > 1 && (
            <nav className="pager" aria-label="Pagination">
              <button disabled={page === 1} onClick={() => goToPage(page - 1)}>‹ Previous</button>
              {Array.from({ length: totalPages }, (_, i) => i + 1).map((n) => (
                <button key={n} className={n === page ? 'active' : ''} onClick={() => goToPage(n)}>{n}</button>
              ))}
              <button disabled={page === totalPages} onClick={() => goToPage(page + 1)}>Next ›</button>
            </nav>
          )}
        </section>
      </div>
    </div>
  )
}
