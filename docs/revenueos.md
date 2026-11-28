# VoilaClip ↔ Revenue OS

Aucun accès direct à une base, dans un sens comme dans l'autre : chacun passe par l'API de l'autre.

## Ce que VoilaClip envoie par Revenue OS

Règle ASphere du 08/11/2026 : tout e-mail d'un produit passe par Revenue OS.

- `POST {REVENUEOS_BASE_URL}/v1/mail/transactional`, clé **liée à l'activité VoilaClip**
  (`REVENUEOS_API_KEY`, portée `mail:transactional`), expéditeur `REVENUEOS_FROM` sur un
  domaine vérifié de cette activité.
- Un seul message aujourd'hui : « N short(s) prêts à valider », envoyé quand l'analyse d'une
  vidéo est terminée. Clé d'idempotence `voilaclip:shorts-prets:<source>` : un rejeu ne renvoie rien.
- Jamais vers une adresse d'essai (example.com, test.fr, exemple.fr…), jamais sans configuration.
- À créer côté Revenue OS : l'activité VoilaClip, son domaine d'envoi vérifié chez TEM, la clé liée.

## La prospection des streamers (outil d'administration, 20/11/2026)

`/admin/prospection` (`voilaclip/prospection.py`) remet à Revenue OS des lots de streamers VALIDÉS à la main
(`docs/kit-campagnes.md`, « Prospection des streamers »). Jamais par la clé transactionnelle ci-dessus.

- Clé à part, **`REVENUEOS_PROSPECTION_KEY`** : liée à l'activité VoilaClip, portées `mail:write` et `mail:read`
  (à créer par Benjamin). Domaine d'envoi à part, **`REVENUEOS_COLD_DOMAIN`** : un domaine de rôle « cold » rattaché
  à l'activité (Revenue OS refuse un cold depuis le domaine principal). Sans l'un ou l'autre, ou si la clé est celle
  de `REVENUEOS_API_KEY`, l'export est désactivé.
- Un lot = `POST {REVENUEOS_BASE_URL}/v1/mail/contacts`
  `{"contacts": [{"email", "full_name", "company"}], "source": "voilaclip:prospection:<plateforme>:<AAAA-MM-JJ>"}`
  (le nom de la chaîne dans `full_name` et `company`), puis, par langue et par jeu,
  `POST /v1/mail/campaigns` `{"type": "cold", "name", "sender_domain", "steps": [2 messages, délais 0 et 7 jours],
  "contact_emails", "reply_mode": "manual"}`. La campagne naît en BROUILLON (`campagnes_auto.creer`) : l'outil
  n'appelle JAMAIS `/v1/campaigns/{id}/prepare` ni `/confirm`. Le lancement (contrôle avant envoi, lot pilote) est
  un geste humain, dans Revenue OS.
- Les messages tutoient, disent qui écrit (ASphere, éditeur de VoilaClip), pourquoi, où l'adresse a été trouvée, et
  comment ne plus rien recevoir (« stop », lien de désinscription ajouté par Revenue OS, politique de
  confidentialité) ; `{company}` est rempli par Revenue OS. Textes : `courriel.prospection.*` (six langues).
- Une adresse que Revenue OS écarte (anti-doublon, liste de suppression) est notée « écartée » chez nous, avec son
  motif ; une adresse partie est notée « exportée », et son empreinte interdit tout nouveau contact.
- Les fiches d'un lot sont réservées (état « envoi », validé en base) avant le premier appel : un double clic ou un
  second onglet ne crée ni brouillon en double ni dépassement du plafond. Un appel raté les rend validées ; un export
  interrompu (serveur arrêté) les rend validées au bout de 30 minutes.
- **Opposition.** Une opposition notée dans `/admin/prospection` (sur une fiche, ou reçue ailleurs) dont l'adresse a
  pu entrer dans Revenue OS (fiche réservée ou exportée, adresse déjà contactée) y est transmise :
  `POST /v1/mail/contacts` `{"opt_out": true, "contacts": [{"email"}], "source": "voilaclip:prospection:opposition"}`
  (portée `mail:write`). Revenue OS pose alors `email_unsubscribed` : une séquence en cours s'arrête avant son message
  suivant (`anti_doublon.raison_arret`), un brouillon lancé plus tard écarte l'adresse. Si l'appel échoue (clé
  absente, Revenue OS injoignable), l'écran ne dit pas « plus jamais contactée » : il donne l'adresse à désinscrire à
  la main dans Revenue OS. Une chaîne contactée dont la fiche est effacée (30 jours) et dont l'adresse n'est plus
  connue ici est signalée de même. Une adresse jamais remise à Revenue OS n'y est pas envoyée : seule son empreinte
  reste chez nous.

## Ce que Revenue OS lit chez VoilaClip

`GET /api/integrations/revenueos/synthese`, en-tête `Authorization: Bearer <REVENUEOS_SYNC_KEY>`
(401 sans clé, 403 avec une autre). Réponse :

```json
{"produit": "VoilaClip",
 "streamers": [{"compte": "…", "streamer": "sukoplay", "formule": "pro", "revenu_mensuel_eur": 39,
                "shorts_proposes": 42, "publications_30j": 18, "vues": 12345,
                "clics_liens_30j": 87, "abonnes_gagnes_30j": 54, "cree_le": "2026-11-14T…"}]}
```

Ce que la session Revenue OS en fait (tableau de synthèse, alertes) reste à décider avec elle.
Le client officiel `_shared/revenueos-sdk` peut remplacer l'appel direct quand VoilaClip aura
besoin de plus que l'envoi transactionnel (contacts, newsletter).
