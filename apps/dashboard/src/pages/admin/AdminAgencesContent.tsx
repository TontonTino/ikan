import React, { useEffect, useState, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { agencesApi, utilisateursApi } from '../../services/api';
import { getFeedbackUrl } from '../../config';
import QrCodeSvg from '../../components/qr/QrCodeSvg';
import FicheQrImpression, { imprimerFicheQr } from '../../components/qr/FicheQrImpression';
import { useAuthStore } from '../../stores/authStore';
import type { Agence } from '../../types';
import SectionHeading from '../../components/ui/SectionHeading';
import EmptyState from '../../components/ui/EmptyState';
import {
  PlusIcon,
  PrinterIcon,
  QrCodeIcon,
  SearchIcon,
  TagIcon,
  UsersIcon,
  XCloseIcon,
} from '../../components/common/Icons';
import { AgencyLocationPicker, LocationData } from '../../components/agency/AgencyLocationPicker';
import CreateAgencyManagerModal, { AgencyManagerLite } from '../../components/admin/CreateAgencyManagerModal';
import { messageRefusServeur, userFacingError } from '../../utils/userFacingError';
import ConfirmActionModal from '../../components/admin/ConfirmActionModal';
import Alert from '../../components/ui/Alert';
import Button from '../../components/ui/Button';

interface AgenceForm {
  nom: string;
  adresse: string;
  ville: string;
  telephone: string;
  email: string;
  latitude: number | null;
  longitude: number | null;
  seuil_alerte: number;
}

const emptyForm: AgenceForm = {
  nom: '',
  adresse: '',
  ville: '',
  telephone: '',
  email: '',
  latitude: null,
  longitude: null,
  seuil_alerte: 80,
};

// Répertoire des agences (page Gestion des agences) : liste unique des agences AVEC leur chef d'agence,
// création/modification/suspension des chefs d'agence directement sur chaque carte.
// N'est monté que pour le CX Manager (le rôle Admin ne gère pas les agences directement).
export default function AdminAgencesContent() {
  const currentUser = useAuthStore((s) => s.user);

  const [agences, setAgences] = useState<Agence[]>([]);
  const [managers, setManagers] = useState<AgencyManagerLite[]>([]);
  const [managersIndisponibles, setManagersIndisponibles] = useState(false);
  const [loading, setLoading] = useState(true);
  const [erreurChargement, setErreurChargement] = useState('');
  const [rechargement, setRechargement] = useState(0);
  // Opération sensible en attente de confirmation : désactivation d'une agence ou suspension d'un compte.
  const [confirmation, setConfirmation] = useState<{ type: 'agence'; agence: Agence } | { type: 'manager'; manager: AgencyManagerLite } | null>(null);
  const [confirmationEnCours, setConfirmationEnCours] = useState(false);
  const [erreurConfirmation, setErreurConfirmation] = useState('');
  const [showModal, setShowModal] = useState(false);
  // Modale chef d'agence : création (éventuellement agence présélectionnée) ou édition d'un compte existant.
  const [managerModal, setManagerModal] = useState<{ manager?: AgencyManagerLite; defaultAgenceId?: string } | null>(null);
  const [filtreSansManager, setFiltreSansManager] = useState(false);
  const [editTarget, setEditTarget] = useState<Agence | null>(null);
  const [qrModalTarget, setQrModalTarget] = useState<Agence | null>(null);
  const [form, setForm] = useState<AgenceForm>(emptyForm);
  const [saving, setSaving] = useState(false);
  const [toast, setToast] = useState('');
  const [search, setSearch] = useState('');
  const [qrHost, setQrHost] = useState<string>(() => {
    const h = window.location.hostname;
    return (h === 'localhost' || h === '127.0.0.1') ? '192.168.1.117' : h;
  });
  const [qrMode, setQrMode] = useState<'render' | 'local'>('render');

  // Comptes Agency Manager du réseau, rapprochés des agences côté client (agence_id, active, email, nom).
  const chargerManagers = () =>
    utilisateursApi
      .list()
      .then((r) => {
        const liste = Array.isArray(r.data) ? r.data : [];
        setManagers(liste.filter((u: { role: string }) => u.role === 'agency_manager'));
        setManagersIndisponibles(false);
      })
      .catch((err) => {
        console.error('Erreur chargement chefs d\'agence:', err);
        setManagersIndisponibles(true);
      });

  useEffect(() => {
    setLoading(true);
    setErreurChargement('');
    Promise.all([
      agencesApi.list().then((r) => setAgences(r.data || [])),
      chargerManagers(),
    ])
      .catch((err) => {
        console.error('Erreur chargement agences:', err);
        setErreurChargement(userFacingError(err, 'Impossible de charger les agences. Veuillez réessayer.'));
      })
      .finally(() => setLoading(false));
  }, [rechargement]);

  // Fermeture de la modale Nouvelle/Modifier Agence à la touche Échap.
  useEffect(() => {
    if (!showModal) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowModal(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [showModal]);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(''), 3000);
  };

  const openCreate = () => {
    setEditTarget(null);
    setForm(emptyForm);
    setShowModal(true);
  };

  const openEdit = (a: Agence) => {
    setEditTarget(a);
    setForm({
      nom: a.nom,
      adresse: a.adresse || '',
      ville: a.ville || '',
      telephone: a.telephone || '',
      email: a.email || '',
      latitude: a.latitude ?? null,
      longitude: a.longitude ?? null,
      seuil_alerte: a.seuil_alerte || 80,
    });
    setShowModal(true);
  };

  const handleSave = async () => {
    if (!form.nom.trim()) {
      showToast("Veuillez saisir un nom pour l'agence");
      return;
    }
    if (!Number.isFinite(form.seuil_alerte) || form.seuil_alerte < 0 || form.seuil_alerte > 100) {
      showToast('Le seuil d’alerte doit être un nombre compris entre 0 et 100 %.');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        nom: form.nom.trim(),
        adresse: form.adresse ? form.adresse.trim() : null,
        ville: form.ville ? form.ville.trim() : null,
        telephone: form.telephone ? form.telephone.trim() : null,
        email: form.email ? form.email.trim() : null,
        latitude: form.latitude !== null ? form.latitude : null,
        longitude: form.longitude !== null ? form.longitude : null,
        seuil_alerte: form.seuil_alerte,
      };
      if (editTarget) {
        const r = await agencesApi.update(editTarget.id, payload);
        setAgences((prev) => prev.map((a) => (a.id === editTarget.id ? r.data : a)));
        showToast('Agence modifiée avec succès');
      } else {
        const r = await agencesApi.create(currentUser?.organisation_id || '', payload);
        setAgences((prev) => [...prev, r.data]);
        showToast('Agence créée. Son QR code est prêt.');
      }
      setShowModal(false);
    } catch (err: any) {
      showToast(messageRefusServeur(err) ?? userFacingError(err, 'Impossible d’enregistrer l’agence. Réessayez.'));
    } finally {
      setSaving(false);
    }
  };

  // Retourne true en cas de succès, sinon le message d'erreur à afficher.
  const changerActiveAgence = async (a: Agence, active: boolean): Promise<true | string> => {
    try {
      const r = await agencesApi.update(a.id, { active });
      setAgences((prev) => prev.map((ag) => (ag.id === a.id ? r.data : ag)));
      showToast(r.data.active ? 'Agence réactivée' : 'Agence désactivée');
      return true;
    } catch (err) {
      console.error('Erreur changement de statut de l’agence:', err);
      // 409 : refus expliqué par l'API (ex. forfait atteint à la réactivation) ; message affiché tel quel, comme pour les comptes.
      return messageRefusServeur(err) ?? userFacingError(err, active ? 'Impossible de réactiver cette agence. Veuillez réessayer.' : 'Impossible de désactiver cette agence. Veuillez réessayer.');
    }
  };

  // Désactiver est confirmé au préalable ; réactiver est direct.
  const handleToggleActive = async (a: Agence) => {
    if (a.active !== false) {
      setErreurConfirmation('');
      setConfirmation({ type: 'agence', agence: a });
      return;
    }
    const resultat = await changerActiveAgence(a, true);
    if (resultat !== true) showToast(resultat);
  };


  const copyQrUrl = (url: string) => {
    navigator.clipboard.writeText(url);
    showToast('Lien du QR code copié');
  };

  const changerActiveManager = async (m: AgencyManagerLite, active: boolean): Promise<true | string> => {
    try {
      await utilisateursApi.update(m.id, { active });
      setManagers((prev) => prev.map((x) => (x.id === m.id ? { ...x, active } : x)));
      showToast(active ? 'Compte réactivé' : 'Compte suspendu');
      return true;
    } catch (err) {
      console.error('Erreur changement de statut du compte:', err);
      return userFacingError(err, active ? 'Impossible de réactiver ce compte. Veuillez réessayer.' : 'Impossible de suspendre ce compte. Veuillez réessayer.');
    }
  };

  // Suspendre est confirmé au préalable ; réactiver est direct.
  const toggleManagerActive = async (m: AgencyManagerLite) => {
    if (m.active) {
      setErreurConfirmation('');
      setConfirmation({ type: 'manager', manager: m });
      return;
    }
    const resultat = await changerActiveManager(m, true);
    if (resultat !== true) showToast(resultat);
  };

  const confirmerOperation = async () => {
    if (!confirmation) return;
    setConfirmationEnCours(true);
    setErreurConfirmation('');
    const resultat = confirmation.type === 'agence'
      ? await changerActiveAgence(confirmation.agence, false)
      : await changerActiveManager(confirmation.manager, false);
    setConfirmationEnCours(false);
    if (resultat === true) setConfirmation(null);
    else setErreurConfirmation(resultat);
  };

  // Chefs d'agence groupés par agence ; comptes sans agence (invisibles sinon, aucune carte pour les porter).
  const managersParAgence = useMemo(() => {
    const map = new Map<string, AgencyManagerLite[]>();
    managers.forEach((m) => {
      if (!m.agence_id) return;
      map.set(m.agence_id, [...(map.get(m.agence_id) || []), m]);
    });
    return map;
  }, [managers]);
  const managersSansAgence = useMemo(() => managers.filter((m) => !m.agence_id), [managers]);
  const nbSansManager = useMemo(
    () => agences.filter((a) => !(managersParAgence.get(a.id)?.length)).length,
    [agences, managersParAgence]
  );

  // Filtrage Répertoire : recherche sur l'agence (nom, ville, adresse) ET sur ses chefs d'agence (nom, prénom, email).
  const filteredAgences = useMemo(() => {
    const q = search.trim().toLowerCase();
    return agences.filter((a) => {
      const mgrs = managersParAgence.get(a.id) || [];
      if (filtreSansManager && mgrs.length > 0) return false;
      if (!q) return true;
      return (
        a.nom.toLowerCase().includes(q) ||
        (a.ville || '').toLowerCase().includes(q) ||
        (a.adresse || '').toLowerCase().includes(q) ||
        mgrs.some((m) => `${m.prenom} ${m.nom}`.toLowerCase().includes(q) || m.email.toLowerCase().includes(q))
      );
    });
  }, [agences, managersParAgence, search, filtreSansManager]);

  if (loading) return <div style={{ padding: '32px', color: 'var(--color-text-2)', fontWeight: 'var(--weight-semibold)' }}>Chargement des agences…</div>;

  if (erreurChargement) {
    return (
      <Alert
        tone="critical"
        title={erreurChargement}
        action={<Button size="sm" variant="secondary" onClick={() => setRechargement((n) => n + 1)}>Réessayer</Button>}
      >
        Cela ne signifie pas qu’aucune agence n’existe.
      </Alert>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', width: '100%', maxWidth: '100%', minWidth: 0, boxSizing: 'border-box' }}>
      {toast && (
        <div style={{ position: 'fixed', top: '24px', right: '24px', zIndex: 1300, background: 'var(--color-encre)', color: 'white', padding: '12px 20px', borderRadius: '12px', fontWeight: 'var(--weight-semibold)' }}>
          {toast}
        </div>
      )}

      {/* Barre d'outils de l'onglet (titre + action, sans dupliquer le grand PageHeader de la page parente) */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '12px' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)' }}>
            Répertoire des agences ({agences.length})
          </h2>
          <p style={{ margin: '4px 0 0', fontSize: 'var(--text-sm)', color: 'var(--color-text-2)' }}>
            Agences, QR codes et responsables d’agence du réseau
          </p>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
          <button
            type="button"
            onClick={() => setManagerModal({})}
            className="btn-secondary"
            style={{
              padding: '10px 18px',
              fontSize: 'var(--text-sm)',
              fontWeight: 'var(--weight-semibold)',
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '8px',
            }}
          >
            <UsersIcon size={16} color="var(--color-encre)" />
            Ajouter un responsable d’agence
          </button>
          <button
            type="button"
            onClick={openCreate}
            className="btn-primary"
            style={{
              padding: '10px 18px',
              fontSize: 'var(--text-sm)',
              fontWeight: 'var(--weight-semibold)',
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '8px',
            }}
          >
            <PlusIcon size={16} />
            Nouvelle agence
          </button>
        </div>
      </div>

      {managerModal && (
        <CreateAgencyManagerModal
          manager={managerModal.manager}
          defaultAgenceId={managerModal.defaultAgenceId}
          agences={agences}
          onClose={() => setManagerModal(null)}
          onCreated={() => {
            chargerManagers();
            showToast(managerModal.manager ? "Responsable d’agence modifié" : "Responsable d’agence créé");
          }}
        />
      )}

      {/* ── Répertoire unique : agences + chefs d'agence ── */}
      <section aria-labelledby="repertoire-agences" style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div id="repertoire-agences"><SectionHeading>Agences et responsables d’agence</SectionHeading></div>

          {managersIndisponibles && (
            <div role="alert" style={{ background: 'var(--color-surveiller-fond)', border: '1px solid var(--color-surveiller-fond)', color: 'var(--color-surveiller-texte)', borderRadius: '12px', padding: '10px 14px', fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-semibold)' }}>
              Les responsables d’agence n’ont pas pu être chargés : leur section peut être incomplète.
            </div>
          )}

          {/* Chefs d'agence sans agence : sinon invisibles (aucune carte pour les porter) */}
          {managersSansAgence.length > 0 && (
            <div style={{ background: 'var(--color-surveiller-fond)', border: '1px solid var(--color-surveiller-fond)', borderRadius: '16px', padding: '14px 18px', display: 'flex', flexDirection: 'column', gap: '10px' }}>
              <strong className="t-sm t-surveiller">Responsables d’agence sans agence ({managersSansAgence.length})</strong>
              {managersSansAgence.map((m) => (
                <div key={m.id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap' }}>
                  <span className="t-sm t-encre t-semi">
                    {m.prenom} {m.nom} <span className="t-2 t-normal">— {m.email}</span>
                    {!m.active && <span style={{ marginLeft: '8px', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)' }}>(suspendu)</span>}
                  </span>
                  <button
                    type="button"
                    onClick={() => setManagerModal({ manager: m })}
                    className="btn-secondary"
                    style={{ padding: '6px 12px', cursor: 'pointer' }}
                  >
                    Assigner
                  </button>
                </div>
              ))}
            </div>
          )}

          {/* Recherche + filtre */}
          <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', rowGap: '8px', background: 'var(--color-surface)', borderRadius: '16px', padding: '12px 18px', border: '1px solid var(--color-trait)' }}>
            <SearchIcon size={16} color="var(--color-text-2)" />
            <input
              type="text"
              placeholder="Rechercher par agence, ville, adresse ou responsable d’agence (nom, e-mail)…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Rechercher dans le répertoire"
              style={{ border: 'none', marginLeft: '10px', flex: '1 1 200px', minWidth: 0, fontSize: 'var(--text-sm)' }}
            />
            <button
              type="button"
              onClick={() => setFiltreSansManager((v) => !v)}
              aria-pressed={filtreSansManager}
              style={{
                flexShrink: 0,
                marginLeft: '10px',
                background: filtreSansManager ? 'var(--color-encre)' : 'var(--color-neutre-fond)',
                color: filtreSansManager ? 'var(--color-text-inverse)' : 'var(--color-encre)',
                border: 'none',
                borderRadius: '9999px',
                padding: '6px 14px',
                fontSize: 'var(--text-xs)',
                fontWeight: 'var(--weight-semibold)',
                cursor: 'pointer',
                fontFamily: 'inherit',
              }}
            >
              Sans responsable d’agence ({nbSansManager})
            </button>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: '16px' }}>
            {filteredAgences.length === 0 && (
              <div style={{ gridColumn: '1 / -1' }}>
                {agences.length === 0 ? (
                  <EmptyState title="Aucune agence pour le moment" message="Créez votre première agence pour générer son QR code." />
                ) : (
                  <EmptyState title="Aucune agence trouvée" message="Aucune agence ne correspond à votre recherche ou au filtre choisi." />
                )}
              </div>
            )}
            {filteredAgences.map((a) => (
              <div
                key={a.id}
                style={{
                  background: 'var(--color-surface)',
                  borderRadius: '20px',
                  padding: '20px 22px',
                  border: '1px solid var(--color-trait)',
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'space-between',
                  gap: '14px',
                }}
              >
                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                    <div>
                      <h4 style={{ margin: 0, fontSize: 'var(--text-base)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)' }}>{a.nom}</h4>
                      <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-2)', marginTop: '2px' }}>
                        📍 {a.ville || 'Ville non renseignée'}
                      </div>
                    </div>
                    <span
                      style={{
                        fontSize: 'var(--text-xs)',
                        fontWeight: 'var(--weight-semibold)',
                        padding: '3px 8px',
                        borderRadius: '9999px',
                        background: a.active !== false ? 'var(--color-bon-fond)' : 'var(--color-neutre-fond)',
                        color: a.active !== false ? 'var(--color-bon-texte)' : 'var(--color-text-2)',
                      }}
                    >
                      {a.active !== false ? 'Active' : 'Inactive'}
                    </span>
                  </div>

                  <p style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-2)', margin: '10px 0 0' }}>
                    {a.adresse || 'Aucune adresse spécifiée'}
                  </p>
                </div>

                {/* Chef d'agence */}
                <div style={{ paddingTop: '12px', borderTop: '1px solid var(--color-trait)' }}>
                  <div style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', letterSpacing: '0.06em', textTransform: 'uppercase', color: 'var(--color-text-muted)', marginBottom: '8px' }}>
                    Responsable d’agence
                  </div>
                  {(managersParAgence.get(a.id) || []).length === 0 ? (
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px' }}>
                      <span className="t-sm t-2 t-semi">Aucun responsable d’agence</span>
                      <button
                        type="button"
                        onClick={() => setManagerModal({ defaultAgenceId: a.id })}
                        className="btn-secondary"
                        style={{ padding: '6px 12px', cursor: 'pointer' }}
                      >
                        Assigner
                      </button>
                    </div>
                  ) : (
                    (managersParAgence.get(a.id) || []).map((m) => (
                      <div key={m.id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap', marginBottom: '6px' }}>
                        <div style={{ minWidth: 0 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                            <span className="t-sm t-semi t-encre">{m.prenom} {m.nom}</span>
                            <span
                              style={{
                                fontSize: 'var(--text-xs)',
                                fontWeight: 'var(--weight-semibold)',
                                padding: '2px 8px',
                                borderRadius: '9999px',
                                background: m.active ? 'var(--color-bon-fond)' : 'var(--color-critique-fond)',
                                color: m.active ? 'var(--color-bon-texte)' : 'var(--color-critique-texte)',
                              }}
                            >
                              {m.active ? 'Actif' : 'Suspendu'}
                            </span>
                          </div>
                          <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-text-2)', overflow: 'hidden', textOverflow: 'ellipsis' }}>{m.email}</div>
                        </div>
                        <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            onClick={() => setManagerModal({ manager: m })}
                            className="btn-secondary"
                            style={{ padding: '5px 10px', cursor: 'pointer', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)' }}
                          >
                            Modifier le responsable
                          </button>
                          <button
                            type="button"
                            onClick={() => toggleManagerActive(m)}
                            className="btn-secondary"
                            style={{ padding: '5px 10px', cursor: 'pointer', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)' }}
                          >
                            {m.active ? 'Suspendre' : 'Réactiver'}
                          </button>
                        </div>
                      </div>
                    ))
                  )}
                </div>

                {/* Lot 6 : chaque bouton nomme son objet ; « Désactiver » est tenu à l'écart des actions courantes (trait + espace)
                    et passe par une confirmation qui nomme l'agence. */}
                <div className="fiche-agence__actions">
                  <button
                    type="button"
                    onClick={() => openEdit(a)}
                    className="btn-secondary"
                    style={{ padding: '6px 10px', cursor: 'pointer', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)' }}
                  >
                    Modifier l’agence
                  </button>
                  <Link
                    to={`/agences/${a.id}/apercu?tab=categories`}
                    state={{ retour: 'Répertoire' }}
                    style={{ background: 'var(--color-surface)', color: 'var(--color-encre)', border: '1px solid var(--color-border)', textDecoration: 'none', borderRadius: '8px', padding: '6px 10px', cursor: 'pointer', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                  >
                    <TagIcon size={14} />
                    Catégories
                  </Link>
                  <button
                    type="button"
                    onClick={() => setQrModalTarget(a)}
                    style={{ background: 'var(--color-bon-fond)', color: 'var(--color-bon-texte)', border: 'none', borderRadius: '8px', padding: '6px 10px', cursor: 'pointer', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', display: 'inline-flex', alignItems: 'center', gap: '4px' }}
                  >
                    <QrCodeIcon size={14} />
                    QR Code
                  </button>
                </div>
                <div className="fiche-agence__zone-sensible">
                  <button
                    type="button"
                    onClick={() => handleToggleActive(a)}
                    className={a.active !== false ? 'fiche-agence__desactiver' : 'btn-secondary'}
                    style={a.active !== false ? undefined : { padding: '6px 10px', cursor: 'pointer', fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)' }}
                  >
                    {a.active !== false ? 'Désactiver l’agence' : 'Réactiver l’agence'}
                  </button>
                </div>
              </div>
            ))}
          </div>
      </section>

      {/* Modal Création / Édition avec Geolocation Leaflet */}
      {showModal && (
        <div
          style={{ position: 'fixed', inset: 0, background: 'var(--overlay-scrim)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '20px' }}
          onClick={() => setShowModal(false)}
        >
          <div
            style={{ background: 'var(--color-surface)', borderRadius: '24px', padding: '28px', maxWidth: '520px', width: '100%', maxHeight: '90vh', overflowY: 'auto' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '16px' }}>
              <h3 style={{ margin: 0, fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)' }}>
                {editTarget ? "Modifier l'agence" : 'Créer une nouvelle agence'}
              </h3>
              <button
                type="button"
                onClick={() => setShowModal(false)}
                aria-label="Fermer"
                style={{ background: 'none', border: 'none', cursor: 'pointer', padding: '2px', flexShrink: 0 }}
              >
                <XCloseIcon size={18} color="var(--color-text-2)" />
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div>
                <label style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)', display: 'block', marginBottom: '4px' }}>Nom de l'agence *</label>
                <input
                  type="text"
                  value={form.nom}
                  onChange={(e) => setForm({ ...form, nom: e.target.value })}
                  placeholder="Ex: Agence Tunis Bourguiba"
                  style={{ width: '100%', padding: '10px 14px', borderRadius: '12px', border: '1px solid var(--color-trait)', boxSizing: 'border-box' }}
                />
              </div>

              <div>
                <label style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)', display: 'block', marginBottom: '4px' }}>Ville</label>
                <input
                  type="text"
                  value={form.ville}
                  onChange={(e) => setForm({ ...form, ville: e.target.value })}
                  placeholder="Ex: Tunis"
                  style={{ width: '100%', padding: '10px 14px', borderRadius: '12px', border: '1px solid var(--color-trait)', boxSizing: 'border-box' }}
                />
              </div>

              <div>
                <label style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)', display: 'block', marginBottom: '4px' }}>Adresse complète</label>
                <input
                  type="text"
                  value={form.adresse}
                  onChange={(e) => setForm({ ...form, adresse: e.target.value })}
                  placeholder="Ex: Avenue Habib Bourguiba"
                  style={{ width: '100%', padding: '10px 14px', borderRadius: '12px', border: '1px solid var(--color-trait)', boxSizing: 'border-box' }}
                />
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '14px' }}>
                <div>
                  <label style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)', display: 'block', marginBottom: '4px' }}>Téléphone</label>
                  <input
                    type="tel"
                    value={form.telephone}
                    onChange={(e) => setForm({ ...form, telephone: e.target.value })}
                    placeholder="Ex: +226 70 00 00 00"
                    style={{ width: '100%', padding: '10px 14px', borderRadius: '12px', border: '1px solid var(--color-trait)', boxSizing: 'border-box' }}
                  />
                </div>
                <div>
                  <label style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)', display: 'block', marginBottom: '4px' }}>E-mail</label>
                  <input
                    type="email"
                    value={form.email}
                    onChange={(e) => setForm({ ...form, email: e.target.value })}
                    placeholder="Ex: agence@orange.bf"
                    style={{ width: '100%', padding: '10px 14px', borderRadius: '12px', border: '1px solid var(--color-trait)', boxSizing: 'border-box' }}
                  />
                </div>
              </div>

              <div>
                <label style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)', display: 'block', marginBottom: '4px' }}>Seuil d’alerte de satisfaction (%)</label>
                <input
                  type="number"
                  value={Number.isFinite(form.seuil_alerte) ? form.seuil_alerte : ''}
                  onChange={(e) => setForm({ ...form, seuil_alerte: e.target.value === '' ? NaN : Number(e.target.value) })}
                  min={0}
                  max={100}
                  style={{ width: '100%', padding: '10px 14px', borderRadius: '12px', border: '1px solid var(--color-trait)', boxSizing: 'border-box' }}
                />
              </div>

              <div>
                <label style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-2)', display: 'block', marginBottom: '6px' }}>Géolocalisation</label>
                <AgencyLocationPicker
                  agencyName={form.nom}
                  value={{
                    latitude: form.latitude,
                    longitude: form.longitude,
                    adresse: form.adresse,
                    ville: form.ville,
                  }}
                  onChange={(loc: LocationData) => setForm({ ...form, latitude: loc.latitude, longitude: loc.longitude, adresse: loc.adresse || form.adresse, ville: loc.ville || form.ville })}
                />
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '20px' }}>
              <button
                type="button"
                onClick={() => setShowModal(false)}
                className="btn-secondary"
                style={{ padding: '10px 18px', fontWeight: 'var(--weight-semibold)', cursor: 'pointer' }}
              >
                Annuler
              </button>
              <button
                type="button"
                onClick={handleSave}
                disabled={saving}
                className="btn-primary"
                style={{ padding: '10px 20px', fontWeight: 'var(--weight-semibold)', cursor: 'pointer' }}
              >
                {saving ? 'Enregistrement...' : 'Enregistrer'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal QR Code Detail */}
      {qrModalTarget && (() => {
        const effectiveHost = qrHost || window.location.hostname;
        const modalQrUrl = qrMode === 'render'
          ? getFeedbackUrl(qrModalTarget.qr_code_token || qrModalTarget.id)
          : `http://${effectiveHost}:4321/feedback/${qrModalTarget.qr_code_token || qrModalTarget.id}`;

        return (
          <div style={{ position: 'fixed', inset: 0, background: 'var(--overlay-scrim)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '20px' }}>
            <div style={{ background: 'var(--color-surface)', borderRadius: '24px', padding: '28px', maxWidth: '360px', width: '100%', textAlign: 'center' }}>
              <h3 style={{ margin: '0 0 4px', fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)' }}>{qrModalTarget.nom}</h3>
              <p style={{ margin: '0 0 16px', fontSize: 'var(--text-xs)', color: 'var(--color-text-2)' }}>QR code de collecte des avis</p>

              <QrCodeSvg url={modalQrUrl} taille={180} titre={`QR code de ${qrModalTarget.nom}`} style={{ display: 'block', margin: '0 auto 16px' }} />
              <FicheQrImpression nom={qrModalTarget.nom} url={modalQrUrl} />

              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                <button
                  type="button"
                  onClick={() => copyQrUrl(modalQrUrl)}
                  className="btn-primary"
                  style={{ padding: '10px', fontWeight: 'var(--weight-semibold)', cursor: 'pointer' }}
                >
                  Copier le lien
                </button>
                <button
                  type="button"
                  onClick={imprimerFicheQr}
                  className="btn-secondary"
                  style={{ padding: '10px', fontWeight: 'var(--weight-semibold)', cursor: 'pointer', display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: '8px' }}
                >
                  <PrinterIcon size={16} /> Imprimer
                </button>
                <button
                  type="button"
                  onClick={() => setQrModalTarget(null)}
                  className="btn-secondary"
                  style={{ padding: '10px', fontWeight: 'var(--weight-semibold)', cursor: 'pointer' }}
                >
                  Fermer
                </button>
              </div>
            </div>
          </div>
        );
      })()}
      {confirmation?.type === 'agence' && (
        <ConfirmActionModal
          title="Désactiver cette agence ?"
          subject={confirmation.agence.nom}
          confirmLabel="Désactiver l’agence"
          busy={confirmationEnCours}
          error={erreurConfirmation}
          onConfirm={confirmerOperation}
          onCancel={() => setConfirmation(null)}
        >
          <p style={{ margin: 0 }}>
            L’agence ne sera plus prise en compte dans les alertes ni dans les statistiques du réseau. Les avis déjà reçus
            sont conservés et vous pourrez la réactiver à tout moment. Cette désactivation ne garantit pas qu’un QR code
            déjà imprimé cesse d’accepter des avis.
          </p>
        </ConfirmActionModal>
      )}

      {confirmation?.type === 'manager' && (
        <ConfirmActionModal
          title="Suspendre ce compte ?"
          subject={`${confirmation.manager.prenom} ${confirmation.manager.nom} · ${confirmation.manager.email}`}
          confirmLabel="Suspendre le compte"
          busy={confirmationEnCours}
          error={erreurConfirmation}
          onConfirm={confirmerOperation}
          onCancel={() => setConfirmation(null)}
        >
          <p style={{ margin: 0 }}>
            Cette personne n’aura plus accès à IKAN AI tant que son compte est suspendu. Ses données sont conservées
            et vous pourrez réactiver le compte à tout moment.
          </p>
        </ConfirmActionModal>
      )}

    </div>
  );
}
