// Route table (owned by the orchestrator). Each page lives in src/pages/<Name>.tsx and is owned by one brief.
import { Route, Routes } from 'react-router'
import { Layout } from './components/Layout'
import { HomePage } from './pages/HomePage'
import { LatestPage } from './pages/LatestPage'
import { TopPage } from './pages/TopPage'
import { VoicesPage } from './pages/VoicesPage'
import { ArticlePage } from './pages/ArticlePage'
import { TrendingPage } from './pages/TrendingPage'
import { GlossaryPage } from './pages/GlossaryPage'
import { GlossaryEntryPage } from './pages/GlossaryEntryPage'
import { SavedPage } from './pages/SavedPage'
import { SourcesPage } from './pages/SourcesPage'
import { FeedsPage } from './pages/FeedsPage'
import { PeoplePage } from './pages/PeoplePage'
import { SearchPage } from './pages/SearchPage'
import { AdminPage } from './pages/AdminPage'
import { NotFoundPage } from './pages/NotFoundPage'

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/admin/*" element={<AdminPage />} />
      <Route element={<Layout />}>
        <Route index element={<HomePage />} />
        <Route path="latest" element={<LatestPage />} />
        <Route path="top" element={<TopPage />} />
        <Route path="voices" element={<VoicesPage />} />
        <Route path="a/:id" element={<ArticlePage />} />
        <Route path="trending" element={<TrendingPage />} />
        <Route path="glossary" element={<GlossaryPage />} />
        <Route path="glossary/:id" element={<GlossaryEntryPage />} />
        <Route path="saved" element={<SavedPage />} />
        <Route path="sources" element={<SourcesPage />} />
        <Route path="feeds" element={<FeedsPage />} />
        <Route path="people/:id" element={<PeoplePage />} />
        <Route path="search" element={<SearchPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}
