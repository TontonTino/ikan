import React, { useEffect, useState } from 'react';
import { authApi } from '../services/api';
import { useAuthStore } from '../stores/authStore';
import PageHeader from '../components/ui/PageHeader';
import { CheckCircleIcon, AlertTriangleIcon, KeyIcon, UsersIcon, BellIcon, MailIcon } from '../components/common/Icons';
import './ParametresPage.css';
import { userFacingError } from '../utils/userFacingError';

function cardStyle(): React.CSSProperties {
  return {
    background: 'var(--color-surface)',
    borderRadius: '20px',
    border: '1px solid var(--color-trait)',
    padding: '20px 22px',
  };
}

function Bandeau({ type, texte }: { type: 'succes' | 'erreur'; texte: string }) {
  const succes = type === 'succes';
  return (
    <div
      style={{
        display: 'flex', alignItems: 'center', gap: '8px', padding: '10px 14px', borderRadius: '10px',
        background: succes ? 'var(--color-bon-fond)' : 'var(--color-critique-fond)',
        border: `1px solid ${succes ? 'var(--color-trait)' : 'var(--color-critique-fond)'}`,
        color: succes ? 'var(--color-bon-texte)' : 'var(--color-critique-texte)',
        fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-semibold)', marginTop: '14px',
      }}
    >
      {succes ? <CheckCircleIcon size={16} color="var(--color-bon-texte)" /> : <AlertTriangleIcon size={16} color="var(--color-critique-texte)" />}
      {texte}
    </div>
  );
}

/** Carte « Synthèse hebdomadaire » (IA-07) : interrupteur enregistré dès le changement. Composant pur, testé seul. */
export function SyntheseHebdoCarte({ reseau, active, enCours, message, onBasculer }: {
  reseau: boolean;
  active: boolean;
  enCours: boolean;
  message: { type: 'succes' | 'erreur'; texte: string } | null;
  onBasculer: (active: boolean) => void;
}) {
  return (
    <div style={cardStyle()}>
      <h3 style={{ margin: '0 0 4px', fontSize: 'var(--text-base)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)', display: 'flex', alignItems: 'center', gap: '8px' }}>
        <MailIcon size={18} color="var(--color-bon-texte)" />
        Synthèse hebdomadaire
      </h3>
      <div className="param-bascule">
        <p id="synthese-aide" className="param-bascule__texte">
          Chaque lundi à 7 h, un e-mail résume la semaine écoulée {reseau ? 'de tout le réseau' : 'de votre agence'} : nombre d’avis,
          satisfaction, thèmes les plus cités et points d’attention. Aucun commentaire de client n’y figure.
        </p>
        <label className="param-bascule__interrupteur">
          <input
            type="checkbox"
            role="switch"
            checked={active}
            disabled={enCours}
            onChange={(e) => onBasculer(e.target.checked)}
            aria-describedby="synthese-aide"
          />
          <span className="param-bascule__piste" aria-hidden="true"><span className="param-bascule__pastille" /></span>
          <span className="param-bascule__libelle">{active ? 'Activée' : 'Désactivée'}</span>
        </label>
      </div>
      {message && <Bandeau type={message.type} texte={message.texte} />}
    </div>
  );
}

export default function ParametresPage() {
  const user = useAuthStore((s) => s.user);
  const setUser = useAuthStore((s) => s.setUser);

  // ── Section 1 : informations du compte ──
  const [nom, setNom] = useState(user?.nom || '');
  const [prenom, setPrenom] = useState(user?.prenom || '');
  const [email, setEmail] = useState(user?.email || '');
  const [enregistrementEnCours, setEnregistrementEnCours] = useState(false);
  const [messageInfos, setMessageInfos] = useState<{ type: 'succes' | 'erreur'; texte: string } | null>(null);

  const enregistrerInfos = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessageInfos(null);
    setEnregistrementEnCours(true);
    try {
      const res = await authApi.updateMe({ nom: nom.trim(), prenom: prenom.trim(), email: email.trim() });
      setUser(res.data);
      setMessageInfos({ type: 'succes', texte: 'Informations mises à jour.' });
    } catch (err: any) {
      setMessageInfos({ type: 'erreur', texte: userFacingError(err, 'Impossible d’enregistrer les modifications. Réessayez.', undefined, { 400: 'Cette adresse e-mail est déjà utilisée par un autre compte.' }) });
    } finally {
      setEnregistrementEnCours(false);
    }
  };

  // ── Section 2 (CX Manager uniquement) : délai avant alerte « avis négatif non traité » ──
  const DELAI_MIN = 1;
  const DELAI_MAX = 168;
  const [delai, setDelai] = useState<number | ''>(user?.delai_alerte_negatif_heures ?? 24);
  // Le profil peut arriver après le premier rendu (rechargement de page) : on resynchronise la saisie.
  useEffect(() => {
    if (user?.delai_alerte_negatif_heures != null) setDelai(user.delai_alerte_negatif_heures);
  }, [user?.delai_alerte_negatif_heures]);
  const [delaiEnCours, setDelaiEnCours] = useState(false);
  const [messageDelai, setMessageDelai] = useState<{ type: 'succes' | 'erreur'; texte: string } | null>(null);

  const enregistrerDelai = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessageDelai(null);
    if (delai === '' || !Number.isInteger(delai) || delai < DELAI_MIN || delai > DELAI_MAX) {
      setMessageDelai({ type: 'erreur', texte: `Saisissez un nombre entier d'heures entre ${DELAI_MIN} et ${DELAI_MAX}.` });
      return;
    }
    setDelaiEnCours(true);
    try {
      const res = await authApi.updateMe({ delai_alerte_negatif_heures: delai });
      setUser(res.data);
      setMessageDelai({ type: 'succes', texte: 'Délai mis à jour.' });
    } catch (err: any) {
      setMessageDelai({
        type: 'erreur',
        texte: userFacingError(err, 'Impossible de mettre à jour le délai. Réessayez.', `Saisissez un nombre entier d'heures entre ${DELAI_MIN} et ${DELAI_MAX}.`),
      });
    } finally {
      setDelaiEnCours(false);
    }
  };

  // ── Synthèse hebdomadaire (IA-07, chef d'agence et CX Manager) : enregistrée dès le changement ──
  const recoitSynthese = user?.role === 'agency_manager' || user?.role === 'cx_manager';
  const [syntheseEnCours, setSyntheseEnCours] = useState(false);
  const [messageSynthese, setMessageSynthese] = useState<{ type: 'succes' | 'erreur'; texte: string } | null>(null);
  const basculerSynthese = async (active: boolean) => {
    setMessageSynthese(null);
    setSyntheseEnCours(true);
    try {
      const res = await authApi.updateMe({ synthese_hebdo_active: active });
      setUser(res.data);
      setMessageSynthese({ type: 'succes', texte: active ? 'Vous recevrez la synthèse chaque lundi.' : 'Vous ne recevrez plus la synthèse.' });
    } catch (err: any) {
      setMessageSynthese({ type: 'erreur', texte: userFacingError(err, 'Impossible d’enregistrer votre choix. Réessayez.') });
    } finally {
      setSyntheseEnCours(false);
    }
  };

  // ── Section 3 : mot de passe ──
  const [ancienMdp, setAncienMdp] = useState('');
  const [nouveauMdp, setNouveauMdp] = useState('');
  const [confirmationMdp, setConfirmationMdp] = useState('');
  const [changementEnCours, setChangementEnCours] = useState(false);
  const [messageMdp, setMessageMdp] = useState<{ type: 'succes' | 'erreur'; texte: string } | null>(null);

  const changerMotDePasse = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessageMdp(null);

    if (nouveauMdp.length < 8) {
      setMessageMdp({ type: 'erreur', texte: 'Le nouveau mot de passe doit contenir au moins 8 caractères.' });
      return;
    }
    if (nouveauMdp !== confirmationMdp) {
      setMessageMdp({ type: 'erreur', texte: 'La confirmation ne correspond pas au nouveau mot de passe.' });
      return;
    }

    setChangementEnCours(true);
    try {
      await authApi.changerMotDePasse(ancienMdp, nouveauMdp);
      setMessageMdp({ type: 'succes', texte: 'Mot de passe mis à jour.' });
      setAncienMdp('');
      setNouveauMdp('');
      setConfirmationMdp('');
    } catch (err: any) {
      setMessageMdp({ type: 'erreur', texte: userFacingError(err, 'Impossible de changer le mot de passe. Réessayez.', undefined, { 400: 'Ancien mot de passe incorrect.' }) });
    } finally {
      setChangementEnCours(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px', width: '100%', maxWidth: '100%', boxSizing: 'border-box' }}>
      <PageHeader title="Paramètres" subtitle="Gérez les informations de votre compte personnel." />

      {/* ── Informations du compte + Mot de passe, côte à côte pour tenir sur une page ── */}
      <div className="parametres-grid" style={{ display: 'grid', gridTemplateColumns: 'minmax(340px, 1fr) minmax(340px, 1fr)', gap: '18px', alignItems: 'start' }}>
      <div style={cardStyle()}>
        <h3 style={{ margin: '0 0 4px', fontSize: 'var(--text-base)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)', display: 'flex', alignItems: 'center', gap: '8px' }}>
          <UsersIcon size={18} color="var(--color-bon-texte)" />
          Informations du compte
        </h3>
        <p style={{ margin: '0 0 18px', fontSize: 'var(--text-sm)', color: 'var(--color-text-2)' }}>
          Votre nom et votre e-mail de connexion.
        </p>

        <form onSubmit={enregistrerInfos}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '14px', marginBottom: '14px' }}>
            <div>
              <label htmlFor="parametres-prenom" style={{ display: 'block', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)', marginBottom: '6px' }}>Prénom</label>
              <input id="parametres-prenom" value={prenom} onChange={(e) => setPrenom(e.target.value)} required className="saas-input" style={{ width: '100%' }} />
            </div>
            <div>
              <label htmlFor="parametres-nom" style={{ display: 'block', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)', marginBottom: '6px' }}>Nom</label>
              <input id="parametres-nom" value={nom} onChange={(e) => setNom(e.target.value)} required className="saas-input" style={{ width: '100%' }} />
            </div>
          </div>
          <div style={{ marginBottom: '4px' }}>
            <label htmlFor="parametres-email" style={{ display: 'block', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)', marginBottom: '6px' }}>E-mail</label>
            <input id="parametres-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required className="saas-input" style={{ width: '100%' }} />
          </div>

          {messageInfos && <Bandeau type={messageInfos.type} texte={messageInfos.texte} />}

          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '18px' }}>
            <button type="submit" disabled={enregistrementEnCours} className="btn-primary">
              {enregistrementEnCours ? 'Enregistrement…' : 'Enregistrer'}
            </button>
          </div>
        </form>
      </div>

      {/* ── Délai d'alerte "suggestion" (CX Manager uniquement) ── */}
      {user?.role === 'cx_manager' && (
        <div style={cardStyle()}>
          <h3 style={{ margin: '0 0 4px', fontSize: 'var(--text-base)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <BellIcon size={18} color="var(--color-bon-texte)" />
            Alertes
          </h3>
          <p style={{ margin: '0 0 18px', fontSize: 'var(--text-sm)', color: 'var(--color-text-2)' }}>
            Délai avant qu'un avis négatif non traité (note 2/5 ou moins, ou ton négatif) devienne une alerte pour vous.
          </p>

          <form onSubmit={enregistrerDelai}>
            <div style={{ marginBottom: '4px' }}>
              <label htmlFor="parametres-delai" style={{ display: 'block', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)', marginBottom: '6px' }}>Délai (en heures, de 1 à 168)</label>
              <input id="parametres-delai"
                type="number"
                min={DELAI_MIN}
                max={DELAI_MAX}
                step={1}
                value={delai}
                onChange={(e) => setDelai(e.target.value === '' ? '' : Number(e.target.value))}
                required
                className="saas-input"
                style={{ width: '100%' }}
              />
            </div>

            {messageDelai && <Bandeau type={messageDelai.type} texte={messageDelai.texte} />}

            <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '18px' }}>
              <button type="submit" disabled={delaiEnCours} className="btn-primary">
                {delaiEnCours ? 'Enregistrement…' : 'Enregistrer'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* ── Synthèse hebdomadaire (IA-07) ── */}
      {recoitSynthese && (
        <SyntheseHebdoCarte
          reseau={user?.role === 'cx_manager'}
          active={user?.synthese_hebdo_active !== false}
          enCours={syntheseEnCours}
          message={messageSynthese}
          onBasculer={(active) => { void basculerSynthese(active); }}
        />
      )}

      {/* ── Mot de passe ── */}
      <div style={cardStyle()}>
        <h3 style={{ margin: '0 0 4px', fontSize: 'var(--text-base)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-encre)', display: 'flex', alignItems: 'center', gap: '8px' }}>
          <KeyIcon size={18} color="var(--color-bon-texte)" />
          Mot de passe
        </h3>
        <p style={{ margin: '0 0 18px', fontSize: 'var(--text-sm)', color: 'var(--color-text-2)' }}>
          Votre mot de passe actuel est requis pour en définir un nouveau.
        </p>

        <form onSubmit={changerMotDePasse}>
          <div style={{ marginBottom: '14px' }}>
            <label htmlFor="parametres-ancien-mdp" style={{ display: 'block', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)', marginBottom: '6px' }}>Ancien mot de passe</label>
            <input id="parametres-ancien-mdp" type="password" value={ancienMdp} onChange={(e) => setAncienMdp(e.target.value)} required className="saas-input" style={{ width: '100%' }} />
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '14px' }}>
            <div>
              <label htmlFor="parametres-nouveau-mdp" style={{ display: 'block', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)', marginBottom: '6px' }}>Nouveau mot de passe</label>
              <input id="parametres-nouveau-mdp" type="password" value={nouveauMdp} onChange={(e) => setNouveauMdp(e.target.value)} required minLength={8} className="saas-input" style={{ width: '100%' }} />
            </div>
            <div>
              <label htmlFor="parametres-confirmation-mdp" style={{ display: 'block', fontWeight: 'var(--weight-semibold)', fontSize: 'var(--text-sm)', color: 'var(--color-encre)', marginBottom: '6px' }}>Confirmation</label>
              <input id="parametres-confirmation-mdp" type="password" value={confirmationMdp} onChange={(e) => setConfirmationMdp(e.target.value)} required minLength={8} className="saas-input" style={{ width: '100%' }} />
            </div>
          </div>

          {messageMdp && <Bandeau type={messageMdp.type} texte={messageMdp.texte} />}

          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '18px' }}>
            <button type="submit" disabled={changementEnCours} className="btn-primary">
              {changementEnCours ? 'Modification…' : 'Changer le mot de passe'}
            </button>
          </div>
        </form>
      </div>
      </div>

      {/* En dessous de 900px, les deux sections reprennent l'empilement vertical */}
      <style>{`
        @media (max-width: 900px) {
          .parametres-grid {
            grid-template-columns: 1fr !important;
          }
        }
      `}</style>
    </div>
  );
}
