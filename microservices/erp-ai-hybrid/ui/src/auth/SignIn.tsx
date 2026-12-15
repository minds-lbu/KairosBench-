import { useState, type FormEvent } from 'react';
import { useAuth } from '@/auth/AuthContext';
import { errorText, isApiError } from '@/api/client';
import { Button, Field, MessageBar, TextInput } from '@/components/ui';

export function SignIn() {
  const { signIn } = useAuth();
  const [username, setUsername] = useState('erp-admin');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await signIn(username.trim(), password);
    } catch (ex) {
      setError(isApiError(ex) && ex.status === 401 ? 'Those credentials were rejected.' : errorText(ex));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="signin">
      <form className="signin__card" onSubmit={submit}>
        <div className="signin__brand">ERP AI-Hybrid</div>
        <p className="signin__sub">Operations console</p>

        {error && <MessageBar tone="bad">{error}</MessageBar>}

        <div className="signin__fields">
          <Field label="User name">
            <TextInput
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              autoFocus
              required
            />
          </Field>
          <Field label="Password">
            <TextInput
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </Field>
          {/* Not disabled on empty state. A password manager filling the field does not
              always produce an event React can see, so a state-driven `disabled` left
              the operator staring at a filled form and a dead button. The inputs are
              `required`, so the browser blocks a genuinely empty submit itself. */}
          <Button type="submit" variant="primary" busy={busy}>Sign in</Button>
        </div>

        <p className="signin__foot">
          The console holds its token in <code>sessionStorage</code> and calls everything through
          the same gateway as any other client — nothing here can see more than the API allows.
        </p>
      </form>
    </div>
  );
}
