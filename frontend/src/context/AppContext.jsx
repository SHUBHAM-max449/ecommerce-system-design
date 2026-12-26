import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import * as api from '../api'

const AppContext = createContext(null)

export const useApp = () => useContext(AppContext)

export function AppProvider({ children }) {
  const [user, setUser] = useState(() => api.currentUser())
  const [cart, setCart] = useState([])

  const refreshCart = useCallback(async () => {
    if (!user) {
      setCart([])
      return
    }
    try {
      setCart(await api.getCart())
    } catch (e) {
      if (e.status === 401) {
        api.logout() // the token expired
        setUser(null)
      }
      setCart([])
    }
  }, [user])

  useEffect(() => {
    refreshCart()
  }, [refreshCart])

  const login = async (credentials) => setUser(await api.login(credentials))

  const logout = () => {
    api.logout()
    setUser(null)
  }

  // Logs the user out locally when the service says the token is no longer valid.
  const withSession = async (call) => {
    try {
      return await call()
    } catch (e) {
      if (e.status === 401) {
        api.logout()
        setUser(null)
      }
      throw e
    }
  }

  const addToCart = async (productId, qty) => {
    setCart(await withSession(() => api.addToCart(productId, qty)))
  }

  const updateCartItem = async (productId, qty) => {
    setCart(await withSession(() => api.updateCartItem(productId, qty)))
  }

  const removeCartItem = async (productId) => {
    setCart(await withSession(() => api.removeCartItem(productId)))
  }

  const cartCount = cart.reduce((sum, i) => sum + i.qty, 0)

  return (
    <AppContext.Provider value={{ user, cart, cartCount, login, logout, addToCart, updateCartItem, removeCartItem, refreshCart }}>
      {children}
    </AppContext.Provider>
  )
}
