# Canal « Streaming » vers l'ERP — proposition (étape 6)

But : les liens que le streamer donne pendant ses lives et sous ses shorts (asphere.fr,
astrea-ia.fr, cfa.asphere.fr…) remontent dans le tunnel de vente de l'ERP comme un canal
« Streaming » : visites, contacts, ventes.

À construire **avec la session ERP** : cette note fixe le contrat côté VoilaClip, l'ERP
reste maître de son modèle de données.

## Côté VoilaClip

1. Le streamer déclare ses liens dans ses réglages (destination, libellé).
2. VoilaClip fabrique un lien court par destination et par support :
   `https://<domaine VoilaClip>/l/<code>` → redirection 302 vers la destination avec
   `utm_source=<twitch|youtube|tiktok|instagram>`, `utm_medium=streaming`,
   `utm_campaign=<chaîne>`, `utm_content=<identifiant du short ou du live>`.
3. Chaque clic est compté (date, support, short), sans adresse IP en clair.
4. Les liens sont ajoutés seuls à la description des shorts publiés, et proposés en
   commande de chat (`!liens`).

## Côté ERP (même modèle que `/public/atelier/…`)

- `GET /public/streaming/clics?depuis=AAAA-MM-JJ` exposé par **VoilaClip**, lu par l'ERP
  toutes les heures, avec une clé dédiée (`STREAMING_ERP_KEY`, coffre « VoilaClip — ERP ») :
  sans clé 401, mauvaise clé 403, avant tout paramètre.
- Réponse : une ligne par jour × lien × support × short : `clics`, `destination`,
  `utm_*`. Aucune donnée de spectateur.
- L'ERP rapproche ensuite, par les `utm_*` déjà enregistrés sur ses formulaires et ses
  commandes, les **contacts** et les **ventes** du canal « Streaming ».

Rien n'est lu dans la base de l'ERP ni de Revenue OS : chaque côté passe par l'API de l'autre.

## Questions ouvertes

- Faut-il une vue par streamer dans l'ERP (Jérémy, puis d'autres), ou un seul canal ?
- La commission ou l'affiliation du streamer : calculée par l'ERP ou par VoilaClip ?
