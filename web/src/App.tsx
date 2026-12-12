import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createBrowserRouter, RouterProvider } from 'react-router'
import { routes } from './routes'

const queryClient = new QueryClient()
const router = createBrowserRouter(routes)

function App() {
  // The query cache sits above the router, so cached data survives moving between pages.
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  )
}

export default App;
