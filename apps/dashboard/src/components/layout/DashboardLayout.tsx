import React, { useEffect, useRef, useState } from 'react';
import { Outlet, useNavigate, useLocation, matchPath } from 'react-router-dom';
import { useAuthStore } from '../../stores/authStore';
import { alertesApi, feedbacksApi } from '../../services/api';
import type { AlertesResponse, UserRole } from '../../types';
import YamBoutonEntete from './YamBoutonEntete';
import BackButton from './BackButton';
import Sidebar, { SIDEBAR_ID } from './Sidebar';
import NotificationCenter, { type FileATraiter } from './NotificationCenter';
import { useMiseAJourAuto } from '../../hooks/useMiseAJourAuto';
import { sectionsPour, type NavSection } from './navigation';
import YamChatPanel, { YAM_PANEL_ID } from '../agent/YamChatPanel';
import { useYamStore } from '../../stores/yamStore';
import { useMediaQuery, DESKTOP_QUERY } from '../ui/useMediaQuery';
import { XCloseIcon } from '../common/Icons';
import { LIBELLES } from '../../utils/vocabulaire';
import { BUILD_DEMO, MENTION_DEMO } from '../../services/demo';

// Seuils d'espace utile du contenu (hors sidebar, marges et panneau YAM).
// L'écart de 40 px évite les bascules répétées quand la largeur varie près du seuil.
const COMPACT_ENTER_THRESHOLD = 760;
const COMPACT_EXIT_THRESHOLD = 800;

// ── Table centrale du bouton « Retour » ───────────────────────────────────────
// Pages profondes (non présentes dans le menu) qui affichent un BackButton en haut du contenu. Pour en ajouter
// une : une ligne ici. `fallback` = route de repli (arrivée directe par URL, sans historique interne) et son
// complément de libellé (« Retour au Répertoire »), selon le rôle. Les pages du menu n'ont pas de bouton retour.
interface BackFallback {
  to: string;
  label: string;
}
interface BackRoute {
  pattern: string;
  roles: UserRole[];
  fallback: (role: UserRole) => BackFallback;
}

const dashboardDuRole = (role: UserRole): BackFallback =>
  role === 'agency_manager' ? { to: '/agence', label: 'à la vue d’ensemble' } : { to: '/siege', label: 'à la vue d’ensemble' };

const BACK_ROUTES: BackRoute[] = [
  {
    pattern: '/agences/:agenceId/apercu',
    roles: ['cx_manager', 'agency_manager'],
    fallback: (role) => (role === 'cx_manager' ? { to: '/admin/gestion-agences', label: 'à la gestion des agences' } : dashboardDuRole(role)),
  },
  { pattern: '/parametres', roles: ['cx_manager', 'agency_manager'], fallback: dashboardDuRole },
];

// Un bug d'affichage du chat ne doit jamais casser le reste du dashboard :
// en cas d'erreur de rendu, le panneau disparaît et le reste de l'application continue.
class YamErrorBoundary extends React.Component<{ children: React.ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: unknown) {
    console.error('[YAM] panneau de chat désactivé suite à une erreur :', error);
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}

export default function DashboardLayout() {
  const { user, logout } = useAuthStore();
  const navigate = useNavigate();
  const location = useLocation();
  const [alertes, setAlertes] = useState<AlertesResponse | null>(null);
  const [alertesLoading, setAlertesLoading] = useState(false);
  const [fileATraiter, setFileATraiter] = useState<FileATraiter | null>(null);
  const yamOpen = useYamStore((s) => s.open);
  const toggleYam = useYamStore((s) => s.toggle);
  const closeYam = useYamStore((s) => s.close);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const isDesktop = useMediaQuery(DESKTOP_QUERY);
  const shellRef = useRef<HTMLDivElement>(null);
  const [compactNavigation, setCompactNavigation] = useState(false);
  // Les seuils portent sur la largeur intérieure réellement visible aux pages :
  // bornes du contenu, paddings CSS et éventuelle superposition de YAM inclus.
  useEffect(() => {
    const shell = shellRef.current;
    if (!shell) return;

    const updateNavigationMode = () => {
      const shellRect = shell.getBoundingClientRect();
      const shellStyle = window.getComputedStyle(shell);
      const expandedSidebarWidth = Number.parseFloat(shellStyle.getPropertyValue('--sidebar-width'));
      const layoutGutter = Number.parseFloat(shellStyle.getPropertyValue('--layout-gutter'));
      const main = shell.querySelector<HTMLElement>('.dashboard-main-inner');
      if (!main || !Number.isFinite(expandedSidebarWidth) || !Number.isFinite(layoutGutter)) return;

      const mainStyle = window.getComputedStyle(main);
      const contentPaddingLeft = Number.parseFloat(mainStyle.paddingLeft);
      const contentPaddingRight = Number.parseFloat(mainStyle.paddingRight);
      if (!Number.isFinite(contentPaddingLeft) || !Number.isFinite(contentPaddingRight)) return;

      // Coordonnées relatives au shell : la Sidebar est fixed, mais le contenu
      // réserve sa place via margin-left/width dans layout.css.
      const contentStart = expandedSidebarWidth + 2 * layoutGutter + contentPaddingLeft;
      const contentEnd = shellRect.width - contentPaddingRight;

      let visibleContentEnd = contentEnd;
      if (yamOpen) {
        const yamPanel = document.getElementById(YAM_PANEL_ID);
        if (yamPanel) {
          const panelStyle = window.getComputedStyle(yamPanel);
          const panelWidth = yamPanel.getBoundingClientRect().width;
          const panelRightInset = Number.parseFloat(panelStyle.right);
          if (Number.isFinite(panelWidth) && Number.isFinite(panelRightInset)) {
            // YAM est fixed et recouvre le contenu. Son bord gauche borne la
            // zone continue visible ; le padding droit déjà masqué n'est pas
            // déduit une seconde fois.
            const yamLeft = shellRect.width - panelRightInset - panelWidth;
            visibleContentEnd = Math.min(contentEnd, yamLeft);
          }
        }
      }

      const availableContentWidth = Math.max(0, visibleContentEnd - contentStart);
      setCompactNavigation((wasCompact) => {
        const threshold = wasCompact ? COMPACT_EXIT_THRESHOLD : COMPACT_ENTER_THRESHOLD;
        return availableContentWidth < threshold;
      });
    };

    updateNavigationMode();
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(updateNavigationMode) : null;
    observer?.observe(shell);
    const yamPanel = yamOpen ? document.getElementById(YAM_PANEL_ID) : null;
    if (yamPanel) observer?.observe(yamPanel);
    window.addEventListener('resize', updateNavigationMode);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', updateNavigationMode);
    };
  }, [yamOpen]);
  // Le tiroir est réservé aux téléphones ; tablette et desktop utilisent la sidebar adaptive.
  const collapsed = compactNavigation && isDesktop;
  const hamburgerRef = useRef<HTMLButtonElement>(null);
  // YAM : CX Manager et Agency Manager uniquement (l'Admin n'est jamais proposé, même si l'API le refuse aussi).
  const canUseYam = user?.role === 'cx_manager' || user?.role === 'agency_manager' || user?.role === 'direction' || user?.role_secondaire === 'direction';

  // La sidebar mobile (tiroir) se ferme dès qu'on change de page — couvre le
  // clic sur un lien de nav sans avoir besoin d'un handler par lien.
  useEffect(() => {
    setMobileMenuOpen(false);
  }, [location.pathname]);

  // Sur mobile, le menu est un tiroir modal : focus contenu, tabulation contenue,
  // fermeture Échap et restitution du focus au bouton qui l'a ouvert.
  useEffect(() => {
    if (!mobileMenuOpen) return;
    const sidebar = document.getElementById(SIDEBAR_ID);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const getFocusable = () =>
      Array.from(
        sidebar?.querySelectorAll<HTMLElement>(
          'a[href], button:not(:disabled), [tabindex]:not([tabindex="-1"])'
        ) ?? []
      ).filter((element) => element.getAttribute('aria-hidden') !== 'true');

    (sidebar?.querySelector<HTMLElement>('.dashboard-mobile-close') ?? getFocusable()[0])?.focus();

    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMobileMenuOpen(false);
        hamburgerRef.current?.focus();
        return;
      }
      if (event.key !== 'Tab') return;

      const focusable = getFocusable();
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!first || !last) {
        event.preventDefault();
        sidebar?.focus();
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    const onResize = () => {
      if (window.innerWidth >= 768) setMobileMenuOpen(false);
    };
    document.addEventListener('keydown', onKey);
    window.addEventListener('resize', onResize);
    return () => {
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', onResize);
      document.body.style.overflow = previousOverflow;
      hamburgerRef.current?.focus();
    };
  }, [mobileMenuOpen]);

  // Badge du menu « Alertes » : alertes de seuil actives (la page Alertes ne garde qu'elles). Cloche : la file « À traiter »
  // (même liste que l'onglet de la page Avis, voir utils/fileATraiter.ts). Rafraîchies à chaque changement de page.
  // L'Admin n'a ni l'une ni l'autre.
  const [majBadges, setMajBadges] = useState(0);
  const badgesSilencieux = useRef(false);
  useEffect(() => {
    if (user?.role !== 'cx_manager' && user?.role !== 'agency_manager') return;
    let cancelled = false;
    // Mise à jour automatique : silencieuse (les nombres affichés restent jusqu'à la réponse, et y restent si elle échoue).
    const silencieux = badgesSilencieux.current;
    badgesSilencieux.current = false;
    if (!silencieux) setAlertesLoading(true);
    alertesApi
      .list()
      .then((r) => { if (!cancelled) setAlertes(r.data ?? null); })
      .catch(() => { if (!cancelled && !silencieux) setAlertes(null); });
    feedbacksApi
      .list({ a_traiter: true, limit: 8, offset: 0 })
      .then((r) => {
        if (cancelled) return;
        const total = Number(r.headers?.['x-total-count']);
        const avis = Array.isArray(r.data) ? r.data : [];
        setFileATraiter({ avis, total: Number.isFinite(total) ? total : avis.length });
      })
      .catch(() => { if (!cancelled && !silencieux) setFileATraiter(null); })
      .finally(() => { if (!cancelled) setAlertesLoading(false); });
    return () => { cancelled = true; };
  }, [user?.role, location.pathname, majBadges]);
  useMiseAJourAuto(() => { badgesSilencieux.current = true; setMajBadges((n) => n + 1); }, { actif: user?.role === 'cx_manager' || user?.role === 'agency_manager' });
  const alertesActives = alertes?.alertes_seuil?.length ?? 0;

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  // Badge « Alertes » du menu = alertes de seuil actives ; la cloche compte la file « À traiter ».
  const navSections: NavSection[] = (user ? sectionsPour(user) : []).map((section) => ({
    ...section,
    items: section.items.map((item) =>
      item.path === '/alertes' && alertesActives > 0 ? { ...item, badge: alertesActives, badgeUrgent: true } : item,
    ),
  }));
  const backRoute = user
    ? BACK_ROUTES.find((r) => r.roles.includes(user.role) && matchPath({ path: r.pattern, end: true }, location.pathname))
    : undefined;
  const backFallback = backRoute && user ? backRoute.fallback(user.role) : undefined;

  // Fil d'Ariane dynamique
  const getBreadcrumb = () => {
    if (location.pathname.includes('/statistiques')) return 'Statistiques';
    if (location.pathname.includes('/admin/organisations')) return 'Organisations';
    if (location.pathname.includes('/admin/facturation')) return 'Facturation';
    if (location.pathname.includes('/admin/journal')) return 'Journal d’audit';
    if (location.pathname.includes('/admin/gestion-agences')) return 'Gestion des agences';
    if (location.pathname.includes('/admin/permissions')) return 'Rôles & permissions';
    if (location.pathname.includes('/admin/settings')) return 'Paramètres';
    if (location.pathname.includes('/parametres')) return 'Paramètres';
    if (location.pathname.includes('/mon-agence')) return 'Mon agence';
    if (location.pathname.includes('/apercu')) return 'Agence';
    if (location.pathname.includes('/admin/dashboard')) return 'Tableau de bord';
    if (location.pathname.includes('/siege')) return 'Vue d’ensemble';
    if (location.pathname.includes('/agence')) return 'Vue d’ensemble';
    if (location.pathname.includes('/feedbacks')) return user?.role === 'cx_manager' ? 'Avis du réseau' : 'Avis clients';
    if (location.pathname.includes('/alertes')) return 'Alertes';
    if (location.pathname.includes('/actions')) return LIBELLES.actionPluriel;
    if (location.pathname.includes('/issues')) return 'Problèmes à traiter';
    if (location.pathname.includes('/suggestions')) return 'Suggestions';
    if (location.pathname.includes('/demandes-rappel')) return 'Demandes de rappel';
    if (location.pathname.includes('/veille')) return 'Réseaux sociaux';
    if (location.pathname.startsWith('/direction')) return 'Tableau de direction';
    if (location.pathname.startsWith('/equipe/croisement')) return 'Clients et équipes';
    if (location.pathname.startsWith('/equipe/ecoute')) return user?.role === 'rh' ? 'Idées et actions' : 'Plan d’action';
    if (location.pathname.startsWith('/equipe/equipes')) return user?.role === 'rh' ? 'Équipes et affiches' : 'Affiches QR';
    if (location.pathname.startsWith('/equipe/chefs')) return 'Chefs d’unité';
    if (location.pathname.startsWith('/equipe')) return user?.role === 'rh' ? 'Écoute des équipes' : 'Écoute de mon équipe';
    return 'Tableau de bord';
  };

  // Pages dont la bannière d'en-tête (et donc le fil d'Ariane) a été retirée :
  // Feedbacks, Alertes/Actions/Issues/Suggestions (titre de page dédié), Gestion des agences (tous rôles), Statistiques
  // uniquement pour le CX Manager (les vues Admin/Agence gardent leur bannière),
  // et l'ensemble des pages de l'Agency Manager (fil d'Ariane jugé superflu pour ce rôle).
  const hideBreadcrumb =
    location.pathname.includes('/feedbacks') ||
    ['/alertes', '/actions', '/issues', '/suggestions'].some((p) => location.pathname.startsWith(p)) ||
    location.pathname.includes('/apercu') ||
    location.pathname.includes('/admin/gestion-agences') ||
    (location.pathname.includes('/statistiques') && user?.role === 'cx_manager') ||
    user?.role === 'agency_manager' ||
    // RH, chef d'unité, direction : le menu situe déjà la page ; le titre de la page suffit (un seul repère).
    user?.role === 'rh' || user?.role === 'chef_unite' || user?.role === 'direction';


  return (

    <div
      ref={shellRef}
      className={`app-shell${collapsed ? ' app-shell--collapsed' : ''}${yamOpen ? ' app-shell--yam-ouvert' : ''}`}
    >
      {/* Voile derrière le tiroir mobile : ferme la sidebar au clic extérieur (mobile/tablette uniquement). */}
      <div
        className={`dashboard-sidebar-overlay${mobileMenuOpen ? ' is-open' : ''}`}
        onClick={() => setMobileMenuOpen(false)}
        aria-hidden="true"
      />

      <Sidebar
        user={user}
        sections={navSections}
        collapsed={collapsed}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        onLogout={handleLogout}
      />

      {/* ── Zone Contenu Principal ── */}
      <div className="dashboard-content">
        {/* Démonstration publique : rappel discret et permanent que rien ici n'est réel. */}
        {BUILD_DEMO && (
          <div
            role="note"
            className="bandeau-demo"
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px',
              padding: '7px 16px',
              background: 'var(--color-bon-fond)',
              color: 'var(--color-bon-texte)',
              fontSize: 'var(--text-xs)',
              fontWeight: 'var(--weight-semibold)',
              letterSpacing: '0.01em',
              textAlign: 'center',
            }}
          >
            <span aria-hidden="true" style={{ width: '6px', height: '6px', borderRadius: '50%', background: 'var(--color-marque)', flexShrink: 0 }} />
            {MENTION_DEMO}
          </div>
        )}
        {/* ── Top Bar Header (Breadcrumb + Search + Quick Actions) ── */}
        <header
          className="dashboard-header-inner"
          style={{
            height: '70px',
            padding: '0 36px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            background: 'transparent',
            width: '100%',
            maxWidth: '100%',
            boxSizing: 'border-box',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
            {/* Bouton hamburger : réservé au drawer téléphone (< 768 px). */}
            <button
              type="button"
              ref={hamburgerRef}
              className="dashboard-hamburger"
              onClick={() => setMobileMenuOpen((o) => !o)}
              aria-label={mobileMenuOpen ? 'Fermer le menu' : 'Ouvrir le menu'}
              aria-expanded={mobileMenuOpen}
              aria-controls={SIDEBAR_ID}
              style={{
                width: '44px',
                height: '44px',
                borderRadius: '10px',
                background: 'var(--color-surface)',
                border: '1px solid var(--color-trait)',
                alignItems: 'center',
                justifyContent: 'center',
                cursor: 'pointer',
                flexShrink: 0,
                padding: 0,
              }}
            >
              {mobileMenuOpen ? (
                <XCloseIcon size={18} color="var(--color-encre)" />
              ) : (
                <span style={{ display: 'flex', flexDirection: 'column', gap: '4px', width: '16px' }}>
                  <span style={{ height: '2px', borderRadius: '1px', background: 'var(--color-encre)' }} />
                  <span style={{ height: '2px', borderRadius: '1px', background: 'var(--color-encre)' }} />
                  <span style={{ height: '2px', borderRadius: '1px', background: 'var(--color-encre)' }} />
                </span>
              )}
            </button>

            {/* Fil d'Ariane */}
            {hideBreadcrumb ? (
              <div />
            ) : (
              <div className="dashboard-fil" style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-sm)', minWidth: 0, overflow: 'hidden' }}>
                <span className="dashboard-fil__racine" style={{ color: 'var(--color-text-muted)', fontWeight: 'var(--weight-semibold)', whiteSpace: 'nowrap' }}>IKAN AI</span>
                <span className="dashboard-fil__sep" style={{ color: 'var(--color-border)' }}>/</span>
                <span className="dashboard-fil__page" title={getBreadcrumb()} style={{ color: 'var(--color-encre)', fontWeight: 'var(--weight-semibold)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{getBreadcrumb()}</span>
              </div>
            )}
          </div>

          {/* Actions Droite Header */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '14px' }}>

            {/* Cloche = centre de notifications (événements récents, lien vers l'alerte).
                Masquée pour l'Admin : aucun flux d'alertes CX pour ce rôle (plus de bouton désactivé inutile). */}
            {user && (user.role === 'cx_manager' || user.role === 'agency_manager') && (
              <NotificationCenter file={fileATraiter} loading={alertesLoading} showAgency={user.role === 'cx_manager'} />
            )}

            {/* YAM, dans le coin droit (le compte est en bas du menu latéral) */}
            {canUseYam && <YamBoutonEntete ouvert={yamOpen} onBasculer={toggleYam} />}
          </div>
        </header>

        {/* Contenu de la Page */}
        <main
          className="dashboard-main-inner"
          style={{
            flex: 1,
            padding: '12px 36px 40px',
            width: '100%',
            maxWidth: '100%',
            minWidth: 0,
            boxSizing: 'border-box',
          }}
        >
          {backFallback && (
            <div style={{ marginBottom: '12px' }}>
              <BackButton fallbackTo={backFallback.to} fallbackLabel={backFallback.label} />
            </div>
          )}
          <Outlet />
        </main>
      </div>

      {/* Panneau de chat YAM : fixé par-dessus la page (hors flux), une conversation par utilisateur */}
      {canUseYam && user && (
        <YamErrorBoundary>
          <YamChatPanel key={user.id} open={yamOpen} onClose={closeYam} />
        </YamErrorBoundary>
      )}

    </div>
  );
}
