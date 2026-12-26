import { Route, Routes } from 'react-router-dom'
import Navbar from './components/Navbar'
import { Login, Register } from './pages/Auth'
import Cart from './pages/Cart'
import Checkout from './pages/Checkout'
import OrderStatus from './pages/OrderStatus'
import Orders from './pages/Orders'
import ProductDetail from './pages/ProductDetail'
import ProductList from './pages/ProductList'

export default function AppRoutes() {
  return (
    <>
      <Navbar />
      <main>
        <Routes>
          <Route path="/" element={<ProductList />} />
          <Route path="/product/:id" element={<ProductDetail />} />
          <Route path="/cart" element={<Cart />} />
          <Route path="/checkout" element={<Checkout />} />
          <Route path="/orders" element={<Orders />} />
          <Route path="/orders/:id" element={<OrderStatus />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
        </Routes>
      </main>
      <footer className="footer">ShopLearn · a system design learning project · mock data only</footer>
    </>
  )
}
