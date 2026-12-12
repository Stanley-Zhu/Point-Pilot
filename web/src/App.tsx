import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter } from 'react-router'
import AppRoutes from './AppRoutes'

const queryClient = new QueryClient()

function App() {
  // The query cache sits above the router, so cached data survives moving between pages.
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </QueryClientProvider>
  )
}

export default App;
