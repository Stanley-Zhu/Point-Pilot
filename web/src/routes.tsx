import type { RouteObject } from "react-router";
import AppLayout from "./components/AppLayout";
import DashboardPage from "./pages/DashboardPage";
import { PageErrorPage, RootErrorPage } from "./pages/ErrorPage";
import LedgerPage from "./pages/LedgerPage";
import NotFoundPage from "./pages/NotFoundPage";
import ProgramsPage from "./pages/ProgramsPage";
import ReviewPage from "./pages/ReviewPage";

/*
 * The one route table. App mounts it with createBrowserRouter and the tests with
 * createMemoryRouter, so the tests exercise the real routes. No loaders or actions:
 * TanStack Query does all the fetching.
 */
export const routes: RouteObject[] = [
  {
    element: <AppLayout />,
    // Only reached if the layout itself fails; it renders without the nav, as there's no frame left.
    errorElement: <RootErrorPage />,
    children: [
      {
        // Pathless, so a page that throws is replaced by the error screen inside the layout's
        // <Outlet>, and the nav stays usable to leave it.
        errorElement: <PageErrorPage />,
        children: [
          { index: true, element: <DashboardPage /> },
          { path: "programs", element: <ProgramsPage /> },
          { path: "accounts/:accountId", element: <LedgerPage /> },
          { path: "review", element: <ReviewPage /> },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
    ],
  },
];
