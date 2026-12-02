import { useEffect, useState } from 'react'

/**
 * Becomes true only after `active` stays true continuously for `delayMs` (150ms by default,
 * D-036 §4.7), so fast loads never flash a skeleton. Resets to false as soon as `active` clears.
 */
export function useDelayedFlag(active: boolean, delayMs = 150): boolean {
  const [shown, setShown] = useState(false)

  useEffect(() => {
    if (!active) return
    const timer = window.setTimeout(() => setShown(true), delayMs)
    return () => {
      window.clearTimeout(timer)
      setShown(false)
    }
  }, [active, delayMs])

  return active && shown
}
