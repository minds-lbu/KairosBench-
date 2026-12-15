import { useEffect, useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { useAuth } from '@/auth/AuthContext';
import { Badge, Button, Icon, type IconName } from '@/components/ui';
import { initials } from '@/lib/format';

/**
 * Grouped rather than listed. Eight destinations is past the point where a flat rail
 * reads as a set of alternatives, and the groups are the real division: what an operator
 * does today, what the system is configured with, and the AI path — which is a different
 * kind of thing again, and is kept visibly apart from the ERP core it augments.
 */
const NAV: Array<{ group: string; items: Array<{ to: string; label: string; icon: IconName }> }> = [
  {
    group: 'Operations',
    items: [
      { to: '/overview', label: 'Overview', icon: 'overview' },
      { to: '/orders', label: 'Orders', icon: 'orders' },
      { to: '/stock', label: 'Stock', icon: 'stock' },
      { to: '/ledger', label: 'Material ledger', icon: 'ledger' },
      { to: '/cold-chain', label: 'Cold chain', icon: 'coldchain' },
    ],
  },
  {
    group: 'Master data',
    items: [
      { to: '/customers', label: 'Customers', icon: 'customers' },
      { to: '/products', label: 'Products', icon: 'products' },
    ],
  },
  {
    group: 'AI layer',
    items: [
      { to: '/assist', label: 'Assist', icon: 'assist' },
    ],
  },
];

function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(id);
  }, []);
  return (
    <span className="muted mono" aria-label="Coordinated Universal Time">
      {now.toISOString().slice(11, 19)}Z
    </span>
  );
}

export function AppShell() {
  const { user, link, signOut } = useAuth();
  const [collapsed, setCollapsed] = useState(false);

  return (
    <div className="shell">
      <header className="header">
        <div className="header__brand">
          <span className="header__product">ERP AI-Hybrid</span>
          <span className="header__app">Operations console</span>
        </div>
        <div className="header__spacer" />
        <div className="header__meta">
          <Badge tone={link === 'nominal' ? 'ok' : link === 'degraded' ? 'bad' : 'neutral'}>
            {link === 'nominal' ? 'Connected' : link === 'degraded' ? 'Degraded' : 'Checking…'}
          </Badge>
          <Clock />
          <div className="header__user">
            <span className="avatar" aria-hidden="true">{initials(user ?? '?')}</span>
            <span className="muted">{user}</span>
          </div>
          <Button variant="subtle" size="sm" icon="signout" onClick={signOut}>Sign out</Button>
        </div>
      </header>

      <div className={collapsed ? 'body body--collapsed' : 'body'}>
        <nav className="nav" aria-label="Console sections">
          <button
            className="nav__toggle"
            onClick={() => setCollapsed((c) => !c)}
            aria-expanded={!collapsed}
            aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
          >
            <span className="nav__icon"><Icon name="menu" /></span>
            <span>Collapse</span>
          </button>

          {NAV.map((section) => (
            <div key={section.group}>
              {/* Hidden with the labels when the rail is collapsed — a heading over
                  three unlabelled icons explains nothing. */}
              <div className="nav__group">{section.group}</div>
              {section.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) => (isActive ? 'nav__item nav__item--on' : 'nav__item')}
                  title={item.label}
                >
                  <span className="nav__icon"><Icon name={item.icon} /></span>
                  <span>{item.label}</span>
                </NavLink>
              ))}
            </div>
          ))}

          <div className="nav__spacer" />
        </nav>

        <main className="main">
          <div className="page"><Outlet /></div>
        </main>
      </div>
    </div>
  );
}
