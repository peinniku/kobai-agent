import "./styles/app.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { ApiError } from "@/api/client";
import { Logo } from "@/components/ui/Logo";
import { TooltipProvider } from "@/components/ui/Tooltip";
import { AuthProvider, useAuth } from "@/lib/auth";
import { router } from "@/router";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: true,
      // 認証・権限・存在しないエラーは再試行しない
      retry: (count, err) => !(err instanceof ApiError && [401, 403, 404].includes(err.status)) && count < 2,
    },
  },
});

function App() {
  const auth = useAuth();
  // ログイン状態が変わったら、画面の出し分け（beforeLoad）をやり直す。
  // RouterProvider がまだ無い（読み込み中）ときに呼ぶと古い context で評価されるので待つ。
  useEffect(() => {
    if (!auth.loading) router.invalidate();
  }, [auth.user, auth.loading]);
  if (auth.loading) {
    return (
      <div className="grid min-h-dvh place-items-center" role="status" aria-label="読み込み中">
        <Logo size={36} className="animate-pulse" />
      </div>
    );
  }
  return <RouterProvider router={router} context={{ auth }} />;
}

void import("./styles/fonts");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <TooltipProvider>
          <App />
        </TooltipProvider>
      </AuthProvider>
    </QueryClientProvider>
  </StrictMode>,
);
