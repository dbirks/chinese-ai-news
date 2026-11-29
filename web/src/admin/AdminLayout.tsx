// Admin shell: login-redirect wiring + left nav (a top bar on phones). Primitives live in
// adminShared.tsx. Every 401 from adminFetch bounces here to /admin/login (ADM-01).
import { useCallback, useEffect } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router'
import { adminFetch, setAdminRedirect } from './api'
import styles from './admin.module.css'

const NAV: { to: string; label: string; end?: boolean }[] = [
  { to: '/admin', label: 'Overview', end: true },
  { to: '/admin/review', label: 'Review' },
  { to: '/admin/articles', label: 'Articles' },
  { to: '/admin/entities', label: 'Entities' },
  { to: '/admin/sources', label: 'Sources' },
  { to: '/admin/jobs', label: 'Jobs' },
  { to: '/admin/trends', label: 'Trends' },
  { to: '/admin/glossary', label: 'Glossary' },
  { to: '/admin/corrections', label: 'Corrections' },
  { to: '/admin/budget', label: 'Budget' },
]

export function AdminLayout() {
  const navigate = useNavigate()
  useEffect(() => setAdminRedirect((to) => navigate(to, { replace: true })), [navigate])

  const logout = useCallback(async () => {
    try {
      await adminFetch('/logout', { method: 'POST', body: {} })
    } catch {
      /* a dead session is already logged out */
    }
    navigate('/admin/login', { replace: true })
  }, [navigate])

  return (
    <div className={styles.wrap}>
      <nav className={styles.nav} aria-label="Admin" data-testid="admin-nav">
        <div className={styles.brand}>Admin</div>
        <ul className={styles.navList}>
          {NAV.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end={item.end}
                className={({ isActive }) => (isActive ? `${styles.navLink} ${styles.navActive}` : styles.navLink)}
              >
                {item.label}
              </NavLink>
            </li>
          ))}
          <li>
            <button
              type="button"
              className={styles.navLink}
              style={{ background: 'none', border: 'none', cursor: 'pointer', width: '100%', textAlign: 'left' }}
              onClick={() => void logout()}
              data-testid="logout"
            >
              Logout
            </button>
          </li>
        </ul>
      </nav>
      <main className={styles.main}>
        <Outlet />
      </main>
    </div>
  )
}
