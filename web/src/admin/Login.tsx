// Admin login (ADM-01). Exchanges the bootstrap token for the cain_admin session cookie.
// 503 = admin disabled (no CAIN_ADMIN_TOKEN); 401 = bad token; 429 = rate limited.
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { AdminError, adminFetch, errorMessage } from './api'
import styles from './admin.module.css'

function messageFor(err: AdminError): string {
  if (err.status === 503 || err.code === 'admin_disabled') {
    return 'Admin is disabled (no CAIN_ADMIN_TOKEN set).'
  }
  if (err.status === 429) return 'Too many failed attempts — try again later.'
  if (err.status === 401) return 'Invalid admin token.'
  return errorMessage(err)
}

export function Login() {
  const navigate = useNavigate()
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      await adminFetch('/login', { method: 'POST', body: { token }, noRedirect: true })
      navigate('/admin', { replace: true })
    } catch (err) {
      setError(err instanceof AdminError ? messageFor(err) : errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={styles.loginWrap}>
      <form className={styles.login} onSubmit={(e) => { e.preventDefault(); void submit() }} data-testid="login-form">
        <div className={styles.label}>Admin sign in</div>
        <div className={styles.field}>
          <label className={styles.label} htmlFor="admin-token">Token</label>
          <input
            id="admin-token"
            data-testid="token-input"
            className={styles.input}
            type="password"
            autoComplete="off"
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
        </div>
        {error ? <p className={styles.error} role="alert" data-testid="login-error">{error}</p> : null}
        <button type="submit" className={`${styles.btn} ${styles.btnPrimary}`} disabled={busy} data-testid="login-submit">
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
    </div>
  )
}
