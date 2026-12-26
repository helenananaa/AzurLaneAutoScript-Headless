import { createRoot } from 'react-dom/client'
import { createHashRouter, Navigate, RouterProvider } from 'react-router-dom'
import { SetupPage } from './pages/InstanceSetup'
import { applyPreferences } from './app/monitorPreferences'
import { App } from './app/App'
import './styles/modern.css'
import './styles/shadcn.css'
import './styles/console.css'
import './styles/pages.css'
import './styles/tasks.css'
import './styles/context-menu.css'
import './styles/operations.css'
import './styles/fleet.css'
import './styles/monitoring.css'
import './styles/instances.css'
import './styles/hosts.css'

try {
  const preference = localStorage.getItem(location.pathname.startsWith('/alas/') ? 'autoscript.theme' : 'alas.theme')
  const dark = preference ? preference === 'modern-dark' : matchMedia('(prefers-color-scheme: dark)').matches
  document.documentElement.classList.toggle('dark', dark)
  document.documentElement.dataset.theme = dark ? 'modern-dark' : 'modern-light'
} catch {
  /* The light palette is the default. */
}

applyPreferences()
const router = createHashRouter([
  { path: '/setup', element: <SetupPage /> },
  {
    path: '/i/:instance/*',
    element: <App />,
    errorElement: (
      <main className="loading">
        界面加载失败。
        <button className="button" onClick={() => location.reload()}>
          重新加载
        </button>
      </main>
    ),
  },
  { path: '*', element: <Navigate replace to="/i/0/overview" /> },
])
createRoot(document.getElementById('root')!).render(<RouterProvider router={router} />)
