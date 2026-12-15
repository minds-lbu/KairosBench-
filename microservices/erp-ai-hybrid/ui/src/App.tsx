import { Component, type ErrorInfo, type ReactNode } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { useAuth } from '@/auth/AuthContext';
import { SignIn } from '@/auth/SignIn';
import { AppShell } from '@/components/AppShell';
import { MessageBar } from '@/components/ui';
import { Overview } from '@/panes/Overview';
import { Stock } from '@/panes/Stock';
import { Orders } from '@/panes/Orders';
import { Ledger } from '@/panes/Ledger';
import { ColdChain } from '@/panes/ColdChain';
import { Customers } from '@/panes/Customers';
import { Products } from '@/panes/Products';
import { Assist } from '@/panes/Assist';

/** A render fault in one pane should not take the console down with it. */
class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[console] pane failed to render', error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <MessageBar tone="bad">
          This pane failed to render: {this.state.error.message}. Reload the page to recover.
        </MessageBar>
      );
    }
    return this.props.children;
  }
}

export function App() {
  const { user } = useAuth();
  if (!user) return <SignIn />;

  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/overview" element={<ErrorBoundary><Overview /></ErrorBoundary>} />
        <Route path="/stock" element={<ErrorBoundary><Stock /></ErrorBoundary>} />
        <Route path="/orders" element={<ErrorBoundary><Orders /></ErrorBoundary>} />
        <Route path="/ledger" element={<ErrorBoundary><Ledger /></ErrorBoundary>} />
        <Route path="/cold-chain" element={<ErrorBoundary><ColdChain /></ErrorBoundary>} />
        <Route path="/customers" element={<ErrorBoundary><Customers /></ErrorBoundary>} />
        <Route path="/products" element={<ErrorBoundary><Products /></ErrorBoundary>} />
        <Route path="/assist" element={<ErrorBoundary><Assist /></ErrorBoundary>} />
        <Route path="*" element={<Navigate to="/overview" replace />} />
      </Route>
    </Routes>
  );
}
