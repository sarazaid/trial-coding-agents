# La musique du film

`musique.flac` : un instrumental original de 22,000 s (44,1 kHz, stéréo), sans voix ni paroles, fabriqué pour
VoilaClip le 15/11/2026. Aucun extrait ni échantillon d'une œuvre de tiers.

- **Fabrication** : généré une fois par un service de génération musicale (modèle
  `fal-ai/stable-audio-25/text-to-audio`, 30 s demandées), puis coupé par nous à la durée exacte du film.
  Consigne donnée : « Instrumental only, no vocals, no lyrics, no speech. Energetic modern electronic track for a
  22 second product film about live streaming and video editing: punchy tight drums, bouncy plucked synth arpeggio,
  warm analog bass, bright confident mood, playful gaming energy, steady groove from the first second, 120 bpm,
  clean modern mix, no long intro. »
- **Coupe** : tempo mesuré à 120,00 battements par minute ; 44 temps font exactement 22 s, pris à partir du premier
  temps joué à plein niveau (0,51 s de la source). Le film tourne en boucle : la fin retombe sur un temps.
- **Niveau** : −18 LUFS, crête à −3 dB (musique de fond : rétablir le son ne doit pas surprendre).
- **Droits** : à relire dans les conditions du service de génération avant tout autre usage que le site de VoilaClip
  (même choix que pour les films du site de Revenue OS). Ne jamais remplacer ce fichier par une musique du commerce.

## Usage

`python -m scripts.film.capturer` pose la musique dans chaque film qu'il fabrique (MP4 : AAC à 96 kbit/s ; WebM :
Opus à 64 kbit/s). `python -m scripts.film.capturer --sonoriser` la pose, ou la remplace, dans les fichiers déjà
livrés sans refaire l'image. Sans `musique.flac`, les films sortent muets.

Sur le site, le film démarre **sans le son** (les navigateurs refusent toute lecture automatique sonore) ; le
bouton « Activer le son » rétablit la musique.
