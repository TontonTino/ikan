# IKAN AI Équipe — conception de l'intelligence

> Statut : **brouillon pour relecture** (phase 1, aucun code). Auteur : pôle Intelligence. Version du 8 décembre 2026.
>
> **Référence** : *Cahier des charges — IKAN AI Équipe* du 7 décembre 2026 (invitations F4 **et** lien d'unité F5 ;
> résultats visibles par le Responsable RH **et** par le Manager d'unité pour son unité). Si une décision plus récente
> le modifie, ce document sera mis à jour.
>
> **Limite de cette version** : la branche `feature/mode-collaborateurs` (socle : activation par organisation, seuil,
> dates réduites, conservation, garde d'accès) n'est pas encore remise à jour sur `main`. La partie A (garde de YAM)
> est donc **provisoire** : elle décrit où et comment la garde s'appliquera, à confirmer sur le code du socle.

---

## 0. En une page

Le mode Équipe ne vaut que si les employés sont **certains** de ne jamais être identifiés. Pour l'intelligence, cela se
traduit par une règle simple, appliquée partout :

> **Aucun traitement intelligent ne voit une réponse individuelle.** YAM, les synthèses et les thèmes ne travaillent
> que sur des **résultats déjà agrégés, au-dessus du seuil, et des textes déjà nettoyés**.

| Partie | Ce qu'elle garantit | MVP |
|---|---|---|
| A. Garde de YAM | YAM ne reçoit et ne dit rien sous le seuil, ne cite jamais un commentaire, refuse les questions qui visent une personne | ✅ |
| B. Nettoyage des commentaires | noms, téléphones, e-mails masqués **avant** tout affichage ; dans le doute, on masque | ✅ |
| C. Regroupement par thème | les commentaires et idées sont rangés dans 8 thèmes, par règles, sans modèle externe | ✅ |
| D. Synthèses de YAM | des tendances reformulées, portées par plusieurs réponses, chiffres calculés par le code | ✅ |
| E. Invitations | lien à usage unique, relance des seuls non-répondants, **sans lien possible** entre invitation et réponse | ✅ |
| F. Purge | suppression réelle des réponses brutes après 24 mois, simulation d'abord, tracée | ✅ |
| G. Risques de réidentification | inventaire et parade pour chacun | — |

Deux choix structurants, expliqués plus bas :
1. **Les textes des employés ne partent jamais chez un fournisseur de modèle.** Le nettoyage et les thèmes tournent sur
   notre serveur ; YAM ne reçoit que des chiffres agrégés et des noms de thèmes. Cela rejoint la décision de réduire la
   dépendance à Groq.
2. **YAM ne voit qu'un « tableau publié »** : un instantané agrégé, calculé et contrôlé une fois par campagne. Il ne fait
   aucune requête libre sur les réponses. Une suite de questions habiles ne peut donc rien révéler de plus que ce tableau.

---

## A. La garde d'anonymat de YAM *(provisoire, à confirmer sur le socle)*

### A.1 Le principe : trois barrières, du plus en amont au plus en aval

```
 réponses brutes ──▶ [1] AGRÉGATION CONTRÔLÉE ──▶ tableau publié ──▶ [2] FILTRE D'ENTRÉE ──▶ modèle ──▶ [3] CONTRÔLE DE SORTIE ──▶ RH
 (jamais lues        (seuil, filtres croisés,     (instantané par      (liste blanche de        (texte)    (chiffres, citations,
  par YAM)            masquage complémentaire)     campagne)            champs agrégés)                     refus)
```

Chaque barrière suffit seule à empêcher la fuite principale ; les trois ensemble couvrent les erreurs de l'une d'elles.

**[1] Agrégation contrôlée — dans les requêtes, côté serveur.**
YAM n'interroge jamais les tables `reponses`, `reponses_questions` ou `idees`. Il lit un **tableau publié** (table ou vue
`resultats_equipe_publies`), produit par la même fonction d'agrégation que l'écran et le PDF (F8, F12). Cette fonction
applique, une seule fois et au même endroit, les règles 3, 4 et 5 du cahier :
- seuil minimal (5 par défaut, réglable vers le haut seulement) sur **chaque** cellule, y compris les combinaisons de
  filtres ;
- **masquage complémentaire** : si masquer une seule unité permettrait de la retrouver par soustraction (total moins
  unités affichées), on masque aussi la plus petite unité visible suivante, jusqu'à ce que le reste masqué atteigne lui
  aussi le seuil. Les unités masquées sont regroupées dans une ligne « Autres unités » si leur somme atteint le seuil ;
- commentaires : seulement sous forme de **thèmes comptés** (partie C), jamais de textes.

**[2] Filtre d'entrée — ce que reçoit le modèle.**
Une **liste blanche** de champs (et non une liste noire comme `pour_llm` du mode Client) : nom de campagne, unités
visibles, effectifs arrondis, scores, eNPS, évolution, thèmes avec leur nombre de réponses. Tout autre champ est refusé
et le test échoue s'il apparaît. Le modèle ne reçoit **jamais** :
- une valeur d'une cellule sous le seuil ;
- un texte de commentaire ou d'idée, même nettoyé ;
- une date plus précise que la semaine.

**[3] Contrôle de sortie — sur la réponse finale.**
- les chiffres : chaque nombre doit venir du tableau publié (même garde que le mode Client, UUID exclus) ;
- les citations : aucune suite de **6 mots consécutifs** identique à un commentaire nettoyé de la campagne (contrôle par
  n-grammes, fait sur notre serveur). YAM ne reçoit pas les commentaires, mais ce contrôle protège contre une erreur
  future ou une injection ;
- en cas d'échec : la réponse n'est pas envoyée, YAM répond par un message neutre, et l'incident est journalisé **sans
  le texte**.

### A.2 Refus sous le seuil

Le refus est décidé par le **code**, avant le modèle : si la question porte sur une unité ou une combinaison masquée dans
le tableau publié, YAM répond un message fixe, sans appel au modèle :
« Cette unité compte moins de 5 réponses : ses résultats sont regroupés avec d'autres pour protéger l'anonymat. »
Le message ne donne pas le nombre exact de réponses.

### A.3 Refus des questions qui visent une personne

Une détection par **règles** (pas par le modèle), avant tout traitement. Elle refuse :
- les questions sur l'auteur : « qui a dit… », « qui s'est plaint… », « quel employé… », « c'est qui… », « qui a écrit » ;
- les questions qui nomment une personne : un prénom ou un nom propre détecté (même méthode que la partie B), ou un
  pronom renvoyant à une personne précise (« qu'a-t-elle répondu ») ;
- les demandes de lecture individuelle : « montre-moi les réponses de… », « la réponse de l'unité X sans Y ».

Réponse fixe : « Je ne peux pas dire qui a répondu quoi : les réponses sont anonymes par conception. Je peux vous donner
les tendances de l'unité ou de l'entreprise. » Les variantes burkinabè sont prévues (« c koi ke Awa a dit », « ki s'est
plaint »).

### A.4 Empêcher la déduction par questions successives

C'est la raison d'être du **tableau publié** : toutes les réponses de YAM viennent du même instantané contrôlé, sans
requête à la demande. Comme chaque cellule de cet instantané respecte déjà le seuil et le masquage complémentaire, poser
dix questions revient à lire dix morceaux d'un tableau sûr : aucune soustraction ne fait apparaître un groupe masqué.
Il n'existe pas de filtre « unité X sauf Y », ni d'ancienneté, d'âge ou de sexe (hors MVP, cahier p. 9).

### A.5 Accès

YAM Équipe n'est ouvert qu'aux rôles Responsable RH et Manager d'unité (pour son unité). Les rôles CX Manager, Agency
Manager et Admin reçoivent 403. Cette garde vient du socle et sera vérifiée par des tests de YAM sur le modèle de ceux du
mode Client.

---

## B. Le nettoyage des commentaires

### B.1 Quand et où

Le nettoyage s'applique **à l'enregistrement** : on stocke le texte nettoyé à côté du texte brut, et seul le texte
nettoyé sort de la base (écran, PDF, thèmes). Le texte brut ne sert qu'à refaire un nettoyage si la méthode s'améliore,
puis disparaît à la purge (partie F).

*Pourquoi pas seulement à l'affichage ?* Parce qu'un oubli d'un seul écran, d'un export ou d'une route suffirait à
exposer un nom. En nettoyant à l'entrée, toutes les sorties partent du même texte sûr.

### B.2 La méthode, du plus sûr au plus incertain

1. **E-mails** : expression régulière standard → `[EMAIL]`.
2. **Téléphones burkinabè** : 8 chiffres, groupés ou non (`70 12 34 56`, `70123456`, `70.12.34.56`), avec ou sans
   `+226` / `00226`, et les variantes à lettres (`7O` pour `70`) → `[TELEPHONE]`. Les montants (`50 000 F`, `15000f`) et
   les durées (`2h`, `3 jours`) restent lisibles.
3. **Noms connus de l'organisation** : comptes RH et managers, noms d'unités sont connus de la base. Leurs prénoms et noms
   sont masqués partout, sans tenir compte des accents ni des majuscules (`KABORÉ` = `Kabore`).
4. **Nom après une civilité ou une présentation** : « M. Sawadogo », « Mme Zongo », « je m'appelle Awa » → `[NOM]`.
5. **Noms de famille et prénoms courants au Burkina** : un lexique (Ouédraogo, Sawadogo, Kaboré, Compaoré, Traoré,
   Zongo, Ilboudo, Kiemdé…, Awa, Issouf, Salif, Aminata…). Un mot du lexique est masqué partout.
6. **Mot à majuscule inconnu en milieu de phrase** : masqué **sauf** s'il figure dans une liste blanche (mots français
   courants, noms d'entreprise, sigles métier : RH, DG, CNSS, Orange Money…). C'est la règle « dans le doute, on masque ».

Ce qui est volontairement **gardé** : les fonctions génériques (« le manager », « le chef », « la direction »). Elles sont
le sujet même des avis (« le chef ne nous écoute pas ») ; les masquer viderait les résultats.

### B.3 Le français tel qu'il est écrit au Burkina

Les commentaires sont souvent sans majuscules (« merci a awa du guichet »), avec abréviations et fautes. Conséquences :
- l'étape 6 ne voit rien sans majuscule : les étapes 3 et 5 (listes de noms) portent donc l'essentiel ;
- le lexique accepte les variantes d'orthographe (`ouedraogo`, `wedraogo`, `ouedrago`) ;
- les mots courants qui ressemblent à des prénoms (« Paul » dans « Saint-Paul », « Rose ») passent par la liste blanche.

### B.4 Limites honnêtes

- Un prénom rare, écrit sans majuscule et absent du lexique, passera. C'est la principale limite.
- **Les indices indirects** (« moi qui suis la seule femme de l'équipe », « depuis mon accident en mars ») ne sont pas
  détectables automatiquement. Parades : l'avertissement sur le formulaire (« n'écrivez ni votre nom ni un détail qui
  vous désigne »), le seuil, l'ordre mélangé (règle 9), et YAM qui ne voit jamais les textes.
- Le masquage abusif (un mot ordinaire masqué) est **accepté** : il gêne la lecture, il n'expose personne.

### B.5 Mesure (critère pour la phase 2)

Un jeu d'au moins 50 exemples **synthétiques** (exigé par le brief) : noms, numéros, e-mails, écritures SMS, et des
**faux positifs à ne pas masquer** (montants, durées, sigles, villes). Objectif : **zéro donnée personnelle non masquée**
sur le jeu ; le taux de masquage abusif est mesuré et publié, sans objectif bloquant.

---

## C. Le regroupement par thème

### C.1 Les thèmes de départ

management · charge de travail · rémunération · conditions matérielles · reconnaissance · communication interne ·
formation · ambiance — plus **autre** quand rien ne correspond.

### C.2 La méthode retenue pour le MVP : des règles, sur notre serveur

Chaque thème a une liste de mots et d'expressions, **y compris le français du Burkina** :

| Thème | Exemples de déclencheurs |
|---|---|
| management | chef, manager, responsable, le boss, n'écoute pas, favoritisme, on nous crie dessus |
| charge de travail | surcharge, heures sup, on est fatigués, trop de travail, pas de repos, effectif insuffisant |
| rémunération | salaire, prime, augmentation, retard de paie, ça ne paie pas, avance sur salaire |
| conditions matérielles | clim, chaleur, ordinateur en panne, pas de chaise, toilettes, transport, eau |
| reconnaissance | jamais félicités, merci, valorisé, on ne voit pas nos efforts |
| communication interne | pas informés, on apprend par rumeur, réunions, notes de service |
| formation | formation, apprendre, évoluer, promotion, carrière |
| ambiance | collègues, entente, conflits, solidarité, on est ensemble |

Un commentaire peut porter **plusieurs** thèmes. On réutilise les briques du mode Client (normalisation des accents et des
fautes, négations).

*Pourquoi pas un modèle ?* Parce qu'un modèle externe recevrait les textes des employés, même nettoyés, et parce qu'un
modèle entraîné demande des données étiquetées que nous n'avons pas encore. Les règles sont transparentes, testables et
gratuites. **V2** : un petit modèle hébergé sur notre serveur, si la mesure montre que les règles plafonnent.

### C.3 Mesure de la qualité

Même méthode que pour les avis clients :
- un jeu d'environ 150 commentaires synthétiques, étiquetés par **deux personnes** sans concertation ;
- accord mesuré par le kappa de Cohen (outil déjà présent : `comparer_etiquetages.py`) ;
- précision et rappel par thème, publiés dans un rapport. Un thème n'est affiché au RH qu'avec sa mesure connue ; un thème
  sous 70 % de précision est signalé « à vérifier ».

### C.4 Règle d'affichage

Un thème n'apparaît dans les résultats que s'il est porté par **au moins 5 réponses distinctes** (le seuil). En dessous,
il est compté dans « autres sujets ».

---

## D. Les synthèses de YAM pour le Responsable RH

### D.1 Ce que YAM sait faire

- « Quels sont les 3 sujets qui reviennent le plus ? » → classement des thèmes du tableau publié ;
- « Quelle unité a le plus baissé depuis la dernière campagne ? » → écart calculé par le code, unités visibles seulement ;
- « Comment évolue l'eNPS ? » → valeurs et écart, calculés par le code.

### D.2 Les règles

1. **Chaque chiffre vient du code** (tableau publié), contrôlé en sortie (A.1 [3]).
2. **Pas de citation** : YAM ne reçoit pas les commentaires. Il reformule à partir de thèmes et de comptes, par exemple
   « La charge de travail revient dans 18 réponses, surtout dans deux unités. »
3. **Une tendance n'est citée que si elle est portée par au moins 5 réponses distinctes** (aligné sur le seuil ; réglable
   vers le haut).
4. **Ton prudent** : YAM présente des tendances, pas des certitudes, et rappelle la participation (« 62 % de
   participation »).
5. **Repli** : si le modèle est indisponible, YAM affiche le tableau publié sous forme de liste, sans rédaction.

---

## E. Les invitations (F4)

### E.1 Le flux complet

```
 création ─▶ envoi ─▶ (relance des non-répondants) ─▶ réponse ─▶ clôture
    │          │                 │                       │           │
 jeton tiré  WhatsApp       invitations dont        invitation    contacts
 au hasard,  ou e-mail      « utilisée » = faux     marquée       chiffrés
 seule son                                          « utilisée » ;  SUPPRIMÉS
 empreinte                                          la réponse est
 est stockée                                        enregistrée SANS
                                                    le jeton
```

1. **Création** : pour chaque contact fourni par le RH, on tire un jeton aléatoire (32 octets). On stocke son **empreinte**
   (SHA-256), jamais le jeton lui-même. Le contact est **chiffré** (même chiffrement que les jetons de la veille).
2. **Envoi** : le message contient un lien de la forme `https://avis.ikanai.bf/e#<jeton>`. Le jeton est après le `#` :
   les navigateurs **n'envoient jamais** cette partie au serveur, elle n'apparaît donc dans **aucun journal** du serveur
   web. La page lit le jeton et l'envoie dans le corps de la requête.
3. **Réponse** : le serveur vérifie l'empreinte, marque l'invitation « utilisée » (**sans date**), et place la réponse
   dans une **file d'attente** (voir E.3).
4. **Relance** : le RH déclenche une relance ; elle part vers les invitations non utilisées. Le RH ne voit que des
   **nombres** (« 34 relancés »), jamais une liste de personnes.
5. **Clôture** : les contacts chiffrés sont **supprimés**. Il ne reste que des compteurs (envoyées, utilisées, échecs).

### E.2 Pourquoi la relance ne permet pas de relier une réponse à une personne

- Les tables `invitations` et `reponses` n'ont **aucune clé commune**, et la réponse ne contient pas le jeton (règles 1
  et 2).
- L'invitation sait seulement « a répondu / n'a pas répondu ». Savoir **qui** a répondu n'indique pas **ce que** chacun a
  répondu, puisque rien ne relie les deux.
- Le RH ne voit jamais qui n'a pas répondu, pour éviter toute pression individuelle.

### E.3 Les deux pièges techniques, et leur parade

Même sans clé commune, deux traces pourraient relier une réponse à son invitation :

1. **Le journal du serveur web** : si le jeton figurait dans l'adresse (`/e/<jeton>`), le serveur l'écrirait dans son
   journal, avec l'heure. *Parade* : le jeton est après `#`, et la réponse part en requête POST dont le corps n'est pas
   journalisé (MVP).
2. **L'ordre d'écriture en base** : écrire la réponse et marquer l'invitation au même instant laisse des traces
   techniques (ordre d'insertion, numéros de transaction internes de PostgreSQL) qui permettraient à quelqu'un ayant accès
   à la base de rapprocher les deux. *Parade* : la réponse est d'abord placée dans une **file d'attente**, puis les
   réponses en attente sont écrites **par lots, dans un ordre mélangé**, à intervalle régulier (par exemple chaque heure,
   et seulement quand au moins 5 réponses attendent, sinon au lot suivant). Les identifiants de réponses sont aléatoires
   (pas de compteur). Ainsi, une réponse n'est rattachable qu'à un **groupe** d'au moins 5 invitations utilisées dans la
   même période (MVP).

### E.4 Canaux et coûts

| Canal | Ce qu'il faut | Coût indicatif | MVP |
|---|---|---|---|
| E-mail | service d'envoi existant (`email_service.py`) | quasi nul | ✅ |
| WhatsApp | fournisseur existant de YAM, **modèle de message approuvé par Meta** | facturé par conversation par Meta (à vérifier pour le Burkina avant le pilote) | ✅ |
| SMS | fournisseur à choisir (question ouverte du cahier) | par message | V2 |

Modèle de message WhatsApp à soumettre à Meta (catégorie « utilitaire ») :

> Bonjour, {{1}} vous invite à donner votre avis, de façon **anonyme**, sur vos conditions de travail. Cela prend moins
> de 3 minutes. Personne ne pourra savoir ce que vous avez répondu. Votre lien personnel (valable une seule fois) :
> {{2}}

### E.5 Échecs d'envoi

Un échec (numéro invalide, e-mail rejeté) est compté et affiché au RH **en nombre** (« 3 envois en échec »). Le contact en
échec reste chiffré jusqu'à la clôture, pour permettre une correction, puis il est supprimé comme les autres. Les journaux
techniques ne contiennent ni le contact ni le jeton.

### E.6 Ce que savent les fournisseurs

Meta (WhatsApp) ou le service d'e-mail savent **qui a reçu une invitation**, jamais **ce qui a été répondu** : la réponse
passe par nos serveurs seuls. Ce point est écrit dans la promesse affichée (règle 12).

---

## F. La purge (règle 11)

### F.1 Quoi, quand

| Donnée | Quand | MVP |
|---|---|---|
| Contacts des invitations | à la **clôture** de la campagne | ✅ |
| Lignes d'invitations (compteurs conservés ailleurs) | 30 jours après la clôture | ✅ |
| Réponses brutes, réponses aux questions, textes bruts et nettoyés des commentaires | **24 mois** après la clôture | ✅ |
| Idées de la boîte à idées (textes) | 24 mois après leur semaine de dépôt | ✅ |
| **Conservés** : le tableau publié (agrégats au-dessus du seuil, thèmes comptés) | sans limite tant que le contrat dure | ✅ |

**Condition de sûreté** : une campagne n'est purgée que si son tableau publié existe. Sinon, l'évolution entre campagnes
serait perdue ; la purge s'arrête et le signale.

### F.2 Comment — sur le modèle de la purge existante des coordonnées clients

- deux modes : **simulation** (par défaut : compte ce qui serait supprimé, ne supprime rien) et **réelle** ;
- par lots, une transaction par lot, idempotente, sûre en parallèle ;
- chaque lot écrit une ligne au **journal d'audit** : acteur « système », nombre de lignes, campagne, **aucun contenu** ;
- tâche planifiée la nuit, comme la purge existante ;
- **test automatique** : une campagne de plus de 24 mois est purgée, une campagne récente ne l'est pas, le tableau publié
  reste intact, la simulation ne modifie rien.

### F.3 Ce que la purge ne couvre pas seule

- **Les sauvegardes** : une copie de la base garde les réponses tant qu'elle existe. La durée de conservation des
  sauvegardes doit être **inférieure** à la marge entre la purge et la promesse, ou les sauvegardes doivent être purgées
  elles aussi (V2 à cadrer avec l'infrastructure).
- **Le disque** : PostgreSQL efface réellement les lignes supprimées lors de son nettoyage automatique (VACUUM) ; on le
  vérifie après la première purge réelle (MVP : vérification manuelle documentée).

---

## G. Risques de réidentification

| # | Risque | Exemple | Parade | MVP |
|---|---|---|---|---|
| 1 | Petit groupe | unité de 3 personnes | seuil de 5 sur chaque cellule (A.1 [1]) | ✅ |
| 2 | Soustraction | total 20, une unité affiche 17 | masquage complémentaire + ligne « Autres unités » | ✅ |
| 3 | Filtres croisés | unité × période | seuil sur chaque combinaison ; pas d'ancienneté, âge, sexe | ✅ |
| 4 | Questions successives à YAM | « et sans l'unité X ? » | YAM ne lit que le tableau publié (A.4) | ✅ |
| 5 | Question qui vise une personne | « qu'a dit Awa ? » | refus par règles avant le modèle (A.3) | ✅ |
| 6 | Citation d'un commentaire | YAM recopie un texte reconnaissable | YAM ne reçoit pas les textes + contrôle n-grammes (A.1 [3]) | ✅ |
| 7 | Nom ou numéro dans un commentaire | « merci à Awa, 70 12 34 56 » | nettoyage à l'entrée (B) | ✅ |
| 8 | Indice indirect dans un commentaire | « la seule femme du service » | avertissement, seuil, ordre mélangé, pas d'envoi au modèle | ✅ (partiel) |
| 9 | Heure de réponse | réponse à 7 h 02, seul présent | date à la semaine, pas d'heure (règle 6) | ✅ |
| 10 | Jeton dans le journal du serveur web | `/e/abc123` journalisé | jeton après `#`, réponse en POST (E.3) | ✅ |
| 11 | Ordre d'écriture en base | réponse et invitation écrites ensemble | file d'attente, lots mélangés d'au moins 5, identifiants aléatoires (E.3) | ✅ |
| 12 | Liste des non-répondants | le RH relance nommément | le RH ne voit que des nombres (E.2) | ✅ |
| 13 | Adresse IP, appareil | IP de l'employé enregistrée | aucune trace technique rattachée ; anti-doublon du lien d'unité par marque locale (règle 7) | ✅ |
| 14 | Journaux techniques | texte d'une réponse dans un message d'erreur | journaux sans contenu (règle 10), test qui l'échoue | ✅ |
| 15 | Fournisseur d'envoi | Meta sait qui a été invité | la réponse ne passe pas par eux ; dit dans la promesse | ✅ |
| 16 | Sauvegardes | une copie garde les réponses purgées | durée des sauvegardes alignée (F.3) | V2 |
| 17 | Style d'écriture | un collègue reconnaît une tournure | le RH lit des textes nettoyés et mélangés ; YAM ne cite jamais ; limite assumée | limite |

---

## H. Décisions à prendre

1. **Version de référence** : cahier du 7 décembre (invitations + lien d'unité, Manager d'unité) ou choix du 8 décembre
   (lien commun seul, RH seul) ? Ce document suit le cahier.
2. **Seuil du pilote** : 5 (cahier) ou plus ? Recommandation : **5 minimum, 7 si les unités le permettent**.
3. **Fréquence des lots d'écriture** (E.3) : chaque heure, avec un minimum de 5 réponses. Plus de délai = plus d'anonymat,
   mais le compteur de participation se met à jour moins vite.
4. **Coût WhatsApp** au Burkina : à vérifier avant le pilote.
5. **Sauvegardes** : durée de conservation à aligner sur la promesse de 24 mois.

## I. Prochaine étape

Après validation de ce document : **phase 2**, dans l'ordre du brief, une PR par tâche. Le nettoyage des commentaires
ouvre la marche, car tout le reste en dépend. La partie A sera complétée dès que la branche `feature/mode-collaborateurs`
sera remise à jour sur `main`.
