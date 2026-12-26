import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { dateLisible } from '../admin/facturationManuelle';
import { userFacingError } from '../../utils/userFacingError';
import { createPortal } from 'react-dom';
import { useNavigate } from 'react-router-dom';
import { organisationsApi } from '../../services/api';
import type { User, UtilisationOrganisation, QuotaUtilisation } from '../../types';
import { ChevronDownIcon, ChevronUpIcon, SettingsIcon, LockIcon, CheckIcon, LogOutIcon, ClockIcon } from '../common/Icons';
import { RESPONSABLE_CX, ROLE_LABELS_PLURIEL } from '../../utils/vocabulaire';
import { SUPPORT_EMAIL } from '../../utils/contact';

// À confirmer : adresse de support (utils/contact.ts) affichée dans « Obtenir de l'aide » et pour la mise à niveau vers Entreprise (devis).

// Catalogue d'affichage des forfaits payants (paiement en ligne Stripe si configuré ; sinon, pendant le pilote, demande à l'équipe
// IKAN AI, qui envoie la facture : Stripe n'encaisse pas pour une entreprise établie au Burkina Faso).
// Miroir des limites définies dans apps/api/app/services/plan_catalog.py (PLANS) —
// à garder synchronisé si les forfaits changent. Le prix n'existe nulle part côté
// API (seul le Price Stripe le connaît) : il est dupliqué ici uniquement pour
// l'affichage, la valeur réellement facturée reste celle du Price Stripe.
const CATALOGUE_OFFRES: Record<'starter' | 'pro', { nom: string; prix: string; limites: string[] }> = {
  starter: {
    nom: 'Starter',
    prix: '30 000 FCFA / mois',
    limites: ['Jusqu\'à 3 agences', `1 ${RESPONSABLE_CX}`, 'Avis clients illimités'],
  },
  pro: {
    nom: 'Pro',
    prix: '50 000 FCFA / mois',
    limites: ['Jusqu\'à 10 agences', `3 ${ROLE_LABELS_PLURIEL.cx_manager.toLowerCase()}`, 'Avis clients illimités', 'Détection des avis contradictoires'],
  },
};

// Offres proposables en libre-service depuis le forfait actuel : Gratuit voit
// Starter ET Pro, Starter ne voit plus que Pro, Pro/Entreprise n'ont rien en
// libre-service (Entreprise reste sur devis, cf. mailtoNiveau).
function offresDisponiblesPour(planCode: string | undefined): ('starter' | 'pro')[] {
  if (!planCode || planCode === 'gratuit') return ['starter', 'pro'];
  if (planCode === 'starter') return ['pro'];
  return [];
}

interface UserMenuProps {
  user: User | null;
  onLogout: () => void | Promise<void>;
  /**
   * `menu` : en bas du menu latéral (fond foncé). La liste s'ouvre vers le haut, en portail (le menu latéral coupe ce qui
   * dépasse) ; menu replié : l'avatar seul, la liste s'ouvre à droite.
   */
  placement?: 'entete' | 'menu';
  collapsed?: boolean;
}

/** Position de la liste quand le menu utilisateur est dans le menu latéral (coordonnées de l'écran). */
interface PositionListe { left: number; bottom: number; maxHeight: number }
const LARGEUR_LISTE = 330;

const itemStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: '10px',
  width: '100%',
  padding: '9px 16px',
  background: 'transparent',
  border: 'none',
  textAlign: 'left',
  fontFamily: 'inherit',
  fontSize: 'var(--text-sm)',
  fontWeight: 'var(--weight-semibold)',
  color: 'var(--color-encre)',
  cursor: 'pointer',
  textDecoration: 'none',
  boxSizing: 'border-box',
};

function Separator() {
  return <div style={{ height: '1px', background: 'var(--color-trait)', margin: '6px 0' }} />;
}

function QuotaBar({ label, quota }: { label: string; quota: QuotaUtilisation }) {
  const illimite = quota.max === null;
  const ratio = illimite || !quota.max ? 0 : quota.actuel / quota.max;
  const couleur = ratio > 1 ? 'var(--color-critique-texte)' : ratio >= 0.8 ? 'var(--color-surveiller-texte)' : 'var(--color-marque)';

  return (
    <div style={{ marginBottom: '10px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)', marginBottom: '4px' }}>
        <span>{label}</span>
        <span style={{ color: 'var(--color-encre)', fontWeight: 'var(--weight-semibold)' }}>
          {quota.actuel} {illimite ? '· illimité' : `/ ${quota.max}`}
        </span>
      </div>
      <div style={{ height: '6px', background: 'var(--color-neutre-fond)', borderRadius: '9999px', overflow: 'hidden' }}>
        <div
          style={{
            height: '100%',
            width: illimite ? '100%' : `${Math.min(ratio, 1) * 100}%`,
            background: illimite ? 'var(--color-trait)' : couleur,
            borderRadius: '9999px',
          }}
        />
      </div>
    </div>
  );
}

export default function UserMenu({ user, onLogout, placement = 'entete', collapsed = false }: UserMenuProps) {
  const enMenu = placement === 'menu';
  const listeRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<PositionListe | null>(null);
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [utilisation, setUtilisation] = useState<UtilisationOrganisation | null>(null);
  const [utilisationErreur, setUtilisationErreur] = useState(false);
  const [utilisationOuverte, setUtilisationOuverte] = useState(false);
  const [offresOuvertes, setOffresOuvertes] = useState(false);
  const [checkoutEnCoursPour, setCheckoutEnCoursPour] = useState<'starter' | 'pro' | 'entreprise' | null>(null);
  // Facturation manuelle : résultat de la dernière demande de forfait (affiché à la place des offres).
  const [demande, setDemande] = useState<{ ton: 'succes' | 'erreur'; texte: string } | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  const isCX = user?.role === 'cx_manager';
  const isAdmin = user?.role === 'admin';

  // Fermeture au clic extérieur / Échap.
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      const cible = e.target as Node;
      if (ref.current?.contains(cible) || listeRef.current?.contains(cible)) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  // Dans le menu latéral : la liste se place au-dessus du déclencheur (à sa droite si le menu est replié), sans
  // dépasser de l'écran, et suit les redimensionnements.
  useLayoutEffect(() => {
    if (!open || !enMenu) return;
    const placer = () => {
      const r = ref.current?.getBoundingClientRect();
      if (!r) return;
      const marge = 8;
      const left = Math.max(marge, Math.min(collapsed ? r.right + 12 : r.left, window.innerWidth - LARGEUR_LISTE - marge));
      const bottom = collapsed ? window.innerHeight - r.bottom : window.innerHeight - r.top + marge;
      setPosition({ left, bottom, maxHeight: Math.max(240, window.innerHeight - bottom - 16) });
    };
    placer();
    window.addEventListener('resize', placer);
    return () => window.removeEventListener('resize', placer);
  }, [open, enMenu, collapsed]);

  // Les sections repliables repartent toujours fermées à la prochaine ouverture du menu.
  useEffect(() => {
    if (!open) {
      setUtilisationOuverte(false);
      setOffresOuvertes(false);
    }
  }, [open]);

  // Utilisation en temps réel : rechargée à chaque ouverture du menu (CX Manager uniquement).
  useEffect(() => {
    if (!open || !isCX) return;
    let annule = false;
    organisationsApi
      .utilisation()
      .then((res) => {
        if (!annule) {
          setUtilisation(res.data);
          setUtilisationErreur(false);
        }
      })
      .catch(() => {
        if (!annule) setUtilisationErreur(true);
      });
    return () => {
      annule = true;
    };
  }, [open, isCX]);

  if (!user) return null;

  // Dans le menu latéral, la liste sort par un portail : le menu latéral coupe tout ce qui dépasse de ses bords.
  const afficherListe = (liste: React.ReactElement) => (enMenu ? createPortal(liste, document.body) : liste);

  const initials = `${user.prenom?.[0] || 'A'}${user.nom?.[0] || 'D'}`.toUpperCase();
  const fullName = `${user.prenom || ''} ${user.nom || ''}`.trim() || 'Utilisateur';

  const sujetMiseANiveau = encodeURIComponent(
    `Mise à niveau du forfait${utilisation?.plan ? ` (actuel : ${utilisation.plan.nom})` : ''}${user.organisation_nom ? ` - ${user.organisation_nom}` : ''}`
  );
  const mailtoAide = `mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent('Demande d\'aide - IKAN AI')}`;
  // Conservé uniquement pour la mise à niveau vers Entreprise (sur devis, pas de Stripe).
  const mailtoNiveau = `mailto:${SUPPORT_EMAIL}?subject=${sujetMiseANiveau}`;

  // Offres en libre-service disponibles depuis le forfait actuel (peut en contenir
  // 0, 1 ou 2 — Starter ET Pro si l'organisation est encore en Gratuit).
  const offres = offresDisponiblesPour(utilisation?.plan?.code);
  // Entreprise reste sur devis : proposé seulement quand il ne reste aucune offre
  // en libre-service ET que l'organisation n'est pas déjà en Entreprise.
  const entrepriseProposable = offres.length === 0 && utilisation?.plan?.code !== 'entreprise';

  // Pendant le pilote, pas de paiement en ligne : la demande part à l'équipe IKAN AI, qui envoie la facture.
  const paiementEnLigne = utilisation?.paiement_en_ligne === true;
  const demanderForfait = async (planCode: 'starter' | 'pro' | 'entreprise') => {
    setCheckoutEnCoursPour(planCode);
    setDemande(null);
    try {
      await organisationsApi.demanderForfait(planCode);
      setDemande({ ton: 'succes', texte: 'Demande envoyée. L’équipe IKAN AI vous contacte avec la facture ; le forfait s’active dès le paiement reçu.' });
    } catch (err) {
      setDemande({ ton: 'erreur', texte: userFacingError(err, 'La demande n’a pas pu être envoyée. Réessayez, ou écrivez au support.') });
    } finally {
      setCheckoutEnCoursPour(null);
    }
  };

  const lancerCheckout = async (planCode: 'starter' | 'pro') => {
    if (!paiementEnLigne) {
      await demanderForfait(planCode);
      return;
    }
    setCheckoutEnCoursPour(planCode);
    try {
      const res = await organisationsApi.upgradeCheckout(planCode);
      window.location.href = res.data.checkout_url;
    } catch {
      setCheckoutEnCoursPour(null);
    }
  };

  return (
    <div ref={ref} style={{ position: 'relative' }}>
      <button
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={enMenu && collapsed ? `Compte de ${fullName}` : undefined}
        className={enMenu ? `user-menu-lateral${collapsed ? ' user-menu-lateral--replie' : ''}` : undefined}
        style={enMenu ? undefined : {
          display: 'flex',
          alignItems: 'center',
          gap: '10px',
          padding: '4px 10px 4px 8px',
          borderRadius: '9999px',
          background: 'var(--color-surface)',
          border: `1px solid ${open ? 'var(--color-encre)' : 'var(--color-border)'}`,
          cursor: 'pointer',
          fontFamily: 'inherit',
        }}
      >
        <div
          aria-hidden={enMenu ? true : undefined}
          style={{
            width: '30px', height: '30px', borderRadius: '50%', background: 'var(--color-bon-fond)', color: 'var(--color-bon-texte)',
            display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-xs)',
            flexShrink: 0,
          }}
        >
          {initials}
        </div>
        {enMenu ? (
          !collapsed && (
            <>
              <span className="user-menu-lateral__texte">
                <span className="user-menu-lateral__nom">{fullName}</span>
                {/* Administrateur : son rôle (il gère toute la plateforme), pas l'organisation à laquelle son compte est rattaché. */}
                {isAdmin ? <span className="user-menu-lateral__org">Administrateur</span> : user.organisation_nom && <span className="user-menu-lateral__org">{user.organisation_nom}</span>}
              </span>
              <ChevronUpIcon size={14} color="var(--sidebar-muted)" />
            </>
          )
        ) : (
          <>
            <span className="user-menu__nom" style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)' }}>{fullName}</span>
            <ChevronDownIcon size={14} color="var(--color-text-2)" />
          </>
        )}
      </button>

      {open && (!enMenu || position) && afficherListe(
        <div
          ref={listeRef}
          role="menu"
          style={{
            ...(enMenu && position
              ? { position: 'fixed', left: position.left, bottom: position.bottom, maxHeight: position.maxHeight, zIndex: 75 } // au-dessus du tiroir mobile (--z-drawer : 70)
              : { position: 'absolute', right: 0, top: 'calc(100% + 8px)', maxHeight: 'calc(100vh - 100px)' }),
            width: `${LARGEUR_LISTE}px`,
            overflowY: 'auto',
            background: 'var(--color-surface)',
            border: '1px solid var(--color-trait)',
            borderRadius: '16px',
            boxShadow: 'var(--shadow-dropdown)',
            padding: '8px 0',
            ...(enMenu ? {} : { zIndex: 60 }),
          }}
        >
          {/* En-tête : nom + email */}
          <div style={{ padding: '10px 16px 12px' }}>
            <div style={{ fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)', fontSize: 'var(--text-base)' }}>{fullName}</div>
            <div style={{ color: 'var(--color-text-2)', fontSize: 'var(--text-xs)', wordBreak: 'break-all' }}>{user.email}</div>
          </div>
          <Separator />

          {/* Paramètres — Admin : configuration système globale ; CX Manager/Agency
              Manager : paramètres de leur propre compte (nom, email, mot de passe). */}
          <button
            role="menuitem"
            style={itemStyle}
            onClick={() => {
              setOpen(false);
              navigate(isAdmin ? '/admin/settings' : '/parametres');
            }}
          >
            <SettingsIcon size={16} color="var(--color-text-2)" />
            Paramètres
          </button>

          {/* Utilisation (CX Manager : l'admin et l'agency manager n'ont pas de quotas d'organisation)
              Repliée par défaut : seul le titre est visible à l'ouverture du menu, le contenu
              (barres de quota + catalogue de fonctionnalités) ne s'affiche qu'au clic. */}
          {isCX && (
            <>
              <Separator />
              <button
                type="button"
                onClick={() => setUtilisationOuverte((o) => !o)}
                aria-expanded={utilisationOuverte}
                style={{
                  display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%',
                  padding: '8px 16px', background: 'transparent', border: 'none', cursor: 'pointer', fontFamily: 'inherit',
                }}
              >
                <span style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <span style={{ fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)' }}>Utilisation</span>
                  {utilisation?.plan && (
                    <span style={{ background: 'var(--color-bon-fond)', color: 'var(--color-bon-texte)', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-xs)', padding: '3px 10px', borderRadius: '9999px' }}>
                      Forfait {utilisation.plan.nom}
                    </span>
                  )}
                </span>
                <ChevronDownIcon
                  size={14}
                  color="var(--color-text-2)"
                  style={{ transform: utilisationOuverte ? 'rotate(180deg)' : 'none', transition: 'transform 0.15s' }}
                />
              </button>

              {utilisationOuverte && (
                <div style={{ padding: '0 16px 8px' }}>
                  {utilisation ? (
                    <>
                      {utilisation.forfait_paye_jusqu_au && (
                        <p style={{ margin: '0 0 10px', fontSize: 'var(--text-xs)', color: 'var(--color-text-2)' }}>
                          Forfait payé jusqu’au <strong style={{ color: 'var(--color-encre)' }}>{dateLisible(utilisation.forfait_paye_jusqu_au)}</strong>
                        </p>
                      )}
                      <QuotaBar label="Agences" quota={utilisation.agences} />
                      <QuotaBar label="Avis reçus ce mois-ci" quota={utilisation.feedbacks_ce_mois} />
                      <QuotaBar label={ROLE_LABELS_PLURIEL.cx_manager} quota={utilisation.cx_managers} />

                      <div style={{ marginTop: '12px', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-xs)', color: 'var(--color-text-2)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                        Fonctionnalités
                      </div>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', marginTop: '8px' }}>
                        {utilisation.fonctionnalites.map((f) => (
                          <div key={f.code} style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: 'var(--text-xs)' }}>
                            {f.statut === 'disponible' && <CheckIcon size={14} color="var(--color-bon-texte)" />}
                            {f.statut === 'verrouille' && <LockIcon size={14} color="var(--color-text-2)" />}
                            {f.statut === 'a_venir' && <ClockIcon size={14} color="var(--color-text-2)" />}
                            <span style={{ color: f.statut === 'disponible' ? 'var(--color-encre)' : 'var(--color-text-2)', fontWeight: 'var(--weight-semibold)' }}>{f.libelle}</span>
                            {f.statut === 'disponible' && (
                              <span style={{ marginLeft: 'auto', color: 'var(--color-bon-texte)', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)' }}>Disponible</span>
                            )}
                            {f.statut === 'verrouille' && (offres.length > 0 ? (
                              <button
                                type="button"
                                onClick={() => setOffresOuvertes(true)}
                                style={{
                                  marginLeft: 'auto', color: 'var(--color-surveiller-texte)', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)',
                                  background: 'transparent', border: 'none', padding: 0, cursor: 'pointer', fontFamily: 'inherit',
                                }}
                              >
                                Verrouillé · Voir les offres
                              </button>
                            ) : (
                              <a
                                href={mailtoNiveau}
                                style={{ marginLeft: 'auto', color: 'var(--color-surveiller-texte)', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', textDecoration: 'none' }}
                              >
                                Verrouillé · Mettre à niveau
                              </a>
                            ))}
                            {/* À venir : aucun forfait ne la débloque, donc aucun lien d'upgrade. */}
                            {f.statut === 'a_venir' && (
                              <span
                                style={{
                                  marginLeft: 'auto', color: 'var(--color-neutre-texte)', background: 'var(--color-neutre-fond)',
                                  fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', padding: '2px 8px', borderRadius: '9999px',
                                }}
                              >
                                À venir
                              </span>
                            )}
                          </div>
                        ))}
                      </div>
                    </>
                  ) : (
                    <div style={{ color: 'var(--color-text-2)', fontSize: 'var(--text-xs)', padding: '4px 0 8px' }}>
                      {utilisationErreur ? 'Utilisation momentanément indisponible.' : 'Chargement…'}
                    </div>
                  )}
                </div>
              )}
            </>
          )}

          <Separator />

          <a role="menuitem" href={mailtoAide} style={itemStyle} onClick={() => setOpen(false)}>
            Obtenir de l'aide
          </a>

          {/* Mise à niveau : dépliable, propose CHAQUE offre disponible (Starter ET Pro
              depuis Gratuit) avec son prix et ses limites, plutôt qu'une seule offre imposée. */}
          {isCX && offres.length > 0 && (
            <>
              <button
                role="menuitem"
                type="button"
                onClick={() => setOffresOuvertes((o) => !o)}
                aria-expanded={offresOuvertes}
                style={{ ...itemStyle, color: 'var(--color-bon-texte)', fontWeight: 'var(--weight-semibold)', justifyContent: 'space-between' }}
              >
                <span>Mettre le forfait à niveau</span>
                <ChevronDownIcon
                  size={14}
                  color="var(--color-bon-texte)"
                  style={{ transform: offresOuvertes ? 'rotate(180deg)' : 'none', transition: 'transform 0.15s' }}
                />
              </button>

              {offresOuvertes && (
                <div style={{ padding: '2px 16px 10px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {!paiementEnLigne && !demande && (
                    <p style={{ margin: 0, fontSize: 'var(--text-xs)', color: 'var(--color-text-2)', lineHeight: 1.5 }}>
                      Choisissez un forfait : l’équipe IKAN AI vous envoie la facture (Orange Money, Moov Money ou virement).
                    </p>
                  )}
                  {demande && (
                    <p role={demande.ton === 'erreur' ? 'alert' : 'status'} style={{
                      margin: 0, padding: '8px 10px', borderRadius: '10px', fontSize: 'var(--text-xs)', lineHeight: 1.5,
                      background: demande.ton === 'succes' ? 'var(--color-bon-fond)' : 'var(--color-critique-fond)',
                      color: demande.ton === 'succes' ? 'var(--color-bon-texte)' : 'var(--color-critique-texte)',
                    }}>{demande.texte}</p>
                  )}
                  {offres.map((code) => {
                    const offre = CATALOGUE_OFFRES[code];
                    const enCours = checkoutEnCoursPour === code;
                    return (
                      <div
                        key={code}
                        style={{
                          border: '1px solid var(--color-trait)', borderRadius: '12px', padding: '10px 12px',
                          background: 'var(--color-bg)',
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', marginBottom: '4px' }}>
                          <span style={{ fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)' }}>{offre.nom}</span>
                          <span style={{ fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-xs)', color: 'var(--color-bon-texte)' }}>{offre.prix}</span>
                        </div>
                        <ul style={{ margin: '0 0 8px', paddingLeft: '16px', fontSize: 'var(--text-xs)', color: 'var(--color-text-2)' }}>
                          {offre.limites.map((l) => (
                            <li key={l}>{l}</li>
                          ))}
                        </ul>
                        <button
                          type="button"
                          disabled={checkoutEnCoursPour !== null}
                          onClick={() => lancerCheckout(code)}
                          style={{
                            width: '100%', padding: '7px 0', borderRadius: '8px', border: 'none',
                            background: 'var(--color-accent)', color: 'var(--color-text-inverse)', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-xs)',
                            fontFamily: 'inherit', cursor: checkoutEnCoursPour !== null ? 'default' : 'pointer',
                            opacity: checkoutEnCoursPour !== null && !enCours ? 0.5 : 1,
                          }}
                        >
                          {enCours ? (paiementEnLigne ? 'Redirection…' : 'Envoi…') : paiementEnLigne ? `Choisir ${offre.nom}` : `Demander ${offre.nom}`}
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          )}
          {isCX && entrepriseProposable && (paiementEnLigne ? (
            <a role="menuitem" href={mailtoNiveau} style={{ ...itemStyle, color: 'var(--color-bon-texte)', fontWeight: 'var(--weight-semibold)' }}>
              Passer à Entreprise (devis)
            </a>
          ) : (
            <>
              <button role="menuitem" type="button" disabled={checkoutEnCoursPour !== null} onClick={() => { void demanderForfait('entreprise'); }}
                style={{ ...itemStyle, color: 'var(--color-bon-texte)', fontWeight: 'var(--weight-semibold)' }}>
                {checkoutEnCoursPour === 'entreprise' ? 'Envoi…' : 'Demander le forfait Entreprise (devis)'}
              </button>
              {demande && (
                <p role={demande.ton === 'erreur' ? 'alert' : 'status'} style={{ margin: '0 16px 8px', fontSize: 'var(--text-xs)', lineHeight: 1.5,
                  color: demande.ton === 'succes' ? 'var(--color-bon-texte)' : 'var(--color-critique-texte)' }}>{demande.texte}</p>
              )}
            </>
          ))}

          <Separator />

          <button
            role="menuitem"
            style={{ ...itemStyle, color: 'var(--color-critique-texte)', fontWeight: 'var(--weight-semibold)' }}
            onClick={() => {
              setOpen(false);
              onLogout();
            }}
          >
            <LogOutIcon size={15} color="var(--color-critique-texte)" />
            Se déconnecter
          </button>
        </div>
      )}
    </div>
  );
}
