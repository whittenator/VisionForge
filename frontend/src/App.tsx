import { useQuery } from '@tanstack/react-query';
import { CircleUser, Menu, TriangleAlert, X } from 'lucide-react';
import { useState } from 'react';
import {
  createBrowserRouter,
  Link,
  NavLink,
  Navigate,
  Outlet,
  RouterProvider,
  useLocation,
  useNavigate,
} from 'react-router';
import { Empty, LinkButton, Loading, Problem } from './components/ui';
import { get } from './lib/api';
import { useAuth } from './lib/auth';
import type { Role, SystemStatus } from './lib/types';
import { Account } from './pages/Account';
import { Admin } from './pages/Admin';
import { Images } from './pages/Images';
import { LabelPage, LabelStart } from './pages/Label';
import { Join, Login } from './pages/Login';
import { Models } from './pages/Models';
import { ProjectLayout } from './pages/ProjectLayout';
import { Projects } from './pages/Projects';
import { ProjectSettings } from './pages/ProjectSettings';
import { Results } from './pages/Results';
import { RunPage } from './pages/Run';
import { SectionPage } from './pages/Section';
import { Train } from './pages/Train';
import { VideoPage } from './pages/Video';
import { Videos } from './pages/Videos';
import { Workers } from './pages/Workers';

const TAB =
  'rounded-md px-3 py-1.5 text-sm aria-[current=page]:bg-raised aria-[current=page]:text-ink';

function Shell() {
  const { user, loading, error, can, signOut } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const system = useQuery({
    queryKey: ['system'],
    queryFn: () => get<SystemStatus>('/system'),
    enabled: can('admin'),
    refetchInterval: 30_000,
  });
  if (loading) return <Loading />;
  if (error) {
    return (
      <main className="mx-auto max-w-lg p-10">
        <Problem error={error} retry={() => window.location.reload()} />
      </main>
    );
  }
  if (!user) return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  const alerts = system.data?.alerts.length ?? 0;
  const labeling = /\/(label|sections)\/./.test(location.pathname);
  const links: [string, string][] = [
    ['/projects', 'Projects'],
    ['/models', 'Models'],
    ['/workers', 'Workers'],
    ...(can('admin') ? [['/settings', 'Settings'] as [string, string]] : []),
  ];
  return (
    <div className="flex h-dvh flex-col">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-accent focus:p-3 focus:text-page"
      >
        Skip to content
      </a>
      <header className="flex shrink-0 flex-wrap items-center gap-x-6 gap-y-2 border-b border-line bg-panel px-4 py-2.5">
        <Link to="/projects" className="flex items-center gap-2 font-semibold">
          <img src="/icon.svg" alt="" className="size-6" /> VisionForge
        </Link>
        <button
          type="button"
          className="ml-auto p-1.5 md:hidden"
          aria-label="Menu"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? <X size={20} aria-hidden /> : <Menu size={20} aria-hidden />}
        </button>
        <nav
          aria-label="Main"
          className={`${open ? 'flex' : 'hidden'} w-full flex-col gap-1 text-soft md:flex md:w-auto md:flex-row`}
        >
          {links.map(([to, name]) => (
            <NavLink key={to} to={to} className={TAB} onClick={() => setOpen(false)}>
              {name}
            </NavLink>
          ))}
        </nav>
        <div
          className={`${open ? 'flex' : 'hidden'} w-full items-center gap-2 md:ml-auto md:flex md:w-auto`}
        >
          {alerts > 0 && (
            <Link
              to="/settings/system"
              className="flex items-center gap-1.5 rounded-md px-2 py-1.5 text-sm text-warn hover:bg-raised"
            >
              <TriangleAlert size={16} aria-hidden />
              {alerts} {alerts === 1 ? 'alert' : 'alerts'}
            </Link>
          )}
          <NavLink to="/account" className={`${TAB} flex items-center gap-2 text-soft`}>
            <CircleUser size={18} aria-hidden /> {user.name}
          </NavLink>
          <button
            type="button"
            className="rounded-md px-3 py-1.5 text-sm text-soft hover:text-ink"
            onClick={() => void signOut().then(() => navigate('/login'))}
          >
            Sign out
          </button>
        </div>
      </header>
      <main id="content" tabIndex={-1} className="min-h-0 grow overflow-y-auto outline-none">
        {labeling ? (
          <Outlet />
        ) : (
          <div className="mx-auto max-w-7xl p-4 sm:p-6">
            <Outlet />
          </div>
        )}
      </main>
    </div>
  );
}

function Needs({ least }: { least: Role }) {
  const { can } = useAuth();
  if (can(least)) return <Outlet />;
  return (
    <Empty title="You do not have access to this page">Ask an administrator if you need it.</Empty>
  );
}

function NotFound() {
  return (
    <Empty title="This page does not exist">
      <LinkButton to="/projects">Go to projects</LinkButton>
    </Empty>
  );
}

function Crash() {
  return (
    <main className="mx-auto max-w-lg p-10">
      <Problem
        error={new Error('This page stopped working. Loading it again usually helps.')}
        retry={() => window.location.reload()}
      />
    </main>
  );
}

const router = createBrowserRouter([
  { path: '/login', element: <Login />, errorElement: <Crash /> },
  { path: '/join/:token', element: <Join />, errorElement: <Crash /> },
  {
    path: '/',
    element: <Shell />,
    errorElement: <Crash />,
    children: [
      { index: true, element: <Navigate to="/projects" replace /> },
      { path: 'projects', element: <Projects /> },
      { path: 'projects/:projectId/label/:imageId', element: <LabelPage /> },
      { path: 'projects/:projectId/videos/sections/:clipId', element: <SectionPage /> },
      {
        path: 'projects/:projectId',
        element: <ProjectLayout />,
        children: [
          { index: true, element: <Images /> },
          { path: 'label', element: <LabelStart /> },
          { path: 'videos', element: <Videos /> },
          { path: 'videos/:videoId', element: <VideoPage /> },
          { path: 'train', element: <Train /> },
          { path: 'runs/:runId', element: <RunPage /> },
          { path: 'results/:modelId?', element: <Results /> },
          { path: 'settings', element: <ProjectSettings /> },
        ],
      },
      { path: 'models', element: <Models /> },
      { path: 'workers', element: <Workers /> },
      { path: 'account', element: <Account /> },
      {
        element: <Needs least="admin" />,
        children: [{ path: 'settings/:tab?', element: <Admin /> }],
      },
      { path: '*', element: <NotFound /> },
    ],
  },
]);

export function App() {
  return <RouterProvider router={router} />;
}
