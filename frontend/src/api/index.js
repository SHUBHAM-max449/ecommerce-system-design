// Mock API backed by localStorage. Each function mirrors a planned service endpoint,
// so it can be replaced with a fetch() call when the real service exists.
import { CATEGORIES, CATEGORY_ICONS } from './categories'

export { CATEGORIES, CATEGORY_ICONS }

const load = (key, fallback) => JSON.parse(localStorage.getItem(key) ?? 'null') ?? fallback
const save = (key, value) => localStorage.setItem(key, JSON.stringify(value))

// mrp and reviews fall back to derived values for products that don't carry them.
const withStock = (p, available) => {
  const discount = 10 + (Number(p.product_id.slice(1)) % 5) * 7
  return {
    ...p,
    qty: available[p.product_id] ?? p.qty,
    mrp: p.mrp ?? Math.round(p.price / (1 - discount / 100)),
    reviews: p.reviews ?? Math.round(p.rating * 311) + Number(p.product_id.slice(-2)) * 17,
  }
}

// ---------- inventory-service ----------

// GET /v1/inventory?ids=...  Returns { productId: available }.
// If the service is down this returns nothing, and the product's own (possibly stale) qty is shown instead.
async function getAvailability(ids) {
  if (ids.length === 0) return {}
  try {
    const res = await fetch(`/v1/inventory?ids=${ids.join(',')}`)
    if (!res.ok) return {}
    const { items } = await res.json()
    return Object.fromEntries(items.map((i) => [i.product_id, i.available]))
  } catch {
    return {}
  }
}

// ---------- product-service / search-service ----------

// GET /v1/product/search  (search-service: matching, filtering, sorting and paging happen server-side)
export async function searchProducts({ q = '', category = '', priceMax = '', minRating = '', sortBy = '', skip = 0, limit = 12 } = {}) {
  const params = new URLSearchParams({ q, skip, limit })
  if (category) params.set('category', category)
  if (priceMax !== '') params.set('priceMax', priceMax)
  if (minRating !== '') params.set('minRating', minRating)
  if (sortBy) params.set('sortBy', sortBy)
  const res = await fetch(`/v1/product/search?${params}`)
  if (!res.ok) throw new Error('Search service is unavailable')
  const result = await res.json()
  const available = await getAvailability(result.items.map((p) => p.product_id))
  return { ...result, items: result.items.map((p) => withStock(p, available)) }
}

// GET /v1/product/{productId}  (product-service)
export async function getProduct(productId) {
  const res = await fetch(`/v1/product/${productId}`)
  if (res.status === 404) throw new Error('Product not found')
  if (!res.ok) throw new Error('Product service is unavailable')
  const product = await res.json()
  return withStock(product, await getAvailability([product.product_id]))
}

// ---------- user-service ----------

// The session holds { user, token }. The token is what other services will check later.
export function currentUser() {
  return load('session', null)?.user ?? null
}

export function authToken() {
  return load('session', null)?.token ?? null
}

// Shared by the real services. Errors carry the HTTP status so callers can react to a 401.
async function request(path, options) {
  let res
  try {
    res = await fetch(path, options)
  } catch {
    throw new Error('Service is unavailable')
  }
  const body = await res.json().catch(() => ({}))
  if (!res.ok) {
    const detail = body.detail
    // FastAPI returns a list of field errors for 422 and a string for everything else.
    const error = new Error(typeof detail === 'string' ? detail : 'Please check the details you entered')
    error.status = res.status
    throw error
  }
  return body
}

const postJson = (path, data) =>
  request(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(data) })

// Same as request, but sends the login token.
async function authed(path, { method = 'GET', data, headers: extra } = {}) {
  const headers = { Authorization: `Bearer ${authToken()}`, ...extra }
  if (data) headers['content-type'] = 'application/json'
  try {
    return await request(path, { method, headers, body: data ? JSON.stringify(data) : undefined })
  } catch (e) {
    if (e.status === 401) e.message = 'Your session expired. Please log in again.'
    throw e
  }
}

// POST /v1/user/register  (user-service)
export async function register({ name, email, password }) {
  return postJson('/v1/user/register', { name, email, password })
}

// POST /v1/user/login  (user-service)
export async function login({ email, password }) {
  const { access_token, user } = await postJson('/v1/user/login', { email, password })
  save('session', { user, token: access_token })
  return user
}

export function logout() {
  localStorage.removeItem('session')
}

// ---------- cart-service ----------

// GET /v1/cart  (the user comes from the login token, not from the URL)
export async function getCart() {
  return (await authed('/v1/cart')).items
}

// POST /v1/cart/add
export async function addToCart(productId, qty) {
  return (await authed('/v1/cart/add', { method: 'POST', data: { product_id: productId, qty } })).items
}

// PATCH /v1/cart/items/{productId}
export async function updateCartItem(productId, qty) {
  return (await authed(`/v1/cart/items/${encodeURIComponent(productId)}`, { method: 'PATCH', data: { qty } })).items
}

// DELETE /v1/cart/items/{productId}
export async function removeCartItem(productId) {
  return (await authed(`/v1/cart/items/${encodeURIComponent(productId)}`, { method: 'DELETE' })).items
}

// DELETE /v1/cart
export async function clearCart() {
  return (await authed('/v1/cart', { method: 'DELETE' })).items
}

// ---------- checkout-service ----------

// POST /v1/checkout. The server reads the cart, takes the current prices, holds the stock, creates the order
// and charges the card. The same idempotencyKey always gives the same single order, so a double click is safe.
// A card number ending in 0000 is declined, so the failure path can be tested.
export function checkout({ address, card, idempotencyKey }) {
  return authed('/v1/checkout', {
    method: 'POST',
    headers: { 'Idempotency-Key': idempotencyKey },
    data: { address, card_number: card.number },
  })
}

// ---------- order-status-service ----------

// GET /v1/orders/{orderId}
export async function getOrderStatus(orderId) {
  try {
    return await authed(`/v1/orders/${encodeURIComponent(orderId)}`)
  } catch (e) {
    if (e.status === 404) e.message = 'Order not found'
    throw e
  }
}

// GET /v1/orders  (the user comes from the login token)
export function listOrders() {
  return authed('/v1/orders')
}
