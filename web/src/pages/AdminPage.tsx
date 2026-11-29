// /admin/* root (ADM-01..06). Mounted by routes.tsx as <Route path="/admin/*" element={<AdminPage/>}>,
// so all paths below are relative to /admin. Login is public; everything else sits behind AdminLayout
// (which wires the 401 → /admin/login redirect and the nav).
import { Navigate, Route, Routes } from 'react-router'
import { AdminLayout } from '../admin/AdminLayout'
import { Login } from '../admin/Login'
import { Overview } from '../admin/Overview'
import { Sources } from '../admin/Sources'
import { SourceDetail } from '../admin/SourceDetail'
import { Articles } from '../admin/Articles'
import { ArticleDetail } from '../admin/ArticleDetail'
import { ReviewQueue } from '../admin/ReviewQueue'
import { Jobs } from '../admin/Jobs'
import { Trends } from '../admin/Trends'
import { Glossary } from '../admin/Glossary'
import { Entities } from '../admin/Entities'
import { Corrections } from '../admin/Corrections'
import { Budget } from '../admin/Budget'

export function AdminPage() {
  return (
    <Routes>
      <Route path="login" element={<Login />} />
      <Route element={<AdminLayout />}>
        <Route index element={<Overview />} />
        <Route path="overview" element={<Overview />} />
        <Route path="review" element={<ReviewQueue />} />
        <Route path="articles" element={<Articles />} />
        <Route path="articles/:id" element={<ArticleDetail />} />
        <Route path="entities" element={<Entities />} />
        <Route path="sources" element={<Sources />} />
        <Route path="sources/:id" element={<SourceDetail />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="trends" element={<Trends />} />
        <Route path="glossary" element={<Glossary />} />
        <Route path="corrections" element={<Corrections />} />
        <Route path="budget" element={<Budget />} />
      </Route>
      <Route path="*" element={<Navigate to="/admin" replace />} />
    </Routes>
  )
}
