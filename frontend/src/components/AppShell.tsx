"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { getHealth } from "@/lib/api";
import { logout, logoutEverywhere } from "@/lib/auth";
import { useWorkspace } from "@/lib/workspace-context";
import { Alert, Button, Card, Field, inputClass, Loading, cx } from "@/components/ui";
import { createWorkspace } from "@/lib/workspaces";
import { createShortcutMatcher, focusPrimaryInput, goKeysFor, shouldIgnoreKey } from "@/lib/shortcuts";
import { isTourDone, markTourDone, TOUR_START_EVENT } from "@/lib/tour";
import { cycleTheme } from "@/lib/theme";
import ThemeToggle from "@/components/ThemeToggle";
import Tooltip from "@/components/Tooltip";
import ShortcutsDialog from "@/components/ShortcutsDialog";
import Tour from "@/components/Tour";
import {
  AgentIcon,
  BeakerIcon,
  ChartIcon,
  ChatIcon,
  ChevronIcon,
  CloseIcon,
  CompassIcon,
  DocumentsIcon,
  FlaskIcon,
  GraphIcon,
  HomeIcon,
  InspectIcon,
  KeyboardIcon,
  LayersIcon,
  LogoutIcon,
  MenuIcon,
  ScissorsIcon,
  UploadIcon,
} from "@/components/icons";

interface NavItem {
  href: string;
  label: string;
  /** one line shown in the sidebar tooltip */
  description: string;
  icon: (props: React.SVGProps<SVGSVGElement>) => JSX.Element;
}

export const NAV: Array<{ section: string; items: NavItem[] }> = [
  {
    section: "",
    items: [{ href: "/", label: "Dashboard", description: "Counts, recent documents and quick actions for this workspace.", icon: HomeIcon }],
  },
  {
    section: "Ask",
    items: [
      { href: "/chat", label: "Chat", description: "Conversation with your documents; follow-ups understand context and answers cite sources.", icon: ChatIcon },
      { href: "/agent", label: "Agent", description: "Picks the right tool per question (search, graph, files, stats or a calculator) and shows its steps.", icon: AgentIcon },
      { href: "/graph", label: "Knowledge graph", description: "Entities found in your documents and how they connect, each link backed by a passage.", icon: GraphIcon },
    ],
  },
  {
    section: "Library",
    items: [
      { href: "/upload", label: "Upload", description: "Add PDFs, text, scans or images. Text, tables and OCR are extracted for search.", icon: UploadIcon },
      { href: "/documents", label: "Documents", description: "Every document in this workspace with its processing status; delete ones you no longer need.", icon: DocumentsIcon },
      { href: "/inspector", label: "Inspector", description: "How each file was read: its chunks, tables, OCR pages and text found in images.", icon: InspectIcon },
      { href: "/workspaces", label: "Workspaces", description: "Create workspaces and manage who can view or edit each one.", icon: LayersIcon },
    ],
  },
  {
    section: "Labs",
    items: [
      { href: "/chunking-lab", label: "Chunking lab", description: "Compare chunking strategies and sizes on your own text.", icon: ScissorsIcon },
      { href: "/retrieval-lab", label: "Retrieval lab", description: "Dense vs full-text vs hybrid search, reranking and query rewrites side by side.", icon: FlaskIcon },
      { href: "/eval", label: "Evaluation", description: "Golden question sets scored with recall, MRR, NDCG and an LLM judge.", icon: ChartIcon },
      { href: "/experiments", label: "Experiments", description: "A/B test two retrieval setups with confidence intervals.", icon: BeakerIcon },
    ],
  },
];

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2.5">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-brand-500 to-brand-700 dark:to-indigo-700 text-sm font-bold text-white shadow-sm">
        K
      </span>
      <span className="leading-tight">
        <span className="block text-sm font-semibold text-slate-900">KnowledgeFlow</span>
        <span className="block text-[11px] text-slate-500">Research copilot</span>
      </span>
    </Link>
  );
}

function WorkspaceSwitcher() {
  const { workspaces, workspaceId, setWorkspaceId, workspace } = useWorkspace();
  return (
    <div className="px-3" data-tour="workspace">
      <label htmlFor="kf-workspace" className="mb-1 block px-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
        Workspace
      </label>
      <select
        id="kf-workspace"
        value={workspaceId}
        onChange={(e) => setWorkspaceId(Number(e.target.value))}
        className="block w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-sm font-medium text-slate-900 shadow-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
      >
        {workspaces.length === 0 && <option value={workspaceId}>General</option>}
        {workspaces.map((w) => (
          <option key={w.id} value={w.id}>
            {w.name}
          </option>
        ))}
      </select>
      {workspace && (
        <p className="mt-1 px-1 text-[11px] text-slate-500">
          {workspace.document_count} document{workspace.document_count === 1 ? "" : "s"}
          {workspace.role ? ` · ${workspace.role}` : ""}
        </p>
      )}
    </div>
  );
}

function HealthDot() {
  const [state, setState] = useState<"checking" | "ok" | "down">("checking");
  useEffect(() => {
    let alive = true;
    const check = () =>
      getHealth()
        .then((h) => alive && setState(h.db_connected ? "ok" : "down"))
        .catch(() => alive && setState("down"));
    check();
    const timer = setInterval(check, 30000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  const tone = state === "ok" ? "bg-emerald-500" : state === "down" ? "bg-red-500" : "bg-slate-300";
  const label = state === "ok" ? "Connected" : state === "down" ? "Offline" : "Checking…";
  const help =
    state === "ok"
      ? "The API and database are reachable. Checked every 30 seconds."
      : state === "down"
        ? "The API or its database can't be reached. Check that the backend is running."
        : "Checking the API and database…";
  return (
    <Tooltip content={help} side="top">
      <span className="flex items-center gap-2 text-xs text-slate-500" tabIndex={0}>
        <span className={cx("h-2 w-2 rounded-full", tone, state === "ok" && "shadow-[0_0_0_3px_rgb(16_185_129/0.15)]")} />
        {label}
      </span>
    </Tooltip>
  );
}

function Sidebar({
  email,
  onNavigate,
  onShowShortcuts,
  onStartTour,
}: {
  email: string | null;
  onNavigate?: () => void;
  onShowShortcuts: () => void;
  onStartTour: () => void;
}) {
  const pathname = usePathname() ?? "/";
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-16 items-center px-5">
        <Logo />
      </div>
      <WorkspaceSwitcher />
      <nav className="scrollbar-thin mt-4 flex-1 space-y-5 overflow-y-auto px-3 pb-4" aria-label="Main">
        {NAV.map((group) => (
          <div key={group.section || "home"} data-tour={group.section ? `section-${group.section.toLowerCase()}` : undefined}>
            {group.section && (
              <p className="mb-1 px-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">{group.section}</p>
            )}
            <ul className="space-y-0.5">
              {group.items.map((item) => {
                const active = isActive(pathname, item.href);
                const Icon = item.icon;
                return (
                  <li key={item.href} data-tour={`nav-${item.href}`}>
                    <Tooltip content={item.description} shortcut={goKeysFor(item.href)} className="block">
                      <Link
                        href={item.href}
                        onClick={onNavigate}
                        aria-current={active ? "page" : undefined}
                        className={cx(
                          "group flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-sm font-medium transition-colors",
                          active ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                        )}
                      >
                        <Icon className={cx("h-[18px] w-[18px]", active ? "text-brand-600" : "text-slate-400 group-hover:text-slate-600")} />
                        {item.label}
                      </Link>
                    </Tooltip>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <div className="space-y-2 border-t border-slate-200 px-3 py-3">
        <div className="flex items-center justify-between gap-2 px-2" data-tour="status">
          <HealthDot />
          <div className="flex items-center" data-tour="help">
            <Tooltip content="Keyboard shortcuts" shortcut={["?"]} side="top">
              <button type="button" onClick={onShowShortcuts} aria-label="Keyboard shortcuts" className={FOOTER_ICON}>
                <KeyboardIcon className="h-4 w-4" />
              </button>
            </Tooltip>
            <Tooltip content="Replay the guided tour" side="top">
              <button type="button" onClick={onStartTour} aria-label="Take the tour" className={FOOTER_ICON}>
                <CompassIcon className="h-4 w-4" />
              </button>
            </Tooltip>
            <Tooltip content="Theme: light, dark or system" shortcut={["t"]} side="top">
              <ThemeToggle showLabel={false} className={FOOTER_ICON} />
            </Tooltip>
          </div>
        </div>
        {email ? <AccountMenu email={email} /> : <p className="px-2 text-xs text-slate-400">Local mode · sign-in is off</p>}
      </div>
    </div>
  );
}

const FOOTER_ICON =
  "inline-flex h-8 w-8 items-center justify-center rounded-md text-slate-500 hover:bg-slate-100 hover:text-slate-900";

/** The signed-in account as one card; its menu (opening upwards) holds the sign-out actions. */
function AccountMenu({ email }: { email: string }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const firstItemRef = useRef<HTMLButtonElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    firstItemRef.current?.focus();
    const onDown = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey, true);
    };
  }, [open]);

  const name = email.split("@")[0];
  const item =
    "flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-sm text-slate-700 hover:bg-slate-100 focus:bg-slate-100 focus:outline-none";
  return (
    <div ref={rootRef} className="relative">
      {open && (
        <div
          role="menu"
          aria-label="Account"
          className="absolute bottom-full left-0 right-0 z-30 mb-2 rounded-xl border border-slate-200 bg-white p-1.5 shadow-lg"
        >
          <div className="border-b border-slate-100 px-2.5 pb-2 pt-1">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-400">Signed in as</p>
            <p className="truncate text-sm font-medium text-slate-800" title={email}>
              {email}
            </p>
          </div>
          <div className="pt-1">
            <button ref={firstItemRef} role="menuitem" type="button" onClick={logout} className={item}>
              <LogoutIcon className="h-4 w-4 text-slate-500" />
              Log out
            </button>
            <button
              role="menuitem"
              type="button"
              onClick={() => {
                setOpen(false);
                if (window.confirm("Sign out on every browser and device where you're signed in?")) logoutEverywhere();
              }}
              className={item}
              title="Ends every session on all browsers and devices, for example after using a shared computer."
            >
              <LogoutIcon className="h-4 w-4 text-red-500" />
              <span className="text-red-600">Sign out everywhere</span>
            </button>
          </div>
        </div>
      )}
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Account menu"
        className={cx(
          "flex w-full items-center gap-2.5 rounded-lg border px-2 py-1.5 text-left transition-colors",
          open ? "border-slate-300 bg-slate-100" : "border-slate-200 hover:bg-slate-50"
        )}
      >
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-600 text-sm font-semibold uppercase text-white">
          {email[0]}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium text-slate-800">{name}</span>
          <span className="block truncate text-[11px] text-slate-500">{email}</span>
        </span>
        <ChevronIcon className={cx("h-4 w-4 shrink-0 text-slate-400 transition-transform", !open && "rotate-180")} />
      </button>
    </div>
  );
}

/** Shown to a signed-in user who isn't a member of any workspace yet. */
function FirstWorkspace() {
  const { refresh, setWorkspaceId } = useWorkspace();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const created = await createWorkspace(name.trim());
      await refresh();
      setWorkspaceId(created.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the workspace");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-lg py-10">
      <Card title="Welcome to KnowledgeFlow" description="You're not a member of any workspace yet.">
        <p className="mb-4 text-sm text-slate-600">
          Create your own workspace to start uploading documents, or ask a workspace owner to add you by the
          email you signed in with.
        </p>
        <form onSubmit={onSubmit} className="space-y-4">
          <Field label="Workspace name">
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Engineering"
              className={inputClass}
            />
          </Field>
          {error && <Alert tone="error">{error}</Alert>}
          <Button type="submit" loading={busy} disabled={!name.trim()}>
            Create workspace
          </Button>
        </form>
      </Card>
    </div>
  );
}

export default function AppShell({ email, children }: { email: string | null; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const [tourOpen, setTourOpen] = useState(false);
  const pathname = usePathname();
  const router = useRouter();
  const { loading, error, workspaces } = useWorkspace();
  const noWorkspace = !loading && !error && !!email && workspaces.length === 0;

  useEffect(() => setOpen(false), [pathname]);

  const openShortcuts = useCallback(() => {
    setOpen(false);
    setShowShortcuts(true);
  }, []);
  const closeShortcuts = useCallback(() => setShowShortcuts(false), []);
  const beginTour = useCallback(() => {
    setOpen(false);
    setShowShortcuts(false);
    setTourOpen(true);
  }, []);
  const endTour = useCallback(() => {
    markTourDone(); // finished or skipped: either way, don't start it again on its own
    setTourOpen(false);
  }, []);

  // "Take the tour" buttons elsewhere (e.g. the dashboard) fire this event
  useEffect(() => {
    window.addEventListener(TOUR_START_EVENT, beginTour);
    return () => window.removeEventListener(TOUR_START_EVENT, beginTour);
  }, [beginTour]);

  // first visit with a workspace: start the tour once the app has settled
  const autoTour = useRef<{ checked: boolean; timer?: ReturnType<typeof setTimeout> }>({ checked: false });
  useEffect(() => {
    if (autoTour.current.checked || loading || error || noWorkspace) return;
    autoTour.current.checked = true;
    if (!isTourDone()) autoTour.current.timer = setTimeout(() => setTourOpen(true), 600);
  }, [loading, error, noWorkspace]);
  useEffect(() => () => clearTimeout(autoTour.current.timer), []);

  // keyboard shortcuts (see lib/shortcuts.ts); paused while a dialog or the tour is open
  const matcher = useRef(createShortcutMatcher());
  const overlayOpen = showShortcuts || tourOpen;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (overlayOpen || shouldIgnoreKey(event)) {
        matcher.current.reset();
        return;
      }
      const action = matcher.current.feed(event.key, Date.now());
      if (!action) return;
      if (action.type === "navigate") router.push(action.href);
      else if (action.type === "help") openShortcuts();
      else if (action.type === "theme") cycleTheme();
      else if (action.type === "focus-search" && !focusPrimaryInput()) return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [overlayOpen, router, openShortcuts]);

  const sidebarProps = { email, onShowShortcuts: openShortcuts, onStartTour: beginTour };

  return (
    <div className="min-h-screen">
      {/* desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 border-r border-slate-200 bg-white lg:block">
        <Sidebar {...sidebarProps} />
      </aside>

      {/* mobile top bar + drawer */}
      <div className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-slate-200 bg-white/90 px-4 backdrop-blur lg:hidden">
        <Logo />
        <button
          onClick={() => setOpen(true)}
          className="rounded-md p-2 text-slate-600 hover:bg-slate-100"
          aria-label="Open navigation"
        >
          <MenuIcon />
        </button>
      </div>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true">
          <div className="absolute inset-0 bg-slate-900/40 dark:bg-black/60" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 max-w-[85%] bg-white shadow-xl">
            <button
              onClick={() => setOpen(false)}
              className="absolute right-3 top-4 rounded-md p-1.5 text-slate-500 hover:bg-slate-100"
              aria-label="Close navigation"
            >
              <CloseIcon />
            </button>
            <Sidebar {...sidebarProps} onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}

      <main className="lg:pl-64">
        <div className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          {error && (
            <Alert tone="error" title="Can't reach the backend" className="mb-6">
              {error}. Check that the API is running and NEXT_PUBLIC_API_URL points at it.
            </Alert>
          )}
          {loading ? <Loading label="Loading workspace…" /> : noWorkspace ? <FirstWorkspace /> : children}
        </div>
      </main>

      {showShortcuts && <ShortcutsDialog onClose={closeShortcuts} onStartTour={beginTour} />}
      {tourOpen && <Tour onClose={endTour} />}
    </div>
  );
}
