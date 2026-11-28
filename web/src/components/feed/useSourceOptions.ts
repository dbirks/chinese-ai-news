import { useEffect, useState } from 'react'
import { getSources, type SourceInfo } from '../../api/feeds'

/** Source list for the filter select (RIGHTS-05 directory); non-fatal if it fails. */
export function useSourceOptions(): SourceInfo[] {
  const [sources, setSources] = useState<SourceInfo[]>([])
  useEffect(() => {
    let alive = true
    getSources()
      .then((res) => { if (alive) setSources(res.sources ?? []) })
      .catch(() => { /* the filter select just stays empty */ })
    return () => { alive = false }
  }, [])
  return sources
}
