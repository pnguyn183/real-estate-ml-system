import { Building2, Github, LogOut, Moon, Shield, Sun } from 'lucide-react';
import { AuthUser } from '../api/client';

export type Theme = 'light' | 'dark';

interface HeaderProps {
  user?: AuthUser | null;
  onLogout?: () => void;
  theme: Theme;
  onToggleTheme: () => void;
}

export default function Header({ user, onLogout, theme, onToggleTheme }: HeaderProps) {
  const ThemeIcon = theme === 'dark' ? Sun : Moon;
  const nextTheme = theme === 'dark' ? 'sáng' : 'tối';
  const themeLabel = `Chuyển sang giao diện ${nextTheme}`;

  return (
    <header className="border-b border-line bg-surface text-ink">
      <nav className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-4">
        <div className="flex min-w-0 items-center gap-3">
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded bg-action text-on-action">
            <Building2 className="h-5 w-5" />
          </span>
          <div>
            <h1 className="text-lg font-semibold">Real Estate ML System</h1>
            <p className="hidden text-xs text-muted sm:block">Luồng dữ liệu, dự đoán và điều tiết tải</p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={themeLabel}
            title={themeLabel}
            className="inline-flex h-10 min-w-10 items-center justify-center gap-2 rounded border border-line px-2.5 text-sm font-medium text-secondary hover:bg-subtle focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
          >
            <ThemeIcon className="h-4 w-4" aria-hidden="true" />
            <span className="hidden capitalize sm:inline">{nextTheme}</span>
          </button>
          {user && (
            <div className="hidden items-center gap-2 rounded border border-line px-3 py-2 text-sm text-secondary sm:inline-flex">
              <Shield className="h-4 w-4 text-accent" />
              <span className="font-medium">{user.role}</span>
            </div>
          )}
          <a
            href="https://github.com/pnguyn183/real-estate-ml-system"
            aria-label="GitHub"
            className="inline-flex h-10 min-w-10 items-center justify-center gap-2 rounded border border-line px-2.5 text-sm font-medium text-secondary hover:bg-subtle"
          >
            <Github className="h-4 w-4" aria-hidden="true" />
            <span className="hidden sm:inline">GitHub</span>
          </a>
          {user && onLogout && (
            <button
              type="button"
              aria-label="Sign out"
              className="inline-flex h-10 min-w-10 items-center justify-center gap-2 rounded border border-line px-2.5 text-sm font-medium text-secondary hover:bg-subtle"
              onClick={onLogout}
            >
              <LogOut className="h-4 w-4" aria-hidden="true" />
              <span className="hidden sm:inline">Sign out</span>
            </button>
          )}
        </div>
      </nav>
    </header>
  );
}
